"""图谱扩展召回（Stage B）：命中对象的一跳语义邻居 → 邻居所在文档的补充候选。

与 LightRAG 相同的挂点：只往候选池里补条目，排序仍由既有的 MMR / 精排 /
动态 top_k 决定。依赖语义库（实体 / 概念 / 关系 / 提及），库缺失、未编译或
任何查询异常时静默返回空列表，不阻塞主检索链路。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from sidecar.semantic.store import SemanticStore

_MAX_FOCUS_OBJECTS = 4
_MAX_RELATIONS = 10
_MAX_DOCUMENTS = 3
_PER_DOCUMENT = 2
# 扩展候选的基准分：高于弱命中、低于强原文命中，保证能进候选池参与精排，
# 但不会直接顶掉原文证据。最终去留由 MMR 与 cross-encoder 决定。
_BASE_SCORE = 0.45
_MAX_SCORE_BOOST = 0.1


def _focus_objects(workspace: str, question: str, topics, tags) -> list[dict]:
    from sidecar.rag.object_context import retrieve_object_context

    return retrieve_object_context(
        workspace,
        question,
        topics=topics,
        tags=tags,
        limit=_MAX_FOCUS_OBJECTS,
    )


def _neighbor_documents(
    conn: sqlite3.Connection,
    focus_keys: set[tuple[str, str]],
    relations: list[dict],
    existing_paths: set[str],
) -> list[tuple[str, float]]:
    """邻居对象所在文档，按关系置信度累加排序并截断。"""
    weights: dict[tuple[str, str], float] = {}
    for relation in relations:
        for kind, object_id in (
            (relation.get("source_kind"), relation.get("source_id")),
            (relation.get("target_kind"), relation.get("target_id")),
        ):
            key = (str(kind or ""), str(object_id or ""))
            if not key[1] or key in focus_keys:
                continue
            weights[key] = max(weights.get(key, 0.0), float(relation.get("confidence") or 0.0))
    if not weights:
        return []

    clauses = " OR ".join(["(m.object_kind = ? AND m.object_id = ?)"] * len(weights))
    args = [value for key in weights for value in key]
    rows = conn.execute(
        f"""SELECT DISTINCT d.path AS path, m.object_kind AS kind, m.object_id AS oid
            FROM semantic_mentions m
            JOIN blocks b ON b.id = m.block_id
            JOIN documents d ON d.id = b.document_id
            WHERE {clauses}""",
        args,
    ).fetchall()

    scores: dict[str, float] = {}
    for row in rows:
        path = row["path"] or ""
        if not path or path in existing_paths:
            continue
        scores[path] = scores.get(path, 0.0) + weights[(row["kind"], row["oid"])]
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return ordered[:_MAX_DOCUMENTS]


def expand_graph_candidates(
    workspace: str,
    question: str,
    query_dense: list[float],
    *,
    existing_paths: set[str] | None = None,
    topics: list | None = None,
    tags: list | None = None,
    query_text: str = "",
) -> list[dict]:
    """Return extra chunks from documents holding 1-hop semantic neighbours."""
    if not workspace or not question or not query_dense:
        return []
    existing = {path for path in (existing_paths or set()) if path}
    try:
        store = SemanticStore(workspace)
        if not store.path.exists():
            return []
        focus = _focus_objects(workspace, question, topics, tags)
        if not focus:
            return []
        from sidecar.rag.relation_context import retrieve_relation_context

        relations = retrieve_relation_context(workspace, focus, limit=_MAX_RELATIONS)
        if not relations:
            return []
        focus_keys = {
            (str(item.get("object_kind") or ""), str(item.get("object_id") or ""))
            for item in focus
            if item.get("object_id")
        }
        with store.connect() as conn:
            documents = _neighbor_documents(conn, focus_keys, relations, existing)
        if not documents:
            return []

        from sidecar.rag.index import hybrid_search

        items: list[dict] = []
        for path, weight in documents:
            hits = hybrid_search(
                workspace,
                query_dense=query_dense,
                query_text=query_text,
                top_k=_PER_DOCUMENT,
                file_paths=[path],
            )
            score = round(min(1.0, _BASE_SCORE + _MAX_SCORE_BOOST * weight), 4)
            for hit in hits:
                if not isinstance(hit, dict) or not (hit.get("content") or "").strip():
                    continue
                hit["source_type"] = "semantic_graph"
                hit["source_label"] = hit.get("source_label") or f"语义关联·{Path(path).name}"
                hit["graph_reason"] = "relation_expand"
                hit["score"] = score
                items.append(hit)
        return items
    except Exception:
        # Graph expansion is additive; a broken semantic DB must never break
        # the main retrieval path.
        return []
