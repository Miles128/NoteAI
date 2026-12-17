"""收件箱全自动处理。

只处理不会删除整篇笔记、也不会批量改写笔记的待办：确认链接、按最高候选归档主题、
重试转换 / 综述 / 入库失败。合并重复笔记与合并主题仍保留人工确认。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from config import config
from config.settings import NOTES_FOLDER, RAW_FOLDER, WORKSPACE_APP_FOLDER
from utils.logger import logger

_STATE_FILE = "pending_automation_state.json"
# 同一失败项最多自动重试 2 次，超过后保留在收件箱，避免无限重试烧 LLM/CPU。
_MAX_FAILURE_ATTEMPTS = 2
# 单轮自动重试综述的主题上限，避免一次维护触发过多 LLM 调用。
_MAX_CASCADE_PER_RUN = 2
_MAX_SURVEY_REFRESH_PER_RUN = 2


def _state_path(root: Path) -> Path:
    return root / WORKSPACE_APP_FOLDER / _STATE_FILE


def _load_attempts(root: Path) -> dict[str, int]:
    path = _state_path(root)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    attempts = data.get("attempts") if isinstance(data, dict) else None
    if not isinstance(attempts, dict):
        return {}
    return {str(key): int(value) for key, value in attempts.items() if isinstance(value, (int, float))}


def _save_attempts(root: Path, attempts: dict[str, int]) -> None:
    path = _state_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps({"attempts": attempts}, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)
    except OSError as exc:
        logger.warning(f"[pending_auto] 保存自动处理状态失败: {exc}")


def _bump(attempts: dict[str, int], key: str) -> None:
    attempts[key] = attempts.get(key, 0) + 1


def _auto_confirm_links() -> int:
    from utils.link_indexer import confirm_all_links

    try:
        return int(confirm_all_links().get("confirmed") or 0)
    except Exception as exc:
        logger.warning(f"[pending_auto] 自动确认链接失败: {exc}")
        return 0


def _auto_resolve_topics(workspace: str) -> int:
    from utils.topic.assigner import auto_resolve_pending_topics

    try:
        return int(auto_resolve_pending_topics(workspace).get("resolved") or 0)
    except Exception as exc:
        logger.warning(f"[pending_auto] 自动归档主题失败: {exc}")
        return 0


def _auto_retry_convert_failures(root: Path, attempts: dict[str, int], converter) -> int:
    if converter is None:
        return 0
    from sidecar.convert_failures import load_convert_failures

    retried = 0
    seen: set[str] = set()
    for failure in load_convert_failures():
        rel = (failure.get("file") or "").strip()
        if not rel:
            continue
        full = Path(rel) if Path(rel).is_absolute() else root / rel
        if not full.exists():
            continue
        resolved = str(full.resolve())
        if resolved in seen:
            continue
        seen.add(resolved)
        key = f"convert:{resolved}"
        if attempts.get(key, 0) >= _MAX_FAILURE_ATTEMPTS:
            continue
        _bump(attempts, key)
        retried += 1
        try:
            converter.convert_batch(
                [str(full)],
                str(root / NOTES_FOLDER),
                raw_path=str(root / RAW_FOLDER),
            )
        except Exception as exc:
            logger.warning(f"[pending_auto] 自动重试转换失败 {rel}: {exc}")
    return retried


def _auto_retry_cascade_failures(
    attempts: dict[str, int],
    send_response: Callable[[dict], None] | None = None,
) -> int:
    if not (config.ai_enabled and config.ai_compile_enabled and config.api_key):
        return 0
    from sidecar.cascade_runner import load_cascade_failures, run_cascade_survey_update

    retried = 0
    for failure in load_cascade_failures():
        if retried >= _MAX_CASCADE_PER_RUN:
            break
        topic = (failure.get("topic") or "").strip()
        if not topic:
            continue
        key = f"cascade:{topic}"
        if attempts.get(key, 0) >= _MAX_FAILURE_ATTEMPTS:
            continue
        _bump(attempts, key)
        retried += 1
        try:
            run_cascade_survey_update(topic, send_response=send_response)
        except Exception as exc:
            logger.warning(f"[pending_auto] 自动重试综述失败 {topic}: {exc}")
    return retried


def _auto_retry_stale_surveys(
    root: Path,
    attempts: dict[str, int],
    send_response: Callable[[dict], None] | None = None,
) -> int:
    if not (config.ai_enabled and config.ai_compile_enabled and config.api_key):
        return 0
    from sidecar.cascade_runner import run_cascade_survey_update
    from sidecar.kb_lint import load_lint_report

    stale_topics: list[str] = []
    seen: set[str] = set()
    for issue in load_lint_report(str(root)).get("issues") or []:
        if (issue.get("kind") or "") != "stale_survey":
            continue
        topic = (issue.get("topic") or "").strip()
        if not topic or topic in seen:
            continue
        seen.add(topic)
        stale_topics.append(topic)

    retried = 0
    for topic in stale_topics:
        if retried >= _MAX_SURVEY_REFRESH_PER_RUN:
            break
        key = f"survey:{topic}"
        if attempts.get(key, 0) >= _MAX_FAILURE_ATTEMPTS:
            continue
        _bump(attempts, key)
        retried += 1
        try:
            result = run_cascade_survey_update(topic, send_response=send_response)
            if isinstance(result, dict) and result.get("success") and not result.get("skipped"):
                attempts.pop(key, None)
        except Exception as exc:
            logger.warning(f"[pending_auto] 自动重写综述失败 {topic}: {exc}")
    return retried


def _auto_retry_ingest(
    attempts: dict[str, int],
    retry_ingest: Callable[[], object] | None,
) -> int:
    if retry_ingest is None or not config.ingest_auto_enabled:
        return 0
    from sidecar.ingest_pipeline import load_ingest_state

    state = load_ingest_state()
    if state.get("status") not in {"failed", "interrupted"}:
        return 0
    key = f"ingest:{state.get('updated_at') or state.get('ts') or ''}"
    if attempts.get(key, 0) >= 1:
        return 0
    _bump(attempts, key)
    try:
        retry_ingest()
    except Exception as exc:
        logger.warning(f"[pending_auto] 自动重试入库失败: {exc}")
        return 0
    return 1


def _prune_attempts(root: Path, attempts: dict[str, int]) -> None:
    """删除已经不在失败队列里的计数，避免状态文件长期膨胀。"""
    from sidecar.cascade_runner import load_cascade_failures
    from sidecar.convert_failures import load_convert_failures
    from sidecar.ingest_pipeline import load_ingest_state
    from sidecar.kb_lint import load_lint_report

    live: set[str] = set()
    for failure in load_convert_failures():
        rel = (failure.get("file") or "").strip()
        if rel:
            full = Path(rel) if Path(rel).is_absolute() else root / rel
            live.add(f"convert:{full.resolve()}")
    for failure in load_cascade_failures():
        topic = (failure.get("topic") or "").strip()
        if topic:
            live.add(f"cascade:{topic}")
    for issue in load_lint_report(str(root)).get("issues") or []:
        if (issue.get("kind") or "") == "stale_survey":
            topic = (issue.get("topic") or "").strip()
            if topic:
                live.add(f"survey:{topic}")
    state = load_ingest_state()
    live.add(f"ingest:{state.get('updated_at') or state.get('ts') or ''}")

    for key in list(attempts):
        if key.startswith(("convert:", "cascade:", "survey:", "ingest:")) and key not in live:
            attempts.pop(key, None)


def auto_resolve_pending(
    workspace: str | None = None,
    *,
    converter=None,
    retry_ingest: Callable[[], object] | None = None,
    send_response: Callable[[dict], None] | None = None,
) -> dict[str, int]:
    """执行一轮收件箱全自动处理，返回各类处理数量。"""
    ws = workspace or config.workspace_path
    if not ws or not config.pending_auto_enabled:
        return {"skipped": 1}
    root = Path(ws)
    if not root.exists():
        return {"skipped": 1}

    attempts = _load_attempts(root)
    stats = {
        "links": _auto_confirm_links(),
        "topics": _auto_resolve_topics(ws),
        "convert_retries": _auto_retry_convert_failures(root, attempts, converter),
        "cascade_retries": _auto_retry_cascade_failures(attempts, send_response),
        "survey_refreshes": _auto_retry_stale_surveys(root, attempts, send_response),
        "ingest_retries": _auto_retry_ingest(attempts, retry_ingest),
    }
    _prune_attempts(root, attempts)
    _save_attempts(root, attempts)
    return stats
