"""回答阶段轨迹（answer trace）本地落盘。

每次 RAG 对话完成时把「回答阶段」的关键现场写进工作区
``.noteai/answer_eval/traces.jsonl``（每行一个 JSON），供离线确定性检查与后续
评测/归因使用：

- 问题、题型、提示词版本（prompts/yaml 指纹）、模型名；
- 最终展示答案与流式原始答案（重编号/剥离哨兵之前）；
- 最终 citations（裁剪为轻量字段）、追问建议；
- retrieval_debug 中的降级通道等诊断信息。

只存本地工作区，不上传；文件超过上限时轮转到 ``.old``。记录失败不影响对话。
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

from utils.error_handler import log_exception
from utils.logger import logger

TRACE_DIR = Path(".noteai") / "answer_eval"
TRACE_FILENAME = "traces.jsonl"
MAX_TRACE_BYTES = 5 * 1024 * 1024
MAX_QUESTION_CHARS = 2000
MAX_ANSWER_CHARS = 20000
MAX_CONTEXT_CHARS = 12000

_CITATION_KEEP_KEYS = (
    "index",
    "source_type",
    "file_path",
    "file_name",
    "url",
    "section_title",
    "score",
    "start_line",
    "end_line",
)
_DEBUG_KEEP_KEYS = (
    "degraded",
    "web_search_mode",
    "web_search_results",
    "hyde_enabled",
    "anchor_terms",
)

_WRITE_LOCK = threading.Lock()


def trace_path(workspace: str | Path) -> Path:
    return Path(workspace) / TRACE_DIR / TRACE_FILENAME


def prompt_version() -> str:
    from prompts.loader import bundle_version

    return bundle_version()


def _clip(value: object, limit: int) -> object:
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit]
    if isinstance(value, list):
        return [_clip(item, limit) for item in value[:50]]
    if isinstance(value, dict):
        return {str(k): _clip(v, limit) for k, v in list(value.items())[:50]}
    return value


def _compact_citations(citations: list | None) -> list[dict]:
    rows: list[dict] = []
    for cite in citations or []:
        if not isinstance(cite, dict):
            continue
        rows.append({key: cite[key] for key in _CITATION_KEEP_KEYS if key in cite})
    return rows


def _compact_debug(retrieval_debug: dict | None) -> dict:
    if not isinstance(retrieval_debug, dict):
        return {}
    return {key: _clip(retrieval_debug[key], 500) for key in _DEBUG_KEEP_KEYS if key in retrieval_debug}


def _rotate_if_needed(path: Path) -> None:
    try:
        if path.exists() and path.stat().st_size >= MAX_TRACE_BYTES:
            path.replace(path.with_name(f"{path.name}.old"))
    except OSError:
        pass


def build_trace(
    *,
    question: str,
    answer: str,
    raw_answer: str | None = None,
    citations: list | None = None,
    suggestions: list | None = None,
    question_shape: str = "",
    intent: str = "",
    retrieval_debug: dict | None = None,
    context_text: str = "",
    critic_applied: bool = False,
    model: str = "",
    trace_id: str | None = None,
    created_at: str | None = None,
    version: str | None = None,
) -> dict:
    """构造一条可 JSON 序列化的回答轨迹（纯函数）。"""
    display = str(answer or "")[:MAX_ANSWER_CHARS]
    raw = str(raw_answer if raw_answer is not None else answer or "")[:MAX_ANSWER_CHARS]
    compact_debug = _compact_debug(retrieval_debug)
    degraded = compact_debug.get("degraded")
    degraded_list = [str(item) for item in degraded] if isinstance(degraded, list) else []
    return {
        "trace_id": trace_id or uuid.uuid4().hex[:12],
        "created_at": created_at or datetime.now(UTC).isoformat(timespec="seconds"),
        "question": str(question or "")[:MAX_QUESTION_CHARS],
        "question_shape": str(question_shape or ""),
        "intent": str(intent or ""),
        "prompt_version": version or prompt_version(),
        "model": str(model or ""),
        "answer": display,
        "raw_answer": raw,
        "answer_chars": len(display),
        "citations": _compact_citations(citations),
        "suggestions": [str(s) for s in (suggestions or [])][:3],
        "degraded": degraded_list,
        "retrieval_debug": compact_debug,
        "context": str(context_text or "")[:MAX_CONTEXT_CHARS],
        "critic_applied": bool(critic_applied),
    }


def record_answer_trace(
    workspace: str | Path,
    *,
    question: str,
    answer: str,
    raw_answer: str | None = None,
    citations: list | None = None,
    suggestions: list | None = None,
    question_shape: str = "",
    intent: str = "",
    retrieval_debug: dict | None = None,
    context_text: str = "",
    critic_applied: bool = False,
    model: str = "",
    trace_id: str | None = None,
) -> dict | None:
    """追加写入一条回答轨迹；任何失败只记日志，不打断对话。"""
    if not workspace:
        return None
    try:
        trace = build_trace(
            question=question,
            answer=answer,
            raw_answer=raw_answer,
            citations=citations,
            suggestions=suggestions,
            question_shape=question_shape,
            intent=intent,
            retrieval_debug=retrieval_debug,
            context_text=context_text,
            critic_applied=critic_applied,
            model=model,
            trace_id=trace_id,
        )
        path = trace_path(workspace)
        with _WRITE_LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            _rotate_if_needed(path)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(trace, ensure_ascii=False) + "\n")
        return trace
    except Exception as e:
        log_exception("[rag] failed to record answer trace", e, level="warning", logger=logger)
        return None


def iter_traces(path: str | Path) -> list[dict]:
    """读取 JSONL 轨迹文件；损坏行跳过。文件不存在返回空列表。"""
    traces: list[dict] = []
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return traces
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(item, dict):
            traces.append(item)
    return traces
