"""Lightweight JSON-RPC router for noteai sidecar. Supports sync and async handlers."""

import re
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from utils.error_codes import ErrorCode, NoteAIError, make_error
from utils.logger import logger


def _sanitize_error_message(message: str) -> str:
    """Remove absolute paths and home directory hints from RPC error messages."""
    if not message:
        return message
    home = str(Path.home())
    workspace = ""
    try:
        from config import config

        workspace = (config.workspace_path or "").strip()
    except Exception:
        workspace = ""
    for prefix in [workspace, home]:
        if prefix:
            message = message.replace(prefix, "<workspace>" if prefix == workspace else "<home>")
    # Collapse repeated placeholders
    message = re.sub(r"(<workspace>)+", "<workspace>", message)
    message = re.sub(r"(<home>)+", "<home>", message)
    return message


class RpcHandler:
    __slots__ = ("fn", "slow")

    def __init__(self, fn: Callable, slow: bool = False):
        self.fn = fn
        self.slow = slow


class RpcRouter:
    _MAX_WORKERS = 8
    # 慢池：长 LLM / embedding / 网络探测 / 包管理子进程调用。与快池隔离，避免持续
    # 几分钟的请求（如 resolve_cross_kind_merges、uninstall_component、llm_rewrite_stream）
    # 占住快槽位导致保存笔记、读取目录等毫秒级 RPC 排队。慢任务较多时也不能让 2 个慢槽位
    # 全部被长任务占满而饿死其余慢请求，故保留 4 个慢槽位。
    _SLOW_WORKERS = 4

    def __init__(self, send_response: Callable[[dict], None] | None = None):
        self._handlers: dict[str, RpcHandler] = {}
        self.send_response = send_response
        self._executor = ThreadPoolExecutor(max_workers=self._MAX_WORKERS, thread_name_prefix="rpc")
        self._slow_executor = ThreadPoolExecutor(max_workers=self._SLOW_WORKERS, thread_name_prefix="rpc-slow")

    def register(self, method: str, handler: Callable, *, slow: bool = False) -> None:
        """注册 RPC 方法。``slow=True`` 表示该方法可能长时间占用线程，投放到慢池。"""
        self._handlers[method] = RpcHandler(handler, slow=slow)

    def handle(self, request: dict) -> None:
        method = request.get("method", "")
        params = request.get("params", {})
        req_id = request.get("id", "")

        handler = self._handlers.get(method)
        if handler is None:
            err = make_error(ErrorCode.METHOD_NOT_FOUND, f"Unknown method: {method}")
            self._send_error(req_id, err)
            return

        def _run():
            try:
                result = handler.fn(params)
                self._send_ok(req_id, result)
            except NoteAIError as e:
                err = make_error(e.code, _sanitize_error_message(e.message), details=e.details)
                self._send_error(req_id, err)
            except Exception as e:
                logger.error(f"[ERROR] {method}: {e}\n{traceback.format_exc()}")
                err = make_error(
                    ErrorCode.INTERNAL_ERROR,
                    _sanitize_error_message(str(e) or ErrorCode.INTERNAL_ERROR.value),
                )
                self._send_error(req_id, err)

        # Submit all handlers (sync and async) to a worker pool so the
        # stdin read loop in main() is never blocked by a slow handler.
        executor = self._slow_executor if handler.slow else self._executor
        executor.submit(_run)

    def _send_ok(self, req_id: str, result: Any) -> None:
        if self.send_response is not None:
            self.send_response({"id": req_id, "result": result})

    def _send_error(self, req_id: str, error: dict | str) -> None:
        if self.send_response is not None:
            if isinstance(error, str):
                err = make_error(ErrorCode.INTERNAL_ERROR, error)
            else:
                err = error
            self.send_response({"id": req_id, "error": err})

    @property
    def methods(self):
        return list(self._handlers.keys())

    def shutdown(self, wait: bool = False):
        """Shutdown the thread pools used for async handlers."""
        for executor in (self._executor, self._slow_executor):
            try:
                executor.shutdown(wait=wait, cancel_futures=not wait)
            except Exception:
                pass
