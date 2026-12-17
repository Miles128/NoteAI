"""Unit tests for the optional LightRAG recall channel (no real index needed)."""

from __future__ import annotations

import asyncio
import sys
import time
import types

import pytest
import sidecar.rag.lightrag_engine as engine
import sidecar.rag.retriever as retriever

from config import config


class _FakeQueryParam:
    """替身 QueryParam：CI 未安装可选依赖 lightrag 时也能验证参数透传。"""

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


@pytest.fixture(autouse=True)
def _isolate_workspace(monkeypatch):
    """避免测试误用真实工作区建库/加载真实 Embedding 模型。"""
    monkeypatch.setattr(config, "workspace_path", "")
    monkeypatch.setattr(config, "rag_lightrag_mode", "off")
    monkeypatch.setattr(engine, "_DISABLED_UNTIL", 0.0)
    yield
    engine.reset_engine()


class TestMode:
    def test_default_is_off(self, monkeypatch):
        monkeypatch.setattr(config, "rag_lightrag_mode", "off")
        assert retriever.lightrag_mode() == "off"
        assert retriever.lightrag_enabled() is False

    def test_invalid_value_falls_back_to_off(self, monkeypatch):
        monkeypatch.setattr(config, "rag_lightrag_mode", "graph-mode")
        assert retriever.lightrag_mode() == "off"

    def test_graph_mode_enables_channel(self, monkeypatch):
        monkeypatch.setattr(config, "rag_lightrag_mode", "graph")
        assert retriever.lightrag_mode() == "graph"
        assert retriever.lightrag_enabled() is True

    def test_cache_key_separates_modes(self, monkeypatch):
        monkeypatch.setattr(config, "workspace_path", "/tmp/ws")
        monkeypatch.setattr(config, "rag_lightrag_mode", "off")
        off_key = retriever._cache_key("问题", None, None)

        monkeypatch.setattr(config, "rag_lightrag_mode", "chunks")
        assert retriever._cache_key("问题", None, None) != off_key


class TestRecallGuards:
    def test_returns_empty_when_dependency_missing(self, monkeypatch, tmp_path):
        monkeypatch.setattr(engine, "_AVAILABILITY", False)
        assert engine.recall("问题", workspace=str(tmp_path)) == []

    def test_returns_empty_during_cooldown(self, monkeypatch, tmp_path):
        monkeypatch.setattr(engine, "_AVAILABILITY", True)
        monkeypatch.setattr(engine, "_DISABLED_UNTIL", time.time() + 60)
        assert engine.recall("问题", workspace=str(tmp_path)) == []

    def test_returns_empty_without_workspace(self, monkeypatch):
        monkeypatch.setattr(engine, "_AVAILABILITY", True)
        assert engine.recall("问题", workspace="") == []

    def test_returns_empty_for_off_mode(self, monkeypatch, tmp_path):
        monkeypatch.setattr(engine, "_AVAILABILITY", True)
        assert engine.recall("问题", workspace=str(tmp_path), mode="off") == []

    def test_skips_when_index_missing(self, monkeypatch, tmp_path):
        monkeypatch.setattr(engine, "_AVAILABILITY", True)
        monkeypatch.setattr(config, "rag_lightrag_mode", "chunks")

        assert engine.recall("问题", workspace=str(tmp_path)) == []
        assert not engine.storage_dir(str(tmp_path)).exists()
        assert engine._ENGINES == {}


class TestMerge:
    def test_dedupes_and_reranks(self):
        base = [{"id": "a", "file_path": "Notes/a.md", "content": "证据 A", "score": 0.9}]
        extra = [
            {"id": "a", "file_path": "Notes/a.md", "content": "证据 A", "score": 0.95},
            {"id": "b", "file_path": "Notes/b.md", "content": "证据 B", "score": 0.85},
            {"id": "c", "file_path": "", "content": "图谱召回", "score": 0.5},
        ]

        merged, added = retriever._merge_extra_recall(base, extra, 12)

        assert added == 2
        assert [row["id"] for row in merged] == ["a", "b", "c"]

    def test_ignores_empty_content(self):
        merged, added = retriever._merge_extra_recall([], [{"id": "x", "content": "  "}], 5)
        assert merged == []
        assert added == 0

    def test_respects_candidate_cap(self):
        extra = [
            {"id": str(i), "file_path": f"Notes/{i}.md", "content": f"证据 {i}", "score": 0.9 - i / 100}
            for i in range(5)
        ]
        merged, added = retriever._merge_extra_recall([], extra, 2)
        assert added == 5
        assert len(merged) == 2


class TestRecallItems:
    def test_clamps_top_k_and_forwards_mode(self, monkeypatch):
        captured: dict = {}

        def fake_recall(question, **kwargs):
            captured["question"] = question
            captured.update(kwargs)
            return []

        monkeypatch.setattr("sidecar.rag.lightrag_engine.recall", fake_recall)
        monkeypatch.setattr(config, "rag_lightrag_mode", "graph")

        retriever._lightrag_recall_items("问题", "/tmp/ws", 2)

        assert captured["question"] == "问题"
        assert captured["top_k"] == 4
        assert captured["workspace"] == "/tmp/ws"
        assert captured["mode"] == "graph"


class _FakeVdb:
    def __init__(self):
        self.top_k: list[int] = []

    async def query(self, question, top_k=3, query_embedding=None):
        self.top_k.append(top_k)
        return [{"id": "c1", "content": "块证据", "file_path": "a.md", "distance": 0.7}]


class _FakeRag:
    def __init__(self):
        self.chunks_vdb = _FakeVdb()
        self.aquery_params: list = []

    async def aquery(self, question, param=None):
        self.aquery_params.append(param)
        return "图谱上下文"


def _run_recall_async(monkeypatch, tmp_path, mode):
    fake = _FakeRag()
    lightrag_module = types.ModuleType("lightrag")
    vars(lightrag_module)["QueryParam"] = _FakeQueryParam
    monkeypatch.setitem(sys.modules, "lightrag", lightrag_module)

    async def _aget(_workspace):
        return fake

    monkeypatch.setattr(engine, "_aget_engine", _aget)
    monkeypatch.setattr("sidecar.rag.embedder.encode_query", lambda _q: {"dense_vec": [0.1, 0.2]})
    items = asyncio.run(engine._recall_async(str(tmp_path), "检索增强生成怎么实现", 3, mode))
    return items, fake


class TestAsyncRecall:
    def test_chunks_mode_skips_graph_query(self, monkeypatch, tmp_path):
        items, fake = _run_recall_async(monkeypatch, tmp_path, "chunks")

        assert fake.aquery_params == []
        assert [item["source_type"] for item in items] == ["lightrag"]

    def test_graph_mode_reuses_local_keywords(self, monkeypatch, tmp_path):
        items, fake = _run_recall_async(monkeypatch, tmp_path, "graph")

        assert len(fake.aquery_params) == 1
        param = fake.aquery_params[0]
        assert param.ll_keywords == engine._local_keywords("检索增强生成怎么实现")
        assert isinstance(param.ll_keywords, list)
        assert [item["source_type"] for item in items] == ["lightrag", "lightrag_graph"]


class TestIndexGuard:
    def test_detects_chunk_store(self, tmp_path):
        base = engine.storage_dir(str(tmp_path))
        base.mkdir(parents=True)
        assert engine.has_index(str(tmp_path)) is False

        (base / "vdb_chunks.json").write_text("{}", encoding="utf-8")
        assert engine.has_index(str(tmp_path)) is True


class TestPathResolution:
    def test_resolves_unique_basename_via_manifest(self, tmp_path, monkeypatch):
        from sidecar.rag.index import save_manifest

        save_manifest(
            str(tmp_path),
            {"version": 1, "files": {"Notes/AI/rag.md": {"chunks": []}, "Notes/other.md": {"chunks": []}}},
        )
        monkeypatch.setattr(config, "workspace_path", str(tmp_path))

        assert engine._resolve_path(str(tmp_path), "rag.md") == "Notes/AI/rag.md"

    def test_leaves_ambiguous_basename_unresolved(self, tmp_path):
        from sidecar.rag.index import save_manifest

        save_manifest(
            str(tmp_path),
            {"version": 1, "files": {"Notes/A/rag.md": {"chunks": []}, "Notes/B/rag.md": {"chunks": []}}},
        )

        assert engine._resolve_path(str(tmp_path), "rag.md") == ""

    def test_keeps_existing_relative_path(self, tmp_path):
        target = tmp_path / "Notes" / "AI"
        target.mkdir(parents=True)
        (target / "rag.md").write_text("# RAG", encoding="utf-8")

        assert engine._resolve_path(str(tmp_path), "Notes/AI/rag.md") == "Notes/AI/rag.md"
