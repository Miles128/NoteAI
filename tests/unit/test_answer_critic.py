"""回答阶段在线 critic 局部修复测试。"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

from sidecar.handlers.rag_handler import RagHandler
from sidecar.rag.answer_critic import build_critic_prompt, critic_repair
from sidecar.rag.answer_trace import iter_traces, trace_path

from config import config

CITATIONS = [{"index": 1, "source_type": "vector", "file_path": "Notes/a.md"}]


def _reply(answer: str, *, changed: bool = True, confidence: float = 0.9) -> str:
    return json.dumps({"rewritten_answer": answer, "changed": changed, "confidence": confidence}, ensure_ascii=False)


def test_clean_answer_skips_llm() -> None:
    def boom(_prompt: str) -> str:
        raise AssertionError("must not call LLM when checks pass")

    result = critic_repair("问题", "结论 [1]", CITATIONS, call_fn=boom)
    assert result["applied"] is False
    assert result["reason"] == "clean"
    assert result["answer"] == "结论 [1]"


def test_prompt_contains_violations_and_answer() -> None:
    prompt = build_critic_prompt(
        "什么是 RAG？",
        "结论 [9]",
        CITATIONS,
        [{"code": "citation_out_of_range", "detail": "无 [9]"}],
        context="证据" * 5000,
    )
    assert "什么是 RAG？" in prompt and "结论 [9]" in prompt and "citation_out_of_range" in prompt
    assert "证据已截断" in prompt


def test_repairs_violating_answer() -> None:
    seen: list[str] = []

    def fake(prompt: str) -> str:
        seen.append(prompt)
        return _reply("结论 [1]")

    result = critic_repair("问题", "结论 [9]", CITATIONS, call_fn=fake)
    assert result["applied"] is True
    assert result["answer"] == "结论 [1]"
    assert result["violations_before"][0]["code"] == "citation_out_of_range"
    assert seen and "citation_out_of_range" in seen[0]


def test_rejects_low_confidence_and_no_change() -> None:
    low = critic_repair("问题", "结论 [9]", CITATIONS, call_fn=lambda _p: _reply("结论 [1]", confidence=0.2))
    assert low["applied"] is False and low["reason"] == "low_confidence" and low["answer"] == "结论 [9]"
    noop = critic_repair("问题", "结论 [9]", CITATIONS, call_fn=lambda _p: _reply("结论 [9]", changed=False))
    assert noop["applied"] is False and noop["reason"] == "no_change"


def test_rejects_new_citation() -> None:
    result = critic_repair("问题", "结论 [9]", CITATIONS, call_fn=lambda _p: _reply("结论 [1][5]"))
    assert result["applied"] is False and result["reason"] == "new_citation"


def test_rejects_regression_and_non_improvement() -> None:
    regressed = critic_repair(
        "问题", "结论 [9]", CITATIONS, call_fn=lambda _p: _reply('结论 [1]\nSUGGESTIONS_JSON:["x"]')
    )
    assert regressed["applied"] is False and regressed["reason"] == "regressed"

    cites2 = [{"index": 1}, {"index": 2}]
    not_improved = critic_repair("问题", "只引 [1]。", cites2, call_fn=lambda _p: _reply("只引 [1]。"))
    assert not_improved["applied"] is False and not_improved["reason"] == "not_improved"


def test_timeout_and_errors_keep_original() -> None:
    def slow(_prompt: str) -> str:
        time.sleep(0.2)
        return _reply("结论 [1]")

    timed_out = critic_repair("问题", "结论 [9]", CITATIONS, call_fn=slow, timeout=0.05)
    assert timed_out["applied"] is False and timed_out["reason"] == "timeout" and timed_out["answer"] == "结论 [9]"

    def boom(_prompt: str) -> str:
        raise RuntimeError("api down")

    errored = critic_repair("问题", "结论 [9]", CITATIONS, call_fn=boom)
    assert errored["applied"] is False and errored["reason"].startswith("error:")

    garbage = critic_repair("问题", "结论 [9]", CITATIONS, call_fn=lambda _p: "not json")
    assert garbage["applied"] is False and garbage["reason"] == "no_change"


def _handler(events: list):
    return RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )


def _mock_retrieve(monkeypatch) -> None:
    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_a, **_kw: {
            "results": [
                {
                    "content": "RAG 定义原文",
                    "file_path": "Notes/RAG.md",
                    "file_name": "RAG.md",
                    "source_type": "vector",
                    "score": 0.9,
                }
            ],
            "retrieval_debug": {"degraded": []},
        },
    )


def test_chat_hook_applies_critic_and_records_trace(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", False, raising=False)
    monkeypatch.setattr(config, "answer_eval_critic_enabled", True, raising=False)
    _mock_retrieve(monkeypatch)
    events: list = []
    handler = _handler(events)
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_kw: "结论 [2]。")
    critic_calls: list[str] = []

    def fake_llm_raw(prompt, **_kw):
        critic_calls.append(prompt)
        return _reply("结论。")

    monkeypatch.setattr("utils.llm_utils.call_llm_raw", fake_llm_raw)

    result = handler._answer_with_rag({}, "什么是 RAG？", "")

    assert result["success"] is True
    assert critic_calls, "critic should be triggered for out-of-range citation"
    done = [e["result"] for e in events if e.get("result", {}).get("type") == "rag_chat_done"][0]
    assert done["answer"] == "结论。"
    traces = iter_traces(trace_path(tmp_path))
    assert len(traces) == 1
    assert traces[0]["critic_applied"] is True
    assert traces[0]["answer"] == "结论。"
    assert traces[0]["trace_id"] == done["trace_id"]
    assert "RAG 定义原文" in traces[0]["context"]


def test_chat_hook_critic_disabled_by_default(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_web_search_enabled", False, raising=False)
    monkeypatch.setattr(config, "answer_eval_critic_enabled", False, raising=False)
    _mock_retrieve(monkeypatch)
    events: list = []
    handler = _handler(events)
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_kw: "结论 [2]。")
    monkeypatch.setattr(
        "utils.llm_utils.call_llm_raw",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("critic must not run when disabled")),
    )

    result = handler._answer_with_rag({}, "什么是 RAG？", "")

    assert result["success"] is True
    traces = iter_traces(trace_path(tmp_path))
    assert traces[0]["critic_applied"] is False
    assert traces[0]["answer"] == "结论 [2]。"
