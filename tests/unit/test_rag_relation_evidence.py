"""Stage A：关系证据通道、LightRAG 背景段、语义库新鲜度与引用可达率。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from sidecar.handlers.rag_handler import RagHandler
from sidecar.rag.relation_context import retrieve_relation_context
from sidecar.rag.semantic_freshness import semantic_freshness
from sidecar.semantic.store import SCHEMA_VERSION, SemanticStore

from config import config


def _seed_workspace(workspace: Path) -> Path:
    store = SemanticStore(workspace)
    store.initialize()
    with store.connect() as conn:
        conn.execute(
            """INSERT INTO documents(id, path, content_hash, title, topic, compiled_at)
               VALUES('doc-1', 'Notes/RAG.md', 'hash', 'RAG', 'RAG', '2026-08-01T00:00:00Z')"""
        )
        conn.execute(
            """INSERT INTO blocks(id, document_id, block_type, heading_path_json, ordinal,
                                  content, content_hash, start_line, end_line)
               VALUES('block-1', 'doc-1', 'paragraph', '["检索"]', 0,
                      'BERT 属于预训练语言模型。', 'block-hash', 3, 9)"""
        )
        conn.execute(
            """INSERT INTO concepts(id, canonical_name, description, confidence, status)
               VALUES('concept-1', '混合检索', '稠密与稀疏结合的检索方法', 0.9, 'active')"""
        )
        conn.execute(
            """INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)
               VALUES('entity-1', 'BERT', 'model', '预训练语言模型', 0.85, 'active')"""
        )
        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence,
                                     evidence_id, block_id, origin, edge_status, evidence_text)
               VALUES('rel-is-a', 'entity-1', 'IS_A', 'concept-1', 0.86, NULL, 'block-1',
                      'llm', 'active', 'BERT 属于预训练语言模型。')"""
        )
        # 兜底共现边：不进入关系证据。
        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence,
                                     evidence_id, block_id, origin, edge_status, evidence_text)
               VALUES('rel-related', 'entity-1', 'RELATED_TO', 'concept-1', 0.9, NULL, 'block-1',
                      'rule', 'active', '')"""
        )
        # 待确认边：未人工确认前不作为证据。
        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence,
                                     evidence_id, block_id, origin, edge_status, evidence_text)
               VALUES('rel-causes', 'concept-1', 'CAUSES', 'entity-1', 0.7, NULL, 'block-1',
                      'llm', 'pending', '混合检索导致 BERT。')"""
        )
        # MENTIONED_IN 的终点是文档，属于结构边而非对象关系。
        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence,
                                     evidence_id, block_id, origin, edge_status, evidence_text)
               VALUES('rel-mentioned', 'entity-1', 'MENTIONED_IN', 'doc-1', 1.0, NULL, NULL,
                      'rule', 'active', '')"""
        )
    return workspace


FOCUS = [{"object_id": "entity-1", "object_kind": "entity"}]


def _handler(events: list | None = None) -> RagHandler:
    events = events if events is not None else []
    return RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )


# ---------------------------------------------------------------------------
# relation_context：只取 active 的类型化边
# ---------------------------------------------------------------------------


def test_relation_context_returns_typed_active_edge(tmp_path: Path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")

    entries = retrieve_relation_context(workspace, FOCUS)

    assert [entry["relation_id"] for entry in entries] == ["rel-is-a"]
    entry = entries[0]
    assert entry["relation_type"] == "IS_A"
    assert entry["relation_label"] == "属于"
    assert (entry["source_name"], entry["target_name"]) == ("BERT", "混合检索")
    assert entry["evidence_text"] == "BERT 属于预训练语言模型。"
    assert entry["file_path"] == "Notes/RAG.md"
    assert entry["section_title"] == "检索"
    assert (entry["start_line"], entry["end_line"]) == (3, 9)


def test_relation_context_skips_fallback_pending_and_mention_edges(tmp_path: Path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")

    entries = retrieve_relation_context(workspace, FOCUS)

    types = {entry["relation_type"] for entry in entries}
    assert "RELATED_TO" not in types
    assert "CAUSES" not in types
    assert "MENTIONED_IN" not in types


def test_relation_context_respects_limit_and_empty_input(tmp_path: Path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")

    assert retrieve_relation_context(workspace, FOCUS, limit=1) == retrieve_relation_context(workspace, FOCUS)
    assert retrieve_relation_context(workspace, []) == []
    assert retrieve_relation_context(tmp_path / "missing", FOCUS) == []


def test_relation_context_falls_back_to_block_text(tmp_path: Path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")
    store = SemanticStore(workspace)
    with store.connect() as conn:
        conn.execute("UPDATE relations SET evidence_text = '' WHERE id = 'rel-is-a'")

    entries = retrieve_relation_context(workspace, FOCUS)

    assert entries[0]["evidence_text"] == "BERT 属于预训练语言模型。"


# ---------------------------------------------------------------------------
# chat_answer：R 段注入与引用负载
# ---------------------------------------------------------------------------


def _patch_retrieval(monkeypatch, results: list[dict], *, focus: list[dict] | None = None) -> None:
    import sidecar.rag.object_context as object_mod
    import sidecar.rag.retriever as retriever_mod

    monkeypatch.setattr(
        retriever_mod,
        "retrieve",
        lambda *_args, **_kwargs: {"results": results, "retrieval_debug": {}},
    )
    monkeypatch.setattr(object_mod, "retrieve_object_context", lambda *_a, **_k: list(focus or []))


def _focus_object() -> dict:
    return {
        "content": "BERT：预训练语言模型",
        "source_label": "知识库对象·实体",
        "source_type": "object",
        "score": 0.9,
        "object_id": "entity-1",
        "object_kind": "entity",
        "mention_path": "Notes/RAG.md",
        "section_title": "检索",
        "start_line": 1,
        "end_line": 2,
        "topic": "RAG",
    }


def test_rag_prompt_injects_relation_evidence(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_semantic_objects_v2", True)
    events: list = []
    handler = _handler(events)
    captured: dict = {}
    _patch_retrieval(
        monkeypatch,
        [
            {
                "content": "原文证据",
                "file_path": "Notes/a.md",
                "file_name": "a.md",
                "source_type": "vector",
                "score": 0.8,
            }
        ],
        focus=[_focus_object()],
    )
    import sidecar.rag.relation_context as relation_mod

    monkeypatch.setattr(
        relation_mod,
        "retrieve_relation_context",
        lambda *_a, **_k: [
            {
                "relation_id": "rel-1",
                "relation_type": "IS_A",
                "relation_label": "属于",
                "source_name": "BERT",
                "target_name": "预训练语言模型",
                "confidence": 0.86,
                "evidence_text": "BERT 属于预训练语言模型。",
                "file_path": "Notes/RAG.md",
                "section_title": "检索",
                "start_line": 3,
                "end_line": 9,
            }
        ],
    )

    def fake_stream(prompt, **_kwargs):
        captured["prompt"] = prompt
        return "结论。[R1][1]"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "BERT 属于什么？", "")

    assert result["success"] is True
    prompt = captured["prompt"]
    assert "【关系证据】" in prompt
    assert "R1 属于：BERT → 预训练语言模型" in prompt
    assert "证据：BERT 属于预训练语言模型。" in prompt
    assert "[1] a.md" in prompt
    citations = events[-1]["result"]["citations"]
    assert [row["index"] for row in citations] == ["R1", 1]
    relation_cite = citations[0]
    assert relation_cite["source_type"] == "relation"
    assert relation_cite["file_path"] == "Notes/RAG.md"
    # 关系证据不算原文来源，引用质量只统计笔记证据。
    assert events[-1]["result"]["citation_quality"]["source_count"] == 1


def test_lightrag_graph_context_is_background_not_citation(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_semantic_objects_v2", True)
    events: list = []
    handler = _handler(events)
    captured: dict = {}
    _patch_retrieval(
        monkeypatch,
        [
            {"content": "图谱上下文片段", "file_path": "", "source_type": "lightrag_graph", "score": 0.5},
            {"content": "无路径来源", "file_path": "", "source_type": "vector", "score": 0.4},
        ],
    )

    def fake_stream(prompt, **_kwargs):
        captured["prompt"] = prompt
        return "知识库中没有找到与该问题直接相关的资料。"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    handler._answer_with_rag({}, "图谱问题", "")

    prompt = captured["prompt"]
    assert "【图谱背景】" in prompt
    assert "图谱上下文片段" in prompt
    assert "无路径来源" not in prompt
    assert events[-1]["result"]["citations"] == []


def test_every_citation_is_reachable(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_semantic_objects_v2", True)
    events: list = []
    handler = _handler(events)
    _patch_retrieval(
        monkeypatch,
        [
            {
                "content": "直接证据",
                "file_path": "Notes/a.md",
                "file_name": "a.md",
                "source_type": "vector",
                "score": 0.8,
            },
            {"content": "无路径来源", "file_path": "", "source_type": "vector", "score": 0.4},
            {"content": "图谱上下文", "file_path": "", "source_type": "lightrag_graph", "score": 0.3},
        ],
        focus=[_focus_object()],
    )
    import sidecar.rag.relation_context as relation_mod

    monkeypatch.setattr(
        relation_mod,
        "retrieve_relation_context",
        lambda *_a, **_k: [
            {
                "relation_id": "rel-1",
                "relation_type": "IS_A",
                "relation_label": "属于",
                "source_name": "BERT",
                "target_name": "模型",
                "confidence": 0.8,
                "evidence_text": "",
                "file_path": "Notes/RAG.md",
                "section_title": "",
                "start_line": 1,
                "end_line": 2,
            }
        ],
    )
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_k: "结论。[1][R1]")

    handler._answer_with_rag({}, "问题", "")

    for citation in events[-1]["result"]["citations"]:
        assert citation.get("file_path") or citation.get("object_id"), citation


# ---------------------------------------------------------------------------
# semantic_freshness：schema 落后/库为空/正常
# ---------------------------------------------------------------------------


def test_freshness_reports_missing_store(tmp_path: Path) -> None:
    assert semantic_freshness(tmp_path / "empty")["available"] is False


def test_freshness_flags_outdated_schema(tmp_path: Path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")
    store = SemanticStore(workspace)
    with store.connect() as conn:
        conn.execute("UPDATE schema_meta SET value = '5' WHERE key = 'schema_version'")

    freshness = semantic_freshness(workspace)

    assert freshness["available"] is True
    assert freshness["schema_version"] == 5
    assert freshness["schema_version_latest"] == SCHEMA_VERSION
    assert freshness["stale"] is True
    assert freshness["reason"] == "schema_outdated"
    assert freshness["documents"] == 1


def test_freshness_marks_current_schema_fresh(tmp_path: Path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")

    freshness = semantic_freshness(workspace)

    assert freshness["stale"] is False
    assert freshness["reason"] == ""
    assert freshness["last_compiled_at"] == "2026-08-01T00:00:00Z"


def test_retrieval_meta_carries_semantic_freshness(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_semantic_objects_v2", True)
    events: list = []
    handler = _handler(events)
    _patch_retrieval(monkeypatch, [])
    import sidecar.rag.semantic_freshness as freshness_mod

    monkeypatch.setattr(
        freshness_mod,
        "semantic_freshness",
        lambda *_a, **_k: {"available": False, "stale": True, "reason": "no_store"},
    )
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_k: "回答")

    handler._answer_with_rag({}, "问题", "")

    meta_events = [
        event
        for event in events
        if event.get("result", {}).get("type") == "rag_retrieval" and event["result"].get("subtype") == "meta"
    ]
    assert meta_events
    assert meta_events[0]["result"]["data"]["semantic"]["reason"] == "no_store"
