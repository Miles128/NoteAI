"""P0：有界 2 跳关系路径（relation_paths）与 chat_answer P 段注入。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from sidecar.handlers.rag_handler import RagHandler
from sidecar.rag.relation_paths import retrieve_relation_paths
from sidecar.semantic.store import SemanticStore

from config import config

FOCUS = [{"object_id": "entity-1", "object_kind": "entity"}]


def _seed_workspace(workspace: Path) -> Path:
    store = SemanticStore(workspace)
    store.initialize()
    with store.connect() as conn:
        conn.execute(
            """INSERT INTO documents(id, path, content_hash, title, topic, compiled_at)
               VALUES('doc-1', 'Notes/RAG.md', 'hash-1', 'RAG', 'RAG', '2026-08-01T00:00:00Z')"""
        )
        conn.execute(
            """INSERT INTO blocks(id, document_id, block_type, heading_path_json, ordinal,
                                  content, content_hash, start_line, end_line)
               VALUES('block-1', 'doc-1', 'paragraph', '["检索"]', 0,
                      'BERT 属于预训练语言模型，后者使用 Transformer。', 'bh-1', 3, 9)"""
        )
        conn.execute(
            """INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)
               VALUES('entity-1', 'BERT', 'model', '预训练语言模型', 0.85, 'active')"""
        )
        conn.execute(
            """INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)
               VALUES('entity-2', 'Transformer', 'model', '注意力架构', 0.80, 'active')"""
        )
        conn.execute(
            """INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)
               VALUES('entity-3', 'GPT', 'model', '自回归模型', 0.82, 'active')"""
        )
        conn.execute(
            """INSERT INTO concepts(id, canonical_name, description, confidence, status)
               VALUES('concept-1', '预训练语言模型', '大规模语料预训练的模型', 0.9, 'active')"""
        )
        conn.execute(
            """INSERT INTO concepts(id, canonical_name, description, confidence, status)
               VALUES('concept-2', '注意力机制', '序列建模机制', 0.8, 'active')"""
        )
        conn.executemany(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence,
                                     evidence_id, block_id, origin, edge_status, evidence_text)
               VALUES(?, ?, ?, ?, ?, NULL, 'block-1', 'llm', 'active', ?)""",
            [
                ("rel-is-a", "entity-1", "IS_A", "concept-1", 0.86, "BERT 属于预训练语言模型。"),
                ("rel-uses", "concept-1", "USES", "entity-2", 0.75, "预训练语言模型使用 Transformer。"),
                ("rel-uses-gpt", "concept-1", "USES", "entity-3", 0.70, "预训练语言模型使用 GPT。"),
            ],
        )
        # 三跳边：路径只走两跳，不应出现在结果里。
        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence,
                                     evidence_id, block_id, origin, edge_status, evidence_text)
               VALUES('rel-requires', 'entity-2', 'REQUIRES', 'concept-2', 0.9, NULL, 'block-1',
                      'llm', 'active', 'Transformer 需要注意力机制。')"""
        )
        # 兜底共现边：不能作为路径的一跳。
        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence,
                                     evidence_id, block_id, origin, edge_status, evidence_text)
               VALUES('rel-related', 'entity-1', 'RELATED_TO', 'concept-2', 0.95, NULL, 'block-1',
                      'rule', 'active', '')"""
        )
    return workspace


def test_relation_paths_returns_two_hop_chain(tmp_path: Path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")

    paths = retrieve_relation_paths(workspace, FOCUS)

    assert paths, "应至少返回一条两跳路径"
    path = paths[0]
    assert [node["name"] for node in path["nodes"]] == ["BERT", "预训练语言模型", "Transformer"]
    assert [hop["relation_type"] for hop in path["hops"]] == ["IS_A", "USES"]
    assert [hop["relation_label"] for hop in path["hops"]] == ["属于", "使用"]
    assert path["hops"][0]["evidence_text"] == "BERT 属于预训练语言模型。"
    assert path["hops"][0]["file_path"] == "Notes/RAG.md"
    assert path["hops"][0]["section_title"] == "检索"
    assert (path["hops"][0]["start_line"], path["hops"][0]["end_line"]) == (3, 9)
    # 路径置信度取最弱一跳。
    assert path["score"] == 0.75


def test_relation_paths_skip_fallback_and_three_hop(tmp_path: Path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")

    paths = retrieve_relation_paths(workspace, FOCUS)

    types = {hop["relation_type"] for path in paths for hop in path["hops"]}
    names = {node["name"] for path in paths for node in path["nodes"]}
    assert "RELATED_TO" not in types
    assert "REQUIRES" not in types
    assert "注意力机制" not in names
    assert all(path["length"] == 2 for path in paths)


def test_relation_paths_respect_limit_and_empty_input(tmp_path: Path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")

    all_paths = retrieve_relation_paths(workspace, FOCUS)
    assert len(all_paths) == 2
    assert len(retrieve_relation_paths(workspace, FOCUS, limit=1)) == 1
    assert retrieve_relation_paths(workspace, []) == []
    assert retrieve_relation_paths(tmp_path / "missing", FOCUS) == []


def test_relation_paths_dedupe_reverse_walk(tmp_path: Path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")

    both_focus = retrieve_relation_paths(
        workspace,
        [
            {"object_id": "entity-1", "object_kind": "entity"},
            {"object_id": "entity-2", "object_kind": "entity"},
        ],
    )

    chains = [tuple(node["name"] for node in path["nodes"]) for path in both_focus]
    # 同一链条正反只保留一条，避免重复占用路径配额。
    assert (("BERT", "预训练语言模型", "Transformer") in chains) != (
        ("Transformer", "预训练语言模型", "BERT") in chains
    )
    assert len(chains) == len(set(chains))


# ---------------------------------------------------------------------------
# chat_answer：P 段注入
# ---------------------------------------------------------------------------


def _handler(events: list | None = None) -> RagHandler:
    events = events if events is not None else []
    return RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )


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


def _patch_retrieval(monkeypatch) -> None:
    import sidecar.rag.object_context as object_mod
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
    monkeypatch.setattr(object_mod, "retrieve_object_context", lambda *_a, **_k: [_focus_object()])


def _path_item() -> dict:
    return {
        "nodes": [
            {"id": "entity-1", "kind": "entity", "name": "BERT"},
            {"id": "concept-1", "kind": "concept", "name": "预训练语言模型"},
            {"id": "entity-2", "kind": "entity", "name": "Transformer"},
        ],
        "hops": [
            {
                "relation_type": "IS_A",
                "relation_label": "属于",
                "confidence": 0.86,
                "evidence_text": "BERT 属于预训练语言模型。",
                "file_path": "Notes/RAG.md",
                "section_title": "检索",
            },
            {
                "relation_type": "USES",
                "relation_label": "使用",
                "confidence": 0.75,
                "evidence_text": "预训练语言模型使用 Transformer。",
                "file_path": "Notes/RAG.md",
                "section_title": "检索",
            },
        ],
        "length": 2,
        "score": 0.75,
    }


def _patch_paths(monkeypatch, items: list[dict]) -> None:
    import sidecar.rag.relation_context as relation_mod
    import sidecar.rag.relation_paths as paths_mod
    import sidecar.semantic.communities as communities_mod

    monkeypatch.setattr(relation_mod, "retrieve_relation_context", lambda *_a, **_k: [])
    monkeypatch.setattr(paths_mod, "retrieve_relation_paths", lambda *_a, **_k: list(items))
    monkeypatch.setattr(communities_mod, "build_topic_overview", lambda *_a, **_k: [])


def _capture_stream(captured: dict):
    def _fake_stream(prompt, **_kwargs):
        captured["prompt"] = prompt
        return "结论。[1]"

    return _fake_stream


def test_rag_prompt_injects_relation_paths(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_relation_paths", True)
    events: list = []
    handler = _handler(events)
    captured: dict = {}
    _patch_retrieval(monkeypatch)
    _patch_paths(monkeypatch, [_path_item()])
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", _capture_stream(captured))

    result = handler._answer_with_rag({}, "BERT 属于什么？", "")

    assert result["success"] is True
    prompt = captured["prompt"]
    assert "【关系路径】" in prompt
    assert "P1 BERT —属于→ 预训练语言模型 —使用→ Transformer" in prompt
    assert "来源：Notes/RAG.md · 检索" in prompt
    # 路径不产生引用条目，也不计入引用质量。
    citations = events[-1]["result"]["citations"]
    assert [row["index"] for row in citations] == [1]
    assert events[-1]["result"]["citation_quality"]["source_count"] == 1


def test_rag_prompt_skips_relation_paths_when_disabled(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_relation_paths", False)
    handler = _handler()
    captured: dict = {}
    _patch_retrieval(monkeypatch)
    _patch_paths(monkeypatch, [_path_item()])
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", _capture_stream(captured))

    handler._answer_with_rag({}, "BERT 属于什么？", "")

    assert "P1 BERT —属于→" not in captured["prompt"]
