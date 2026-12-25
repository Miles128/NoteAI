"""单元测试：rag_handler 的 P4/P9 增强（哨兵剥离、主题锚定、模板追问、流式攒批）。"""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sidecar.handlers.rag_handler import RagHandler

from config import config

# ---------------------------------------------------------------------------
# _strip_suggestions_sentinel：SUGGESTIONS_JSON 哨兵剥离
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "expected_body", "expected_suggestions"),
    [
        (
            '这是回答正文。\nSUGGESTIONS_JSON:["再讲讲细节", "有例子吗"]',
            "这是回答正文。",
            ["再讲讲细节", "有例子吗"],
        ),
        ("正文\nSUGGESTIONS_JSON:[]", "正文", []),
        ("只有正文", "只有正文", []),
        ("正文\nSUGGESTIONS_JSON:[not json]", "正文", []),
        ('正文\nSUGGESTIONS_JSON:["a","b","c","d"]', "正文", ["a", "b", "c"]),
        (
            '正文\nSUGGESTIONS_JSON:["来源 [1] 讲了什么？","对比 [A] 与 [B]"]',
            "正文",
            ["来源 [1] 讲了什么？", "对比 [A] 与 [B]"],
        ),
    ],
)
def test_strip_suggestions_sentinel(answer: str, expected_body: str, expected_suggestions: list[str]) -> None:
    body, suggestions = RagHandler._strip_suggestions_sentinel(answer)
    assert body.strip() == expected_body
    assert "SUGGESTIONS_JSON" not in body
    assert suggestions == expected_suggestions


# ---------------------------------------------------------------------------
# _session_topic_anchors：会话内主题锚定（仅会话内存活，不持久化）
# ---------------------------------------------------------------------------


def _mk_history(n_pairs: int) -> list:
    history = []
    for i in range(n_pairs):
        history.append({"role": "user", "content": f"第{i}轮：请讲讲机器学习中的梯度下降问题"})
        history.append({"role": "assistant", "content": f"第{i}轮：梯度下降是一种优化算法"})
    return history


def test_anchors_empty_when_history_short():
    assert RagHandler._session_topic_anchors(None) == []
    assert RagHandler._session_topic_anchors([]) == []
    assert RagHandler._session_topic_anchors(_mk_history(3)) == []  # 6 条及以下不触发


def test_anchors_extracts_terms_from_older_turns():
    history = _mk_history(5)  # 10 条 > 6
    with patch("sidecar.rag.chat_support._jieba_analyse_available", return_value=True):
        anchors = RagHandler._session_topic_anchors(history)
    assert isinstance(anchors, list)
    assert anchors  # jieba 应能从压缩前文中提取出词
    assert len(anchors) <= 5


def test_anchors_skips_invalid_entries():
    history = ["bad", {"no_role": True}] + _mk_history(4)
    with patch("sidecar.rag.chat_support._jieba_analyse_available", return_value=True):
        anchors = RagHandler._session_topic_anchors(history)
    assert isinstance(anchors, list)


def test_anchors_empty_without_jieba():
    with patch("sidecar.rag.chat_support._jieba_analyse_available", return_value=False):
        assert RagHandler._session_topic_anchors(_mk_history(5)) == []


def test_answer_with_rag_pipeline_injects_anchors(tmp_path, monkeypatch):
    """集成：前端上送的 12 条 history 经 _answer_with_rag 完整路径，
    锚点词应注入检索 query 并回传 retrieval_debug.anchor_terms（P4 链路打通）。"""
    monkeypatch.setattr(config, "workspace_path", str(tmp_path))
    events: list = []
    handler = RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )

    history = []
    for _ in range(6):
        history.append({"role": "user", "content": "请讲讲量子计算中超导量子比特的退相干问题"})
        history.append({"role": "assistant", "content": "超导量子比特的退相干主要来自环境噪声与门操作误差。"})
    assert len(history) == 12

    anchors = RagHandler._session_topic_anchors(history)
    assert anchors  # jieba 应能从早轮历史提取出锚点词

    captured: dict = {}

    def fake_retrieve(query, topics=None, tags=None, current_file="", **_kwargs):
        captured["query"] = query
        return {"results": [], "retrieval_debug": {}}

    import sidecar.rag.object_context as object_mod
    import sidecar.rag.retriever as retriever_mod

    import utils.llm_utils as llm_mod

    monkeypatch.setattr(retriever_mod, "retrieve", fake_retrieve)
    monkeypatch.setattr(object_mod, "retrieve_object_context", lambda *a, **k: [])
    monkeypatch.setattr(llm_mod, "call_llm_raw_stream", lambda prompt, **k: "回答正文")

    result = handler._answer_with_rag({"history": history}, "继续", "")

    assert result["success"] is True
    # 检索 query = 原问题 + 锚点词，原问题保持完整在前
    assert captured["query"].startswith("继续 ")
    for term in anchors:
        assert term in captured["query"]
    # 回传给前端面板的 retrieval_debug 携带 anchor_terms
    meta_events = [
        e for e in events if e.get("result", {}).get("type") == "rag_retrieval" and e["result"].get("subtype") == "meta"
    ]
    assert meta_events
    assert meta_events[0]["result"]["data"]["retrieval_debug"]["anchor_terms"] == anchors


# ---------------------------------------------------------------------------
# _template_suggestions：模板化追问兜底（不调 LLM）
# ---------------------------------------------------------------------------


def test_template_suggestions_prefers_topic():
    citations = [
        {"topic": "AI > RAG", "section_title": "原理", "source_label": "a.md"},
        {"topic": "", "section_title": "实践", "source_label": "b.md"},
        {"topic": "", "section_title": "", "source_label": "c.md"},
    ]
    suggestions = RagHandler._template_suggestions(citations)
    assert suggestions == ["「AI > RAG」还有哪些相关笔记？", "展开讲讲「实践」", "《c.md》里还有什么要点？"]


def test_template_suggestions_empty_without_citations():
    assert RagHandler._template_suggestions(None) == []
    assert RagHandler._template_suggestions([]) == []


def test_template_suggestions_dedup_and_cap():
    citations = [{"topic": "AI > RAG"} for _ in range(10)]
    suggestions = RagHandler._template_suggestions(citations)
    assert suggestions == ["「AI > RAG」还有哪些相关笔记？"]


# ---------------------------------------------------------------------------
# RagChatChunkBatcher：流式 token 攒批


def _batcher_capture():
    """返回 (batcher 发送捕获器, sent)。捕获器模拟真实 _send_response（json.dumps 后写 stdout）。"""
    import json

    sent: list[str] = []

    def send(payload):
        sent.append(json.dumps(payload, ensure_ascii=False))

    return send, sent


def test_batcher_flushes_batched_payload():
    from sidecar.handlers.rag_handler import RagChatChunkBatcher

    send, sent = _batcher_capture()
    batcher = RagChatChunkBatcher(send, flush_interval=0.01, max_chars=50)

    batcher.append("hello ")
    batcher.append("world")
    batcher.flush()

    assert len(sent) == 1
    payload = json.loads(sent[0])
    assert payload["id"] == "event"
    assert payload["result"] == {"type": "rag_chat_chunk", "token": "hello world"}


def test_batcher_flushes_on_size_threshold():
    from sidecar.handlers.rag_handler import RagChatChunkBatcher

    send, sent = _batcher_capture()
    batcher = RagChatChunkBatcher(send, flush_interval=60, max_chars=10)

    for token in ["a", "b", "c", "d", "e", "f", "g", "h"]:
        batcher.append(token)
    batcher.flush()

    # 满 10 字符阈值触发一次 flush，其余空 buffer 不再发送
    assert len(sent) == 1


def test_batcher_ignores_empty_tokens_and_after_close():
    from sidecar.handlers.rag_handler import RagChatChunkBatcher

    send, sent = _batcher_capture()
    batcher = RagChatChunkBatcher(send, flush_interval=60, max_chars=200)
    batcher.append("")
    batcher.append("x")
    batcher.flush()
    assert len(sent) == 1
    assert json.loads(sent[0])["result"]["token"] == "x"

    batcher.append("after-close")
    batcher.flush()
    assert len(sent) == 1


def test_batcher_timer_flushes_without_flush_call():
    import time

    from sidecar.handlers.rag_handler import RagChatChunkBatcher

    send, sent = _batcher_capture()
    batcher = RagChatChunkBatcher(send, flush_interval=0.02, max_chars=1000)
    batcher.append("streaming ")
    batcher.append("token")
    time.sleep(0.08)
    batcher.flush()
    assert len(sent) >= 1
    assert json.loads(sent[-1])["result"]["token"] == "streaming token"


# ---------------------------------------------------------------------------
# 按 session 的对话门禁：同会话串行 / 不同会话并行
# ---------------------------------------------------------------------------


def test_chat_gate_serializes_same_session():
    from sidecar.handlers.rag_handler import RagHandler

    handler = RagHandler.__new__(RagHandler)
    gate = handler._acquire_chat_gate("session-a")
    assert gate is not None
    # 同 session 第二个请求被拒绝
    assert handler._acquire_chat_gate("session-a") is None
    handler._release_chat_gate(gate, "session-a")
    # 释放后可再次进入
    gate2 = handler._acquire_chat_gate("session-a")
    assert gate2 is not None
    handler._release_chat_gate(gate2, "session-a")


def test_chat_gate_allows_parallel_sessions():
    from sidecar.handlers.rag_handler import RagHandler

    handler = RagHandler.__new__(RagHandler)
    gate_a = handler._acquire_chat_gate("session-a")
    gate_b = handler._acquire_chat_gate("session-b")
    assert gate_a is not None and gate_b is not None
    handler._release_chat_gate(gate_a, "session-a")
    handler._release_chat_gate(gate_b, "session-b")


def test_chat_gate_global_fallback_serializes():
    from sidecar.handlers.rag_handler import RagHandler

    handler = RagHandler.__new__(RagHandler)
    gate = handler._acquire_chat_gate("_global")
    assert gate is not None
    assert handler._acquire_chat_gate("_global") is None
    handler._release_chat_gate(gate, "_global")


def test_chat_gate_cleans_up_idle_entries():
    from sidecar.handlers.rag_handler import RagHandler

    handler = RagHandler.__new__(RagHandler)
    gate = handler._acquire_chat_gate("session-tmp")
    handler._release_chat_gate(gate, "session-tmp")
    # 空闲锁已从字典移除，不泄漏
    with RagHandler._session_gates_guard:
        assert "session-tmp" not in RagHandler._session_gates
    with RagHandler._session_gates_guard:
        RagHandler._session_gates.clear()


def _setup_cooldown_env(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir(exist_ok=True)
    monkeypatch.setattr(config, "workspace_path", str(ws), raising=False)
    monkeypatch.setattr(config, "api_key", "sk-cooldown-secret-123", raising=False)
    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com", raising=False)
    monkeypatch.setattr(config, "model_name", "deepseek-flash", raising=False)
    monkeypatch.setattr(config, "rag_error_cooldown_seconds", 180, raising=False)
    RagHandler._clear_error_reset()
    return ws


def test_cooldown_only_for_auth_quota_and_60s_expiry(tmp_path, monkeypatch) -> None:
    import json as _json
    import time

    ws = _setup_cooldown_env(tmp_path, monkeypatch)

    for msg in (
        "LLM错误: Connection reset by peer",
        "LLM调用失败: Read timed out",
        "检索失败: zvec collection lock busy",
        "LLM错误: Error code: 503 Service Unavailable",
        "LLM错误: 429 rate limit exceeded, retry later",
        "Error code: 1401 or timeout 4010ms",
    ):
        RagHandler._record_error(msg)
        _msg, active = RagHandler._check_error_reset()
        assert active is False, f"non-auth error must not lock cooldown: {msg}"

    for msg in (
        "LLM错误: Error code: 401 - Invalid API key",
        "LLM错误: Error code: 403 - Forbidden",
        "LLM错误: insufficient_quota, please top up",
        "API 错误：余额不足",
    ):
        RagHandler._clear_error_reset()
        RagHandler._record_error(msg)
        got_msg, active = RagHandler._check_error_reset()
        assert active is True, f"auth/quota error should cool down: {msg}"
        assert got_msg

        state_path = Path(config.workspace_path) / ".noteai" / "rag_index" / "error_state.json"
        raw = state_path.read_text(encoding="utf-8")
        assert "sk-cooldown-secret-123" not in raw
        data = _json.loads(raw)
        assert data.get("fp") or data.get("fingerprint")
        data["ts"] = time.time() - 61
        state_path.write_text(_json.dumps(data), encoding="utf-8")
        _m, still_active = RagHandler._check_error_reset()
        assert still_active is False, "auth cooldown must expire after 60s even if legacy config says 180s"


def test_cooldown_invalidated_on_key_base_or_model_change(tmp_path, monkeypatch) -> None:
    _setup_cooldown_env(tmp_path, monkeypatch)

    for field, new_value in (
        ("api_key", "sk-rotated-key-999"),
        ("api_base", "https://api.openai.com/v1"),
        ("model_name", "other-model"),
    ):
        monkeypatch.setattr(config, "api_key", "sk-original-key", raising=False)
        monkeypatch.setattr(config, "api_base", "https://api.deepseek.com", raising=False)
        monkeypatch.setattr(config, "model_name", "deepseek-flash", raising=False)
        RagHandler._clear_error_reset()
        RagHandler._record_error("401 invalid_api_key")
        assert RagHandler._check_error_reset()[1] is True

        monkeypatch.setattr(config, field, new_value, raising=False)
        assert RagHandler._check_error_reset()[1] is False, f"changing {field} must invalidate cooldown"


def test_force_retry_bypasses_and_clears_cooldown(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace

    _setup_cooldown_env(tmp_path, monkeypatch)
    monkeypatch.setattr("sidecar.rag.model_preload.ModelWarmupManager.ensure_preload", lambda: None)
    RagHandler._record_error("401 unauthorized")

    handler = RagHandler(
        SimpleNamespace(_ctx=SimpleNamespace(config=config, logger=None), _send_response=lambda _r: None)
    )
    normal = handler._do_rag_chat_inner({"question": "测试问题"})
    assert normal["success"] is False and normal.get("cooldown") is True
    assert normal["message"].startswith("[冷却]")

    monkeypatch.setattr("utils.llm_utils.check_api_config", lambda: (True, ""))
    called: list[str] = []
    monkeypatch.setattr(
        handler,
        "_answer_with_rag",
        lambda _p, q, _h, **_kw: called.append(q) or {"success": True, "answer": "恢复回答"},
    )
    forced = handler._do_rag_chat_inner({"question": "测试问题", "force_retry": True})
    assert forced["success"] is True
    assert called == ["测试问题"]
    assert RagHandler._check_error_reset()[1] is False

    events: list = []
    handler2 = RagHandler(
        SimpleNamespace(_ctx=SimpleNamespace(config=config, logger=None), _send_response=lambda r: events.append(r))
    )
    handler2._emit_rag_error("[冷却] test", cooldown=True)
    assert events[-1]["result"]["type"] == "rag_error"
    assert events[-1]["result"]["cooldown"] is True


def test_sentinel_holdback_hides_sentinel_across_arbitrary_splits() -> None:
    from sidecar.rag.chat_stream import RagChatChunkBatcher

    full = '这是正文第一段。\n第二句[1]。\nSUGGESTIONS_JSON:["追问 [1] 细节", "再讲讲"]'
    splits = [
        list(full),
        ["这是正文第一段。\n第二句[1]。\nSU", "GGESTIONS", '_JSON:["追问 [1] 细节", "再讲讲"]'],
        ["这是正文第一段。\n第二句[1]。", "\nSUGGESTIONS_JSON:", '["a"]'],
    ]
    for tokens in splits:
        sent: list[str] = []
        b = RagChatChunkBatcher(
            lambda r, _s=sent: _s.append(r["result"]["token"]),
            flush_interval=60,
            max_chars=10000,
            hold_sentinel=True,
        )
        for t in tokens:
            b.append(t)
        b.flush()
        assert "".join(sent) == "这是正文第一段。\n第二句[1]。", f"sentinel leaked or body lost: {''.join(sent)!r}"


def test_sentinel_holdback_releases_false_prefix_and_timer_does_not_flush_holdback() -> None:
    import time

    from sidecar.rag.chat_stream import RagChatChunkBatcher

    sent: list[str] = []
    b = RagChatChunkBatcher(
        lambda r: sent.append(r["result"]["token"]),
        flush_interval=0.02,
        max_chars=10000,
        hold_sentinel=True,
    )
    b.append("正文\nSUG")
    time.sleep(0.07)
    assert "".join(sent) == "正文", f"timer must not flush partial sentinel prefix: {''.join(sent)!r}"

    b.append("普通文字\nSUGGESTION")
    b.append("S 单词也安全\n")
    b.append("结尾")
    b.append("\n")
    b.flush()
    assert "".join(sent) == "正文\nSUG普通文字\nSUGGESTIONS 单词也安全\n结尾\n"


def test_answer_with_rag_stream_chunks_hide_sentinel_but_done_parses_suggestions(monkeypatch, tmp_path) -> None:
    from types import SimpleNamespace

    from sidecar.handlers.rag_handler import RagHandler

    monkeypatch.setattr(config, "workspace_path", str(tmp_path), raising=False)
    monkeypatch.setattr(config, "rag_web_search_enabled", False, raising=False)
    events: list[dict] = []
    handler = RagHandler(
        SimpleNamespace(_ctx=SimpleNamespace(config=config, logger=None), _send_response=lambda r: events.append(r))
    )
    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_a, **_kw: {
            "results": [
                {
                    "content": "原文",
                    "file_path": "Notes/a.md",
                    "file_name": "a.md",
                    "source_type": "vector",
                    "score": 0.9,
                }
            ],
            "retrieval_debug": {},
        },
    )
    tokens = ["正文结论", "[1]", "。", "\n", "SUGGESTIONS_", 'JSON:["后续 [1] 问题", "再展开"]']

    def fake_stream(prompt, **kwargs):
        cb = kwargs.get("chunk_callback")
        for t in tokens:
            cb(t)
        return "".join(tokens)

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)
    result = handler._answer_with_rag({}, "问题", "")
    assert result["success"] is True

    streamed = "".join(e["result"]["token"] for e in events if e.get("result", {}).get("type") == "rag_chat_chunk")
    assert streamed == "正文结论[1]。"
    assert "SUGGESTIONS_JSON" not in streamed
    done = next(e["result"] for e in events if e.get("result", {}).get("type") == "rag_chat_done")
    assert done["answer"] == "正文结论[1]。"
    assert done["suggestions"] == ["后续 [1] 问题", "再展开"]
