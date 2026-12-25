"""回答轨迹落盘与对话链路挂载测试。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from sidecar.handlers.rag_handler import RagHandler
from sidecar.rag import answer_trace as trace_mod
from sidecar.rag.answer_eval import check_trace
from sidecar.rag.answer_trace import build_trace, iter_traces, prompt_version, record_answer_trace, trace_path

from config import config


def _handler():
    return RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda _resp: None,
        )
    )


class TestBuildTrace:
    def test_fields_are_compacted(self) -> None:
        trace = build_trace(
            question="问" * 3000,
            answer="答" * 25000,
            raw_answer="原始\nSUGGESTIONS_JSON:[]",
            citations=[
                {"index": 1, "source_type": "vector", "file_path": "Notes/a.md", "internal_blob": "x" * 100},
                "not-a-dict",
            ],
            suggestions=["s1", "s2", "s3", "s4"],
            question_shape="define",
            intent="workspace",
            retrieval_debug={"degraded": ["hyde"], "hyde_query": "q", "huge": "x" * 1000},
            model="deepseek-flash",
            trace_id="fixed-id",
            created_at="2026-12-25T00:00:00+00:00",
            version="abc123",
        )
        assert trace["trace_id"] == "fixed-id"
        assert trace["created_at"] == "2026-12-25T00:00:00+00:00"
        assert trace["prompt_version"] == "abc123"
        assert len(trace["question"]) == trace_mod.MAX_QUESTION_CHARS
        assert len(trace["answer"]) == trace_mod.MAX_ANSWER_CHARS
        assert trace["answer_chars"] == trace_mod.MAX_ANSWER_CHARS
        assert trace["citations"] == [{"index": 1, "source_type": "vector", "file_path": "Notes/a.md"}]
        assert trace["suggestions"] == ["s1", "s2", "s3"]
        assert trace["degraded"] == ["hyde"]
        assert "huge" not in trace["retrieval_debug"]
        assert trace["raw_answer"].startswith("原始")

    def test_prompt_version_is_stable_hex(self) -> None:
        v1 = prompt_version()
        v2 = prompt_version()
        assert v1 == v2 and len(v1) == 12
        int(v1, 16)


class TestRecordTrace:
    def test_roundtrip_and_corrupt_lines_skipped(self, tmp_path) -> None:
        trace = record_answer_trace(
            tmp_path,
            question="什么是 RAG？",
            answer="RAG 是检索增强生成。[1]",
            raw_answer="RAG 是检索增强生成。[1]\nSUGGESTIONS_JSON:[]",
            citations=[{"index": 1, "source_type": "vector", "file_path": "Notes/RAG.md"}],
            suggestions=["追问"],
            question_shape="define",
            intent="workspace",
            retrieval_debug={"degraded": []},
            model="deepseek-flash",
        )
        assert trace is not None
        path = trace_path(tmp_path)
        with path.open("a", encoding="utf-8") as fh:
            fh.write("not json\n")
        loaded = iter_traces(path)
        assert len(loaded) == 1
        assert loaded[0]["question"] == "什么是 RAG？"
        assert loaded[0]["prompt_version"] == prompt_version()
        assert check_trace(loaded[0])["passed"] is True

    def test_empty_workspace_returns_none(self) -> None:
        assert record_answer_trace("", question="q", answer="a") is None

    def test_rotation_keeps_file_bounded(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setattr(trace_mod, "MAX_TRACE_BYTES", 10)
        record_answer_trace(tmp_path, question="q1", answer="a1", trace_id="t1")
        record_answer_trace(tmp_path, question="q2", answer="a2", trace_id="t2")
        path = trace_path(tmp_path)
        assert [t["trace_id"] for t in iter_traces(path)] == ["t2"]
        old = path.with_name(f"{path.name}.old")
        assert old.exists() and [t["trace_id"] for t in iter_traces(old)] == ["t1"]


class TestChatHook:
    def test_answer_with_rag_records_trace(self, monkeypatch, tmp_path) -> None:
        config.workspace_path = str(tmp_path)
        monkeypatch.setattr(config, "rag_web_search_enabled", False, raising=False)
        events: list = []
        handler = RagHandler(
            SimpleNamespace(
                _ctx=SimpleNamespace(config=config, logger=None),
                _send_response=lambda resp: events.append(resp),
            )
        )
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
                "retrieval_debug": {"degraded": ["hyde"]},
            },
        )
        monkeypatch.setattr(
            "utils.llm_utils.call_llm_raw_stream",
            lambda *_a, **_kw: 'RAG 是检索增强生成。[1] 结论。[1]\nSUGGESTIONS_JSON:["追问 [1]"]',
        )

        result = handler._answer_with_rag({}, "什么是 RAG？", "")

        assert result["success"] is True
        traces = iter_traces(trace_path(tmp_path))
        assert len(traces) == 1
        trace = traces[0]
        assert trace["question"] == "什么是 RAG？"
        assert trace["question_shape"] == "define"
        assert trace["intent"] == "workspace"
        assert trace["prompt_version"] == prompt_version()
        assert trace["answer"] == "RAG 是检索增强生成。[1] 结论。[1]"
        assert "SUGGESTIONS_JSON" in trace["raw_answer"]
        assert trace["degraded"] == ["hyde"]
        assert trace["suggestions"] == ["追问 [1]"]
        assert check_trace(trace)["passed"] is True
        done = [e["result"] for e in events if e.get("result", {}).get("type") == "rag_chat_done"][0]
        assert done["answer"] == trace["answer"]

    def test_answer_without_retrieval_records_trace(self, monkeypatch, tmp_path) -> None:
        config.workspace_path = str(tmp_path)
        handler = _handler()
        monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_kw: "直接回答。")
        result = handler._answer_without_retrieval("你好", "")
        assert result["success"] is True
        traces = iter_traces(trace_path(tmp_path))
        assert len(traces) == 1
        assert traces[0]["intent"] == "general"
        assert traces[0]["question_shape"] == "general"
        assert traces[0]["answer"] == "直接回答。"
        assert check_trace(traces[0])["passed"] is True

    def test_finish_chat_without_trace_ctx_does_not_write(self, tmp_path) -> None:
        config.workspace_path = str(tmp_path)
        handler = _handler()
        handler._finish_chat("问题", "回答", citations=[{"file_path": "Notes/a.md", "score": 0.9}])
        assert not trace_path(tmp_path).exists()

    def test_trace_file_is_valid_jsonl(self, tmp_path) -> None:
        record_answer_trace(tmp_path, question="q", answer="a")
        lines = trace_path(tmp_path).read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1 and json.loads(lines[0])["answer"] == "a"

    def test_trace_carries_context_and_critic_flag(self, tmp_path) -> None:
        record_answer_trace(
            tmp_path,
            question="q",
            answer="a",
            context_text="证据" * 10000,
            critic_applied=True,
        )
        trace = iter_traces(trace_path(tmp_path))[0]
        assert len(trace["context"]) == trace_mod.MAX_CONTEXT_CHARS
        assert trace["critic_applied"] is True


class TestFeedbackRpc:
    def test_feedback_and_repair_rpc_roundtrip(self, tmp_path) -> None:
        config.workspace_path = str(tmp_path)
        handler = _handler()
        submit = handler._answer_feedback_submit(
            {"trace_id": "t1", "rating": "down", "tags": ["fabricated"], "suggestion": "编造"}
        )
        assert submit["success"] is True and submit["feedback"]["attribution"] == "answer_stage"
        listed = handler._answer_feedback_list({"trace_id": "t1"})
        assert listed["success"] is True and listed["total"] == 1
        assert handler._answer_feedback_submit({"trace_id": "", "rating": 5})["success"] is False

        dry = handler._answer_repair_propose({"dry_run": True})
        assert dry["success"] is True and dry["dry_run"] is True
        assert handler._answer_repair_list({})["success"] is True
        missing = handler._answer_repair_decide({"proposal_id": "missing", "status": "approved"})
        assert missing["success"] is False


class TestChatStoreTraceId:
    def test_trace_id_roundtrip(self, tmp_path) -> None:
        from sidecar import chat_store

        appended = chat_store.append_message(
            str(tmp_path),
            {
                "conversation_id": "conv-1",
                "role": "assistant",
                "content": "回答 [1]",
                "citations": [{"index": 1, "file_path": "Notes/a.md"}],
                "trace_id": "trace-abc",
            },
        )
        assert appended["success"] is True
        loaded = chat_store.get_conversation(str(tmp_path), {"id": "conv-1"})
        assert loaded["success"] is True
        assert loaded["messages"][-1]["trace_id"] == "trace-abc"

    def test_user_message_ignores_trace_id(self, tmp_path) -> None:
        from sidecar import chat_store

        chat_store.append_message(
            str(tmp_path),
            {"conversation_id": "conv-2", "role": "user", "content": "问", "trace_id": "should-not-store"},
        )
        loaded = chat_store.get_conversation(str(tmp_path), {"id": "conv-2"})
        assert "trace_id" not in loaded["messages"][-1]
