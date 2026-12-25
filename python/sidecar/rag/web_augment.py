"""知识问答的联网搜索补充：并行获取公开网页证据并转成可引用片段。"""

from __future__ import annotations

import re
import threading
from urllib.parse import urlparse

from sidecar.rag.web_search import search_and_fetch

MAX_WEB_SOURCES = 2
MAX_WEB_CONTENT_CHARS = 1200

_DEEPSEEK_WEB_SEARCH_TOOL = {"type": "deepseek_web_search"}

_TRIVIAL_MESSAGES = frozenset(
    {
        "你好",
        "您好",
        "嗨",
        "在吗",
        "在么",
        "早上好",
        "上午好",
        "下午好",
        "晚上好",
        "晚安",
        "谢谢",
        "感谢",
        "多谢",
        "好的",
        "好",
        "嗯",
        "嗯嗯",
        "ok",
        "okay",
        "hi",
        "hello",
        "hey",
        "thanks",
        "thankyou",
        "bye",
        "goodbye",
        "拜拜",
        "再见",
    }
)
_TRIVIAL_STRIP_RE = re.compile(r"[\s,，。.!！?？~～、:：;；'\"“”‘’()（）]+")


def should_search_web(question: str) -> bool:
    """跳过寒暄/致谢这类不值得联网搜索的短消息。"""
    text = _TRIVIAL_STRIP_RE.sub("", (question or "").strip()).lower()
    if not text:
        return False
    return text not in _TRIVIAL_MESSAGES


_FRESHNESS_TERMS_ZH = (
    "今天",
    "今日",
    "最新",
    "刚刚",
    "刚才",
    "实时",
    "新闻",
    "汇率",
    "股价",
    "行情",
    "天气",
    "比分",
)
_FRESHNESS_RE_EN = re.compile(r"\b(latest|today|breaking|news|exchange rate|stock price)\b", re.IGNORECASE)
# 与 chat_answer 的上下文分类对齐：这些来源不作 [n] 原文引用，因此不计入「本地可引原文证据」。
_NON_CITABLE_WEB_SOURCE_TYPES = frozenset({"survey", "backlink", "topic_tree", "lightrag_graph"})


def wants_fresh_web_info(question: str) -> bool:
    """问题是否显式表达外部最新/实时信息诉求（即便库内有旧笔记也可能需要联网）。"""
    text = (question or "").strip()
    if not text:
        return False
    if any(term in text for term in _FRESHNESS_TERMS_ZH):
        return True
    return bool(_FRESHNESS_RE_EN.search(text))


def should_supplement_web(
    question: str,
    search_results: list[dict] | None,
    *,
    question_shape: str = "default",
    weak_score_threshold: float = 0.33,
) -> bool:
    """联网 AI 搜索开启后的按需触发（A2）：只在本地证据不足、缺口题型或有明确时效诉求时补联网。

    本地命中良好（有可引用原文且最高分 >= weak_score_threshold）时不触发联网，做到零搜索词外发。
    """
    if not should_search_web(question):
        return False
    if wants_fresh_web_info(question):
        return True
    if question_shape == "gap":
        return True

    local_scores: list[float] = []
    for row in search_results or []:
        if not isinstance(row, dict):
            continue
        if row.get("source_type") in _NON_CITABLE_WEB_SOURCE_TYPES:
            continue
        if not str(row.get("file_path") or "").strip():
            continue
        if not str(row.get("content") or "").strip():
            continue
        try:
            local_scores.append(float(row.get("score", 0) or 0))
        except (TypeError, ValueError):
            local_scores.append(0.0)
    if not local_scores:
        return True
    return max(local_scores) < weak_score_threshold


def _host(url: str) -> str:
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def deepseek_web_search_tools() -> list[dict]:
    """DeepSeek 服务端联网工具声明；每次返回新列表避免调用方共享可变对象。"""
    return [dict(_DEEPSEEK_WEB_SEARCH_TOOL)]


def _web_citation(index: int, title: str, url: str) -> dict:
    return {
        "index": index,
        "file_path": "",
        "file_name": title or url,
        "source_label": title or url,
        "section_title": "",
        "topic": _host(url),
        "source_type": "web",
        "url": url,
    }


def fetch_web_sources(
    question: str,
    *,
    max_sources: int = MAX_WEB_SOURCES,
    deadline: float | None = None,
    cancel_event: threading.Event | None = None,
) -> list[dict]:
    """联网搜索问题并返回去重后的网页结果；引擎全部失败或超预算时抛给调用方统一记降级。"""
    query = (question or "").strip()
    if not query or not should_search_web(query):
        return []
    search_kwargs: dict = {}
    if deadline is not None:
        search_kwargs["deadline"] = deadline
    if cancel_event is not None:
        search_kwargs["cancel_event"] = cancel_event
    rows = search_and_fetch(query, max_pages=max_sources, strict=True, **search_kwargs)

    results: list[dict] = []
    seen: set[str] = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        url = str(row.get("url") or "").strip()
        if not url or url in seen:
            continue
        title = str(row.get("title") or "").strip() or _host(url) or url
        content = str(row.get("content") or row.get("snippet") or "").strip()
        if not content:
            content = str(row.get("snippet") or "").strip()
        if not content and not title:
            continue
        seen.add(url)
        results.append(
            {
                "title": title,
                "url": url,
                "snippet": str(row.get("snippet") or "").strip(),
                "content": content[:MAX_WEB_CONTENT_CHARS],
            }
        )
        if len(results) >= max_sources:
            break
    return results


def build_web_evidence(web_results: list[dict], *, start_index: int) -> tuple[str, list[dict]]:
    """把网页结果格式化为【联网搜索】块与可点击引用，编号从 start_index 连续。"""
    parts: list[str] = []
    citations: list[dict] = []
    index = max(1, int(start_index))
    for row in web_results or []:
        if not isinstance(row, dict):
            continue
        url = str(row.get("url") or "").strip()
        title = str(row.get("title") or "").strip() or _host(url)
        content = (str(row.get("content") or row.get("snippet") or "")).strip()
        if not url or (not title and not content):
            continue
        parts.append(f"[{index}] {title}\n{url}\n{content}")
        citations.append(_web_citation(index, title, url))
        index += 1
    return "\n\n".join(parts), citations


def _annotation_payload(annotation: dict) -> tuple[str, str, int | None, int | None]:
    nested = annotation.get("url_citation")
    payload = nested if isinstance(nested, dict) else annotation
    url = str(payload.get("url") or annotation.get("url") or "").strip()
    title = str(payload.get("title") or annotation.get("title") or "").strip() or url
    raw_start = payload.get("start_index", annotation.get("start_index"))
    raw_end = payload.get("end_index", annotation.get("end_index"))
    try:
        start = int(raw_start) if raw_start is not None else None
    except (TypeError, ValueError):
        start = None
    try:
        end = int(raw_end) if raw_end is not None else None
    except (TypeError, ValueError):
        end = None
    return url, title, start, end


def apply_deepseek_web_annotations(answer: str, annotations: list, *, start_index: int) -> tuple[str, list[dict]]:
    """把 DeepSeek 服务端联网返回的 url_citation 区间转成正文 [n] 与网页引用。"""
    text = answer or ""
    if not text or not annotations:
        return text, []

    index = max(1, int(start_index))
    by_url: dict[str, int] = {}
    citations: list[dict] = []
    insertions: dict[int, list[int]] = {}
    seen_markers: set[tuple[int, int]] = set()

    for annotation in annotations:
        if not isinstance(annotation, dict):
            continue
        url, title, start, end = _annotation_payload(annotation)
        if not url or end is None:
            continue
        if start is not None and start > end:
            continue
        # annotation 的 end_index 按 Unicode 码点计数，与 Python str 索引一致。
        position = max(0, min(end, len(text)))
        citation_index = by_url.get(url)
        if citation_index is None:
            citation_index = index
            index += 1
            by_url[url] = citation_index
            citations.append(_web_citation(citation_index, title, url))
        marker_key = (position, citation_index)
        if marker_key in seen_markers:
            continue
        seen_markers.add(marker_key)
        insertions.setdefault(position, []).append(citation_index)

    if not insertions:
        return text, []

    transformed = text
    for position in sorted(insertions, reverse=True):
        marker = "".join(f"[{idx}]" for idx in insertions[position])
        transformed = transformed[:position] + marker + transformed[position:]
    return transformed, citations
