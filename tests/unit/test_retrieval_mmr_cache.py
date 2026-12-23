from __future__ import annotations

from sidecar.rag import retriever
from sidecar.rag.retrieval_policy import make_cache_key, mmr_select


def test_make_cache_key_ignores_none_and_sorts_dict_keys() -> None:
    a = make_cache_key("ws", {"a": 1, "b": 2}, None)
    b = make_cache_key("ws", {"b": 2, "a": 1})
    assert a == b
    assert make_cache_key("ws", []) != make_cache_key("ws")


def test_mmr_select_diversifies_dense_vectors() -> None:
    items = [
        {"id": "a", "score": 0.9, "dense_vec": [1.0, 0.0]},
        {"id": "b", "score": 0.88, "dense_vec": [0.99, 0.01]},
        {"id": "c", "score": 0.7, "dense_vec": [0.0, 1.0]},
    ]
    picked = mmr_select(items, 2, vector_key="dense_vec", text_key="text", lambda_param=0.5)
    assert [p["id"] for p in picked] == ["a", "c"]


def test_mmr_select_falls_back_to_lexical_when_vectors_missing() -> None:
    items = [
        {"id": 1, "score": 0.8, "content": "知识图谱 实体关系"},
        {"id": 2, "score": 0.79, "content": "知识图谱 实体关系"},
        {"id": 3, "score": 0.6, "content": "向量检索 嵌入模型"},
        {"id": 4, "score": 0.5, "content": "短"},
    ]
    picked = mmr_select(items[:3], 2, vector_key="dense_vec", text_key="content", lambda_param=0.5)
    assert len(picked) == 2
    assert {p["id"] for p in picked} != {1, 2}
    assert mmr_select(items, 0) == []


def test_retriever_cache_key_separates_modes_and_graph_flag(monkeypatch) -> None:
    monkeypatch.setattr("sidecar.rag.retriever.lightrag_mode", lambda: "off")
    monkeypatch.setattr("sidecar.rag.retriever.graph_expand_enabled", lambda: False)
    base = retriever._cache_key("问题", ["T"], None)
    monkeypatch.setattr("sidecar.rag.retriever.lightrag_mode", lambda: "graph")
    assert retriever._cache_key("问题", ["T"], None) != base
    monkeypatch.setattr("sidecar.rag.retriever.lightrag_mode", lambda: "off")
    monkeypatch.setattr("sidecar.rag.retriever.graph_expand_enabled", lambda: True)
    assert retriever._cache_key("问题", ["T"], None) != base
