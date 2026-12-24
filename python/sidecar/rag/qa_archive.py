"""问答存档笔记（type: qa_archive）的标识、RAG 排除过滤与 Markdown 组装。

产品边界（提案 E3a）：
- 对话回答可保存为 Notes/知识问答/ 下的笔记回流知识库，但默认不回灌 RAG 自动检索（防自引用回音壁）。
- 仅当显式传 include_qa_archive=True 时才允许作为检索候选进入回答。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

QA_ARCHIVE_DOC_KIND = "qa_archive"
QA_ARCHIVE_TYPE = "qa_archive"
QA_ARCHIVE_ORIGIN = "assistant"
QA_ARCHIVE_FOLDER_NAME = "知识问答"


def is_qa_archive_frontmatter(meta: dict | None) -> bool:
    if not isinstance(meta, dict):
        return False
    return meta.get("type") == QA_ARCHIVE_TYPE or str(meta.get("origin") or "") == QA_ARCHIVE_ORIGIN


def is_qa_archive_item(item: dict | None) -> bool:
    if not isinstance(item, dict):
        return False
    if str(item.get("doc_kind") or "") == QA_ARCHIVE_DOC_KIND:
        return True
    # 兼容刚落盘尚未重建索引或旧索引块未带新 doc_kind 的情况
    fp = str(item.get("file_path") or "").replace("\\", "/")
    marker = f"/{QA_ARCHIVE_FOLDER_NAME}/"
    return marker in f"/{fp}"


def filter_qa_archive(results: list[dict] | None, *, include_qa_archive: bool = False) -> list[dict]:
    rows = list(results or [])
    if include_qa_archive:
        return rows
    return [r for r in rows if not is_qa_archive_item(r)]


def _format_source_bullet(cite: dict) -> str:
    label = str(cite.get("source_label") or cite.get("file_name") or "").replace("`", "'").strip()
    url = str(cite.get("url") or "").strip()
    if url.startswith(("http://", "https://")):
        safe_title = (label or url).replace("[", "").replace("]", "")
        return f"- [{safe_title}]({url})"

    fp = str(cite.get("file_path") or "").strip()
    if not fp:
        return ""
    text_label = label or Path(fp).stem
    extras: list[str] = []
    section = str(cite.get("section_title") or "").strip()
    if section:
        extras.append(section)
    try:
        start = int(cite.get("start_line") or 0)
        end = int(cite.get("end_line") or 0)
    except (TypeError, ValueError):
        start, end = 0, 0
    if start > 0:
        extras.append(f"第 {start}–{end} 行" if end > start else f"第 {start} 行")
    suffix = f"（{' · '.join(extras)}）" if extras else ""
    return f"- {text_label}（`{fp}`）{suffix}"


def build_qa_archive_markdown(content: str, citations: list | None = None) -> str:
    """生成带 qa_archive frontmatter、正文（去追问哨兵）与参考来源页脚的笔记 Markdown。"""
    from sidecar.rag.chat_support import _strip_suggestions_sentinel
    from utils.text_utils import write_frontmatter

    body = _strip_suggestions_sentinel(str(content or ""))[0].strip()
    bullets: list[str] = []
    for c in citations or []:
        if isinstance(c, dict):
            line = _format_source_bullet(c)
            if line and line not in bullets:
                bullets.append(line)
        if len(bullets) >= 20:
            break

    parts = [body]
    if bullets:
        parts.append("## 参考来源\n\n" + "\n".join(bullets))
    full_body = "\n\n".join(p for p in parts if p).strip() + "\n"
    meta: dict[str, Any] = {"type": QA_ARCHIVE_TYPE, "origin": QA_ARCHIVE_ORIGIN}
    return write_frontmatter(meta, "\n" + full_body)
