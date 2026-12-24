import json
from types import SimpleNamespace

import pytest
from sidecar.handlers.rag_handler import RagHandler

from config import config


def test_finish_chat_includes_citation_quality(tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    events = []
    handler = RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )

    result = handler._finish_chat(
        "问题",
        "回答",
        citations=[
            {"file_path": "Notes/a.md", "score": 0.91},
            {"file_path": "Notes/b.md", "score": 0.71},
        ],
    )

    assert result["success"] is True
    payload = events[-1]["result"]
    assert payload["citation_quality"]["level"] == "focused"
    assert payload["citation_quality"]["source_count"] == 2


def test_unscored_current_context_is_not_high_confidence(tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    events = []
    handler = RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )

    handler._finish_chat("问题", "回答", citations=[{"file_path": "Notes/current.md", "source_type": "current"}])

    assert events[-1]["result"]["citation_quality"] == {"source_count": 1, "level": "weak", "top_score": None}


def test_cited_sources_keeps_only_valid_references_in_answer() -> None:
    citations = [
        {"index": 1, "file_path": "Notes/a.md"},
        {"index": 2, "file_path": "Notes/b.md"},
    ]

    result = RagHandler._cited_sources("结论一。[2] 重复引用 [2]；无效 [9]", citations)

    assert result == [{"index": 2, "file_path": "Notes/b.md"}]


def test_cited_sources_preserves_answer_reference_order() -> None:
    citations = [
        {"index": 1, "file_path": "Notes/a.md"},
        {"index": 2, "file_path": "Notes/b.md"},
    ]

    result = RagHandler._cited_sources("先引用 [2]，再引用 [1]。", citations)

    assert [row["index"] for row in result] == [2, 1]


def test_cited_sources_supports_structured_object_refs() -> None:
    citations = [
        {"index": 1, "file_path": "Notes/a.md"},
        {"index": "O1", "file_path": "Notes/b.md", "source_type": "object", "object_id": "concept-1"},
    ]

    result = RagHandler._cited_sources("先看 [O1]，再看 [1]，无效 [O9]。", citations)

    assert [row["index"] for row in result] == ["O1", 1]


def test_rag_context_numbers_only_direct_evidence_and_returns_used_source(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    events = []
    handler = RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )
    captured = {}
    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_args, **_kwargs: {
            "results": [
                {"content": "宽泛综述", "file_path": "wiki/topic.md", "source_type": "survey"},
                {
                    "content": "直接证据 A",
                    "file_path": "Notes/a.md",
                    "file_name": "a.md",
                    "source_type": "vector",
                    "score": 0.8,
                },
                {
                    "content": "当前文件直接证据 B",
                    "file_path": "Notes/current.md",
                    "file_name": "current.md",
                    "source_type": "current",
                    "score": 0.7,
                },
            ],
            "retrieval_debug": {},
        },
    )

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        return "答案由当前文件支持。[2]"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "问题", "")

    assert result["success"] is True
    assert "【讲解骨架】" in captured["prompt"]
    assert "宽泛综述" in captured["prompt"]
    assert "【可引用原文】" in captured["prompt"]
    assert "[1] a.md" in captured["prompt"]
    assert "[2] current.md" in captured["prompt"]
    assert "本题型指引" in captured["prompt"]
    payload = events[-1]["result"]
    assert [row["file_path"] for row in payload["citations"]] == ["Notes/current.md"]


def test_rag_citations_carry_chunk_line_numbers(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    events = []
    handler = RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )
    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_args, **_kwargs: {
            "results": [
                {
                    "content": "带行号的证据",
                    "file_path": "Notes/lines.md",
                    "file_name": "lines.md",
                    "section_title": "小节",
                    "source_type": "vector",
                    "score": 0.9,
                    "start_line": 12,
                    "end_line": 18,
                },
                {
                    "content": "缺少行号的证据",
                    "file_path": "Notes/no-lines.md",
                    "file_name": "no-lines.md",
                    "source_type": "vector",
                    "score": 0.8,
                },
            ],
            "retrieval_debug": {},
        },
    )
    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *a, **k: "结论 [1][2]")

    result = handler._answer_with_rag({}, "行号问题", "")

    assert result["success"] is True
    citations = {row["file_path"]: row for row in events[-1]["result"]["citations"]}
    assert citations["Notes/lines.md"]["start_line"] == 12
    assert citations["Notes/lines.md"]["end_line"] == 18
    assert citations["Notes/no-lines.md"]["start_line"] is None
    assert citations["Notes/no-lines.md"]["end_line"] is None


def test_object_evidence_uses_separate_numbering(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_semantic_objects_v2", True)
    events = []
    handler = RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )
    captured = {}
    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_args, **_kwargs: {
            "results": [
                {
                    "content": "原文证据",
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
        "sidecar.rag.object_context.retrieve_object_context",
        lambda *_args, **_kwargs: [
            {
                "content": "混合检索：稠密与稀疏结合的检索方法",
                "source_label": "知识库对象·概念",
                "source_type": "object",
                "score": 1.0,
                "object_id": "concept-1",
                "object_kind": "concept",
                "aliases": ["Hybrid Retrieval"],
                "mention_path": "Notes/RAG.md",
                "section_title": "检索",
                "start_line": 3,
                "end_line": 5,
                "topic": "RAG",
            }
        ],
    )

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        return "结论。[O1][1]"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "混合检索是什么？", "")

    assert result["success"] is True
    prompt = captured["prompt"]
    assert "【结构化知识】" in prompt
    assert "O1 知识库对象·概念" in prompt
    assert "Hybrid Retrieval" in prompt
    assert "Notes/RAG.md" in prompt
    # 对象不占用原文编号：原文仍是 [1]
    assert "[1] a.md" in prompt
    citations = events[-1]["result"]["citations"]
    assert [row["index"] for row in citations] == ["O1", 1]
    assert citations[0]["object_id"] == "concept-1"
    assert citations[0]["object_kind"] == "concept"
    assert citations[0]["file_path"] == "Notes/RAG.md"
    # 结构化对象不算可点开的原文证据，引用质量只统计笔记来源。
    quality = events[-1]["result"]["citation_quality"]
    assert quality["source_count"] == 1
    assert quality["level"] == "focused"


class TestNormalizeCitations:
    def test_fullwidth_citation_becomes_linkable(self) -> None:
        citations = [{"index": 1, "file_path": "Notes/a.md"}]

        assert RagHandler._normalize_citations("结论。【1】", citations) == "结论。[1]"

    def test_merged_citations_are_split(self) -> None:
        citations = [{"index": 1, "file_path": "Notes/a.md"}, {"index": 2, "file_path": "Notes/b.md"}]

        assert RagHandler._normalize_citations("结论。[1,2]", citations) == "结论。[1][2]"
        assert RagHandler._normalize_citations("结论。【1、2】", citations) == "结论。[1][2]"

    def test_out_of_range_citation_is_dropped_when_evidence_known(self) -> None:
        citations = [{"index": 1, "file_path": "Notes/a.md"}]

        assert RagHandler._normalize_citations("结论。【1】【9】", citations) == "结论。[1]"
        assert RagHandler._normalize_citations("结论。[1,9]", citations) == "结论。[1]"

    def test_plain_brackets_are_left_alone_without_evidence(self) -> None:
        assert RagHandler._normalize_citations("发布于 [2024]，另见 [9]。", []) == "发布于 [2024]，另见 [9]。"
        assert RagHandler._normalize_citations("【2024】年度总结", [{"index": 1}]) == "【2024】年度总结"

    def test_fullwidth_citation_is_kept_in_final_payload(self, monkeypatch, tmp_path) -> None:
        config.workspace_path = str(tmp_path)
        events = []
        handler = RagHandler(
            SimpleNamespace(
                _ctx=SimpleNamespace(config=config, logger=None),
                _send_response=lambda resp: events.append(resp),
            )
        )
        monkeypatch.setattr(
            "sidecar.rag.retriever.retrieve",
            lambda *_args, **_kwargs: {
                "results": [
                    {
                        "content": "直接证据",
                        "file_path": "Notes/a.md",
                        "file_name": "a.md",
                        "source_type": "vector",
                        "score": 0.8,
                    }
                ],
                "retrieval_debug": {},
            },
        )
        monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", lambda *_a, **_k: "结论。【1】")

        result = handler._answer_with_rag({}, "问题", "")

        assert result["success"] is True
        payload = events[-1]["result"]
        assert payload["answer"] == "结论。[1]"
        assert [row["file_path"] for row in payload["citations"]] == ["Notes/a.md"]


def test_evidence_header_includes_section_path(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    captured: dict = {}
    handler = RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: None,
        )
    )
    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_args, **_kwargs: {
            "results": [
                {
                    "content": "直接证据",
                    "file_path": "Notes/a.md",
                    "file_name": "a.md",
                    "section_title": "RAG 原理",
                    "source_type": "vector",
                    "score": 0.8,
                }
            ],
            "retrieval_debug": {},
        },
    )

    def fake_stream(prompt, **_kwargs):
        captured["prompt"] = prompt
        return "结论。[1]"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    handler._answer_with_rag({}, "问题", "")

    assert "a.md › RAG 原理" in captured["prompt"]


def test_limited_history_keeps_only_recent_messages() -> None:
    history = [{"role": "user", "content": f"message-{i}"} for i in range(8)]

    result = RagHandler._limited_history(history)

    assert "message-0" not in result
    assert "message-1" not in result
    assert "message-2" in result
    assert "message-7" in result


def test_user_profile_is_read_only_background(tmp_path) -> None:
    profile_dir = tmp_path / ".ai_memory"
    profile_dir.mkdir()
    profile_path = profile_dir / "user_profile.json"
    profile_path.write_text(json.dumps({"profile_md": "偏好中文回答"}, ensure_ascii=False), encoding="utf-8")

    profile = RagHandler._load_user_profile(str(tmp_path))
    context = RagHandler._personal_context(profile, "用户: 最近的问题")

    assert profile == "偏好中文回答"
    assert "仅用于理解用户背景" in context
    assert "最近的问题" in context
    assert json.loads(profile_path.read_text(encoding="utf-8"))["profile_md"] == "偏好中文回答"


def test_survey_only_becomes_teaching_skeleton(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    events = []
    handler = RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )
    captured = {}
    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_args, **_kwargs: {
            "results": [{"content": "综述内容", "file_path": "wiki/topic.md", "source_type": "survey"}],
            "retrieval_debug": {},
        },
    )

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        return "知识库中没有找到与该问题直接相关的资料。"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "完全不存在的话题", "")

    assert result["success"] is True
    assert "【讲解骨架】" in captured["prompt"]
    assert "综述内容" in captured["prompt"]
    assert "检索不到" not in captured["prompt"]
    assert "综述有概述，但缺少可点开的原文" in captured["prompt"]
    done = events[-1]["result"]
    assert done["type"] == "rag_chat_done"
    assert done["citations"] == []
    assert done["citation_quality"]["level"] == "none"


def test_empty_vector_retrieval_uses_no_evidence_prompt(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    events = []
    handler = RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )
    captured = {}
    monkeypatch.setattr(
        "sidecar.rag.retriever.retrieve",
        lambda *_args, **_kwargs: {"results": [], "retrieval_debug": {}},
    )

    def fake_stream(prompt, **kwargs):
        captured["prompt"] = prompt
        return "知识库中没有找到与该问题直接相关的资料。"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "完全不存在的话题", "")

    assert result["success"] is True
    assert "检索不到" in captured["prompt"]
    assert "直接相关的资料" in captured["prompt"]
    assert events[-1]["result"]["citation_quality"]["level"] == "none"


def test_rag_chat_refuses_when_disabled(monkeypatch, tmp_path) -> None:
    config.workspace_path = str(tmp_path)
    monkeypatch.setattr(config, "rag_enabled", False)
    monkeypatch.setattr(config, "ai_enabled", True, raising=False)
    events: list = []
    handler = RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: events.append(resp),
        )
    )

    result = handler._rag_chat({"question": "你好"})

    assert result["success"] is False
    assert "向量 RAG 未启用" in result["message"]
    assert events == []


def test_renumber_cited_subset_swaps_without_collision_and_preserves_input() -> None:
    from sidecar.rag.chat_support import renumber_cited_subset

    candidates = [
        {"index": 1, "file_path": "Notes/a.md", "source_label": "A"},
        {"index": 2, "file_path": "Notes/b.md", "source_label": "B"},
        {"index": 3, "file_path": "Notes/c.md", "source_label": "C"},
        {"index": 7, "file_path": "", "url": "https://example.com/7", "source_type": "web", "source_label": "W7"},
    ]
    body, final_cites, suggestions = renumber_cited_subset(
        '先引[2]，后引[1]，末引[7]，再引[3]。\nSUGGESTIONS_JSON:["展开 [7] 与 [1]"]',
        candidates,
    )

    assert body == "先引[1]，后引[2]，末引[3]，再引[4]。"
    assert [c["index"] for c in final_cites] == [1, 2, 3, 4]
    assert [c.get("file_path") or c.get("url") for c in final_cites] == [
        "Notes/b.md",
        "Notes/a.md",
        "https://example.com/7",
        "Notes/c.md",
    ]
    assert suggestions == ["展开 [3] 与 [2]"]
    # 不原地修改传入的候选 dict
    assert candidates[0]["index"] == 1 and candidates[1]["index"] == 2 and candidates[3]["index"] == 7


def test_renumber_cited_subset_keeps_object_refs_and_drops_out_of_range() -> None:
    from sidecar.rag.chat_support import renumber_cited_subset

    candidates = [
        {"index": 1, "file_path": "Notes/a.md"},
        {"index": "O1", "file_path": "Notes/obj.md", "source_type": "object", "object_id": "obj-1"},
        {"index": 4, "file_path": "Notes/d.md"},
        {"index": 6, "file_path": "", "url": "https://example.com/6", "source_type": "web"},
    ]
    body, final_cites, suggestions = renumber_cited_subset(
        '对象[O1]结合原文[4]与网页[6]，幻觉【9】消失。\nSUGGESTIONS_JSON:["追问 [4] 细节"]',
        candidates,
    )

    assert body == "对象[O1]结合原文[1]与网页[2]，幻觉消失。"
    assert [c["index"] for c in final_cites] == ["O1", 1, 2]
    assert final_cites[0]["object_id"] == "obj-1"
    assert final_cites[1]["file_path"] == "Notes/d.md"
    assert final_cites[2]["url"] == "https://example.com/6"
    assert suggestions == ["追问 [1] 细节"]


def test_renumber_cited_subset_handles_candidates_without_indexes() -> None:
    from sidecar.rag.chat_support import renumber_cited_subset

    body, final_cites, suggestions = renumber_cited_subset("无编号引用", [{"file_path": "Notes/a.md"}])
    assert body == "无编号引用"
    assert final_cites == [{"file_path": "Notes/a.md"}]
    assert suggestions == []


def _profile_handler():
    return RagHandler(SimpleNamespace(_ctx=SimpleNamespace(config=config, logger=None), _send_response=lambda _r: None))


def test_user_profile_rpc_permissions_clear_and_workspace_isolation(tmp_path, monkeypatch) -> None:
    import stat as stat_mod

    ws_a = tmp_path / "ws_a"
    ws_b = tmp_path / "ws_b"
    (ws_a / ".ai_memory").mkdir(parents=True)
    (ws_b / ".ai_memory").mkdir(parents=True)
    monkeypatch.setattr(config, "workspace_path", str(ws_a), raising=False)
    monkeypatch.setattr(config, "ai_enabled", False, raising=False)

    monkeypatch.setattr("utils.llm_utils.call_llm_raw", lambda *_a, **_kw: pytest.fail("profile RPC must not call LLM"))
    monkeypatch.setattr(
        "utils.llm_utils.call_llm_raw_stream", lambda *_a, **_kw: pytest.fail("profile RPC must not call LLM stream")
    )

    handler = _profile_handler()
    profile_path = ws_a / ".ai_memory" / "user_profile.json"
    profile_path.write_text('{"profile_md": "旧权限测试"}', encoding="utf-8")
    profile_path.chmod(0o644)

    text = "我是儿科医生，请少讲儿科基础常识"
    saved = handler._save_user_profile({"profile_md": text})
    assert saved["success"] is True
    assert stat_mod.S_IMODE(profile_path.stat().st_mode) == 0o600
    got = handler._get_user_profile({})
    assert got["success"] is True and got["profile_md"] == text and got["max_chars"] == 4000

    too_long = handler._save_user_profile({"profile_md": "长" * 4001})
    assert too_long["success"] is False and "4000" in too_long["message"]
    assert handler._get_user_profile({})["profile_md"] == text

    non_str = handler._save_user_profile({"profile_md": 123})
    assert non_str["success"] is False

    monkeypatch.setattr(config, "workspace_path", str(ws_b), raising=False)
    assert handler._get_user_profile({})["profile_md"] == ""

    monkeypatch.setattr(config, "workspace_path", str(ws_a), raising=False)
    cleared = handler._save_user_profile({"profile_md": "   "})
    assert cleared["success"] is True and not profile_path.exists()
    assert handler._get_user_profile({})["profile_md"] == ""

    monkeypatch.setattr(config, "workspace_path", "", raising=False)
    assert handler._save_user_profile({"profile_md": "x"})["success"] is False
    assert handler._get_user_profile({})["profile_md"] == ""


def test_profile_not_merged_into_history_in_inner_chat(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config, "workspace_path", str(tmp_path), raising=False)
    profile_dir = tmp_path / ".ai_memory"
    profile_dir.mkdir()
    (profile_dir / "user_profile.json").write_text(json.dumps({"profile_md": "我是儿科医生"}), encoding="utf-8")
    handler = _profile_handler()
    captured: dict = {}

    monkeypatch.setattr("sidecar.rag.model_preload.ModelWarmupManager.ensure_preload", lambda: None)
    monkeypatch.setattr("utils.llm_utils.check_api_config", lambda: (True, ""))
    monkeypatch.setattr(RagHandler, "_check_error_reset", staticmethod(lambda: (None, False)))
    monkeypatch.setattr(
        handler,
        "_answer_with_rag",
        lambda _params, _q, history, **_kw: captured.update(history=history) or {"success": True},
    )

    res = handler._do_rag_chat_inner(
        {"question": "什么是川崎病", "history": [{"role": "user", "content": "上次聊到感冒"}]}
    )
    assert res["success"] is True
    assert "我是儿科医生" not in captured["history"]
    assert "感冒" in captured["history"]


def test_profile_rendered_in_dedicated_prompt_section_outside_history_and_citations(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config, "workspace_path", str(tmp_path), raising=False)
    monkeypatch.setattr(config, "rag_web_search_enabled", False, raising=False)
    profile_dir = tmp_path / ".ai_memory"
    profile_dir.mkdir()
    profile_text = "我是儿科医生，请少讲儿科基础常识"
    (profile_dir / "user_profile.json").write_text(json.dumps({"profile_md": profile_text}), encoding="utf-8")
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
                    "content": "儿科定义原文",
                    "file_path": "Notes/peds.md",
                    "file_name": "peds.md",
                    "source_type": "vector",
                    "score": 0.9,
                }
            ],
            "retrieval_debug": {},
        },
    )
    captured: dict = {}

    def fake_stream(prompt, **_kw):
        captured["prompt"] = prompt
        return "儿科是医学分支[1]。"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "什么是儿科？", "用户: 上次聊到感冒")
    assert result["success"] is True
    prompt = captured["prompt"]
    assert profile_text in prompt
    assert prompt.index(profile_text) < prompt.index("对话历史：")
    history_section = prompt[prompt.index("对话历史：") :]
    assert profile_text not in history_section
    assert "感冒" in history_section
    assert prompt.index(profile_text) < prompt.index("参考资料：")

    done = [e["result"] for e in events if e.get("result", {}).get("type") == "rag_chat_done"][0]
    assert len(done["citations"]) == 1
    assert done["citations"][0]["file_path"] == "Notes/peds.md"

    # 清空画像后，后续提问 prompt 不再包含画像段落
    handler._save_user_profile({"profile_md": ""})
    handler._answer_with_rag({}, "什么是儿科？", "")
    prompt2 = captured["prompt"]
    assert profile_text not in prompt2


def test_chunker_marks_qa_archive_doc_kind_by_frontmatter() -> None:
    from sidecar.rag.chunker import chunk_file

    text = "---\ntype: qa_archive\norigin: assistant\n---\n\n# 问答记录\n\n这是一个足够长度的问答存档正文内容。"
    for rel in ("Notes/知识问答/q.md", "Notes/其他主题/改名移动后.md"):
        chunks = chunk_file(rel, text)
        assert chunks and all(c["doc_kind"] == "qa_archive" for c in chunks)

    normal = chunk_file("Notes/a.md", "# A\n\n普通笔记正文")
    assert normal and all(c["doc_kind"] == "note" for c in normal)


def test_retriever_excludes_qa_archive_by_default_and_explicit_include(tmp_path, monkeypatch) -> None:
    from sidecar.rag import retriever as ret_mod

    monkeypatch.setattr(config, "workspace_path", str(tmp_path), raising=False)
    ret_mod._query_cache.clear()
    rows = [
        {
            "id": "n1",
            "file_path": "Notes/a.md",
            "content": "正常笔记正文内容关于检索",
            "doc_kind": "note",
            "score": 0.8,
        },
        {
            "id": "q1",
            "file_path": "Notes/知识问答/q.md",
            "content": "历史问答存档正文",
            "doc_kind": "qa_archive",
            "score": 0.95,
        },
    ]
    monkeypatch.setattr("sidecar.rag.embedder.encode_query", lambda _q: {"dense_vec": [0.1]})
    monkeypatch.setattr("sidecar.rag.index.hybrid_search", lambda *_a, **_kw: [dict(r) for r in rows])
    monkeypatch.setattr("sidecar.rag.retriever.rerank_enabled", lambda: False, raising=False)
    monkeypatch.setattr("sidecar.rag.context_expand.expand_retrieval_context", lambda results, **_kw: results)

    try:
        default_res = ret_mod.retrieve("检索主题问题")
        paths = [r.get("file_path") for r in default_res["results"]]
        assert paths == ["Notes/a.md"], f"qa_archive must be excluded by default, got {paths}"

        included = ret_mod.retrieve("检索主题问题", include_qa_archive=True)
        inc_paths = sorted(r.get("file_path") for r in included["results"])
        assert inc_paths == ["Notes/a.md", "Notes/知识问答/q.md"], (
            f"explicit include must return archive too: {inc_paths}"
        )
    finally:
        ret_mod._query_cache.clear()


def test_answer_with_rag_filters_qa_archive_defensively(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(config, "workspace_path", str(tmp_path), raising=False)
    monkeypatch.setattr(config, "rag_web_search_enabled", False, raising=False)
    events: list = []
    handler = RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda r: events.append(r),
        )
    )
    captured: dict = {}

    rows = [
        {
            "content": "问答存档内容",
            "file_path": "Notes/知识问答/q.md",
            "file_name": "q.md",
            "doc_kind": "qa_archive",
            "score": 0.99,
        },
        {
            "content": "真实笔记内容",
            "file_path": "Notes/real.md",
            "file_name": "real.md",
            "doc_kind": "note",
            "score": 0.9,
        },
    ]

    def fake_retrieve(_q, **kwargs):
        captured["include_kwarg"] = kwargs.get("include_qa_archive", False)
        return {"results": [dict(r) for r in rows], "retrieval_debug": {}}

    monkeypatch.setattr("sidecar.rag.retriever.retrieve", fake_retrieve)

    def fake_stream(prompt, **_kw):
        captured["prompt"] = prompt
        return "回答[1]"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream)

    result = handler._answer_with_rag({}, "普通问题", "")
    assert result["success"] is True
    assert "Notes/知识问答/q.md" not in captured["prompt"] and "问答存档内容" not in captured["prompt"]
    assert captured["include_kwarg"] is False

    # 显式 include_qa_archive 时透传给 retriever 并允许进入上下文
    def fake_stream2(prompt, **_kw):
        captured["prompt2"] = prompt
        return "含存档回答[1][2]"

    monkeypatch.setattr("utils.llm_utils.call_llm_raw_stream", fake_stream2)
    res2 = handler._answer_with_rag({"include_qa_archive": True}, "含存档问题", "")
    assert res2["success"] is True
    assert captured["include_kwarg"] is True
    assert "问答存档内容" in captured["prompt2"]


def test_create_note_from_draft_archive_qa_frontmatter_and_sources(tmp_path, monkeypatch) -> None:
    from sidecar.handlers.files_handler import FilesHandler

    from utils.text_utils import parse_frontmatter

    monkeypatch.setattr(config, "workspace_path", str(tmp_path), raising=False)
    monkeypatch.setattr("sidecar.cascade.append_changelog", lambda *_a, **_kw: None)
    tasks: list = []

    host = SimpleNamespace(
        _ctx=SimpleNamespace(config=config, logger=None),
        _send_response=lambda _r: None,
        _start_task=lambda *a, **kw: tasks.append((a, kw)) or True,
    )
    handler = FilesHandler(host)
    citations = [
        {
            "index": 1,
            "file_path": "Notes/a.md",
            "file_name": "a.md",
            "source_label": "笔记A",
            "section_title": "定义",
            "start_line": 3,
            "end_line": 9,
        },
        {
            "index": 2,
            "source_type": "web",
            "source_label": "网页B",
            "url": "https://example.com/b",
        },
    ]
    res = handler._create_note_from_draft(
        {
            "title": "混合检索怎么选",
            "archive_qa": True,
            "content": '正文结论：优先混合检索[1][2]。\n\nSUGGESTIONS_JSON:["不该入库的追问"]',
            "qa_citations": citations,
        }
    )
    assert res["success"] is True, res
    rel = res["path"]
    assert rel.startswith("Notes/知识问答/")
    assert tasks == [], "qa archive save must not spawn LLM link suggestion task"

    saved_text = (tmp_path / rel).read_text(encoding="utf-8")
    meta, body = parse_frontmatter(saved_text)
    assert meta.get("type") == "qa_archive" and meta.get("origin") == "assistant"
    assert "正文结论：优先混合检索[1][2]。" in body
    assert "SUGGESTIONS_JSON" not in saved_text and "不该入库的追问" not in saved_text
    assert "参考来源" in body
    assert "Notes/a.md" in body and "定义" in body and "3" in body
    assert "https://example.com/b" in body

    # 原调用契约（3 参数）仍走原路径
    normal = handler._create_note_from_draft({"title": "普通草稿", "topic": "", "content": "普通内容正文"})
    assert normal["success"] is True
    assert not str(normal["path"]).startswith("Notes/知识问答/")
