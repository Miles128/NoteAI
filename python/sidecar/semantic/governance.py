"""语义关系治理：待确认关系列表与状态流转（PRD §10.3）。

只做 relations 表的状态读写，不改动 Notes 与语义对象本身。
"""

from __future__ import annotations

from typing import Any

from sidecar.semantic.paths import _labels
from sidecar.semantic.relation_types import RELATION_TYPE_CODES
from sidecar.semantic.store import SemanticStore

_MAX_LIMIT = 500
_ALLOWED_STATUS = ("active", "rejected", "pending")


def _clamp(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _filter_types(raw: Any) -> list[str]:
    if not isinstance(raw, (list, tuple, set)):
        return sorted(RELATION_TYPE_CODES)
    return sorted({str(item) for item in raw if str(item) in RELATION_TYPE_CODES})


def list_pending_relations(
    store: SemanticStore,
    *,
    limit: int = 200,
    relation_types: Any = None,
) -> dict[str, Any]:
    """待确认关系（edge_status='pending'），按置信度倒序。"""
    limit = _clamp(limit, 200, 1, _MAX_LIMIT)
    types = _filter_types(relation_types)
    if not types:
        return {"success": True, "items": [], "meta": {"count": 0, "total": 0}}
    placeholders = ",".join("?" * len(types))
    with store.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT r.id, r.source_id, r.target_id, r.relation_type, r.confidence,
                   r.origin, r.evidence_text, r.block_id, r.edge_status,
                   d.path AS doc_path, d.title AS doc_title
            FROM relations r
            LEFT JOIN blocks b ON b.id = r.block_id
            LEFT JOIN documents d ON d.id = b.document_id
            WHERE r.edge_status = 'pending'
              AND r.relation_type IN ({placeholders})
            ORDER BY r.confidence DESC, r.id
            LIMIT ?
            """,
            [*types, limit],
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) AS cnt FROM relations WHERE edge_status = 'pending'").fetchone()["cnt"]
        ids = sorted({row["source_id"] for row in rows} | {row["target_id"] for row in rows})
        labels = _labels(conn, ids)

    items: list[dict[str, Any]] = []
    for row in rows:
        source = labels.get(row["source_id"], {"kind": "unknown", "name": row["source_id"], "path": ""})
        target = labels.get(row["target_id"], {"kind": "unknown", "name": row["target_id"], "path": ""})
        items.append(
            {
                "id": row["id"],
                "relation_type": row["relation_type"],
                "confidence": row["confidence"],
                "origin": row["origin"],
                "edge_status": row["edge_status"],
                "evidence_text": row["evidence_text"] or "",
                "block_id": row["block_id"] or "",
                "doc_path": row["doc_path"] or "",
                "doc_title": row["doc_title"] or "",
                "source": {
                    "id": row["source_id"],
                    "kind": source["kind"],
                    "name": source["name"],
                },
                "target": {
                    "id": row["target_id"],
                    "kind": target["kind"],
                    "name": target["name"],
                },
            }
        )
    return {"success": True, "items": items, "meta": {"count": len(items), "total": int(total or 0)}}


def update_relation_status(
    store: SemanticStore,
    *,
    relation_id: str,
    status: str,
) -> dict[str, Any]:
    """确认/驳回待确认关系：active | rejected | pending。"""
    if not relation_id:
        return {"success": False, "message": "缺少关系 ID"}
    if status not in _ALLOWED_STATUS:
        return {"success": False, "message": "非法的关系状态"}
    with store.connect() as conn:
        row = conn.execute(
            "SELECT id, source_id, relation_type, target_id, block_id FROM relations WHERE id = ?",
            (relation_id,),
        ).fetchone()
        if row is None:
            return {"success": False, "message": "关系不存在"}
        conn.execute("UPDATE relations SET edge_status = ? WHERE id = ?", (status, relation_id))
        from sidecar.semantic.relation_digest import record_relation_decision

        record_relation_decision(
            conn,
            source_id=str(row["source_id"]),
            relation_type=str(row["relation_type"]),
            target_id=str(row["target_id"]),
            block_id=row["block_id"],
            edge_status=status,
        )
    return {"success": True, "relation_id": relation_id, "status": status}
