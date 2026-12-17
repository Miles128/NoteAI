"""有界关系路径：从命中对象出发的 2 跳类型化路径。

与 ``relation_context`` 的 1 跳关系证据互补：1 跳回答「A 和 B 有什么直接关系」，
2 跳路径回答「A 通过 B 连到 C」，用于串联推理、对比与解释。只读、不调 LLM、
不做全图遍历；每个节点最多展开 ``_MAX_DEGREE`` 条边，整次查询最多读
``_MAX_EDGES`` 条边，最多返回 ``_MAX_PATHS`` 条路径。``semantic.db`` 缺失或
异常时静默返回空列表。

路径只作为推理线索：prompt 规则要求不得写成 ``[n]``/``[P1]`` 引用，关键结论
仍须由【可引用原文】支撑。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from sidecar.rag.semantic_read import block_locations, focus_object_ids, object_names
from sidecar.semantic.relation_types import (
    RAG_EVIDENCE_RELATION_TYPES,
    RELATION_TYPE_LABELS,
)
from sidecar.semantic.store import SemanticStore

_MAX_DEGREE = 8
_MAX_EDGES = 40
_MAX_PATHS = 3
_MAX_EVIDENCE_CHARS = 120
# RELATED_TO 是兜底共现边，MENTIONED_IN 的终点是文档；两者都会把路径退化成
# 无信息量的全连接，因此只沿真正的类型化关系行走。
_EXCLUDED_TYPES = frozenset({"MENTIONED_IN", "RELATED_TO"})
_PATH_TYPES: tuple[str, ...] = tuple(sorted(RAG_EVIDENCE_RELATION_TYPES - _EXCLUDED_TYPES))


def _other_endpoint(edge: dict, node_id: str) -> str:
    return edge["target_id"] if edge["source_id"] == node_id else edge["source_id"]


def _incident_edges(conn: sqlite3.Connection, node_ids: list[str], limit: int) -> list[dict]:
    """读取与给定节点相连的 active 类型化边（按置信度降序，受总边数预算约束）。"""
    if not node_ids or not _PATH_TYPES:
        return []
    type_placeholders = ",".join("?" * len(_PATH_TYPES))
    id_placeholders = ",".join("?" * len(node_ids))
    rows = conn.execute(
        f"""SELECT id, source_id, target_id, relation_type, confidence,
                   evidence_text, block_id
            FROM relations
            WHERE relation_type IN ({type_placeholders})
              AND edge_status = 'active'
              AND (source_id IN ({id_placeholders}) OR target_id IN ({id_placeholders}))
            ORDER BY confidence DESC, id
            LIMIT ?""",
        [*_PATH_TYPES, *node_ids, *node_ids, limit],
    ).fetchall()
    return [dict(row) for row in rows]


def _cap_degree(edges: list[dict], node_ids: list[str], cap: int) -> list[dict]:
    """限制每个节点被用于扩展的边数，避免枢纽节点把预算吃光。"""
    counts = dict.fromkeys(node_ids, 0)
    kept: list[dict] = []
    for edge in edges:
        endpoints = [edge["source_id"], edge["target_id"]]
        if any(counts.get(endpoint, 0) >= cap for endpoint in endpoints):
            continue
        kept.append(edge)
        for endpoint in endpoints:
            if endpoint in counts:
                counts[endpoint] += 1
    return kept


def _named_edges(conn: sqlite3.Connection, edges: list[dict]) -> tuple[list[dict], dict[str, dict]]:
    """只保留两端都是已入库对象的边，并返回这些对象的名称表。"""
    endpoint_ids = sorted({edge["source_id"] for edge in edges} | {edge["target_id"] for edge in edges})
    names = object_names(conn, endpoint_ids)
    return [edge for edge in edges if edge["source_id"] in names and edge["target_id"] in names], names


def _build_path(names: dict[str, dict], blocks: dict[str, dict], node_ids: list[str], edges: list[dict]) -> dict:
    nodes = [
        {"id": node_id, "kind": names[node_id]["kind"], "name": names[node_id]["name"]}
        for node_id in node_ids
    ]
    hops: list[dict] = []
    for index, edge in enumerate(edges):
        node_from, node_to = node_ids[index], node_ids[index + 1]
        block = blocks.get(edge.get("block_id") or "", {})
        evidence = str(edge.get("evidence_text") or "").strip() or str(block.get("content") or "").strip()
        if len(evidence) > _MAX_EVIDENCE_CHARS:
            evidence = evidence[:_MAX_EVIDENCE_CHARS] + "…"
        hops.append(
            {
                "relation_id": edge["id"],
                "relation_type": edge["relation_type"],
                "relation_label": RELATION_TYPE_LABELS.get(edge["relation_type"], edge["relation_type"]),
                "from": node_from,
                "to": node_to,
                "forward": edge["source_id"] == node_from,
                "confidence": float(edge["confidence"] or 0.0),
                "evidence_text": evidence,
                "file_path": block.get("file_path", ""),
                "section_title": block.get("section_title", ""),
                "start_line": block.get("start_line"),
                "end_line": block.get("end_line"),
            }
        )
    # 取最弱一跳作为路径置信度：A→B→C 的可信度由最弱的链接决定。
    score = min((hop["confidence"] for hop in hops), default=0.0)
    return {"nodes": nodes, "hops": hops, "length": len(hops), "score": score}


def _query_paths(store: SemanticStore, focus_ids: list[str], limit: int) -> list[dict]:
    with store.connect() as conn:
        first = _cap_degree(
            _incident_edges(conn, focus_ids, _MAX_EDGES),
            focus_ids,
            _MAX_DEGREE,
        )
        first, names = _named_edges(conn, first)
        focus_set = set(focus_ids)
        neighbours = sorted(
            ({edge["source_id"] for edge in first} | {edge["target_id"] for edge in first}) - focus_set
        )
        second = _cap_degree(
            _incident_edges(conn, neighbours, max(1, _MAX_EDGES - len(first))),
            neighbours,
            _MAX_DEGREE,
        )
        second, second_names = _named_edges(conn, second)
        names.update(second_names)
        blocks = block_locations(
            conn, [edge["block_id"] for edge in [*first, *second] if edge.get("block_id")]
        )

    first_by_focus: dict[str, list[dict]] = {focus_id: [] for focus_id in focus_ids}
    for edge in first:
        for endpoint in (edge["source_id"], edge["target_id"]):
            if endpoint in first_by_focus:
                first_by_focus[endpoint].append(edge)
    second_by_node: dict[str, list[dict]] = {}
    for edge in second:
        for endpoint in (edge["source_id"], edge["target_id"]):
            second_by_node.setdefault(endpoint, []).append(edge)

    paths: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for focus_id in focus_ids:
        for edge_in in first_by_focus.get(focus_id, []):
            middle = _other_endpoint(edge_in, focus_id)
            if middle not in names:
                continue
            for edge_out in second_by_node.get(middle, []):
                if edge_out["id"] == edge_in["id"]:
                    continue
                tail = _other_endpoint(edge_out, middle)
                if tail in (focus_id, middle):
                    continue
                # 反向遍历同一链条只算一条路径，避免重复占用配额。
                key = (min(focus_id, tail), middle, max(focus_id, tail))
                if key in seen:
                    continue
                seen.add(key)
                paths.append(_build_path(names, blocks, [focus_id, middle, tail], [edge_in, edge_out]))

    paths.sort(key=lambda item: (-item["score"], [node["name"] for node in item["nodes"]]))
    return paths[: max(1, int(limit))]


def retrieve_relation_paths(
    workspace: str | Path,
    focus_objects: list[dict] | None,
    limit: int = _MAX_PATHS,
) -> list[dict]:
    """Return bounded 2-hop typed relation paths anchored on focus objects.

    Each path carries its nodes plus per-hop ``evidence_text`` and the source
    block's path/lines. Best-effort: a missing or broken semantic DB yields an
    empty list.
    """
    if not workspace:
        return []
    focus_ids = focus_object_ids(focus_objects)
    if not focus_ids:
        return []
    try:
        store = SemanticStore(workspace)
        if not store.path.exists():
            return []
        return _query_paths(store, focus_ids, limit)
    except Exception:
        # Paths are additive context; the semantic layer must never break the
        # conversation path.
        return []
