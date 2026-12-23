"""L2 会话上下文预算与压缩（仅用于本次请求，不落盘）。

参考主流对话项目的上下文策略：最近 N 条保留摘要能力、长消息首尾抽取；
不修改数据库中的原始消息，也不写入用户画像等长期记忆。
"""

from __future__ import annotations

from typing import Any

from config import config

DEFAULT_MAX_MESSAGES = 6
DEFAULT_MAX_MESSAGE_CHARS = 1200
DEFAULT_MAX_TOTAL_CHARS = 5000
MIN_TOTAL_CHARS = 400


def compress_history_text(text: str, max_chars: int = DEFAULT_MAX_MESSAGE_CHARS) -> str:
    """把超长消息压缩为「开头 … 结尾」；尽量在句子/换行边界截断。"""
    if len(text) <= max_chars:
        return text
    if max_chars <= 4:
        return text[:max_chars]
    marker = " … "
    usable = max(2, max_chars - len(marker))
    head_budget = max(1, int(usable * 0.62))
    tail_budget = max(0, usable - head_budget)
    head = text[:head_budget]
    tail = text[-tail_budget:] if tail_budget else ""
    cut = max(head.rfind("\n"), head.rfind("。"), head.rfind("！"), head.rfind("？"))
    if cut >= head_budget // 2:
        head = head[: cut + 1]
    if tail:
        cuts = [pos for pos in (tail.find("\n"), tail.find("。"), tail.find("！"), tail.find("？")) if pos != -1]
        if cuts:
            pos = min(cuts)
            if pos <= tail_budget // 2:
                tail = tail[pos + 1 :]
    return (head.rstrip() + marker + tail.lstrip())[:max_chars]


def history_budget_chars() -> int:
    """历史预算：不超过 max_context_tokens 的 25%，上限沿用 5000 字。"""
    try:
        context_tokens = int(getattr(config, "max_context_tokens", 128000) or 128000)
    except (TypeError, ValueError):
        context_tokens = 128000
    budget = int(context_tokens * 0.25)
    return max(MIN_TOTAL_CHARS, min(DEFAULT_MAX_TOTAL_CHARS, budget))


def build_limited_history(
    raw_history: Any,
    *,
    max_messages: int = DEFAULT_MAX_MESSAGES,
    max_total_chars: int | None = None,
    max_message_chars: int = DEFAULT_MAX_MESSAGE_CHARS,
) -> str:
    if not isinstance(raw_history, list):
        return ""
    entries: list[tuple[str, str]] = []
    for message in raw_history[-max_messages:]:
        if not isinstance(message, dict):
            continue
        role = "用户" if message.get("role") == "user" else "助手"
        content = str(message.get("content") or "").strip()
        if content:
            entries.append((role, content))
    if not entries:
        return ""

    budget = max_total_chars if max_total_chars is not None else history_budget_chars()
    budget = max(40, int(budget))
    prefix_len = sum(len(role) + 2 for role, _ in entries)
    body_budget = max(40, budget - prefix_len - len(entries))
    per_message_cap = max(
        60,
        min(max_message_chars, body_budget // len(entries)),
    )
    lines = [f"{role}: {compress_history_text(content, per_message_cap)}" for role, content in entries]
    result = "\n".join(lines)
    if len(result) > budget:
        # 极端长前缀/标点下仍需保证预算：保留最新消息尾部
        result = result[-budget:]
    return result
