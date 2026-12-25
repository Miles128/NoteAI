"""RAG chat streaming: token batching and per-session gates."""

from __future__ import annotations

import threading

_SENTINEL_LINE_ANCHOR = "\nSUGGESTIONS_JSON:"


def _anchor_prefix_suffix_len(text: str, anchor: str = _SENTINEL_LINE_ANCHOR) -> int:
    """text 末尾与 anchor 前缀匹配的最长长度（0 表示完全不匹配）。"""
    max_len = min(len(text), len(anchor) - 1)
    for k in range(max_len, 0, -1):
        if text.endswith(anchor[:k]):
            return k
    return 0


class RagChatChunkBatcher:
    """流式回答 token 攒批：合并成整段 JSON 单次写 stdout。

    逐 token 发送时 2000 token 的回答 = 2000 次 write+flush+JSON 解析+前端事件；
    攒批后按定时器（50ms）或字符阈值（200）合并发送，网络与解析开销降一个量级。
    发送在锁外执行（锁内取数据），避免与 stdout 锁形成反向等待。

    hold_sentinel=True 时（仅第二阶段 RAG 回答开启）：独立扣留尾部可能属于
    行首 SUGGESTIONS_JSON: 哨兵的前缀字符，定时器不提前放出；确认进入哨兵后不再向
    UI 转发后续 token（完整哨兵仍由 LLM 返回值保留供 raw_decode 解析）；误匹配的
    文本立即放出，流结束 flush 时若未确认哨兵则放出全部残余扣留尾防丢字。
    """

    def __init__(
        self,
        send_response,
        *,
        flush_interval: float = 0.05,
        max_chars: int = 200,
        event_type: str = "rag_chat_chunk",
        hold_sentinel: bool = False,
    ):
        self._send_response = send_response
        self._interval = flush_interval
        self._max_chars = max_chars
        self._event_type = event_type
        self._hold_sentinel = hold_sentinel
        self._holdback = ""
        self._sentinel_started = False
        self._buffer: list[str] = []
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._closed = False

    def _filter_sentinel_locked(self, token: str) -> str:
        if self._sentinel_started:
            return ""
        combined = self._holdback + token
        idx = combined.find(_SENTINEL_LINE_ANCHOR)
        if idx >= 0:
            send_part = combined[:idx]
            self._holdback = ""
            self._sentinel_started = True
            return send_part
        hold_len = _anchor_prefix_suffix_len(combined)
        send_part = combined[: len(combined) - hold_len]
        self._holdback = combined[len(combined) - hold_len :] if hold_len else ""
        return send_part

    def append(self, token: str) -> None:
        if not token:
            return
        with self._lock:
            if self._closed:
                return
            if self._hold_sentinel:
                token = self._filter_sentinel_locked(token)
                if not token:
                    return
            self._buffer.append(token)
            if sum(len(t) for t in self._buffer) >= self._max_chars:
                self._send_locked()
                return
            if self._timer is None:
                self._timer = threading.Timer(self._interval, self._flush_from_timer)
                self._timer.daemon = True
                self._timer.start()

    def _flush_from_timer(self) -> None:
        payload = self._take_payload()
        if payload:
            self._emit(payload)

    def _send_locked(self) -> None:
        payload = "".join(self._buffer)
        self._buffer.clear()
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._emit(payload)

    def _take_payload(self, *, include_holdback: bool = False) -> str:
        with self._lock:
            self._timer = None
            if include_holdback and self._hold_sentinel and not self._sentinel_started and self._holdback:
                self._buffer.append(self._holdback)
                self._holdback = ""
            if not self._buffer:
                return ""
            payload = "".join(self._buffer)
            self._buffer.clear()
            return payload

    def _emit(self, payload: str) -> None:
        self._send_response({"id": "event", "result": {"type": self._event_type, "token": payload}})

    def flush(self) -> None:
        """流结束强制发送剩余 token 并停表。"""
        payload = self._take_payload(include_holdback=True)
        with self._lock:
            self._closed = True
        if payload:
            self._emit(payload)


class SessionGate:
    """按 session 的对话门禁：同会话串行、不同会话可并行。

    引用计数保证锁空闲即从字典移除，避免 session 锁无限累积。
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.users = 0
