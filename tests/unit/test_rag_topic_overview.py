"""P1：主题全景（communities）聚合与全局提问注入。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from sidecar.handlers.rag_handler import RagHandler
from sidecar.semantic.communities import build_topic_overview
from sidecar.semantic.store import SemanticStore

from config import config


def _seed_workspace(workspace: Path) -> Path:
    store = SemanticStore(workspace)
    store.initialize()
    with store.connect() as conn:
        conn.executemany(
            """INSERT INTO documents(id, path, content_hash, title, topic, compiled_at)
               VALUES(?, ?, ?, ?, ?, '2026-08-01T00:00:00Z')""",
            [
                ("doc-1", "Notes/RAG.md", "h1", "RAG", "RAG"),
                ("doc-2", "Notes/RAG综述.md", "h2", "RAG综述", "RAG"),
                ("doc-3", "Notes/LLM.md", "h3", "LLM", "LLM"),
            ],
        )
        conn.executemany(
            """INSERT INTO blocks(id, document_id, block_type, heading_path_json, ordinal,
                                  content, content_hash, start_line, end_line)
               VALUES(?, ?, 'paragraph', '["正文"]', 0, '正文', ?, 1, 5)""",
            [("block-1", "doc-1", "bh1"), ("block-2", "doc-2", "bh2"), ("block-3", "doc-3", "bh3")],
        )
        conn.executemany(
            """INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)
               VALUES(?, ?, 'model', '', ?, 'active')""",
            [("entity-1", "BERT", 0.85), ("entity-2", "Transformer", 0.80), ("entity-3", "GPT", 0.90)],
        )
        conn.execute(
            """INSERT INTO concepts(id, canonical_name, description, confidence, status)
               VALUES('concept-1', '预训练语言模型', '', 0.9, 'active')"""
        )
        conn.executemany(
            """INSERT INTO semantic_mentions(object_kind, object_id, block_id)
               VALUES(?, ?, ?)""",
            [
                ("entity", "entity-1", "block-1"),
                ("entity", "entity-1", "block-2"),
                ("entity", "entity-2", "block-1"),
                ("concept", "concept-1", "block-1"),
                ("entity", "entity-3", "block-3"),
            ],
        )
    return workspace


def test_topic_overview_aggregates_topics_by_size(tmp_path: Path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")

    overview = build_topic_overview(workspace)

    assert [item["topic"] for item in overview] == ["RAG", "LLM"]
    rag = overview[0]
    assert rag["doc_count"] == 2
    assert rag["survey"] == "RAG综述"
    names = [obj["name"] for obj in rag["objects"]]
    assert names[0] == "BERT"
    assert {"Transformer", "预训练语言模型"} <= set(names)
    assert overview[1]["doc_count"] == 1
    assert overview[1]["survey"] == ""


def test_topic_overview_respects_limit_and_missing_store(tmp_path: Path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")

    assert len(build_topic_overview(workspace, limit=1)) == 1
    assert build_topic_overview(tmp_path / "missing") == []


# ---------------------------------------------------------------------------
# chat_answer：全局题注入
# ---------------------------------------------------------------------------


def _handler(events: list | None = None) -> RagHandler:
    events = events if events is not None else []
    return RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )


def _patch_retrieval(monkeypatch) -> None:
    import sidecar.rag.object_context as object_mod
    import sidecar.rag.relation_context as relation_mod
    import sidecar.rag.retriever as retriever_mod

    monkeypatch.setattr(
        retriever_mod,
        "retrieve",
        lambda *_a, **_k: {
            "results": [
                {
                    "content": "原文证据",
                    "file_path": "Notes/a.md",
                    "file_name": "a.md",
                    "source_type": "vector",
                    "score": 0.8,
                }
            ],
            "retrieval_debug": {},
        },
    )
    monkeypatch.setattr(object_mod, "retrieve_object_context", lambda *_a, **_k: [])
    monkeypatch.setattr(relation_mod, "retrieve_relation_context", lambda *_a, **_k: [])


def _overview_fixture() -> list[dict]:
    return [
        {
            "topic": "RAG",
            "doc_count": 2,
            "objects": [
                {"kind": "entity", "name": "BERT", "mention_count": 2},
                {"kind": "entity", "name": "Transformer", "mention_count": 1},
            ],
            "survey": "RAG综述",
        },
        {"topic": "LLM", "doc_count": 1, "objects": [], "survey": ""},
    ]


def _patch_overview(monkeypatch, items: list[dict]) -> None:
    import sidecar.semantic.communities as communities_mod

    monkeypatch.setattr(communities_mod, "build_topic_overview", lambda *_a, **_k: list(items))


def _capture_stream(captured: dict):
    def _fake_stream(prompt, **_kwargs):
        captured["prompt"] = prompt
        return "结论。[1]"

    return _fake_stream


def test_global_question_injects_topic_overview(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_topic_overview", True)
    monkeypatch.setattr(config, "rag_relation_paths", False)
    handler = _handler()
    captured: dict = {}
    _patch_retrieval(monkeypatch)
    _patch_overview(monkeypatch, _overview_fixture())
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", _capture_stream(captured))

    handler._answer_with_rag({}, "知识库主要有哪些主题？", "")

    prompt = captured["prompt"]
    assert "【主题全景】" in prompt
    assert "RAG（2 篇）｜代表对象：BERT、Transformer｜综述：RAG综述" in prompt
    assert "LLM（1 篇）｜代表对象：暂无" in prompt


def test_single_point_question_skips_topic_overview(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_topic_overview", True)
    monkeypatch.setattr(config, "rag_relation_paths", False)
    handler = _handler()
    captured: dict = {}
    _patch_retrieval(monkeypatch)
    _patch_overview(monkeypatch, _overview_fixture())
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", _capture_stream(captured))

    handler._answer_with_rag({}, "BERT 是什么？", "")

    assert "- RAG（2 篇）" not in captured["prompt"]


def test_topic_overview_switch_off(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_topic_overview", False)
    monkeypatch.setattr(config, "rag_relation_paths", False)
    handler = _handler()
    captured: dict = {}
    _patch_retrieval(monkeypatch)
    _patch_overview(monkeypatch, _overview_fixture())
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", _capture_stream(captured))

    handler._answer_with_rag({}, "知识库主要有哪些主题？", "")

    assert "- RAG（2 篇）" not in captured["prompt"]
