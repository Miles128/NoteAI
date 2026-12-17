"""RAG 可选通道（LightRAG / 图谱扩展 / HyDE）降级可观测性测试。"""

from __future__ import annotations

import pytest
from sidecar.rag import degrade_stats, retriever
from sidecar.rag.chat_support import _build_retrieval_meta

from config import config


@pytest.fixture(autouse=True)
def _reset_stats():
    degrade_stats.reset()
    yield
    degrade_stats.reset()


def _boom(*_args, **_kwargs):
    raise RuntimeError("boom")


def _stub_pipeline(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "workspace_path", str(tmp_path))
    monkeypatch.setattr(config, "rag_rerank_enabled", False)
    monkeypatch.setattr(config, "rag_hyde_enabled", False)
    monkeypatch.setattr(config, "rag_semantic_expand", False)
    monkeypatch.setattr(config, "rag_lightrag_mode", "off")
    monkeypatch.setattr(retriever, "_get_cached", lambda *_a, **_k: None)
    monkeypatch.setattr(retriever, "_set_cached", lambda *_a, **_k: None)
    monkeypatch.setattr("sidecar.rag.embedder.encode_query", lambda _q: {"dense_vec": [0.1, 0.2]})
    monkeypatch.setattr("sidecar.rag.index.hybrid_search", lambda *_a, **_k: [])
    monkeypatch.setattr("sidecar.rag.context_expand.expand_retrieval_context", lambda results, **_k: results)


def test_lightrag_failure_marks_channel_degraded(monkeypatch, tmp_path):
    _stub_pipeline(monkeypatch, tmp_path)
    monkeypatch.setattr(config, "rag_lightrag_mode", "chunks")
    monkeypatch.setattr(retriever, "_lightrag_recall_items", _boom)

    debug = retriever.retrieve("测试问题")["retrieval_debug"]

    assert debug["lightrag_status"] == "error"
    assert debug["degraded"] == ["lightrag"]
    stats = degrade_stats.snapshot()
    assert stats["lightrag"]["count"] == 1
    assert "boom" in stats["lightrag"]["last_error"]["message"]


def test_graph_expand_failure_marks_channel_degraded(monkeypatch, tmp_path):
    _stub_pipeline(monkeypatch, tmp_path)
    monkeypatch.setattr(config, "rag_semantic_expand", True)
    monkeypatch.setattr(retriever, "_graph_expand_items", _boom)

    debug = retriever.retrieve("测试问题")["retrieval_debug"]

    assert debug["graph_expand_status"] == "error"
    assert debug["degraded"] == ["graph_expand"]
    assert degrade_stats.snapshot()["graph_expand"]["count"] == 1


def test_healthy_channels_are_not_marked_degraded(monkeypatch, tmp_path):
    _stub_pipeline(monkeypatch, tmp_path)
    monkeypatch.setattr(config, "rag_semantic_expand", True)
    monkeypatch.setattr(retriever, "_graph_expand_items", lambda *_a, **_k: [])

    debug = retriever.retrieve("测试问题")["retrieval_debug"]

    assert debug["degraded"] == []
    assert degrade_stats.snapshot()["graph_expand"]["count"] == 0


def test_degrade_stats_reset_and_shape():
    degrade_stats.record("hyde", RuntimeError("timeout"))
    snap = degrade_stats.snapshot()
    assert set(snap) == set(degrade_stats.CHANNELS)
    assert snap["hyde"]["count"] == 1
    assert snap["hyde"]["last_error"]["message"] == "timeout"
    assert snap["lightrag"] == {"count": 0, "last_error": None}

    degrade_stats.reset()
    assert degrade_stats.snapshot()["hyde"]["count"] == 0


def test_injection_failure_marks_debug_and_stats():
    from sidecar.rag.chat_answer import _note_injection_failure

    debug: dict = {"degraded": []}
    _note_injection_failure(debug, "relation_context", RuntimeError("db locked"))
    _note_injection_failure(debug, "relation_context", RuntimeError("db locked again"))

    assert debug["degraded"] == ["relation_context"]
    snap = degrade_stats.snapshot()
    assert snap["relation_context"]["count"] == 2
    assert "db locked again" in snap["relation_context"]["last_error"]["message"]


def test_injection_failure_without_debug_dict_still_counts():
    from sidecar.rag.chat_answer import _note_injection_failure

    _note_injection_failure(None, "topic_overview", RuntimeError("boom"))
    assert degrade_stats.snapshot()["topic_overview"]["count"] == 1


def test_retrieval_meta_surfaces_degraded_channels():
    meta = _build_retrieval_meta("workspace", False, None, {"degraded": ["hyde"]}, [])
    assert meta["degraded"] == ["hyde"]

    legacy = _build_retrieval_meta("workspace", False, None, {}, [])
    assert legacy["degraded"] == []
