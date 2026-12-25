"""PDF 内嵌文字层 → Markdown（基于 MIT 许可 pdfplumber，纯文本/矢量线解析，绝不使用 OCR）。

设计边界：
- 只读取 PDF 内嵌文字层与表格线框；不渲染页面、不调用 OCR / 视觉模型、不依赖 AGPL 的 PyMuPDF。
- 纯扫描件/整本无有效文字层抛 ScannedPdfError（交由上层写入 Inbox 转换失败项，不产空白笔记）。
- 部分页面无文字层时在该页标注「未检测到文字层，不做 OCR」，其余文字页正常输出。
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

MIN_BODY_CHARS = 30
_PAGE_NUM_RE = re.compile(
    r"^(?:第\s*\d+\s*页|Page\s+\d+(?:\s*/\s*\d+)?|\d+\s*/\s*\d+|[-—]\s*\d+\s*[-—]|\d{1,4})$",
    re.IGNORECASE,
)
_LIST_ITEM_RE = re.compile(r"^(?:[-*•+]|\d+[.、)])\s+")
_SENTENCE_END_RE = re.compile(r"[。！？.!?;；:：…）)」』]$")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f\u200b-\u200f\ufeff]")


class ScannedPdfError(ValueError):
    """PDF 无足够内嵌文字层（疑似扫描件），当前版本不做 OCR。"""


def _load_pdfplumber():
    try:
        import pdfplumber
    except ImportError as e:
        raise RuntimeError(
            "PDF 导入依赖 pdfplumber 未安装，请运行 uv sync --extra dev --extra rag --extra ingest"
        ) from e
    return pdfplumber


def is_page_number_line(text: str) -> bool:
    return bool(_PAGE_NUM_RE.match((text or "").strip()))


def _clean_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    text = _CTRL_CHARS_RE.sub("", text).replace("\r", "\n")
    parts = [p.strip() for p in text.split("\n") if p.strip()]
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _clean_table_rows(rows: Any) -> list[list[str]]:
    if not isinstance(rows, list):
        return []
    cleaned: list[list[str]] = []
    for row in rows:
        if not isinstance(row, list):
            continue
        cells = [_clean_cell(c).replace("|", r"\|") for c in row]
        if any(cells):
            cleaned.append(cells)
    if not cleaned:
        return []
    width = max(len(r) for r in cleaned)
    if width < 2:
        return []
    return [r + [""] * (width - len(r)) for r in cleaned]


def format_table_markdown(rows: Any) -> str:
    """把 pdfplumber extract() 的二维表转成 GFM 表格；非表格小框或单行框返回空串。"""
    cleaned = _clean_table_rows(rows)
    if len(cleaned) < 2:
        return ""
    header = cleaned[0]
    sep = ["---"] * len(header)
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(sep) + " |"]
    for row in cleaned[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _heading_level(text: str, size: float, bold: bool, body_size: float) -> int:
    text = (text or "").strip()
    if not text or body_size <= 0:
        return 0
    if _LIST_ITEM_RE.match(text):
        return 0
    if size >= body_size * 1.5 and len(text) <= 80:
        return 2
    if (
        len(text) <= 70
        and not text.endswith(("。", ".", "！", "?", "？"))
        and ((size >= body_size * 1.18 and bold) or size >= body_size * 1.25)
    ):
        return 3
    return 0


def line_to_markdown(text: str, size: float, bold: bool, body_size: float) -> str:
    level = _heading_level(text, size, bold, body_size)
    clean = (text or "").strip()
    return f"{'#' * level} {clean}" if level else clean


def _is_ascii_alnum_char(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _can_join(prev_text: str, next_text: str) -> bool:
    if not prev_text or not next_text:
        return False
    if _SENTENCE_END_RE.search(prev_text) or _LIST_ITEM_RE.match(next_text) or _LIST_ITEM_RE.match(prev_text):
        return False
    return True


def _join_pair(prev_text: str, next_text: str) -> str:
    sep = " " if (_is_ascii_alnum_char(prev_text[-1]) and _is_ascii_alnum_char(next_text[0])) else ""
    return prev_text + sep + next_text


def merge_wrapped_lines(items: list[tuple[str, bool]]) -> list[str]:
    """合并被 PDF 硬换行拆开的连续正文段（标题项保持独立并截断合并）。"""
    out: list[str] = []
    buffer = ""
    for text, is_heading in items:
        clean = (text or "").strip()
        if not clean:
            continue
        if is_heading:
            if buffer:
                out.append(buffer)
                buffer = ""
            out.append(clean)
            continue
        if not buffer:
            buffer = clean
        elif _can_join(buffer, clean):
            buffer = _join_pair(buffer, clean)
        else:
            out.append(buffer)
            buffer = clean
    if buffer:
        out.append(buffer)
    return out


def _in_table_bbox(obj: dict, bboxes: list[tuple], tol: float = 1.5) -> bool:
    x0, top = obj.get("x0", 0), obj.get("top", 0)
    x1, bottom = obj.get("x1", x0), obj.get("bottom", top)
    for left, btop, right, bbottom in bboxes:
        if left - tol <= x0 and x1 <= right + tol and btop - tol <= top and bottom <= bbottom + tol:
            return True
    return False


def _line_font_info(line: dict) -> tuple[float, bool]:
    chars = [c for c in (line.get("chars") or []) if c.get("text", "").strip()]
    if not chars:
        return 11.0, False
    sizes = Counter(round(float(c.get("size", 11.0)), 1) for c in chars)
    dominant_size = sizes.most_common(1)[0][0]
    bold_count = sum(
        1
        for c in chars
        if any(tag in str(c.get("fontname", "")).lower() for tag in ("bold", "black", "heavy", "semibold"))
    )
    return dominant_size, bold_count > len(chars) / 2


def _table_plain_chars(rows: list[list[str]]) -> int:
    return sum(len(re.sub(r"\s", "", c.replace("\\|", "|"))) for row in rows for c in row)


def pdf_to_markdown(file_path: str, *, min_body_chars: int = MIN_BODY_CHARS) -> str:
    """提取 PDF 内嵌文字层为 Markdown（含分页标注与 GFM 表格，不做 OCR）。"""
    pdfplumber = _load_pdfplumber()
    path = Path(file_path)
    if not path.is_file():
        raise ValueError(f"PDF 文件不存在: {file_path}")

    pages_data: list[dict[str, Any]] = []
    try:
        with pdfplumber.open(str(path)) as pdf:
            for page_num, page in enumerate(pdf.pages, 1):
                height = float(page.height or 792)
                try:
                    found_tables = page.find_tables() or []
                except Exception:
                    found_tables = []
                bboxes = [tuple(t.bbox) for t in found_tables if getattr(t, "bbox", None)]

                filtered = page.filter(
                    lambda obj, _bboxes=bboxes: not (obj.get("object_type") == "char" and _in_table_bbox(obj, _bboxes))
                )
                raw_lines = filtered.extract_text_lines(layout=False, return_chars=True, strip=True) or []

                line_items: list[dict[str, Any]] = []
                char_sizes: list[float] = []
                for ln in raw_lines:
                    text = str(ln.get("text") or "").strip()
                    if not text:
                        continue
                    top = float(ln.get("top") or 0)
                    bottom = float(ln.get("bottom") or top + 11)
                    size, bold = _line_font_info(ln)
                    in_margin = bottom < height * 0.09 or top > height * 0.90
                    is_pagenum = top > height * 0.85 and is_page_number_line(text)
                    if not (in_margin or is_pagenum):
                        char_sizes.extend([size] * max(1, len(text)))
                    line_items.append(
                        {
                            "top": top,
                            "bottom": bottom,
                            "text": text,
                            "size": size,
                            "bold": bold,
                            "drop": in_margin or is_pagenum,
                        }
                    )

                table_blocks: list[tuple[float, str, int]] = []
                for t in found_tables:
                    bbox = getattr(t, "bbox", None)
                    if not bbox:
                        continue
                    try:
                        extracted = t.extract()
                    except Exception:
                        continue
                    rows = _clean_table_rows(extracted)
                    md_table = format_table_markdown(rows)
                    if md_table:
                        table_blocks.append((float(bbox[1]), md_table, _table_plain_chars(rows)))

                pages_data.append(
                    {
                        "page_num": page_num,
                        "height": height,
                        "lines": line_items,
                        "char_sizes": char_sizes,
                        "tables": table_blocks,
                    }
                )
    except ScannedPdfError:
        raise
    except Exception as e:
        raise ValueError(f"PDF 已加密、受密码保护或文件无法解析: {e}") from e

    if not pages_data:
        raise ScannedPdfError("PDF 没有任何页面，无法提取文字层（不做 OCR）")

    all_sizes = [s for p in pages_data for s in p["char_sizes"]]
    body_font_size = Counter(all_sizes).most_common(1)[0][0] if all_sizes else 11.0

    out_pages: list[str] = []
    total_body_chars = 0

    for page in pages_data:
        kept = [ln for ln in page["lines"] if not ln["drop"]]

        # 页内按 top 排序合并正文行与表格块
        flow: list[tuple[float, str, Any]] = []
        for ln in kept:
            flow.append((ln["top"], "line", ln))
        for top, md_table, _chars in page["tables"]:
            flow.append((top, "table", md_table))
        flow.sort(key=lambda item: item[0])

        body_chars = sum(_chars for _top, _md, _chars in page["tables"])
        rendered_blocks: list[str] = []
        body_run: list[tuple[str, bool]] = []

        prev_bottom: float | None = None
        for _top, kind, payload in flow:
            if kind == "table":
                rendered_blocks.extend(merge_wrapped_lines(body_run))
                body_run = []
                rendered_blocks.append(str(payload))
                prev_bottom = None
                continue
            ln = payload
            text = str(ln["text"])
            body_chars += len(re.sub(r"\s", "", text))
            level = _heading_level(text, float(ln["size"]), bool(ln["bold"]), body_font_size)
            if level:
                rendered_blocks.extend(merge_wrapped_lines(body_run))
                body_run = []
                rendered_blocks.append(f"{'#' * level} {text}")
                prev_bottom = None
                continue
            if prev_bottom is not None and float(ln["top"]) - prev_bottom > body_font_size * 1.0:
                rendered_blocks.extend(merge_wrapped_lines(body_run))
                body_run = []
            body_run.append((text, False))
            prev_bottom = float(ln["bottom"])
        rendered_blocks.extend(merge_wrapped_lines(body_run))

        total_body_chars += body_chars
        header = f"> 第 {page['page_num']} 页"
        if rendered_blocks:
            out_pages.append(header + "\n\n" + "\n\n".join(rendered_blocks))
        else:
            out_pages.append(f"{header}\n\n> 本页未检测到内嵌文字层（扫描或纯图片页），不做 OCR，已跳过。")

    if total_body_chars < min_body_chars:
        raise ScannedPdfError(
            f"PDF 未提取到足够的内嵌文字层（正文仅 {total_body_chars} 字符，疑似扫描件或纯图片 PDF，当前版本不做 OCR）"
        )

    return "\n\n".join(out_pages).strip()
