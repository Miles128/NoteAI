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

from config import config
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
from sidecar.workspace_watcher import (
    WATCHED_WORKSPACE_SUFFIXES,
    WorkspaceWatcher,
    is_hidden_or_ignored,
    is_relevant_workspace_change,
    rel_parts,
    workspace_change_affects_wiki,
)
from utils.error_handler import log_exception
from utils.fulltext_index import fulltext_index
from utils.logger import logger
from utils.ttl_cache import TTLCache

__all__ = ["SidecarServer", "WATCHED_WORKSPACE_SUFFIXES", "main"]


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
        self._workspace_watcher: WorkspaceWatcher | None = None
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

    @property
    def watcher(self) -> WorkspaceWatcher:
        """工作区监听器（懒创建，兼容 ``SidecarServer.__new__`` 的测试用法）。"""
        watcher = self.__dict__.get("_workspace_watcher")
        if watcher is None:
            watcher = WorkspaceWatcher(self)
            self.__dict__["_workspace_watcher"] = watcher
        return watcher

    def _setup_watcher(self, workspace_path):
        self.watcher.setup(workspace_path)
        self._restart_folder_monitor()

    def _restart_folder_monitor(self):
        """按当前工作区重新加载并启动文件夹监控（切换工作区后自动生效）。"""
        workspace = config.workspace_path
        folders = load_watched_folders(workspace) if workspace and Path(workspace).exists() else []
        self.folder_watcher.start(folders)

    def _stop_watcher(self):
        self.watcher.stop()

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
        return rel_parts(file_path)

    @staticmethod
    def _is_hidden_or_ignored(parts: tuple[str, ...]) -> bool:
        return is_hidden_or_ignored(parts)

    def _is_relevant_workspace_change(self, file_path, is_directory=False):
        return is_relevant_workspace_change(file_path, is_directory=is_directory)

    def _workspace_change_affects_wiki(self, change_type, file_path, src_path=None, is_directory=False):
        return workspace_change_affects_wiki(change_type, file_path, src_path, is_directory=is_directory)

    def _track_watcher_path(self, file_path: str | None) -> None:
        self.watcher.track_path(file_path)

    def _on_workspace_file_changed(self, change_type, file_path, src_path=None, is_directory=False):
        self.watcher.on_file_changed(change_type, file_path, src_path=src_path, is_directory=is_directory)

    def _auto_process_md_file(self, file_path):
        return self.watcher.auto_process_md_file(file_path)

    def _auto_convert_new_file(self, file_path):
        self.watcher.auto_convert_new_file(file_path)

    def _emit_workspace_change(self, generation: int):
        self.watcher.emit_workspace_change(generation)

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
