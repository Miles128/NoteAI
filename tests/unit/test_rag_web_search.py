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
        lambda _question, **_kwargs: [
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
        lambda _question, **_kwargs: [
            {"title": "网页补充", "url": "https://example.com/x", "content": "网页正文"},
        ],
    )

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        return "本地结论 [1]，网络补充 [2]。"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "对比一下最新进展", "")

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
        lambda _question, **_kwargs: (_ for _ in ()).throw(AssertionError("web search should be disabled")),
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
        lambda _question, **_kwargs: (_ for _ in ()).throw(
            AssertionError("native web tool should replace client search")
        ),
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
        lambda _q, **_kwargs: (_ for _ in ()).throw(
            AssertionError("client web search must not run when switch is off")
        ),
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
        lambda _q, **_kwargs: (_ for _ in ()).throw(RuntimeError("search backend down")),
    )
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_kw: "本地回答")

    result = handler._answer_with_rag({}, "最新的某个问题", "")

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


def test_cited_sources_ignore_suggestions_sentinel(monkeypatch, tmp_path) -> None:
    """追问建议 JSON 里的 [2] 不应把正文未引用的来源 2 拉进底部来源列表。"""
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    events: list = []
    handler = _handler(events)

    monkeypatch.setattr("sidecar.rag.retriever.retrieve", _empty_retrieval)
    monkeypatch.setattr(
        "sidecar.rag.chat_answer.fetch_web_sources",
        lambda _q, **_kwargs: [
            {"title": "网页一", "url": "https://example.com/1", "content": "内容一"},
            {"title": "网页二", "url": "https://example.com/2", "content": "内容二"},
        ],
    )
    raw_answer = '只有第二句引用了来源[2]。\nSUGGESTIONS_JSON:["来源 [1] 主要讲了什么？"]'
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_kw: raw_answer)

    result = handler._answer_with_rag({}, "问题", "")

    assert result["success"] is True
    done = [e["result"] for e in events if e.get("result", {}).get("type") == "rag_chat_done"][0]
    # G2：正文唯一引用的原候选 [2] 连续重编为 [1]，URL 仍指向原网页二；哨兵里的 [1] 不把来源一拉进卡片
    assert done["answer"] == "只有第二句引用了来源[1]。"
    assert done["suggestions"] == ["来源 主要讲了什么？"]
    assert [c["index"] for c in done["citations"]] == [1]
    assert done["citations"][0]["url"] == "https://example.com/2"


def test_native_web_annotations_pin_web_sentence_alongside_local_citation(monkeypatch, tmp_path) -> None:
    """本地句手写 [1]、网页句由服务端 annotations 精确落在该句末尾 [2]，两类来源各自可点。"""
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com", raising=False)
    monkeypatch.setattr(config, "model_name", "deepseek-flash", raising=False)
    monkeypatch.setattr(config, "api_key", "sk-test-123456", raising=False)
    events: list = []
    handler = _handler(events)
    captured: dict = {}

    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_args, **_kwargs: {
            "results": [
                {
                    "content": "本地结论是甲的详细解释。",
                    "file_path": "Notes/a.md",
                    "file_name": "a.md",
                    "source_type": "vector",
                    "score": 0.8,
                }
            ],
            "retrieval_debug": {},
        },
    )
    raw_answer = "本地结论是甲[1]。外部报道是乙。\nSUGGESTIONS_JSON:[]"

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        meta = kwargs.get("response_meta")
        assert isinstance(meta, dict)
        meta["annotations"] = [
            {
                "type": "url_citation",
                "url_citation": {
                    "url": "https://example.com/b",
                    "title": "外部报道",
                    "start_index": 10,
                    "end_index": 16,
                },
            }
        ]
        return raw_answer

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "本地与外部最新报道分别怎么说？", "")

    assert result["success"] is True
    assert "若本次声明了联网搜索工具" in captured["prompt"]
    assert "【可引用原文】" in captured["prompt"]
    done = [e["result"] for e in events if e.get("result", {}).get("type") == "rag_chat_done"][0]
    assert done["answer"] == "本地结论是甲[1]。外部报道是乙[2]。"
    assert [c["index"] for c in done["citations"]] == [1, 2]
    assert [c["source_type"] for c in done["citations"]] == ["vector", "web"]


def test_rag_chat_prompt_web_rules_and_sentence_citation_contract() -> None:
    from prompts import (
        RAG_CHAT_PROMPT,
        RAG_CHAT_WEB_RULE_CLIENT,
        RAG_CHAT_WEB_RULE_NATIVE,
    )

    common = {
        "context": "[1] a.md\n正文",
        "history": "无历史对话",
        "question": "问题",
        "shape_instructions": "直接回答",
        "profile_section": "",
    }
    client_prompt = RAG_CHAT_PROMPT.format(
        **common,
        web_section="【联网搜索】\n[2] 网页\nhttps://example.com\n内容\n\n",
        web_citation_rule=RAG_CHAT_WEB_RULE_CLIENT,
    )
    native_prompt = RAG_CHAT_PROMPT.format(
        **common,
        web_section="",
        web_citation_rule=RAG_CHAT_WEB_RULE_NATIVE,
    )

    assert "{web_citation_rule}" not in client_prompt
    for prompt in (client_prompt, native_prompt):
        assert "【可引用原文】" in prompt
        assert "通用知识补充" in prompt
        assert "句末" in prompt
        assert "分句" in prompt or "单独成句" in prompt

    assert "【联网搜索】" in RAG_CHAT_WEB_RULE_CLIENT
    assert "【联网搜索】" not in RAG_CHAT_WEB_RULE_NATIVE
    assert "若本次声明了联网搜索工具" in RAG_CHAT_WEB_RULE_NATIVE


def test_selection_web_prompts_use_bracket_citations_not_raw_urls() -> None:
    from prompts import RAG_ASSISTANT_WEB_PROMPT, RAG_ASSISTANT_WEB_TOOL_PROMPT

    client_prompt = RAG_ASSISTANT_WEB_PROMPT.format(
        persona="人设",
        memory_section="",
        web_context="[1] 标题\nhttps://example.com\n正文",
        question="问题",
    )
    native_prompt = RAG_ASSISTANT_WEB_TOOL_PROMPT.format(
        persona="人设",
        memory_section="",
        question="问题",
    )

    assert "标注来源网址" not in client_prompt
    assert "[1]" in client_prompt and "[n]" in client_prompt
    assert "通用知识补充" in client_prompt
    assert "请使用联网搜索工具回答用户问题" in native_prompt
    assert "不要手写 [n]" in native_prompt


def test_web_budget_caps_client_fetch_wait_and_cancels_after_timeout(monkeypatch, tmp_path) -> None:
    import time

    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    monkeypatch.setattr(config, "rag_web_search_timeout_seconds", 1.0, raising=False)
    events: list = []
    handler = _handler(events)
    captured: dict = {}

    def fake_retrieve(*_args, **_kwargs):
        time.sleep(0.2)
        return _empty_retrieval()

    def slow_fetch(_question, **kwargs):
        captured["deadline"] = kwargs.get("deadline")
        captured["cancel_event"] = kwargs.get("cancel_event")
        time.sleep(5.0)
        return []

    monkeypatch.setattr("sidecar.rag.retriever.retrieve", fake_retrieve)
    monkeypatch.setattr("sidecar.rag.chat_answer.fetch_web_sources", slow_fetch)
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_kw: "本地回答")

    t0 = time.monotonic()
    result = handler._answer_with_rag({}, "内部方案风险", "")
    elapsed = time.monotonic() - t0

    assert result["success"] is True
    assert captured["deadline"] is not None
    assert captured["cancel_event"] is not None and captured["cancel_event"].is_set()
    # A2 在本地检索确认需要联网后才发起客户端抓取：等待上限 = 检索 0.2s + 抓取预算 1.0s（旧 12s 逻辑远超此上限）。
    assert elapsed < 1.8, f"client web fetch exceeded budget (elapsed={elapsed:.2f}s)"
    meta = [e for e in events if e.get("result", {}).get("type") == "rag_retrieval"][0]["result"]["data"]
    assert "web_search" in meta["degraded"]


def test_web_budget_fast_search_uses_results_without_degrade(monkeypatch, tmp_path) -> None:
    import time

    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    monkeypatch.setattr(config, "rag_web_search_timeout_seconds", 3.5, raising=False)
    events: list = []
    handler = _handler(events)
    captured: dict = {}
    t0 = time.monotonic()

    monkeypatch.setattr("sidecar.rag.retriever.retrieve", _empty_retrieval)

    def quick_fetch(_question, **kwargs):
        captured["deadline"] = kwargs.get("deadline")
        captured["cancel_event"] = kwargs.get("cancel_event")
        return [{"title": "快讯", "url": "https://example.com/fast", "content": "快讯正文"}]

    monkeypatch.setattr("sidecar.rag.chat_answer.fetch_web_sources", quick_fetch)
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_kw: "回答[1]")

    result = handler._answer_with_rag({}, "最新快讯", "")
    assert result["success"] is True
    assert captured["deadline"] is not None
    assert t0 < captured["deadline"] <= t0 + 4.0
    assert captured["cancel_event"].is_set()
    meta = [e for e in events if e.get("result", {}).get("type") == "rag_retrieval"][0]["result"]["data"]
    assert "web_search" not in meta["degraded"]


def test_web_search_stops_before_new_http_when_budget_exhausted(monkeypatch) -> None:
    import threading
    import time

    from sidecar.rag import web_search

    calls: list[str] = []
    monkeypatch.setattr(
        web_search,
        "bing_search",
        lambda query, **_kw: calls.append(query) or [],
    )

    with pytest.raises(TimeoutError):
        web_search.web_search("q", strict=True, deadline=time.monotonic() - 1, cancel_event=threading.Event())

    assert calls == []


def test_web_search_cancel_event_stops_fallback_chain(monkeypatch) -> None:
    import threading
    import time

    from sidecar.rag import web_search

    cancel_event = threading.Event()
    ddg_calls: list[str] = []

    def failing_bing(_query, **_kw):
        cancel_event.set()
        raise RuntimeError("network reset")

    monkeypatch.setattr(web_search, "bing_search", failing_bing)
    monkeypatch.setattr(web_search, "duckduckgo_search", lambda q, **_kw: ddg_calls.append(q) or [])

    with pytest.raises(TimeoutError):
        web_search.web_search("q", strict=True, deadline=time.monotonic() + 5, cancel_event=cancel_event)

    assert ddg_calls == []


def test_search_and_fetch_clamps_socket_timeout_to_deadline(monkeypatch) -> None:
    import socket
    import threading
    import time

    import requests as real_requests
    from sidecar.rag import web_search

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda _host, port, *_a, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 443))],
    )
    monkeypatch.setattr(web_search, "_is_safe_url", lambda _url: True)

    timeouts: list[float] = []

    class _Resp:
        status_code = 200
        headers = {"Content-Type": "text/html"}
        apparent_encoding = "utf-8"
        encoding = "utf-8"
        url = "https://example.com/post"

        def __init__(self, text: str):
            self.text = text

        def raise_for_status(self) -> None:
            return None

    def fake_get(url, **kwargs):
        timeouts.append(float(kwargs["timeout"]))
        if "bing.com" in url:
            return _Resp(
                '<li class="b_algo"><h2><a href="https://example.com/post">标题</a></h2>'
                '<div class="b_caption"><p>摘要内容</p></div></li>'
            )
        return _Resp("<html><head><title>标题</title></head><body><article><p>正文内容</p></article></body></html>")

    monkeypatch.setattr(real_requests, "get", fake_get)
    deadline = time.monotonic() + 2.0

    rows = web_search.search_and_fetch(
        "测试查询", max_pages=1, strict=True, deadline=deadline, cancel_event=threading.Event()
    )

    assert rows and rows[0]["title"] == "标题"
    assert len(timeouts) >= 2
    assert all(0 < t <= 2.0 for t in timeouts), f"timeouts not clamped to deadline: {timeouts}"


def test_answer_with_rag_real_engine_failures_record_single_degrade(monkeypatch, tmp_path) -> None:
    import socket

    import requests as real_requests
    from sidecar.rag import degrade_stats, web_search

    degrade_stats.reset()
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda _host, port, *_a, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 443))],
    )
    monkeypatch.setattr(web_search, "_is_safe_url", lambda _url: True)
    monkeypatch.setattr(
        real_requests,
        "get",
        lambda *_a, **_kw: (_ for _ in ()).throw(real_requests.ConnectionError("engine unreachable")),
    )

    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    monkeypatch.setattr(config, "rag_web_search_timeout_seconds", 3.5, raising=False)
    events: list = []
    handler = _handler(events)

    monkeypatch.setattr("sidecar.rag.retriever.retrieve", _empty_retrieval)
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_kw: "本地兜底回答")

    result = handler._answer_with_rag({}, "查一个最新话题", "")

    assert result["success"] is True
    meta = [e for e in events if e.get("result", {}).get("type") == "rag_retrieval"][0]["result"]["data"]
    assert "web_search" in meta["degraded"]
    assert degrade_stats.snapshot()["web_search"]["count"] == 1
    degrade_stats.reset()


@pytest.mark.parametrize("model_name", ["deepseek-flash", "deepseek-chat"])
def test_deepseek_aliases_use_native_web_tool_not_scraping(monkeypatch, tmp_path, model_name: str) -> None:
    """deepseek-chat 等官方别名实测支持原生工具，不应再回退客户端 Bing/DDG/Baidu 爬虫。"""
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com", raising=False)
    monkeypatch.setattr(config, "model_name", model_name, raising=False)
    monkeypatch.setattr(config, "api_key", "sk-test-123456", raising=False)
    events: list = []
    handler = _handler(events)
    captured: dict = {}

    monkeypatch.setattr("sidecar.rag.retriever.retrieve", _empty_retrieval)
    monkeypatch.setattr(
        "sidecar.rag.chat_answer.fetch_web_sources",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("should not scrape when native tool available")),
    )

    def fake_stream(prompt, **kwargs):
        captured["tools"] = kwargs.get("tools")
        return "回答正文"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "最新进展", "")

    assert result["success"] is True
    assert captured["tools"] == [{"type": "deepseek_web_search"}]


def test_should_supplement_web_trigger_matrix() -> None:
    strong_local = [{"content": "本地充分原文", "file_path": "Notes/a.md", "source_type": "vector", "score": 0.88}]

    # 寒暄词即使库内无结果也不联网
    assert web_augment.should_supplement_web("你好！", [], question_shape="default") is False

    # 强时效/外部信息信号优先于本地高命中
    assert web_augment.should_supplement_web("最新混合检索进展", strong_local, question_shape="default") is True
    assert web_augment.should_supplement_web("今天美元汇率多少", strong_local, question_shape="default") is True
    assert (
        web_augment.should_supplement_web("What is the latest ONNX release?", strong_local, question_shape="default")
        is True
    )
    # 英文词边界：newsletter 里的 news 不应触发时效
    assert web_augment.should_supplement_web("newsletter 排版技巧", strong_local, question_shape="default") is False

    # 缺口题型即使有高分原文也触发
    assert web_augment.should_supplement_web("该读哪篇", strong_local, question_shape="gap") is True

    # 本地命中良好且无时效词：不联网
    assert (
        web_augment.should_supplement_web(
            "什么是混合检索", strong_local, question_shape="define", weak_score_threshold=0.33
        )
        is False
    )

    # 本地弱命中（低于阈值）触发；阈值参数可调
    weak_local = [{"content": "弱相关原文", "file_path": "Notes/w.md", "source_type": "vector", "score": 0.2}]
    assert (
        web_augment.should_supplement_web("混合检索", weak_local, question_shape="define", weak_score_threshold=0.33)
        is True
    )
    assert (
        web_augment.should_supplement_web("混合检索", weak_local, question_shape="define", weak_score_threshold=0.1)
        is False
    )

    # 只有综述/图谱背景/backlink 不算可引用原文 → 视为无本地原文证据
    survey_only = [{"content": "综述概述", "file_path": "wiki/x_综述.md", "source_type": "survey", "score": 0.99}]
    graph_only = [{"content": "图谱背景", "file_path": "Notes/g.md", "source_type": "lightrag_graph", "score": 0.99}]
    no_path = [{"content": "无路径块", "file_path": "", "source_type": "vector", "score": 0.99}]
    assert web_augment.should_supplement_web("混合检索", survey_only, question_shape="define") is True
    assert web_augment.should_supplement_web("混合检索", graph_only, question_shape="define") is True
    assert web_augment.should_supplement_web("混合检索", no_path, question_shape="define") is True


def test_a2_strong_local_match_sends_zero_web_requests(monkeypatch, tmp_path) -> None:
    import requests as real_requests

    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    events: list = []
    handler = _handler(events)
    captured: dict = {}

    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_a, **_kw: {
            "results": [
                {
                    "content": "本地充分证据",
                    "file_path": "Notes/a.md",
                    "file_name": "a.md",
                    "source_type": "vector",
                    "score": 0.9,
                }
            ],
            "retrieval_debug": {},
        },
    )
    monkeypatch.setattr(
        "sidecar.rag.chat_answer.fetch_web_sources",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("client fetch must not run on strong local hit")),
    )
    monkeypatch.setattr(
        real_requests,
        "get",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("zero outbound HTTP allowed on strong local hit")),
    )

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        captured["tools"] = kwargs.get("tools")
        return "本地结论[1]。"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "混合检索怎么工作", "")

    assert result["success"] is True
    assert captured["tools"] is None
    assert "【联网搜索】\n" not in captured["prompt"]
    meta = [e for e in events if e.get("result", {}).get("type") == "rag_retrieval"][0]["result"]["data"]
    assert "web_search" not in meta["degraded"]
    done = [e["result"] for e in events if e.get("result", {}).get("type") == "rag_chat_done"][0]
    assert done["answer"] == "本地结论[1]。"
    assert [c["file_path"] for c in done["citations"]] == ["Notes/a.md"]


def test_a2_strong_local_skips_deepseek_native_tool_declaration(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com", raising=False)
    monkeypatch.setattr(config, "model_name", "deepseek-flash", raising=False)
    monkeypatch.setattr(config, "api_key", "sk-test-123456", raising=False)
    events: list = []
    handler = _handler(events)
    captured: dict = {}

    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_a, **_kw: {
            "results": [
                {
                    "content": "本地定义原文",
                    "file_path": "Notes/def.md",
                    "file_name": "def.md",
                    "source_type": "vector",
                    "score": 0.9,
                }
            ],
            "retrieval_debug": {},
        },
    )

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        captured["tools"] = kwargs.get("tools")
        return "定义如下[1]。"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "什么是混合检索？", "")

    assert result["success"] is True
    assert captured["tools"] is None
    assert "若本次声明了联网搜索工具" not in captured["prompt"]


def test_a2_freshness_and_gap_questions_still_trigger_web(monkeypatch, tmp_path) -> None:
    strong_retrieval = {
        "results": [
            {
                "content": "本地原文",
                "file_path": "Notes/a.md",
                "file_name": "a.md",
                "source_type": "vector",
                "score": 0.95,
            }
        ],
        "retrieval_debug": {},
    }
    for question in ("最新的行业政策变化", "当前方向还缺什么"):
        config.workspace_path = str(tmp_path)
        monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
        events: list = []
        handler = _handler(events)
        captured: dict = {}

        monkeypatch.setattr("sidecar.rag.retriever.retrieve", lambda *_a, **_kw: strong_retrieval)
        monkeypatch.setattr(
            "sidecar.rag.chat_answer.fetch_web_sources",
            lambda _q, **_kw: [{"title": "外部网页", "url": "https://example.com/w", "content": "外部正文"}],
        )

        def fake_stream(prompt, _cap=captured, **_kwargs):
            _cap["prompt"] = prompt
            return "库内观点[1]；外部补充[2]。"

        monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

        result = handler._answer_with_rag({}, question, "")
        assert result["success"] is True, question
        assert "【联网搜索】" in captured["prompt"], question


def test_answer_with_rag_renumbers_cited_subset_continuously(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", False, raising=False)
    events: list = []
    handler = _handler(events)

    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_a, **_kw: {
            "results": [
                {
                    "content": "甲原文",
                    "file_path": "Notes/a.md",
                    "file_name": "a.md",
                    "source_type": "vector",
                    "score": 0.9,
                },
                {
                    "content": "乙原文",
                    "file_path": "Notes/b.md",
                    "file_name": "b.md",
                    "source_type": "vector",
                    "score": 0.85,
                },
                {
                    "content": "丙原文",
                    "file_path": "Notes/c.md",
                    "file_name": "c.md",
                    "source_type": "vector",
                    "score": 0.8,
                },
            ],
            "retrieval_debug": {},
        },
    )
    monkeypatch.setattr(
        "utils.llm_utils.call_llm_raw_stream",
        lambda *_a, **_kw: "引用第三篇[3]和第一篇[1]，第二篇不提。\nSUGGESTIONS_JSON:[]",
    )

    result = handler._answer_with_rag({}, "问题", "")
    assert result["success"] is True
    done = [e["result"] for e in events if e.get("result", {}).get("type") == "rag_chat_done"][0]
    assert done["answer"] == "引用第三篇[1]和第一篇[2]，第二篇不提。"
    assert [c["index"] for c in done["citations"]] == [1, 2]
    assert [c["file_path"] for c in done["citations"]] == ["Notes/c.md", "Notes/a.md"]
    assert done["citation_quality"]["source_count"] == 2


def test_native_web_and_skipped_local_indexes_renumber_together(monkeypatch, tmp_path) -> None:
    """模型本地只写了 [2]，网页原生标注插入为候选 [3]：正文按首现顺序统一重编为本地 [1]、网页 [2]。"""
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", True, raising=False)
    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com", raising=False)
    monkeypatch.setattr(config, "model_name", "deepseek-flash", raising=False)
    monkeypatch.setattr(config, "api_key", "sk-test-123456", raising=False)
    events: list = []
    handler = _handler(events)

    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_a, **_kw: {
            "results": [
                {
                    "content": "甲",
                    "file_path": "Notes/a.md",
                    "file_name": "a.md",
                    "source_type": "vector",
                    "score": 0.9,
                },
                {
                    "content": "乙",
                    "file_path": "Notes/b.md",
                    "file_name": "b.md",
                    "source_type": "vector",
                    "score": 0.85,
                },
            ],
            "retrieval_debug": {},
        },
    )
    raw_answer = "本地补充句[2]。外部首句。\nSUGGESTIONS_JSON:[]"

    def fake_stream(prompt, **kwargs):
        meta = kwargs.get("response_meta")
        assert isinstance(meta, dict)
        meta["annotations"] = [
            {
                "type": "url_citation",
                "url_citation": {
                    "url": "https://example.com/native",
                    "title": "原生网页",
                    "start_index": 9,
                    "end_index": 13,
                },
            }
        ]
        return raw_answer

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "最新补充与本地结论", "")
    assert result["success"] is True
    done = [e["result"] for e in events if e.get("result", {}).get("type") == "rag_chat_done"][0]
    assert done["answer"] == "本地补充句[1]。外部首句[2]。"
    assert [c["index"] for c in done["citations"]] == [1, 2]
    assert done["citations"][0]["file_path"] == "Notes/b.md"
    assert done["citations"][1]["url"] == "https://example.com/native"
