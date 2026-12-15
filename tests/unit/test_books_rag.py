"""单元测试：books 在 RAG 索引层的接入（chunk 元数据标注与已发布章节扫描）。"""

from __future__ import annotations

import json
from pathlib import Path

from sidecar.rag import chunker, retriever


def test_chunker_annotates_note_metadata() -> None:
    chunks = chunker.chunk_file(
        "Notes/AI/rag.md",
        "---\ntopic: AI > RAG\ntags: [检索]\n---\n\n## 定义\n\n混合检索。\n",
    )
    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk["doc_kind"] == "note"
    assert chunk["book_id"] == ""
    assert chunk["chapter_id"] == ""
    assert chunk["chapter_order"] == ""
    assert chunk["topic"] == "AI > RAG"
    assert chunk["tags"] == ["检索"]


def test_chunker_marks_survey_by_filename_suffix() -> None:
    chunks = chunker.chunk_file("Notes/AI/主题综述.md", "## 摘要\n\n综述内容。\n")
    assert chunks and chunks[0]["doc_kind"] == "survey"

    chunks = chunker.chunk_file("wiki/AI/主题综述.md", "## 摘要\n\n综述内容。\n")
    assert chunks and chunks[0]["doc_kind"] == "survey"


def test_chunker_annotates_book_chapter_from_frontmatter() -> None:
    text = (
        "---\n"
        "book_id: b_123\n"
        "chapter_id: c02\n"
        "order: 2\n"
        "title: 第二章\n"
        "---\n\n"
        "## 小节一\n\n正文一。\n\n"
        "## 小节二\n\n正文二。\n"
    )
    chunks = chunker.chunk_file("books/b_123/chapters/002-c02.md", text)
    assert len(chunks) == 2
    for chunk in chunks:
        assert chunk["doc_kind"] == "book"
        assert chunk["book_id"] == "b_123"
        assert chunk["chapter_id"] == "c02"
        assert chunk["chapter_order"] == "2"


def test_chunker_book_path_fallbacks_without_frontmatter() -> None:
    chunks = chunker.chunk_file("books\\b_abc\\chapters\\001-intro.md", "## 正文\n\n内容。\n")
    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk["doc_kind"] == "book"
    assert chunk["book_id"] == "b_abc"
    assert chunk["chapter_id"] == "001-intro"
    assert chunk["chapter_order"] == ""

    # 无 frontmatter、路径不足以解析 book_id 时字段为空但 kind 仍为 book
    chunks = chunker.chunk_file("books/onlyfile.md", "正文。\n")
    assert chunks[0]["doc_kind"] == "book"
    assert chunks[0]["book_id"] == ""
    assert chunks[0]["chapter_id"] == "onlyfile"


def test_retriever_filters_by_doc_kinds() -> None:
    assert retriever._matches_doc_kinds({"doc_kind": "note"}, ["note", "survey"]) is True
    assert retriever._matches_doc_kinds({"doc_kind": "survey"}, ["note", "survey"]) is True
    assert retriever._matches_doc_kinds({"doc_kind": "book"}, ["note", "survey"]) is False
    assert retriever._matches_doc_kinds({}, ["note"]) is True
    assert retriever._matches_doc_kinds({"doc_kind": "book"}, None) is True
    assert retriever._matches_doc_kinds({"doc_kind": "book"}, []) is True


def _create_manifest(workspace: Path, book_id: str, status: str) -> Path:
    book_dir = workspace / "books" / book_id
    (book_dir / "chapters").mkdir(parents=True, exist_ok=True)
    (book_dir / "book.json").write_text(json.dumps({"id": book_id, "status": status}), encoding="utf-8")
    (book_dir / "chapters" / "001-c01.md").write_text("# 第一章\n\n正文。\n", encoding="utf-8")
    (book_dir / "chapters" / ".hidden.md").write_text("# 隐藏\n", encoding="utf-8")
    return book_dir


def test_scan_files_includes_only_published_book_chapters(tmp_path: Path) -> None:
    _create_manifest(tmp_path, "b_published", "published")
    _create_manifest(tmp_path, "b_review", "review")
    _create_manifest(tmp_path, "b_draft", "draft")

    files = retriever._scan_files(tmp_path)
    assert set(files) == {"books/b_published/chapters/001-c01.md"}


def test_scan_book_chapters_survives_corrupt_and_missing_files(tmp_path: Path) -> None:
    root = tmp_path / "books"
    root.mkdir()
    (root / ".hidden").mkdir()
    (root / "no_manifest").mkdir()
    (root / "no_manifest" / "chapters").mkdir()
    (root / "no_manifest" / "chapters" / "001.md").write_text("# 章节\n", encoding="utf-8")
    broken = root / "broken"
    broken.mkdir()
    (broken / "book.json").write_text("{bad json", encoding="utf-8")

    assert retriever._scan_book_chapters(tmp_path) == {}

    # 已发布但缺少 chapters 目录
    no_chapters = root / "no_chapters"
    no_chapters.mkdir()
    (no_chapters / "book.json").write_text(json.dumps({"status": "published"}), encoding="utf-8")
    assert retriever._scan_book_chapters(tmp_path) == {}
