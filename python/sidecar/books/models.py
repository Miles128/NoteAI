"""书籍领域模型：清单结构、状态与章节解析。

P0 只负责静态书库与阅读，不涉及生成流水线。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

from utils.text_utils import parse_frontmatter

BOOK_STATUSES = {"draft", "generating", "review", "published", "paused"}
DEFAULT_BOOK_STATUS = "draft"
BOOK_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_book_id(raw: str) -> str:
    value = (raw or "").strip()
    if not BOOK_ID_PATTERN.match(value):
        raise ValueError("书籍 ID 非法")
    return value


def sanitize_title(title: str) -> str:
    cleaned = "".join(
        c
        for c in (title or "").strip()
        if c.isalnum() or c in ("_", "-", " ", "（", "）", "(", ")", "·") or "\u4e00" <= c <= "\u9fff"
    )
    cleaned = " ".join(cleaned.split())
    return cleaned[:80]


def chapter_id_from_path(path: Path, meta: dict | None) -> str:
    if meta and isinstance(meta.get("chapter_id"), str) and meta["chapter_id"].strip():
        return meta["chapter_id"].strip()
    return path.stem


def chapter_order_from_path(path: Path, meta: dict | None) -> int:
    if meta:
        raw_order = meta.get("order")
        if raw_order is not None:
            try:
                return int(raw_order)
            except (TypeError, ValueError):
                pass
    match = re.match(r"^(\d+)", path.stem)
    if match:
        return int(match.group(1))
    return 0


def chapter_title_from_content(path: Path, meta: dict | None, body: str) -> str:
    if meta and isinstance(meta.get("title"), str) and meta["title"].strip():
        return meta["title"].strip()
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return path.stem


def parse_chapter_file(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(text)
    chapter_id = chapter_id_from_path(path, meta)
    return {
        "id": chapter_id,
        "title": chapter_title_from_content(path, meta, body),
        "order": chapter_order_from_path(path, meta),
        "path": path.name,
        "status": (meta or {}).get("status", "draft"),
        "content": body.strip(),
    }


def build_manifest(
    book_id: str,
    title: str,
    *,
    subtitle: str = "",
    audience: str = "",
    style: str = "",
    target_words: int = 30000,
    source_scope: dict | None = None,
) -> dict:
    now = utc_now_iso()
    return {
        "schema_version": 1,
        "id": book_id,
        "title": title,
        "subtitle": subtitle,
        "status": DEFAULT_BOOK_STATUS,
        "audience": audience,
        "style": style,
        "target_words": int(target_words or 30000),
        "source_scope": source_scope or {"topics": [], "tags": [], "files": [], "use_surveys": True},
        "toc": [],
        "created_at": now,
        "updated_at": now,
    }


def normalize_manifest(raw: dict | None, book_id: str, title: str) -> dict:
    manifest = dict(raw or {})
    manifest.setdefault("schema_version", 1)
    manifest["id"] = book_id
    manifest["title"] = manifest.get("title") or title
    manifest.setdefault("subtitle", "")
    manifest.setdefault("status", DEFAULT_BOOK_STATUS)
    if manifest["status"] not in BOOK_STATUSES:
        manifest["status"] = DEFAULT_BOOK_STATUS
    manifest.setdefault("audience", "")
    manifest.setdefault("style", "")
    manifest.setdefault("target_words", 30000)
    manifest.setdefault("source_scope", {"topics": [], "tags": [], "files": [], "use_surveys": True})
    manifest.setdefault("toc", [])
    manifest.setdefault("created_at", utc_now_iso())
    manifest["updated_at"] = manifest.get("updated_at") or manifest["created_at"]
    return manifest


def build_toc_entry(chapter: dict) -> dict:
    return {
        "id": chapter["id"],
        "title": chapter["title"],
        "order": chapter["order"],
        "path": chapter["path"],
        "summary": "",
        "status": chapter.get("status", "draft"),
    }
