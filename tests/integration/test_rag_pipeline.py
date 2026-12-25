"""Cross-module RAG and RPC integration tests using local deterministic embeddings."""

from __future__ import annotations

import numpy as np
import pytest
from sidecar.rag.chunker import chunk_file
from sidecar.rag.embedder import encode_query
from sidecar.rag.index import build_index, clear_collection_cache, delete_by_file, hybrid_search, index_exists

from config import config


@pytest.fixture(autouse=True)
def _release_rag_collections():
    yield
    clear_collection_cache()


def test_chunk_index_search_and_delete_pipeline(tmp_path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    sources = [
        (
            "Notes/医疗.md",
            "---\ntopic: 医疗\ntags:\n  - AI\n---\n## 诊断\n人工智能辅助医学影像诊断。\n",
        ),
        (
            "Notes/编程.md",
            "## Python\nPython 用于编写数据管道和自动化工具。\n",
        ),
    ]
    chunks = [chunk for path, text in sources for chunk in chunk_file(path, text)]
    embeddings = []
    for chunk in chunks:
        vector = np.zeros(512, dtype=np.float32)
        vector[0 if chunk["file_path"] == "Notes/医疗.md" else 1] = 1.0
        embeddings.append({"id": chunk["id"], "dense_vec": vector.tolist()})

    result = build_index(str(workspace), chunks, embeddings)
    assert result["success"] is True
    assert index_exists(str(workspace)) is True

    medical_ids = {c["id"] for c in chunks if c["file_path"] == "Notes/医疗.md"}
    hits = hybrid_search(
        str(workspace),
        query_dense=embeddings[0]["dense_vec"],
        query_text="人工智能",
        top_k=3,
    )
    assert hits and hits[0]["id"] in medical_ids

    removed = delete_by_file(str(workspace), "Notes/医疗.md")
    assert removed and {chunk["id"] for chunk in removed} == medical_ids
    assert index_exists(str(workspace)) is True

    remaining = hybrid_search(
        str(workspace),
        query_dense=embeddings[-1]["dense_vec"],
        query_text="Python",
        top_k=3,
    )
    assert remaining and all(hit["file_path"] == "Notes/编程.md" for hit in remaining)


@pytest.mark.parametrize(
    ("query", "expected_dim"),
    [("", None), ("test query", 512)],
    ids=["empty", "model_vector"],
)
def test_encode_query_contract(query: str, expected_dim: int | None, monkeypatch: pytest.MonkeyPatch) -> None:
    class _DeterministicModel:
        def embed(self, texts):
            return iter([np.full(512, 0.25, dtype=np.float32) for _ in texts])

    monkeypatch.setattr("sidecar.rag.embedder._get_dense_model", lambda *a, **kw: _DeterministicModel())
    result = encode_query(query)
    if expected_dim is None:
        assert result.get("dense_vec") is None
    else:
        assert len(result["dense_vec"]) == expected_dim
        assert all(abs(float(v) - 0.25) < 1e-6 for v in result["dense_vec"])


@pytest.mark.parametrize(
    ("method", "params", "rag_enabled", "ai_chat_enabled"),
    [
        ("rag_rebuild_index", {}, False, True),
        ("rag_chat", {"question": "什么是 RAG？"}, True, False),
    ],
)
def test_rpc_chat_and_rebuild_respect_feature_gates(
    rpc_client, monkeypatch: pytest.MonkeyPatch, method: str, params: dict, rag_enabled: bool, ai_chat_enabled: bool
) -> None:
    monkeypatch.setattr(config, "ai_enabled", True)
    monkeypatch.setattr(config, "rag_enabled", rag_enabled)
    monkeypatch.setattr(config, "ai_chat_enabled", ai_chat_enabled)

    response = rpc_client.call(method, params)
    assert "error" not in response
    assert response["result"]["success"] is False
    assert response["result"]["message"]
