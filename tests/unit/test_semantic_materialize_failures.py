from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from sidecar.handlers.semantic_handler import SemanticHandler
from sidecar.pending_items import collect_pending_items
from sidecar.semantic.store import SemanticStore
from sidecar.semantic_materialize_failures import (
    clear_semantic_materialize_failure,
    find_semantic_materialize_failure,
    load_semantic_materialize_failures,
    update_semantic_materialize_failures,
)

from config import config


@pytest.fixture
def workspace(tmp_path: Path):
    previous = config.workspace_path
    ws = tmp_path / "workspace"
    (ws / "Notes" / "AI").mkdir(parents=True)
    (ws / "Notes" / "AI" / "RAG.md").write_text("# RAG\n\n混合检索正文。\n", encoding="utf-8")
    config.workspace_path = str(ws)
    store = SemanticStore(ws)
    store.initialize()
    with store.connect() as conn:
        conn.execute(
            """INSERT INTO documents(id, path, content_hash, title, topic, compiled_at)
               VALUES('doc-1', 'Notes/AI/RAG.md', 'hash', 'RAG', 'AI > RAG', '2026-07-17T10:00:00Z')"""
        )
        conn.execute(
            """INSERT INTO blocks(id, document_id, block_type, heading_path_json, ordinal,
                                  content, content_hash, start_line, end_line)
               VALUES('block-1', 'doc-1', 'paragraph', '["检索"]', 0,
                      '混合检索结合向量与关键词。', 'block-hash', 8, 8)"""
        )
        conn.execute(
            "INSERT INTO concepts(id, canonical_name, description, confidence, status)"
            " VALUES('concept-1', '混合检索', '组合检索方式', 0.95, 'active')"
        )
        conn.execute(
            "INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)"
            " VALUES('entity-1', 'BM25', 'algorithm', '关键词排序算法', 0.9, 'active')"
        )
        conn.execute("INSERT INTO semantic_mentions VALUES('concept-1', 'concept', 'block-1')")
        conn.execute("INSERT INTO semantic_mentions VALUES('entity-1', 'entity', 'block-1')")
    handler = SemanticHandler(SimpleNamespace(_ctx=SimpleNamespace(config=config, logger=None)))
    yield ws, store, handler
    config.workspace_path = previous


def test_failure_queue_dedupe_clear_and_find(tmp_path: Path) -> None:
    ws = str(tmp_path)
    update_semantic_materialize_failures(
        workspace=ws,
        failures=[{"kind": "topic", "id": "AI > RAG", "error": "boom"}],
        document_ids={"doc-1"},
        topics={"AI > RAG"},
    )
    update_semantic_materialize_failures(
        workspace=ws,
        failures=[{"kind": "topic", "id": "AI > RAG", "error": "boom2"}],
        document_ids={"doc-1"},
        topics={"AI > RAG"},
    )
    items = load_semantic_materialize_failures(ws)
    assert len(items) == 1
    assert items[0]["error"] == "boom2"
    assert items[0]["document_ids"] == ["doc-1"]
    assert items[0]["topics"] == ["AI > RAG"]
    assert find_semantic_materialize_failure("topic", "AI > RAG", workspace=ws) is not None

    update_semantic_materialize_failures(workspace=ws, cleared_keys={("topic", "AI > RAG")})
    assert load_semantic_materialize_failures(ws) == []

    update_semantic_materialize_failures(workspace=ws, failures=[{"kind": "topic_wiki", "id": "AI", "error": "x"}])
    clear_semantic_materialize_failure("topic_wiki", "AI", workspace=ws)
    assert find_semantic_materialize_failure("topic_wiki", "AI", workspace=ws) is None


def test_materialize_failure_enters_inbox_and_retry_recovers(workspace, monkeypatch) -> None:
    from sidecar.semantic import materializer

    ws, store, handler = workspace

    def broken(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(materializer, "materialize_object_collection", broken)
    result = materializer.materialize_documents(store, {"doc-1"})

    assert result["failures"]
    failures = load_semantic_materialize_failures(str(ws))
    kinds = {(f["kind"], f["target_id"]) for f in failures}
    assert ("entity_collection", "entity") in kinds
    assert ("concept_collection", "concept") in kinds

    pending = collect_pending_items(str(ws))
    materialize_items = [item for item in pending if item.get("type") == "semantic_materialize_fail"]
    assert {item["target_kind"] for item in materialize_items} >= {"entity_collection", "concept_collection"}
    assert all(item["action"] == "retry_semantic_materialize" for item in materialize_items)
    assert all(item["priority"] == 1 for item in materialize_items)

    # 恢复后重试单个条目应成功并清除该条目；其余保留直到被重试或忽略
    monkeypatch.undo()
    retry = handler._retry_semantic_materialize({"target_kind": "entity_collection", "target_id": "entity"})
    assert retry["success"] is True
    assert find_semantic_materialize_failure("entity_collection", "entity", workspace=str(ws)) is None
    assert find_semantic_materialize_failure("concept_collection", "concept", workspace=str(ws)) is not None

    dismissed = handler._dismiss_semantic_materialize_failure(
        {"target_kind": "concept_collection", "target_id": "concept"}
    )
    assert dismissed["success"] is True
    assert load_semantic_materialize_failures(str(ws)) == []

    assert (
        handler._retry_semantic_materialize({"target_kind": "entity_collection", "target_id": "entity"})["success"]
        is False
    )
    assert handler._dismiss_semantic_materialize_failure({"target_kind": ""})["success"] is False


def test_materialize_success_clears_previous_failure(workspace, monkeypatch) -> None:
    from sidecar.semantic import materializer

    ws, store, _handler = workspace
    original = materializer.materialize_object_collection

    def broken(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(materializer, "materialize_object_collection", broken)
    materializer.materialize_documents(store, {"doc-1"})
    assert load_semantic_materialize_failures(str(ws))

    monkeypatch.setattr(materializer, "materialize_object_collection", original)
    result = materializer.materialize_documents(store, {"doc-1"})
    assert result["failures"] == []
    assert load_semantic_materialize_failures(str(ws)) == []


def test_retry_relations_failure_reruns_materialization(workspace, monkeypatch) -> None:
    from sidecar.semantic import materializer

    ws, store, handler = workspace

    def broken(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(materializer, "_retry_lock", lambda operation: operation())
    monkeypatch.setattr(store, "rebuild_document_relations", broken)
    result = materializer.materialize_documents(store, {"doc-1"})
    assert result["failures"]

    monkeypatch.undo()
    retry = handler._retry_semantic_materialize({"target_kind": "relations", "target_id": "documents"})
    assert retry["success"] is True
    assert find_semantic_materialize_failure("relations", "documents", workspace=str(ws)) is None
