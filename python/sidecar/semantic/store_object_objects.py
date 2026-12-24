"""ObjectsStore mixin: entity/concept governance (read, purge, merge, delete).

Split out of ``store_objects.ObjectsStore``; the host store supplies the
connection lifecycle and audit helpers via ``SemanticStoreBase``.
"""

from __future__ import annotations

import re

from sidecar.semantic.store_base import SemanticStoreBase
from sidecar.semantic.store_object_names import name_fingerprint


class ObjectCoreMixin(SemanticStoreBase):
    """对象治理：文档对象快照、噪声/孤立清理、重复合并、失效删除。

    不定义 ``__init__``；连接与变更日志辅助方法由 ``SemanticStoreBase`` 提供，
    ``ObjectsStore`` 通过 MRO 组合这些方法。
    """

    def objects_for_document(self, document_id: str) -> list[dict]:
        """Snapshot sourced Entity/Concept identities before a document changes."""
        with self.connect() as conn:
            rows = conn.execute(
                """SELECT DISTINCT m.object_id AS id, m.object_kind AS kind,
                          CASE m.object_kind
                              WHEN 'entity' THEN e.canonical_name
                              ELSE c.canonical_name
                          END AS name
                   FROM semantic_mentions m
                   JOIN blocks b ON b.id = m.block_id
                   LEFT JOIN entities e
                     ON m.object_kind = 'entity' AND e.id = m.object_id
                   LEFT JOIN concepts c
                     ON m.object_kind = 'concept' AND c.id = m.object_id
                   WHERE b.document_id = ?
                     AND m.object_kind IN ('entity', 'concept')
                   ORDER BY m.object_kind, m.object_id""",
                (document_id,),
            ).fetchall()
        return [dict(row) for row in rows if row["name"]]

    def deactivate_noise_objects(self) -> dict:
        """Deactivate stored objects whose names are deterministic noise.

        Covers legacy noise written before the extraction gate existed (file
        names like ``prepare.py``, flag tokens like ``--ar``, heading-number
        prefixes like ``06_四阶十二步法``, merged ``A/B`` names, domain names).
        Rows are kept with ``status='inactive'`` so audit history survives, but
        they stop appearing in workbench lists and aggregated pages.
        """
        from sidecar.semantic.extractor import _is_noise_object_name

        self.initialize()
        stats = {"entities": 0, "concepts": 0}
        with self.connect() as conn:
            for table, kind in (("entities", "entity"), ("concepts", "concept")):
                rows = list(conn.execute(f"SELECT id, canonical_name FROM {table} WHERE status = 'active'"))
                for row in rows:
                    if not _is_noise_object_name(row["canonical_name"]):
                        continue
                    conn.execute(f"UPDATE {table} SET status = 'inactive' WHERE id = ?", (row["id"],))
                    conn.execute(
                        "DELETE FROM semantic_mentions WHERE object_id = ? AND object_kind = ?",
                        (row["id"], kind),
                    )
                    conn.execute(
                        "DELETE FROM relations WHERE source_id = ? OR target_id = ?",
                        (row["id"], row["id"]),
                    )
                    self._record_change(
                        conn,
                        change_kind="deactivated",
                        object_kind=kind,
                        object_id=row["id"],
                        label=row["canonical_name"],
                        detail={"reason": "noise_object_name"},
                    )
                    stats["entities" if kind == "entity" else "concepts"] += 1
            self._trim_change_log(conn)
        return stats

    def purge_orphan_objects(
        self,
        *,
        min_confidence: float = 0.8,
        max_name_length: int = 20,
    ) -> dict:
        """清理孤立且平庸的实体/概念。

        条件：
        - 无 mentions（孤立）
        - 置信度 < min_confidence
        - 名称长度 <= max_name_length（短名称更可能是平庸的）
        - 名称不是专有名词（不含数字、不全是英文大写）

        返回清理统计。
        """
        self.initialize()
        stats = {"entities": 0, "concepts": 0}

        def _is_mundane_name(name: str) -> bool:
            """判断名称是否平庸（通用词、单个人名等）。"""
            # 全是英文大写（如 RAG、API）不是平庸的
            if name.isupper() and name.isalpha():
                return False
            # 包含数字（如 GPT-4、Python 3）不是平庸的
            if re.search(r"\d", name):
                return False
            # 包含连字符或下划线（如 LangChain-2）不是平庸的
            if "-" in name or "_" in name:
                return False
            # 长度超过阈值不是平庸的
            if len(name) > max_name_length:
                return False
            # 中文名称长度放宽
            if any("\u4e00" <= c <= "\u9fff" for c in name) and len(name) > max_name_length * 1.5:
                return False
            return True

        with self.connect() as conn:
            for table, kind in (("entities", "entity"), ("concepts", "concept")):
                # 查找孤立的对象
                rows = list(
                    conn.execute(
                        f"""SELECT id, canonical_name, confidence FROM {table}
                           WHERE status = 'active'
                             AND confidence < ?
                             AND id NOT IN (
                                 SELECT DISTINCT object_id FROM semantic_mentions
                                 WHERE object_kind = ?
                             )""",
                        (min_confidence, kind),
                    )
                )
                for row in rows:
                    if not _is_mundane_name(row["canonical_name"]):
                        continue
                    conn.execute(f"UPDATE {table} SET status = 'inactive' WHERE id = ?", (row["id"],))
                    conn.execute(
                        "DELETE FROM semantic_mentions WHERE object_id = ? AND object_kind = ?",
                        (row["id"], kind),
                    )
                    conn.execute(
                        "DELETE FROM relations WHERE source_id = ? OR target_id = ?",
                        (row["id"], row["id"]),
                    )
                    self._record_change(
                        conn,
                        change_kind="deactivated",
                        object_kind=kind,
                        object_id=row["id"],
                        label=row["canonical_name"],
                        detail={"reason": "orphan_mundane_object", "confidence": row["confidence"]},
                    )
                    stats["entities" if kind == "entity" else "concepts"] += 1
            self._trim_change_log(conn)
        return stats

    def merge_duplicate_entities(self) -> dict:
        """Merge same-object rows across entities AND concepts.

        Grouping key is the name fingerprint (case/whitespace/parenthetical-
        annotation/punctuation insensitive), so variant spellings (``RAG`` vs
        ``RAG（检索增强生成）``, ``DALL-E`` vs ``DALL·E``) collapse into one
        row. The highest-confidence row is kept; mentions/relations/aliases are
        moved over, the duplicate's canonical name is recorded as an alias of
        the keeper (so the alternate spelling survives), duplicate relations
        are re-keyed keeping the highest confidence, duplicates become
        inactive, and each merge is audited in the change log.

        Returns merge statistics per kind.
        """
        self.initialize()
        stats = {"merged_groups": 0, "merged_entities": 0, "merged_concepts": 0}

        with self.connect() as conn:
            for table, kind, group_key, alias_table, alias_column in (
                ("entities", "entity", "merged_entities", "entity_aliases", "entity_id"),
                ("concepts", "concept", "merged_concepts", "concept_aliases", "concept_id"),
            ):
                groups: dict[str, list[dict]] = {}
                for row in conn.execute(
                    f"""SELECT id, canonical_name, description, confidence
                        FROM {table} WHERE status = 'active'
                        ORDER BY confidence DESC"""
                ):
                    fp = name_fingerprint(row["canonical_name"])
                    groups.setdefault(fp, []).append(dict(row))
                merged_keeper_ids: list[str] = []

                for fp, group in groups.items():
                    if len(group) <= 1:
                        continue
                    keeper_id = group[0]["id"]
                    merged_keeper_ids.append(keeper_id)
                    stats["merged_groups"] += 1
                    stats[group_key] += len(group) - 1

                    for dup in group[1:]:
                        dup_id = dup["id"]
                        # 转移 mentions（同 block 重复 mention 自动忽略，避免主键冲突）
                        conn.execute(
                            """INSERT OR IGNORE INTO semantic_mentions(object_id, object_kind, block_id)
                               SELECT ?, object_kind, block_id FROM semantic_mentions
                               WHERE object_id = ? AND object_kind = ?""",
                            (keeper_id, dup_id, kind),
                        )
                        conn.execute(
                            "DELETE FROM semantic_mentions WHERE object_id = ? AND object_kind = ?",
                            (dup_id, kind),
                        )
                        # 转移关系（source/target），保留 dup↔keeper 的环待清理
                        conn.execute(
                            """UPDATE relations SET source_id = ?
                               WHERE source_id = ? AND target_id != ?""",
                            (keeper_id, dup_id, keeper_id),
                        )
                        conn.execute(
                            """UPDATE relations SET target_id = ?
                               WHERE target_id = ? AND source_id != ?""",
                            (keeper_id, dup_id, keeper_id),
                        )
                        from sidecar.semantic.relation_digest import remap_decisions_for_merge

                        remap_decisions_for_merge(conn, dup_id, keeper_id)
                        # 转移别名到 keeper（dup 行保留为 inactive，CASCADE 不会触发）
                        conn.execute(
                            f"UPDATE {alias_table} SET {alias_column} = ? WHERE {alias_column} = ?",
                            (keeper_id, dup_id),
                        )
                        # 变体规范名记录为 keeper 的别名，使「不同名称」不再丢失
                        if dup["canonical_name"].casefold() != group[0]["canonical_name"].casefold():
                            conn.execute(
                                f"INSERT OR IGNORE INTO {alias_table}(alias, {alias_column}, created_at) VALUES(?, ?, ?)",
                                (dup["canonical_name"], keeper_id, self._now()),
                            )
                        # 清理转移后残留的 dup 端点（self-loop 与 dup↔keeper 环）
                        conn.execute(
                            "DELETE FROM relations WHERE source_id = ? OR target_id = ?",
                            (dup_id, dup_id),
                        )
                        # 删除 keeper 自引用关系
                        conn.execute(
                            "DELETE FROM relations WHERE source_id = ? AND target_id = ?",
                            (keeper_id, keeper_id),
                        )
                        # 标记为 inactive
                        conn.execute(
                            f"UPDATE {table} SET status = 'inactive' WHERE id = ?",
                            (dup_id,),
                        )
                        self._record_change(
                            conn,
                            change_kind="merged",
                            object_kind=kind,
                            object_id=dup_id,
                            label=dup["canonical_name"],
                            detail={"merged_into": keeper_id, "reason": "duplicate_name"},
                        )
                # 合并产生的同键关系（同 source/target/type/来源块）去重，保留高置信度。
                # 仅扫描被本次合并触及的 keeper 相关关系，避免对全表做 O(n²) 相关子查询。
                if merged_keeper_ids:
                    keepers = ",".join("?" for _ in merged_keeper_ids)
                    conn.execute(
                        f"""DELETE FROM relations WHERE id IN (
                               SELECT r.id FROM relations r
                               WHERE (r.source_id IN ({keepers}) OR r.target_id IN ({keepers}))
                                 AND EXISTS (
                                     SELECT 1 FROM relations x
                                     WHERE x.rowid != r.rowid
                                       AND x.source_id = r.source_id
                                       AND x.target_id = r.target_id
                                       AND x.relation_type = r.relation_type
                                       AND COALESCE(x.evidence_id, '') = COALESCE(r.evidence_id, '')
                                       AND COALESCE(x.block_id, '') = COALESCE(r.block_id, '')
                                       AND (x.confidence > r.confidence
                                            OR (x.confidence = r.confidence AND x.rowid > r.rowid))
                                 )
                           )""",
                        tuple(merged_keeper_ids) * 2,
                    )

            self._trim_change_log(conn)
        return stats

    def deactivate_orphan_objects(self) -> dict:
        """Deactivate objects with zero source mentions.

        Zero-mention objects carry no traceable evidence (their mentions were
        removed with source blocks, or they were never linked). They bloat the
        aggregated pages while adding no verifiable value, so they are
        deactivated regardless of confidence. Idempotent.
        """
        self.initialize()
        stats = {"entities": 0, "concepts": 0}
        with self.connect() as conn:
            for table, kind in (("entities", "entity"), ("concepts", "concept")):
                rows = list(
                    conn.execute(
                        f"""SELECT id, canonical_name FROM {table}
                           WHERE status = 'active'
                             AND NOT EXISTS (
                                 SELECT 1 FROM semantic_mentions
                                 WHERE object_id = {table}.id AND object_kind = ?
                             )""",
                        (kind,),
                    )
                )
                for row in rows:
                    conn.execute(f"UPDATE {table} SET status = 'inactive' WHERE id = ?", (row["id"],))
                    conn.execute(
                        "DELETE FROM relations WHERE source_id = ? OR target_id = ?",
                        (row["id"], row["id"]),
                    )
                    self._record_change(
                        conn,
                        change_kind="deactivated",
                        object_kind=kind,
                        object_id=row["id"],
                        label=row["canonical_name"],
                        detail={"reason": "orphan_no_mentions"},
                    )
                    stats["entities" if kind == "entity" else "concepts"] += 1
            self._trim_change_log(conn)
        return stats

    def delete_inactive_objects(self) -> dict:
        """Permanently delete inactive entity/concept rows.

        Deactivated objects are normally kept for audit; this method removes
        them outright after their mentions/relations have already been dropped.
        The deactivation events already exist in the change log, so no per-row
        audit is appended here. Returns per-kind deletion counts.
        """
        self.initialize()
        stats = {"entities": 0, "concepts": 0}
        with self.connect() as conn:
            for table, kind in (("entities", "entity"), ("concepts", "concept")):
                rows = list(conn.execute(f"SELECT id FROM {table} WHERE status = 'inactive'"))
                for row in rows:
                    conn.execute(f"DELETE FROM {table} WHERE id = ?", (row["id"],))
                    conn.execute(
                        "DELETE FROM relations WHERE source_id = ? OR target_id = ?",
                        (row["id"], row["id"]),
                    )
                    stats["entities" if kind == "entity" else "concepts"] += 1
        return stats
