"""Tests for tier-3: cross-block co-occurrence relations and topic-page summaries."""

from __future__ import annotations

from pathlib import Path

import pytest
from sidecar.semantic.store import SemanticStore
from sidecar.semantic.wiki import build_topic_wiki_page

from config import config


@pytest.fixture
def relation_store(tmp_path: Path):
    store = SemanticStore(tmp_path / "ws")
    store.initialize()
    with store.connect() as conn:
        conn.execute(
            """INSERT INTO documents(id, path, content_hash, title, topic, compiled_at)
               VALUES('doc-1', 'Notes/AI/RAG.md', 'h', 'RAG', 'AI > RAG', '2026-07-17T10:00:00Z')"""
        )
        for i in (1, 2):
            conn.execute(
                """INSERT INTO blocks(id, document_id, block_type, heading_path_json, ordinal,
                                      content, content_hash, start_line, end_line)
                   VALUES(?, 'doc-1', 'paragraph', '[]', ?, '内容', 'hash', 1, 1)""",
                (f"block-{i}", i),
            )
        conn.execute(
            "INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)"
            " VALUES('e1', 'BERT', 'model', '', 0.9, 'active')"
        )
        conn.execute(
            "INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)"
            " VALUES('e2', 'RoBERTa', 'model', '', 0.8, 'active')"
        )
        conn.execute(
            "INSERT INTO concepts(id, canonical_name, description, confidence, status)"
            " VALUES('c1', '预训练', '', 0.9, 'active')"
        )
        conn.execute(
            "INSERT INTO concepts(id, canonical_name, description, confidence, status)"
            " VALUES('c2', '弱概念', '', 0.2, 'active')"
        )
        conn.execute(
            "INSERT INTO concepts(id, canonical_name, description, confidence, status)"
            " VALUES('c3', '同块概念', '', 0.7, 'active')"
        )
        conn.execute("INSERT INTO semantic_mentions VALUES('e1', 'entity', 'block-1')")
        conn.execute("INSERT INTO semantic_mentions VALUES('e2', 'entity', 'block-1')")
        conn.execute("INSERT INTO semantic_mentions VALUES('e1', 'entity', 'block-2')")
        conn.execute("INSERT INTO semantic_mentions VALUES('c1', 'concept', 'block-1')")
        conn.execute("INSERT INTO semantic_mentions VALUES('c1', 'concept', 'block-2')")
        conn.execute("INSERT INTO semantic_mentions VALUES('c2', 'concept', 'block-1')")
        conn.execute("INSERT INTO semantic_mentions VALUES('c2', 'concept', 'block-2')")
        conn.execute("INSERT INTO semantic_mentions VALUES('c3', 'concept', 'block-1')")
        # 类型化关系；共现兜底边已下线，同块/跨块共现不再建边。
        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence, evidence_id, block_id)
               VALUES('seed-e1-e2', 'e1', 'USES', 'e2', 0.8, NULL, 'block-1')"""
        )
        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence, evidence_id, block_id)
               VALUES('seed-e1-c1', 'e1', 'APPLIES_TO', 'c1', 0.9, NULL, 'block-1')"""
        )
    store.rebuild_document_relations({"doc-1"})
    return store


def test_cooccurrence_creates_no_edges(relation_store: SemanticStore) -> None:
    # 同块/跨块共现都不再生成 RELATED_TO，图谱只保留类型化关系。
    with relation_store.connect() as conn:
        typed = {
            row["relation_type"]
            for row in conn.execute("SELECT relation_type FROM relations WHERE relation_type != 'MENTIONED_IN'")
        }
        assert conn.execute("SELECT COUNT(*) FROM relations WHERE relation_type = 'RELATED_TO'").fetchone()[0] == 0
    assert typed == {"USES", "APPLIES_TO"}


def test_mentioned_in_edges_are_rebuilt_per_document(relation_store: SemanticStore) -> None:
    with relation_store.connect() as conn:
        rows = conn.execute("SELECT * FROM relations WHERE relation_type = 'MENTIONED_IN'").fetchall()
    assert {(row["source_id"], row["target_id"]) for row in rows} == {
        ("c1", "doc-1"),
        ("c2", "doc-1"),
        ("c3", "doc-1"),
        ("e1", "doc-1"),
        ("e2", "doc-1"),
    }
    assert all(row["origin"] == "rule" and row["edge_status"] == "active" for row in rows)
    assert all(row["block_id"] is None for row in rows)


def test_mentioned_in_edges_removed_when_mentions_disappear(relation_store: SemanticStore) -> None:
    with relation_store.connect() as conn:
        conn.execute("DELETE FROM semantic_mentions WHERE object_id = 'e2'")
    relation_store.rebuild_document_relations({"doc-1"})
    with relation_store.connect() as conn:
        remaining = {
            row["source_id"]
            for row in conn.execute("SELECT source_id FROM relations WHERE relation_type = 'MENTIONED_IN'")
        }
    assert "e2" not in remaining


def test_relation_type_constants_match_prd_contract() -> None:
    from sidecar.semantic import relation_types as rt

    assert len(rt.RELATION_TYPES) == 13
    assert len(rt.RELATION_TYPE_CODES) == 13
    assert {
        "IS_A",
        "PART_OF",
        "USES",
        "APPLIES_TO",
        "DERIVES_FROM",
        "PRECEDES",
        "REQUIRES",
        "CAUSES",
    } == rt.LLM_RELATION_TYPES
    assert {"SAME_AS", "COMPARES_WITH", "CONTRADICTS"} == rt.SYMMETRIC_RELATION_TYPES
    assert {"CAUSES"} == rt.PENDING_RELATION_TYPES
    assert {"IS_A", "PART_OF"} == rt.CLOSURE_RELATION_TYPES
    assert {"COMPARES_WITH", "SAME_AS", "CONTRADICTS", "SUPPORTS"}.isdisjoint(
        rt.SHORTEST_PATH_RELATION_TYPES
    )
    assert {"MENTIONED_IN", "IS_A"} <= rt.RAG_EVIDENCE_RELATION_TYPES
    assert rt.describe_relation_types()[0]["code"] == "IS_A"


def test_neighbors_keep_pending_edges_by_default(relation_store: SemanticStore) -> None:
    from sidecar.semantic.paths import get_neighbors

    with relation_store.connect() as conn:
        conn.execute(
            """INSERT INTO relations(
                   id, source_id, relation_type, target_id, confidence, block_id,
                   origin, edge_status, evidence_text
               ) VALUES('pending-edge', 'e1', 'CAUSES', 'c3', 0.7, NULL, 'llm', 'pending', '因为')"""
        )
    result = get_neighbors(relation_store, object_id="e1")
    assert result["success"] is True
    by_id = {n["id"]: n for n in result["neighbors"]}
    assert {"e2", "c1", "doc-1", "c3"} <= set(by_id)
    assert by_id["doc-1"]["kind"] == "doc"
    assert by_id["doc-1"]["name"] == "RAG"
    c3 = by_id["c3"]
    assert c3["relations"][0]["relation_type"] == "CAUSES"
    assert c3["relations"][0]["edge_status"] == "pending"

    active_only = get_neighbors(relation_store, object_id="e1", include_pending=False)
    assert all(n["id"] != "c3" for n in active_only["neighbors"])


def _insert_path_graph(store: SemanticStore) -> None:
    with store.connect() as conn:
        for object_id, name in (("p1", "A"), ("p2", "B"), ("p3", "C"), ("p4", "D")):
            conn.execute(
                """INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)
                   VALUES(?, ?, 'other', '', 0.9, 'active')""",
                (object_id, name),
            )
        for edge_id, source, relation, target, status in (
            ("path-edge-1", "p1", "IS_A", "p2", "active"),
            ("path-edge-2", "p2", "USES", "p3", "active"),
            ("path-edge-3", "p1", "SUPPORTS", "p4", "active"),
            ("path-edge-4", "p1", "CAUSES", "p4", "pending"),
        ):
            conn.execute(
                """INSERT INTO relations(
                       id, source_id, relation_type, target_id, confidence, block_id,
                       origin, edge_status, evidence_text
                   ) VALUES(?, ?, ?, ?, 0.9, NULL, 'llm', ?, '')""",
                (edge_id, source, relation, target, status),
            )


def test_shortest_path_skips_fallback_and_pending_edges(relation_store: SemanticStore) -> None:
    from sidecar.semantic.paths import get_shortest_path

    _insert_path_graph(relation_store)
    reached = get_shortest_path(relation_store, source_id="p1", target_id="p3")
    assert reached["success"] is True
    assert [node["id"] for node in reached["path"]["nodes"]] == ["p1", "p2", "p3"]
    assert [hop["relation_type"] for hop in reached["path"]["edges"]] == ["IS_A", "USES"]
    assert reached["path"]["length"] == 2

    # 仅有 SUPPORTS（不参与最短路）与 pending CAUSES（未生效）时不可达。
    blocked = get_shortest_path(relation_store, source_id="p1", target_id="p4")
    assert blocked["success"] is True
    assert blocked["path"] is None

    limited = get_shortest_path(relation_store, source_id="p1", target_id="p3", max_depth=1)
    assert limited["path"] is None


@pytest.fixture
def topic_store(tmp_path: Path):
    previous = config.workspace_path
    workspace = tmp_path / "workspace"
    (workspace / "Notes" / "AI").mkdir(parents=True)
    config.workspace_path = str(workspace)
    store = SemanticStore(workspace)
    store.initialize()
    with store.connect() as conn:
        conn.execute(
            """INSERT INTO documents(id, path, content_hash, title, topic, compiled_at)
               VALUES('doc-1', 'Notes/AI/RAG.md', 'h', 'RAG', 'AI > RAG', '2026-07-17T10:00:00Z')"""
        )
        for i in (1, 2, 3):
            conn.execute(
                """INSERT INTO blocks(id, document_id, block_type, heading_path_json, ordinal,
                                      content, content_hash, start_line, end_line)
                   VALUES(?, 'doc-1', 'paragraph', '[]', ?, '内容', 'hash', 1, 1)""",
                (f"block-{i}", i),
            )
        # 高频概念（3 次提及）：应出现在摘要。
        conn.execute(
            "INSERT INTO concepts(id, canonical_name, description, confidence, status)"
            " VALUES('c1', '混合检索', '同时使用向量与关键词', 0.9, 'active')"
        )
        # 低频低置信度实体：不应出现在摘要。
        conn.execute(
            "INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)"
            " VALUES('e1', '冷门实体', 'tool', '偶尔出现', 0.4, 'active')"
        )
        for i in (1, 2, 3):
            conn.execute("INSERT INTO semantic_mentions VALUES('c1', 'concept', ?)", (f"block-{i}",))
        conn.execute("INSERT INTO semantic_mentions VALUES('e1', 'entity', 'block-1')")
    yield store
    config.workspace_path = previous


def test_topic_page_empty_group_renders_object_summary(topic_store: SemanticStore) -> None:
    page = build_topic_wiki_page(topic_store, "AI")
    content = page["content"]
    assert "高频对象" in content
    assert "混合检索" in content
    assert "同时使用向量与关键词" in content
    assert "提及 3 次" in content
    # 低频低置信度对象被降级过滤。
    assert "冷门实体" not in content
