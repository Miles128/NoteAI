"""Persistent semantic materialization failure queue (mirrors cascade_failures pattern).

物化失败保留上一版可用页面，同时把失败条目落盘到工作区
``.noteai/semantic_materialize_failures.json``，由统一 Inbox 以
``semantic_materialize_fail`` 条目呈现并支持重试/忽略。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from config import config
from config.settings import WORKSPACE_APP_FOLDER


def _failures_path(workspace: str | None = None) -> Path | None:
    ws = workspace or config.workspace_path
    if not ws:
        return None
    p = Path(ws) / WORKSPACE_APP_FOLDER / "semantic_materialize_failures.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def load_semantic_materialize_failures(workspace: str | None = None) -> list[dict]:
    path = _failures_path(workspace)
    if not path or not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_semantic_materialize_failures(items: list[dict], workspace: str | None = None) -> None:
    path = _failures_path(workspace)
    if not path:
        return
    path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def _failure_key(entry: dict) -> tuple[str, str]:
    return str(entry.get("kind") or ""), str(entry.get("target_id") or "")


def update_semantic_materialize_failures(
    *,
    workspace: str | None = None,
    failures: list[dict] | None = None,
    cleared_keys: set[tuple[str, str]] | None = None,
    document_ids: list[str] | set[str] | tuple[str, ...] = (),
    topics: list[str] | set[str] | tuple[str, ...] = (),
) -> list[dict]:
    """一次性合并本次物化结果：清掉本轮成功的旧条目，写入/刷新本轮失败条目。"""
    cleared = set(cleared_keys or ())
    items = [entry for entry in load_semantic_materialize_failures(workspace) if _failure_key(entry) not in cleared]
    docs = sorted(str(x) for x in document_ids or ())
    tps = sorted(str(x) for x in topics or ())
    now = time.time()
    for failure in failures or ():
        if not isinstance(failure, dict):
            continue
        kind = str(failure.get("kind") or "").strip()
        if not kind:
            continue
        target_id = str(failure.get("id") or "")
        key = (kind, target_id)
        items = [entry for entry in items if _failure_key(entry) != key]
        items.append(
            {
                "kind": kind,
                "target_id": target_id,
                "error": str(failure.get("error") or "")[:500],
                "document_ids": docs,
                "topics": tps,
                "ts": now,
            }
        )
    save_semantic_materialize_failures(items, workspace)
    return items


def clear_semantic_materialize_failure(kind: str, target_id: str, workspace: str | None = None) -> None:
    key = (str(kind or ""), str(target_id or ""))
    items = [entry for entry in load_semantic_materialize_failures(workspace) if _failure_key(entry) != key]
    save_semantic_materialize_failures(items, workspace)


def find_semantic_materialize_failure(kind: str, target_id: str, workspace: str | None = None) -> dict[str, Any] | None:
    key = (str(kind or ""), str(target_id or ""))
    for entry in load_semantic_materialize_failures(workspace):
        if _failure_key(entry) == key:
            return entry
    return None
