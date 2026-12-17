"""语义关系治理测试（governance.py）：待确认关系列表与状态流转。"""

from __future__ import annotations

from pathlib import Path

from sidecar.semantic.governance import list_pending_relations, update_relation_status
from sidecar.semantic.store import SemanticStore


def _seed(workspace: Path) -> SemanticStore:
    store = SemanticStore(workspace)
    store.initialize()
    with store.connect() as conn:
        conn.execute(
            """INSERT INTO documents(id, path, content_hash, title, topic, compiled_at)
               VALUES('doc-1', 'Notes/AI/RAG.md', 'h', 'RAG', 'AI', '2026-07-17T10:00:00Z')"""
        )
        conn.execute(
            """INSERT INTO blocks(id, document_id, block_type, heading_path_json, ordinal,
                                  content, content_hash, start_line, end_line)
               VALUES('block-1', 'doc-1', 'paragraph', '["检索"]', 0, 'a', 'h', 1, 1)"""
        )
        conn.execute(
            """INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)
               VALUES('entity-1', 'BM25', 'algorithm', '描述', 0.9, 'active')"""
        )
        conn.execute(
            """INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)
               VALUES('entity-2', '混合检索', 'concept', '描述', 0.8, 'active')"""
        )
        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence, block_id,
                                     origin, edge_status, evidence_text)
               VALUES('rel-pending', 'entity-1', 'CAUSES', 'entity-2', 0.7, 'block-1',
                      'llm', 'pending', 'BM25 让混合检索更稳')"""
        )
        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence, block_id)
               VALUES('rel-active', 'entity-1', 'USES', 'entity-2', 0.9, 'block-1')"""
        )
    return store


def test_list_pending_relations_returns_names_evidence_and_doc(tmp_path: Path) -> None:
    store = _seed(tmp_path)
    result = list_pending_relations(store)
    assert result["success"] is True
    assert result["meta"]["total"] == 1
    item = result["items"][0]
    assert item["id"] == "rel-pending"
    assert item["source"]["name"] == "BM25"
    assert item["target"]["name"] == "混合检索"
    assert item["evidence_text"] == "BM25 让混合检索更稳"
    assert item["doc_path"] == "Notes/AI/RAG.md"
    assert item["edge_status"] == "pending"


def test_list_pending_relations_filters_by_type(tmp_path: Path) -> None:
    store = _seed(tmp_path)
    assert list_pending_relations(store, relation_types=["USES"])["items"] == []
    assert len(list_pending_relations(store, relation_types=["CAUSES"])["items"]) == 1


def test_update_relation_status_accept_and_reject(tmp_path: Path) -> None:
    store = _seed(tmp_path)
    result = update_relation_status(store, relation_id="rel-pending", status="active")
    assert result["success"] is True
    assert list_pending_relations(store)["items"] == []

    result = update_relation_status(store, relation_id="rel-pending", status="rejected")
    assert result["success"] is True
    with store.connect() as conn:
        row = conn.execute("SELECT edge_status FROM relations WHERE id = 'rel-pending'").fetchone()
    assert row["edge_status"] == "rejected"


def test_update_relation_status_rejects_unknown(tmp_path: Path) -> None:
    store = _seed(tmp_path)
    assert update_relation_status(store, relation_id="rel-pending", status="bogus")["success"] is False
    assert update_relation_status(store, relation_id="missing", status="active")["success"] is False
