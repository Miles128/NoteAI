"""RAG index core: paths, collection cache, metadata, manifest, doc conversion."""

from __future__ import annotations

import copy
import gc
import json
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from config.settings import RAG_INDEX_FOLDER, WORKSPACE_APP_FOLDER
from sidecar.rag.lazy import lazy_import
from utils.error_handler import log_exception
from utils.logger import logger

if TYPE_CHECKING:
    import zvec
else:
    zvec = lazy_import("zvec")

_COLLECTION_NAME = "noteai_chunks"
_DENSE_DIM = 512
_DENSE_METRIC_NAME = "COSINE"
_INDEX_BATCH_SIZE = 128
_FETCH_BATCH_SIZE = 256
_INDEX_VERSION = 4

_lock = threading.Lock()

# Cache opened collections per workspace to avoid repeated zvec.open() cost
# (zvec.open reloads the mmindex every time, which is expensive for large indices).
_COLLECTION_CACHE: dict[str, zvec.Collection] = {}
_COLLECTION_CACHE_LOCK = threading.Lock()
_COLLECTION_IO_LOCK = threading.RLock()

# Serialize complete indexing operations per workspace. zvec permits concurrent
# readers, but writes are single-process exclusive; callers must not prepare and
# commit two independent index generations at the same time.
_INDEX_OPERATION_LOCKS: dict[str, threading.Lock] = {}
_INDEX_OPERATION_LOCKS_GUARD = threading.Lock()

# manifest/metadata 的内存缓存：(stat_key, data)。读侧按 stat 键失效，
# 写侧（_write_manifest/_save_metadata）显式清除——避免每轮 RAG 查询
# 重复读盘解析大 JSON（万级 chunk 时数百 KB~MB）。
_MANIFEST_CACHE: dict[str, tuple[tuple[float, int] | None, dict]] = {}
_MANIFEST_CACHE_LOCK = threading.Lock()

# 本进程内已按当前 schema 丢弃并重建过集合的工作区。旧版本索引只在进程启动后
# 需要丢弃一次：同一路径反复 rmtree + create_and_open 会撞 RocksDB 路径锁
# （"lock hold by current process"）直接抛错。manifest 版本在真正重建索引前
# 保持旧值，is_index_up_to_date 仍会判定「需要重建」。
_SCHEMA_DROPPED_WORKSPACES: set[str] = set()


def _normalize_workspace(workspace: str) -> str:
    return str(Path(workspace).expanduser().resolve())


@contextmanager
def index_operation(workspace: str, *, blocking: bool = False):
    """Acquire the workspace-wide index writer lease."""
    ws = _normalize_workspace(workspace)
    with _INDEX_OPERATION_LOCKS_GUARD:
        lock = _INDEX_OPERATION_LOCKS.setdefault(ws, threading.Lock())
    acquired = lock.acquire(blocking=blocking)
    try:
        yield acquired
    finally:
        if acquired:
            lock.release()


def _rag_index_dir(workspace: str) -> Path:
    return Path(_normalize_workspace(workspace)) / WORKSPACE_APP_FOLDER / RAG_INDEX_FOLDER


def _collection_path(workspace: str) -> Path:
    p = _rag_index_dir(workspace) / "zvec_collection"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _metadata_path(workspace: str) -> Path:
    return _rag_index_dir(workspace) / "metadata.json"


def _manifest_path(workspace: str) -> Path:
    return _rag_index_dir(workspace) / "manifest.json"


def _stat_key(path: Path) -> tuple[float, int] | None:
    try:
        st = path.stat()
        return (st.st_mtime, st.st_size)
    except OSError:
        return None


def _read_manifest(workspace: str) -> dict:
    """Read the index manifest, returning a default if missing or invalid."""
    path = _manifest_path(workspace)
    stat_key = _stat_key(path)
    with _MANIFEST_CACHE_LOCK:
        cached = _MANIFEST_CACHE.get(workspace)
        if cached is not None and cached[0] == stat_key:
            return cached[1]
    data: dict = {}
    if stat_key is not None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    with _MANIFEST_CACHE_LOCK:
        _MANIFEST_CACHE[workspace] = (stat_key, data)
    return data


def cached_manifest(workspace: str) -> dict:
    """按 (mtime, size) 缓存的 manifest 读取；调用方必须当作只读结果。

    ``load_manifest`` 每次直读磁盘并重建 dict，状态轮询（onboarding 每 5s）
    在大工作区上会反复解析数 MB JSON；manifest 万级条目时这是白付的开销。
    """
    return _read_manifest(workspace)


def _write_manifest(workspace: str, data: dict) -> None:
    """Atomically write the index manifest."""

    path = _manifest_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        with _MANIFEST_CACHE_LOCK:
            _MANIFEST_CACHE.pop(workspace, None)
    except OSError as e:
        log_exception("[rag/index] failed to write manifest", e, level="warning", logger=logger)


def _manifest_version_ok(workspace: str) -> bool:
    """Check whether the on-disk index version matches the current schema version."""
    manifest = _read_manifest(workspace)
    return manifest.get("version") == _INDEX_VERSION


def schema_version_ok(workspace: str) -> bool:
    """索引是否由当前 schema 版本构建（旧版本缺 start_line/end_line 字段时需要整体重建）。"""
    return _manifest_version_ok(_normalize_workspace(workspace))


def _bump_manifest_version(workspace: str) -> None:
    manifest = _read_manifest(workspace)
    manifest["version"] = _INDEX_VERSION
    manifest["schema_version"] = _INDEX_VERSION
    import time as _time

    manifest["last_rebuilt"] = _time.time()
    _write_manifest(workspace, manifest)
    # 重建完成，schema 已是当前版本，不再需要「本进程内已丢弃旧集合」的标记
    with _COLLECTION_CACHE_LOCK:
        _SCHEMA_DROPPED_WORKSPACES.discard(_normalize_workspace(workspace))


def _ensure_fts_index(workspace: str, collection: zvec.Collection, *, force: bool = False) -> None:
    """确保 ``content`` 字段有 FTS 索引；旧索引首次打开时自动补建。"""
    manifest = _read_manifest(workspace)
    if manifest.get("fts_indexed") and not force:
        return
    try:
        collection.create_index("content", zvec.FtsIndexParam(tokenizer_name="jieba"))
    except Exception as exc:  # noqa: BLE001
        log_exception("[rag/index] FTS index create failed", exc, level="warning", logger=logger)
        return
    manifest["fts_indexed"] = True
    _write_manifest(workspace, manifest)

    # 一次性清理旧的 bm25s 索引目录（已被 zvec FTS 取代）
    legacy = _rag_index_dir(workspace) / "bm25s"
    if legacy.exists():
        shutil.rmtree(legacy, ignore_errors=True)


def _build_schema() -> zvec.CollectionSchema:
    return zvec.CollectionSchema(
        name=_COLLECTION_NAME,
        fields=[
            zvec.FieldSchema(
                "content",
                zvec.DataType.STRING,
                index_param=zvec.FtsIndexParam(tokenizer_name="jieba"),
            ),
            zvec.FieldSchema("file_path", zvec.DataType.STRING, index_param=zvec.InvertIndexParam()),
            zvec.FieldSchema("topic", zvec.DataType.STRING, index_param=zvec.InvertIndexParam()),
            zvec.FieldSchema("tags_json", zvec.DataType.STRING),
            zvec.FieldSchema("section_title", zvec.DataType.STRING),
            zvec.FieldSchema("doc_kind", zvec.DataType.STRING, index_param=zvec.InvertIndexParam()),
            zvec.FieldSchema("book_id", zvec.DataType.STRING, index_param=zvec.InvertIndexParam()),
            zvec.FieldSchema("chapter_id", zvec.DataType.STRING),
            zvec.FieldSchema("chapter_order", zvec.DataType.STRING),
            zvec.FieldSchema("start_line", zvec.DataType.INT64),
            zvec.FieldSchema("end_line", zvec.DataType.INT64),
        ],
        vectors=[
            zvec.VectorSchema(
                "dense",
                zvec.DataType.VECTOR_FP32,
                dimension=_DENSE_DIM,
                index_param=zvec.HnswIndexParam(metric_type=getattr(zvec.MetricType, _DENSE_METRIC_NAME)),
            ),
        ],
    )


def _is_zvec_lock_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "lock" in msg or "被占用" in str(exc)


def _collection_lock_error(workspace: str | None = None) -> RuntimeError:
    hint = "请稍候重试"
    if workspace:
        try:
            import psutil

            lock_root = _collection_path(workspace)
            for lock_file in lock_root.rglob("LOCK"):
                content = lock_file.read_text().strip() if lock_file.stat().st_size else ""
                if content and content.isdigit() and psutil.pid_exists(int(content)):
                    if int(content) != psutil.Process().pid:
                        hint = "请关闭其他 NoteAI 实例后重试"
                    break
        except Exception:
            pass
    return RuntimeError(f"RAG 索引文件被占用，{hint}")


def _take_cached_collection(workspace: str) -> zvec.Collection | None:
    """Remove a workspace collection handle from cache.

    zvec.Collection.destroy() deletes the on-disk collection; it is not a
    close operation. Releasing the final Python reference closes the native
    handle without erasing user data.
    """
    ws = _normalize_workspace(workspace)
    with _COLLECTION_CACHE_LOCK:
        collection = _COLLECTION_CACHE.pop(ws, None)
    return collection


def _remove_stale_lock(path: str) -> bool:
    """Never unlink RocksDB LOCK files.

    RocksDB lock files are normally zero bytes and their ownership lives in an
    OS file lock, not in file contents. Unlinking one on Unix can bypass an
    active writer's lock by creating a new inode at the same path.
    """
    return False


def _release_collection(workspace: str, *, remove_data: bool = False) -> None:
    """Release the cached zvec handle and optionally wipe collection data."""
    ws = _normalize_workspace(workspace)
    collection = _take_cached_collection(ws)
    collection = None
    gc.collect()
    path = _collection_path(ws)
    if remove_data and path.exists():
        shutil.rmtree(path, ignore_errors=True)
        with _COLLECTION_CACHE_LOCK:
            _SCHEMA_DROPPED_WORKSPACES.discard(ws)
    elif path.exists():
        _remove_stale_lock(str(path))
    gc.collect()


def _open_or_create_collection(path: str, workspace: str | None = None) -> zvec.Collection:
    """Open an existing collection, retrying after GC / stale-lock cleanup / force release."""
    ws = _normalize_workspace(workspace) if workspace else None
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            return zvec.open(path)
        except Exception as e:
            last_err = e
            if not _is_zvec_lock_error(e) or not Path(path).exists():
                break
            gc.collect()
            if attempt == 0:
                continue
            if ws is not None:
                _release_collection(ws)
                gc.collect()
                time.sleep(0.05 * (attempt + 1))
                continue
            break
    if last_err and _is_zvec_lock_error(last_err) and Path(path).exists():
        raise _collection_lock_error(ws) from last_err
    log_exception(
        "[rag/index] failed to open existing collection, creating new", last_err, level="warning", logger=logger
    )
    return zvec.create_and_open(path, _build_schema())


def _get_collection(workspace: str) -> zvec.Collection:
    ws = _normalize_workspace(workspace)
    with _COLLECTION_IO_LOCK:
        with _COLLECTION_CACHE_LOCK:
            cached = _COLLECTION_CACHE.get(ws)
            dropped = ws in _SCHEMA_DROPPED_WORKSPACES
            if cached is not None and (dropped or _manifest_version_ok(ws)):
                return cached

        destroy = not _manifest_version_ok(ws) and not dropped
        _take_cached_collection(ws)

        path = str(_collection_path(ws))
        if destroy and Path(path).exists():
            logger.info("[RAG] index version mismatch, rebuilding collection")
            shutil.rmtree(path, ignore_errors=True)
            _remove_stale_lock(path)
        elif not destroy:
            gc.collect()

        collection = _open_or_create_collection(path, ws)
        _ensure_fts_index(ws, collection)
        if destroy:
            # 刚建出来的空集合已经是当前 schema，本进程后续直接复用句柄；
            # 重复 rmtree + create_and_open 同一路径会撞 RocksDB 锁。
            with _COLLECTION_CACHE_LOCK:
                _SCHEMA_DROPPED_WORKSPACES.add(ws)

        with _COLLECTION_CACHE_LOCK:
            cached = _COLLECTION_CACHE.get(ws)
            if cached is not None and (ws in _SCHEMA_DROPPED_WORKSPACES or _manifest_version_ok(ws)):
                return cached
            _COLLECTION_CACHE[ws] = collection
            return collection


def clear_collection_cache(workspace: str | None = None) -> None:
    """Drop cached collection handles without deleting on-disk data."""
    with _COLLECTION_IO_LOCK:
        with _COLLECTION_CACHE_LOCK:
            workspaces = (
                [_normalize_workspace(ws) for ws in _COLLECTION_CACHE]
                if workspace is None
                else [_normalize_workspace(workspace)]
            )
        for ws in workspaces:
            collection = _take_cached_collection(ws)
            collection = None
        with _COLLECTION_CACHE_LOCK:
            if workspace is None:
                _COLLECTION_CACHE.clear()
                _SCHEMA_DROPPED_WORKSPACES.clear()
            else:
                _COLLECTION_CACHE.pop(_normalize_workspace(workspace), None)
                _SCHEMA_DROPPED_WORKSPACES.discard(_normalize_workspace(workspace))
        gc.collect()


def _escape_filter_value(value: str) -> str:
    """Escape a string for use in a zvec filter expression."""
    text = str(value)
    if "\x00" in text:
        raise ValueError("filter value contains null byte")
    if any(ord(ch) < 32 for ch in text):
        raise ValueError("filter value contains control characters")
    return "'" + text.replace("'", "''") + "'"


def is_usable_chunk(result: dict) -> bool:
    content = (result.get("content") or "").strip()
    return bool(content)


def filter_usable_chunks(results: list[dict]) -> list[dict]:
    return [r for r in results if is_usable_chunk(r)]


def index_exists(workspace: str) -> bool:
    if not _collection_path(workspace).exists():
        return False
    return manifest_path(workspace).exists() or _manifest_path(workspace).exists() or _metadata_path(workspace).exists()


def _empty_metadata() -> dict[str, Any]:
    return {"topics": {}, "tags": {}, "files": {}, "version": 2}


def _migrate_legacy_metadata(workspace: str) -> None:
    """把旧的 metadata.json 合并进 file_manifest.json，然后删除旧文件。"""
    legacy = _metadata_path(workspace)
    if not legacy.exists():
        return
    manifest = _read_manifest(workspace)
    if manifest.get("topics") or manifest.get("tags"):
        legacy.unlink(missing_ok=True)
        return
    try:
        data = json.loads(legacy.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(data, dict):
        return
    manifest["topics"] = data.get("topics") or {}
    manifest["tags"] = data.get("tags") or {}
    files = manifest.setdefault("files", {})
    for path, ids in (data.get("files") or {}).items():
        entry = files.get(path)
        if isinstance(entry, dict):
            entry.setdefault("chunks", list(ids))
        else:
            files[path] = {"chunks": list(ids)}
    _write_manifest(workspace, manifest)
    legacy.unlink(missing_ok=True)


def _load_metadata(workspace: str) -> dict[str, Any]:
    """metadata 是 manifest 的视图：topics/tags + files->chunk ids。"""
    _migrate_legacy_metadata(workspace)
    manifest = _read_manifest(workspace)
    files = {
        path: list(entry.get("chunks") or [])
        for path, entry in (manifest.get("files") or {}).items()
        if isinstance(entry, dict)
    }
    return {
        "topics": copy.deepcopy(manifest.get("topics") or {}),
        "tags": copy.deepcopy(manifest.get("tags") or {}),
        "files": files,
        "version": manifest.get("metadata_version", 2),
    }


def _save_metadata(workspace: str, metadata: dict[str, Any], *, replace_files: bool = False) -> None:
    """只写 topics/tags/files 三个视图字段，其余 manifest 内容保持不变。

    ``replace_files=True`` 用于全量重建：此时 files 视图整体替换，否则旧索引里
    已消失文件（改名/删除但未走 delete_by_file）的 chunk id 会残留，导致元数据
    计数与 collection 永久不等，状态面板反复提示需要重建。
    """
    manifest = _read_manifest(workspace)
    manifest["topics"] = metadata.get("topics") or {}
    manifest["tags"] = metadata.get("tags") or {}
    incoming = metadata.get("files") or {}
    if replace_files:
        manifest["files"] = {path: {"chunks": list(ids)} for path, ids in incoming.items()}
        _write_manifest(workspace, manifest)
        return
    files = manifest.setdefault("files", {})
    for path, ids in incoming.items():
        entry = files.get(path)
        if isinstance(entry, dict):
            entry["chunks"] = list(ids)
        else:
            files[path] = {"chunks": list(ids)}
    _write_manifest(workspace, manifest)


def _update_metadata_index(metadata: dict[str, Any], chunk: dict, mode: str = "add") -> None:
    chunk_id = chunk["id"]
    topic = chunk.get("topic") or ""
    tags = chunk.get("tags") or []
    file_path = chunk.get("file_path") or ""

    def _mutate(key: str, value: str) -> None:
        if not value:
            return
        bucket = metadata.setdefault(key, {})
        ids = set(bucket.get(value, []))
        if mode == "add":
            ids.add(chunk_id)
        else:
            ids.discard(chunk_id)
        if ids:
            bucket[value] = sorted(ids)
        else:
            bucket.pop(value, None)

    _mutate("topics", topic)
    _mutate("files", file_path)
    for tag in tags:
        _mutate("tags", tag)


def _line_field(value: Any) -> int:
    """把 chunk 的行号规范为 INT64 可写入的值；缺失或非法时写 0（读回为 None）。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return max(number, 0)


def _chunk_to_doc(chunk: dict, embedding: dict) -> zvec.Doc:
    cid = chunk.get("id", "")
    content = (chunk.get("content") or "")[:8192]
    file_path = (chunk.get("file_path") or "")[:512]
    topic = (chunk.get("topic") or "")[:256]
    tags = chunk.get("tags") or []
    section_title = (chunk.get("section_title") or "")[:256]
    vec = embedding.get("dense_vec") or [0.0] * _DENSE_DIM

    return zvec.Doc(
        id=cid,
        vectors={"dense": vec},
        fields={
            "content": content,
            "file_path": file_path,
            "topic": topic,
            "tags_json": json.dumps(tags, ensure_ascii=False),
            "section_title": section_title,
            "doc_kind": (chunk.get("doc_kind") or "note")[:32],
            "book_id": (chunk.get("book_id") or "")[:64],
            "chapter_id": (chunk.get("chapter_id") or "")[:64],
            "chapter_order": (chunk.get("chapter_order") or "")[:16],
            "start_line": _line_field(chunk.get("start_line")),
            "end_line": _line_field(chunk.get("end_line")),
        },
    )


def _tags_from_fields(fields: dict) -> list[str]:
    try:
        return json.loads(fields.get("tags_json") or "[]")
    except (json.JSONDecodeError, TypeError, ValueError) as e:
        log_exception("[rag/index] failed to parse tags_json", e, level="debug", logger=logger)
        return []


def _line_from_fields(fields: dict, key: str) -> int | None:
    """读回行号：0/缺失都表示旧索引没有行号信息。"""
    try:
        number = int(fields.get(key) or 0)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _doc_to_result(doc: zvec.Doc, score: float | None = None) -> dict:
    fields = doc.fields or {}
    dense_vec = None
    vectors = getattr(doc, "vectors", None)
    if isinstance(vectors, dict) and isinstance(vectors.get("dense"), list):
        dense_vec = vectors["dense"]
    return {
        "id": doc.id,
        "content": fields.get("content", ""),
        "file_path": fields.get("file_path", ""),
        "topic": fields.get("topic", ""),
        "tags": _tags_from_fields(fields),
        "section_title": fields.get("section_title", ""),
        "doc_kind": fields.get("doc_kind", ""),
        "book_id": fields.get("book_id", ""),
        "chapter_id": fields.get("chapter_id", ""),
        "chapter_order": fields.get("chapter_order", ""),
        "start_line": _line_from_fields(fields, "start_line"),
        "end_line": _line_from_fields(fields, "end_line"),
        "dense_vec": dense_vec,
        "dense_score": score if score is not None else 0.0,
        "sparse_score": 0.0,
        "score": score if score is not None else 0.0,
    }


def _write_docs_batched(collection: zvec.Collection, docs: list[zvec.Doc], *, insert: bool = False) -> None:
    """Write within zvec's maximum request size."""
    operation = collection.insert if insert else collection.upsert
    for offset in range(0, len(docs), _INDEX_BATCH_SIZE):
        operation(docs[offset : offset + _INDEX_BATCH_SIZE])


def _delete_ids_batched(collection: zvec.Collection, ids: list[str]) -> None:
    for offset in range(0, len(ids), _INDEX_BATCH_SIZE):
        collection.delete(ids[offset : offset + _INDEX_BATCH_SIZE])


def _chunk_ids_from_metadata(workspace: str) -> list[str]:
    """Collect all chunk ids tracked in metadata inverted indices."""
    metadata = _load_metadata(workspace)
    ids: set[str] = set()
    for bucket in (metadata.get("topics", {}), metadata.get("tags", {}), metadata.get("files", {})):
        for id_list in bucket.values():
            ids.update(id_list)
    return sorted(ids)


def manifest_path(workspace: str) -> Path:
    return _rag_index_dir(workspace) / "file_manifest.json"


def load_manifest(workspace: str) -> dict[str, Any]:
    path = manifest_path(workspace)
    if not path.exists():
        return {"version": 1, "files": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "files" in data:
            data.setdefault("version", 1)
            return data
    except Exception as e:
        log_exception("[rag/index] failed to load file manifest", e, level="warning", logger=logger)
    return {"version": 1, "files": {}}


def save_manifest(workspace: str, manifest: dict[str, Any]) -> None:
    path = manifest_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False)
    tmp.replace(path)
