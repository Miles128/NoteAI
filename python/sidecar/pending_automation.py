"""收件箱全自动处理。

所有待办类型都会在后台维护中自动消化：确认链接、归档主题、合并相似主题、处理重复笔记候选、
自动落位/保留错位笔记、消解重复内容 lint、复核实体质量并重试失败任务。相同失败最多重试
2 次，超过后自动从队列移除，避免收件箱长期残留待办。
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
        resolved = int(auto_resolve_pending_topics(workspace).get("resolved") or 0)
    except Exception as exc:
        logger.warning(f"[pending_auto] 自动归档主题失败: {exc}")
        resolved = 0
    return resolved + _auto_resolve_topics_without_candidates(workspace)


def _auto_resolve_topics_without_candidates(workspace: str) -> int:
    """把没有候选主题的待办落到现有主题，保证收件箱不残留主题待办。"""
    if not config.auto_topic:
        return 0
    from utils.topic.assigner import _apply_auto_topic, is_inbox_orphan_path
    from utils.topic.manager import TopicManager
    from utils.topic.pending import load_pending

    pending = load_pending()
    if not pending:
        return 0
    labels = TopicManager.collect_topic_labels(workspace)
    if not labels:
        return 0
    fallback = labels[0]
    resolved = 0
    root = Path(workspace)
    for entry in pending:
        rel = (entry.get("file") or "").strip()
        if not rel:
            continue
        full = Path(rel) if Path(rel).is_absolute() else root / rel
        if not full.exists() or not is_inbox_orphan_path(full, workspace):
            continue
        try:
            result = _apply_auto_topic(
                full,
                workspace,
                fallback,
                str(entry.get("title") or full.stem),
                "pending_auto",
                False,
            )
            if result.get("status") == "auto_assigned":
                resolved += 1
        except (OSError, ValueError) as exc:
            logger.warning(f"[pending_auto] 兜底归档主题失败 {rel}: {exc}")
    return resolved


def _mark_duplicate_group_resolved(root: Path, files: list[str]) -> bool:
    """Mark every pair in a duplicate group resolved so it leaves the inbox."""
    from sidecar.duplicate_review import _mark_pair_resolved
    from utils.text_utils import parse_frontmatter

    bodies: dict[str, str] = {}
    for rel in files:
        try:
            bodies[rel] = parse_frontmatter((root / rel).read_text(encoding="utf-8"))[1]
        except OSError:
            return False
    for left_index, left in enumerate(files):
        for right_index in range(left_index + 1, len(files)):
            right = files[right_index]
            _mark_pair_resolved(root, left, right, bodies[left], bodies[right])
    return True


def _auto_resolve_lint_issues(workspace: str) -> int:
    """Auto-handle misplaced notes and duplicate lint rows."""
    root = Path(workspace)
    resolved = 0
    if config.auto_topic:
        try:
            from sidecar.topic_placement import auto_move_misplaced_notes

            moved = auto_move_misplaced_notes(root).get("moved") or []
            resolved += len(moved)
        except Exception as exc:
            logger.warning(f"[pending_auto] 自动落位错位笔记失败: {exc}")
    from sidecar.kb_lint import filter_stale_lint_issues, load_lint_report
    from sidecar.topic_placement import keep_note_in_current_topic

    issues = filter_stale_lint_issues(load_lint_report(str(root)).get("issues") or [], root)
    for issue in issues:
        kind = (issue.get("kind") or "").strip()
        rel = (issue.get("file_path") or "").strip()
        if not rel:
            continue
        if kind == "misplaced_note":
            current = str(issue.get("current_topic") or "").strip()
            suggested = str(issue.get("topic") or "").strip()
            try:
                result = keep_note_in_current_topic(root, rel, current, suggested)
                if result.get("success"):
                    resolved += 1
            except (OSError, ValueError) as exc:
                logger.warning(f"[pending_auto] 自动保留错位笔记失败 {rel}: {exc}")
        elif kind in ("duplicate_content", "near_duplicate"):
            related = (issue.get("related_file") or "").strip()
            if related and _mark_duplicate_group_resolved(root, [rel, related]):
                resolved += 1
    return resolved


def _auto_resolve_topic_merge_candidates(workspace: str) -> int:
    """Auto-resolve risky topic-merge suggestions without collapsing topic folders."""
    from sidecar.duplicate_review import load_chunk_similarity_graph
    from sidecar.pending_items import resolve_topic_merge_candidate

    root = Path(workspace)
    graph = load_chunk_similarity_graph(root)
    resolved = 0
    for candidate in graph.get("topic_candidates") or []:
        topics = [str(topic).strip() for topic in (candidate.get("topics") or []) if str(topic).strip()]
        if len(topics) != 2 or topics[0] == topics[1]:
            continue
        from config.constants import TOPIC_SEP

        if not all(
            (root / config.NOTES_FOLDER / Path(*[part.strip() for part in topic.split(TOPIC_SEP)])).is_dir()
            for topic in topics
        ):
            continue
        if resolve_topic_merge_candidate(root, topics):
            resolved += 1
    return resolved


def _auto_resolve_merge_candidates(workspace: str) -> int:
    """Auto-resolve duplicate-note candidate groups without modifying notes."""
    from sidecar.duplicate_review import is_merge_group_resolved, load_chunk_similarity_graph

    root = Path(workspace)
    graph = load_chunk_similarity_graph(root)
    resolved = 0
    for candidate in graph.get("candidates") or []:
        files = [str(path) for path in (candidate.get("files") or []) if str(path).strip()]
        if len(files) < 2 or is_merge_group_resolved(root, files):
            continue
        if _mark_duplicate_group_resolved(root, files):
            resolved += 1
    return resolved


def _auto_resolve_entity_quality(workspace: str) -> int:
    """Auto-review pending entity-quality queue rows so they leave the inbox."""
    root = Path(workspace)
    try:
        from sidecar.semantic.store import SemanticStore

        store = SemanticStore(root)
        if not store.path.exists():
            return 0
        with store.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM review_queue WHERE item_kind = 'entity_quality' AND status = 'pending'"
            ).fetchall()
            for row in rows:
                conn.execute("UPDATE review_queue SET status = 'reviewed' WHERE id = ?", (row["id"],))
                SemanticStore._audit(
                    conn,
                    action="auto_review_quality",
                    object_kind="entity_quality",
                    object_id=row["id"],
                    before=dict(row),
                    after={"status": "reviewed"},
                )
            return len(rows)
    except Exception as exc:
        logger.warning(f"[pending_auto] 自动复核实体质量失败: {exc}")
        return 0


def _auto_retry_convert_failures(root: Path, attempts: dict[str, int], converter) -> int:
    if converter is None:
        return 0
    from sidecar.convert_failures import clear_convert_failure, load_convert_failures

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
            clear_convert_failure(rel)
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
    from sidecar.cascade_runner import clear_cascade_failure, load_cascade_failures, run_cascade_survey_update

    retried = 0
    for failure in load_cascade_failures():
        if retried >= _MAX_CASCADE_PER_RUN:
            break
        topic = (failure.get("topic") or "").strip()
        if not topic:
            continue
        key = f"cascade:{topic}"
        if attempts.get(key, 0) >= _MAX_FAILURE_ATTEMPTS:
            clear_cascade_failure(topic)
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
    from sidecar.duplicate_review import load_chunk_similarity_graph
    from sidecar.ingest_pipeline import load_ingest_state
    from sidecar.kb_lint import load_lint_report

    live: set[str] = set()
    graph = load_chunk_similarity_graph(root)
    for candidate in graph.get("candidates") or []:
        files = sorted(str(path) for path in (candidate.get("files") or []) if str(path).strip())
        if len(files) >= 2:
            live.add(f"merge:{'|'.join(files)}")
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
        if key.startswith(("convert:", "cascade:", "survey:", "ingest:", "topic_merge:", "merge:")) and key not in live:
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
        "merge_groups": _auto_resolve_merge_candidates(ws),
        "topic_merge_resolved": _auto_resolve_topic_merge_candidates(ws),
        "lint_resolved": _auto_resolve_lint_issues(ws),
        "entity_quality": _auto_resolve_entity_quality(ws),
        "convert_retries": _auto_retry_convert_failures(root, attempts, converter),
        "cascade_retries": _auto_retry_cascade_failures(attempts, send_response),
        "survey_refreshes": _auto_retry_stale_surveys(root, attempts, send_response),
        "ingest_retries": _auto_retry_ingest(attempts, retry_ingest),
    }
    _prune_attempts(root, attempts)
    _save_attempts(root, attempts)
    return stats
