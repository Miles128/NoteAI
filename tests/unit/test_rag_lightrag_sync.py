"""LightRAG 增量同步（标脏 + 空闲批量入库）单元测试。"""

from __future__ import annotations

import asyncio
import time

import pytest
import sidecar.rag.lightrag_engine as engine
import sidecar.rag.lightrag_sync as sync

from config import config


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "workspace_path", str(tmp_path))
    monkeypatch.setattr(config, "rag_lightrag_mode", "chunks")
    # 默认把空闲间隔拉长，避免测试末尾定时器真的触发；需要触发时由用例覆盖。
    monkeypatch.setattr(sync, "IDLE_SECONDS", 3600.0)
    sync.cancel_timer()
    yield tmp_path
    sync.cancel_timer()


def _make_index(workspace) -> None:
    base = engine.storage_dir(str(workspace))
    base.mkdir(parents=True, exist_ok=True)
    (base / "vdb_chunks.json").write_text("{}", encoding="utf-8")


def _write_note(workspace, rel: str, text: str) -> None:
    path = workspace / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class TestMarkDirty:
    def test_noop_when_disabled(self, workspace, monkeypatch):
        monkeypatch.setattr(config, "rag_lightrag_mode", "off")
        _make_index(workspace)

        assert sync.mark_dirty(str(workspace), ["Notes/a.md"]) == 0
        assert sync.pending(str(workspace)) == []

    def test_noop_without_index(self, workspace):
        assert sync.mark_dirty(str(workspace), ["Notes/a.md"]) == 0
        assert sync.pending(str(workspace)) == []

    def test_merges_paths(self, workspace):
        _make_index(workspace)

        assert sync.mark_dirty(str(workspace), ["Notes/a.md"]) == 1
        assert sync.mark_dirty(str(workspace), ["Notes/b.md", "Notes/a.md"]) == 2
        assert sync.pending(str(workspace)) == ["Notes/a.md", "Notes/b.md"]


class TestSyncNow:
    def test_ingests_and_clears(self, workspace, monkeypatch):
        _make_index(workspace)
        _write_note(workspace, "Notes/a.md", "# 标题\n\n正文")
        sync.mark_dirty(str(workspace), ["Notes/a.md"])

        captured: dict = {}

        def fake_ingest(ws, documents, *, replace=False):
            captured["ws"] = ws
            captured["documents"] = documents
            captured["replace"] = replace
            return len(documents)

        monkeypatch.setattr("sidecar.rag.lightrag_engine.ingest", fake_ingest)

        result = sync.sync_now(str(workspace))

        assert result == {"synced": 1, "dropped": 0, "pending": 0}
        assert captured["replace"] is True
        assert captured["documents"] == [("Notes/a.md", "# 标题\n\n正文")]
        assert sync.pending(str(workspace)) == []

    def test_keeps_dirty_on_failure(self, workspace, monkeypatch):
        _make_index(workspace)
        _write_note(workspace, "Notes/a.md", "正文")
        sync.mark_dirty(str(workspace), ["Notes/a.md"])
        monkeypatch.setattr("sidecar.rag.lightrag_engine.ingest", lambda *_a, **_k: 0)

        result = sync.sync_now(str(workspace))

        assert result["synced"] == 0
        assert sync.pending(str(workspace)) == ["Notes/a.md"]

    def test_drops_missing_files(self, workspace, monkeypatch):
        _make_index(workspace)
        sync.mark_dirty(str(workspace), ["Notes/gone.md"])
        monkeypatch.setattr("sidecar.rag.lightrag_engine.ingest", lambda *_a, **_k: 0)

        result = sync.sync_now(str(workspace))

        assert result["dropped"] == 1
        assert sync.pending(str(workspace)) == []


class _FakeDocStatus:
    def __init__(self):
        self.deleted: list[str] = []

    async def get_doc_by_file_basename(self, basename):
        return ("doc-old", {}) if basename == "a.md" else None


class _FakeIngestRag:
    def __init__(self):
        self.doc_status = _FakeDocStatus()
        self.inserted: list[tuple[str, str]] = []

    async def adelete_by_doc_id(self, doc_id):
        self.doc_status.deleted.append(doc_id)

    async def ainsert(self, text, file_paths=None):
        self.inserted.append((text, file_paths))


class TestReplaceIngest:
    def test_replace_deletes_old_version(self, monkeypatch):
        fake = _FakeIngestRag()

        async def _aget(_workspace):
            return fake

        monkeypatch.setattr(engine, "_aget_engine", _aget)

        done = asyncio.run(engine._ingest_async("/tmp/ws", [("Notes/a.md", "正文")], True))

        assert done == 1
        assert fake.doc_status.deleted == ["doc-old"]
        assert fake.inserted == [("正文", "Notes/a.md")]

    def test_plain_ingest_keeps_old_version(self, monkeypatch):
        fake = _FakeIngestRag()

        async def _aget(_workspace):
            return fake

        monkeypatch.setattr(engine, "_aget_engine", _aget)

        asyncio.run(engine._ingest_async("/tmp/ws", [("Notes/a.md", "正文")], False))

        assert fake.doc_status.deleted == []


class TestIdleTimer:
    def test_schedule_if_pending_resumes(self, workspace, monkeypatch):
        _make_index(workspace)
        sync.mark_dirty(str(workspace), ["Notes/a.md"])
        calls: list[str] = []
        monkeypatch.setattr(sync, "_schedule_sync", calls.append)

        assert sync.schedule_if_pending(str(workspace)) == 1
        assert calls == [str(workspace)]

    def test_fires_after_idle(self, workspace, monkeypatch):
        _make_index(workspace)
        _write_note(workspace, "Notes/a.md", "正文")
        monkeypatch.setattr(sync, "IDLE_SECONDS", 0.05)
        monkeypatch.setattr("sidecar.rag.lightrag_engine.ingest", lambda *_a, **_k: 1)

        sync.mark_dirty(str(workspace), ["Notes/a.md"])

        deadline = time.time() + 2.0
        while time.time() < deadline and sync.pending(str(workspace)):
            time.sleep(0.02)
        assert sync.pending(str(workspace)) == []
