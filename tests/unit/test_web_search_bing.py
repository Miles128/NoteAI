import socket
from types import SimpleNamespace

import pytest
from sidecar.rag import web_search


def test_web_search_prefers_bing(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(
        web_search, "bing_search", lambda query: calls.append(("bing", query)) or [{"url": "https://example.com"}]
    )
    monkeypatch.setattr(web_search, "duckduckgo_search", lambda _query: calls.append(("ddg", "")) or [])

    result = web_search.web_search("NoteAI")

    assert result == [{"url": "https://example.com"}]
    assert calls == [("bing", "NoteAI")]


def test_bing_search_extracts_results(monkeypatch) -> None:
    html = '<li class="b_algo"><h2><a href="https://example.com">Example</a></h2><div class="b_caption"><p>Snippet</p></div></li>'
    response = SimpleNamespace(text=html, url="https://www.bing.com/search?q=test", raise_for_status=lambda: None)
    monkeypatch.setattr(web_search.requests, "get", lambda *_args, **_kwargs: response)

    assert web_search.bing_search("test") == [{"title": "Example", "url": "https://example.com", "snippet": "Snippet"}]


def test_string_attribute_rejects_list_values() -> None:
    assert web_search._string_attribute(["https://example.com", "unexpected"]) == ""
    assert web_search._string_attribute(" https://example.com ") == "https://example.com"


@pytest.fixture(autouse=True)
def _mock_public_dns(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda _host, port, *_a, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 443))],
    )


def test_fetch_page_rejects_private_redirect_before_following(monkeypatch) -> None:
    requested: list[str] = []

    class FakeResp:
        status_code = 302
        headers = {"Location": "http://127.0.0.1/private"}
        text = ""
        url = "https://example.com/start"

        def close(self) -> None:
            return None

        def raise_for_status(self) -> None:
            return None

    def fake_get(url, **_kwargs):
        requested.append(url)
        return FakeResp()

    monkeypatch.setattr(web_search.requests, "get", fake_get)

    assert web_search.fetch_page_content("https://example.com/start") == ""
    assert requested == ["https://example.com/start"]
