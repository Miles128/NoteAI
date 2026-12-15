"""书籍阅读问答（P3）：按 scope 构建立即可引用的上下文。

- ``chapter``：当前章 + 相邻章（默认）
- ``book``：全书已写盘章节
- ``source``：原始素材（note/survey），走 RAG 检索

正文直接读取磁盘文件，因此草稿书也能在阅读器里提问；素材范围仍依赖 RAG 索引。
"""

from __future__ import annotations

import re
import threading
from collections import Counter
from pathlib import Path

from config import config

from . import store
from .models import parse_chapter_file

SCOPES = {"book", "chapter", "source"}
DEFAULT_SCOPE = "chapter"
MAX_SECTIONS = 8
SECTION_MAX_CHARS = 1200
CONTEXT_MAX_CHARS = 9000

_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
_WORD_RE = re.compile(r"[a-zA-Z0-9_]{2,}")
_HEADING_RE = re.compile(r"^#{2,4}\s+(.+?)\s*$")

_GATE_LOCKS: dict[str, threading.Lock] = {}
_GATE_GUARD = threading.Lock()


def acquire_gate(key: str) -> threading.Lock | None:
    """同会话说书问答串行，不同会话可并行。"""
    with _GATE_GUARD:
        lock = _GATE_LOCKS.setdefault(key, threading.Lock())
    return lock if lock.acquire(blocking=False) else None


def _tokens(text: str) -> list[str]:
    lowered = (text or "").lower()
    words = _WORD_RE.findall(lowered)
    han = _HAN_RE.findall(lowered)
    bigrams = [han[i] + han[i + 1] for i in range(len(han) - 1)]
    return words + bigrams


def _score(query_tokens: list[str], text: str) -> float:
    if not query_tokens:
        return 0.0
    unique = set(query_tokens)
    counts = Counter(_tokens(text))
    hits = sum(min(counts[token], 3) for token in unique)
    return hits / len(unique)


def _chunk_text(text: str, limit: int = SECTION_MAX_CHARS) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    for para in text.split("\n\n"):
        if len(para) > limit:
            if current:
                chunks.append("\n\n".join(current))
                current = []
            for start in range(0, len(para), limit):
                chunks.append(para[start : start + limit])
            continue
        if current and len("\n\n".join(current)) + len(para) > limit:
            chunks.append("\n\n".join(current))
            current = []
        current.append(para)
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def _split_sections(body: str) -> list[dict]:
    sections: list[dict] = []
    heading = ""
    lines: list[str] = []

    def flush() -> None:
        text = "\n".join(lines).strip()
        if not text:
            return
        for chunk in _chunk_text(text):
            sections.append({"heading": heading, "text": chunk})

    for line in body.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            flush()
            heading = match.group(1).strip()
            lines = [line]
            continue
        lines.append(line)
    flush()
    return sections


def _chapter_entries(book: dict) -> list[dict]:
    entries = [entry for entry in (book.get("toc") or []) if entry.get("path")]
    entries.sort(key=lambda entry: (int(entry.get("order") or 0), entry.get("title") or ""))
    return entries


def _book_chapter_candidates(workspace, book_id: str, entries: list[dict], question: str) -> list[dict]:
    book_dir = store._book_dir(workspace, book_id)
    query_tokens = _tokens(question)
    candidates: list[dict] = []
    for position, entry in enumerate(entries):
        path = book_dir / "chapters" / str(entry.get("path") or "")
        try:
            chapter = parse_chapter_file(path)
        except OSError:
            continue
        rel_path = f"{config.BOOKS_FOLDER}/{book_id}/chapters/{chapter['path']}"
        for chunk_index, section in enumerate(_split_sections(chapter["content"])):
            candidates.append(
                {
                    "text": section["text"],
                    "heading": section["heading"],
                    "title": chapter["title"],
                    "chapter_id": chapter["id"],
                    "file_path": rel_path,
                    "file_name": Path(chapter["path"]).name,
                    "order": chapter["order"],
                    "position": position,
                    "chunk_index": chunk_index,
                    "score": _score(query_tokens, section["text"]),
                }
            )
    return candidates


def _select_sections(candidates: list[dict], scope: str, chapter_id: str) -> list[dict]:
    if not candidates:
        return []
    ranked = sorted(candidates, key=lambda item: item["score"], reverse=True)
    picked = [item for item in ranked if item["score"] > 0][:MAX_SECTIONS]
    if not picked:
        picked = ranked[:MAX_SECTIONS]
    if scope == "chapter" and chapter_id:
        current = next((item for item in picked if item["chapter_id"] == chapter_id), None)
        if current is None:
            fallback = next((item for item in candidates if item["chapter_id"] == chapter_id), None)
            if fallback is not None:
                picked = [fallback] + picked[: MAX_SECTIONS - 1]
    return sorted(picked, key=lambda item: (item["position"], item["chunk_index"]))


def _build_book_payload(workspace, book_id: str, chapter_id: str, scope: str, question: str) -> dict:
    book = store.get_book(workspace, book_id)
    entries = _chapter_entries(book)
    if not entries:
        return {
            "book_title": book.get("title") or book_id,
            "scope": scope,
            "context": "",
            "citations": [],
            "chapters": [],
        }

    if scope == "chapter":
        index = next((i for i, entry in enumerate(entries) if entry["id"] == chapter_id), 0)
        selected = entries[max(0, index - 1) : min(len(entries), index + 2)]
    else:
        selected = entries

    candidates = _book_chapter_candidates(workspace, book_id, selected, question)
    picked = _select_sections(candidates, scope, chapter_id)

    parts: list[str] = []
    citations: list[dict] = []
    total = 0
    for item in picked:
        if total + len(item["text"]) > CONTEXT_MAX_CHARS:
            break
        index = len(citations) + 1
        label = f"{item['title']} · {item['heading']}" if item["heading"] else item["title"]
        parts.append(f"[{index}] {label}\n{item['text']}")
        citations.append(
            {
                "index": index,
                "file_path": item["file_path"],
                "file_name": item["file_name"],
                "source_label": label,
                "section_title": item["heading"],
                "heading": item["heading"],
                "source_type": "book",
                "book_id": book_id,
                "chapter_id": item["chapter_id"],
            }
        )
        total += len(item["text"])

    return {
        "book_title": book.get("title") or book_id,
        "scope": scope,
        "context": "\n\n".join(parts),
        "citations": citations,
        "chapters": [entry["id"] for entry in selected],
    }


def _build_source_payload(question: str) -> dict:
    from sidecar.rag.retriever import retrieve

    retrieval = retrieve(question, doc_kinds=["note", "survey"])
    results = retrieval.get("results") or []

    parts: list[str] = []
    citations: list[dict] = []
    seen: set[str] = set()
    for result in results:
        body = (result.get("content") or "").strip()
        if not body:
            continue
        file_path = result.get("file_path") or ""
        if file_path and file_path in seen:
            continue
        if file_path:
            seen.add(file_path)
        index = len(citations) + 1
        label = result.get("source_label") or result.get("file_name") or Path(file_path).stem
        parts.append(f"[{index}] {label}\n{body[:SECTION_MAX_CHARS]}")
        citations.append(
            {
                "index": index,
                "file_path": file_path,
                "file_name": result.get("file_name") or Path(file_path).stem,
                "source_label": result.get("source_label") or "",
                "section_title": result.get("section_title") or "",
                "heading": result.get("section_title") or "",
                "topic": result.get("topic") or "",
                "source_type": result.get("doc_kind") or "note",
                "score": result.get("rerank_score", result.get("score")),
            }
        )
        if len(parts) >= MAX_SECTIONS:
            break

    return {
        "book_title": "",
        "scope": "source",
        "context": "\n\n".join(parts),
        "citations": citations,
        "chapters": [],
    }


def build_payload(workspace, book_id: str, chapter_id: str, scope: str, question: str) -> dict:
    if scope == "source":
        return _build_source_payload(question)
    return _build_book_payload(workspace, book_id, chapter_id, scope, question)


SCOPE_LABELS = {
    "book": "全书",
    "chapter": "当前章及相邻章",
    "source": "原始素材",
}


def build_prompt(book_title: str, scope: str, context: str, history: str, question: str) -> str:
    from prompts import BOOK_CHAT_PROMPT

    return BOOK_CHAT_PROMPT.format(
        book_title=book_title or "这本书",
        scope_label=SCOPE_LABELS.get(scope, SCOPE_LABELS[DEFAULT_SCOPE]),
        context=context or "（没有检索到直接相关的原文）",
        history=history or "无历史对话",
        question=question,
    )
