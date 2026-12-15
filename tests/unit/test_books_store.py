"""单元测试：书籍领域模型与 books/ 目录静态存储（P0）。"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from sidecar.books import models, store

from config import config


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "Notes").mkdir()
    previous = config.workspace_path
    config.workspace_path = str(ws)
    yield ws
    config.workspace_path = previous


def _write_chapter(book_dir: Path, filename: str, text: str) -> Path:
    path = book_dir / "chapters" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("raw", ["", "   ", "../x", "a/b", "a b", "x" * 65])
def test_normalize_book_id_rejects_invalid(raw: str) -> None:
    with pytest.raises(ValueError):
        models.normalize_book_id(raw)


def test_normalize_book_id_accepts_safe_ids() -> None:
    assert models.normalize_book_id("  b_abc-123 ") == "b_abc-123"


def test_sanitize_title_strips_illegal_and_truncates() -> None:
    assert models.sanitize_title("  Hello: World?  ") == "Hello World"
    assert models.sanitize_title("机器学习（入门）") == "机器学习（入门）"
    assert len(models.sanitize_title("a" * 120)) == 80
    assert models.sanitize_title("???") == ""


def test_chapter_metadata_fallbacks(tmp_path: Path) -> None:
    path = tmp_path / "003-deep.md"
    assert models.chapter_order_from_path(path, {"order": "7"}) == 7
    assert models.chapter_order_from_path(path, {"order": "bad"}) == 3
    assert models.chapter_order_from_path(tmp_path / "intro.md", None) == 0
    assert models.chapter_id_from_path(path, {"chapter_id": "custom"}) == "custom"
    assert models.chapter_id_from_path(path, None) == "003-deep"
    assert models.chapter_title_from_content(path, None, "no heading") == "003-deep"
    assert models.chapter_title_from_content(path, None, "\n# 标题\n正文") == "标题"


def test_parse_chapter_file_reads_frontmatter_and_body(tmp_path: Path) -> None:
    path = tmp_path / "001-intro.md"
    path.write_text(
        "---\nchapter_id: c01\ntitle: 第一章\norder: 2\nstatus: review\n---\n\n# 正文标题\n\n内容。\n",
        encoding="utf-8",
    )
    chapter = models.parse_chapter_file(path)
    assert chapter == {
        "id": "c01",
        "title": "第一章",
        "order": 2,
        "path": "001-intro.md",
        "status": "review",
        "content": "# 正文标题\n\n内容。",
    }


def test_build_manifest_defaults() -> None:
    manifest = models.build_manifest("b_1", "书名")
    assert manifest["schema_version"] == 1
    assert manifest["status"] == "draft"
    assert manifest["target_words"] == 30000
    assert manifest["source_scope"] == {"topics": [], "tags": [], "files": [], "use_surveys": True}
    assert manifest["toc"] == []
    assert manifest["updated_at"] == manifest["created_at"]


def test_normalize_manifest_sanitizes_invalid_status_and_fills_defaults() -> None:
    raw = {"status": "weird", "title": "保留标题", "created_at": "2026-01-01T00:00:00Z"}
    manifest = models.normalize_manifest(raw, "b_1", "回退标题")
    assert manifest["id"] == "b_1"
    assert manifest["title"] == "保留标题"
    assert manifest["status"] == "draft"
    assert manifest["created_at"] == "2026-01-01T00:00:00Z"
    assert manifest["updated_at"] == "2026-01-01T00:00:00Z"
    assert manifest["toc"] == []

    fallback = models.normalize_manifest(None, "b_2", "回退标题")
    assert fallback["title"] == "回退标题"
    assert fallback["status"] == "draft"


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------


def test_create_book_sets_up_directories_and_manifest(workspace: Path) -> None:
    manifest = store.create_book(
        workspace,
        title="  AI 实践?  ",
        subtitle="副标题",
        audience="工程师",
        style="教材体",
        target_words=12000,
        source_scope={"topics": ["AI"], "tags": [], "files": [], "use_surveys": False},
    )
    book_dir = workspace / "books" / manifest["id"]
    assert book_dir.is_dir()
    assert (book_dir / "chapters").is_dir()
    assert (book_dir / "assets").is_dir()
    saved = json.loads((book_dir / "book.json").read_text(encoding="utf-8"))
    assert saved["title"] == "AI 实践"
    assert saved["subtitle"] == "副标题"
    assert saved["audience"] == "工程师"
    assert saved["style"] == "教材体"
    assert saved["target_words"] == 12000
    assert saved["source_scope"]["topics"] == ["AI"]
    assert saved["status"] == "draft"


def test_create_book_rejects_empty_title(workspace: Path) -> None:
    with pytest.raises(ValueError, match="书名不能为空"):
        store.create_book(workspace, title="???")


def test_list_books_empty_and_sorted(workspace: Path) -> None:
    assert store.list_books(workspace) == []

    old = store.create_book(workspace, title="旧书")
    new = store.create_book(workspace, title="新书")
    old_dir = workspace / "books" / old["id"]
    os.utime(old_dir / "book.json", (1000, 1000))

    books = store.list_books(workspace)
    assert [item["id"] for item in books] == [new["id"], old["id"]]
    assert books[0]["title"] == "新书"
    assert books[0]["chapter_count"] == 0
    assert books[0]["word_count"] == 0
    assert books[0]["has_cover"] is False

    # 无 book.json 的目录与隐藏目录都应被忽略
    (workspace / "books" / "untitled").mkdir()
    (workspace / "books" / ".hidden").mkdir()
    assert len(store.list_books(workspace)) == 2


def test_list_books_reports_cover_and_word_count(workspace: Path) -> None:
    manifest = store.create_book(workspace, title="有封面")
    book_dir = workspace / "books" / manifest["id"]
    (book_dir / "assets" / "cover.png").write_bytes(b"png")
    _write_chapter(book_dir, "001-c01.md", "# 一\n\n你好 世界\n")

    books = store.list_books(workspace)
    assert books[0]["has_cover"] is True
    assert books[0]["chapter_count"] == 1
    assert books[0]["word_count"] == len("#一你好世界")


def test_get_book_merges_pending_toc_and_chapters(workspace: Path) -> None:
    manifest = store.create_book(workspace, title="合并目录")
    book_dir = workspace / "books" / manifest["id"]
    stored = json.loads((book_dir / "book.json").read_text(encoding="utf-8"))
    stored["toc"] = [
        {
            "id": "c02",
            "order": 2,
            "title": "待生成章",
            "summary": "摘要",
            "objectives": ["目标"],
            "estimated_words": 3000,
            "status": "pending",
        },
        {
            "id": "c01",
            "order": 1,
            "title": "已写章",
            "summary": "章摘要",
            "objectives": ["目标一"],
            "estimated_words": 2500,
        },
    ]
    (book_dir / "book.json").write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")
    _write_chapter(
        book_dir,
        "001-c01.md",
        "---\nchapter_id: c01\ntitle: 原题\norder: 1\nstatus: draft\n---\n\n# 已写章\n\n正文 内容\n",
    )
    _write_chapter(book_dir, "002-extra.md", "---\nchapter_id: extra\norder: 3\n---\n\n# 额外章\n\n追加\n")

    book = store.get_book(workspace, manifest["id"])
    assert book["chapter_count"] == 2
    assert [c["id"] for c in book["chapters"]] == ["c01", "extra"]
    assert [entry["id"] for entry in book["toc"]] == ["c01", "c02", "extra"]
    first, pending, extra = book["toc"]
    assert first["title"] == "已写章"
    assert first["summary"] == "章摘要"
    assert first["path"] == "001-c01.md"
    assert first["status"] == "draft"
    assert pending["path"] is None
    assert pending["status"] == "pending"
    assert pending["estimated_words"] == 3000
    assert extra["path"] == "002-extra.md"
    assert book["word_count"] == len("#已写章正文内容") + len("#额外章追加")


def test_get_book_missing_or_invalid_id(workspace: Path) -> None:
    with pytest.raises(FileNotFoundError):
        store.get_book(workspace, "b_missing")
    with pytest.raises(ValueError):
        store.get_book(workspace, "../escape")


def test_get_book_survives_corrupt_manifest(workspace: Path) -> None:
    manifest = store.create_book(workspace, title="损坏")
    book_dir = workspace / "books" / manifest["id"]
    (book_dir / "book.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        store.get_book(workspace, manifest["id"])
    assert store.list_books(workspace) == []


def test_get_chapter_navigation_and_lookup(workspace: Path) -> None:
    manifest = store.create_book(workspace, title="导航")
    book_dir = workspace / "books" / manifest["id"]
    _write_chapter(book_dir, "002-b.md", "---\nchapter_id: b\norder: 2\ntitle: 乙\n---\n\n乙文")
    _write_chapter(book_dir, "001-a.md", "---\nchapter_id: a\norder: 1\ntitle: 甲\n---\n\n甲文")
    _write_chapter(book_dir, "003-c.md", "---\nchapter_id: c\norder: 3\ntitle: 丙\n---\n\n丙文")

    first = store.get_chapter(workspace, manifest["id"], "a")
    assert first["chapter"]["title"] == "甲"
    assert first["prev_id"] is None
    assert first["next_id"] == "b"

    middle = store.get_chapter(workspace, manifest["id"], "b")
    assert middle["prev_id"] == "a"
    assert middle["next_id"] == "c"

    by_filename = store.get_chapter(workspace, manifest["id"], "003-c.md")
    assert by_filename["chapter"]["id"] == "c"
    assert by_filename["prev_id"] == "b"
    assert by_filename["next_id"] is None

    with pytest.raises(FileNotFoundError):
        store.get_chapter(workspace, manifest["id"], "missing")


def test_books_root_respects_configured_folder(workspace: Path) -> None:
    assert store.books_root(workspace) == workspace / config.BOOKS_FOLDER
    custom = Path(workspace) / "custom-books"
    previous = config.BOOKS_FOLDER
    config.BOOKS_FOLDER = "custom-books"
    try:
        assert store.books_root(workspace) == custom
    finally:
        config.BOOKS_FOLDER = previous
