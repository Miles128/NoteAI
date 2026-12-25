from types import SimpleNamespace

import pytest
from sidecar.handlers.rag_handler import RagHandler

from config import config


def _handler(events: list) -> RagHandler:
    config.workspace_path = "/tmp/workspace"
    return RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda event: events.append(event),
        )
    )


def test_selection_lookup_streams_quick_answer_then_rag(monkeypatch) -> None:
    events = []
    handler = _handler(events)

    monkeypatch.setattr(
        "utils.llm_utils.call_llm_raw_stream",
        lambda _prompt, **kwargs: (kwargs["chunk_callback"]("快速解释"), "快速解释")[1],
    )
    monkeypatch.setattr(
        handler,
        "_answer_with_rag",
        lambda _params, question, _history, **_kwargs: {"success": True, "question": question},
    )

    result = handler._answer_selection_lookup(
        {"selection_route": "rag", "current_file": "Notes/a.md"},
        "测试术语",
    )

    assert result["success"] is True
    chunks = [event["result"]["token"] for event in events]
    assert chunks == ["快速解释", "\n\n---\n\n### 知识库补充\n\n"]


def test_selection_lookup_routes_web_after_quick_answer(monkeypatch) -> None:
    events = []
    handler = _handler(events)

    monkeypatch.setattr(
        "utils.llm_utils.call_llm_raw_stream",
        lambda _prompt, **kwargs: (kwargs["chunk_callback"]("快速解释"), "快速解释")[1],
    )
    monkeypatch.setattr(
        handler,
        "_answer_without_retrieval",
        lambda _question, _history, *, intent, answer_prefix="": {"success": intent == "web"},
    )

    result = handler._answer_selection_lookup({"selection_route": "web"}, "最新消息")

    assert result["success"] is True
    assert events[-1]["result"]["token"] == "\n\n---\n\n### 联网补充\n\n"


def test_normal_chat_defaults_to_workspace_rag(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    events = []
    handler = _handler(events)
    calls = []

    monkeypatch.setattr("utils.llm_utils.check_api_config", lambda: (True, ""))
    monkeypatch.setattr(
        handler,
        "_answer_with_rag",
        lambda _params, question, _history, **_kwargs: calls.append(question) or {"success": True},
    )
    monkeypatch.setattr(
        handler,
        "_answer_without_retrieval",
        lambda *_args, **_kwargs: pytest.fail("normal chat should not bypass RAG"),
    )

    result = handler._do_rag_chat_inner({"question": "你好"})

    assert result["success"] is True
    assert calls == ["你好"]


def test_selection_lookup_done_event_keeps_quick_answer_and_evidence(monkeypatch) -> None:
    events = []
    handler = _handler(events)
    answers = iter(["快速解释全文", "证据补充结论 [1]"])

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda _prompt, **kw: _stream_answer(next(answers), kw))
    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_args, **_kw: {
            "results": [
                {
                    "id": "c1",
                    "file_path": "Notes/a.md",
                    "file_name": "a.md",
                    "source_label": "a",
                    "content": "原文内容",
                    "source_type": "vector",
                    "score": 0.9,
                }
            ],
            "retrieval_debug": {},
        },
    )

    result = handler._answer_selection_lookup(
        {"selection_lookup": True, "selection_route": "rag", "current_file": "Notes/a.md"},
        "测试术语",
    )

    assert result["success"] is True
    done = [e["result"] for e in events if e.get("result", {}).get("type") == "rag_chat_done"]
    assert len(done) == 1
    assert done[0]["answer"] == "快速解释全文\n\n---\n\n### 知识库补充\n\n证据补充结论 [1]"
    assert result["answer"] == done[0]["answer"]


def test_selection_lookup_web_done_event_keeps_quick_answer(monkeypatch) -> None:
    events = []
    handler = _handler(events)
    answers = iter(["网页术语解释", "联网检索结论 [1]"])

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda _prompt, **kw: _stream_answer(next(answers), kw))
    monkeypatch.setattr(
        "sidecar.rag.web_search.search_and_fetch",
        lambda *_args, **_kw: [{"title": "示例网页", "url": "https://example.com/a", "content": "网页正文"}],
    )
    monkeypatch.setattr("sidecar.rag.rag_config.deepseek_web_search_available", lambda: False)

    result = handler._answer_selection_lookup({"selection_route": "web"}, "测试术语")

    assert result["success"] is True
    done = [e["result"] for e in events if e.get("result", {}).get("type") == "rag_chat_done"]
    assert len(done) == 1
    assert done[0]["answer"] == "网页术语解释\n\n---\n\n### 联网补充\n\n联网检索结论 [1]"


def _stream_answer(text: str, kwargs: dict) -> str:
    cb = kwargs.get("chunk_callback")
    if cb:
        cb(text)
    return text
