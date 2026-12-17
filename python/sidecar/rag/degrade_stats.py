"""RAG 可选增强通道的降级计数（进程级、线程安全）。

LightRAG 召回、图谱扩展召回、HyDE 都属于"失败就静默退回普通检索"的可选通道。
静默降级本身是设计意图，但如果不留痕，检索质量下降时就无法区分"没命中"和
"通道挂了"。这里记录失败次数与最近一次错误，供 ``rag_index_status`` 与前端角标读取。
"""

from __future__ import annotations

import threading
import time
from typing import Any

CHANNELS = (
    "lightrag",
    "lightrag_sync",
    "graph_expand",
    "hyde",
    "object_context",
    "relation_context",
    "relation_paths",
    "topic_overview",
    "topic_anchoring",
    "web_search",
    "index_query",
    "reranker",
)

_lock = threading.Lock()
_counts: dict[str, int] = {}
_last_error: dict[str, dict[str, Any]] = {}


def record(channel: str, error: BaseException | None = None) -> None:
    """记一次降级。``channel`` 取 :data:`CHANNELS` 之一。"""
    with _lock:
        _counts[channel] = _counts.get(channel, 0) + 1
        if error is not None:
            message = str(error).strip() or error.__class__.__name__
            _last_error[channel] = {"message": message[:300], "at": time.time()}


def snapshot() -> dict[str, dict[str, Any]]:
    """返回各通道的失败计数与最近一次错误，无失败时计数为 0。

    除 :data:`CHANNELS` 预置的通道外，任何被 ``record`` 过的通道也会一并返回。
    """
    with _lock:
        names = list(CHANNELS)
        names.extend(sorted(name for name in _counts if name not in CHANNELS))
        return {
            channel: {
                "count": _counts.get(channel, 0),
                "last_error": dict(_last_error[channel]) if channel in _last_error else None,
            }
            for channel in names
        }


def reset() -> None:
    """清空计数（测试使用）。"""
    with _lock:
        _counts.clear()
        _last_error.clear()
