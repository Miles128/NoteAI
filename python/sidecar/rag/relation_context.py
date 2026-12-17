"""RAG 关系证据通道：对象层选中节点的一跳类型化关系。

从 ``retrieve_object_context`` 选中的实体/概念出发，只读地取 ``active`` 且
``RAG_EVIDENCE_RELATION_TYPES`` 内的边，连同 ``evidence_text`` 与来源块位置
返回，供 prompt 的【关系证据】段使用。不做递归图遍历、不调 LLM、不触发编译；
``semantic.db`` 缺失、过旧或损坏时静默返回空列表，不影响原问答链路。
"""

from __future__ import annotations

from pathlib import Path

from sidecar.rag.semantic_read import block_locations, focus_object_ids, object_names
from sidecar.semantic.relation_types import (
    RAG_EVIDENCE_RELATION_TYPES,
    RELATION_TYPE_LABELS,
)
from sidecar.semantic.store import SemanticStore

_MAX_RELATIONS = 5
_MAX_EVIDENCE_CHARS = 160
# MENTIONED_IN 的终点是文档而不是对象，对象来源已由【结构化知识】段给出；
# 放进关系证据只会挤占真正的类型化关系配额。
_EXCLUDED_TYPES = frozenset({"MENTIONED_IN"})
_EVIDENCE_TYPES: tuple[str, ...] = tuple(sorted(RAG_EVIDENCE_RELATION_TYPES - _EXCLUDED_TYPES))


def _query_rows(store: SemanticStore, focus_ids: list[str], limit: int) -> list[dict]:
    if not _EVIDENCE_TYPES:
        return []
    type_placeholders = ",".join("?" * len(_EVIDENCE_TYPES))
    id_placeholders = ",".join("?" * len(focus_ids))
    with store.connect() as conn:
        rows = conn.execute(
            f"""SELECT id, source_id, target_id, relation_type, confidence,
                       evidence_text, block_id
                FROM relations
                WHERE relation_type IN ({type_placeholders})
                  AND edge_status = 'active'
                  AND (source_id IN ({id_placeholders}) OR target_id IN ({id_placeholders}))
                ORDER BY confidence DESC, id
                LIMIT ?""",
            [*_EVIDENCE_TYPES, *focus_ids, *focus_ids, limit],
        ).fetchall()
        if not rows:
            return []
        endpoint_ids = sorted({row["source_id"] for row in rows} | {row["target_id"] for row in rows})
        names = object_names(conn, endpoint_ids)
        blocks = block_locations(conn, [row["block_id"] for row in rows if row["block_id"]])
    entries: list[dict] = []
    for row in rows:
        source = names.get(row["source_id"])
        target = names.get(row["target_id"])
        # 端点必须是已入库对象；只有 id 没有名称的边对模型没有意义。
        if not source or not target:
            continue
        block = blocks.get(row["block_id"] or "", {})
        evidence = str(row["evidence_text"] or "").strip() or block.get("content", "").strip()
        if evidence and len(evidence) > _MAX_EVIDENCE_CHARS:
            evidence = evidence[:_MAX_EVIDENCE_CHARS] + "…"
        entries.append(
            {
                "relation_id": row["id"],
                "relation_type": row["relation_type"],
                "relation_label": RELATION_TYPE_LABELS.get(row["relation_type"], row["relation_type"]),
                "source_id": source["id"],
                "source_kind": source["kind"],
                "source_name": source["name"],
                "target_id": target["id"],
                "target_kind": target["kind"],
                "target_name": target["name"],
                "confidence": float(row["confidence"] or 0.0),
                "evidence_text": evidence,
                "block_id": row["block_id"] or "",
                "file_path": block.get("file_path", ""),
                "section_title": block.get("section_title", ""),
                "start_line": block.get("start_line"),
                "end_line": block.get("end_line"),
            }
        )
    return entries


def retrieve_relation_context(
    workspace: str | Path,
    focus_objects: list[dict] | None,
    limit: int = _MAX_RELATIONS,
) -> list[dict]:
    """Return typed 1-hop relations anchored on the given focus objects.

    Each entry carries ``evidence_text`` plus the source block's path/lines so
    the answer can point at a real note. Best-effort: a missing or broken
    semantic DB yields an empty list.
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
        return _query_rows(store, focus_ids, max(1, int(limit)))
    except Exception:
        # Relation evidence is additive; the semantic layer must never break
        # the conversation path.
        return []
