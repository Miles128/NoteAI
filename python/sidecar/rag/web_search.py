import re
import threading
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeoutError
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote_plus, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from sidecar.rag import degrade_stats
from utils.error_handler import log_exception
from utils.logger import logger
from utils.network_security import safe_get, validate_public_http_url

MAX_RESULTS = 5
MAX_CONTENT_CHARS = 2000
_PAGE_FETCH_TIMEOUT_SECONDS = 10
_SEARCH_TIMEOUT_SECONDS = 5

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def _record_search_failure(stage: str, error: Exception) -> None:
    """联网搜索失败：保留既有降级行为（返回空），但计入降级统计便于观测。"""
    degrade_stats.record("web_search", error)
    log_exception(f"[rag/web_search] {stage} failed", error, level="warning", logger=logger)


def _string_attribute(value: object) -> str:
    """Return a scalar HTML attribute and reject malformed list-valued attributes."""
    return value.strip() if isinstance(value, str) else ""


def _extract_ddg_url(href: str) -> str:
    if not href:
        return ""
    parsed = urlparse(href)
    if "uddg" in parse_qs(parsed.query):
        return unquote_plus(parse_qs(parsed.query)["uddg"][0])
    if href.startswith("http"):
        return href
    return ""


def _is_safe_url(url: str) -> bool:
    """Compatibility predicate backed by DNS- and redirect-aware network_security rules."""
    try:
        validate_public_http_url(url)
        return True
    except Exception:
        return False


def _http_get(url: str, *, timeout: float):
    """GET public URL via safe_get (re-validates DNS and every redirect hop)."""
    return safe_get(requests, url, headers=_HEADERS, timeout=timeout)


def duckduckgo_search(query: str, *, strict: bool = False) -> list[dict[str, Any]]:
    def _run() -> list[dict[str, Any]]:
        url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
        resp = _http_get(url, timeout=_SEARCH_TIMEOUT_SECONDS)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        results: list[dict[str, Any]] = []
        for item in soup.select(".result"):
            title_tag = item.select_one(".result__a")
            if not title_tag:
                continue
            title = title_tag.get_text(strip=True)
            href = _extract_ddg_url(_string_attribute(title_tag.get("href")))
            snippet_tag = item.select_one(".result__snippet")
            snippet = snippet_tag.get_text(strip=True) if snippet_tag else ""
            if title and href and _is_safe_url(href):
                results.append({"title": title, "url": href, "snippet": snippet})
            if len(results) >= MAX_RESULTS:
                break
        return results

    try:
        return _run()
    except Exception as e:
        if strict:
            raise
        _record_search_failure("duckduckgo", e)
        return []


def bing_search(query: str, *, strict: bool = False) -> list[dict[str, Any]]:
    """Search Bing's public result page before falling back to other providers."""

    def _run() -> list[dict[str, Any]]:
        url = f"https://www.bing.com/search?q={quote_plus(query)}&count={MAX_RESULTS}"
        resp = _http_get(url, timeout=_SEARCH_TIMEOUT_SECONDS)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        results: list[dict[str, Any]] = []
        for item in soup.select("li.b_algo"):
            title_tag = item.select_one("h2 a")
            if not title_tag:
                continue
            title = title_tag.get_text(strip=True)
            href = _string_attribute(title_tag.get("href"))
            snippet_tag = item.select_one(".b_caption p")
            snippet = snippet_tag.get_text(" ", strip=True) if snippet_tag else ""
            if title and href and _is_safe_url(href):
                results.append({"title": title, "url": href, "snippet": snippet})
            if len(results) >= MAX_RESULTS:
                break
        return results

    try:
        return _run()
    except Exception as e:
        if strict:
            raise
        _record_search_failure("bing", e)
        return []


def baidu_search(query: str, *, strict: bool = False) -> list[dict[str, Any]]:
    def _run() -> list[dict[str, Any]]:
        url = f"https://www.baidu.com/s?wd={quote_plus(query)}&rn={MAX_RESULTS}"
        resp = _http_get(url, timeout=_SEARCH_TIMEOUT_SECONDS)
        resp.raise_for_status()
        resp.encoding = resp.apparent_encoding or "utf-8"
        if "安全验证" in resp.text or "验证" in resp.text[:500]:
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        results: list[dict[str, Any]] = []
        for item in soup.select("div.result, div.c-container"):
            title_tag = item.select_one("h3 a")
            if not title_tag:
                continue
            title = title_tag.get_text(strip=True)
            href = _string_attribute(title_tag.get("href"))

            snippet = ""
            for sel in (
                "span.content-right_8Zs40",
                ".c-abstract",
                "div.c-abstract",
                ".c-span-last",
                "div.c-span-last",
                "div.c-span9",
                "div.c-span12",
                "p",
            ):
                snippet_tag = item.select_one(sel)
                if snippet_tag:
                    text = snippet_tag.get_text(strip=True)
                    if len(text) > len(title) + 5:
                        snippet = text
                        break
            if not snippet:
                all_text = item.get_text(separator=" ", strip=True)
                remainder = all_text.replace(title, "", 1).strip()
                if len(remainder) > 20:
                    snippet = remainder[:300]

            if href and not href.startswith("http"):
                try:
                    head_resp = _http_get(urljoin("https://www.baidu.com", href), timeout=_SEARCH_TIMEOUT_SECONDS)
                    href = str(head_resp.url)
                except Exception as e:
                    logger.debug(f"[rag/web_search] resolve baidu redirect failed: {e}")

            if title and href and _is_safe_url(href):
                results.append({"title": title, "url": href, "snippet": snippet})
            if len(results) >= MAX_RESULTS:
                break
        return results

    try:
        return _run()
    except Exception as e:
        if strict:
            raise
        _record_search_failure("baidu", e)
        return []


def web_search(query: str, *, strict: bool = False) -> list[dict[str, Any]]:
    if not strict:
        results = bing_search(query)
        if results:
            return results

        logger.warning("[rag/web_search] Bing returned no results, trying DuckDuckGo")
        results = duckduckgo_search(query)
        if results:
            return results
        logger.warning("[rag/web_search] DuckDuckGo returned no results, trying Baidu")
        return baidu_search(query)

    last_error: Exception | None = None
    any_success = False
    for engine, label in ((bing_search, "bing"), (duckduckgo_search, "duckduckgo"), (baidu_search, "baidu")):
        try:
            rows = engine(query, strict=True)
        except Exception as e:
            last_error = e
            logger.info(f"[rag/web_search] {label} failed, trying next provider: {e}")
            continue
        any_success = True
        if rows:
            return rows
    if not any_success and last_error is not None:
        raise last_error
    return []


def fetch_page_content(url: str) -> str:
    if not _is_safe_url(url):
        return ""
    try:
        from markdownify import markdownify as md
        from readability import Document

        resp = _http_get(url, timeout=_PAGE_FETCH_TIMEOUT_SECONDS)
        resp.raise_for_status()
        content_type = resp.headers.get("Content-Type", "")
        if "text/html" not in content_type and "application/xhtml" not in content_type:
            return ""
        resp.encoding = resp.apparent_encoding or "utf-8"
        html = resp.text

        doc = Document(html)
        title = doc.title()
        content = md(doc.summary())
        text = f"# {title}\n\n{content}"
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text[:MAX_CONTENT_CHARS]
    except Exception as e:
        _record_search_failure(f"fetch {url}", e)
        return ""


def _fetch_search_result(r: dict, fut: Future) -> None:
    try:
        content = fetch_page_content(r["url"])
        fut.set_result(
            {
                "title": r["title"],
                "url": r["url"],
                "snippet": r["snippet"],
                "content": content or r["snippet"],
            }
        )
    except BaseException as e:
        fut.set_exception(e)


def search_and_fetch(query: str, max_pages: int = 2, *, strict: bool = False) -> list[dict[str, Any]]:
    """Search and fetch top pages concurrently using daemon threads with a hard deadline.

    Daemon threads avoid concurrent.futures executor atexit joins blocking sidecar exit;
    results keep the search ranking order rather than completion order.
    """
    results = web_search(query, strict=strict)
    if not results:
        return []

    selected = results[:max_pages]
    futures: list[Future] = []
    for r in selected:
        fut: Future = Future()
        t = threading.Thread(
            target=_fetch_search_result,
            args=(r, fut),
            name="rag-web-page",
            daemon=True,
        )
        t.start()
        futures.append(fut)

    deadline = time.monotonic() + _PAGE_FETCH_TIMEOUT_SECONDS + 5
    fetched: list[dict[str, Any]] = []
    for r, fut in zip(selected, futures, strict=False):
        content = ""
        try:
            remaining = max(0.0, deadline - time.monotonic())
            item = fut.result(timeout=remaining)
            content = item["content"]
        except FutureTimeoutError:
            content = ""
        except Exception:
            content = ""
        fetched.append(
            {
                "title": r["title"],
                "url": r["url"],
                "snippet": r["snippet"],
                "content": content or r["snippet"],
            }
        )
    return fetched
