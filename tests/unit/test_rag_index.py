from pathlib import Path

import numpy as np
import pytest
import zvec
from sidecar.rag.index import (
    _empty_metadata,
    _filter_candidates,
    _load_metadata,
    _save_metadata,
    _update_metadata_index,
    build_index,
    clear_collection_cache,
    filter_usable_chunks,
    hybrid_search,
    index_exists,
    is_usable_chunk,
)
from sidecar.rag.index_core import _metadata_path


class TestIsUsableChunk:
    def test_content_present(self):
        assert is_usable_chunk({"content": "hello world"}) is True

    def test_empty_content(self):
        assert is_usable_chunk({"content": ""}) is False

    def test_whitespace_only(self):
        assert is_usable_chunk({"content": "   \t\n  "}) is False

    def test_missing_content_key(self):
        assert is_usable_chunk({}) is False

    def test_none_content(self):
        assert is_usable_chunk({"content": None}) is False


class TestFilterUsableChunks:
    def test_mixed_results(self):
        results = [
            {"content": "valid"},
            {"content": ""},
            {"content": "  "},
            {"content": "another valid"},
            {},
        ]
        filtered = filter_usable_chunks(results)
        assert len(filtered) == 2
        assert filtered[0]["content"] == "valid"
        assert filtered[1]["content"] == "another valid"

    def test_all_usable(self):
        results = [{"content": "a"}, {"content": "b"}]
        assert filter_usable_chunks(results) == results

    def test_none_usable(self):
        results = [{"content": ""}, {"content": "  "}, {}]
        assert filter_usable_chunks(results) == []

    def test_empty_list(self):
        assert filter_usable_chunks([]) == []


class TestMetadataIndex:
    @pytest.fixture
    def workspace(self, tmp_path: Path) -> Path:
        ws = tmp_path / "ws"
        ws.mkdir()
        return ws

    def test_empty_metadata(self, workspace: Path):
        assert index_exists(str(workspace)) is False

    def test_update_metadata_add(self, workspace: Path):
        meta = _empty_metadata()
        chunk = {
            "id": "c1",
            "file_path": "Notes/a/b/c.md",
            "topic": "a > b",
            "tags": ["tag1", "tag2"],
        }
        _update_metadata_index(meta, chunk, mode="add")
        assert "c1" in meta["topics"]["a > b"]
        assert "c1" in meta["tags"]["tag1"]
        assert "c1" in meta["tags"]["tag2"]
        assert "c1" in meta["files"]["Notes/a/b/c.md"]

    def test_update_metadata_remove(self, workspace: Path):
        meta = _empty_metadata()
        chunk = {"id": "c1", "file_path": "x.md", "topic": "a", "tags": ["t1"]}
        _update_metadata_index(meta, chunk, mode="add")
        _update_metadata_index(meta, chunk, mode="remove")
        assert meta["topics"] == {}
        assert meta["tags"] == {}
        assert meta["files"] == {}

    def test_save_and_load_metadata(self, workspace: Path):
        meta = _empty_metadata()
        meta["topics"]["t"] = ["c1"]
        _save_metadata(str(workspace), meta)
        loaded = _load_metadata(str(workspace))
        assert loaded["topics"]["t"] == ["c1"]

    def test_filter_candidates(self, workspace: Path):
        meta = _empty_metadata()
        c1 = {"id": "c1", "file_path": "x.md", "topic": "a > b", "tags": ["t1"]}
        c2 = {"id": "c2", "file_path": "y.md", "topic": "a > c", "tags": ["t2"]}
        c3 = {"id": "c3", "file_path": "z.md", "topic": "a > b", "tags": ["t2"]}
        for c in [c1, c2, c3]:
            _update_metadata_index(meta, c, mode="add")
        _save_metadata(str(workspace), meta)

        assert _filter_candidates(str(workspace), ["a > b"], None) == {"c1", "c3"}
        assert _filter_candidates(str(workspace), None, ["t2"]) == {"c2", "c3"}
        assert _filter_candidates(str(workspace), ["a > b"], ["t2"]) == {"c3"}
        assert _filter_candidates(str(workspace), None, None, ["y.md"]) == {"c2"}
        assert _filter_candidates(str(workspace), ["a > b"], None, ["y.md"]) == set()


class TestBuildAndSearch:
    @pytest.fixture
    def workspace(self, tmp_path: Path) -> Path:
        ws = tmp_path / "ws"
        ws.mkdir()
        return ws

    def test_build_index_and_search(self, workspace: Path):
        chunks = [
            {
                "id": "c1",
                "content": "人工智能在医疗诊断中的应用",
                "file_path": "Notes/AI/医疗.md",
                "topic": "AI > 医疗",
                "tags": ["AI", "医疗"],
                "section_title": "",
            },
            {
                "id": "c2",
                "content": "深度学习用于图像识别",
                "file_path": "Notes/AI/图像.md",
                "topic": "AI > 图像",
                "tags": ["AI", "CV"],
                "section_title": "",
            },
            {
                "id": "c3",
                "content": "Python 编程入门指南",
                "file_path": "Notes/编程/Python.md",
                "topic": "编程 > Python",
                "tags": ["Python"],
                "section_title": "",
            },
        ]
        embeddings = [
            {"dense_vec": np.random.rand(512).astype(np.float32).tolist()},
            {"dense_vec": np.random.rand(512).astype(np.float32).tolist()},
            {"dense_vec": np.random.rand(512).astype(np.float32).tolist()},
        ]

        result = build_index(str(workspace), chunks, embeddings)
        assert result["success"] is True
        assert result["chunk_count"] == 3
        assert index_exists(str(workspace)) is True

        # Use the first chunk's vector as query; should return itself
        hits = hybrid_search(
            str(workspace),
            query_dense=embeddings[0]["dense_vec"],
            query_text="人工智能 医疗",
            top_k=3,
        )
        assert len(hits) > 0
        assert hits[0]["id"] == "c1"

    def test_search_with_topic_filter(self, workspace: Path):
        chunks = [
            {
                "id": "c1",
                "content": "人工智能在医疗诊断中的应用",
                "file_path": "a.md",
                "topic": "T1",
                "tags": [],
                "section_title": "",
            },
            {
                "id": "c2",
                "content": "深度学习用于图像识别",
                "file_path": "b.md",
                "topic": "T2",
                "tags": [],
                "section_title": "",
            },
        ]
        embeddings = [
            {"dense_vec": ([1.0] + [0.0] * 511)},
            {"dense_vec": ([0.0] * 511 + [1.0])},
        ]
        build_index(str(workspace), chunks, embeddings)

        hits = hybrid_search(
            str(workspace),
            query_dense=embeddings[0]["dense_vec"],
            query_text="医疗 诊断",
            top_k=3,
            topics=["T1"],
        )
        assert len(hits) == 1
        assert hits[0]["id"] == "c1"

    def test_fts_used_after_build(self, workspace: Path):
        chunks = [
            {
                "id": "c1",
                "content": "关键词匹配测试内容",
                "file_path": "a.md",
                "topic": "T1",
                "tags": [],
                "section_title": "",
            },
        ]
        embeddings = [{"dense_vec": np.random.rand(512).astype(np.float32).tolist()}]
        build_index(str(workspace), chunks, embeddings)

        hits = hybrid_search(
            str(workspace),
            query_dense=embeddings[0]["dense_vec"],
            query_text="关键词",
            top_k=2,
        )
        assert hits
        assert any(hit.get("fts_used") for hit in hits)
        assert any(hit.get("sparse_score", 0) > 0 for hit in hits)

    def test_start_and_end_lines_roundtrip(self, workspace: Path):
        chunks = [
            {
                "id": "c1",
                "content": "带行号的片段内容",
                "file_path": "a.md",
                "topic": "T1",
                "tags": [],
                "section_title": "节",
                "start_line": 12,
                "end_line": 18,
            },
            {
                "id": "c2",
                "content": "没有行号的片段内容",
                "file_path": "b.md",
                "topic": "T1",
                "tags": [],
                "section_title": "",
            },
        ]
        embeddings = [
            {"dense_vec": ([1.0] + [0.0] * 511)},
            {"dense_vec": ([0.0] + [1.0] + [0.0] * 510)},
        ]
        build_index(str(workspace), chunks, embeddings)

        hits = hybrid_search(
            str(workspace),
            query_dense=embeddings[0]["dense_vec"],
            query_text="行号",
            top_k=2,
        )
        by_id = {hit["id"]: hit for hit in hits}
        assert (by_id["c1"]["start_line"], by_id["c1"]["end_line"]) == (12, 18)
        # 旧 chunk 没写行号时统一读回 None，前端据此不显示行号。
        assert by_id["c2"]["start_line"] is None
        assert by_id["c2"]["end_line"] is None

    def test_fts_survives_collection_cache_reset(self, workspace: Path):
        chunks = [
            {
                "id": "c1",
                "content": "重开集合后的 FTS 检索",
                "file_path": "a.md",
                "topic": "T1",
                "tags": [],
                "section_title": "",
            },
        ]
        embeddings = [{"dense_vec": np.random.rand(512).astype(np.float32).tolist()}]
        build_index(str(workspace), chunks, embeddings)
        ws = str(workspace)

        clear_collection_cache(ws)

        hits = hybrid_search(
            ws,
            query_dense=embeddings[0]["dense_vec"],
            query_text="重开 FTS",
            top_k=1,
        )
        assert hits
        assert hits[0].get("fts_used") is True
        assert hits[0].get("sparse_score", 0) > 0

    def test_schema_declares_line_fields(self):
        from sidecar.rag.index_core import _build_schema

        schema = _build_schema()
        line_fields = {f.name: f.data_type for f in schema.fields if f.name in {"start_line", "end_line"}}

        assert line_fields == {"start_line": zvec.DataType.INT64, "end_line": zvec.DataType.INT64}

    def test_old_schema_version_is_treated_as_rebuild(self, workspace: Path):
        """旧 schema（无 start_line/end_line）由 manifest 版本号触发既有重建路径。"""
        from sidecar.rag.index import _manifest_version_ok, _read_manifest, _write_manifest, build_index

        chunks = [
            {
                "id": "c1",
                "content": "旧 schema 的片段",
                "file_path": "a.md",
                "topic": "T1",
                "tags": [],
                "section_title": "",
                "start_line": 3,
                "end_line": 4,
            },
        ]
        embeddings = [{"dense_vec": ([1.0] + [0.0] * 511)}]
        build_index(str(workspace), chunks, embeddings)
        assert _manifest_version_ok(str(workspace)) is True

        manifest = _read_manifest(str(workspace))
        manifest["version"] = 3
        _write_manifest(str(workspace), manifest)

        assert _manifest_version_ok(str(workspace)) is False


class TestCollectionCache:
    @pytest.fixture
    def workspace(self, tmp_path: Path) -> Path:
        ws = tmp_path / "ws"
        ws.mkdir()
        return ws

    def test_get_collection_reuses_cached_handle(self, workspace: Path, monkeypatch: pytest.MonkeyPatch):
        from sidecar.rag.index import _get_collection, build_index, clear_collection_cache

        chunks = [
            {
                "id": "c1",
                "content": "缓存复用测试",
                "file_path": "a.md",
                "topic": "T1",
                "tags": [],
                "section_title": "",
            },
        ]
        embeddings = [{"dense_vec": np.random.rand(512).astype(np.float32).tolist()}]
        build_index(str(workspace), chunks, embeddings)

        real_open = zvec.open
        open_calls: list[str] = []

        def tracking_open(path: str):
            open_calls.append(path)
            return real_open(path)

        monkeypatch.setattr("sidecar.rag.index.zvec.open", tracking_open)
        clear_collection_cache(str(workspace))
        # Re-prime cache without counting the priming open.
        _get_collection(str(workspace))
        open_calls.clear()

        first = _get_collection(str(workspace))
        second = _get_collection(str(workspace))

        assert first is second
        assert open_calls == []

    def test_open_or_create_retries_after_in_process_lock(self, workspace: Path, monkeypatch: pytest.MonkeyPatch):
        from sidecar.rag.index import (
            _COLLECTION_CACHE,
            _COLLECTION_CACHE_LOCK,
            _open_or_create_collection,
            build_index,
        )

        chunks = [
            {
                "id": "c1",
                "content": "锁重试测试",
                "file_path": "a.md",
                "topic": "T1",
                "tags": [],
                "section_title": "",
            },
        ]
        embeddings = [{"dense_vec": np.random.rand(512).astype(np.float32).tolist()}]
        build_index(str(workspace), chunks, embeddings)

        # Simulate old cache clear without destroy: orphaned handle still holds zvec lock.
        with _COLLECTION_CACHE_LOCK:
            _COLLECTION_CACHE.pop(str(workspace))

        from config.settings import RAG_INDEX_FOLDER, WORKSPACE_APP_FOLDER

        path = str(workspace / WORKSPACE_APP_FOLDER / RAG_INDEX_FOLDER / "zvec_collection")
        real_open = zvec.open
        attempts = {"count": 0}

        def flaky_open(p: str):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError(f"Can't lock read-write collection: {p}/LOCK")
            return real_open(p)

        monkeypatch.setattr("sidecar.rag.index.zvec.open", flaky_open)

        collection = _open_or_create_collection(path, str(workspace))
        assert collection is not None
        assert attempts["count"] >= 2

    def test_clear_collection_cache_releases_lock_for_reopen(self, workspace: Path):
        from sidecar.rag.index import _get_collection, build_index, clear_collection_cache

        chunks = [
            {
                "id": "c1",
                "content": "destroy on cache clear",
                "file_path": "a.md",
                "topic": "T1",
                "tags": [],
                "section_title": "",
            },
        ]
        embeddings = [{"dense_vec": np.random.rand(512).astype(np.float32).tolist()}]
        build_index(str(workspace), chunks, embeddings)
        first = _get_collection(str(workspace))
        del first
        clear_collection_cache(str(workspace))
        second = _get_collection(str(workspace))
        assert second.stats.doc_count == 1

    def test_remove_stale_lock_preserves_zero_byte_rocksdb_locks(self, workspace: Path):
        from sidecar.rag.index import _remove_stale_lock

        from config.settings import RAG_INDEX_FOLDER, WORKSPACE_APP_FOLDER

        path = workspace / WORKSPACE_APP_FOLDER / RAG_INDEX_FOLDER / "zvec_collection"
        nested = path / "stale_test"
        nested.mkdir(parents=True)
        (nested / "LOCK").write_bytes(b"")

        assert _remove_stale_lock(str(path)) is False
        assert (nested / "LOCK").exists()

    def test_write_docs_batched_stays_below_zvec_limit(self):
        from sidecar.rag.index import _INDEX_BATCH_SIZE, _write_docs_batched

        class FakeCollection:
            def __init__(self):
                self.batch_sizes: list[int] = []

            def upsert(self, docs):
                self.batch_sizes.append(len(docs))

        collection = FakeCollection()
        docs = [object() for _ in range(3859)]
        _write_docs_batched(collection, docs)

        assert sum(collection.batch_sizes) == 3859
        assert max(collection.batch_sizes) <= _INDEX_BATCH_SIZE


class TestMetadataMigration:
    def test_legacy_metadata_is_merged_and_removed(self, tmp_path):
        import json

        ws = tmp_path / "ws"
        ws.mkdir()
        legacy = _metadata_path(str(ws))
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(
            json.dumps(
                {
                    "topics": {"t": ["c1"]},
                    "tags": {"x": ["c1"]},
                    "files": {"a.md": ["c1"]},
                }
            ),
            encoding="utf-8",
        )

        meta = _load_metadata(str(ws))
        assert meta["topics"]["t"] == ["c1"]
        assert meta["tags"]["x"] == ["c1"]
        assert meta["files"]["a.md"] == ["c1"]
        assert not legacy.exists(), "旧 metadata.json 应在合并后删除"
