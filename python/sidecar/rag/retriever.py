import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

from config import config
from config.settings import NOTES_FOLDER, RAG_INDEX_FOLDER, RAW_FOLDER, WORKSPACE_APP_FOLDER
from sidecar.rag import degrade_stats
from sidecar.rag.rag_config import (
    graph_expand_enabled,
    hyde_enabled,
    hyde_threshold,
    lightrag_enabled,
    lightrag_mode,
    rerank_enabled,
    rerank_skip_score,
)
from sidecar.rag.rag_config import (
    top_k as rag_top_k,
)
from sidecar.rag.retrieval_policy import limit_unique_sources, make_cache_key, mmr_select, select_dynamic_top_k
from utils.error_handler import log_exception
from utils.logger import logger
from utils.ttl_cache import TTLCache

_MMR_CANDIDATE_CAP = 10
_RERANK_CANDIDATE_CAP = 10
_RERANK_MAX_CHARS = 512
_LIGHTRAG_TOP_K_MIN = 4
_LIGHTRAG_TOP_K_MAX = 10

_RETRIEVE_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="rag_retrieve")

# TTL cache for identical queries: key -> (expanded_results, citations)
# Entries expire after 5 minutes so content updates are reflected quickly.
_query_cache = TTLCache(ttl=300, max_size=50)


def clear_query_cache() -> None:
    _query_cache.clear()


def reset_reranker() -> None:
    from sidecar.rag.reranker import reset_reranker as _reset

    _reset()


def _reranker_enabled() -> bool:
    return rerank_enabled()


def _get_reranker():
    from sidecar.rag.reranker import get_reranker

    return get_reranker()


def _cache_key(
    query: str,
    topics,
    tags,
    current_file: str = "",
    doc_kinds: list[str] | None = None,
    include_qa_archive: bool = False,
    workspaces: list[str] | None = None,
) -> str:
    if workspaces:
        workspace_key = "|".join(sorted(workspaces))
    else:
        workspace_key = config.workspace_path or ""
    key = make_cache_key(
        workspace_key,
        query,
        sorted(topics or []),
        sorted(tags or []),
        current_file,
        sorted(doc_kinds or []),
    )
    # 结果随 LightRAG 模式与图谱扩展开关变化，需进入缓存键，
    # 否则切换后 5 分钟内仍命中旧结果。
    mode = lightrag_mode()
    key = key if mode == "off" else f"{key}::lr={mode}"
    base = key if not graph_expand_enabled() else f"{key}::gx=1"
    return f"{base}::qa=1" if include_qa_archive else base


def _get_cached(
    query: str,
    topics,
    tags,
    current_file: str = "",
    doc_kinds: list[str] | None = None,
    include_qa_archive: bool = False,
    workspaces: list[str] | None = None,
):
    key = _cache_key(query, topics, tags, current_file, doc_kinds, include_qa_archive, workspaces)
    return _query_cache.get(key)


def _set_cached(
    query: str,
    topics,
    tags,
    current_file: str,
    value,
    doc_kinds: list[str] | None = None,
    include_qa_archive: bool = False,
    workspaces: list[str] | None = None,
):
    key = _cache_key(query, topics, tags, current_file, doc_kinds, include_qa_archive, workspaces)
    _query_cache.set(key, value)


def _matches_doc_kinds(item: dict, doc_kinds: list[str] | None) -> bool:
    if not doc_kinds:
        return True
    kind = item.get("doc_kind") or "note"
    return kind in doc_kinds


def _normalize_workspaces(workspaces: list[str] | None) -> list[str]:
    from sidecar.rag.knowledge_scope import normalize_workspace_path, resolve_rag_workspaces

    if workspaces is None:
        return resolve_rag_workspaces()
    out: list[str] = []
    seen: set[str] = set()
    for raw in workspaces:
        norm = normalize_workspace_path(raw)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def _tag_workspace(item: dict, workspace: str) -> dict:
    row = dict(item)
    row["workspace"] = workspace
    return row


def _mark_degraded(debug: dict[str, Any], channel: str) -> None:
    degraded = debug.setdefault("degraded", [])
    if channel not in degraded:
        degraded.append(channel)


def _retrieve_candidates_for_workspace(
    workspace: str,
    query: str,
    query_dense: list[float],
    *,
    topics,
    tags,
    current_file: str,
    candidate_k: int,
    configured_top_k: int,
    include_qa_archive: bool,
    progress_callback,
    debug: dict[str, Any],
) -> list[dict]:
    """Run recall channels for a single workspace and return tagged candidates."""
    from sidecar.rag.index import hybrid_search
    from sidecar.rag.qa_archive import filter_qa_archive

    results = hybrid_search(
        workspace,
        query_dense=query_dense,
        query_text=query,
        top_k=candidate_k,
        topics=topics,
        tags=tags,
    )
    results = filter_qa_archive(results, include_qa_archive=include_qa_archive)

    # The open note is not privileged evidence.  Retrieve its best chunks with
    # the same query vector, then let normal ranking/MMR/reranking decide
    # whether it earns a place in the final evidence set.
    if current_file:
        current_hits = hybrid_search(
            workspace,
            query_dense=query_dense,
            query_text="",
            top_k=3,
            file_paths=[current_file],
        )
        known_ids = {r.get("id") for r in results}
        for hit in current_hits:
            if hit.get("id") in known_ids:
                continue
            hit["source_type"] = "current"
            # This candidate is intentionally scored by vector similarity,
            # rather than a one-file-normalized BM25 score.
            hit["score"] = hit.get("dense_score", 0.0)
            results.append(hit)
        results.sort(key=lambda x: x.get("score", 0), reverse=True)
        results = results[:candidate_k]

    # LightRAG 只作为并行召回通道：命中结果并入候选池，再走既有的
    # MMR / 精排 / 动态 top_k，不改变主链路的排序规则。
    if lightrag_enabled():
        debug["lightrag_mode"] = lightrag_mode()
        try:
            extra = _lightrag_recall_items(query, workspace, configured_top_k)
            results, lightrag_added = _merge_extra_recall(results, extra, candidate_k)
            debug["lightrag_added"] = int(debug.get("lightrag_added") or 0) + lightrag_added
            debug["lightrag_status"] = "ok"
        except Exception as e:
            debug["lightrag_status"] = "error"
            _mark_degraded(debug, "lightrag")
            degrade_stats.record("lightrag", e)
            log_exception("[rag/retriever] LightRAG recall failed", e, level="debug", logger=logger)

    # 图谱扩展召回（Stage B）：命中对象的一跳语义邻居所在文档补进候选池。
    # 与 LightRAG 一样只补候选，排序仍交给 MMR / 精排 / 动态 top_k。
    if graph_expand_enabled():
        try:
            extra = _graph_expand_items(query, workspace, query_dense, results)
            results, graph_added = _merge_extra_recall(results, extra, candidate_k)
            debug["graph_expand_added"] = int(debug.get("graph_expand_added") or 0) + graph_added
            debug["graph_expand_status"] = "ok"
        except Exception as e:
            debug["graph_expand_status"] = "error"
            _mark_degraded(debug, "graph_expand")
            degrade_stats.record("graph_expand", e)
            log_exception("[rag/retriever] graph expand failed", e, level="debug", logger=logger)

    # HyDE only if enabled and the original search is weak, avoiding a mandatory LLM call.
    if hyde_enabled() and (not results or results[0].get("score", 0) < hyde_threshold()):
        debug["hyde_enabled"] = True
        if not debug.get("hyde_query"):
            debug["hyde_query"] = query
        try:
            hyde_results = _hyde_search(workspace, query, topics, tags, candidate_k, progress_callback)
            if hyde_results:
                existing_ids = {r.get("id") for r in results}
                for r in hyde_results:
                    if r.get("id") not in existing_ids:
                        results.append(r)
                        existing_ids.add(r.get("id"))
                results.sort(key=lambda x: x.get("score", 0), reverse=True)
                results = results[:candidate_k]
            debug["hyde_status"] = "ok"
        except Exception as e:
            debug["hyde_status"] = "error"
            _mark_degraded(debug, "hyde")
            degrade_stats.record("hyde", e)
            log_exception("[rag/retriever] HyDE search failed", e, level="debug", logger=logger)

    results = filter_qa_archive(results, include_qa_archive=include_qa_archive)
    if len(results) > _MMR_CANDIDATE_CAP:
        results = results[:_MMR_CANDIDATE_CAP]
    return [_tag_workspace(item, workspace) for item in results if isinstance(item, dict)]


def _select_with_kb_fairness(results: list[dict], limit: int, active_workspace: str) -> list[dict]:
    """Reserve at least one slot per contributing knowledge base, then fill by rank."""
    if limit <= 0:
        return []
    if len(results) <= limit:
        return results[:limit]
    order: list[str] = []
    first_by_ws: dict[str, int] = {}
    for idx, row in enumerate(results):
        ws = str(row.get("workspace") or active_workspace)
        if ws not in first_by_ws:
            first_by_ws[ws] = idx
            order.append(ws)
    if len(order) <= 1:
        return results[:limit]
    chosen: set[int] = set()
    for ws in order:
        if len(chosen) >= limit:
            break
        chosen.add(first_by_ws[ws])
    for idx in range(len(results)):
        if len(chosen) >= limit:
            break
        chosen.add(idx)
    return [results[i] for i in sorted(chosen)][:limit]


def retrieve(
    query: str,
    topics: list | None = None,
    tags: list | None = None,
    current_file: str = "",
    progress_callback=None,
    doc_kinds: list[str] | None = None,
    include_qa_archive: bool = False,
    workspaces: list[str] | None = None,
) -> dict[str, Any]:
    """Run the hybrid retrieval pipeline across the active + extra knowledge bases."""
    workspace_list = _normalize_workspaces(workspaces)
    debug: dict[str, Any] = {
        "hyde_enabled": False,
        "hyde_query": None,
        "raw_hits": 0,
        "mmr_kept": 0,
        "final": 0,
        "cached": False,
        "lightrag_added": 0,
        "graph_expand_added": 0,
        "graph_expand_enabled": graph_expand_enabled(),
        "workspaces": list(workspace_list),
        "degraded": [],
    }
    if not workspace_list:
        return {"results": [], "retrieval_debug": debug}

    from sidecar.rag.qa_archive import filter_qa_archive

    cached = _get_cached(
        query, topics, tags, current_file, doc_kinds, include_qa_archive, workspace_list
    )
    if cached is not None:
        cached_results, cached_debug = cached
        if isinstance(cached_debug, dict) and cached_debug:
            debug = dict(cached_debug)
        else:
            # Cache entry predates debug capture: pipeline stats unavailable.
            debug["legacy_cache"] = True
        debug["cached"] = True
        return {"results": cached_results, "retrieval_debug": debug}

    from sidecar.rag.embedder import encode_query
    from sidecar.rag.index import filter_usable_chunks, index_exists

    query_emb = encode_query(query)
    if not query_emb.get("dense_vec"):
        return {"results": [], "retrieval_debug": debug}

    configured_top_k = rag_top_k()
    candidate_k = min(max(configured_top_k * 3, 12), 24)
    active_workspace = workspace_list[0]

    per_workspace: dict[str, list[dict]] = {}
    skipped: list[str] = []
    for ws in workspace_list:
        is_extra = ws != active_workspace
        if is_extra and not index_exists(ws):
            # Extra knowledge bases are read-only and may be added before their index exists.
            skipped.append(ws)
            per_workspace[ws] = []
            continue
        try:
            per_workspace[ws] = _retrieve_candidates_for_workspace(
                ws,
                query,
                query_emb["dense_vec"],
                topics=topics,
                tags=tags,
                current_file=current_file if ws == active_workspace else "",
                candidate_k=candidate_k,
                configured_top_k=configured_top_k,
                include_qa_archive=include_qa_archive,
                progress_callback=progress_callback,
                debug=debug,
            )
        except Exception as e:
            if not is_extra:
                raise
            _mark_degraded(debug, "index_query")
            degrade_stats.record("index_query", e)
            log_exception(f"[rag/retriever] extra workspace retrieval failed: {ws}", e, level="warning", logger=logger)
            per_workspace[ws] = []

    debug["kb_hits"] = {ws: len(rows) for ws, rows in per_workspace.items()}
    if skipped:
        debug["skipped_workspaces"] = skipped
    debug["raw_hits"] = sum(len(rows) for rows in per_workspace.values())
    dynamic_top_k = select_dynamic_top_k(
        query, [row for ws in workspace_list for row in per_workspace.get(ws, [])]
    )

    kept: list[dict] = []
    for ws in workspace_list:
        rows = per_workspace.get(ws, [])
        if len(rows) >= 2:
            rows = _mmr_dedup(rows, top_k=dynamic_top_k)
        kept.extend(rows)
    if len(workspace_list) > 1 and len(kept) >= 2:
        kept.sort(key=lambda x: x.get("score", 0), reverse=True)
    debug["mmr_kept"] = len(kept)

    if len(kept) >= 2 and rerank_enabled():
        rerank_cap = _RERANK_CANDIDATE_CAP * max(1, len(workspace_list))
        rerank_pool = kept[:rerank_cap]
        kept = _rerank(query, rerank_pool, top_k=len(rerank_pool))

    kept = filter_usable_chunks(kept)
    kept = [item for item in kept if _matches_doc_kinds(item, doc_kinds)]
    contributing = {str(row.get("workspace") or active_workspace) for row in kept}
    final_limit = max(dynamic_top_k, len(contributing))
    selected = _select_with_kb_fairness(kept, final_limit, active_workspace)

    from sidecar.rag.context_expand import expand_retrieval_context

    selected_by_ws: dict[str, list[dict]] = {}
    ws_order: list[str] = []
    for row in selected:
        ws = str(row.get("workspace") or active_workspace)
        if ws not in selected_by_ws:
            selected_by_ws[ws] = []
            ws_order.append(ws)
        selected_by_ws[ws].append(row)

    expanded: list[dict] = []
    for ws in ws_order:
        rows = selected_by_ws[ws]
        ws_expanded = expand_retrieval_context(rows, topics=topics, workspace=ws)
        expanded.extend(_tag_workspace(item, ws) for item in ws_expanded if isinstance(item, dict))
    expanded = [item for item in expanded if _matches_doc_kinds(item, doc_kinds)]
    expanded = filter_usable_chunks(expanded)
    expanded = filter_qa_archive(expanded, include_qa_archive=include_qa_archive)
    expanded = limit_unique_sources(expanded, final_limit)

    debug["final"] = len(expanded)
    _set_cached(
        query,
        topics,
        tags,
        current_file,
        (expanded, debug),
        doc_kinds,
        include_qa_archive,
        workspace_list,
    )
    return {"results": expanded, "retrieval_debug": debug}


def _hyde_search(workspace, query, topics, tags, top_k, progress_callback=None) -> list:
    try:
        from prompts import HYDE_PROMPT
        from utils.llm_utils import create_llm

        prompt = HYDE_PROMPT.format(query=query)
        llm = create_llm(temperature=0.3)
        result = llm.invoke(prompt)
        hypo_answer = result.content if hasattr(result, "content") else str(result)

        from sidecar.rag.embedder import encode_query
        from sidecar.rag.index import hybrid_search

        hyde_emb = encode_query(hypo_answer)
        if not hyde_emb.get("dense_vec"):
            return []

        return hybrid_search(
            workspace,
            query_dense=hyde_emb["dense_vec"],
            query_text=hypo_answer,
            top_k=top_k,
            topics=topics,
            tags=tags,
        )
    except Exception as e:
        logger.warning(f"[rag/retriever] HyDE search error: {e}\n")
        return []


def _lightrag_recall_items(query: str, workspace: str, configured_top_k: int) -> list[dict]:
    from sidecar.rag.lightrag_engine import recall

    top_k = min(max(configured_top_k, _LIGHTRAG_TOP_K_MIN), _LIGHTRAG_TOP_K_MAX)
    return recall(query, top_k=top_k, workspace=workspace, mode=lightrag_mode())


def _graph_expand_items(query: str, workspace: str, query_dense: list[float], results: list) -> list[dict]:
    from sidecar.rag.graph_expand import expand_graph_candidates

    existing_paths = {str(item.get("file_path") or "") for item in results if isinstance(item, dict)}
    return expand_graph_candidates(
        workspace,
        query,
        query_dense,
        existing_paths=existing_paths,
        query_text=query,
    )


def _dedupe_key(item: dict) -> str:
    return f"{item.get('file_path') or ''}::{(item.get('content') or '').strip()[:80]}"


def _merge_extra_recall(results: list, extra: list | None, candidate_k: int) -> tuple[list, int]:
    """把外部召回结果并入候选池，按 id 与内容前缀去重后重新截断。"""
    known_ids = {str(r.get("id")) for r in results if r.get("id")}
    known_keys = {_dedupe_key(r) for r in results}
    added = 0
    for item in extra or []:
        if not isinstance(item, dict) or not (item.get("content") or "").strip():
            continue
        item_id = str(item.get("id") or "")
        key = _dedupe_key(item)
        if (item_id and item_id in known_ids) or key in known_keys:
            continue
        results.append(item)
        if item_id:
            known_ids.add(item_id)
        known_keys.add(key)
        added += 1
    results.sort(key=lambda x: x.get("score", 0), reverse=True)
    return results[:candidate_k], added


def _mmr_dedup(results: list, top_k: int = 5, lambda_param: float = 0.5) -> list:
    """MMR 去重：有 dense_vec 用余弦，缺向量时退化为本地词集合 Jaccard。"""
    if len(results) <= top_k:
        return results
    try:
        return mmr_select(
            results,
            top_k,
            relevance_key="score",
            vector_key="dense_vec",
            text_key="content",
            lambda_param=lambda_param,
        )
    except Exception as e:
        logger.warning(f"[rag/retriever] MMR dedup error: {e}\n")
        return results[:top_k]


def _rerank(query: str, results: list, top_k: int = 5) -> list:
    try:
        if len(results) <= 1:
            return results[:top_k]

        # Skip reranking if the top result is already very strong
        if results and results[0].get("score", 0) >= rerank_skip_score():
            return results[:top_k]

        reranker = _get_reranker()
        if reranker is None:
            return results[:top_k]

        scored = [(r, (r.get("content") or "")[:_RERANK_MAX_CHARS]) for r in results if r.get("content")]
        if not scored:
            return results[:top_k]

        from sidecar.rag.reranker import score_documents

        scores = score_documents(reranker, query, [text for _, text in scored])

        for (row, _), score in zip(scored, scores, strict=False):
            row["rerank_score"] = float(score)

        results.sort(key=lambda x: x.get("rerank_score", 0), reverse=True)
        return results[:top_k]
    except ImportError:
        return results[:top_k]
    except Exception as e:
        logger.warning(f"[rag/retriever] rerank error: {e}\n")
        return results[:top_k]


def _excluded_dirs() -> set[str]:
    return {
        ".git",
        ".obsidian",
        ".trash",
        ".rag_index",
        ".ai_memory",
        RAW_FOLDER,
        WORKSPACE_APP_FOLDER,
        RAG_INDEX_FOLDER,
    }


def _scan_book_chapters(workspace_path: Path) -> dict[str, dict]:
    """只收录已发布书籍的章节；草稿/待确认书稿不进入默认问答。"""
    root = workspace_path / config.BOOKS_FOLDER
    if not root.is_dir():
        return {}
    files: dict[str, dict] = {}
    for book_dir in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not book_dir.is_dir() or book_dir.name.startswith("."):
            continue
        manifest_path = book_dir / "book.json"
        if not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(manifest, dict) or manifest.get("status") != "published":
            continue
        chapters_dir = book_dir / "chapters"
        if not chapters_dir.is_dir():
            continue
        for md_file in sorted(chapters_dir.glob("*.md")):
            if md_file.name.startswith("."):
                continue
            stat = md_file.stat()
            rel = str(md_file.relative_to(workspace_path))
            files[rel] = {"mtime": stat.st_mtime, "size": stat.st_size}
    return files


def _scan_files(workspace_path: Path):
    """Scan knowledge notes and published book chapters."""
    excluded_dirs = _excluded_dirs()
    files: dict[str, dict] = {}
    notes_root = workspace_path / NOTES_FOLDER
    if notes_root.is_dir():
        for md_file in sorted(notes_root.rglob("*.md")):
            rel_parts = md_file.relative_to(workspace_path).parts
            if md_file.name.startswith(".") or md_file.stem.casefold() == "readme":
                continue
            if any(part.startswith(".") or part in excluded_dirs for part in rel_parts[:-1]):
                continue
            if md_file.name.endswith("_综述.md") or md_file.name.endswith("综述.md"):
                continue

            stat = md_file.stat()
            rel = str(md_file.relative_to(workspace_path))
            files[rel] = {"mtime": stat.st_mtime, "size": stat.st_size}
    files.update(_scan_book_chapters(workspace_path))
    return files


def is_index_up_to_date(workspace: str | None = None) -> bool:
    """Check whether the existing RAG index matches current workspace files."""
    workspace = workspace or config.workspace_path
    if not workspace:
        return False
    from sidecar.rag.index import count_indexed_chunks, index_exists, load_manifest, schema_version_ok

    if not index_exists(workspace):
        return False
    # 旧 schema 的索引（例如缺 start_line/end_line）必须整体重建：
    # 查询会按新 output_fields 取字段，字段不存在直接报错。
    if not schema_version_ok(workspace):
        return False
    wp = Path(workspace)
    current_files = _scan_files(wp)
    manifest = load_manifest(workspace).get("files", {})
    if set(current_files.keys()) != set(manifest.keys()):
        return False
    for rel, info in current_files.items():
        old = manifest.get(rel, {})
        if old.get("mtime") != info["mtime"] or old.get("size") != info["size"]:
            return False
    # Verify index integrity: compare indexed chunk count against the metadata
    # file (same source of truth as count_indexed_chunks) rather than the manifest,
    # because delete_by_file may update metadata without
    # synchronously updating the manifest, causing a false mismatch that triggers
    # a full rebuild on every startup.
    indexed = count_indexed_chunks(workspace, allow_metadata_fallback=False)
    return indexed > 0


def _chunk_files_parallel(workspace_path: Path, rel_paths: list[str]) -> list[dict]:
    """Read and chunk a list of files in parallel."""
    from sidecar.rag.chunker import chunk_file

    def _chunk_one(rel_path: str) -> list[dict]:
        try:
            text = (workspace_path / rel_path).read_text(encoding="utf-8")
            return chunk_file(rel_path, text)
        except Exception as e:
            logger.warning(f"[rag/retriever] chunk error {rel_path}: {e}\n")
            return []

    all_chunks: list[dict] = []
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="rag_chunk") as executor:
        for chunks in executor.map(_chunk_one, rel_paths):
            all_chunks.extend(chunks)
    return all_chunks


def _full_rebuild(workspace: str, workspace_path: Path, current_files: dict[str, dict], progress_callback=None):
    """Full rebuild path used when incremental rebuild is not possible."""
    from sidecar.rag.chunker import chunk_file
    from sidecar.rag.embedder import encode_documents
    from sidecar.rag.index import build_index, rebuild_search_indices, save_manifest

    rel_paths = sorted(current_files.keys())
    all_chunks: list[dict] = []
    for rel_path in rel_paths:
        try:
            text = (workspace_path / rel_path).read_text(encoding="utf-8")
            all_chunks.extend(chunk_file(rel_path, text))
        except Exception as e:
            logger.warning(f"[rag/retriever] chunk error {rel_path}: {e}\n")

    if not all_chunks:
        return {"success": False, "message": "未找到可索引的文件"}

    if progress_callback:
        progress_callback(0, len(all_chunks), "正在生成 Embedding...")

    texts = [c["content"] for c in all_chunks]
    try:
        embeddings = encode_documents(
            texts,
            download_callback=lambda msg: progress_callback(0, 1, msg) if progress_callback else None,
            progress_callback=progress_callback,
        )
    except Exception as e:
        return {"success": False, "message": f"Embedding 生成失败: {e}"}

    if progress_callback:
        progress_callback(len(all_chunks) // 2, len(all_chunks), "正在构建索引...")

    build_result = build_index(workspace, all_chunks, embeddings, progress_callback=progress_callback)
    collection = build_result.pop("_collection", None)

    # Build search indices and manifest from the new collection
    all_chunk_ids = [c["id"] for c in all_chunks]
    chunk_count = rebuild_search_indices(
        workspace, all_chunk_ids, progress_callback=progress_callback, collection=collection
    )

    manifest: dict[str, Any] = {"version": 1, "files": {}}
    for c in all_chunks:
        rel = c["file_path"]
        entry = manifest["files"].setdefault(
            rel, {"mtime": current_files[rel]["mtime"], "size": current_files[rel]["size"], "chunks": []}
        )
        entry["chunks"].append(c["id"])
    # 同一文件内重复 chunk id（相同 section + 相同内容前缀）在 zvec 里只存一份，
    # manifest 若保留重复项，下次重建时「expected != 实际」会误判为必须全量重建。
    for entry in manifest["files"].values():
        entry["chunks"] = list(dict.fromkeys(entry["chunks"]))
    save_manifest(workspace, manifest)

    return {"success": True, "chunk_count": chunk_count}


def rebuild_index(progress_callback=None, *, force_full: bool = False, workspace: str | None = None):
    from sidecar.rag.index import index_operation

    raw_workspace = workspace or config.workspace_path
    if not raw_workspace:
        return {"success": False, "message": "未设置工作区"}
    with index_operation(raw_workspace, blocking=False) as acquired:
        if not acquired:
            return {"success": False, "message": "索引更新正在进行中"}
        return _rebuild_index_locked(
            progress_callback,
            force_full=force_full,
            workspace=raw_workspace,
        )


def _rebuild_index_locked(progress_callback=None, *, force_full: bool = False, workspace: str | None = None):
    from sidecar.rag.index import _normalize_workspace

    raw_workspace = workspace or config.workspace_path
    if not raw_workspace:
        return {"success": False, "message": "未设置工作区"}
    workspace = _normalize_workspace(raw_workspace)

    from sidecar.rag.embedder import encode_documents
    from sidecar.rag.index import (
        add_chunks,
        count_indexed_chunks,
        delete_by_file,
        index_exists,
        load_manifest,
        rebuild_search_indices,
        save_manifest,
    )

    workspace_path = Path(workspace)
    current_files = _scan_files(workspace_path)

    if not current_files:
        return {"success": False, "message": "未找到可索引的文件"}

    manifest = load_manifest(workspace)
    manifest_files = manifest.get("files", {})
    expected_chunks = sum(len(entry.get("chunks") or []) for entry in manifest_files.values())
    can_incremental = (
        not force_full
        and index_exists(workspace)
        and bool(manifest_files)
        and expected_chunks > 0
        and count_indexed_chunks(workspace, allow_metadata_fallback=False) == expected_chunks
    )

    if not can_incremental:
        if progress_callback:
            progress_callback(0, len(current_files), "全量重建索引...")
        result = _full_rebuild(workspace, workspace_path, current_files, progress_callback=progress_callback)
        result["repair_rebuild"] = not force_full
        return result

    # Incremental rebuild
    old_files = manifest.get("files", {})
    unchanged: list[str] = []
    modified: list[str] = []
    new_files: list[str] = []

    for rel, info in current_files.items():
        old = old_files.get(rel)
        if old and old.get("mtime") == info["mtime"] and old.get("size") == info["size"]:
            unchanged.append(rel)
        else:
            modified.append(rel)

    deleted = [rel for rel in old_files if rel not in current_files]

    if progress_callback:
        progress_callback(0, max(len(modified) + len(new_files) + len(deleted), 1), "准备增量更新...")

    # Delete removed and modified files from the collection.
    # Reuse a single opened collection and defer BM25s rebuild to the end
    # because zvec.open() reloads the mmindex every time and is expensive.
    from sidecar.rag.index import _get_collection

    collection = _get_collection(workspace)
    for rel_path in deleted + modified:
        try:
            delete_by_file(workspace, rel_path, collection=collection)
        except Exception as e:
            logger.warning(f"[rag/retriever] delete_by_file failed {rel_path}: {e}\n")

    # Chunk new and modified files in parallel
    files_to_chunk = modified + new_files
    new_chunks: list[dict] = []
    if files_to_chunk:
        new_chunks = _chunk_files_parallel(workspace_path, files_to_chunk)

    # Encode and add new chunks
    if new_chunks:
        if progress_callback:
            progress_callback(0, len(new_chunks), "正在生成 Embedding...")
        texts = [c["content"] for c in new_chunks]
        try:
            embeddings = encode_documents(
                texts,
                download_callback=lambda msg: progress_callback(0, 1, msg) if progress_callback else None,
                progress_callback=progress_callback,
            )
        except Exception as e:
            return {"success": False, "message": f"Embedding 生成失败: {e}"}
        add_chunks(workspace, new_chunks, embeddings)

    # Rebuild BM25s and metadata from the full collection
    all_chunk_ids: list[str] = []
    new_manifest: dict[str, Any] = {"version": 1, "files": {}}

    for rel in unchanged:
        entry = old_files[rel]
        chunk_ids = entry.get("chunks", [])
        all_chunk_ids.extend(chunk_ids)
        new_manifest["files"][rel] = {
            "mtime": entry["mtime"],
            "size": entry["size"],
            "chunks": chunk_ids,
        }

    for c in new_chunks:
        rel = c["file_path"]
        all_chunk_ids.append(c["id"])
        entry = new_manifest["files"].setdefault(
            rel,
            {"mtime": current_files[rel]["mtime"], "size": current_files[rel]["size"], "chunks": []},
        )
        entry["chunks"].append(c["id"])

    chunk_count = rebuild_search_indices(
        workspace,
        all_chunk_ids,
        progress_callback=progress_callback,
        collection=collection,
    )

    save_manifest(workspace, new_manifest)

    return {"success": True, "chunk_count": chunk_count, "incremental": True}
