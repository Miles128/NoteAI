"""PDF 文字层导入 Markdown 测试：pdfplumber 提取、不做 OCR、Raw 归档、Inbox 失败闭环。"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

import pytest
from sidecar.pending_items import collect_pending_items

from config import config
from modules.file_converter import FileConverterManager, PDFConverter
from modules.file_preview import FilePreviewer


def _pdf_text(x: float, y: float, size: float, s: str) -> str:
    safe = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"BT /F1 {size} Tf 1 0 0 1 {x} {y} Tm ({safe}) Tj ET\n"


def _build_pdf(page_streams: list[str]) -> bytes:
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(page_streams)))
    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_streams)} >>".encode("ascii"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for i, stream_text in enumerate(page_streams):
        stream = stream_text.encode("latin-1")
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>".encode(
                "ascii"
            )
        )
        objs.append(f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for idx, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{idx} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode("ascii") + b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode("ascii")
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    return bytes(out)


def _rich_pdf_bytes(pages: int = 3) -> bytes:
    header = _pdf_text(50, 750, 9, "Acme Confidential Header Label")
    streams: list[str] = []
    for p in range(1, pages + 1):
        s = header
        if p == 1:
            s += _pdf_text(50, 690, 20, "Quarterly Architecture Report")
            s += _pdf_text(50, 650, 11, "The system uses event sourcing for state")
            s += _pdf_text(50, 636, 11, "recovery across service restarts today.")
            for y in (580, 560, 540):
                s += f"50 {y} m 250 {y} l S\n"
            for x in (50, 150, 250):
                s += f"{x} 540 m {x} 580 l S\n"
            s += (
                _pdf_text(60, 566, 10, "Component")
                + _pdf_text(160, 566, 10, "Role")
                + _pdf_text(60, 546, 10, "Gateway")
                + _pdf_text(160, 546, 10, "Ingress")
            )
        else:
            s += _pdf_text(
                50, 680, 11, f"Body paragraph content on page {p} explaining architecture decisions clearly."
            )
        s += _pdf_text(290, 25, 9, str(p))
        streams.append(s)
    return _build_pdf(streams)


def _scanned_pdf_bytes(pages: int = 2) -> bytes:
    # 只有矢量线条、没有任何文字绘制指令：模拟纯扫描/纯图片页
    ops = ""
    for i in range(6):
        y = 120 + i * 80
        ops += f"60 {y} m 540 {y} l S\n"
    return _build_pdf([ops for _ in range(pages)])


@pytest.fixture
def pdf_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    ws = tmp_path / "ws"
    (ws / "Notes").mkdir(parents=True)
    (ws / "wiki").mkdir(parents=True)
    (ws / "Raw").mkdir(parents=True)
    (ws / "schema.md").write_text(
        "# s\n<!-- noteai-schema-version: 2 -->\n<!-- noteai-schema-configured -->\n", encoding="utf-8"
    )
    monkeypatch.setattr(config, "workspace_path", str(ws), raising=False)
    monkeypatch.setattr(config, "ai_enabled", False, raising=False)
    monkeypatch.setattr(config, "ai_compile_enabled", False, raising=False)
    monkeypatch.setattr(config, "ingest_auto_enabled", True, raising=False)
    return ws


def test_pdf_text_layer_to_markdown_structure_and_table(pdf_env: Path) -> None:
    src = pdf_env / "report.pdf"
    src.write_bytes(_rich_pdf_bytes(3))

    md = PDFConverter().to_markdown(str(src))

    assert md.startswith("# report\n\n")
    assert "## Quarterly Architecture Report" in md
    assert "The system uses event sourcing for state recovery across service restarts today." in md
    assert "| Component | Role |" in md
    assert "| Gateway | Ingress |" in md
    # 表格字符不应在正文行里重复出现
    assert md.count("Gateway") == 1
    assert "> 第 1 页" in md and "> 第 3 页" in md
    assert "Acme Confidential Header Label" not in md


def test_pure_scanned_pdf_rejected_without_ocr_and_no_blank_note(pdf_env: Path) -> None:
    from modules.pdf_markdown import ScannedPdfError, pdf_to_markdown

    src = pdf_env / "scan.pdf"
    src.write_bytes(_scanned_pdf_bytes(2))

    with pytest.raises(ScannedPdfError, match="OCR"):
        pdf_to_markdown(str(src))

    notes_dir = pdf_env / "Notes"
    result = FileConverterManager().convert_file(str(src), str(notes_dir), assign_topic=False)

    assert result["success"] is False
    assert "文字层" in result["error"] and "OCR" in result["error"]
    assert list(notes_dir.rglob("*.pdf.md")) == []
    assert list(notes_dir.rglob("*scan*.md")) == []


def test_scanned_pdf_enters_inbox_convert_fail(pdf_env: Path) -> None:
    src = pdf_env / "Raw" / "scan.pdf"
    src.write_bytes(_scanned_pdf_bytes(2))

    results = FileConverterManager().convert_batch([str(src)], str(pdf_env / "Notes"), assign_topic=False)
    assert results[0]["success"] is False

    items = collect_pending_items(str(pdf_env))
    convert_fails = [i for i in items if i.get("type") == "convert_fail" and str(i.get("file", "")).endswith(".pdf")]
    assert len(convert_fails) == 1
    assert "OCR" in convert_fails[0]["error"]
    assert list((pdf_env / "Notes").rglob("*.md")) == []


def test_mixed_text_and_scanned_pages_mark_skipped_pages(pdf_env: Path) -> None:
    body = _pdf_text(50, 650, 11, "First page embedded text content for mixed pdf verification.") + _pdf_text(
        50, 630, 11, "Additional context ensures enough body characters pass threshold."
    )
    scan_graphics = "60 200 m 540 200 l S\n60 300 m 540 300 l S\n"
    pdf = _build_pdf([body, scan_graphics, body.replace("First", "Third")])
    src = pdf_env / "mixed.pdf"
    src.write_bytes(pdf)

    md = PDFConverter().to_markdown(str(src))

    assert "First page embedded text content" in md
    assert "Third page embedded text content" in md
    assert "第 2 页" in md and "不做 OCR" in md


def test_convert_raw_archive_and_idempotent_skip(pdf_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = pdf_env / "Raw" / "paper.pdf"
    src.write_bytes(_rich_pdf_bytes(2))
    notes_dir = pdf_env / "Notes"

    r1 = FileConverterManager().convert_file(
        str(src), str(notes_dir), assign_topic=False, raw_path=str(pdf_env / "Raw")
    )
    assert r1["success"] is True, r1["error"]
    assert r1.get("source_sha256")
    out1 = Path(r1["output_path"])
    assert out1.is_file()
    from utils.text_utils import parse_frontmatter

    fm, _body = parse_frontmatter(out1.read_text(encoding="utf-8"))
    assert str(fm.get("source", "")).endswith(".pdf")

    r2 = FileConverterManager().convert_file(
        str(src), str(notes_dir), assign_topic=False, raw_path=str(pdf_env / "Raw")
    )
    assert r2["success"] is True and r2.get("skipped") is True
    assert len(list(notes_dir.rglob("*.md"))) == 1


def test_format_table_markdown_sanitizes_and_skips_tiny_tables() -> None:
    from modules.pdf_markdown import format_table_markdown

    table = format_table_markdown([["Name", "Desc"], ["a|b", "line1\nline2"], ["", ""], None])
    assert "| Name | Desc |" in table
    assert "| --- | --- |" in table or "|---|---|" in table
    assert r"a\|b" in table and "line1 line2" in table
    assert format_table_markdown([["only one cell"]]) == ""
    assert format_table_markdown([["h1", "h2"]]) == ""
    assert format_table_markdown([]) == ""


def test_merge_wrapped_lines_cjk_english_and_boundaries() -> None:
    from modules.pdf_markdown import merge_wrapped_lines

    assert merge_wrapped_lines([("这是被折行打断的", False), ("中文句子结束。", False)]) == [
        "这是被折行打断的中文句子结束。"
    ]
    assert merge_wrapped_lines([("This is a wrapped", False), ("English sentence.", False)]) == [
        "This is a wrapped English sentence."
    ]
    assert merge_wrapped_lines([("Ended with period.", False), ("New sentence.", False)]) == [
        "Ended with period.",
        "New sentence.",
    ]
    assert merge_wrapped_lines([("Big Title", True), ("body text.", False)]) == ["Big Title", "body text."]
    assert merge_wrapped_lines([("lead in", False), ("- bullet item", False)]) == ["lead in", "- bullet item"]


def test_page_number_and_heading_helpers() -> None:
    from modules.pdf_markdown import is_page_number_line, line_to_markdown

    assert is_page_number_line("Page 12") is True
    assert is_page_number_line("第 3 页") is True
    assert is_page_number_line("12 / 40") is True
    assert is_page_number_line("- 5 -") is True
    assert is_page_number_line("Chapter 12 is long") is False

    assert line_to_markdown("Chapter One", 20.0, False, 11.0).startswith("## ")
    assert line_to_markdown("Body sentence without heading", 11.0, False, 11.0) == "Body sentence without heading"


def test_corrupted_and_password_pdf_fail_cleanly(pdf_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bad = pdf_env / "broken.pdf"
    bad.write_bytes(b"%PDF-1.4\nbroken garbage content")
    result = FileConverterManager().convert_file(str(bad), str(pdf_env / "Notes"), assign_topic=False)
    assert result["success"] is False and result["error"]
    assert not list((pdf_env / "Notes").rglob("broken*.md"))

    import pdfplumber

    def fake_open(*_a, **_kw):
        raise RuntimeError("Password required")

    monkeypatch.setattr(pdfplumber, "open", fake_open)
    from modules.pdf_markdown import pdf_to_markdown

    with pytest.raises(ValueError, match="加密|密码|无法解析"):
        pdf_to_markdown(str(bad))


def test_missing_pdfplumber_gives_actionable_message(pdf_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.pdf_markdown import pdf_to_markdown

    monkeypatch.setitem(sys.modules, "pdfplumber", None)
    with pytest.raises(RuntimeError, match="pdfplumber"):
        pdf_to_markdown(str(pdf_env / "any.pdf"))


def test_pdf_path_uses_no_agpl_fitz_or_ocr(pdf_env: Path) -> None:
    src = pdf_env / "clean.pdf"
    src.write_bytes(_rich_pdf_bytes(1))
    _ = PDFConverter().to_markdown(str(src))
    for forbidden in ("fitz", "pymupdf", "pymupdf4llm", "pytesseract", "easyocr", "rapidocr_onnxruntime", "torch"):
        assert forbidden not in sys.modules, f"forbidden dependency loaded in PDF path: {forbidden}"


def test_pdf_post_process_preserves_newlines_and_tables() -> None:
    sample = "## Heading\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\nBody line one.\nBody line two.\n\n\n\nEnd."
    out = PDFConverter()._post_process(sample, "/tmp/x.pdf")
    assert "\n" in out
    assert "| A | B |\n| --- | --- |\n| 1 | 2 |" in out
    assert "\n\n\n" not in out


def test_pdf_watcher_auto_converts_created_pdf(pdf_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from sidecar.workspace_watcher import WorkspaceWatcher

    called: list[str] = []
    host = SimpleNamespace(
        _auto_convert_new_file=lambda path: called.append(path),
        _auto_process_md_file=lambda _p: None,
        _start_task=lambda *_a, **_kw: True,
        _invalidate_cache=lambda: None,
        _send_response=lambda _r: None,
        _auto_rebuild_rag_index=lambda: None,
    )
    watcher = WorkspaceWatcher(host)
    src = pdf_env / "inbox_drop.pdf"
    src.write_bytes(_rich_pdf_bytes(1))
    try:
        watcher.on_file_changed("created", str(src), is_directory=False)
        assert str(src) in called
    finally:
        if watcher._debounce_timer is not None:
            watcher._debounce_timer.cancel()


def test_pdf_allowlists_preview_and_compiler_consistency(pdf_env: Path) -> None:
    from sidecar.handlers.workspace_handler import FILE_TREE_SUFFIXES
    from sidecar.workspace_watcher import WATCHED_WORKSPACE_SUFFIXES

    from modules.file_converter import FileConverterManager
    from modules.folder_watcher import SUPPORTED_WATCHED_EXTENSIONS
    from utils.note_compiler import should_compile_file

    formats = set(FileConverterManager.get_supported_formats())
    assert ".pdf" in formats
    assert formats | {".md"} == SUPPORTED_WATCHED_EXTENSIONS
    assert ".pdf" in FILE_TREE_SUFFIXES
    assert ".pdf" in WATCHED_WORKSPACE_SUFFIXES
    assert should_compile_file(pdf_env / "Notes" / "a.md", {"source": "Raw/a.pdf"}) is True

    app_ts = (Path(__file__).resolve().parents[2] / "webui" / "js" / "app.ts").read_text(encoding="utf-8")
    assert "'.pdf'" in app_ts
    commands_rs = (Path(__file__).resolve().parents[2] / "src-tauri" / "src" / "commands.rs").read_text(
        encoding="utf-8"
    )
    dialog_block = commands_rs[commands_rs.index("pub async fn open_file_dialog") :]
    dialog_block = dialog_block[: dialog_block.index("Ok(files")]
    assert '"pdf"' in dialog_block


def test_pdf_preview_markdown_readonly_and_scanned_message(pdf_env: Path) -> None:
    good = pdf_env / "view.pdf"
    good.write_bytes(_rich_pdf_bytes(2))
    previewer = FilePreviewer(str(pdf_env))
    assert previewer.can_preview(str(good)) is True

    data = previewer.get_preview_data(str(good))
    assert data["success"] is True
    assert data["type"] == "docx" and data["content_kind"] == "markdown"
    decoded = base64.b64decode(data["content_b64"]).decode("utf-8")
    assert "Quarterly Architecture Report" in decoded and "| Component | Role |" in decoded

    scan = pdf_env / "scan_preview.pdf"
    scan.write_bytes(_scanned_pdf_bytes(2))
    scan_data = previewer.get_preview_data(str(scan))
    assert scan_data["success"] is False
    assert "文字层" in scan_data["error"] or "OCR" in scan_data["error"]
