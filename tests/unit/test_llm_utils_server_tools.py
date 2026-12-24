"""DeepSeek 服务端联网工具透传与响应扩展字段收集。"""

from __future__ import annotations

from types import SimpleNamespace

from config import config
from utils import llm_utils
from utils.llm_utils import _ChatClient, call_llm_raw_stream


class _Chunk:
    def __init__(self, content: str):
        self.content = content


def test_chat_client_passes_tools_and_captures_metadata(monkeypatch) -> None:
    captured_kwargs: dict = {}
    annotation = {
        "type": "url_citation",
        "url_citation": {
            "url": "https://example.com/a",
            "title": "Example",
            "start_index": 0,
            "end_index": 3,
        },
    }
    server_tool_calls = [{"index": 0, "calls": [{"type": "deepseek_web_search"}]}]

    class _Completions:
        def create(self, **kwargs):
            captured_kwargs.update(kwargs)
            delta = SimpleNamespace(
                content="hi",
                model_extra={"annotations": [annotation], "server_tool_calls": server_tool_calls},
            )
            return [SimpleNamespace(choices=[SimpleNamespace(delta=delta)])]

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))
    monkeypatch.setattr(llm_utils, "_get_sdk_client", lambda **_kwargs: fake_client)

    tools = [{"type": "deepseek_web_search"}]
    client = _ChatClient(
        api_key="sk-test",
        base_url="https://api.deepseek.com",
        model="deepseek-flash",
        temperature=0.3,
        max_tokens=100,
        extra_body={"thinking": {"type": "disabled"}},
        tools=tools,
    )
    meta: dict = {}
    assert "".join(client.stream("question", meta_sink=meta)) == "hi"

    assert captured_kwargs["tools"] == tools
    assert captured_kwargs["stream"] is True
    assert captured_kwargs["extra_body"] == {"thinking": {"type": "disabled"}}
    assert meta["annotations"] == [annotation]
    assert meta["server_tool_calls"] == server_tool_calls


def test_call_llm_raw_stream_passes_tools_and_returns_meta(monkeypatch) -> None:
    monkeypatch.setattr(config, "ai_enabled", True, raising=False)
    monkeypatch.setattr(config, "api_key", "sk-test-123456", raising=False)
    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com", raising=False)
    monkeypatch.setattr(config, "model_name", "deepseek-flash", raising=False)
    captured: dict = {}

    class _FakeLLM:
        def stream(self, prompt, *, meta_sink=None):
            assert meta_sink is not None
            meta_sink["annotations"] = [{"type": "url_citation", "url_citation": {"url": "https://e.com"}}]
            return iter([_Chunk("a"), _Chunk("b")])

    def fake_create_llm(*args, **kwargs):
        captured["kwargs"] = kwargs
        return _FakeLLM()

    monkeypatch.setattr(llm_utils, "_create_llm", fake_create_llm)

    tools = [{"type": "deepseek_web_search"}]
    meta: dict = {"stale": True}
    result = call_llm_raw_stream("prompt", tools=tools, response_meta=meta)

    assert result == "ab"
    assert captured["kwargs"]["tools"] == tools
    assert "stale" not in meta
    assert meta["annotations"][0]["url_citation"]["url"] == "https://e.com"


def test_stream_metadata_merges_incremental_and_cumulative_annotations(monkeypatch) -> None:
    from sidecar.rag.web_augment import apply_deepseek_web_annotations

    ann_a = {
        "type": "url_citation",
        "url_citation": {"url": "https://example.com/a", "title": "来源A", "start_index": 0, "end_index": 3},
    }
    ann_b = {
        "type": "url_citation",
        "url_citation": {"url": "https://example.com/b", "title": "来源B", "start_index": 4, "end_index": 7},
    }
    ann_c = {
        "type": "url_citation",
        "url_citation": {"url": "https://example.com/c", "title": "来源C", "start_index": 8, "end_index": 11},
    }
    chunks = [
        ("第一句。", [ann_a]),
        ("第二句。", [ann_a, ann_b]),
        ("第三句。", [ann_c]),
    ]

    class _Completions:
        def create(self, **kwargs):
            return [
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content=text, model_extra={"annotations": anns}),
                            finish_reason=None,
                        )
                    ]
                )
                for text, anns in chunks
            ]

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))
    monkeypatch.setattr(llm_utils, "_get_sdk_client", lambda **_kwargs: fake_client)

    client = _ChatClient(
        api_key="sk-test",
        base_url="https://api.deepseek.com",
        model="deepseek-flash",
        temperature=0.3,
        max_tokens=100,
    )
    meta: dict = {}
    text = "".join(client.stream("question", meta_sink=meta))

    assert text == "第一句。第二句。第三句。"
    assert [a["url_citation"]["url"] for a in meta["annotations"]] == [
        "https://example.com/a",
        "https://example.com/b",
        "https://example.com/c",
    ]

    answer, citations = apply_deepseek_web_annotations(text, meta["annotations"], start_index=1)
    assert answer == "第一句[1]。第二句[2]。第三句[3]。"
    assert [c["index"] for c in citations] == [1, 2, 3]
