"""LightRAG 可选图谱召回后端（进程内调用、惰性加载、默认关闭）。

约定：
- 仅作为现有 zvec 混合检索之外的并行召回通道，不替换原链路；
- 未安装 ``lightrag-hku`` 或建库失败时静默降级为空结果，不影响对话；
- 建库是显式操作（``scripts/lightrag_ingest.py``），对话链路只读；
- 索引存放在 ``<workspace>/.noteai/lightrag``，随工作区隔离。
"""

from __future__ import annotations

import asyncio
import hashlib
import threading
import time
from pathlib import Path
from typing import Any

from config import config
from config.constants import WORKSPACE_APP_FOLDER
from utils.logger import logger

_QUERY_TIMEOUT_SECONDS = 20
_INIT_TIMEOUT_SECONDS = 120
_INGEST_TIMEOUT_SECONDS = 3600
_FAILURE_COOLDOWN_SECONDS = 300
_MAX_CONTENT_CHARS = 1200
_MAX_GRAPH_CHARS = 1600
_GRAPH_ITEM_SCORE = 0.5

# chunks：只查块向量（零额外 LLM）；graph：块向量 + 实体/关系上下文。
VALID_MODES = ("chunks", "graph")
_INDEX_MARKERS = ("vdb_chunks.json", "kv_store_text_chunks.json")

_LOOP: asyncio.AbstractEventLoop | None = None
_LOOP_LOCK = threading.Lock()

_ENGINES: dict[str, Any] = {}
_ENGINE_LOCK = threading.Lock()

_AVAILABILITY: bool | None = None
_AVAILABILITY_LOCK = threading.Lock()

_DISABLED_UNTIL = 0.0
_STATE_LOCK = threading.Lock()


def is_available() -> bool:
    """lightrag-hku 是否已安装（结果缓存，不重复 import）。"""
    global _AVAILABILITY
    with _AVAILABILITY_LOCK:
        if _AVAILABILITY is None:
            try:
                import lightrag  # noqa: F401

                _AVAILABILITY = True
            except Exception:
                _AVAILABILITY = False
        return _AVAILABILITY


def storage_dir(workspace: str) -> Path:
    return Path(workspace) / WORKSPACE_APP_FOLDER / "lightrag"


def has_index(workspace: str) -> bool:
    """是否已经建过库；未建库时不初始化引擎，避免空转和创建空目录。"""
    base = storage_dir(workspace)
    return any((base / marker).is_file() for marker in _INDEX_MARKERS)


def reset_engine(workspace: str | None = None) -> None:
    """丢弃缓存的引擎实例（测试或工作区切换时使用）。"""
    with _ENGINE_LOCK:
        if workspace is None:
            _ENGINES.clear()
        else:
            _ENGINES.pop(str(storage_dir(workspace)), None)


def _get_loop() -> asyncio.AbstractEventLoop:
    global _LOOP
    with _LOOP_LOCK:
        if _LOOP is None or _LOOP.is_closed():
            loop = asyncio.new_event_loop()
            thread = threading.Thread(target=loop.run_forever, name="lightrag-loop", daemon=True)
            thread.start()
            _LOOP = loop
        return _LOOP


def _run(coro, timeout: float):
    return asyncio.run_coroutine_threadsafe(coro, _get_loop()).result(timeout=timeout)


def _mark_failure(error: BaseException, action: str) -> None:
    global _DISABLED_UNTIL
    with _STATE_LOCK:
        _DISABLED_UNTIL = time.time() + _FAILURE_COOLDOWN_SECONDS
    logger.warning(f"[rag/lightrag] {action} 失败，{_FAILURE_COOLDOWN_SECONDS}s 内跳过 LightRAG: {error}")


def _in_cooldown() -> bool:
    return time.time() < _DISABLED_UNTIL


def _engine_cached(workspace: str) -> bool:
    with _ENGINE_LOCK:
        return str(storage_dir(workspace)) in _ENGINES


def _embed_sync(texts: list[str], context: str | None):
    import numpy as np

    from sidecar.rag.embedder import encode, encode_query

    if context == "query" and len(texts) == 1:
        vec = encode_query(texts[0]).get("dense_vec")
        return np.asarray([vec], dtype=np.float32)
    return np.asarray(encode(list(texts))["dense_vecs"], dtype=np.float32)


def _embedding_func():
    from lightrag.utils import EmbeddingFunc

    from sidecar.rag.embedder import DENSE_DIM

    async def _embed(texts, context=None, **kwargs):
        return await asyncio.to_thread(_embed_sync, list(texts), context)

    return EmbeddingFunc(DENSE_DIM, _embed, max_token_size=512)


def _llm_func():
    async def _llm(prompt, system_prompt=None, history_messages=None, **kwargs):
        from utils.llm_utils import call_llm_raw

        text = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        return await asyncio.to_thread(call_llm_raw, text, temperature=0.1, max_tokens=kwargs.get("max_tokens"))

    return _llm


async def _create_engine(workspace: str):
    from lightrag import LightRAG

    rag = LightRAG(
        working_dir=str(storage_dir(workspace)),
        embedding_func=_embedding_func(),
        llm_model_func=_llm_func(),
        llm_model_max_async=2,
        embedding_func_max_async=2,
    )
    await rag.initialize_storages()
    return rag


async def _aget_engine(workspace: str):
    key = str(storage_dir(workspace))
    with _ENGINE_LOCK:
        cached = _ENGINES.get(key)
    if cached is not None:
        return cached
    rag = await _create_engine(workspace)
    with _ENGINE_LOCK:
        _ENGINES.setdefault(key, rag)
        return _ENGINES[key]


def _resolve_path(workspace: str, raw: Any) -> str:
    """LightRAG 只保留文件名；这里回填工作区相对路径用于引用跳转。"""
    rel = str(raw or "").replace("\\", "/").strip()
    if not rel or rel == "unknown_source":
        return ""
    if "/" in rel and (Path(workspace) / rel).is_file():
        return rel
    name = Path(rel).name
    if not name:
        return ""
    try:
        from sidecar.rag.index import load_manifest

        files = (load_manifest(workspace) or {}).get("files") or {}
    except Exception:
        files = {}
    matches = [str(key) for key in files if Path(str(key)).name == name]
    return matches[0] if len(matches) == 1 else ""


def _chunk_item(workspace: str, row: dict) -> dict | None:
    content = str(row.get("content") or "").strip()
    if not content:
        return None
    path = _resolve_path(workspace, row.get("file_path"))
    name = Path(path).name if path else ""
    try:
        score = float(row.get("distance") or 0.0)
    except (TypeError, ValueError):
        score = 0.0
    chunk_id = str(row.get("id") or hashlib.sha256(content[:200].encode()).hexdigest()[:12])
    return {
        "id": f"lightrag::{chunk_id}",
        "content": content[:_MAX_CONTENT_CHARS],
        "file_path": path,
        "file_name": name,
        "section_title": "",
        "topic": "",
        "source_type": "lightrag",
        "source_label": f"LightRAG 召回·{name}" if name else "LightRAG 召回",
        "score": score,
    }


def _graph_item(context: Any) -> dict | None:
    text = str(context or "").strip()
    if not text:
        return None
    digest = hashlib.sha256(text[:200].encode()).hexdigest()[:12]
    return {
        "id": f"lightrag::graph::{digest}",
        "content": text[:_MAX_GRAPH_CHARS],
        "file_path": "",
        "file_name": "",
        "section_title": "",
        "topic": "",
        "source_type": "lightrag_graph",
        "source_label": "LightRAG 图谱召回",
        "score": _GRAPH_ITEM_SCORE,
    }


async def _recall_async(workspace: str, question: str, top_k: int, mode: str) -> list[dict]:
    from lightrag import QueryParam

    from sidecar.rag.embedder import encode_query

    rag = await _aget_engine(workspace)
    dense = (await asyncio.to_thread(encode_query, question)).get("dense_vec")
    rows = await rag.chunks_vdb.query(question, top_k=top_k, query_embedding=dense)
    items = [item for item in (_chunk_item(workspace, row) for row in rows) if item]

    if mode == "graph":
        context = await rag.aquery(
            question,
            # 传入本地关键词后 LightRAG 不再调用 LLM 抽关键词；未配置精排模型故关闭 rerank。
            param=QueryParam(
                mode="mix",
                only_need_context=True,
                chunk_top_k=top_k,
                enable_rerank=False,
                ll_keywords=_local_keywords(question),
            ),
        )
        graph = _graph_item(context)
        if graph:
            items.append(graph)
    return items


def _local_keywords(question: str) -> list[str]:
    """用本地 jieba 抽关键词，避免 graph 模式每题多一次 LLM 调用。"""
    try:
        import jieba.analyse

        return [str(word) for word in jieba.analyse.extract_tags(question, topK=5) if word]
    except Exception:
        return []


def recall(
    question: str,
    *,
    top_k: int = 6,
    workspace: str | None = None,
    mode: str = "chunks",
) -> list[dict]:
    """从 LightRAG 读取召回结果；任何异常都降级为空列表。"""
    ws = workspace or config.workspace_path
    q = (question or "").strip()
    if mode not in VALID_MODES:
        return []
    if not ws or not q or not is_available() or _in_cooldown() or not has_index(ws):
        return []
    # 首次调用要初始化存储，给更长的预算；之后按普通查询超时。
    timeout = _QUERY_TIMEOUT_SECONDS if _engine_cached(ws) else _INIT_TIMEOUT_SECONDS
    try:
        return _run(_recall_async(ws, q, max(1, int(top_k)), mode), timeout)
    except Exception as e:
        _mark_failure(e, "recall")
        return []


async def _adelete_old_versions(rag: Any, rel_path: str) -> None:
    """覆盖入库前删除同一文件的旧文档。

    LightRAG 以内容哈希作为 doc id，修改后的笔记会生成新 id，不删旧文档就会
    残留旧块。另注意 LightRAG 会把 file_path 规范化为 basename，同名不同目录
    的笔记无法区分（与 recall 侧 basename 解析的限制一致）。
    """
    basename = Path(rel_path).name
    doc_status = getattr(rag, "doc_status", None)
    if doc_status is None or not basename:
        return
    doc_id = ""
    try:
        found = await doc_status.get_doc_by_file_basename(basename)
        if found:
            doc_id = str(found[0] or "")
    except Exception as e:
        logger.debug(f"[rag/lightrag] 查询旧文档失败 {rel_path}: {e}")
    if not doc_id:
        try:
            row = await doc_status.get_doc_by_file_path(basename)
            doc_id = str((row or {}).get("id") or "")
        except Exception:
            return
    if not doc_id:
        return
    try:
        await rag.adelete_by_doc_id(doc_id)
    except Exception as e:
        logger.warning(f"[rag/lightrag] 删除旧文档失败 {rel_path}: {e}")


async def _ingest_async(workspace: str, documents: list[tuple[str, str]], replace: bool) -> int:
    rag = await _aget_engine(workspace)
    done = 0
    for rel_path, text in documents:
        body = (text or "").strip()
        if not body:
            continue
        if replace:
            await _adelete_old_versions(rag, rel_path)
        await rag.ainsert(body, file_paths=rel_path)
        done += 1
    return done


def ingest(workspace: str | None, documents: list[tuple[str, str]], *, replace: bool = False) -> int:
    """把 (工作区相对路径, 正文) 写入 LightRAG，返回成功处理的文档数。

    ``replace=True`` 时先删除同文件旧版本，供增量同步使用；首次建库不需要。
    """
    ws = workspace or config.workspace_path
    docs = [(str(p), str(t)) for p, t in documents or [] if str(p).strip() and str(t).strip()]
    if not ws or not docs:
        return 0
    if not is_available():
        logger.warning("[rag/lightrag] lightrag-hku 未安装，跳过建库")
        return 0
    try:
        return _run(_ingest_async(ws, docs, replace), _INGEST_TIMEOUT_SECONDS)
    except Exception as e:
        _mark_failure(e, "ingest")
        return 0


__all__ = [
    "VALID_MODES",
    "has_index",
    "ingest",
    "is_available",
    "recall",
    "reset_engine",
    "storage_dir",
]
