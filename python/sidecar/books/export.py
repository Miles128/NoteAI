"""书籍导出（P4）：合并 Markdown，含目录与全局重编号脚注。"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from config import config
from utils.atomic_write import atomic_write_text

from . import store
from .models import normalize_book_id, sanitize_title

_FOOTNOTE_DEF = re.compile(r"^\[\^(\d+)\]:\s*(.+)$")
_FOOTNOTE_MARKER = re.compile(r"\[\^(\d+)\]")


def _strip_leading_title(body: str) -> str:
    """去掉章节自带的 H1，合并文件统一用 `## 序号. 标题`。"""
    lines = body.splitlines()
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        if line.startswith("# "):
            return "\n".join(lines[index + 1 :]).strip()
        break
    return body.strip()


def _rewrite_footnotes(body: str, counter: list[int]) -> tuple[str, list[str]]:
    """把本章脚注按出现顺序重编号为全书连续编号。

    合并后所有章节共享一个脚注命名空间，逐章从 1 开始编号会互相覆盖。
    """
    definitions: dict[str, str] = {}
    content_lines: list[str] = []
    for line in body.splitlines():
        match = _FOOTNOTE_DEF.match(line.strip())
        if match:
            definitions[match.group(1)] = match.group(2).strip()
            continue
        content_lines.append(line)

    content = "\n".join(content_lines)
    ordered: list[str] = []
    for match in _FOOTNOTE_MARKER.finditer(content):
        number = match.group(1)
        if number in definitions and number not in ordered:
            ordered.append(number)

    mapping: dict[str, str] = {}
    for number in ordered:
        counter[0] += 1
        mapping[number] = str(counter[0])

    def _replace(match: re.Match) -> str:
        number = match.group(1)
        return f"[^{mapping[number]}]" if number in mapping else ""

    rewritten = _FOOTNOTE_MARKER.sub(_replace, content).strip()
    rewritten_defs = [f"[^{mapping[number]}]: {definitions[number]}" for number in ordered]
    return rewritten, rewritten_defs


def export_markdown(workspace: str | Path, book_id: str) -> dict:
    """导出单文件合并版 Markdown，返回文件路径与统计信息。"""
    book_id = normalize_book_id(book_id)
    book = store.get_book(workspace, book_id)
    entries = [entry for entry in (book.get("toc") or []) if entry.get("path")]
    if not entries:
        raise ValueError("这本书还没有可导出的章节")

    book_dir = Path(workspace) / config.BOOKS_FOLDER / book_id
    counter = [0]
    chapter_blocks: list[str] = []
    titles: list[str] = []
    word_count = 0

    for entry in entries:
        chapter_payload = store.get_chapter(workspace, book_id, entry["id"])
        chapter = chapter_payload.get("chapter") or {}
        body = _strip_leading_title(chapter.get("content") or "")
        if not body:
            continue
        body, footnote_defs = _rewrite_footnotes(body, counter)
        title = entry.get("title") or chapter.get("title") or entry["id"]
        index = len(chapter_blocks) + 1
        titles.append(f"{index}. {title}")
        block = f"## {index}. {title}\n\n{body}"
        if footnote_defs:
            block += "\n\n" + "\n".join(footnote_defs)
        chapter_blocks.append(block)
        word_count += len(re.sub(r"\s+", "", body))

    if not chapter_blocks:
        raise ValueError("这本书还没有可导出的章节")

    exported_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    header = [f"# {book.get('title') or book_id}"]
    subtitle = (book.get("subtitle") or "").strip()
    if subtitle:
        header.append(f"> {subtitle}")
    header.append(f"> {len(chapter_blocks)} 章 · 约 {word_count} 字 · 导出于 {exported_at}")
    header.append("## 目录")
    header.extend(titles)

    markdown = "\n\n".join(header + chapter_blocks).strip() + "\n"
    filename = (sanitize_title(book.get("title") or "") or book_id) + ".md"
    exports_dir = book_dir / "exports"
    target = exports_dir / filename
    atomic_write_text(target, markdown, mkdir_parents=True)

    rel_path = f"{config.BOOKS_FOLDER}/{book_id}/exports/{filename}"
    return {
        "book_id": book_id,
        "file_path": rel_path,
        "absolute_path": str(target),
        "chapter_count": len(chapter_blocks),
        "word_count": word_count,
    }
