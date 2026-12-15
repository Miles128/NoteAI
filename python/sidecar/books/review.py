"""书籍审校：生成 ``review.json``，供人工确认与发布门禁使用。

P2 审校以确定性检查为主（不调用 LLM）：
- 章节是否已写盘
- 正文字数是否偏离大纲估算
- 脚注引用是否全部可在素材中找到
- 是否大段复制素材原文
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from utils.atomic_write import atomic_write_text
from utils.logger import logger
from utils.text_utils import parse_frontmatter, write_frontmatter

from . import materials as material_lib
from . import pipeline, store
from .models import utc_now_iso

REVIEW_FILENAME = "review.json"
WORD_DEVIATION = 0.3
DUPLICATE_SHINGLE = 40
DUPLICATE_THRESHOLD = 0.3

_FOOTNOTE_DEF = re.compile(r"^\[\^(\d+)\]:\s*(.+)$", re.MULTILINE)
_FOOTNOTE_MARK = re.compile(r"\[\^(\d+)\]")


def _review_path(book_dir: Path) -> Path:
    return book_dir / REVIEW_FILENAME


def read_review(book_dir: Path) -> dict:
    path = _review_path(book_dir)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_review(book_dir: Path, payload: dict) -> None:
    atomic_write_text(
        _review_path(book_dir),
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        mkdir_parents=True,
    )


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _shingles(text: str, size: int = DUPLICATE_SHINGLE) -> set[str]:
    normalized = _normalize_text(text)
    if len(normalized) <= size:
        return {normalized} if normalized else set()
    return {normalized[i : i + size] for i in range(len(normalized) - size + 1)}


def _add_item(items: list[dict], *, code: str, level: str, message: str, **extra) -> None:
    item = {"id": f"{code}:{extra.get('chapter_id') or len(items)}", "code": code, "level": level, "message": message}
    item.update({key: value for key, value in extra.items() if value})
    items.append(item)


def _check_citations(body: str, workspace: Path, source_map: dict) -> tuple[int, int, list[str]]:
    """返回 (脚注总数, 已解析数, 无法解析的路径列表)。

    正文标记 ``[^n]`` 与脚注定义 ``[^n]: 路径`` 共同描述同一条脚注，
    按编号去重后计数，避免同一引用被算两次。
    """
    definitions = {num: pipeline._normalize_ref_path(target.strip()) for num, target in _FOOTNOTE_DEF.findall(body)}
    markers = set(_FOOTNOTE_MARK.findall(body)) - set(definitions.keys())
    unresolved: list[str] = []
    total = 0
    resolved = 0
    for number in sorted(markers | set(definitions.keys())):
        total += 1
        definition_path = definitions.get(number)
        mapped_path = str((source_map.get(number) or {}).get("file_path") or "")
        path = definition_path if definition_path is not None else mapped_path
        if path and (workspace / path).is_file():
            resolved += 1
        else:
            unresolved.append(path or f"[^{number}]")
    return total, resolved, unresolved


def _duplicate_ratio(body: str, sources: list[dict]) -> tuple[float, str]:
    chapter_shingles = _shingles(body)
    if not chapter_shingles:
        return 0.0, ""
    worst = 0.0
    worst_path = ""
    for source in sources:
        overlap = len(chapter_shingles & _shingles(source.get("content") or "")) / len(chapter_shingles)
        if overlap > worst:
            worst, worst_path = overlap, source.get("path") or ""
    return worst, worst_path


def build_review(workspace: str | Path, book_id: str) -> dict:
    ws = Path(workspace)
    book_dir = store._book_dir(ws, book_id)
    manifest = store.get_book(ws, book_id)
    source_scope = manifest.get("source_scope") or {}
    scope_materials = material_lib.collect_sources(ws, source_scope)
    toc = manifest.get("toc") or []
    source_map = pipeline.read_source_map(book_dir)

    items: list[dict] = []
    written = 0
    total_words = 0
    citation_total = 0
    citation_resolved = 0

    for entry in toc:
        chapter_id = entry.get("id")
        title = entry.get("title") or chapter_id
        chapter = pipeline._existing_chapter(book_dir, chapter_id) if chapter_id else None
        if not chapter:
            _add_item(
                items,
                code="missing_chapter",
                level="error",
                message=f"「{title}」尚未生成正文",
                chapter_id=chapter_id,
            )
            continue
        written += 1
        body = chapter.get("content") or ""
        words = len(_normalize_text(body))
        total_words += words
        estimated = int(entry.get("estimated_words") or 0)
        if words < 200:
            _add_item(
                items,
                code="short_chapter",
                level="warning",
                message=f"「{title}」正文仅 {words} 字，可能内容不足",
                chapter_id=chapter_id,
            )
        if estimated and abs(words - estimated) / estimated > WORD_DEVIATION:
            _add_item(
                items,
                code="word_deviation",
                level="warning",
                message=f"「{title}」{words} 字，与预估 {estimated} 字偏差超过 {int(WORD_DEVIATION * 100)}%",
                chapter_id=chapter_id,
            )

        total, resolved, unresolved = _check_citations(body, ws, source_map.get(chapter_id) or {})
        citation_total += total
        citation_resolved += resolved
        if unresolved:
            _add_item(
                items,
                code="unresolved_citation",
                level="error",
                message=f"「{title}」有 {len(unresolved)} 个引用无法解析：{', '.join(unresolved[:3])}",
                chapter_id=chapter_id,
            )

        ref_paths = sorted(
            {v.get("file_path") for v in (source_map.get(chapter_id) or {}).values() if v.get("file_path")}
        )
        dup_sources = [item for item in scope_materials if item["path"] in ref_paths] if ref_paths else []
        if not dup_sources:
            dup_sources = material_lib.select_sources(scope_materials, entry.get("source_refs") or [], title, limit=3)
        ratio, dup_path = _duplicate_ratio(body, dup_sources)
        if ratio > DUPLICATE_THRESHOLD:
            _add_item(
                items,
                code="duplicate_source",
                level="warning",
                message=f"「{title}」约 {int(ratio * 100)}% 内容与 {dup_path} 重复",
                chapter_id=chapter_id,
            )

    errors = sum(1 for item in items if item["level"] == "error")
    warnings = sum(1 for item in items if item["level"] == "warning")
    publishable = bool(toc) and errors == 0 and written == len(toc)
    payload = {
        "book_id": book_id,
        "generated_at": utc_now_iso(),
        "summary": {
            "chapter_count": len(toc),
            "written": written,
            "word_count": total_words,
            "target_words": int(manifest.get("target_words") or 0),
            "citation_total": citation_total,
            "citation_resolved": citation_resolved,
            "errors": errors,
            "warnings": warnings,
            "publishable": publishable,
        },
        "items": items,
    }
    _write_review(book_dir, payload)
    logger.info("[books] 审校完成 %s（错误 %d，警告 %d）", book_id, errors, warnings)
    return payload


def publish_book(workspace: str | Path, book_id: str) -> dict:
    """人工确认后发布：更新章节与清单状态，返回审校结果。"""
    ws = Path(workspace)
    book_dir = store._book_dir(ws, book_id)
    manifest = store._read_manifest(book_dir, book_dir.name)
    if manifest is None:
        raise FileNotFoundError("书籍不存在")
    if manifest.get("status") == "published":
        return {"success": True, "already_published": True, "review": read_review(book_dir)}
    review = build_review(ws, book_id)
    if not review.get("summary", {}).get("publishable"):
        return {
            "success": False,
            "message": f"审校未通过：{review['summary']['errors']} 个错误项，请先在审校报告中处理",
            "review": review,
        }

    for entry in manifest.get("toc") or []:
        chapter = pipeline._existing_chapter(book_dir, entry.get("id"))
        if not chapter:
            continue
        path: Path = chapter["path"]
        text = path.read_text(encoding="utf-8")
        meta, body = parse_frontmatter(text)
        meta = dict(meta or {})
        meta["status"] = "published"
        atomic_write_text(path, write_frontmatter(meta, body))

    manifest["status"] = "published"
    pipeline._save_manifest(book_dir, manifest)
    pipeline.write_state(book_dir, stage="published", status="done", progress=1.0, current_chapter="")
    logger.info("[books] 书籍已发布 %s", book_id)
    return {"success": True, "published": True, "review": review}
