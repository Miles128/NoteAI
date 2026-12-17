"""Stage B：图谱扩展召回（1 跳语义邻居 → 补充候选）。"""

from __future__ import annotations

from pathlib import Path

from sidecar.rag.graph_expand import expand_graph_candidates
from sidecar.rag.retriever import _merge_extra_recall
from sidecar.semantic.store import SemanticStore

from config import config

_FOCUS = [
    {
        "object_id": "entity-1",
        "object_kind": "entity",
        "source_label": "知识库对象·实体",
        "content": "BERT：预训练语言模型",
    }
]


def _seed_workspace(workspace: Path) -> Path:
    store = SemanticStore(workspace)
    store.initialize()
    with store.connect() as conn:
        conn.execute(
            """INSERT INTO documents(id, path, content_hash, title, topic, compiled_at)
               VALUES('doc-1', 'Notes/RAG.md', 'hash-1', 'RAG', 'RAG', '2026-08-01T00:00:00Z')"""
        )
        conn.execute(
            """INSERT INTO documents(id, path, content_hash, title, topic, compiled_at)
               VALUES('doc-2', 'Notes/LLM.md', 'hash-2', 'LLM', 'LLM', '2026-08-02T00:00:00Z')"""
        )
        for block_id, document_id in (("block-1", "doc-1"), ("block-2", "doc-2")):
            conn.execute(
                """INSERT INTO blocks(id, document_id, block_type, heading_path_json, ordinal,
                                      content, content_hash, start_line, end_line)
                   VALUES(?, ?, 'paragraph', '["检索"]', 0, '正文', 'block-hash', 1, 5)""",
                (block_id, document_id),
            )
        conn.execute(
            """INSERT INTO concepts(id, canonical_name, description, confidence, status)
               VALUES('concept-1', '预训练语言模型', '大规模语料预训练的模型', 0.9, 'active')"""
        )
        conn.execute(
            """INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)
               VALUES('entity-1', 'BERT', 'model', '预训练语言模型', 0.85, 'active')"""
        )
        conn.execute(
            """INSERT INTO semantic_mentions(object_kind, object_id, block_id)
               VALUES('entity', 'entity-1', 'block-1')"""
        )
        conn.execute(
            """INSERT INTO semantic_mentions(object_kind, object_id, block_id)
               VALUES('concept', 'concept-1', 'block-2')"""
        )
        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence,
                                     evidence_id, block_id, origin, edge_status, evidence_text)
               VALUES('rel-1', 'entity-1', 'IS_A', 'concept-1', 0.8, NULL, 'block-1',
                      'llm', 'active', 'BERT 属于预训练语言模型。')"""
        )
    return workspace


def _fake_hits(content: str = "邻居文档中的证据片段，说明混合检索把稠密与稀疏结果加权融合。"):
    def _search(workspace, *, query_dense, query_text="", top_k=10, topics=None, tags=None, file_paths=None):
        if not file_paths:
            return []
        return [
            {
                "id": f"chunk-{file_paths[0]}",
                "content": content,
                "file_path": file_paths[0],
                "dense_score": 0.62,
                "score": 0.62,
            }
        ]

    return _search


def test_expand_returns_neighbour_document_chunks(monkeypatch, tmp_path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")
    import sidecar.rag.index as index_mod
    import sidecar.rag.object_context as object_mod

    monkeypatch.setattr(object_mod, "retrieve_object_context", lambda *_a, **_k: list(_FOCUS))
    monkeypatch.setattr(index_mod, "hybrid_search", _fake_hits())

    items = expand_graph_candidates(
        str(workspace), "BERT 属于什么？", [0.1, 0.2], existing_paths={"Notes/RAG.md"}, query_text="BERT"
    )

    assert len(items) == 1
    item = items[0]
    assert item["file_path"] == "Notes/LLM.md"
    assert item["source_type"] == "semantic_graph"
    assert item["graph_reason"] == "relation_expand"
    assert 0.45 <= item["score"] <= 0.55


def test_expand_skips_already_retrieved_documents(monkeypatch, tmp_path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")
    import sidecar.rag.index as index_mod
    import sidecar.rag.object_context as object_mod

    monkeypatch.setattr(object_mod, "retrieve_object_context", lambda *_a, **_k: list(_FOCUS))
    monkeypatch.setattr(index_mod, "hybrid_search", _fake_hits())

    items = expand_graph_candidates(
        str(workspace),
        "BERT 属于什么？",
        [0.1, 0.2],
        existing_paths={"Notes/RAG.md", "Notes/LLM.md"},
    )

    assert items == []


def test_expand_returns_empty_without_semantic_store(monkeypatch, tmp_path) -> None:
    import sidecar.rag.object_context as object_mod

    monkeypatch.setattr(object_mod, "retrieve_object_context", lambda *_a, **_k: list(_FOCUS))

    assert expand_graph_candidates(str(tmp_path / "missing"), "问题", [0.1]) == []


def test_expand_returns_empty_without_focus_objects(monkeypatch, tmp_path) -> None:
    workspace = _seed_workspace(tmp_path / "ws")
    import sidecar.rag.object_context as object_mod

    monkeypatch.setattr(object_mod, "retrieve_object_context", lambda *_a, **_k: [])

    assert expand_graph_candidates(str(workspace), "问题", [0.1]) == []


def test_cache_key_separates_graph_expand(monkeypatch) -> None:
    from sidecar.rag import retriever

    monkeypatch.setattr(config, "rag_semantic_expand", False)
    off_key = retriever._cache_key("问题", None, None)

    monkeypatch.setattr(config, "rag_semantic_expand", True)
    on_key = retriever._cache_key("问题", None, None)

    assert on_key != off_key
    assert on_key.endswith("::gx=1")


def test_merge_extra_recall_keeps_graph_candidates_distinct() -> None:
    results = [
        {"id": "a", "content": "已有原文证据片段", "file_path": "Notes/a.md", "score": 0.7},
    ]
    extra = [
        {"id": "a", "content": "已有原文证据片段", "file_path": "Notes/a.md", "score": 0.5},
        {"id": "b", "content": "邻居文档片段", "file_path": "Notes/b.md", "score": 0.5},
    ]

    merged, added = _merge_extra_recall(results, extra, candidate_k=5)

    assert added == 1
    assert [item["id"] for item in merged] == ["a", "b"]


def test_retrieve_merges_graph_candidates(monkeypatch, tmp_path) -> None:
    from sidecar.rag import retriever

    _seed_workspace(tmp_path)
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_semantic_expand", True)
    monkeypatch.setattr(config, "rag_rerank_enabled", False)
    monkeypatch.setattr(config, "rag_hyde_enabled", False)

    import sidecar.rag.context_expand as context_mod
    import sidecar.rag.embedder as embedder_mod
    import sidecar.rag.index as index_mod
    import sidecar.rag.object_context as object_mod

    monkeypatch.setattr(embedder_mod, "encode_query", lambda _q: {"dense_vec": [0.1, 0.2]})
    monkeypatch.setattr(object_mod, "retrieve_object_context", lambda *_a, **_k: list(_FOCUS))

    def _hybrid(workspace, *, query_dense, query_text="", top_k=10, topics=None, tags=None, file_paths=None):
        if file_paths:
            return [
                {
                    "id": "graph-1",
                    "content": "邻居文档中的证据片段，说明混合检索把稠密与稀疏结果加权融合。",
                    "file_path": "Notes/b.md",
                    "score": 0.5,
                }
            ]
        return [
            {
                "id": "main-1",
                "content": "主线命中片段，介绍稠密与稀疏混合检索的基本做法与权重设置。",
                "file_path": "Notes/a.md",
                "score": 0.7,
            }
        ]

    monkeypatch.setattr(index_mod, "hybrid_search", _hybrid)
    monkeypatch.setattr(context_mod, "expand_retrieval_context", lambda results, **_k: results)
    retriever.clear_query_cache()

    payload = retriever.retrieve("混合检索")

    paths = [item["file_path"] for item in payload["results"]]
    assert "Notes/b.md" in paths
    assert payload["retrieval_debug"]["graph_expand_added"] == 1
    assert payload["retrieval_debug"]["graph_expand_enabled"] is True


def test_retrieve_skips_graph_expand_when_disabled(monkeypatch, tmp_path) -> None:
    from sidecar.rag import retriever

    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_semantic_expand", False)
    monkeypatch.setattr(config, "rag_rerank_enabled", False)
    monkeypatch.setattr(config, "rag_hyde_enabled", False)

    import sidecar.rag.context_expand as context_mod
    import sidecar.rag.embedder as embedder_mod
    import sidecar.rag.index as index_mod

    monkeypatch.setattr(embedder_mod, "encode_query", lambda _q: {"dense_vec": [0.1, 0.2]})
    calls: list[list[str]] = []

    def _hybrid(workspace, *, query_dense, query_text="", top_k=10, topics=None, tags=None, file_paths=None):
        calls.append(list(file_paths or []))
        return []

    monkeypatch.setattr(index_mod, "hybrid_search", _hybrid)
    monkeypatch.setattr(context_mod, "expand_retrieval_context", lambda results, **_k: results)
    retriever.clear_query_cache()

    payload = retriever.retrieve("混合检索")

    assert calls == [[]]
    assert payload["retrieval_debug"]["graph_expand_added"] == 0
