"""chunker 行号跟踪测试：行号必须是相对 .md 文件的 1-based 物理行号。"""

from __future__ import annotations

import hashlib

from sidecar.rag.chunker import _make_chunk, chunk_file


def _lines(text: str) -> list[str]:
    return text.splitlines()


class TestFrontmatterOffset:
    def test_frontmatter_lines_are_counted(self) -> None:
        text = "---\ntopic: AI\ntags:\n  - RAG\n---\n\n## 第一节\n\n正文第一行\n正文第二行\n"
        chunks = chunk_file("Notes/fm.md", text)

        assert len(chunks) == 1
        # frontmatter 占 1-5 行，空行 6，标题 7，正文 8 起
        assert chunks[0]["start_line"] == 9
        assert chunks[0]["end_line"] == 10
        assert _lines(text)[chunks[0]["start_line"] - 1] == "正文第一行"

    def test_without_frontmatter_starts_at_line_one(self) -> None:
        text = "正文第一行\n正文第二行\n\n## 小节\n\n内容\n"
        chunks = chunk_file("Notes/plain.md", text)

        assert chunks[0]["start_line"] == 1
        assert chunks[0]["end_line"] == 2

    def test_preamble_before_first_heading(self) -> None:
        text = "---\ntopic: X\n---\n\n# 标题\n\n前言段落\n\n## 正文节\n\n内容\n"
        chunks = chunk_file("Notes/preamble.md", text)

        # 前言块：第 5 行（# 标题）到第 7 行（前言段落）
        assert chunks[0]["start_line"] == 5
        assert chunks[0]["end_line"] == 7
        # 正文节从第 11 行开始
        assert chunks[1]["start_line"] == 11
        assert chunks[1]["end_line"] == 11


class TestSectionsAndSubsections:
    def test_each_section_tracks_its_own_lines(self) -> None:
        text = "## 一\n\n一的内容\n\n## 二\n\n二的内容第一行\n二的内容第二行\n\n## 三\n\n三的内容\n"
        chunks = chunk_file("Notes/sections.md", text)

        assert [c["section_title"] for c in chunks] == ["一", "二", "三"]
        assert [(c["start_line"], c["end_line"]) for c in chunks] == [(3, 3), (7, 8), (12, 12)]

    def test_subsection_split_uses_absolute_lines(self) -> None:
        long_block = "长内容段落。" * 60
        text = (
            "---\ntopic: T\n---\n\n"
            "## 主节\n\n"
            f"{long_block}\n\n"
            "### 子节甲\n\n"
            f"{long_block}\n\n"
            "### 子节乙\n\n"
            f"{long_block}\n"
        )
        chunks = chunk_file("Notes/sub.md", text)

        assert chunks[0]["section_title"] == "主节"
        assert chunks[0]["start_line"] == 7
        sub_a = next(c for c in chunks if c["section_title"] == "主节 > 子节甲")
        sub_b = next(c for c in chunks if c["section_title"] == "主节 > 子节乙")
        assert sub_a["start_line"] == 11
        assert sub_b["start_line"] == 15
        for chunk in chunks:
            assert chunk["start_line"] <= chunk["end_line"]
            assert chunk["start_line"] > 1  # frontmatter 之后，绝不能回到正文前


class TestParagraphSplit:
    def test_long_section_keeps_lines_inside_section(self) -> None:
        para_a = "甲段落的内容。" * 70
        para_b = "乙段落的内容。" * 70
        para_c = "丙段落的内容。" * 70
        text = f"---\ntopic: L\n---\n\n## 长节\n\n{para_a}\n\n{para_b}\n\n{para_c}\n"

        chunks = chunk_file("Notes/long.md", text)

        assert len(chunks) > 1
        assert chunks[0]["start_line"] == 7
        for chunk in chunks:
            assert 7 <= chunk["start_line"] <= chunk["end_line"] <= 11
            # 每块的首行必须真的落在对应物理行
            line_text = _lines(text)[chunk["start_line"] - 1]
            assert chunk["content"].splitlines()[0][:4] in line_text

    def test_oversized_single_paragraph_does_not_collapse_to_file_start(self) -> None:
        text = "---\ntopic: L\n---\n\n## 头\n\n" + ("\n\n".join(["内容段落。" * 100] * 4)) + "\n"
        chunks = chunk_file("Notes/big.md", text)

        assert len(chunks) >= 2
        assert all(chunk["start_line"] >= 7 for chunk in chunks)


class TestChunkContract:
    def test_chunk_id_formula_unchanged(self) -> None:
        chunk = _make_chunk("正文内容", "Notes/x.md", "AI", ["t"], "小节", 3, 4)
        expected = hashlib.sha256("Notes/x.md::小节::正文内容".encode()).hexdigest()[:16]

        assert chunk["id"] == expected
        assert chunk["start_line"] == 3
        assert chunk["end_line"] == 4

    def test_make_chunk_defaults_to_no_line_info(self) -> None:
        chunk = _make_chunk("正文内容", "Notes/x.md", "AI", [], None)

        assert chunk["start_line"] is None
        assert chunk["end_line"] is None

    def test_empty_file_has_no_chunks(self) -> None:
        assert chunk_file("Notes/empty.md", "") == []

    def test_code_block_chunk_keeps_its_own_line_range(self) -> None:
        code = "```python\n" + "\n".join(f"print({i})" for i in range(30)) + "\n```"
        text = "---\ntopic: T\n---\n\n## 代码节\n\n" + ("填充段落。" * 180) + "\n\n" + code + "\n"
        chunks = chunk_file("Notes/code.md", text)

        code_chunks = [c for c in chunks if c["content"].startswith("```python")]
        assert len(code_chunks) == 1
        start = code_chunks[0]["start_line"]
        assert _lines(text)[start - 1] == "```python"
        assert code_chunks[0]["end_line"] == start + 31
