"""检索链路上的可选依赖/外部服务失败必须可观测（degrade_stats 计数）。"""

from __future__ import annotations

import socket

import pytest
from sidecar.rag import degrade_stats, index_query, reranker, web_search
from sidecar.rag.chat_support import _session_topic_anchors


@pytest.fixture(autouse=True)
def _reset_stats(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda _host, port, *_a, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 443))],
    )
    degrade_stats.reset()
    yield
    degrade_stats.reset()


def _boom(*_args, **_kwargs):
    raise RuntimeError("boom")


def test_web_search_provider_failure_is_recorded(monkeypatch):
    monkeypatch.setattr(web_search.requests, "get", _boom)

    assert web_search.duckduckgo_search("noteai") == []

    stats = degrade_stats.snapshot()["web_search"]
    assert stats["count"] == 1
    assert "boom" in stats["last_error"]["message"]


def test_fetch_page_content_failure_is_recorded(monkeypatch):
    monkeypatch.setattr(web_search, "_is_safe_url", lambda _url: True)
    monkeypatch.setattr(web_search.requests, "get", _boom)

    assert web_search.fetch_page_content("https://example.com/a") == ""
    assert degrade_stats.snapshot()["web_search"]["count"] == 1


def test_index_query_failure_is_recorded(monkeypatch):
    monkeypatch.setattr(index_query, "_get_collection", _boom)

    assert index_query.fetch_chunks_by_file("/ws", "Notes/a.md") == []
    assert index_query._get_chunks_by_file("/ws", "Notes/a.md") == []
    assert degrade_stats.snapshot()["index_query"]["count"] == 2


def test_reranker_load_failure_is_recorded(monkeypatch):
    monkeypatch.setattr(reranker, "rerank_enabled", lambda: True)
    monkeypatch.setattr(reranker, "_load_onnx_reranker", _boom)
    monkeypatch.setattr(reranker, "_RERANKER", None)
    monkeypatch.setattr(reranker, "_RERANKER_DISABLED_UNTIL", 0.0)

    assert reranker.get_reranker() is None
    assert degrade_stats.snapshot()["reranker"]["count"] == 1


def test_topic_anchoring_failure_is_recorded(monkeypatch):
    monkeypatch.setattr("sidecar.rag.chat_support._jieba_analyse_available", lambda: True)
    monkeypatch.setattr("sidecar.rag.chat_support._extractive_compress", _boom)
    history = [{"role": "user", "content": "a"}] * 7

    assert _session_topic_anchors(history) == []
    assert degrade_stats.snapshot()["topic_anchoring"]["count"] == 1
