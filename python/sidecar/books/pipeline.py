"""AI 写书流水线（P1）：素材 → 大纲 → 章节，支持断点续跑。

所有 LLM 调用统一走 utils.llm_utils；写盘使用 atomic_write_text。
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from prompts import BOOK_CHAPTER_PROMPT, BOOK_OUTLINE_PROMPT, BOOK_STYLE_PROMPT
from utils.atomic_write import atomic_write_text
from utils.llm_utils import call_llm_raw
from utils.logger import logger
from utils.text_utils import write_frontmatter

from . import materials as material_lib
from . import store
from .models import utc_now_iso

STATE_FILENAME = "state.json"
SOURCE_MAP_FILENAME = "source_map.json"
MAX_CHAPTERS = 15
MIN_CHAPTERS = 8

_CANCEL_LOCK = threading.Lock()
_CANCEL_EVENTS: dict[str, threading.Event] = {}
_RUNNING: set[str] = set()


def _book_dir(workspace: str | Path, book_id: str) -> Path:
    return store._book_dir(workspace, book_id)


def _load_manifest(book_dir: Path, book_id: str) -> dict:
    manifest = store._read_manifest(book_dir, book_id)
    if manifest is None:
        raise FileNotFoundError("书籍不存在")
    return manifest


def _save_manifest(book_dir: Path, manifest: dict) -> None:
    manifest["updated_at"] = utc_now_iso()
    atomic_write_text(
        book_dir / "book.json",
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        mkdir_parents=True,
    )


def read_state(book_dir: Path) -> dict:
    path = book_dir / STATE_FILENAME
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def write_state(book_dir: Path, **fields) -> dict:
    state = read_state(book_dir)
    state.update(fields)
    state["updated_at"] = utc_now_iso()
    atomic_write_text(
        book_dir / STATE_FILENAME,
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        mkdir_parents=True,
    )
    return state


def read_source_map(book_dir: Path) -> dict:
    path = book_dir / SOURCE_MAP_FILENAME
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_source_map(book_dir: Path, payload: dict) -> None:
    atomic_write_text(
        book_dir / SOURCE_MAP_FILENAME,
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        mkdir_parents=True,
    )


def start_run(book_id: str) -> threading.Event:
    event = threading.Event()
    with _CANCEL_LOCK:
        _CANCEL_EVENTS[book_id] = event
        _RUNNING.add(book_id)
    return event


def finish_run(book_id: str) -> None:
    with _CANCEL_LOCK:
        _CANCEL_EVENTS.pop(book_id, None)
        _RUNNING.discard(book_id)


def request_cancel(book_id: str) -> bool:
    with _CANCEL_LOCK:
        event = _CANCEL_EVENTS.get(book_id)
        running = book_id in _RUNNING
    if event is not None:
        event.set()
    return running


def is_running(book_id: str) -> bool:
    with _CANCEL_LOCK:
        return book_id in _RUNNING


def _safe_chapter_id(raw: str, index: int) -> str:
    value = (raw or "").strip()
    if re.match(r"^[a-zA-Z0-9_-]{1,32}$", value):
        return value
    return f"c{index + 1:02d}"


def _parse_json_payload(text: str):
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _normalize_outline(
    chapters: list, known_paths: set[str], target_words: int, *, filter_refs: bool = True
) -> list[dict]:
    toc: list[dict] = []
    default_words = max(1500, int(target_words / max(1, min(len(chapters), MAX_CHAPTERS))))
    seen_ids: set[str] = set()
    for raw in chapters[:MAX_CHAPTERS]:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        if not title:
            continue
        position = len(toc) + 1
        chapter_id = _safe_chapter_id(str(raw.get("id") or ""), position - 1)
        if chapter_id in seen_ids:
            chapter_id = f"c{position:02d}"
            suffix = position
            while chapter_id in seen_ids:
                suffix += 1
                chapter_id = f"c{suffix:02d}"
        seen_ids.add(chapter_id)
        refs = raw.get("source_refs") or []
        if not isinstance(refs, list):
            refs = []
        valid_refs = [
            str(ref).replace("\\", "/").strip()
            for ref in refs
            if str(ref).strip() and (not filter_refs or str(ref).replace("\\", "/").strip() in known_paths)
        ]
        objectives = raw.get("objectives") or []
        if not isinstance(objectives, list):
            objectives = []
        estimated = raw.get("estimated_words")
        if estimated is None:
            estimated = default_words
        else:
            try:
                estimated = int(estimated)
            except (TypeError, ValueError):
                estimated = default_words
        toc.append(
            {
                "id": chapter_id,
                "order": position,
                "title": title[:80],
                "summary": str(raw.get("summary") or "").strip()[:400],
                "objectives": [str(item).strip()[:120] for item in objectives if str(item).strip()][:6],
                "estimated_words": max(800, min(estimated, 12000)),
                "source_refs": valid_refs[:20],
                "status": "pending",
            }
        )
    return toc


def generate_outline(workspace: str | Path, book_id: str, progress_cb=None) -> list[dict]:
    book_dir = _book_dir(workspace, book_id)
    manifest = _load_manifest(book_dir, book_dir.name)
    source_scope = manifest.get("source_scope") or {}
    materials = material_lib.collect_sources(workspace, source_scope)
    if not materials:
        raise ValueError("没有可用素材，请先在 Notes/ 中积累内容或调整素材范围")

    if progress_cb:
        progress_cb(0.15, f"已收集 {len(materials)} 份素材，正在生成大纲…")
    write_state(book_dir, stage="outline", status="running", progress=0.15, failed_items=[])

    catalog = material_lib.build_catalog(materials[:60])
    prompt = BOOK_OUTLINE_PROMPT.format(
        title=manifest.get("title") or book_id,
        subtitle=manifest.get("subtitle") or "",
        audience=manifest.get("audience") or "入门到进阶读者",
        style=manifest.get("style") or "教材体",
        target_words=int(manifest.get("target_words") or 30000),
        scope_json=material_lib.scope_summary(source_scope),
        source_catalog=catalog,
    )
    raw = call_llm_raw(prompt, temperature=0.3, max_tokens=4000)
    try:
        payload = _parse_json_payload(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"大纲解析失败：{exc}") from exc
    chapters = payload.get("chapters") if isinstance(payload, dict) else payload
    if not isinstance(chapters, list) or not chapters:
        raise ValueError("大纲为空，请重试")

    known_paths = {item["path"] for item in materials}
    toc = _normalize_outline(chapters, known_paths, int(manifest.get("target_words") or 30000))
    if not toc:
        raise ValueError("大纲没有有效章节")
    if len(toc) < MIN_CHAPTERS:
        logger.warning("[books] 大纲只有 %d 章，少于建议的 %d 章", len(toc), MIN_CHAPTERS)

    manifest["toc"] = toc
    manifest["status"] = "draft"
    _save_manifest(book_dir, manifest)
    write_state(book_dir, stage="outline", status="done", progress=1.0, failed_items=[])
    if progress_cb:
        progress_cb(1.0, f"大纲已生成，共 {len(toc)} 章")
    logger.info("[books] 大纲生成完成 %s（%d 章）", book_id, len(toc))
    return toc


def _default_style_bible(manifest: dict) -> str:
    title = manifest.get("title") or "本书"
    audience = manifest.get("audience") or "入门到进阶读者"
    style = manifest.get("style") or "教材体"
    return (
        f"《{title}》面向{audience}，采用{style}。\n"
        "叙述使用第三人称、克制而清晰；术语首次出现时给出定义。\n"
        "章节结构：问题引入 → 概念解释 → 方法/示例 → 小结。\n"
        "引用格式：`[^1]: 素材相对路径 · 小节标题`，路径必须来自给定素材。\n"
        "禁止编造来源，禁止大段复制素材原文。"
    )


def _build_style_bible(manifest: dict, progress_cb=None) -> str:
    toc_titles = "\n".join(f"- {entry['title']}" for entry in manifest.get("toc") or [])
    prompt = BOOK_STYLE_PROMPT.format(
        title=manifest.get("title") or "",
        subtitle=manifest.get("subtitle") or "",
        audience=manifest.get("audience") or "入门到进阶读者",
        style=manifest.get("style") or "教材体",
        toc_titles=toc_titles or "（尚未生成大纲）",
    )
    try:
        return call_llm_raw(prompt, temperature=0.2, max_tokens=1200).strip()
    except Exception as exc:
        logger.warning("[books] 风格规范生成失败，使用默认模板: %s", exc)
        return _default_style_bible(manifest)


def _chapter_files(book_dir: Path) -> list[Path]:
    chapters_dir = book_dir / "chapters"
    if not chapters_dir.is_dir():
        return []
    return sorted(p for p in chapters_dir.glob("*.md") if p.is_file() and not p.name.startswith("."))


def _existing_chapter(book_dir: Path, chapter_id: str) -> dict | None:
    from .models import parse_chapter_file

    for path in _chapter_files(book_dir):
        try:
            chapter = parse_chapter_file(path)
        except OSError:
            continue
        if chapter["id"] == chapter_id:
            return {"path": path, "title": chapter["title"], "content": chapter["content"]}
    return None


_FOOTNOTE_DEF = re.compile(r"^\[\^(\d+)\]:\s*(.+)$")
_MARKER = re.compile(r"\[\^(\d+)\]")


def _normalize_ref_path(raw: str) -> str:
    value = (raw or "").strip()
    for sep in (" · ", "·", " | ", " — "):
        if sep in value:
            value = value.split(sep, 1)[0]
            break
    return value.strip().strip("`").strip().replace("\\", "/")


def _sanitize_citations(body: str, materials: dict[str, dict]) -> tuple[str, dict]:
    """删除无法解析的脚注定义与标记，返回 (正文, source_map 片段)。"""
    valid_defs: dict[str, str] = {}
    invalid_numbers: set[str] = set()
    output_lines: list[str] = []

    for line in body.splitlines():
        match = _FOOTNOTE_DEF.match(line.strip())
        if not match:
            output_lines.append(line)
            continue
        number, target = match.group(1), match.group(2).strip()
        path = _normalize_ref_path(target)
        if path in materials:
            valid_defs[number] = path
            output_lines.append(line)
        else:
            invalid_numbers.add(number)

    cleaned = "\n".join(output_lines)
    for number in invalid_numbers:
        cleaned = cleaned.replace(f"[^{number}]", "")
    refs = {
        number: {
            "file_path": path,
            "title": materials[path].get("title") or "",
            "snippet": "",
            "section_title": "",
        }
        for number, path in valid_defs.items()
    }
    return cleaned.strip(), refs


def _compose_chapter(
    workspace: str | Path,
    manifest: dict,
    entry: dict,
    materials: list[dict],
    style_bible: str,
    prev_summary: str,
) -> tuple[str, dict, list[str]]:
    selected = material_lib.select_sources(materials, entry.get("source_refs") or [], entry["title"])
    sources_text = material_lib.build_source_bundle(selected)
    prompt = BOOK_CHAPTER_PROMPT.format(
        style_bible=style_bible,
        book_title=manifest.get("title") or "",
        chapter_title=entry["title"],
        summary=entry.get("summary") or "",
        objectives="、".join(entry.get("objectives") or []) or "围绕本章主题展开",
        estimated_words=int(entry.get("estimated_words") or 3000),
        prev_summary=prev_summary or "（本章是开篇，无前一章）",
        sources=sources_text,
    )
    raw = call_llm_raw(
        prompt, temperature=0.5, max_tokens=min(9000, max(2000, int(entry.get("estimated_words") or 3000) * 2))
    )
    body = (raw or "").strip()
    if not body:
        raise ValueError("模型返回空章节")
    if not body.lstrip().startswith("# "):
        body = f"# {entry['title']}\n\n{body}"
    material_map = {item["path"]: item for item in materials}
    cleaned, refs = _sanitize_citations(body, material_map)
    used_refs = sorted({refs[num]["file_path"] for num in refs})
    return cleaned, refs, used_refs


def _write_chapter(
    book_dir: Path,
    manifest: dict,
    entry: dict,
    body: str,
    used_refs: list[str],
    refs: dict,
) -> Path:
    existing = _existing_chapter(book_dir, entry["id"])
    if existing:
        target = existing["path"]
    else:
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", entry["id"]) or f"c{entry['order']:02d}"
        target = book_dir / "chapters" / f"{entry['order']:03d}-{safe_id}.md"
    meta = {
        "book_id": manifest["id"],
        "chapter_id": entry["id"],
        "order": int(entry["order"]),
        "title": entry["title"],
        "status": "draft",
        "source_refs": used_refs,
    }
    atomic_write_text(target, write_frontmatter(meta, body), mkdir_parents=True)
    source_map = read_source_map(book_dir)
    source_map[entry["id"]] = refs
    _write_source_map(book_dir, source_map)
    return target


def _chapter_summary(content: str, limit: int = 600) -> str:
    text = " ".join((content or "").split())
    return text[:limit]


def generate_book(
    workspace: str | Path,
    book_id: str,
    progress_cb=None,
    cancel_event: threading.Event | None = None,
) -> dict:
    book_dir = _book_dir(workspace, book_id)
    manifest = _load_manifest(book_dir, book_dir.name)
    toc = manifest.get("toc") or []
    if not toc:
        raise ValueError("请先生成大纲")

    source_scope = manifest.get("source_scope") or {}
    materials = material_lib.collect_sources(workspace, source_scope)
    if not materials:
        raise ValueError("没有可用素材")

    manifest["status"] = "generating"
    _save_manifest(book_dir, manifest)
    style_bible = manifest.get("style_bible") or _build_style_bible(manifest)
    manifest["style_bible"] = style_bible
    _save_manifest(book_dir, manifest)

    total = len(toc)
    failures: list[dict] = []
    prev_summary = ""
    for index, entry in enumerate(toc):
        if cancel_event is not None and cancel_event.is_set():
            manifest["toc"] = toc
            manifest["status"] = "paused"
            _save_manifest(book_dir, manifest)
            write_state(
                book_dir,
                stage="writing",
                status="paused",
                progress=index / total if total else 0,
                failed_items=failures,
            )
            if progress_cb:
                progress_cb(index / total if total else 0, "已取消生成")
            return {"status": "paused", "generated": index, "failed_items": failures}

        existing = _existing_chapter(book_dir, entry["id"])
        if existing and existing["content"].strip():
            entry["status"] = "done"
            prev_summary = _chapter_summary(existing["content"])
            progress = (index + 1) / total
            write_state(
                book_dir,
                stage="writing",
                status="running",
                progress=progress,
                current_chapter=entry["id"],
                failed_items=failures,
            )
            if progress_cb:
                progress_cb(progress, f"跳过已完成章节：{entry['title']}")
            continue

        if progress_cb:
            progress_cb(index / total, f"正在写：{entry['title']}")
        write_state(
            book_dir,
            stage="writing",
            status="running",
            progress=index / total,
            current_chapter=entry["id"],
            failed_items=failures,
        )
        try:
            body, refs, used_refs = _compose_chapter(workspace, manifest, entry, materials, style_bible, prev_summary)
            _write_chapter(book_dir, manifest, entry, body, used_refs, refs)
            entry["status"] = "done"
            prev_summary = _chapter_summary(body)
        except Exception as exc:
            logger.exception("[books] 章节生成失败 %s/%s", book_id, entry["id"])
            entry["status"] = "failed"
            failures.append({"chapter_id": entry["id"], "title": entry["title"], "message": str(exc)})
        progress = (index + 1) / total
        write_state(
            book_dir,
            stage="writing",
            status="running",
            progress=progress,
            current_chapter=entry["id"],
            failed_items=failures,
        )
        if progress_cb:
            progress_cb(progress, f"已完成：{entry['title']}")

    manifest["toc"] = toc
    manifest["status"] = "review"
    _save_manifest(book_dir, manifest)
    final_status = "failed" if failures else "done"
    write_state(book_dir, stage="review", status=final_status, progress=1.0, current_chapter="", failed_items=failures)
    if progress_cb:
        progress_cb(1.0, "全书生成完成，等待审校")
    logger.info("[books] 全书生成完成 %s（失败 %d 章）", book_id, len(failures))
    return {"status": "review", "generated": total, "failed_items": failures}


def generate_chapter(workspace: str | Path, book_id: str, chapter_id: str, progress_cb=None) -> dict:
    book_dir = _book_dir(workspace, book_id)
    manifest = _load_manifest(book_dir, book_dir.name)
    toc = manifest.get("toc") or []
    entry = next((item for item in toc if item.get("id") == chapter_id), None)
    if entry is None:
        raise ValueError("章节不在大纲中")
    materials = material_lib.collect_sources(workspace, manifest.get("source_scope") or {})
    if not materials:
        raise ValueError("没有可用素材")
    style_bible = manifest.get("style_bible") or _build_style_bible(manifest)
    if not manifest.get("style_bible"):
        manifest["style_bible"] = style_bible
        _save_manifest(book_dir, manifest)
    prev_summary = ""
    order = int(entry.get("order") or 0)
    if order > 1:
        previous = next((item for item in toc if int(item.get("order") or 0) == order - 1), None)
        if previous:
            existing = _existing_chapter(book_dir, previous["id"])
            if existing:
                prev_summary = _chapter_summary(existing["content"])
    write_state(book_dir, stage="writing", status="running", current_chapter=entry["id"])
    body, refs, used_refs = _compose_chapter(workspace, manifest, entry, materials, style_bible, prev_summary)
    _write_chapter(book_dir, manifest, entry, body, used_refs, refs)
    entry["status"] = "done"
    manifest["status"] = "review"
    manifest["toc"] = toc
    _save_manifest(book_dir, manifest)
    write_state(book_dir, stage="writing", status="done", progress=1.0, current_chapter="")
    if progress_cb:
        progress_cb(1.0, f"章节已生成：{entry['title']}")
    return {"status": "done", "chapter_id": chapter_id}


def save_outline(workspace: str | Path, book_id: str, toc: list) -> list[dict]:
    """保存人工修改后的大纲。"""
    book_dir = _book_dir(workspace, book_id)
    manifest = _load_manifest(book_dir, book_dir.name)
    if not isinstance(toc, list) or not toc:
        raise ValueError("大纲不能为空")
    normalized = _normalize_outline(toc, set(), int(manifest.get("target_words") or 30000), filter_refs=False)
    if not normalized:
        raise ValueError("大纲没有有效章节")
    manifest["toc"] = normalized
    if manifest.get("status") not in ("generating", "review", "published"):
        manifest["status"] = "draft"
    _save_manifest(book_dir, manifest)
    write_state(book_dir, stage="outline", status="done", progress=1.0)
    return normalized


def mark_failed(workspace: str | Path, book_id: str, stage: str, message: str) -> None:
    book_dir = _book_dir(workspace, book_id)
    if book_dir.is_dir():
        write_state(book_dir, stage=stage, status="failed", error=str(message)[:500])


def get_status(workspace: str | Path, book_id: str) -> dict:
    book_dir = _book_dir(workspace, book_id)
    manifest = _load_manifest(book_dir, book_dir.name)
    state = read_state(book_dir)
    return {
        "book_id": book_id,
        "status": manifest.get("status") or "draft",
        "running": is_running(book_id),
        "state": state,
        "toc": manifest.get("toc") or [],
    }
