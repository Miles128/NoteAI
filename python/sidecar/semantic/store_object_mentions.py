"""ObjectsStore mixin: single-block extraction write path (objects/mentions/relations)."""

from __future__ import annotations

from sidecar.semantic.ids import stable_id
from sidecar.semantic.relation_types import (
    LLM_RELATION_TYPES,
    PENDING_RELATION_TYPES,
    SYMMETRIC_RELATION_TYPES,
)
from sidecar.semantic.store_base import SemanticStoreBase
from sidecar.semantic.store_object_names import name_fingerprint


class ObjectMentionMixin(SemanticStoreBase):
    """单块抽取结果的落库：对象去重 upsert、mention、LLM 关系与抽取记录。

    不定义 ``__init__``；连接、块来源与变更日志辅助方法由 ``SemanticStoreBase``
    提供，``ObjectsStore`` 通过 MRO 组合这些方法。
    """

    def save_block_extraction(
        self,
        *,
        block_id: str,
        block_hash: str,
        prompt_version: int,
        extracted_at: str,
        concepts: list[dict],
        entities: list[dict],
        relations: list[dict] | None = None,
    ) -> None:
        """Replace one block's semantic output in a single transaction.

        Extraction-time dedup: when a variant spelling (parenthetical
        annotation, whitespace, case, punctuation) matches an existing
        active object, reuse that id so mentions/relations merge instead
        of duplicating. The upsert below then refreshes
        description/confidence on the existing row while keeping its
        canonical name. The differing spelling is preserved as an alias
        (entity_aliases / concept_aliases) so the alternate name of the
        same object survives.

        Cross-kind dedup: a concept whose fingerprint matches an active
        entity (or vice versa) is re-assigned to the pre-existing kind
        and reuses its id — the earlier object wins, so the same name
        never lives in both tables at once. The moved object keeps the
        existing row's kind-specific fields (upsert never overwrites
        canonical_name / entity_type) and its name is recorded as an
        alias of the surviving row.
        """
        with self.connect() as conn:
            source_path, source_topic = self._block_source(conn, block_id)
            for obj, table, alias_table, alias_column in [
                (c, "concepts", "concept_aliases", "concept_id") for c in concepts
            ] + [(e, "entities", "entity_aliases", "entity_id") for e in entities]:
                existing = conn.execute(
                    f"SELECT id, canonical_name FROM {table} WHERE name_fingerprint = ? AND status = 'active' AND id != ? LIMIT 1",
                    (name_fingerprint(obj["canonical_name"]), obj["id"]),
                ).fetchone()
                if existing is None:
                    other_table = "entities" if table == "concepts" else "concepts"
                    existing = conn.execute(
                        f"SELECT id, canonical_name FROM {other_table} WHERE name_fingerprint = ? AND status = 'active' LIMIT 1",
                        (name_fingerprint(obj["canonical_name"]),),
                    ).fetchone()
                    if existing is not None:
                        if table == "concepts":
                            concepts[:] = [c for c in concepts if c is not obj]
                            entities.append(obj)
                            obj["entity_type"] = obj.get("entity_type", "")
                            alias_table, alias_column = "entity_aliases", "entity_id"
                        else:
                            entities[:] = [e for e in entities if e is not obj]
                            concepts.append(obj)
                            alias_table, alias_column = "concept_aliases", "concept_id"
                if existing is not None:
                    obj["id"] = existing["id"]
                    if obj["canonical_name"].casefold() != existing["canonical_name"].casefold():
                        conn.execute(
                            f"INSERT OR IGNORE INTO {alias_table}(alias, {alias_column}, created_at) VALUES(?, ?, ?)",
                            (obj["canonical_name"], existing["id"], self._now()),
                        )
            concept_ids = [concept["id"] for concept in concepts]
            entity_ids = [entity["id"] for entity in entities]
            existing_concepts = (
                {
                    row["id"]
                    for row in conn.execute(
                        f"SELECT id FROM concepts WHERE id IN ({','.join('?' * len(concept_ids))})", concept_ids
                    )
                }
                if concept_ids
                else set()
            )
            existing_entities = (
                {
                    row["id"]
                    for row in conn.execute(
                        f"SELECT id FROM entities WHERE id IN ({','.join('?' * len(entity_ids))})", entity_ids
                    )
                }
                if entity_ids
                else set()
            )
            conn.execute("DELETE FROM semantic_mentions WHERE block_id = ?", (block_id,))
            conn.execute("DELETE FROM relations WHERE block_id = ?", (block_id,))

            for concept in concepts:
                conn.execute(
                    """
                    INSERT INTO concepts(
                        id, canonical_name, description, confidence, status, name_fingerprint
                    )
                    VALUES(:id, :canonical_name, :description, :confidence, 'active', :name_fingerprint)
                    ON CONFLICT(id) DO UPDATE SET
                        description=CASE WHEN length(excluded.description) > length(description)
                            THEN excluded.description ELSE description END,
                        confidence=max(confidence, excluded.confidence), status='active'
                    """,
                    {**concept, "name_fingerprint": name_fingerprint(concept["canonical_name"])},
                )
                if concept["id"] not in existing_concepts:
                    self._record_change(
                        conn,
                        change_kind="added",
                        object_kind="concept",
                        object_id=concept["id"],
                        label=concept["canonical_name"],
                        source_path=source_path,
                        topic=source_topic,
                    )
                conn.execute(
                    "INSERT OR IGNORE INTO semantic_mentions(object_id, object_kind, block_id) VALUES(?, 'concept', ?)",
                    (concept["id"], block_id),
                )

            for entity in entities:
                conn.execute(
                    """
                    INSERT INTO entities(
                        id, canonical_name, entity_type, description, confidence, status, name_fingerprint
                    )
                    VALUES(
                        :id, :canonical_name, :entity_type, :description, :confidence, 'active', :name_fingerprint
                    )
                    ON CONFLICT(id) DO UPDATE SET
                        description=CASE WHEN length(excluded.description) > length(description)
                            THEN excluded.description ELSE description END,
                        confidence=max(confidence, excluded.confidence), status='active'
                    """,
                    {**entity, "name_fingerprint": name_fingerprint(entity["canonical_name"])},
                )
                if entity["id"] not in existing_entities:
                    self._record_change(
                        conn,
                        change_kind="added",
                        object_kind="entity",
                        object_id=entity["id"],
                        label=entity["canonical_name"],
                        detail={"entity_type": entity.get("entity_type", "")},
                        source_path=source_path,
                        topic=source_topic,
                    )
                conn.execute(
                    "INSERT OR IGNORE INTO semantic_mentions(object_id, object_kind, block_id) VALUES(?, 'entity', ?)",
                    (entity["id"], block_id),
                )

            # LLM 抽取关系：端点名称在对象去重/跨类合并后才确定最终 id，
            # 因此在这里按名称映射落库。origin='llm'，CAUSES 默认 pending。
            name_to_id: dict[str, str] = {}
            for obj in [*concepts, *entities]:
                name_to_id.setdefault(obj["canonical_name"].casefold(), obj["id"])
            for relation in relations or []:
                relation_type = str(relation.get("relation_type") or "")
                if relation_type not in LLM_RELATION_TYPES:
                    continue
                source_id = name_to_id.get(str(relation.get("source_name") or "").casefold())
                target_id = name_to_id.get(str(relation.get("target_name") or "").casefold())
                if not source_id or not target_id or source_id == target_id:
                    continue
                if relation_type in SYMMETRIC_RELATION_TYPES and source_id > target_id:
                    source_id, target_id = target_id, source_id
                conn.execute(
                    """INSERT INTO relations(
                           id, source_id, relation_type, target_id, confidence, evidence_id, block_id,
                           origin, edge_status, evidence_text
                       ) VALUES(?, ?, ?, ?, ?, NULL, ?, 'llm', ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                           confidence=excluded.confidence,
                           block_id=excluded.block_id,
                           edge_status=excluded.edge_status,
                           evidence_text=excluded.evidence_text""",
                    (
                        stable_id("relation", block_id, source_id, relation_type, target_id),
                        source_id,
                        relation_type,
                        target_id,
                        round(float(relation.get("confidence") or 0.0), 3),
                        block_id,
                        "pending" if relation_type in PENDING_RELATION_TYPES else "active",
                        str(relation.get("evidence_text") or ""),
                    ),
                )

            from sidecar.semantic.relation_digest import apply_block_decisions

            apply_block_decisions(conn, block_id)

            conn.execute(
                """
                INSERT INTO block_extractions(block_id, block_hash, prompt_version, status, extracted_at, error)
                VALUES(?, ?, ?, 'complete', ?, NULL)
                ON CONFLICT(block_id) DO UPDATE SET
                    block_hash=excluded.block_hash,
                    prompt_version=excluded.prompt_version,
                    status='complete',
                    extracted_at=excluded.extracted_at,
                    error=NULL
                """,
                (block_id, block_hash, prompt_version, extracted_at),
            )
            self._trim_change_log(conn)
