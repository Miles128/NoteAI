"""LightRAG 增量同步（策略 A：保存只标脏，空闲后批量入库）。

保存笔记时只在 ``<workspace>/.noteai/lightrag_dirty.json`` 记录相对路径；
空闲 ``IDLE_SECONDS`` 后把待同步笔记批量写入 LightRAG。写入失败保留脏标记，
下次编辑或下次同步时重试。删除笔记不会从 LightRAG 移除旧文档（已知限制）。
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterable
from pathlib import Path

from config import config
from config.constants import WORKSPACE_APP_FOLDER
from sidecar.rag import degrade_stats
from utils.error_handler import log_exception
from utils.logger import logger

IDLE_SECONDS = 300.0
_DIRTY_FILENAME = "lightrag_dirty.json"

_lock = threading.Lock()
_sync_lock = threading.Lock()
_timer: threading.Timer | None = None


def _dirty_path(workspace: str) -> Path:
    return Path(workspace) / WORKSPACE_APP_FOLDER / _DIRTY_FILENAME


def pending(workspace: str | None = None) -> list[str]:
    """读取待同步的工作区相对路径。"""
    ws = workspace or config.workspace_path
    if not ws:
        return []
    try:
        data = json.loads(_dirty_path(ws).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("paths") if isinstance(data, dict) else data
    return sorted({str(item) for item in items or [] if str(item).strip()})


def _write_paths(workspace: str, paths: Iterable[str]) -> None:
    target = _dirty_path(workspace)
    if not paths:
        try:
            target.unlink(missing_ok=True)
        except OSError as e:
            logger.debug(f"[rag/lightrag] 清理脏标记失败: {e}")
        return
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"paths": sorted(paths)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(target)
    except OSError as e:
        logger.warning(f"[rag/lightrag] 写入脏标记失败: {e}")


def mark_dirty(workspace: str | None, rel_paths: Iterable[str]) -> int:
    """标记待同步笔记并重置空闲计时；返回累计待同步数量。

    仅在 LightRAG 已启用且已建库时生效，避免为未使用的通道留状态文件。
    """
    from sidecar.rag.lightrag_engine import has_index
    from sidecar.rag.rag_config import lightrag_enabled

    ws = workspace or config.workspace_path
    paths = {str(p).strip() for p in rel_paths or [] if str(p).strip()}
    if not ws or not paths or not lightrag_enabled() or not has_index(ws):
        return 0

    with _lock:
        merged = set(pending(ws)) | paths
        _write_paths(ws, merged)
        count = len(merged)
    _schedule_sync(ws)
    return count


def schedule_if_pending(workspace: str | None = None) -> int:
    """启动/切换工作区时恢复未完成的同步（上次退出时计时器可能还没触发）。"""
    from sidecar.rag.lightrag_engine import has_index
    from sidecar.rag.rag_config import lightrag_enabled

    ws = workspace or config.workspace_path
    paths = pending(ws)
    if not ws or not paths or not lightrag_enabled() or not has_index(ws):
        return 0
    _schedule_sync(ws)
    return len(paths)


def _schedule_sync(workspace: str) -> None:
    global _timer
    with _lock:
        if _timer is not None:
            _timer.cancel()
        timer = threading.Timer(IDLE_SECONDS, _on_idle, args=(workspace,))
        timer.daemon = True
        _timer = timer
        timer.start()


def _on_idle(workspace: str) -> None:
    global _timer
    with _lock:
        _timer = None
    try:
        sync_now(workspace)
    except Exception as e:
        degrade_stats.record("lightrag_sync", e)
        log_exception("[rag/lightrag] 空闲同步失败", e, level="warning", logger=logger)


def cancel_timer() -> None:
    """取消空闲计时（测试与工作区切换时用）。"""
    global _timer
    with _lock:
        if _timer is not None:
            _timer.cancel()
            _timer = None


def sync_now(workspace: str | None = None) -> dict:
    """把待同步笔记批量写入 LightRAG；失败时保留脏标记。"""
    from sidecar.rag.lightrag_engine import ingest

    ws = workspace or config.workspace_path
    paths = pending(ws)
    if not ws or not paths:
        return {"synced": 0, "dropped": 0, "pending": 0}

    root = Path(ws)
    documents: list[tuple[str, str]] = []
    dropped: list[str] = []
    for rel in paths:
        file = root / rel
        if not file.is_file():
            dropped.append(rel)
            continue
        try:
            documents.append((rel, file.read_text(encoding="utf-8")))
        except OSError as e:
            logger.debug(f"[rag/lightrag] 读取待同步笔记失败 {rel}: {e}")
            dropped.append(rel)

    with _sync_lock:
        synced = ingest(ws, documents, replace=True) if documents else 0
        if synced >= len(documents):
            done = set(dropped) | {rel for rel, _ in documents}
            remaining = [p for p in paths if p not in done]
            with _lock:
                _write_paths(ws, remaining)
        else:
            remaining = paths
            logger.warning(f"[rag/lightrag] 增量入库未完成（{synced}/{len(documents)}），保留脏标记")
    return {"synced": synced, "dropped": len(dropped), "pending": len(remaining)}


__all__ = ["IDLE_SECONDS", "cancel_timer", "mark_dirty", "pending", "schedule_if_pending", "sync_now"]
