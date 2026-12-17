"""语义关系导航查询：邻居与两节点最短路（PRD §10.3 查询闸门）。

全部只读；不触发编译、LLM 或索引重建。边方向仅用于展示，最短路按无向
遍历，并返回每一跳的实际方向，供前端画箭头或淡化处理。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sidecar.semantic.relation_types import (
    RELATION_TYPE_CODES,
    SHORTEST_PATH_RELATION_TYPES,
)
from sidecar.semantic.store import SemanticStore

_MAX_DEPTH = 5
_MAX_NEIGHBORS = 300


def _clamp(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _filter_types(raw: Any, allowed: frozenset[str]) -> list[str]:
    if not isinstance(raw, (list, tuple, set)):
        return sorted(allowed)
    picked = {str(item) for item in raw if str(item) in allowed}
    return sorted(picked)


def _labels(conn, ids: list[str]) -> dict[str, dict[str, Any]]:
    """对象/文档 id → {kind, name, path}；按实体、概念、文档顺序覆盖。"""
    if not ids:
        return {}
    placeholders = ",".join("?" * len(ids))
    labels: dict[str, dict[str, Any]] = {}
    for row in conn.execute(
        f"SELECT id, canonical_name FROM entities WHERE id IN ({placeholders})", ids
    ).fetchall():
        labels[row["id"]] = {"kind": "entity", "name": row["canonical_name"], "path": ""}
    for row in conn.execute(
        f"SELECT id, canonical_name FROM concepts WHERE id IN ({placeholders})", ids
    ).fetchall():
        labels[row["id"]] = {"kind": "concept", "name": row["canonical_name"], "path": ""}
    for row in conn.execute(
        f"SELECT id, path, title FROM documents WHERE id IN ({placeholders})", ids
    ).fetchall():
        labels[row["id"]] = {
            "kind": "doc",
            "name": row["title"] or Path(row["path"]).stem,
            "path": row["path"],
        }
    return labels


def get_neighbors(
    store: SemanticStore,
    *,
    object_id: str,
    relation_types: Any = None,
    include_pending: bool = True,
    limit: int = 100,
) -> dict[str, Any]:
    """一跳邻居（全部 14 类，pending 默认保留并标记）。"""
    if not object_id:
        return {"success": False, "message": "缺少对象 ID"}
    limit = _clamp(limit, 100, 1, _MAX_NEIGHBORS)
    types = _filter_types(relation_types, RELATION_TYPE_CODES)
    if not types:
        return {"success": True, "neighbors": [], "meta": {"object_id": object_id, "count": 0}}
    placeholders = ",".join("?" * len(types))
    status_sql = "r.edge_status != 'rejected'" if include_pending else "r.edge_status = 'active'"
    with store.connect() as conn:
        rows = conn.execute(
            f"""
            WITH nb AS (
                SELECT r.id AS relation_id, r.source_id, r.target_id, r.relation_type,
                       r.confidence, r.edge_status, r.origin, r.evidence_text, r.block_id,
                       CASE WHEN r.source_id = ? THEN r.target_id ELSE r.source_id END AS neighbor_id,
                       CASE WHEN r.source_id = ? THEN 'out' ELSE 'in' END AS direction
                FROM relations r
                WHERE r.relation_type IN ({placeholders})
                  AND {status_sql}
                  AND (r.source_id = ? OR r.target_id = ?)
            )
            SELECT * FROM nb
            ORDER BY nb.confidence DESC, nb.neighbor_id
            """,
            [object_id, object_id, *types, object_id, object_id],
        ).fetchall()
        labels = _labels(conn, sorted({row["neighbor_id"] for row in rows}))

    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        neighbor_id = row["neighbor_id"]
        label = labels.get(neighbor_id, {"kind": "unknown", "name": neighbor_id, "path": ""})
        entry = grouped.get(neighbor_id)
        if entry is None:
            entry = {
                "id": neighbor_id,
                "kind": label["kind"],
                "name": label["name"],
                "path": label["path"],
                "relations": [],
            }
            grouped[neighbor_id] = entry
        entry["relations"].append(
            {
                "relation_id": row["relation_id"],
                "relation_type": row["relation_type"],
                "direction": row["direction"],
                "confidence": row["confidence"],
                "edge_status": row["edge_status"],
                "origin": row["origin"],
                "evidence_text": row["evidence_text"],
                "block_id": row["block_id"],
            }
        )
    neighbors = sorted(
        grouped.values(),
        key=lambda item: (-max(rel["confidence"] for rel in item["relations"]), item["name"]),
    )[:limit]
    return {
        "success": True,
        "neighbors": neighbors,
        "meta": {"object_id": object_id, "count": len(neighbors)},
    }


def _hops(conn, node_ids: list[str], types: list[str]) -> list[dict[str, Any]]:
    """按节点序列取每跳置信度最高的 active 边。"""
    placeholders = ",".join("?" * len(types))
    edges: list[dict[str, Any]] = []
    for start, end in zip(node_ids, node_ids[1:], strict=False):
        row = conn.execute(
            f"""
            SELECT source_id, target_id, relation_type, confidence, origin,
                   edge_status, evidence_text, block_id
            FROM relations
            WHERE relation_type IN ({placeholders})
              AND edge_status = 'active'
              AND ((source_id = ? AND target_id = ?) OR (source_id = ? AND target_id = ?))
            ORDER BY confidence DESC
            LIMIT 1
            """,
            [*types, start, end, end, start],
        ).fetchone()
        if row is None:
            return []
        edges.append(
            {
                "source": row["source_id"],
                "target": row["target_id"],
                "from": start,
                "to": end,
                "relation_type": row["relation_type"],
                "forward": row["source_id"] == start,
                "confidence": row["confidence"],
                "origin": row["origin"],
                "edge_status": row["edge_status"],
                "evidence_text": row["evidence_text"],
                "block_id": row["block_id"],
            }
        )
    return edges


def get_shortest_path(
    store: SemanticStore,
    *,
    source_id: str,
    target_id: str,
    max_depth: int = _MAX_DEPTH,
) -> dict[str, Any]:
    """两节点最短路（排除兜底/人工判定类关系，按无向遍历）。"""
    if not source_id or not target_id:
        return {"success": False, "message": "缺少起点或终点 ID"}
    depth = _clamp(max_depth, _MAX_DEPTH, 1, _MAX_DEPTH)
    types = sorted(SHORTEST_PATH_RELATION_TYPES)
    if source_id == target_id:
        with store.connect() as conn:
            labels = _labels(conn, [source_id])
        node = {"id": source_id, **labels.get(source_id, {"kind": "unknown", "name": source_id, "path": ""})}
        return {
            "success": True,
            "path": {"nodes": [node], "edges": [], "length": 0},
        }

    placeholders = ",".join("?" * len(types))
    with store.connect() as conn:
        row = conn.execute(
            f"""
            WITH RECURSIVE edges(a, b, relation_type) AS (
                SELECT source_id, target_id, relation_type
                FROM relations
                WHERE relation_type IN ({placeholders}) AND edge_status = 'active'
                UNION ALL
                SELECT target_id, source_id, relation_type
                FROM relations
                WHERE relation_type IN ({placeholders}) AND edge_status = 'active'
            ),
            walk(node, depth, path) AS (
                SELECT ?, 0, ?
                UNION ALL
                SELECT e.b, w.depth + 1, w.path || '|' || e.b
                FROM walk w
                JOIN edges e ON e.a = w.node
                WHERE w.depth < ?
                  AND instr('|' || w.path || '|', '|' || e.b || '|') = 0
            )
            SELECT path, depth FROM walk
            WHERE node = ?
            ORDER BY depth
            LIMIT 1
            """,
            [*types, *types, source_id, source_id, depth, target_id],
        ).fetchone()
        if row is None:
            return {"success": True, "path": None}
        node_ids = row["path"].split("|")
        labels = _labels(conn, node_ids)
        hops = _hops(conn, node_ids, types)

    nodes = [
        {"id": node_id, **labels.get(node_id, {"kind": "unknown", "name": node_id, "path": ""})}
        for node_id in node_ids
    ]
    return {
        "success": True,
        "path": {"nodes": nodes, "edges": hops, "length": len(hops)},
    }
