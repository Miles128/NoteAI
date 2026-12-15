"""单元测试：书籍审校（P2）与 Markdown 导出（P4）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sidecar.books import export, models, pipeline, review, store

from config import config


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    (ws / "Notes" / "AI").mkdir(parents=True)
    (ws / "Notes" / "AI" / "rag.md").write_text("# RAG\n\n混合检索结合向量与关键词。\n", encoding="utf-8")
    previous = config.workspace_path
    config.workspace_path = str(ws)
    yield ws
    config.workspace_path = previous


def _setup_book(
    workspace: Path,
    toc: list[dict],
    *,
    title: str = "测试书",
    subtitle: str = "",
    target_words: int = 4000,
) -> tuple[str, Path]:
    manifest = store.create_book(
        workspace,
        title=title,
        subtitle=subtitle,
        target_words=target_words,
    )
    book_id = manifest["id"]
    book_dir = workspace / "books" / book_id
    stored = json.loads((book_dir / "book.json").read_text(encoding="utf-8"))
    stored["toc"] = toc
    (book_dir / "book.json").write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")
    return book_id, book_dir


def _add_chapter(
    book_dir: Path,
    *,
    chapter_id: str,
    order: int,
    title: str,
    body: str,
    status: str = "draft",
) -> Path:
    path = book_dir / "chapters" / f"{order:03d}-{chapter_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\nbook_id: {book_dir.name}\nchapter_id: {chapter_id}\norder: {order}\n"
        f"title: {title}\nstatus: {status}\n---\n\n{body}",
        encoding="utf-8",
    )
    return path


def _toc_entry(chapter_id: str, title: str, order: int, estimated_words: int = 0) -> dict:
    return {
        "id": chapter_id,
        "order": order,
        "title": title,
        "summary": "",
        "objectives": [],
        "estimated_words": estimated_words,
        "source_refs": [],
    }


# ---------------------------------------------------------------------------
# review 基础工具
# ---------------------------------------------------------------------------


def test_read_review_handles_missing_and_corrupt(tmp_path: Path) -> None:
    book_dir = tmp_path / "book"
    book_dir.mkdir()
    assert review.read_review(book_dir) == {}
    (book_dir / review.REVIEW_FILENAME).write_text("{bad", encoding="utf-8")
    assert review.read_review(book_dir) == {}
    (book_dir / review.REVIEW_FILENAME).write_text("[]", encoding="utf-8")
    assert review.read_review(book_dir) == {}


def test_normalize_text_and_shingles() -> None:
    assert review._normalize_text(" a \n b\t c ") == "abc"
    assert review._shingles("") == set()
    assert review._shingles("短文本") == {"短文本"}
    shingles = review._shingles("abcdefghij", size=4)
    assert len(shingles) == 7
    assert "abcd" in shingles
    assert "efgh" in shingles


def test_duplicate_ratio_picks_worst_source() -> None:
    body = "混合检索结合向量与关键词，提升召回质量。" * 3
    sources = [
        {"path": "Notes/low.md", "content": "完全不相关的一段内容。"},
        {"path": "Notes/high.md", "content": body},
    ]
    ratio, path = review._duplicate_ratio(body, sources)
    assert ratio == 1.0
    assert path == "Notes/high.md"
    assert review._duplicate_ratio("", sources) == (0.0, "")


def test_check_citations_counts_unique_footnotes(workspace: Path) -> None:
    exists_map = {"1": {"file_path": "Notes/AI/rag.md"}}

    body = "结论 [^1]。\n\n[^1]: Notes/AI/rag.md · 小节"
    assert review._check_citations(body, workspace, exists_map) == (1, 1, [])

    # 定义路径无效
    bad = "结论 [^1]。\n\n[^1]: Notes/missing.md · 小节"
    assert review._check_citations(bad, workspace, exists_map) == (1, 0, ["Notes/missing.md"])

    # 只有正文标记时回退 source_map
    marker_only = "结论 [^1]。"
    assert review._check_citations(marker_only, workspace, exists_map) == (1, 1, [])
    assert review._check_citations(marker_only, workspace, {}) == (1, 0, ["[^1]"])

    # 没有任何引用
    assert review._check_citations("正文", workspace, {}) == (0, 0, [])


# ---------------------------------------------------------------------------
# build_review
# ---------------------------------------------------------------------------


def test_build_review_flags_missing_chapter_and_blocks_publish(workspace: Path) -> None:
    book_id, book_dir = _setup_book(
        workspace,
        [_toc_entry("c01", "第一章", 1, 400), _toc_entry("c02", "第二章", 2, 400)],
    )
    _add_chapter(book_dir, chapter_id="c01", order=1, title="第一章", body="# 第一章\n\n" + "内容" * 200)

    payload = review.build_review(workspace, book_id)

    summary = payload["summary"]
    assert summary["chapter_count"] == 2
    assert summary["written"] == 1
    assert summary["errors"] == 1
    assert summary["publishable"] is False
    assert summary["word_count"] > 0
    codes = [item["code"] for item in payload["items"]]
    assert codes == ["missing_chapter"]
    item = payload["items"][0]
    assert item["level"] == "error"
    assert item["chapter_id"] == "c02"
    assert "第二章" in item["message"]
    assert review.read_review(book_dir)["summary"] == summary
    assert review.read_review(book_dir)["book_id"] == book_id


def test_build_review_warns_on_short_deviation_duplicate_and_bad_citation(workspace: Path) -> None:
    source_text = "混合检索结合向量与关键词提升召回质量。" * 5
    (workspace / "Notes" / "AI" / "rag.md").write_text("# RAG\n\n" + source_text, encoding="utf-8")
    book_id, book_dir = _setup_book(workspace, [_toc_entry("c01", "第一章", 1, 5000)])
    _add_chapter(
        book_dir,
        chapter_id="c01",
        order=1,
        title="第一章",
        body="# 第一章\n\n" + source_text + "\n\n引用 [^1]。\n\n[^1]: Notes/AI/missing.md · 小节",
    )
    pipeline._write_source_map(book_dir, {"c01": {"1": {"file_path": "Notes/AI/missing.md"}}})

    payload = review.build_review(workspace, book_id)
    codes = {item["code"] for item in payload["items"]}
    assert {"short_chapter", "word_deviation", "unresolved_citation", "duplicate_source"} <= codes
    summary = payload["summary"]
    assert summary["citation_total"] == 1
    assert summary["citation_resolved"] == 0
    assert summary["errors"] == 1
    assert summary["warnings"] >= 3
    assert summary["publishable"] is False


def test_build_review_warnings_still_publishable(workspace: Path) -> None:
    book_id, book_dir = _setup_book(workspace, [_toc_entry("c01", "第一章", 1, 1000)])
    _add_chapter(book_dir, chapter_id="c01", order=1, title="第一章", body="# 第一章\n\n短正文")

    payload = review.build_review(workspace, book_id)
    assert payload["summary"]["errors"] == 0
    assert payload["summary"]["warnings"] == 2  # short_chapter + word_deviation
    assert payload["summary"]["publishable"] is True


# ---------------------------------------------------------------------------
# publish_book
# ---------------------------------------------------------------------------


def test_publish_book_requires_passing_review(workspace: Path) -> None:
    book_id, book_dir = _setup_book(workspace, [_toc_entry("c01", "第一章", 1)])
    _add_chapter(
        book_dir, chapter_id="c01", order=1, title="第一章", body="# 第一章\n\n内容 [^1]\n\n[^1]: Notes/none.md"
    )
    result = review.publish_book(workspace, book_id)
    assert result["success"] is False
    assert "审校未通过" in result["message"]
    assert result["review"]["summary"]["publishable"] is False
    assert store.get_book(workspace, book_id)["status"] == "draft"


def test_publish_book_marks_chapters_and_manifest_published(workspace: Path) -> None:
    book_id, book_dir = _setup_book(workspace, [_toc_entry("c01", "第一章", 1, 400)])
    chapter_path = _add_chapter(
        book_dir,
        chapter_id="c01",
        order=1,
        title="第一章",
        body="# 第一章\n\n" + "有效正文内容" * 80 + " [^1]\n\n[^1]: Notes/AI/rag.md · 小节",
    )
    pipeline._write_source_map(book_dir, {"c01": {"1": {"file_path": "Notes/AI/rag.md"}}})

    result = review.publish_book(workspace, book_id)

    assert result["success"] is True
    assert result["published"] is True
    assert result["review"]["summary"]["publishable"] is True
    chapter = models.parse_chapter_file(chapter_path)
    assert chapter["status"] == "published"
    manifest = store.get_book(workspace, book_id)
    assert manifest["status"] == "published"
    state = pipeline.read_state(book_dir)
    assert state["stage"] == "published"
    assert state["status"] == "done"
    assert state["progress"] == 1.0
    assert state["current_chapter"] == ""

    again = review.publish_book(workspace, book_id)
    assert again["success"] is True
    assert again["already_published"] is True
    assert "review" in again


def test_publish_book_missing_raises(workspace: Path) -> None:
    with pytest.raises(FileNotFoundError):
        review.publish_book(workspace, "b_missing")


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------


def test_strip_leading_title() -> None:
    assert export._strip_leading_title("# 标题\n\n正文") == "正文"
    assert export._strip_leading_title("\n\n# 标题\n正文") == "正文"
    assert export._strip_leading_title("无标题正文") == "无标题正文"
    assert export._strip_leading_title("# 标题\n## 小节\n内容") == "## 小节\n内容"


def test_rewrite_footnotes_renumbers_across_chapters() -> None:
    counter = [0]
    body1 = "甲 [^2] 乙 [^1] 丙 [^9]\n\n[^1]: 来源A\n[^2]: 来源B\n[^7]: 孤立定义"
    rewritten1, defs1 = export._rewrite_footnotes(body1, counter)
    assert rewritten1 == "甲 [^1] 乙 [^2] 丙"
    assert defs1 == ["[^1]: 来源B", "[^2]: 来源A"]
    assert counter == [2]

    body2 = "丁 [^1]\n\n[^1]: 来源C"
    rewritten2, defs2 = export._rewrite_footnotes(body2, counter)
    assert rewritten2 == "丁 [^3]"
    assert defs2 == ["[^3]: 来源C"]
    assert counter == [3]


def test_export_markdown_writes_merged_file_with_global_footnotes(workspace: Path) -> None:
    toc = [_toc_entry("c01", "第一章", 1), _toc_entry("c02", "第二章", 2)]
    book_id, book_dir = _setup_book(workspace, toc, title="测试: 书?", subtitle="副标题")
    _add_chapter(
        book_dir,
        chapter_id="c01",
        order=1,
        title="第一章",
        body="# 第一章\n\n甲结论 [^1]\n\n[^1]: 来源A",
    )
    _add_chapter(
        book_dir,
        chapter_id="c02",
        order=2,
        title="第二章",
        body="# 第二章\n\n乙结论 [^1]\n\n[^1]: 来源B",
    )

    result = export.export_markdown(workspace, book_id)

    filename = models.sanitize_title("测试: 书?") + ".md"
    target = book_dir / "exports" / filename
    assert filename == "测试 书.md"
    assert Path(result["absolute_path"]) == target
    assert result["file_path"] == f"books/{book_id}/exports/{filename}"
    assert result["chapter_count"] == 2
    assert result["word_count"] > 0

    text = target.read_text(encoding="utf-8")
    assert text.startswith("# 测试 书\n\n> 副标题\n\n> 2 章 · 约 ")
    assert "## 目录\n\n1. 第一章\n\n2. 第二章" in text
    assert "## 1. 第一章\n\n甲结论 [^1]" in text
    assert "## 2. 第二章\n\n乙结论 [^2]" in text
    assert "[^1]: 来源A" in text
    assert "[^2]: 来源B" in text
    # 章节自带 H1 不应重复出现在合并正文中
    assert text.count("# 第一章") == 0
    assert text.count("## 1. 第一章") == 1


def test_export_markdown_skips_empty_chapters_and_keeps_continuous_numbering(workspace: Path) -> None:
    toc = [_toc_entry("c01", "空章", 1), _toc_entry("c02", "实章", 2)]
    book_id, book_dir = _setup_book(workspace, toc, title="编号")
    _add_chapter(book_dir, chapter_id="c01", order=1, title="空章", body="   ")
    _add_chapter(book_dir, chapter_id="c02", order=2, title="实章", body="# 实章\n\n正文")

    result = export.export_markdown(workspace, book_id)
    text = (book_dir / "exports" / "编号.md").read_text(encoding="utf-8")
    assert result["chapter_count"] == 1
    assert "1. 实章" in text
    assert "## 1. 实章" in text
    assert "2. 实章" not in text


def test_export_markdown_without_chapters_raises(workspace: Path) -> None:
    book_id, book_dir = _setup_book(workspace, [])
    with pytest.raises(ValueError, match="还没有可导出的章节"):
        export.export_markdown(workspace, book_id)

    _add_chapter(book_dir, chapter_id="c01", order=1, title="空章", body="  ")
    stored = json.loads((book_dir / "book.json").read_text(encoding="utf-8"))
    stored["toc"] = [_toc_entry("c01", "空章", 1)]
    (book_dir / "book.json").write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="还没有可导出的章节"):
        export.export_markdown(workspace, book_id)
