"""问答联网搜索补充：默认开关、证据注入、Web 引用与降级。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sidecar.handlers.rag_handler import RagHandler
from sidecar.rag import web_augment

from config import config


@pytest.fixture(autouse=True)
def _client_web_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """默认把测试指向非 DeepSeek provider，走客户端检索回退分支。"""
    monkeypatch.setattr(config, "api_base", "https://api.openai.com/v1", raising=False)
    monkeypatch.setattr(config, "model_name", "gpt-4o", raising=False)
    monkeypatch.setattr(config, "api_key", "sk-test-123456", raising=False)


def _handler(events: list) -> RagHandler:
    return RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )


def _empty_retrieval(*_args, **_kwargs):
    return {"results": [], "retrieval_debug": {}}


def test_should_search_web_skips_trivial_messages() -> None:
    assert web_augment.should_search_web("你好！") is False
    assert web_augment.should_search_web("thanks.") is False
    assert web_augment.should_search_web("DeepSeek 最新模型是什么？") is True


def test_fetch_web_sources_filters_and_truncates(monkeypatch) -> None:
    long_content = "x" * (web_augment.MAX_WEB_CONTENT_CHARS + 100)
    monkeypatch.setattr(
        web_augment,
        "search_and_fetch",
        lambda _query, max_pages=2, strict=False: [
            {"url": "", "title": "无链接", "content": "跳过"},
            {"url": "https://example.com/a", "title": "A", "content": long_content},
            {"url": "https://example.com/a", "title": "A 重复", "content": "重复"},
            {"url": "https://example.com/b", "title": "B", "content": "内容 B"},
            {"url": "https://example.com/c", "title": "C", "content": "超出上限"},
        ],
    )

    results = web_augment.fetch_web_sources("最新进展")

    assert [r["url"] for r in results] == ["https://example.com/a", "https://example.com/b"]
    assert len(results[0]["content"]) == web_augment.MAX_WEB_CONTENT_CHARS


def test_build_web_evidence_assigns_continuous_citation_indexes() -> None:
    body, citations = web_augment.build_web_evidence(
        [
            {"title": "Example", "url": "https://www.example.com/post", "content": "正文"},
            {"title": "", "url": "https://news.test.org/item", "content": "快讯"},
        ],
        start_index=3,
    )

    assert "[3] Example" in body
    assert "[4] news.test.org" in body
    assert [c["index"] for c in citations] == [3, 4]
    assert [c["source_type"] for c in citations] == ["web", "web"]
    assert citations[0]["topic"] == "example.com"
    assert citations[0]["url"] == "https://www.example.com/post"


def test_answer_with_rag_injects_web_evidence_and_citations(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    events: list = []
    handler = _handler(events)
    captured: dict = {}

    monkeypatch.setattr("sidecar.rag.retriever.retrieve", _empty_retrieval)
    monkeypatch.setattr(
        "sidecar.rag.chat_answer.fetch_web_sources",
        lambda _question: [
            {
                "title": "最新发布",
                "url": "https://example.com/news",
                "content": "今天发布了新模型。",
                "snippet": "",
            }
        ],
    )

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        return "今天发布了新模型。[1]"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "最新消息是什么？", "")

    assert result["success"] is True
    assert "【联网搜索】" in captured["prompt"]
    assert "[1] 最新发布" in captured["prompt"]
    assert "https://example.com/news" in captured["prompt"]
    assert "【可引用原文】\n" not in captured["prompt"]

    done = events[-1]["result"]
    assert done["type"] == "rag_chat_done"
    assert done["citations"] == [
        {
            "index": 1,
            "file_path": "",
            "file_name": "最新发布",
            "source_label": "最新发布",
            "section_title": "",
            "topic": "example.com",
            "source_type": "web",
            "url": "https://example.com/news",
        }
    ]
    assert done["citation_quality"]["level"] == "web"
    assert done["citation_quality"]["source_count"] == 1


def test_answer_with_rag_numbers_web_after_local_evidence(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    events: list = []
    handler = _handler(events)
    captured: dict = {}

    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_args, **_kwargs: {
            "results": [
                {
                    "content": "本地原文",
                    "file_path": "Notes/a.md",
                    "file_name": "a.md",
                    "source_type": "vector",
                    "score": 0.8,
                }
            ],
            "retrieval_debug": {},
        },
    )
    monkeypatch.setattr(
        "sidecar.rag.chat_answer.fetch_web_sources",
        lambda _question: [
            {"title": "网页补充", "url": "https://example.com/x", "content": "网页正文"},
        ],
    )

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        return "本地结论 [1]，网络补充 [2]。"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "对比一下", "")

    assert result["success"] is True
    assert "[1] a.md" in captured["prompt"]
    assert "[2] 网页补充" in captured["prompt"]
    done = events[-1]["result"]
    assert [c["index"] for c in done["citations"]] == [1, 2]
    assert [c["source_type"] for c in done["citations"]] == ["vector", "web"]
    assert done["citation_quality"]["level"] == "focused"
    assert done["citation_quality"]["source_count"] == 2


def test_web_search_disabled_keeps_local_only(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", False, raising=False)
    events: list = []
    handler = _handler(events)
    captured: dict = {}

    monkeypatch.setattr("sidecar.rag.retriever.retrieve", _empty_retrieval)
    monkeypatch.setattr(
        "sidecar.rag.chat_answer.fetch_web_sources",
        lambda _question: (_ for _ in ()).throw(AssertionError("web search should be disabled")),
    )

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        return "知识库中没有找到与该问题直接相关的资料。"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "完全不存在的话题", "")

    assert result["success"] is True
    assert "【联网搜索】" not in captured["prompt"]
    assert "检索不到" in captured["prompt"]


def test_apply_deepseek_web_annotations_converts_ranges_to_markers() -> None:
    text = "甲结论。乙结论。"
    annotations = [
        {
            "type": "url_citation",
            "url_citation": {
                "url": "https://www.example.com/a",
                "title": "来源 A",
                "start_index": 0,
                "end_index": 3,
            },
        },
        {
            "type": "url_citation",
            "url_citation": {
                "url": "https://news.test.org/b",
                "title": "来源 B",
                "start_index": 4,
                "end_index": 7,
            },
        },
        # 同一 URL 重复标注复用同一编号
        {
            "type": "url_citation",
            "url_citation": {
                "url": "https://www.example.com/a",
                "title": "来源 A",
                "start_index": 0,
                "end_index": 3,
            },
        },
    ]

    transformed, citations = web_augment.apply_deepseek_web_annotations(text, annotations, start_index=3)

    assert transformed == "甲结论[3]。乙结论[4]。"
    assert [c["index"] for c in citations] == [3, 4]
    assert [c["source_type"] for c in citations] == ["web", "web"]
    assert citations[0]["topic"] == "example.com"
    assert citations[1]["topic"] == "news.test.org"


def test_answer_with_rag_uses_deepseek_native_web_tool(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com", raising=False)
    monkeypatch.setattr(config, "model_name", "deepseek-flash", raising=False)
    monkeypatch.setattr(config, "api_key", "sk-test-123456", raising=False)
    events: list = []
    handler = _handler(events)
    captured: dict = {}

    monkeypatch.setattr("sidecar.rag.retriever.retrieve", _empty_retrieval)
    monkeypatch.setattr(
        "sidecar.rag.chat_answer.fetch_web_sources",
        lambda _question: (_ for _ in ()).throw(AssertionError("native web tool should replace client search")),
    )

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        captured["tools"] = kwargs.get("tools")
        meta = kwargs.get("response_meta")
        assert isinstance(meta, dict)
        meta["annotations"] = [
            {
                "type": "url_citation",
                "url_citation": {
                    "url": "https://example.com/news",
                    "title": "最新发布",
                    "start_index": 0,
                    "end_index": 4,
                },
            }
        ]
        return "今天发布。"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "最新消息是什么？", "")

    assert result["success"] is True
    assert captured["tools"] == [{"type": "deepseek_web_search"}]
    assert "若本次声明了联网搜索工具" in captured["prompt"]
    assert "（知识库中未检索到直接相关的原文）" in captured["prompt"]

    meta_events = [
        e for e in events if e.get("result", {}).get("type") == "rag_retrieval" and e["result"].get("subtype") == "meta"
    ]
    assert meta_events[0]["result"]["data"]["retrieval_debug"]["web_search_mode"] == "deepseek_native"

    done = events[-1]["result"]
    assert done["type"] == "rag_chat_done"
    assert done["answer"] == "今天发布[1]。"
    assert done["citations"][0]["source_type"] == "web"
    assert done["citations"][0]["url"] == "https://example.com/news"
    assert done["citation_quality"]["level"] == "web"


def test_selection_web_route_uses_deepseek_native_tool(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com", raising=False)
    monkeypatch.setattr(config, "model_name", "deepseek-flash", raising=False)
    monkeypatch.setattr(config, "api_key", "sk-test-123456", raising=False)
    events: list = []
    handler = _handler(events)
    captured: dict = {}

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        captured["tools"] = kwargs.get("tools")
        meta = kwargs.get("response_meta")
        assert isinstance(meta, dict)
        meta["annotations"] = [
            {
                "type": "url_citation",
                "url_citation": {
                    "url": "https://example.com/doc",
                    "title": "文档",
                    "start_index": 0,
                    "end_index": 2,
                },
            }
        ]
        return "答案正文"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_without_retrieval("选中术语", "", intent="web")

    assert result["success"] is True
    assert captured["tools"] == [{"type": "deepseek_web_search"}]
    assert "请使用联网搜索工具回答用户问题" in captured["prompt"]
    done = events[-1]["result"]
    assert done["answer"] == "答案[1]正文"
    assert done["citations"][0]["url"] == "https://example.com/doc"


def test_web_search_switch_off_blocks_deepseek_native_tool(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", False, raising=False)
    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com", raising=False)
    monkeypatch.setattr(config, "model_name", "deepseek-flash", raising=False)
    monkeypatch.setattr(config, "api_key", "sk-test-123456", raising=False)
    events: list = []
    handler = _handler(events)
    captured: dict = {}

    monkeypatch.setattr("sidecar.rag.retriever.retrieve", _empty_retrieval)
    monkeypatch.setattr(
        "sidecar.rag.chat_answer.fetch_web_sources",
        lambda _q: (_ for _ in ()).throw(AssertionError("client web search must not run when switch is off")),
    )

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        captured["tools"] = kwargs.get("tools")
        return "本地回答"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "内部项目方案有什么风险？", "")

    assert result["success"] is True
    assert captured["tools"] is None
    assert "【联网搜索】" not in captured["prompt"]


def test_selection_rag_route_does_not_auto_search_web(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    events: list = []
    handler = _handler(events)
    called = []

    monkeypatch.setattr("sidecar.rag.retriever.retrieve", _empty_retrieval)
    monkeypatch.setattr(
        "sidecar.rag.chat_answer.fetch_web_sources",
        lambda question: called.append(question) or [],
    )
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *a, **k: "回答")

    result = handler._answer_with_rag({"selection_lookup": True}, "选中术语", "")

    assert result["success"] is True
    assert called == []


def test_fetch_web_sources_raises_when_all_engines_fail(monkeypatch) -> None:
    from sidecar.rag import web_search

    for name in ("bing_search", "duckduckgo_search", "baidu_search"):
        monkeypatch.setattr(web_search, name, lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("net down")))

    with pytest.raises(RuntimeError, match="net down"):
        web_augment.fetch_web_sources("最新进展")


def test_answer_with_rag_marks_web_degraded_in_retrieval_debug(monkeypatch, tmp_path) -> None:
    from sidecar.rag import degrade_stats

    degrade_stats.reset()
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    events: list = []
    handler = _handler(events)

    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_args, **_kwargs: {
            "results": [{"content": "本地", "file_path": "Notes/a.md", "file_name": "a.md", "score": 0.8}],
            "retrieval_debug": {},
        },
    )
    monkeypatch.setattr(
        "sidecar.rag.chat_answer.fetch_web_sources",
        lambda _q: (_ for _ in ()).throw(RuntimeError("search backend down")),
    )
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_kw: "本地回答")

    result = handler._answer_with_rag({}, "某个问题", "")

    assert result["success"] is True
    meta = [e for e in events if e.get("result", {}).get("type") == "rag_retrieval"][0]["result"]["data"]
    assert "web_search" in meta["degraded"]
    assert "web_search" in meta["retrieval_debug"]["degraded"]
    assert degrade_stats.snapshot()["web_search"]["count"] == 1
    degrade_stats.reset()


def test_selection_web_client_search_filters_uncited_citations(monkeypatch) -> None:
    monkeypatch.setattr("sidecar.rag.rag_config.deepseek_web_search_available", lambda: False)
    monkeypatch.setattr(
        "sidecar.rag.web_search.search_and_fetch",
        lambda *_a, **_kw: [
            {"title": "网页一", "url": "https://example.com/1", "content": "内容一"},
            {"title": "网页二", "url": "https://example.com/2", "content": "内容二"},
        ],
    )
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_kw: "只引用第一篇 [1]。")
    events: list = []
    handler = _handler(events)

    result = handler._answer_without_retrieval("选中术语", "", intent="web")

    assert result["success"] is True
    done = [e["result"] for e in events if e.get("result", {}).get("type") == "rag_chat_done"][0]
    assert len(done["citations"]) == 1
    assert done["citations"][0]["index"] == 1
