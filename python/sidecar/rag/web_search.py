import ipaddress
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import parse_qs, quote_plus, unquote_plus, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from sidecar.rag import degrade_stats
from utils.error_handler import log_exception
from utils.logger import logger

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


def duckduckgo_search(query: str) -> list:
    try:
        url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
        if not _is_safe_url(url):
            return []
        resp = requests.get(url, headers=_HEADERS, timeout=_SEARCH_TIMEOUT_SECONDS, allow_redirects=True)
        if not _is_safe_url(resp.url):
            return []
        resp.raise_for_status()

        soup = BeautifulSoup(resp.text, "html.parser")
        results = []

        for item in soup.select(".result"):
            title_tag = item.select_one(".result__a")
            if not title_tag:
                continue

            title = title_tag.get_text(strip=True)
            href = _extract_ddg_url(_string_attribute(title_tag.get("href")))

            snippet = ""
            snippet_tag = item.select_one(".result__snippet")
            if snippet_tag:
                snippet = snippet_tag.get_text(strip=True)

            if title and href:
                results.append(
                    {
                        "title": title,
                        "url": href,
                        "snippet": snippet,
                    }
                )

            if len(results) >= MAX_RESULTS:
                break

        return results
    except Exception as e:
        _record_search_failure("duckduckgo", e)
        return []


def bing_search(query: str) -> list:
    """Search Bing's public result page before falling back to other providers."""
    try:
        url = f"https://www.bing.com/search?q={quote_plus(query)}&count={MAX_RESULTS}"
        if not _is_safe_url(url):
            return []
        resp = requests.get(url, headers=_HEADERS, timeout=_SEARCH_TIMEOUT_SECONDS, allow_redirects=True)
        if not _is_safe_url(resp.url):
            return []
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        results = []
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
    except Exception as e:
        _record_search_failure("bing", e)
        return []


def baidu_search(query: str) -> list:
    try:
        url = f"https://www.baidu.com/s?wd={quote_plus(query)}&rn={MAX_RESULTS}"
        if not _is_safe_url(url):
            return []
        resp = requests.get(url, headers=_HEADERS, timeout=_SEARCH_TIMEOUT_SECONDS, allow_redirects=True)
        if not _is_safe_url(resp.url):
            return []
        resp.raise_for_status()
        resp.encoding = resp.apparent_encoding or "utf-8"

        if "安全验证" in resp.text or "验证" in resp.text[:500]:
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        results = []

        for item in soup.select("div.result, div.c-container"):
            title_tag = item.select_one("h3 a")
            if not title_tag:
                continue

            title = title_tag.get_text(strip=True)
            href = _string_attribute(title_tag.get("href"))

            snippet = ""
            for sel in [
                "span.content-right_8Zs40",
                ".c-abstract",
                "div.c-abstract",
                ".c-span-last",
                "div.c-span-last",
                "div.c-span9",
                "div.c-span12",
                "p",
            ]:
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
                    head_resp = requests.get(
                        urljoin("https://www.baidu.com", href),
                        headers=_HEADERS,
                        timeout=_SEARCH_TIMEOUT_SECONDS,
                        allow_redirects=True,
                    )
                    href = str(head_resp.url) if _is_safe_url(head_resp.url) else ""
                except Exception as e:
                    logger.warning(f"[rag/web_search] resolve url {href} error: {e}\n")

            if title and href:
                results.append(
                    {
                        "title": title,
                        "url": href,
                        "snippet": snippet,
                    }
                )

            if len(results) >= MAX_RESULTS:
                break

        return results
    except Exception as e:
        _record_search_failure("baidu", e)
        return []


def web_search(query: str) -> list:
    results = bing_search(query)
    if results:
        return results

    logger.warning("[rag/web_search] Bing returned no results, trying DuckDuckGo")
    results = duckduckgo_search(query)
    if results:
        return results
    logger.warning("[rag/web_search] DuckDuckGo returned no results, trying Baidu")
    return baidu_search(query)


def _is_safe_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        if not hostname:
            return False
        if hostname in ("localhost", "127.0.0.1", "0.0.0.0", "::1"):
            return False
        try:
            ip = ipaddress.ip_address(hostname)
            if ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_link_local:
                return False
        except ValueError as e:
            logger.warning(f"[rag/web_search] parse ip error: {e}\n")
        return parsed.scheme in ("http", "https")
    except Exception:
        return False


def fetch_page_content(url: str) -> str:
    if not _is_safe_url(url):
        return ""
    try:
        from markdownify import markdownify as md
        from readability import Document

        resp = requests.get(url, headers=_HEADERS, timeout=_PAGE_FETCH_TIMEOUT_SECONDS, allow_redirects=True)
        if not _is_safe_url(resp.url):
            return ""
        resp.raise_for_status()
        resp.encoding = resp.apparent_encoding or "utf-8"
        html = resp.text

        content_type = resp.headers.get("Content-Type", "")
        if "text/html" not in content_type and "application/xhtml" not in content_type:
            return ""

        doc = Document(html)
        title = doc.title()
        content = md(doc.summary())
        text = f"# {title}\n\n{content}"
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text[:MAX_CONTENT_CHARS]
    except Exception as e:
        _record_search_failure(f"fetch {url}", e)
        return ""


def search_and_fetch(query: str, max_pages: int = 2) -> list:
    results = web_search(query)
    if not results:
        return []

    fetched = []
    with ThreadPoolExecutor(max_workers=max_pages) as executor:
        future_map = {executor.submit(fetch_page_content, r["url"]): r for r in results[:max_pages]}
        for future in as_completed(future_map, timeout=_PAGE_FETCH_TIMEOUT_SECONDS + 5):
            r = future_map[future]
            try:
                content = future.result(timeout=_PAGE_FETCH_TIMEOUT_SECONDS)
            except Exception:
                content = ""
            if content:
                fetched.append(
                    {
                        "title": r["title"],
                        "url": r["url"],
                        "snippet": r["snippet"],
                        "content": content,
                    }
                )
            else:
                fetched.append(
                    {
                        "title": r["title"],
                        "url": r["url"],
                        "snippet": r["snippet"],
                        "content": r["snippet"],
                    }
                )
    return fetched
