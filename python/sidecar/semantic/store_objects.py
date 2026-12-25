"""Entities/concepts/aliases persistence and merge governance (semantic store family).

``ObjectsStore`` 是对象表族的门面：方法按子域拆到 ``store_object_*`` 模块的 mixin
（名称指纹 / 对象治理 / 别名 / 结构边 / 块抽取落库），本模块只保留 DDL、连接初始化
与迁移编排，并继续对外导出 ``name_fingerprint``。
"""

from __future__ import annotations

import sqlite3

from sidecar.semantic.store_base import FINGERPRINT_ALGORITHM_VERSION, SemanticStoreBase
from sidecar.semantic.store_object_aliases import ObjectAliasMixin
from sidecar.semantic.store_object_mentions import ObjectMentionMixin
from sidecar.semantic.store_object_names import name_fingerprint
from sidecar.semantic.store_object_objects import ObjectCoreMixin
from sidecar.semantic.store_object_relations import ObjectRelationMixin

__all__ = ["OBJECTS_SCHEMA", "ObjectsStore", "name_fingerprint"]

OBJECTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS concepts (
    id TEXT PRIMARY KEY,
    canonical_name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
);
CREATE TABLE IF NOT EXISTS entities (
    id TEXT PRIMARY KEY,
    canonical_name TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
);
CREATE TABLE IF NOT EXISTS relations (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    confidence REAL NOT NULL,
    evidence_id TEXT,
    block_id TEXT REFERENCES blocks(id) ON DELETE CASCADE,
    origin TEXT NOT NULL DEFAULT 'rule',
    edge_status TEXT NOT NULL DEFAULT 'active',
    evidence_text TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS semantic_mentions (
    object_id TEXT NOT NULL,
    object_kind TEXT NOT NULL,
    block_id TEXT NOT NULL REFERENCES blocks(id) ON DELETE CASCADE,
    PRIMARY KEY(object_id, object_kind, block_id)
);
CREATE TABLE IF NOT EXISTS entity_aliases (
    alias TEXT PRIMARY KEY COLLATE NOCASE,
    entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_entity_aliases_entity ON entity_aliases(entity_id);
CREATE TABLE IF NOT EXISTS concept_aliases (
    alias TEXT PRIMARY KEY COLLATE NOCASE,
    concept_id TEXT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_concept_aliases_concept ON concept_aliases(concept_id);
CREATE TABLE IF NOT EXISTS relation_decisions (
    block_key TEXT NOT NULL,
    source_id TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    edge_status TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (block_key, source_id, relation_type, target_id)
);
CREATE INDEX IF NOT EXISTS idx_relation_decisions_block ON relation_decisions(block_key);
"""


class ObjectsStore(ObjectAliasMixin, ObjectRelationMixin, ObjectMentionMixin, ObjectCoreMixin, SemanticStoreBase):
    """entities / concepts / aliases / relations / mentions 表族与合并治理。"""

    schema_sql = OBJECTS_SCHEMA

    def __init__(self, facade: SemanticStoreBase):
        super().__init__(facade.workspace)
        self._facade = facade

    def initialize(self) -> None:
        self._facade.initialize()

    def migrate(self, conn: sqlite3.Connection) -> None:
        """对象表族迁移：relations 边元数据/端点索引、名称指纹列与回填。"""
        relation_columns = {row["name"] for row in conn.execute("PRAGMA table_info(relations)")}
        # Co-occurrence relations are derived per block.  Keeping the
        # origin lets a later extraction replace exactly its own edges.
        # v7 起每条边同时记录写入来源、状态与原文证据（PRD §10.3 边元数据）。
        for column, ddl in (
            ("block_id", "ALTER TABLE relations ADD COLUMN block_id TEXT"),
            ("origin", "ALTER TABLE relations ADD COLUMN origin TEXT NOT NULL DEFAULT 'rule'"),
            ("edge_status", "ALTER TABLE relations ADD COLUMN edge_status TEXT NOT NULL DEFAULT 'active'"),
            ("evidence_text", "ALTER TABLE relations ADD COLUMN evidence_text TEXT NOT NULL DEFAULT ''"),
        ):
            if column not in relation_columns:
                conn.execute(ddl)
                relation_columns.add(column)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_relations_block ON relations(block_id)")
        # 邻接扩展与最短路都按端点查找；边状态过滤用于隐藏 rejected/pending。
        conn.execute("CREATE INDEX IF NOT EXISTS idx_relations_source ON relations(source_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_relations_target ON relations(target_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_relations_status ON relations(edge_status)")
        # RELATED_TO 兜底边已下线（共现即"相关"没有语义意义）：一次性清理存量边，
        # 之后只保留 LLM/人工写入的类型化关系与 MENTIONED_IN 结构边。
        purged = conn.execute("SELECT value FROM schema_meta WHERE key = 'related_to_purged'").fetchone()
        if purged is None:
            conn.execute("DELETE FROM relations WHERE relation_type = 'RELATED_TO'")
            conn.execute("INSERT OR REPLACE INTO schema_meta(key, value) VALUES('related_to_purged', '1')")
        # 按文档读取 mentions 的热路径（JOIN blocks b ON b.id = m.block_id
        # WHERE b.document_id = ?）需要 block_id 单列索引，否则全表扫描。
        conn.execute("CREATE INDEX IF NOT EXISTS idx_mentions_block ON semantic_mentions(block_id)")
        # Extraction-time duplicate detection: a name fingerprint column
        # lets variant spellings (parenthetical annotations, whitespace,
        # case) merge into the existing row the moment a block is saved.
        for table in ("entities", "concepts"):
            cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
            if "name_fingerprint" not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN name_fingerprint TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_entities_fp ON entities(name_fingerprint)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_concepts_fp ON concepts(name_fingerprint)")
        # 指纹算法升级（如英文复数词干化）后全量重算存量指纹，使
        # Skill/Skills 这类历史变体也能被后续 merge_duplicate_entities 合并。
        fingerprint_row = conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'fingerprint_algorithm_version'"
        ).fetchone()
        if fingerprint_row is None or fingerprint_row["value"] != str(FINGERPRINT_ALGORITHM_VERSION):
            for table in ("entities", "concepts"):
                rows = conn.execute(f"SELECT id, canonical_name FROM {table}").fetchall()
                for row in rows:
                    conn.execute(
                        f"UPDATE {table} SET name_fingerprint = ? WHERE id = ?",
                        (name_fingerprint(row["canonical_name"]), row["id"]),
                    )
            conn.execute(
                "INSERT OR REPLACE INTO schema_meta(key, value) VALUES('fingerprint_algorithm_version', ?)",
                (str(FINGERPRINT_ALGORITHM_VERSION),),
            )
        for table in ("entities", "concepts"):
            rows = conn.execute(f"SELECT id, canonical_name FROM {table} WHERE name_fingerprint IS NULL").fetchall()
            for row in rows:
                conn.execute(
                    f"UPDATE {table} SET name_fingerprint = ? WHERE id = ?",
                    (name_fingerprint(row["canonical_name"]), row["id"]),
                )
