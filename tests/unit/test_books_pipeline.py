"""单元测试：AI 写书流水线（大纲 / 风格规范 / 章节 / 断点续跑 / 取消）。"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest
from sidecar.books import models, pipeline, store

from config import config


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    (ws / "Notes" / "AI").mkdir(parents=True)
    (ws / "Notes" / "AI" / "rag.md").write_text(
        "---\ntitle: RAG 笔记\ntags: [检索]\n---\n\n# RAG\n\n混合检索结合向量与关键词。\n",
        encoding="utf-8",
    )
    previous = config.workspace_path
    config.workspace_path = str(ws)
    yield ws
    config.workspace_path = previous


def _create_book(workspace: Path, *, toc: list | None = None, style_bible: str = "固定规范") -> tuple[str, Path]:
    manifest = store.create_book(workspace, title="测试书", target_words=6000)
    book_id = manifest["id"]
    book_dir = workspace / "books" / book_id
    if toc is not None or style_bible:
        stored = json.loads((book_dir / "book.json").read_text(encoding="utf-8"))
        if toc is not None:
            stored["toc"] = toc
        if style_bible:
            stored["style_bible"] = style_bible
        (book_dir / "book.json").write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")
    return book_id, book_dir


def _toc_two() -> list[dict]:
    return [
        {
            "id": "c01",
            "order": 1,
            "title": "第一章",
            "summary": "引入",
            "objectives": ["目标一"],
            "estimated_words": 2000,
            "source_refs": ["Notes/AI/rag.md"],
            "status": "pending",
        },
        {
            "id": "c02",
            "order": 2,
            "title": "第二章",
            "summary": "深入",
            "objectives": ["目标二"],
            "estimated_words": 2000,
            "source_refs": [],
            "status": "pending",
        },
    ]


# ---------------------------------------------------------------------------
# 解析与规范化
# ---------------------------------------------------------------------------


def test_safe_chapter_id() -> None:
    assert pipeline._safe_chapter_id("c01", 0) == "c01"
    assert pipeline._safe_chapter_id("bad/id", 0) == "c01"
    assert pipeline._safe_chapter_id("", 4) == "c05"
    assert pipeline._safe_chapter_id("x" * 33, 1) == "c02"


def test_parse_json_payload_variants() -> None:
    assert pipeline._parse_json_payload('{"chapters": []}') == {"chapters": []}
    assert pipeline._parse_json_payload('```json\n{"a": 1}\n```') == {"a": 1}
    assert pipeline._parse_json_payload('说明文字 {"a": 2} 结束') == {"a": 2}
    with pytest.raises(json.JSONDecodeError):
        pipeline._parse_json_payload("不是 JSON")


def test_normalize_outline_clamps_and_filters() -> None:
    raw = [
        "not-a-dict",
        {"title": ""},
        {
            "id": "c01",
            "title": "章节一",
            "summary": "s" * 500,
            "objectives": [f"目标{i}" for i in range(10)],
            "estimated_words": 100,
            "source_refs": ["Notes/AI/rag.md", "Notes/missing.md", 123],
        },
        {
            "id": "c01",
            "title": "重复 ID",
            "estimated_words": "bad",
            "source_refs": "not-a-list",
            "objectives": "not-a-list",
        },
    ]
    toc = pipeline._normalize_outline(raw, {"Notes/AI/rag.md"}, 12000)
    assert [entry["id"] for entry in toc] == ["c01", "c02"]
    assert [entry["order"] for entry in toc] == [1, 2]
    first, second = toc
    assert len(first["summary"]) == 400
    assert len(first["objectives"]) == 6
    assert first["estimated_words"] == 800
    assert first["source_refs"] == ["Notes/AI/rag.md"]
    assert first["title"] == "章节一"
    assert second["estimated_words"] == 3000
    assert second["source_refs"] == []
    assert second["objectives"] == []


def test_normalize_outline_caps_at_max_chapters() -> None:
    raw = [{"title": f"章 {i}"} for i in range(20)]
    toc = pipeline._normalize_outline(raw, set(), 15000)
    assert len(toc) == pipeline.MAX_CHAPTERS
    assert [entry["id"] for entry in toc] == [f"c{i:02d}" for i in range(1, pipeline.MAX_CHAPTERS + 1)]


def test_normalize_outline_keeps_refs_when_filter_disabled() -> None:
    raw = [{"id": "c01", "title": "章", "source_refs": ["any/path.md"]}]
    toc = pipeline._normalize_outline(raw, set(), 3000, filter_refs=False)
    assert toc[0]["source_refs"] == ["any/path.md"]


# ---------------------------------------------------------------------------
# 状态文件与运行控制
# ---------------------------------------------------------------------------


def test_state_and_source_map_roundtrip(tmp_path: Path) -> None:
    book_dir = tmp_path / "book"
    assert pipeline.read_state(book_dir) == {}
    assert pipeline.read_source_map(book_dir) == {}

    pipeline.write_state(book_dir, stage="outline", progress=0.5)
    pipeline.write_state(book_dir, status="running")
    saved = json.loads((book_dir / "state.json").read_text(encoding="utf-8"))
    assert saved["stage"] == "outline"
    assert saved["status"] == "running"
    assert saved["progress"] == 0.5
    assert "updated_at" in saved

    (book_dir / "state.json").write_text("{broken", encoding="utf-8")
    assert pipeline.read_state(book_dir) == {}

    pipeline._write_source_map(book_dir, {"c01": {"1": {"file_path": "Notes/a.md"}}})
    assert pipeline.read_source_map(book_dir)["c01"]["1"]["file_path"] == "Notes/a.md"
    (book_dir / "source_map.json").write_text("[]", encoding="utf-8")
    assert pipeline.read_source_map(book_dir) == {}


def test_run_lifecycle_and_cancel() -> None:
    book_id = "b_lifecycle"
    event = pipeline.start_run(book_id)
    try:
        assert pipeline.is_running(book_id) is True
        assert event.is_set() is False
        assert pipeline.request_cancel(book_id) is True
        assert event.is_set() is True
    finally:
        pipeline.finish_run(book_id)
    assert pipeline.is_running(book_id) is False
    assert pipeline.request_cancel(book_id) is False


# ---------------------------------------------------------------------------
# 风格规范
# ---------------------------------------------------------------------------


def test_default_style_bible_mentions_manifest_fields() -> None:
    text = pipeline._default_style_bible({"title": "我的书", "audience": "初学者", "style": "轻松体"})
    assert "《我的书》" in text
    assert "初学者" in text
    assert "轻松体" in text
    assert "[^1]:" in text


def test_build_style_bible_uses_llm_and_falls_back(monkeypatch) -> None:
    manifest = {"title": "书名", "toc": [{"title": "第一章"}, {"title": "第二章"}]}
    captured = {}

    def fake_llm(prompt, **kwargs):
        captured["prompt"] = prompt
        return "  规范正文  \n"

    monkeypatch.setattr(pipeline, "call_llm_raw", fake_llm)
    assert pipeline._build_style_bible(manifest) == "规范正文"
    assert "第一章" in captured["prompt"]

    def broken(*args, **kwargs):
        raise RuntimeError("llm down")

    monkeypatch.setattr(pipeline, "call_llm_raw", broken)
    fallback = pipeline._build_style_bible(manifest)
    assert "《书名》" in fallback


# ---------------------------------------------------------------------------
# 大纲生成
# ---------------------------------------------------------------------------


def test_generate_outline_requires_materials(workspace: Path, monkeypatch) -> None:
    book_id, _ = _create_book(workspace)
    monkeypatch.setattr(pipeline.material_lib, "collect_sources", lambda ws, scope: [])
    with pytest.raises(ValueError, match="没有可用素材"):
        pipeline.generate_outline(workspace, book_id)


def test_generate_outline_success_writes_manifest_and_state(workspace: Path, monkeypatch) -> None:
    book_id, book_dir = _create_book(workspace, style_bible="")
    progress: list[tuple[float, str]] = []
    captured = {}

    def fake_llm(prompt, **kwargs):
        captured["prompt"] = prompt
        return json.dumps(
            {
                "chapters": [
                    {"title": "第一章", "source_refs": ["Notes/AI/rag.md"], "estimated_words": 2500},
                    {"title": "第二章", "source_refs": ["Notes/none.md"], "estimated_words": 0},
                ]
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(pipeline, "call_llm_raw", fake_llm)
    toc = pipeline.generate_outline(workspace, book_id, progress_cb=lambda p, m: progress.append((p, m)))

    assert [entry["title"] for entry in toc] == ["第一章", "第二章"]
    assert toc[0]["source_refs"] == ["Notes/AI/rag.md"]
    assert toc[1]["source_refs"] == []
    assert "测试书" in captured["prompt"]
    assert "Notes/AI/rag.md" in captured["prompt"]

    manifest = store.get_book(workspace, book_id)
    assert [entry["id"] for entry in manifest["toc"]] == ["c01", "c02"]
    state = pipeline.read_state(book_dir)
    assert state["stage"] == "outline"
    assert state["status"] == "done"
    assert state["progress"] == 1.0
    assert progress[0][0] == 0.15
    assert progress[-1][0] == 1.0


def test_generate_outline_rejects_bad_json_and_empty_chapters(workspace: Path, monkeypatch) -> None:
    book_id, _ = _create_book(workspace)
    monkeypatch.setattr(pipeline, "call_llm_raw", lambda *a, **k: "not json")
    with pytest.raises(ValueError, match="大纲解析失败"):
        pipeline.generate_outline(workspace, book_id)

    monkeypatch.setattr(pipeline, "call_llm_raw", lambda *a, **k: '{"chapters": []}')
    with pytest.raises(ValueError, match="大纲为空"):
        pipeline.generate_outline(workspace, book_id)

    monkeypatch.setattr(pipeline, "call_llm_raw", lambda *a, **k: '{"chapters": [{"summary": "无标题"}]}')
    with pytest.raises(ValueError, match="大纲没有有效章节"):
        pipeline.generate_outline(workspace, book_id)


# ---------------------------------------------------------------------------
# 引用清理与章节拼装
# ---------------------------------------------------------------------------


def test_normalize_ref_path_variants() -> None:
    assert pipeline._normalize_ref_path("`Notes/a.md` · 小节") == "Notes/a.md"
    assert pipeline._normalize_ref_path("Notes\\a.md — 小节") == "Notes/a.md"
    assert pipeline._normalize_ref_path("Notes/a.md | 小节") == "Notes/a.md"
    assert pipeline._normalize_ref_path("Notes/a.md") == "Notes/a.md"


def test_sanitize_citations_removes_invalid_and_builds_source_map() -> None:
    materials_map = {
        "Notes/AI/rag.md": {"path": "Notes/AI/rag.md", "title": "RAG 笔记"},
    }
    body = "\n".join(
        [
            "# 标题",
            "有效结论 [^1]。",
            "无效结论 [^2]。",
            "[^1]: Notes/AI/rag.md · 小节",
            "[^2]: Notes/missing.md · 小节",
        ]
    )
    cleaned, refs = pipeline._sanitize_citations(body, materials_map)
    assert "[^2]" not in cleaned
    assert "[^1]" in cleaned
    assert "[^1]: Notes/AI/rag.md · 小节" in cleaned
    assert refs == {"1": {"file_path": "Notes/AI/rag.md", "title": "RAG 笔记", "snippet": "", "section_title": ""}}


def test_compose_chapter_passes_prompt_and_normalizes_title(workspace: Path, monkeypatch) -> None:
    materials_list = [{"path": "Notes/AI/rag.md", "title": "RAG 笔记", "content": "正文"}]
    captured = {}

    def fake_llm(prompt, **kwargs):
        captured["prompt"] = prompt
        captured["kwargs"] = kwargs
        return "没有一级标题的正文 [^1]\n\n[^1]: Notes/AI/rag.md · 小节"

    monkeypatch.setattr(pipeline, "call_llm_raw", fake_llm)
    manifest = {"id": "b_1", "title": "测试书"}
    entry = {
        "id": "c01",
        "order": 1,
        "title": "第一章",
        "summary": "摘要",
        "objectives": ["目标"],
        "estimated_words": 2000,
        "source_refs": ["Notes/AI/rag.md"],
    }
    body, refs, used = pipeline._compose_chapter(workspace, manifest, entry, materials_list, "规范", "前章摘要")
    assert body.startswith("# 第一章\n\n")
    assert refs["1"]["file_path"] == "Notes/AI/rag.md"
    assert used == ["Notes/AI/rag.md"]
    assert "第一章" in captured["prompt"]
    assert "前章摘要" in captured["prompt"]
    assert captured["kwargs"]["max_tokens"] == 4000


def test_compose_chapter_rejects_empty_llm_output(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(pipeline, "call_llm_raw", lambda *a, **k: "   ")
    entry = {"id": "c01", "order": 1, "title": "章", "estimated_words": 2000}
    with pytest.raises(ValueError, match="模型返回空章节"):
        pipeline._compose_chapter(workspace, {"id": "b_1", "title": "书"}, entry, [], "规范", "")


# ---------------------------------------------------------------------------
# 章节写盘
# ---------------------------------------------------------------------------


def test_write_chapter_creates_and_updates_files(tmp_path: Path) -> None:
    book_dir = tmp_path / "books" / "b_1"
    (book_dir / "chapters").mkdir(parents=True)
    manifest = {"id": "b_1"}
    entry = {"id": "c01", "order": 1, "title": "第一章"}
    refs = {"1": {"file_path": "Notes/a.md", "title": "A", "snippet": "", "section_title": ""}}

    target = pipeline._write_chapter(book_dir, manifest, entry, "# 第一章\n\n初稿", ["Notes/a.md"], refs)
    assert target == book_dir / "chapters" / "001-c01.md"
    chapter = models.parse_chapter_file(target)
    assert chapter["title"] == "第一章"
    assert chapter["content"].startswith("# 第一章")
    assert chapter["id"] == "c01"
    assert chapter["status"] == "draft"
    assert pipeline.read_source_map(book_dir)["c01"] == refs

    existing = book_dir / "chapters" / "001-original.md"
    existing.write_text(
        "---\nchapter_id: c02\norder: 2\ntitle: 第二章\n---\n\n旧正文",
        encoding="utf-8",
    )
    rewritten = pipeline._write_chapter(
        book_dir, manifest, {"id": "c02", "order": 2, "title": "第二章"}, "# 第二章\n\n新正文", [], {}
    )
    assert rewritten == existing
    assert "新正文" in existing.read_text(encoding="utf-8")
    assert pipeline.read_source_map(book_dir)["c02"] == {}


# ---------------------------------------------------------------------------
# 全书与单章生成
# ---------------------------------------------------------------------------


def test_generate_book_requires_outline_and_materials(workspace: Path, monkeypatch) -> None:
    book_id, _ = _create_book(workspace)
    with pytest.raises(ValueError, match="请先生成大纲"):
        pipeline.generate_book(workspace, book_id)

    book_id2, _ = _create_book(workspace, toc=_toc_two())
    monkeypatch.setattr(pipeline.material_lib, "collect_sources", lambda ws, scope: [])
    with pytest.raises(ValueError, match="没有可用素材"):
        pipeline.generate_book(workspace, book_id2)


def test_generate_book_happy_path_and_source_map(workspace: Path, monkeypatch) -> None:
    book_id, book_dir = _create_book(workspace, toc=_toc_two())
    prompts: list[str] = []

    def fake_llm(prompt, **kwargs):
        prompts.append(prompt)
        if "章节：第二章" in prompt:
            return "# 第二章\n\n内容二 [^9]\n\n[^9]: Notes/none.md · 小节"
        return "# 第一章\n\n内容一 [^1]\n\n[^1]: Notes/AI/rag.md · 小节"

    monkeypatch.setattr(pipeline, "call_llm_raw", fake_llm)
    progress: list[tuple[float, str]] = []
    result = pipeline.generate_book(workspace, book_id, progress_cb=lambda p, m: progress.append((p, m)))

    assert result == {"status": "review", "generated": 2, "failed_items": []}
    assert sorted(p.name for p in (book_dir / "chapters").glob("*.md")) == ["001-c01.md", "002-c02.md"]
    first = models.parse_chapter_file(book_dir / "chapters" / "001-c01.md")
    assert first["status"] == "draft"
    assert "[^1]" in first["content"]
    source_map = pipeline.read_source_map(book_dir)
    assert source_map["c01"]["1"]["file_path"] == "Notes/AI/rag.md"
    assert source_map["c02"] == {}

    manifest = store.get_book(workspace, book_id)
    assert manifest["status"] == "review"
    assert [entry["status"] for entry in manifest["toc"]] == ["done", "done"]
    state = pipeline.read_state(book_dir)
    assert state["stage"] == "review"
    assert state["status"] == "done"
    assert state["failed_items"] == []
    assert state["progress"] == 1.0
    assert len(prompts) == 2
    assert progress[-1] == (1.0, "全书生成完成，等待审校")


def test_generate_book_resumes_existing_chapters(workspace: Path, monkeypatch) -> None:
    book_id, book_dir = _create_book(workspace, toc=_toc_two())
    stored = json.loads((book_dir / "book.json").read_text(encoding="utf-8"))
    stored["toc"][0]["status"] = "done"
    (book_dir / "book.json").write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")
    chapters_dir = book_dir / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    (chapters_dir / "001-c01.md").write_text(
        "---\nchapter_id: c01\norder: 1\ntitle: 第一章\nstatus: draft\n---\n\n# 第一章\n\n已存在正文",
        encoding="utf-8",
    )
    calls: list[str] = []

    def fake_llm(prompt, **kwargs):
        calls.append(prompt)
        return "# 第二章\n\n补写正文"

    monkeypatch.setattr(pipeline, "call_llm_raw", fake_llm)
    result = pipeline.generate_book(workspace, book_id)

    assert result["status"] == "review"
    assert len(calls) == 1
    assert "已存在正文" in calls[0]
    assert (chapters_dir / "002-c02.md").is_file()


def test_generate_book_records_failed_chapter(workspace: Path, monkeypatch) -> None:
    book_id, book_dir = _create_book(workspace, toc=_toc_two())

    def fake_llm(prompt, **kwargs):
        if "章节：第二章" in prompt:
            raise RuntimeError("boom")
        return "# 第一章\n\n内容一"

    monkeypatch.setattr(pipeline, "call_llm_raw", fake_llm)
    result = pipeline.generate_book(workspace, book_id)

    assert result["status"] == "review"
    assert len(result["failed_items"]) == 1
    assert result["failed_items"][0]["chapter_id"] == "c02"
    assert "boom" in result["failed_items"][0]["message"]
    state = pipeline.read_state(book_dir)
    assert state["status"] == "failed"
    assert state["failed_items"][0]["chapter_id"] == "c02"
    manifest = store.get_book(workspace, book_id)
    assert [entry["status"] for entry in manifest["toc"]] == ["done", "failed"]


def test_generate_book_cancel_pauses_and_saves_toc(workspace: Path, monkeypatch) -> None:
    book_id, book_dir = _create_book(workspace, toc=_toc_two())
    cancel_event = threading.Event()

    def fake_llm(prompt, **kwargs):
        cancel_event.set()
        return "# 第一章\n\n内容一"

    monkeypatch.setattr(pipeline, "call_llm_raw", fake_llm)
    result = pipeline.generate_book(workspace, book_id, cancel_event=cancel_event)

    assert result == {"status": "paused", "generated": 1, "failed_items": []}
    assert not (book_dir / "chapters" / "002-c02.md").exists()
    manifest = store.get_book(workspace, book_id)
    assert manifest["status"] == "paused"
    assert [entry["status"] for entry in manifest["toc"]] == ["done", "pending"]
    state = pipeline.read_state(book_dir)
    assert state["stage"] == "writing"
    assert state["status"] == "paused"
    assert state["progress"] == 0.5


def test_generate_chapter_uses_previous_summary_and_saves(workspace: Path, monkeypatch) -> None:
    book_id, book_dir = _create_book(workspace, toc=_toc_two(), style_bible="")
    chapters_dir = book_dir / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    (chapters_dir / "001-c01.md").write_text(
        "---\nchapter_id: c01\norder: 1\ntitle: 第一章\n---\n\n# 第一章\n\n前章正文内容",
        encoding="utf-8",
    )
    captured = {}

    def fake_build_style(manifest, progress_cb=None):
        return "风格规范"

    def fake_compose(ws, manifest, entry, materials, style_bible, prev_summary):
        captured["entry"] = entry["id"]
        captured["style"] = style_bible
        captured["prev"] = prev_summary
        return "# 第二章\n\n新内容", {}, []

    monkeypatch.setattr(pipeline, "_build_style_bible", fake_build_style)
    monkeypatch.setattr(pipeline, "_compose_chapter", fake_compose)
    progress: list[str] = []
    result = pipeline.generate_chapter(workspace, book_id, "c02", progress_cb=lambda p, m: progress.append(m))

    assert result == {"status": "done", "chapter_id": "c02"}
    assert captured == {"entry": "c02", "style": "风格规范", "prev": "# 第一章 前章正文内容"}
    assert progress == ["章节已生成：第二章"]
    manifest = store.get_book(workspace, book_id)
    assert manifest["status"] == "review"
    assert manifest["style_bible"] == "风格规范"
    assert [entry["status"] for entry in manifest["toc"]] == ["draft", "done"]
    assert pipeline.read_state(book_dir)["status"] == "done"


def test_generate_chapter_rejects_unknown_chapter(workspace: Path) -> None:
    book_id, _ = _create_book(workspace, toc=_toc_two())
    with pytest.raises(ValueError, match="章节不在大纲中"):
        pipeline.generate_chapter(workspace, book_id, "c99")


def test_generate_chapter_requires_materials(workspace: Path, monkeypatch) -> None:
    book_id, _ = _create_book(workspace, toc=_toc_two())
    monkeypatch.setattr(pipeline.material_lib, "collect_sources", lambda ws, scope: [])
    with pytest.raises(ValueError, match="没有可用素材"):
        pipeline.generate_chapter(workspace, book_id, "c01")


# ---------------------------------------------------------------------------
# 人工大纲 / 失败标记 / 状态查询
# ---------------------------------------------------------------------------


def test_save_outline_normalizes_and_keeps_refs(workspace: Path) -> None:
    book_id, _ = _create_book(workspace)
    with pytest.raises(ValueError, match="大纲不能为空"):
        pipeline.save_outline(workspace, book_id, [])
    with pytest.raises(ValueError, match="大纲没有有效章节"):
        pipeline.save_outline(workspace, book_id, [{"title": ""}])

    toc = pipeline.save_outline(
        workspace,
        book_id,
        [{"id": "c01", "title": "手工章", "source_refs": ["Anything.md"], "estimated_words": 1500}],
    )
    assert toc[0]["id"] == "c01"
    assert toc[0]["source_refs"] == ["Anything.md"]
    manifest = store.get_book(workspace, book_id)
    assert manifest["status"] == "draft"
    assert manifest["toc"][0]["title"] == "手工章"
    assert pipeline.read_state(workspace / "books" / book_id)["stage"] == "outline"


def test_save_outline_preserves_in_progress_statuses(workspace: Path) -> None:
    book_id, book_dir = _create_book(workspace)
    stored = json.loads((book_dir / "book.json").read_text(encoding="utf-8"))
    for status in ("review", "published"):
        stored["status"] = status
        (book_dir / "book.json").write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")
        pipeline.save_outline(workspace, book_id, [{"id": "c01", "title": "章"}])
        assert store.get_book(workspace, book_id)["status"] == status


def test_mark_failed_and_get_status(workspace: Path) -> None:
    book_id, book_dir = _create_book(workspace, toc=_toc_two())
    pipeline.mark_failed(workspace, book_id, "outline", "x" * 600)
    state = pipeline.read_state(book_dir)
    assert state["stage"] == "outline"
    assert state["status"] == "failed"
    assert len(state["error"]) == 500

    missing_id = "b_not_there"
    pipeline.mark_failed(workspace, missing_id, "writing", "noop")
    assert not (workspace / "books" / missing_id).exists()

    event = pipeline.start_run(book_id)
    try:
        status = pipeline.get_status(workspace, book_id)
        assert status["book_id"] == book_id
        assert status["running"] is True
        assert status["status"] == "draft"
        assert [entry["id"] for entry in status["toc"]] == ["c01", "c02"]
        assert status["state"]["stage"] == "outline"
    finally:
        pipeline.finish_run(book_id)
    assert pipeline.get_status(workspace, book_id)["running"] is False


def test_generate_book_skips_only_done_and_regenerates_failed_with_old_file(workspace: Path, monkeypatch) -> None:
    toc = _toc_two()
    toc[0]["status"] = "done"
    toc[1]["status"] = "failed"
    book_id, book_dir = _create_book(workspace, toc=toc)
    ch_dir = book_dir / "chapters"
    ch_dir.mkdir(parents=True, exist_ok=True)
    (ch_dir / "001-c01.md").write_text(
        "---\nchapter_id: c01\norder: 1\ntitle: 第一章\nstatus: done\n---\n\n# 第一章\n\n已完成的第一章正文，绝不可重写。",
        encoding="utf-8",
    )
    (ch_dir / "002-c02.md").write_text(
        "---\nchapter_id: c02\norder: 2\ntitle: 第二章\nstatus: draft\n---\n\n# 第二章\n\n失败前残留的第二章旧正文。",
        encoding="utf-8",
    )
    c01_mtime = (ch_dir / "001-c01.md").stat().st_mtime_ns
    calls: list[str] = []

    def fake_llm(prompt, **kwargs):
        calls.append(prompt)
        assert "第二章" in prompt, f"done chapter c01 must not be regenerated: {prompt[:80]}"
        return "# 第二章\n\n第二章全新补写正文内容，字数充足。"

    monkeypatch.setattr(pipeline, "call_llm_raw", fake_llm)
    result = pipeline.generate_book(workspace, book_id)

    assert result["status"] == "review"
    assert len(calls) == 1
    assert (ch_dir / "001-c01.md").stat().st_mtime_ns == c01_mtime
    assert "已完成的第一章正文" in (ch_dir / "001-c01.md").read_text(encoding="utf-8")
    c02_text = (ch_dir / "002-c02.md").read_text(encoding="utf-8")
    assert "全新补写正文内容" in c02_text and "残留" not in c02_text


def test_generate_chapter_backup_atomic_and_failure_keeps_old_draft(workspace: Path, monkeypatch) -> None:
    import time

    toc = _toc_two()
    book_id, book_dir = _create_book(workspace, toc=toc)
    ch_dir = book_dir / "chapters"
    ch_dir.mkdir(parents=True, exist_ok=True)
    (ch_dir / "001-c01.md").write_text(
        "---\nchapter_id: c01\norder: 1\ntitle: 第一章\nstatus: draft\n---\n\n# 第一章\n\n旧版章节原稿内容，必须保留在备份里。",
        encoding="utf-8",
    )

    monkeypatch.setattr(pipeline, "call_llm_raw", lambda *_a, **_kw: "# 第一章\n\n第一版新正文内容，结构完整且非空。")
    r1 = pipeline.generate_chapter(workspace, book_id, "c01")
    assert r1["status"] == "done"
    ch_file = ch_dir / "001-c01.md"
    assert "第一版新正文内容" in ch_file.read_text(encoding="utf-8")

    backup_dir = workspace / ".noteai" / "book_backups" / book_id
    backups = sorted(backup_dir.glob("*.md"))
    assert len(backups) == 1
    assert "旧版章节原稿内容" in backups[0].read_text(encoding="utf-8")
    assert "books/" not in str(backup_dir) and backup_dir.is_dir()

    # 第二次成功重写：再产生一份新备份，且备份内容是第一版新正文
    time.sleep(0.01)
    monkeypatch.setattr(pipeline, "call_llm_raw", lambda *_a, **_kw: "# 第一章\n\n第二版新正文内容，更新迭代版本。")
    pipeline.generate_chapter(workspace, book_id, "c01")
    backups2 = sorted(backup_dir.glob("*.md"))
    assert len(backups2) == 2

    # 失败时：旧正文不被覆盖、manifest 标 failed、state 标 failed 且含 failed_items
    def failing_llm(*_a, **_kw):
        raise RuntimeError("LLM service timeout")

    monkeypatch.setattr(pipeline, "call_llm_raw", failing_llm)
    before_content = ch_file.read_text(encoding="utf-8")
    with pytest.raises(RuntimeError, match="LLM service timeout"):
        pipeline.generate_chapter(workspace, book_id, "c01")

    assert ch_file.read_text(encoding="utf-8") == before_content
    manifest = json.loads((book_dir / "book.json").read_text(encoding="utf-8"))
    assert manifest["toc"][0]["status"] == "failed"
    st = pipeline.read_state(book_dir)
    assert st["status"] == "failed"
    assert st.get("failed_items") and st["failed_items"][-1]["chapter_id"] == "c01"
    assert store.get_book(workspace, book_id)["toc"][0]["status"] == "failed"
    # 失败后生成数目录外备份目录也不进 RAG/素材目录
    assert ".noteai" in backup_dir.relative_to(workspace).parts


def test_generate_chapter_rejects_empty_body_without_touching_old_file(workspace: Path, monkeypatch) -> None:
    book_id, book_dir = _create_book(workspace, toc=_toc_two())
    ch_dir = book_dir / "chapters"
    ch_dir.mkdir(parents=True, exist_ok=True)
    old_text = "---\nchapter_id: c01\norder: 1\ntitle: 第一章\nstatus: done\n---\n\n# 第一章\n\n原有完整正文内容。"
    (ch_dir / "001-c01.md").write_text(old_text, encoding="utf-8")
    monkeypatch.setattr(pipeline, "_compose_chapter", lambda *_a, **_kw: ("   ", {}, {}))
    with pytest.raises(ValueError, match="正文|为空"):
        pipeline.generate_chapter(workspace, book_id, "c01")
    assert (ch_dir / "001-c01.md").read_text(encoding="utf-8") == old_text


def test_save_outline_preserves_status_order_and_backs_up_removed(workspace: Path) -> None:
    toc = _toc_two()
    toc[0]["status"] = "done"
    toc[1]["status"] = "done"
    toc.append(
        {
            "id": "c03",
            "order": 3,
            "title": "第三章",
            "status": "done",
            "summary": "",
            "estimated_words": 1500,
            "source_refs": [],
        }
    )
    book_id, book_dir = _create_book(workspace, toc=toc)
    ch_dir = book_dir / "chapters"
    ch_dir.mkdir(parents=True, exist_ok=True)
    for order, cid in ((1, "c01"), (2, "c02"), (3, "c03")):
        (ch_dir / f"{order:03d}-{cid}.md").write_text(
            f"---\nchapter_id: {cid}\norder: {order}\ntitle: 第{cid}章\nstatus: draft\n---\n\n# 标题\n\n第 {cid} 章的正文内容保留不动。",
            encoding="utf-8",
        )

    edited = [
        {"id": "c02", "title": "第二章改标题", "summary": "深入", "estimated_words": 2000, "source_refs": []},
        {"id": "", "title": "全新插入章", "estimated_words": 1500},
        {"id": "c01", "title": "第一章改标题", "summary": "引入", "estimated_words": 2000},
        # 故意省略 c03 → 删除其目录项但旧文件应移入备份而非物理删除
    ]
    normalized = pipeline.save_outline(workspace, book_id, edited)

    assert [e["order"] for e in normalized] == [1, 2, 3]
    ids = [e["id"] for e in normalized]
    assert len(set(ids)) == 3
    assert ids[0] == "c02" and ids[2] == "c01" and ids[1] not in {"c01", "c02", "c03"}
    assert normalized[0]["status"] == "done" and normalized[2]["status"] == "done"
    assert normalized[1]["status"] == "pending"

    got = store.get_book(workspace, book_id)
    assert [e["id"] for e in got["toc"]] == ids
    assert [e["title"] for e in got["toc"]][0] == "第二章改标题"

    # c03 文件不再出现在目录与 chapters 目录，但被移动到备份目录可找回
    assert not (ch_dir / "003-c03.md").exists()
    backups_root = workspace / ".noteai" / "book_backups" / book_id
    moved = list(backups_root.rglob("*.md"))
    assert any(
        "第 c03 章的正文" in p.read_text(encoding="utf-8") or "c03 的正文" in p.read_text(encoding="utf-8")
        for p in moved
    ), moved
