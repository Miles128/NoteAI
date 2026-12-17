"""ObjectsStore mixin: structural MENTIONED_IN edge rebuild."""

from __future__ import annotations

from sidecar.semantic.ids import stable_id
from sidecar.semantic.store_base import SemanticStoreBase


class ObjectRelationMixin(SemanticStoreBase):
    """重建受影响文档的结构边（对象 → 文档的 MENTIONED_IN）。

    不定义 ``__init__``；连接由 ``SemanticStoreBase`` 提供，``ObjectsStore``
    通过 MRO 组合这些方法。
    """

    def rebuild_document_relations(self, document_ids: set[str]) -> None:
        """重建受影响文档的结构边。

        MENTIONED_IN：对象 → 文档，按文档整体重建（对象在该文档的所有
        mention 收敛为一条边，origin='rule'，不带 block_id）。

        对象之间的无差别「相关」兜底边已下线：图谱里只保留 LLM 抽取的类型化
        关系与人工确认的关系，共现事实不再单独建边。
        """
        if not document_ids:
            return
        placeholders = ",".join("?" for _ in document_ids)
        ids = tuple(sorted(document_ids))
        with self.connect() as conn:
            # 先清掉本批文档的 MENTIONED_IN，再按当前 mentions 重建；对象
            # 全部消失时也不会留下过期边。
            conn.executemany(
                "DELETE FROM relations WHERE relation_type = 'MENTIONED_IN' AND target_id = ?",
                ((doc_id,) for doc_id in ids),
            )
            rows = conn.execute(
                f"""SELECT m.object_kind AS kind, m.object_id AS id, b.document_id AS doc,
                           b.id AS block_id
                    FROM semantic_mentions m
                    JOIN blocks b ON b.id = m.block_id
                    WHERE b.document_id IN ({placeholders})
                      AND m.object_kind IN ('entity', 'concept')
                      AND (EXISTS (SELECT 1 FROM entities e WHERE e.id = m.object_id AND e.status = 'active')
                           OR EXISTS (SELECT 1 FROM concepts c WHERE c.id = m.object_id AND c.status = 'active'))""",
                ids,
            ).fetchall()
            for row in rows:
                conn.execute(
                    """INSERT INTO relations(
                           id, source_id, relation_type, target_id, confidence,
                           evidence_id, block_id, origin, edge_status, evidence_text
                       ) VALUES(?, ?, 'MENTIONED_IN', ?, 1.0, NULL, NULL, 'rule', 'active', '')
                       ON CONFLICT(id) DO NOTHING""",
                    (
                        stable_id("relation", "mentioned_in", row["doc"], row["id"], "MENTIONED_IN"),
                        row["id"],
                        row["doc"],
                    ),
                )
