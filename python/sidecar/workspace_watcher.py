"""工作区文件监听：watchdog 观察者、防抖广播、新增文件自动处理。

从 ``server.SidecarServer`` 拆出，server 只保留装配与转发。宿主（SidecarServer）
通过 :class:`WatcherHost` 提供事件发送、任务调度与缓存失效能力。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Protocol

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from config import config, is_ignored_dir
from config.settings import ABSTRACT_FOLDER, BOOKS_FOLDER, NOTES_FOLDER, RAW_FOLDER
from utils.logger import logger
from utils.topic.assigner import auto_process_md_file

WATCHED_WORKSPACE_SUFFIXES = {".md", ".txt", ".pdf", ".docx", ".pptx", ".html", ".doc", ".ppt"}

# 防抖窗口：一次保存可能触发多条 watchdog 事件，聚合后再广播。
_DEBOUNCE_SECONDS = 5.0


class WatcherHost(Protocol):
    """宿主需要向 watcher 暴露的能力。"""

    def _send_response(self, resp: dict) -> None: ...

    def _start_task(self, task_name: str, target, args=(), kwargs=None, kind: str = "task", label=None) -> bool: ...

    def _invalidate_cache(self) -> None: ...

    def _auto_rebuild_rag_index(self) -> None: ...

    def _auto_process_md_file(self, file_path: str): ...

    def _auto_convert_new_file(self, file_path: str) -> None: ...


def rel_parts(file_path: str | Path) -> tuple[str, ...]:
    workspace = config.workspace_path
    path = Path(file_path)
    try:
        return path.relative_to(workspace).parts if workspace else path.parts
    except ValueError:
        return path.parts


def is_hidden_or_ignored(parts: tuple[str, ...]) -> bool:
    # books/ 是成品书稿，不参与素材监听/自动分类/链接发现等素材管线。
    return (
        any(part.startswith(".") for part in parts)
        or any(is_ignored_dir(part) for part in parts)
        or any(part.lower() == BOOKS_FOLDER for part in parts)
    )


def is_relevant_workspace_change(file_path: str | Path, is_directory: bool = False) -> bool:
    path = Path(file_path)
    parts = rel_parts(path)
    if is_hidden_or_ignored(parts):
        return False
    if ABSTRACT_FOLDER in parts:
        return False
    if is_directory:
        return True
    return path.suffix.lower() in WATCHED_WORKSPACE_SUFFIXES


def workspace_change_affects_wiki(
    change_type: str,
    file_path: str | Path,
    src_path: str | Path | None = None,
    is_directory: bool = False,
) -> bool:
    if change_type not in ("created", "deleted", "moved"):
        return False

    for changed_path in (file_path, src_path):
        if not changed_path:
            continue
        path = Path(changed_path)
        parts = rel_parts(path)
        if not parts or parts[0] != NOTES_FOLDER:
            continue
        if is_hidden_or_ignored(parts):
            continue
        if is_directory or path.suffix.lower() == ".md":
            return True
    return False


class WorkspaceWatcher:
    """监听工作区文件变化并驱动 WIKI 同步 / 自动处理 / 缓存失效。"""

    def __init__(self, host: WatcherHost):
        self._host = host
        self._observer: Any = None
        self._lock = threading.Lock()
        self._debounce_timer: threading.Timer | None = None
        self._debounce_generation = 0
        self.needs_wiki_sync = False
        self.changed_paths: set[str] = set()
        self._debounce_lock = threading.Lock()
        self._auto_convert_inflight: set[str] = set()
        self._auto_convert_lock = threading.Lock()

    # ---- 生命周期 ----

    def setup(self, workspace_path: str) -> None:
        with self._lock:
            self._stop_observer_locked()

            watcher = self

            class _Handler(FileSystemEventHandler):
                def on_created(self, event):
                    watcher.on_file_changed("created", event.src_path, is_directory=event.is_directory)

                def on_deleted(self, event):
                    watcher.on_file_changed("deleted", event.src_path, is_directory=event.is_directory)

                def on_moved(self, event):
                    watcher.on_file_changed(
                        "moved",
                        event.dest_path,
                        src_path=event.src_path,
                        is_directory=event.is_directory,
                    )

                def on_modified(self, event):
                    if not event.is_directory:
                        watcher.on_file_changed("modified", event.src_path, is_directory=False)

            try:
                observer = Observer()
                observer.schedule(_Handler(), workspace_path, recursive=True)
                observer.daemon = True
                observer.start()
                self._observer = observer
            except Exception as e:
                logger.warning(f"[watcher] start failed: {e}\n")

        # 上次退出时未触发的 LightRAG 增量同步在这里补一次。
        try:
            from sidecar.rag.lightrag_sync import schedule_if_pending

            schedule_if_pending(workspace_path)
        except Exception as e:
            logger.debug(f"[watcher] lightrag resume failed: {e}")

    def stop(self) -> None:
        with self._lock:
            self._stop_observer_locked()

    def _stop_observer_locked(self) -> None:
        if self._observer:
            try:
                self._observer.stop()
                self._observer.join(timeout=5)
            except Exception as e:
                logger.warning(f"[watcher] stop failed: {e}\n")
            self._observer = None

    # ---- 事件入口 ----

    def on_file_changed(
        self,
        change_type: str,
        file_path: str,
        src_path: str | None = None,
        is_directory: bool = False,
    ) -> None:
        if not is_relevant_workspace_change(file_path, is_directory=is_directory) and (
            not src_path or not is_relevant_workspace_change(src_path, is_directory=is_directory)
        ):
            return

        if not is_directory:
            if change_type in ("created", "modified", "moved"):
                self.track_path(file_path)
            if change_type == "moved" and src_path:
                self.track_path(src_path)

        path = Path(file_path)
        if (
            config.ingest_auto_enabled
            and not is_directory
            and change_type in ("created", "moved")
            and path.suffix.lower() == ".md"
        ):
            if not is_hidden_or_ignored(rel_parts(path)):
                self._host._auto_process_md_file(str(path))

        # Auto-convert non-markdown files when they appear in workspace
        if config.ingest_auto_enabled and not is_directory and change_type in ("created", "moved"):
            ext = path.suffix.lower()
            if ext in (".pdf", ".docx", ".doc", ".pptx", ".ppt", ".html", ".htm", ".txt"):
                parts = rel_parts(path)
                if not is_hidden_or_ignored(parts) and ABSTRACT_FOLDER not in parts and RAW_FOLDER not in parts:
                    self._host._auto_convert_new_file(str(path))

        with self._debounce_lock:
            if workspace_change_affects_wiki(change_type, file_path, src_path, is_directory=is_directory):
                self.needs_wiki_sync = True
            self._debounce_generation += 1
            current_generation = self._debounce_generation
            if self._debounce_timer:
                try:
                    self._debounce_timer.cancel()
                except RuntimeError:
                    logger.warning("[watcher] debounce timer already cancelled")
            self._debounce_timer = threading.Timer(
                _DEBOUNCE_SECONDS, self.emit_workspace_change, args=(current_generation,)
            )
            self._debounce_timer.start()

    # ---- 自动处理 ----

    def auto_process_md_file(self, file_path: str) -> threading.Thread:
        def _send_event(event_dict):
            self._host._send_response({"id": "event", "result": event_dict})

        def _mark_wiki_sync():
            with self._debounce_lock:
                self.needs_wiki_sync = True

        # watchdog 事件线程内同步执行会阻塞后续文件事件（auto_assign 可能
        # 触发 LLM 调用，最长数十秒）；投后台线程执行。返回线程句柄供
        # 测试 join，生产调用方忽略。
        worker = threading.Thread(
            target=auto_process_md_file,
            args=(file_path,),
            kwargs={"send_event": _send_event, "mark_wiki_sync": _mark_wiki_sync},
            daemon=True,
        )
        worker.start()
        return worker

    def auto_convert_new_file(self, file_path: str) -> None:
        """Auto-convert newly added non-markdown files to Markdown."""
        source_key = str(Path(file_path).resolve())
        with self._auto_convert_lock:
            if source_key in self._auto_convert_inflight:
                return
            self._auto_convert_inflight.add(source_key)

        def _do():
            try:
                from sidecar.folder_import import convert_new_workspace_file

                convert_new_workspace_file(file_path, send_response=self._host._send_response)
            except Exception as e:
                logger.warning("[watcher] auto-convert failed for %s: %s", file_path, e)
            finally:
                with self._auto_convert_lock:
                    self._auto_convert_inflight.discard(source_key)

        threading.Thread(target=_do, daemon=True).start()

    # ---- 内部 ----

    def track_path(self, file_path: str | None) -> None:
        if not file_path:
            return
        path = Path(file_path)
        if not path.is_file() or path.suffix.lower() != ".md":
            return
        parts = rel_parts(path)
        if not parts or ABSTRACT_FOLDER in parts or is_hidden_or_ignored(parts):
            return
        rel = str(Path(*parts))
        with self._debounce_lock:
            self.changed_paths.add(rel)
        # LightRAG 走「标脏 + 空闲批量同步」：保存时不触发实体抽取，避免每次
        # 保存都产生一次 LLM 调用。未启用或未建库时 mark_dirty 直接返回。
        try:
            from sidecar.rag.lightrag_sync import mark_dirty

            mark_dirty(config.workspace_path, [rel])
        except Exception as e:
            logger.debug(f"[watcher] lightrag dirty mark failed: {e}")

    def emit_workspace_change(self, generation: int) -> None:
        with self._debounce_lock:
            if generation != self._debounce_generation:
                # A newer timer has been scheduled; ignore this stale callback.
                return
        self._host._invalidate_cache()
        with self._debounce_lock:
            needs_wiki_sync = self.needs_wiki_sync
            self.needs_wiki_sync = False
            changed_paths = sorted(self.changed_paths)
            self.changed_paths.clear()
        if needs_wiki_sync:
            from sidecar.wiki_utils import sync_wiki_with_files

            try:
                sync_wiki_with_files()
            except Exception as e:
                logger.warning(f"[watcher] syncing WIKI after workspace change: {e}\n")
        if needs_wiki_sync and config.ingest_auto_enabled and config.rag_enabled:
            self._host._start_task("rag_auto_index", self._host._auto_rebuild_rag_index)
        self._host._send_response(
            {
                "id": "event",
                "result": {
                    "type": "workspace_files_changed",
                    "file_paths": changed_paths,
                },
            }
        )
