"""书籍存储：来自工作区 ``books/`` 目录的静态读写。

目录约定::

    books/{book_id}/book.json
    books/{book_id}/chapters/*.md
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from config import config
from utils.atomic_write import atomic_write_text
from utils.logger import logger

from .models import (
    build_manifest,
    build_toc_entry,
    normalize_book_id,
    normalize_manifest,
    parse_chapter_file,
    sanitize_title,
    utc_now_iso,
)


def books_root(workspace: str | Path) -> Path:
    return Path(workspace) / config.BOOKS_FOLDER


def _book_dir(workspace: str | Path, book_id: str) -> Path:
    safe_id = normalize_book_id(book_id)
    root = books_root(workspace).resolve()
    target = (root / safe_id).resolve()
    if root not in target.parents:
        raise ValueError("书籍路径非法")
    return target


def _read_manifest(book_dir: Path, book_id: str) -> dict | None:
    manifest_path = book_dir / "book.json"
    if not manifest_path.is_file():
        return None
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("[books] 读取书籍清单失败 %s: %s", manifest_path, exc)
        return None
    if not isinstance(raw, dict):
        return None
    return normalize_manifest(raw, book_id, raw.get("title") or book_id)


def _chapter_files(book_dir: Path) -> list[Path]:
    chapters_dir = book_dir / "chapters"
    if not chapters_dir.is_dir():
        return []
    files = [p for p in chapters_dir.glob("*.md") if p.is_file() and not p.name.startswith(".")]
    return sorted(files, key=lambda p: (0, p.name))


def _collect_chapters(book_dir: Path) -> list[dict]:
    chapters: list[dict] = []
    for path in _chapter_files(book_dir):
        try:
            chapter = parse_chapter_file(path)
        except OSError as exc:
            logger.warning("[books] 读取章节失败 %s: %s", path, exc)
            continue
        chapters.append(chapter)
    chapters.sort(key=lambda c: (c["order"], c["path"]))
    return chapters


def _merge_toc(manifest: dict, chapters: list[dict]) -> list[dict]:
    by_id = {c["id"]: c for c in chapters}
    toc: list[dict] = []
    seen: set[str] = set()
    for entry in manifest.get("toc") or []:
        if not isinstance(entry, dict):
            continue
        chapter_id = str(entry.get("id") or "")
        chapter = by_id.get(chapter_id)
        if chapter is None:
            # 大纲已生成但章节尚未写盘：保留目录项，阅读器可展示「待生成」。
            if not chapter_id or not entry.get("title"):
                continue
            try:
                order = int(entry.get("order") or 0)
            except (TypeError, ValueError):
                order = 0
            toc.append(
                {
                    "id": chapter_id,
                    "title": str(entry.get("title")),
                    "order": order,
                    "path": None,
                    "summary": entry.get("summary") or "",
                    "objectives": entry.get("objectives") or [],
                    "estimated_words": entry.get("estimated_words") or 0,
                    "status": entry.get("status") or "pending",
                }
            )
            seen.add(chapter_id)
            continue
        merged = build_toc_entry(chapter)
        stored_status = entry.get("status")
        if stored_status and stored_status != "pending":
            merged["status"] = stored_status
        merged["summary"] = entry.get("summary") or ""
        merged["title"] = entry.get("title") or chapter["title"]
        merged["objectives"] = entry.get("objectives") or []
        merged["estimated_words"] = entry.get("estimated_words") or 0
        toc.append(merged)
        seen.add(chapter_id)
    for chapter in chapters:
        if chapter["id"] not in seen:
            toc.append(build_toc_entry(chapter))
    toc.sort(key=lambda item: (int(item.get("order") or 0), item.get("title") or ""))
    return toc


def _word_count(chapters: list[dict]) -> int:
    return sum(len(re.sub(r"\s+", "", c.get("content") or "")) for c in chapters)


def _book_summary(book_dir: Path, manifest: dict, chapters: list[dict]) -> dict:
    mtimes = [p.stat().st_mtime for p in _chapter_files(book_dir)]
    manifest_path = book_dir / "book.json"
    if manifest_path.is_file():
        mtimes.append(manifest_path.stat().st_mtime)
    latest = max(mtimes, default=0)
    updated_at = manifest.get("updated_at") or ""
    if latest:
        from datetime import datetime

        updated_at = datetime.fromtimestamp(latest).isoformat(timespec="seconds")
    return {
        "id": manifest["id"],
        "title": manifest.get("title") or manifest["id"],
        "subtitle": manifest.get("subtitle") or "",
        "status": manifest.get("status") or "draft",
        "chapter_count": len(chapters),
        "word_count": _word_count(chapters),
        "updated_at": updated_at,
        "has_cover": (book_dir / "assets" / "cover.png").is_file(),
    }


def list_books(workspace: str | Path) -> list[dict]:
    root = books_root(workspace)
    if not root.is_dir():
        return []
    books: list[dict] = []
    for book_dir in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not book_dir.is_dir() or book_dir.name.startswith("."):
            continue
        manifest = _read_manifest(book_dir, book_dir.name)
        if manifest is None:
            continue
        chapters = _collect_chapters(book_dir)
        books.append(_book_summary(book_dir, manifest, chapters))
    books.sort(key=lambda b: b.get("updated_at") or "", reverse=True)
    return books


def get_book(workspace: str | Path, book_id: str) -> dict:
    book_dir = _book_dir(workspace, book_id)
    manifest = _read_manifest(book_dir, book_dir.name)
    if manifest is None:
        raise FileNotFoundError("书籍不存在")
    chapters = _collect_chapters(book_dir)
    toc = _merge_toc(manifest, chapters)
    manifest["toc"] = toc
    manifest["chapters"] = [
        {
            "id": c["id"],
            "title": c["title"],
            "order": c["order"],
            "path": c["path"],
            "status": c.get("status", "draft"),
        }
        for c in chapters
    ]
    manifest["chapter_count"] = len(chapters)
    manifest["word_count"] = _word_count(chapters)
    return manifest


def get_chapter(workspace: str | Path, book_id: str, chapter_id: str) -> dict:
    book_dir = _book_dir(workspace, book_id)
    chapters = _collect_chapters(book_dir)
    target = next((c for c in chapters if c["id"] == chapter_id), None)
    if target is None:
        target = next((c for c in chapters if c["path"] == chapter_id), None)
    if target is None:
        raise FileNotFoundError("章节不存在")
    index = chapters.index(target)
    return {
        "success": True,
        "book_id": book_id,
        "chapter": target,
        "prev_id": chapters[index - 1]["id"] if index > 0 else None,
        "next_id": chapters[index + 1]["id"] if index + 1 < len(chapters) else None,
    }


def create_book(
    workspace: str | Path,
    *,
    title: str,
    subtitle: str = "",
    audience: str = "",
    style: str = "",
    target_words: int = 30000,
    source_scope: dict | None = None,
) -> dict:
    clean_title = sanitize_title(title)
    if not clean_title:
        raise ValueError("书名不能为空")
    root = books_root(workspace)
    root.mkdir(parents=True, exist_ok=True)
    book_id = f"b_{uuid.uuid4().hex[:8]}"
    book_dir = root / book_id
    book_dir.mkdir(parents=True, exist_ok=False)
    (book_dir / "chapters").mkdir()
    (book_dir / "assets").mkdir()
    manifest = build_manifest(
        book_id,
        clean_title,
        subtitle=sanitize_title(subtitle),
        audience=audience.strip()[:80],
        style=style.strip()[:80],
        target_words=target_words,
        source_scope=source_scope,
    )
    manifest["updated_at"] = utc_now_iso()
    atomic_write_text(
        book_dir / "book.json",
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        mkdir_parents=True,
    )
    logger.info("[books] 创建书籍 %s (%s)", clean_title, book_id)
    return manifest
