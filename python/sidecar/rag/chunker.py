import hashlib
import re
from pathlib import Path

from sidecar.rag.qa_archive import QA_ARCHIVE_DOC_KIND, is_qa_archive_frontmatter
from utils.text_utils import parse_frontmatter

MAX_CHUNK_CHARS = 1000
OVERLAP_MIN_CHARS = 100
OVERLAP_RATIO = 0.2


def chunk_file(file_path: str, text: str) -> list[dict]:
    meta, body = parse_frontmatter(text)
    if meta is None:
        meta = {}
        body = text

    # 正文相对原文件的行基准：frontmatter 与 BOM 也占行，行号必须对齐回原文件，
    # 否则引用 [n] 跳到「第 N 行」会落在 frontmatter 内部。
    body_start = len(text) - len(body)
    body_line = text.count("\n", 0, body_start) + 1

    topic = meta.get("topic") or ""
    tags = meta.get("tags", [])
    if isinstance(tags, str):
        tags = [t.strip().strip("'\"") for t in tags.split(",") if t.strip()]
    elif not isinstance(tags, list):
        tags = []

    chunks = _split_by_headings(body, file_path, topic, tags, body_line)
    _annotate_doc_kind(chunks, file_path, meta)
    return chunks


def _annotate_doc_kind(chunks: list[dict], file_path: str, meta: dict) -> None:
    """为 chunk 补充文档类别与书籍定位元数据（note / survey / book）。"""
    rel = (file_path or "").replace("\\", "/")
    if is_qa_archive_frontmatter(meta):
        doc_kind = QA_ARCHIVE_DOC_KIND
        book_id = ""
        chapter_id = ""
        chapter_order = ""
    elif rel.startswith("books/"):
        parts = rel.split("/")
        book_id = str(meta.get("book_id") or (parts[1] if len(parts) > 2 else ""))
        chapter_id = str(meta.get("chapter_id") or Path(rel).stem)
        chapter_order = str(meta.get("order") or "")
        doc_kind = "book"
    else:
        book_id = ""
        chapter_id = ""
        chapter_order = ""
        doc_kind = "survey" if Path(rel).stem.endswith("综述") else "note"
    for chunk in chunks:
        chunk["doc_kind"] = doc_kind
        chunk["book_id"] = book_id
        chunk["chapter_id"] = chapter_id
        chunk["chapter_order"] = chapter_order


def _line_range(text: str, start_line: int) -> tuple[int, int]:
    """返回 text 去掉首尾空白后的 (起始行, 结束行)，均为 1-based 物理行号。"""
    if not text.strip():
        return start_line, start_line
    lead = len(text) - len(text.lstrip())
    begin = start_line + text[:lead].count("\n")
    end = start_line + text[: len(text.rstrip())].count("\n")
    return begin, max(begin, end)


def _split_by_headings(body: str, file_path: str, topic, tags, start_line: int = 1) -> list[dict]:
    h2_pattern = re.compile(r"^(## .+)$", re.MULTILINE)
    splits = h2_pattern.split(body)

    chunks: list[dict] = []
    line = start_line
    if splits and splits[0].strip():
        _add_chunks(splits[0], file_path, topic, tags, None, chunks, line)
    if splits:
        line += splits[0].count("\n")

    for i in range(1, len(splits), 2):
        heading = splits[i].strip() if i < len(splits) else ""
        content = splits[i + 1] if i + 1 < len(splits) else ""
        # 标题本身不换行，正文从标题之后的那一行开始
        content_line = line + splits[i].count("\n")
        line = content_line + content.count("\n")
        section_title = re.sub(r"^##\s*", "", heading)
        if content.strip():
            _add_chunks(content, file_path, topic, tags, section_title, chunks, content_line)

    return chunks


def _add_chunks(content: str, file_path: str, topic, tags, section_title, chunks, start_line: int = 1):
    if len(content) <= MAX_CHUNK_CHARS:
        begin, end = _line_range(content, start_line)
        chunks.append(_make_chunk(content, file_path, topic, tags, section_title, begin, end))
        return

    h3_pattern = re.compile(r"^(### .+)$", re.MULTILINE)
    splits = h3_pattern.split(content)

    if len(splits) > 1:
        line = start_line
        if splits[0].strip():
            _add_paragraph_chunks(splits[0], file_path, topic, tags, section_title, chunks, line)
        line += splits[0].count("\n")
        for i in range(1, len(splits), 2):
            heading = splits[i].strip() if i < len(splits) else ""
            sub_content = splits[i + 1] if i + 1 < len(splits) else ""
            sub_line = line + splits[i].count("\n")
            line = sub_line + sub_content.count("\n")
            sub_title = re.sub(r"^###\s*", "", heading)
            full_title = f"{section_title} > {sub_title}" if section_title else sub_title
            if sub_content.strip():
                _add_paragraph_chunks(sub_content, file_path, topic, tags, full_title, chunks, sub_line)
    else:
        _add_paragraph_chunks(content, file_path, topic, tags, section_title, chunks, start_line)


def _add_paragraph_chunks(content: str, file_path: str, topic, tags, section_title, chunks, start_line: int = 1):
    if len(content) <= MAX_CHUNK_CHARS:
        begin, end = _line_range(content, start_line)
        chunks.append(_make_chunk(content, file_path, topic, tags, section_title, begin, end))
        return

    segments = _split_into_segments(content)
    overlap_size = max(OVERLAP_MIN_CHARS, int(MAX_CHUNK_CHARS * OVERLAP_RATIO))

    current = ""
    # current 内每个片段：(在 current 中的起始字符偏移, 片段原始起始行, 去空白后起始行, 去空白后结束行)。
    # 行号必须按片段表换算：片段之间用 "\n\n" 拼接，直接数 current 里的换行会把行号算偏
    # （片段自带的首尾空行 + 行内代码围栏等伪片段都会引入多余换行）。
    parts: list[tuple[int, int, int, int]] = []

    def _flush() -> None:
        if not current.strip() or not parts:
            return
        chunks.append(_make_chunk(current, file_path, topic, tags, section_title, parts[0][2], parts[-1][3]))

    def _append(seg: str, seg_line: int, seg_start: int, seg_end: int) -> None:
        nonlocal current
        if current:
            parts.append((len(current) + 2, seg_line, seg_start, seg_end))
            current = current + "\n\n" + seg
        else:
            current = seg
            parts.append((0, seg_line, seg_start, seg_end))

    def _overlap_tail() -> tuple[str, int, int]:
        """取 current 尾部作为下一块的重复前缀（不足 overlap 时丢弃），并按片段表定位起始行。"""
        if len(current) <= overlap_size:
            return "", 0, 0
        cut = len(current) - overlap_size
        tail_line = 0
        for offset, part_raw_line, _part_start, _part_end in parts:
            if offset > cut:
                break
            tail_line = part_raw_line + current[offset:cut].count("\n")
        return current[-overlap_size:], tail_line, parts[-1][3]

    def _reset_to_tail() -> None:
        nonlocal current, parts
        tail, tail_line, tail_end = _overlap_tail()
        current = tail
        if tail:
            lead = len(tail) - len(tail.lstrip())
            begin = tail_line + tail[:lead].count("\n")
            parts = [(0, tail_line, begin, tail_end)]
        else:
            parts = []

    offset_cursor = 0
    line_cursor = start_line
    for seg, seg_offset in segments:
        seg_line = line_cursor + content.count("\n", offset_cursor, seg_offset)
        offset_cursor = seg_offset + len(seg)
        line_cursor = seg_line + seg.count("\n")

        seg_stripped = seg.strip()
        if not seg_stripped:
            continue
        seg_start, seg_end = _line_range(seg, seg_line)

        if _is_table(seg_stripped):
            if current.strip():
                _flush()
                _reset_to_tail()
            chunks.append(_make_chunk(seg_stripped, file_path, topic, tags, section_title, seg_start, seg_end))
            continue

        if _is_code_block(seg_stripped):
            if current.strip():
                _flush()
                _reset_to_tail()
            chunks.append(_make_chunk(seg_stripped, file_path, topic, tags, section_title, seg_start, seg_end))
            continue

        if len(current) + len(seg) + 2 > MAX_CHUNK_CHARS and current:
            _flush()
            _reset_to_tail()
            _append(seg, seg_line, seg_start, seg_end)
        else:
            _append(seg, seg_line, seg_start, seg_end)

    _flush()


def _split_into_segments(content: str) -> list[tuple[str, int]]:
    """按代码块 / 表格 / 段落切分，返回 (片段文本, 片段在 content 内的起始偏移)。"""
    segments: list[tuple[str, int]] = []
    code_pattern = re.compile(r"(```[\s\S]*?```)", re.MULTILINE)
    table_pattern = re.compile(r"(\|.*\|(\n\|[-:|]+\|)?(\n\|.*\|)*)", re.MULTILINE)

    pos = 0
    while pos < len(content):
        code_match = code_pattern.search(content, pos)
        table_match = table_pattern.search(content, pos)

        if code_match is not None and (table_match is None or code_match.start() < table_match.start()):
            next_code_pos = code_match.start()
            if next_code_pos > pos:
                segments.append((content[pos:next_code_pos], pos))
            segments.append((code_match.group(1), next_code_pos))
            pos = code_match.end()
        elif table_match is not None:
            next_table_pos = table_match.start()
            if next_table_pos > pos:
                segments.append((content[pos:next_table_pos], pos))
            segments.append((table_match.group(1), next_table_pos))
            pos = table_match.end()
        else:
            cursor = pos
            for paragraph in re.split(r"\n{2,}", content[pos:]):
                segments.append((paragraph, cursor))
                cursor += len(paragraph)
                sep = re.match(r"\n{2,}", content[cursor:])
                if sep:
                    cursor += sep.end()
            break

    return segments


def _is_table(text: str) -> bool:
    lines = text.strip().split("\n")
    if len(lines) < 2:
        return False

    first_line = lines[0].strip()
    if not first_line.startswith("|") or not first_line.endswith("|"):
        return False

    second_line = lines[1].strip()
    return second_line.startswith("|") and bool(re.match(r"^\|[-:|]+\|$", second_line))


def _is_code_block(text: str) -> bool:
    text = text.strip()
    return text.startswith("```") and text.endswith("```")


def _make_chunk(
    content: str,
    file_path: str,
    topic,
    tags,
    section_title,
    start_line: int | None = None,
    end_line: int | None = None,
) -> dict:
    chunk_id = hashlib.sha256(f"{file_path}::{section_title or ''}::{content[:100]}".encode()).hexdigest()[:16]
    return {
        "id": chunk_id,
        "content": content.strip(),
        "file_path": file_path,
        "topic": topic,
        "tags": tags,
        "section_title": section_title,
        "start_line": start_line,
        "end_line": end_line,
    }
