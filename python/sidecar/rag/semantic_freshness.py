"""语义库新鲜度探针：问答检索元信息里的语义层状态。

只读且 best-effort：返回 schema 版本是否落后、最近编译时间与文档数，
供前端提示「语义库需要重编译」。任何异常都退化为不可用状态，绝不阻塞
问答主链路。
"""

from __future__ import annotations

from pathlib import Path

from sidecar.semantic.store import SCHEMA_VERSION, SemanticStore


def semantic_freshness(workspace: str | Path | None) -> dict:
    """Return semantic-layer freshness metadata (never raises)."""
    if not workspace:
        return {"available": False, "stale": True, "reason": "no_workspace"}
    try:
        store = SemanticStore(workspace)
        if not store.path.exists():
            return {"available": False, "stale": True, "reason": "no_store"}
        with store.connect() as conn:
            version_row = conn.execute(
                "SELECT value FROM schema_meta WHERE key = 'schema_version'"
            ).fetchone()
            document_row = conn.execute(
                "SELECT count(*) AS total, max(compiled_at) AS last FROM documents"
            ).fetchone()
    except Exception:
        # Legacy or partially written databases may lack tables/columns.
        return {"available": True, "stale": True, "reason": "unreadable"}

    raw_version = str(version_row["value"]) if version_row is not None else ""
    stored_version = int(raw_version) if raw_version.isdigit() else None
    documents = int(document_row["total"] or 0) if document_row is not None else 0
    last_compiled_at = document_row["last"] if document_row is not None else None

    if stored_version is None:
        reason = "schema_unknown"
    elif stored_version != SCHEMA_VERSION:
        reason = "schema_outdated"
    elif documents == 0:
        reason = "empty"
    else:
        reason = ""
    return {
        "available": True,
        "schema_version": stored_version,
        "schema_version_latest": SCHEMA_VERSION,
        "documents": documents,
        "last_compiled_at": last_compiled_at,
        "stale": bool(reason),
        "reason": reason,
    }
