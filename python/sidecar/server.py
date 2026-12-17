"""Tauri Python sidecar: JSON-RPC over stdin/stdout with workspace file watcher."""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from modules.web_downloader import WebDownloader

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from config import config, is_ignored_dir
from config.settings import BOOKS_FOLDER, NOTES_FOLDER
from modules.file_converter import FileConverterManager
from modules.file_preview import FilePreviewer
from modules.folder_watcher import FolderWatcher, load_watched_folders
from sidecar import job_status
from sidecar.handlers import (
    BookHandler,
    CliAgentHandler,
    ComponentHandler,
    ConfigHandler,
    FilesHandler,
    IngestHandler,
    IntelHandler,
    JobHandler,
    KbHandler,
    LinksHandler,
    RagHandler,
    ReliabilityHandler,
    SemanticHandler,
    TopicsHandler,
    TransferHandler,
    WorkspaceHandler,
)
from sidecar.mixins.path_helpers import PathHelpersMixin
from sidecar.rag.model_preload import ModelWarmupManager
from sidecar.rpc_router import RpcRouter
from sidecar.wiki_utils import (
    sync_wiki_with_files,
)
from utils.error_handler import log_exception
from utils.fulltext_index import fulltext_index
from utils.logger import logger
from utils.topic.assigner import (
    auto_process_md_file,
)
from utils.ttl_cache import TTLCache

WATCHED_WORKSPACE_SUFFIXES = {".md", ".txt", ".docx", ".pptx", ".html", ".doc", ".ppt"}


class SidecarServer(PathHelpersMixin):
    _watchdog_missing_logged = False
    _web_downloader: WebDownloader | None = None

    @property
    def web_downloader(self) -> WebDownloader:
        """延迟实例化：网页下载器依赖 requests/bs4，启动不需要时避免加载。"""
        if self._web_downloader is None:
            from modules.web_downloader import WebDownloader

            self._web_downloader = WebDownloader()
        return self._web_downloader

    def __init__(self):
        self._web_downloader = None
        self.file_converter = FileConverterManager()
        self.file_previewer = FilePreviewer()
        self.folder_watcher = FolderWatcher(on_files=self._handle_watched_folder_files)
        self._progress_callback = None
        self._running_tasks = set()
        self._running_tasks_lock = threading.Lock()
        self._stdout_lock = threading.Lock()
        self._watcher_observer = None
        self._watcher_lock = threading.Lock()
        self._watcher_debounce_timer = None
        self._watcher_debounce_generation = 0
        self._watcher_needs_wiki_sync = False
        self._watcher_changed_paths: set[str] = set()
        self._watcher_debounce_lock = threading.Lock()
        self._auto_convert_inflight: set[str] = set()
        self._auto_convert_lock = threading.Lock()
        self._cache = TTLCache(ttl=300, max_size=500)
        self._router = RpcRouter(send_response=self._send_response)
        self._ctx = SimpleNamespace(config=config, logger=logger)
        self._config_handler = ConfigHandler(self)
        self._component_handler = ComponentHandler(self)
        self._workspace_handler = WorkspaceHandler(self)
        self._transfer_handler = TransferHandler(self)
        self._files_handler = FilesHandler(self)
        self._topics_handler = TopicsHandler(self)
        self._links_handler = LinksHandler(self)
        self._intel_handler = IntelHandler(self)
        self._job_handler = JobHandler(self)
        self._rag_handler = RagHandler(self)
        # 首次问答前才检查 RAG 索引（启动阶段不动 zvec/fastembed）
        self._rag_index_check_pending = False
        self._semantic_handler = SemanticHandler(self)
        self._reliability_handler = ReliabilityHandler(self)
        self._ingest_handler = IngestHandler(self)
        self._kb_handler = KbHandler(self)
        self._cli_agent_handler = CliAgentHandler(self)
        self._book_handler = BookHandler(self)
        self._build_router()

    def start(self):
        """Start background side-effects after construction.

        Keeping I/O side-effects out of __init__ makes the server easier to
        instantiate in tests and avoids starting threads/watchers before the
        process is fully initialized.
        """
        from sidecar.ingest_pipeline import normalize_ingest_state

        # Only process startup may declare a persisted `running` state orphaned.
        # Read-only status RPCs must never mutate a live ingest into interrupted.
        normalize_ingest_state()
        self._start_workspace_watcher()
        # Run heavy startup sync in background so stdin reader is not blocked.
        threading.Thread(target=self._startup_sync, daemon=True, name="startup-sync").start()

    def _build_router(self):
        self._config_handler.register_routes(self._router)
        self._component_handler.register_routes(self._router)
        self._workspace_handler.register_routes(self._router)
        self._transfer_handler.register_routes(self._router)
        self._files_handler.register_routes(self._router)
        self._topics_handler.register_routes(self._router)
        self._topics_handler.register_routes_3tier(self._router)
        self._links_handler.register_routes(self._router)
        self._intel_handler.register_routes(self._router)
        self._job_handler.register_routes(self._router)
        self._rag_handler.register_routes(self._router)
        self._semantic_handler.register_routes(self._router)
        self._reliability_handler.register_routes(self._router)
        self._ingest_handler.register_routes(self._router)
        self._kb_handler.register_routes(self._router)
        self._cli_agent_handler.register_routes(self._router)
        self._book_handler.register_routes(self._router)

    def _send_response(self, resp):
        with self._stdout_lock:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()

    def _send_progress(self, element_id, progress, message):
        self._send_job_update(element_id, progress=progress, message=message)
        self._send_response(
            {
                "id": "event",
                "result": {
                    "type": "progress",
                    "element_id": element_id,
                    "progress": progress,
                    "message": message,
                },
            }
        )

    def _send_job_update(self, job_id, *, progress=None, message=None, status=None, metadata=None):
        if job_status.get_job(job_id) is None and status not in ("complete", "failed", "cancelled"):
            job_status.start_job(
                job_id,
                kind=(metadata or {}).get("kind", "progress"),
                label=job_id,
                message=message or "",
                metadata=metadata,
                send_event=self._send_response,
            )
        if status == "complete":
            return job_status.complete_job(
                job_id,
                message=message or "",
                metadata=metadata,
                send_event=self._send_response,
            )
        if status == "failed":
            return job_status.fail_job(
                job_id,
                message or "任务失败",
                metadata=metadata,
                send_event=self._send_response,
            )
        if status == "cancelled":
            return job_status.cancel_job(
                job_id,
                message=message or "已取消",
                send_event=self._send_response,
            )
        return job_status.update_job(
            job_id,
            progress=progress,
            message=message,
            status=status,
            metadata=metadata,
            send_event=self._send_response,
        )

    def _start_task(self, task_name, target, args=(), kwargs=None, kind="task", label=None):
        with self._running_tasks_lock:
            if task_name in self._running_tasks:
                return False
            self._running_tasks.add(task_name)
        job_status.start_job(
            task_name,
            kind=kind,
            label=label or task_name,
            message="任务已开始",
            send_event=self._send_response,
        )

        def _wrapped():
            failed = False
            try:
                target(*args, **(kwargs or {}))
            except Exception as e:
                failed = True
                job_status.fail_job(task_name, str(e), send_event=self._send_response)
                logger.exception("[task] %s failed", task_name)
            finally:
                if not failed:
                    current = job_status.get_job(task_name)
                    if current and current.get("status") == "running":
                        job_status.complete_job(task_name, message="任务已完成", send_event=self._send_response)
                with self._running_tasks_lock:
                    self._running_tasks.discard(task_name)

        threading.Thread(target=_wrapped, daemon=True).start()
        return True

    def _start_workspace_watcher(self):
        workspace = config.workspace_path
        if workspace and Path(workspace).exists():
            self._setup_watcher(workspace)
        else:
            self._restart_folder_monitor()

    def _startup_sync(self):
        workspace = config.workspace_path
        if not workspace or not Path(workspace).exists():
            return
        try:
            from sidecar.kb_lint import auto_fix_broken_links
            from sidecar.workspace_meta import merge_meta_docs_into_project_rules
            from sidecar.workspace_rules import needs_workspace_rules_setup
            from utils.topic.assigner import sync_all_folder_topics

            merge_meta_docs_into_project_rules(workspace)
            sync_all_folder_topics(workspace)
            auto_fix_broken_links(workspace)
            if not needs_workspace_rules_setup(workspace):
                sync_wiki_with_files()
                logger.info("[startup] WIKI.md synced with workspace")
            else:
                logger.info("[startup] workspace rules pending, skip WIKI sync")
        except Exception as e:
            logger.warning(f"[startup] sync failed: {e}")
        self._send_response(
            {
                "id": "event",
                "result": {"type": "workspace_files_changed"},
            }
        )
        if config.startup_lint_enabled:
            self._start_task(
                "kb_startup_lint",
                self._run_startup_lint,
                kind="lint",
                label="知识库整理巡检",
            )
        if config.ingest_auto_enabled and config.rag_enabled and workspace and Path(workspace).exists():
            # 延后到首次问答前检查，启动阶段不加载 zvec/fastembed
            self._rag_index_check_pending = True

    def _run_startup_lint(self):
        """Refresh non-destructive Inbox findings once per app start."""
        from sidecar.kb_lint import run_kb_lint

        run_kb_lint(auto_repair=False, auto_refresh_surveys=False)
        self._send_response(
            {
                "id": "event",
                "result": {"type": "workspace_files_changed"},
            }
        )

    def _auto_rebuild_rag_index(self):
        workspace = config.workspace_path
        if not workspace or not Path(workspace).exists():
            return
        try:
            from sidecar.rag.index import count_indexed_chunks, index_exists, load_manifest
            from sidecar.rag.retriever import is_index_up_to_date

            if is_index_up_to_date(workspace):
                logger.info("[startup] rag index is up to date, skipping rebuild")
                return
            manifest_files = load_manifest(workspace).get("files", {})
            actual_chunks = count_indexed_chunks(workspace, allow_metadata_fallback=False)
            if not index_exists(workspace) or not manifest_files or actual_chunks <= 0:
                logger.info("[startup] RAG index needs a manual rebuild; skipping expensive startup rebuild")
                self._send_response(
                    {
                        "id": "event",
                        "result": {
                            "type": "rag_index_needs_rebuild",
                            "message": "知识库索引尚未就绪，请手动重建索引。",
                        },
                    }
                )
                return
            logger.info("[startup] auto checking rag index")
            self._rag_handler._init_rag_index({})
        except Exception as e:
            logger.warning(f"[startup] auto rag index failed: {e}")

    def _setup_watcher(self, workspace_path):
        with self._watcher_lock:
            self._stop_watcher_locked()

            server = self

            class WorkspaceHandler(FileSystemEventHandler):
                def on_created(self, event):
                    server._on_workspace_file_changed("created", event.src_path, is_directory=event.is_directory)

                def on_deleted(self, event):
                    server._on_workspace_file_changed("deleted", event.src_path, is_directory=event.is_directory)

                def on_moved(self, event):
                    server._on_workspace_file_changed(
                        "moved",
                        event.dest_path,
                        src_path=event.src_path,
                        is_directory=event.is_directory,
                    )

                def on_modified(self, event):
                    if not event.is_directory:
                        server._on_workspace_file_changed("modified", event.src_path, is_directory=False)

            try:
                observer = Observer()
                observer.schedule(WorkspaceHandler(), workspace_path, recursive=True)
                observer.daemon = True
                observer.start()
                self._watcher_observer = observer
            except Exception as e:
                logger.warning(f"[watcher] start failed: {e}\n")
            self._restart_folder_monitor()
            # 上次退出时未触发的 LightRAG 增量同步在这里补一次。
            try:
                from sidecar.rag.lightrag_sync import schedule_if_pending

                schedule_if_pending(workspace_path)
            except Exception as e:
                logger.debug(f"[watcher] lightrag resume failed: {e}")

    def _restart_folder_monitor(self):
        """按当前工作区重新加载并启动文件夹监控（切换工作区后自动生效）。"""
        workspace = config.workspace_path
        folders = load_watched_folders(workspace) if workspace and Path(workspace).exists() else []
        self.folder_watcher.start(folders)

    def _stop_watcher(self):
        with self._watcher_lock:
            self._stop_watcher_locked()

    def _stop_watcher_locked(self):
        if self._watcher_observer:
            try:
                self._watcher_observer.stop()
                self._watcher_observer.join(timeout=5)
            except Exception as e:
                logger.warning(f"[watcher] stop failed: {e}\n")
            self._watcher_observer = None

    def _invalidate_cache(self):
        """文件变更时失效 RPC / 全文检索缓存（保留 zvec 集合句柄，避免锁冲突）"""
        self._cache.clear()
        fulltext_index.mark_dirty()
        from sidecar.rag.retriever import _query_cache

        _query_cache.clear()
        from sidecar.dashboard_status import invalidate_dashboard_cache

        invalidate_dashboard_cache()

    def _cached_or_compute(self, key, compute_fn):
        """通用缓存包装器：按工作区路径失效，带 TTL"""
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        data = compute_fn()
        self._cache.set(key, data)
        return data

    def _do_cascade_survey_update(self, topic):
        return self._topics_handler._do_cascade_survey_update(topic)

    @staticmethod
    def _rel_parts(file_path: str | Path) -> tuple[str, ...]:
        workspace = config.workspace_path
        path = Path(file_path)
        try:
            return path.relative_to(workspace).parts if workspace else path.parts
        except ValueError:
            return path.parts

    @staticmethod
    def _is_hidden_or_ignored(rel_parts: tuple[str, ...]) -> bool:
        # books/ 是成品书稿，不参与素材监听/自动分类/链接发现等素材管线。
        return (
            any(part.startswith(".") for part in rel_parts)
            or any(is_ignored_dir(part) for part in rel_parts)
            or any(part.lower() == BOOKS_FOLDER for part in rel_parts)
        )

    def _is_relevant_workspace_change(self, file_path, is_directory=False):
        path = Path(file_path)
        rel_parts = self._rel_parts(path)
        if self._is_hidden_or_ignored(rel_parts):
            return False
        if "wiki" in rel_parts:
            return False
        if is_directory:
            return True
        return path.suffix.lower() in WATCHED_WORKSPACE_SUFFIXES

    def _workspace_change_affects_wiki(self, change_type, file_path, src_path=None, is_directory=False):
        if change_type not in ("created", "deleted", "moved"):
            return False

        for changed_path in (file_path, src_path):
            if not changed_path:
                continue
            path = Path(changed_path)
            rel_parts = self._rel_parts(path)
            if not rel_parts or rel_parts[0] != NOTES_FOLDER:
                continue
            if self._is_hidden_or_ignored(rel_parts):
                continue
            if is_directory or path.suffix.lower() == ".md":
                return True
        return False

    def _track_watcher_path(self, file_path: str | None) -> None:
        if not file_path:
            return
        path = Path(file_path)
        if not path.is_file() or path.suffix.lower() != ".md":
            return
        rel_parts = self._rel_parts(path)
        if not rel_parts or "wiki" in rel_parts or self._is_hidden_or_ignored(rel_parts):
            return
        rel = str(Path(*rel_parts))
        with self._watcher_debounce_lock:
            self._watcher_changed_paths.add(rel)
        # LightRAG 走「标脏 + 空闲批量同步」：保存时不触发实体抽取，避免每次
        # 保存都产生一次 LLM 调用。未启用或未建库时 mark_dirty 直接返回。
        try:
            from sidecar.rag.lightrag_sync import mark_dirty

            mark_dirty(config.workspace_path, [rel])
        except Exception as e:
            logger.debug(f"[watcher] lightrag dirty mark failed: {e}")

    def _on_workspace_file_changed(self, change_type, file_path, src_path=None, is_directory=False):
        if not self._is_relevant_workspace_change(file_path, is_directory=is_directory) and (
            not src_path or not self._is_relevant_workspace_change(src_path, is_directory=is_directory)
        ):
            return

        if not is_directory:
            if change_type in ("created", "modified", "moved"):
                self._track_watcher_path(file_path)
            if change_type == "moved" and src_path:
                self._track_watcher_path(src_path)

        path = Path(file_path)
        if (
            config.ingest_auto_enabled
            and not is_directory
            and change_type in ("created", "moved")
            and path.suffix.lower() == ".md"
        ):
            rel_parts = self._rel_parts(path)
            if not self._is_hidden_or_ignored(rel_parts):
                self._auto_process_md_file(str(path))

        # Auto-convert non-markdown files when they appear in workspace
        if config.ingest_auto_enabled and not is_directory and change_type in ("created", "moved"):
            ext = path.suffix.lower()
            if ext in (".docx", ".doc", ".pptx", ".ppt", ".html", ".htm", ".txt"):
                rp = self._rel_parts(path)
                if not self._is_hidden_or_ignored(rp) and "wiki" not in rp and "Raw" not in rp:
                    self._auto_convert_new_file(str(path))

        with self._watcher_debounce_lock:
            if self._workspace_change_affects_wiki(change_type, file_path, src_path, is_directory=is_directory):
                self._watcher_needs_wiki_sync = True
            self._watcher_debounce_generation += 1
            current_generation = self._watcher_debounce_generation
            if self._watcher_debounce_timer:
                try:
                    self._watcher_debounce_timer.cancel()
                except RuntimeError:
                    logger.warning("[watcher] debounce timer already cancelled")
            self._watcher_debounce_timer = threading.Timer(5.0, self._emit_workspace_change, args=(current_generation,))
            self._watcher_debounce_timer.start()

    def _auto_process_md_file(self, file_path):
        def _send_event(event_dict):
            self._send_response({"id": "event", "result": event_dict})

        def _mark_wiki_sync():
            with self._watcher_debounce_lock:
                self._watcher_needs_wiki_sync = True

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

    def _auto_convert_new_file(self, file_path):
        """Auto-convert newly added non-markdown files to Markdown."""

        source_key = str(Path(file_path).resolve())
        with self._auto_convert_lock:
            if source_key in self._auto_convert_inflight:
                return
            self._auto_convert_inflight.add(source_key)

        def _do():
            try:
                from sidecar.folder_import import convert_new_workspace_file

                convert_new_workspace_file(file_path, send_response=self._send_response)
            except Exception as e:
                logger.warning("[watcher] auto-convert failed for %s: %s", file_path, e)
            finally:
                with self._auto_convert_lock:
                    self._auto_convert_inflight.discard(source_key)

        threading.Thread(target=_do, daemon=True).start()

    def _emit_workspace_change(self, generation: int):
        with self._watcher_debounce_lock:
            if generation != self._watcher_debounce_generation:
                # A newer timer has been scheduled; ignore this stale callback.
                return
        self._invalidate_cache()
        needs_wiki_sync = False
        changed_paths: list[str] = []
        with self._watcher_debounce_lock:
            needs_wiki_sync = self._watcher_needs_wiki_sync
            self._watcher_needs_wiki_sync = False
            changed_paths = sorted(self._watcher_changed_paths)
            self._watcher_changed_paths.clear()
        if needs_wiki_sync:
            try:
                sync_wiki_with_files()
            except Exception as e:
                logger.warning(f"[watcher] syncing WIKI after workspace change: {e}\n")
        if needs_wiki_sync and config.ingest_auto_enabled and config.rag_enabled:
            self._start_task("rag_auto_index", self._auto_rebuild_rag_index)
        self._send_response(
            {
                "id": "event",
                "result": {
                    "type": "workspace_files_changed",
                    "file_paths": changed_paths,
                },
            }
        )

    def _handle_watched_folder_files(self, files: list[str]):
        """监控目录新增文件/手动扫描后的统一入库入口。"""
        from sidecar.folder_import import handle_watched_folder_files

        handle_watched_folder_files(
            files,
            file_converter=self.file_converter,
            send_response=self._send_response,
        )

    @staticmethod
    def _import_markdown_file(src: Path, notes_dir: Path) -> dict:
        from sidecar.folder_import import import_markdown_file

        return import_markdown_file(src, notes_dir)

    def handle_request(self, request):
        self._router.handle(request)

    def shutdown(self):
        """Gracefully stop background services."""
        self._stop_watcher()
        self.folder_watcher.stop()
        self._router.shutdown(wait=False)
        # Shutdown module-level thread pools
        try:
            from utils.llm_utils import _LLM_EXECUTOR

            if _LLM_EXECUTOR is not None:
                _LLM_EXECUTOR.shutdown(wait=False)
        except Exception as e:
            log_exception("[shutdown] failed to shutdown LLM executor", e, level="debug", logger=logger)
        try:
            from sidecar.rag.retriever import _RETRIEVE_EXECUTOR

            _RETRIEVE_EXECUTOR.shutdown(wait=False)
        except Exception as e:
            log_exception("[shutdown] failed to shutdown retriever executor", e, level="debug", logger=logger)
        try:
            from sidecar.rag.index import clear_collection_cache

            clear_collection_cache(None)
        except Exception as e:
            log_exception("[shutdown] failed to clear RAG collection cache", e, level="debug", logger=logger)


def main():
    server = SidecarServer()
    server.start()
    logger.warning("[Python Sidecar] Ready")

    # 模型预热默认关闭：启动阶段不再加载 374MB 模型（CPU 归零、内存 -700MB）。
    # 首次 RAG 查询会按需加载；需要恢复旧行为时设置 NOTEAI_PRELOAD_MODELS=1。
    if os.environ.get("NOTEAI_PRELOAD_MODELS") == "1" and config.ai_enabled and config.rag_enabled:
        ModelWarmupManager.schedule_preload(delay=2.0)

    try:
        for raw_line in sys.stdin:
            request_line = raw_line.strip()
            if not request_line:
                continue
            try:
                request = json.loads(request_line)
                server.handle_request(request)
            except json.JSONDecodeError as e:
                server._send_response({"id": "", "error": f"Invalid JSON: {e}"})
            except Exception as e:
                server._send_response({"id": "", "error": str(e)})
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
