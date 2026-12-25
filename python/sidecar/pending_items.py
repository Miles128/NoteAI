"""Unified pending inbox snapshot: topic pending, lint, merge/topic-merge candidates, entity quality, failures, ingest.

Link suggestions are auto-confirmed by background maintenance when pending_auto_enabled
and are never emitted as Inbox items; link review remains in the semantic workbench links tab.
Semantic materialization failures (``materialize_documents`` best-effort) enter the inbox
as ``semantic_materialize_fail`` so they stay visible and retryable.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from config import config
from config.settings import WORKSPACE_APP_FOLDER
from sidecar.cascade_runner import load_cascade_failures
from sidecar.kb_lint import auto_fix_broken_links, filter_stale_lint_issues, load_lint_report
from utils.atomic_write import atomic_write_text
from utils.topic.pending import load_pending

_TOPIC_MERGE_RESOLUTIONS_FILE = "topic_merge_resolutions.json"

_PRIORITY = {
    "ingest": 0,
    "cascade_fail": 1,
    "convert_fail": 1,
    "semantic_materialize_fail": 1,
    "lint": 2,
    "merge_candidate": 2,
    "topic_merge_candidate": 2,
    "entity_quality": 2,
    "topic": 3,
}

_MAINTENANCE_LOCK = threading.Lock()
_MAINTENANCE_LAST_RUN: dict[str, float] = {}
_MAINTENANCE_INTERVAL_SECONDS = 30.0


def _lint_action(kind: str) -> str:
    if kind == "stale_survey":
        return "refresh_survey"
    if kind == "orphan_topic":
        return "assign_topic"
    if kind in ("duplicate_content", "near_duplicate"):
        return "review_duplicate"
    if kind == "broken_link":
        return "open_file"
    if kind == "misplaced_note":
        return "assign_topic"
    return "none"


def _note_stem(path: str) -> str:
    return Path(path).stem if path else ""


def _topic_merge_key(topics: list[str]) -> str:
    return "|".join(sorted(topics))


def _topic_merge_resolutions_path(root: Path) -> Path:
    return root / WORKSPACE_APP_FOLDER / _TOPIC_MERGE_RESOLUTIONS_FILE


def is_topic_merge_resolved(root: Path, topics: list[str]) -> bool:
    path = _topic_merge_resolutions_path(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(data, dict) and bool(data.get(_topic_merge_key(topics)))


def resolve_topic_merge_candidate(root: Path, topics: list[str]) -> bool:
    path = _topic_merge_resolutions_path(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data[_topic_merge_key(topics)] = {"topics": list(topics), "ts": time.time()}
    try:
        atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2))
    except OSError:
        return False
    return True


def _lint_suggestion(
    kind: str,
    *,
    file_path: str = "",
    related_file: str = "",
    topic: str = "",
    suggested_score: float = 0.0,
) -> str:
    if kind in ("duplicate_content", "near_duplicate"):
        left = _note_stem(file_path)
        right = _note_stem(related_file)
        if left and right:
            return f"建议整合《{left}》与《{right}》，保留一篇并标记为已处理"
        return "建议整合重复笔记，保留一篇"
    if kind == "misplaced_note":
        if topic:
            score = f"（相似度 {suggested_score:.0%}）" if suggested_score else ""
            return f"建议移至「{topic}」{score}"
        return "建议移至更匹配的主题"
    if kind == "orphan_topic":
        return "建议为该笔记指定主题并移入对应目录"
    if kind == "stale_survey":
        return "建议重写该主题综述以反映最新笔记"
    if kind == "broken_link":
        return "建议移除无效链接或修正为已有笔记名"
    return ""


def run_pending_cleanups_if_due(
    workspace: str | None = None,
    *,
    interval_seconds: float = _MAINTENANCE_INTERVAL_SECONDS,
    force: bool = False,
) -> bool:
    """Remove stale rows from topic/link queues before building the inbox."""
    ws = workspace or config.workspace_path
    if not ws:
        return False
    root_key = str(Path(ws).resolve())
    with _MAINTENANCE_LOCK:
        now = time.monotonic()
        elapsed = now - _MAINTENANCE_LAST_RUN.get(root_key, float("-inf"))
        if not force and elapsed < max(0.0, interval_seconds):
            return False
        _MAINTENANCE_LAST_RUN[root_key] = now

        try:
            from utils.topic.assigner import sync_all_folder_topics

            sync_all_folder_topics(ws)
        except Exception:
            pass
        try:
            from utils.topic.pending import cleanup_stale_pending

            cleanup_stale_pending()
        except Exception:
            pass
        try:
            from utils.link_indexer import cleanup_stale_links

            cleanup_stale_links()
        except Exception:
            pass
        try:
            from sidecar.convert_failures import cleanup_stale_convert_failures

            cleanup_stale_convert_failures()
        except Exception:
            pass
        try:
            auto_fix_broken_links(ws)
        except Exception:
            pass
        try:
            from sidecar.semantic.relation_digest import run_relation_digest_if_due

            run_relation_digest_if_due(ws, interval_seconds=max(60.0, float(interval_seconds)))
        except Exception:
            pass
    return True


def collect_pending_items(workspace: str | None = None) -> list[dict]:
    ws = workspace or config.workspace_path

    items: list[dict] = []
    topic_files: set[str] = set()

    for p in load_pending():
        rel = p.get("file", "")
        if rel:
            topic_files.add(rel)
        candidates = p.get("candidates", []) or []
        suggestion = (
            f"建议归入候选主题「{candidates[0]}」" if candidates else "未匹配到候选主题，建议手动选择或新建主题"
        )
        items.append(
            {
                "type": "topic",
                "file": rel,
                "title": p.get("title", ""),
                "candidates": candidates,
                "source": p.get("source", ""),
                "action": "resolve_topic",
                "suggestion": suggestion,
            }
        )

    root = Path(ws) if ws else None
    lint_report = load_lint_report(ws)
    issues = lint_report.get("issues") or []
    if root and root.exists():
        issues = filter_stale_lint_issues(issues, root)

    for issue in issues:
        kind = issue.get("kind") or ""
        if kind == "pending_topics":
            continue
        rel = (issue.get("file_path") or "").strip()
        if kind == "orphan_topic" and rel in topic_files:
            continue
        related = (issue.get("related_file") or "").strip()
        suggested_score = float(issue.get("suggested_score") or 0.0)
        items.append(
            {
                "type": "lint",
                "lint_kind": kind,
                "severity": issue.get("severity", "info"),
                "message": issue.get("message", ""),
                "file_path": rel,
                "related_file": related,
                "topic": issue.get("topic", ""),
                "current_topic": issue.get("current_topic", ""),
                "suggested_score": suggested_score,
                "action": _lint_action(kind),
                "suggestion": _lint_suggestion(
                    kind,
                    file_path=rel,
                    related_file=related,
                    topic=str(issue.get("topic") or ""),
                    suggested_score=suggested_score,
                ),
            }
        )

    if root and root.exists():
        from sidecar.duplicate_review import is_merge_group_resolved, load_chunk_similarity_graph

        similarity_graph = load_chunk_similarity_graph(root)
        chunk_by_id = {chunk.get("id"): chunk for chunk in (similarity_graph.get("chunks") or [])}
        for candidate in similarity_graph.get("candidates") or []:
            files = [str(path) for path in (candidate.get("files") or [])]
            if len(files) < 2 or is_merge_group_resolved(root, files):
                continue
            matches = []
            pair_edges: list[dict] = []
            for row in candidate.get("pairs") or []:
                pair_edges.extend(row.get("matches") or [])
            pair_edges = sorted(pair_edges, key=lambda edge: edge.get("similarity", 0.0), reverse=True)[:5]
            for edge in pair_edges:
                left = chunk_by_id.get(edge.get("source")) or {}
                right = chunk_by_id.get(edge.get("target")) or {}
                matches.append(
                    {
                        "similarity": edge.get("similarity", 0.0),
                        "left": (left.get("content") or "")[:60],
                        "right": (right.get("content") or "")[:60],
                    }
                )
            primary_title = _note_stem(files[0])
            suggested_title = f"{primary_title}（整合）" if primary_title else ""
            suggestion = f"建议以《{primary_title}》为主稿整合其余 {len(files) - 1} 篇"
            if suggested_title:
                suggestion += f"，标题《{suggested_title}》"
            items.append(
                {
                    "type": "merge_candidate",
                    "files": files,
                    "primary_file": files[0],
                    "suggested_title": suggested_title,
                    "score": candidate.get("score", 0.0),
                    "content_score": candidate.get("content_score", 0.0),
                    "title_score": candidate.get("title_score", 0.0),
                    "topic_score": candidate.get("topic_score", 0.0),
                    "coverage": candidate.get("coverage", 0.0),
                    "reason": candidate.get("reason", "semantic"),
                    "matches": matches,
                    "action": "review_merge_group",
                    "suggestion": suggestion,
                }
            )

    if root and root.exists():
        try:
            from sidecar.semantic.store import SemanticStore

            store = SemanticStore(root)
            if store.path.exists():
                with store.connect() as conn:
                    rows = conn.execute(
                        """SELECT id, payload_json, reason FROM review_queue
                           WHERE item_kind = 'entity_quality' AND status = 'pending'
                           ORDER BY created_at DESC"""
                    ).fetchall()
                for row in rows:
                    payload = json.loads(row["payload_json"] or "{}")
                    items.append(
                        {
                            "type": "entity_quality",
                            "id": row["id"],
                            "message": payload.get("entity_name") or row["reason"],
                            "reason": row["reason"],
                            "rule": payload.get("rule", ""),
                            "entity_id": payload.get("entity_id", ""),
                            "action": "open_entity_quality",
                            "suggestion": "建议在语义工作台复核该实体，合并别名或规范实体信息",
                        }
                    )
        except Exception:
            pass
        for candidate in similarity_graph.get("topic_candidates") or []:
            topics = [str(topic) for topic in (candidate.get("topics") or [])]
            if len(topics) != 2:
                continue
            from config.constants import TOPIC_SEP

            if not all(
                (root / config.NOTES_FOLDER / Path(*[part.strip() for part in topic.split(TOPIC_SEP)])).is_dir()
                for topic in topics
            ):
                continue
            if is_topic_merge_resolved(root, topics):
                continue
            suggested_name = min(topics, key=lambda name: (len(name), name))
            items.append(
                {
                    "type": "topic_merge_candidate",
                    "topics": topics,
                    "suggested_name": suggested_name,
                    "score": candidate.get("score", 0.0),
                    "name_score": candidate.get("name_score", 0.0),
                    "content_score": candidate.get("content_score", 0.0),
                    "action": "review_topic_merge",
                    "suggestion": f"建议将「{topics[0]}」与「{topics[1]}」合并为「{suggested_name}」",
                }
            )

    for fail in load_cascade_failures():
        topic = (fail.get("topic") or "").strip()
        if not topic:
            continue
        items.append(
            {
                "type": "cascade_fail",
                "topic": topic,
                "error": fail.get("error", ""),
                "ts": fail.get("ts", 0),
                "action": "retry_cascade",
                "suggestion": "自动重试未成功，建议检查 AI 配置后手动重试，或忽略该主题",
            }
        )

    from sidecar.convert_failures import load_convert_failures

    for fail in load_convert_failures():
        path = (fail.get("file") or "").strip()
        if not path:
            continue
        if root and root.exists():
            full = root / path if not Path(path).is_absolute() else Path(path)
            if not full.exists():
                continue
        items.append(
            {
                "type": "convert_fail",
                "file": path,
                "error": fail.get("error", ""),
                "ts": fail.get("ts", 0),
                "action": "retry_convert",
                "suggestion": "自动重试未成功，建议检查源文件是否完整后手动重试，或忽略",
            }
        )

    from sidecar.semantic_materialize_failures import load_semantic_materialize_failures

    for fail in load_semantic_materialize_failures(ws):
        kind = (fail.get("kind") or "").strip()
        if not kind:
            continue
        target_id = (fail.get("target_id") or "").strip()
        items.append(
            {
                "type": "semantic_materialize_fail",
                "target_kind": kind,
                "target_id": target_id,
                "error": fail.get("error", ""),
                "ts": fail.get("ts", 0),
                "action": "retry_semantic_materialize",
                "suggestion": "语义派生页物化失败（上一版页面已保留），建议检查后手动重试，或忽略",
            }
        )

    from sidecar.ingest_pipeline import load_ingest_state

    ingest = load_ingest_state()
    if ingest.get("status") in {"running", "cancelled", "failed", "interrupted"}:
        items.append(
            {
                "type": "ingest",
                "status": ingest.get("status"),
                "stage": ingest.get("stage", ""),
                "message": ingest.get("message", ""),
                "progress": ingest.get("progress"),
                "action": "retry_ingest" if ingest.get("status") != "running" else "none",
                "ts": ingest.get("updated_at", 0),
                "suggestion": "建议点击重试重新入库" if ingest.get("status") != "running" else "",
            }
        )

    for item in items:
        item_type = item.get("type")
        item["priority"] = _PRIORITY.get(item_type, 9) if isinstance(item_type, str) else 9
    return sorted(items, key=lambda item: (item["priority"], -float(item.get("ts") or 0)))
