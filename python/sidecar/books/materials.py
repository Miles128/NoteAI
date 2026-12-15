"""书稿素材收集：按 source_scope 从 Notes/ 与 wiki/ 汇总可用素材。

P1 写作路径只读取 note/survey 素材，绝不读取 books/ 自身，避免自引用污染。
"""

from __future__ import annotations

import json
from pathlib import Path

from config import config
from utils.text_utils import parse_frontmatter

MAX_FILES = 120
MAX_CHARS_PER_FILE = 24000
MAX_TOTAL_CHARS = 600000


def _rel(workspace: Path, path: Path) -> str:
    return path.relative_to(workspace).as_posix()


def _frontmatter_tags(meta: dict | None) -> list[str]:
    if not meta:
        return []
    raw = meta.get("tags")
    if isinstance(raw, str):
        return [part.strip().strip("#") for part in raw.replace("，", ",").split(",") if part.strip()]
    if isinstance(raw, list):
        return [str(item).strip().strip("#") for item in raw if str(item).strip()]
    return []


def _note_title(path: Path, meta: dict | None, body: str) -> str:
    if meta and isinstance(meta.get("title"), str) and meta["title"].strip():
        return meta["title"].strip()
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return path.stem


def _is_survey(path: Path, meta: dict | None) -> bool:
    return path.stem.endswith("综述") or (meta or {}).get("type") == "survey"


def _matches_scope(rel_path: str, meta: dict | None, scope: dict) -> bool:
    topics = [str(item).strip() for item in (scope.get("topics") or []) if str(item).strip()]
    files = [str(item).replace("\\", "/").strip() for item in (scope.get("files") or []) if str(item).strip()]
    tags = [str(item).strip().strip("#") for item in (scope.get("tags") or []) if str(item).strip()]

    if not topics and not files and not tags:
        return True
    if files:
        if rel_path in files or Path(rel_path).name in {Path(f).name for f in files}:
            return True
    file_tags = _frontmatter_tags(meta)
    if tags and any(tag in file_tags for tag in tags):
        return True
    if topics:
        parts = {part.lower() for part in Path(rel_path).parts}
        for topic in topics:
            segments = [seg.strip().lower() for seg in topic.split(" > ") if seg.strip()]
            if not segments:
                continue
            # 命中主题路径的任意层级（如「机器学习 > 强化学习」命中去向文件夹）
            if any(seg in parts for seg in segments):
                return True
            if topic.lower() in rel_path.lower():
                return True
    return False


def _iter_material_files(workspace: Path, scope: dict):
    notes_root = workspace / config.NOTES_FOLDER
    if notes_root.is_dir():
        yield from sorted(notes_root.rglob("*.md"))
    if scope.get("use_surveys", True):
        wiki_root = workspace / config.ABSTRACT_FOLDER
        if wiki_root.is_dir():
            yield from sorted(wiki_root.rglob("*.md"))


def collect_sources(workspace: str | Path, source_scope: dict | None) -> list[dict]:
    """返回素材列表：path（工作区相对路径）、title、kind、tags、content。"""
    ws = Path(workspace)
    scope = source_scope or {}
    materials: list[dict] = []
    total_chars = 0
    for path in _iter_material_files(ws, scope):
        if len(materials) >= MAX_FILES:
            break
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            continue
        meta, body = parse_frontmatter(raw)
        rel_path = _rel(ws, path)
        kind = "survey" if _is_survey(path, meta) else "note"
        if not _matches_scope(rel_path, meta, scope):
            continue
        content = body.strip()
        if not content:
            continue
        content = content[:MAX_CHARS_PER_FILE]
        if total_chars + len(content) > MAX_TOTAL_CHARS:
            break
        total_chars += len(content)
        materials.append(
            {
                "path": rel_path,
                "title": _note_title(path, meta, content),
                "kind": kind,
                "tags": _frontmatter_tags(meta),
                "content": content,
            }
        )
    return materials


def build_catalog(materials: list[dict], excerpt_chars: int = 420) -> str:
    """把素材压缩成提示词目录：标题 + 路径 + 摘要片段。"""
    lines: list[str] = []
    for item in materials:
        excerpt = " ".join(item["content"].split())
        if len(excerpt) > excerpt_chars:
            excerpt = excerpt[:excerpt_chars] + "…"
        lines.append(f"- {item['path']} | {item['title']} | {excerpt}")
    return "\n".join(lines)


def select_sources(materials: list[dict], refs: list[str], title: str, limit: int = 6) -> list[dict]:
    """优先使用大纲指定的 source_refs；不足时按标题关键词补足。"""
    by_path = {item["path"]: item for item in materials}
    selected: list[dict] = []
    seen: set[str] = set()
    for ref in refs or []:
        key = str(ref).replace("\\", "/").strip()
        item = by_path.get(key)
        if item and item["path"] not in seen:
            selected.append(item)
            seen.add(item["path"])
    if len(selected) >= limit:
        return selected[:limit]
    keywords = [part for part in title.replace("：", " ").replace(":", " ").split() if len(part) >= 2]
    for item in materials:
        if item["path"] in seen:
            continue
        haystack = (item["title"] + " " + item["content"][:600]).lower()
        if keywords and not any(keyword.lower() in haystack for keyword in keywords):
            continue
        selected.append(item)
        seen.add(item["path"])
        if len(selected) >= limit:
            break
    if not selected:
        selected = materials[:limit]
    return selected


def build_source_bundle(materials: list[dict], char_limit: int = 5200) -> str:
    parts: list[str] = []
    for item in materials:
        body = item["content"]
        if len(body) > char_limit:
            body = body[:char_limit] + "\n…（素材已截断）"
        parts.append(f"### {item['path']}\n标题：{item['title']}\n\n{body}")
    return "\n\n".join(parts)


def scope_summary(source_scope: dict | None) -> str:
    return json.dumps(source_scope or {}, ensure_ascii=False)
