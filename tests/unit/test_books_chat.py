"""单元测试：书籍阅读问答上下文构建（P3）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from sidecar.books import chat, store

from config import config


def _write_chapter(book_dir: Path, filename: str, chapter_id: str, order: int, title: str, body: str) -> None:
    path = book_dir / "chapters" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\nchapter_id: {chapter_id}\norder: {order}\ntitle: {title}\n---\n\n{body}",
        encoding="utf-8",
    )


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "Notes").mkdir()
    previous = config.workspace_path
    config.workspace_path = str(ws)
    yield ws
    config.workspace_path = previous


@pytest.fixture
def book(workspace: Path) -> tuple[str, Path]:
    manifest = store.create_book(workspace, title="测试书")
    book_id = manifest["id"]
    book_dir = workspace / "books" / book_id
    _write_chapter(
        book_dir,
        "001-c01.md",
        "c01",
        1,
        "第一章",
        "# 第一章\n\n## 定义\n\n梯度下降是一种优化算法，用于最小化损失函数。\n\n## 小节\n\n学习率决定步长。",
    )
    _write_chapter(
        book_dir,
        "002-c02.md",
        "c02",
        2,
        "第二章",
        "# 第二章\n\n## 链式法则\n\n反向传播利用链式法则计算梯度。",
    )
    _write_chapter(
        book_dir,
        "003-c03.md",
        "c03",
        3,
        "第三章",
        "# 第三章\n\n## 正则化\n\n正则化用于缓解过拟合。",
    )
    return book_id, book_dir


def test_tokens_and_score() -> None:
    tokens = chat._tokens("RAG 梯度下降")
    assert "rag" in tokens
    assert {"梯度", "度下", "下降"} <= set(tokens)
    assert chat._score([], "任何文本") == 0.0
    related = chat._score(chat._tokens("反向传播"), "反向传播利用链式法则计算梯度。")
    unrelated = chat._score(chat._tokens("反向传播"), "正则化用于缓解过拟合。")
    assert related > 0
    assert unrelated == 0.0
    repeated = chat._score(["梯度"], "梯度 " * 10)
    assert repeated == 3.0  # 单 token 命中数封顶 3


def test_chunk_text_short_and_long() -> None:
    assert chat._chunk_text("短文本", limit=10) == ["短文本"]
    assert chat._chunk_text("", limit=10) == [""]

    text = "第一段落。\n\n第二段落。\n\n第三段落。"
    chunks = chat._chunk_text(text, limit=12)
    assert chunks == ["第一段落。\n\n第二段落。", "第三段落。"]

    long_para = "字" * 25
    chunks = chat._chunk_text(long_para, limit=10)
    assert chunks == ["字" * 10, "字" * 10, "字" * 5]


def test_split_sections_uses_h2_to_h4_only() -> None:
    body = "# 一级标题\n\n导语。\n\n## 定义\n\n定义正文。\n\n#### 细节\n\n细节正文。"
    sections = chat._split_sections(body)
    headings = [section["heading"] for section in sections]
    assert headings == ["", "定义", "细节"]
    assert "导语。" in sections[0]["text"]
    assert sections[1]["text"].startswith("## 定义")
    assert "细节正文。" in sections[2]["text"]
    assert chat._split_sections("   ") == []


def test_acquire_gate_is_non_blocking_per_key() -> None:
    key = "unit-test-gate-key"
    first = chat.acquire_gate(key)
    assert first is not None
    assert chat.acquire_gate(key) is None
    other = chat.acquire_gate(key + "-other")
    assert other is not None
    try:
        first.release()
        again = chat.acquire_gate(key)
        assert again is first
        again.release()
    finally:
        other.release()
        with chat._GATE_GUARD:
            chat._GATE_LOCKS.pop(key, None)
            chat._GATE_LOCKS.pop(key + "-other", None)


def test_build_payload_chapter_scope_includes_adjacent_only(workspace: Path, book: tuple[str, Path]) -> None:
    book_id, _ = book
    payload = chat.build_payload(workspace, book_id, "c01", "chapter", "学习率 步长")

    assert payload["book_title"] == "测试书"
    assert payload["scope"] == "chapter"
    assert payload["chapters"] == ["c01", "c02"]
    assert "学习率" in payload["context"]
    assert "反向传播" not in payload["context"]
    assert "过拟合" not in payload["context"]
    citations = payload["citations"]
    assert citations
    first = citations[0]
    assert first["index"] == 1
    assert first["source_type"] == "book"
    assert first["book_id"] == book_id
    assert first["chapter_id"] == "c01"
    assert first["heading"] == "小节"
    assert first["source_label"] == "第一章 · 小节"
    assert first["file_path"] == f"books/{book_id}/chapters/001-c01.md"
    assert first["file_name"] == "001-c01.md"


def test_build_payload_book_scope_ranks_relevant_chapter(workspace: Path, book: tuple[str, Path]) -> None:
    book_id, _ = book
    payload = chat.build_payload(workspace, book_id, "c01", "book", "反向传播 链式法则")

    assert payload["scope"] == "book"
    assert payload["chapters"] == ["c01", "c02", "c03"]
    assert "反向传播" in payload["context"]
    assert payload["citations"][0]["chapter_id"] == "c02"
    assert all(citation["source_type"] == "book" for citation in payload["citations"])


def test_build_payload_chapter_scope_falls_back_to_current_chapter(workspace: Path, book: tuple[str, Path]) -> None:
    book_id, _ = book
    # 第三章不在第一章的相邻范围内，检索不到命中时应回退到当前章
    payload = chat.build_payload(workspace, book_id, "c01", "chapter", "正则化 过拟合")

    assert "过拟合" not in payload["context"]
    assert payload["citations"]
    assert all(citation["chapter_id"] in {"c01", "c02"} for citation in payload["citations"])


def test_build_payload_empty_book(workspace: Path) -> None:
    manifest = store.create_book(workspace, title="空书")
    payload = chat.build_payload(workspace, manifest["id"], "c01", "chapter", "任意问题")
    assert payload == {
        "book_title": "空书",
        "scope": "chapter",
        "context": "",
        "citations": [],
        "chapters": [],
    }


def test_build_source_payload_dedups_and_caps(workspace: Path, monkeypatch) -> None:
    results = []
    for index in range(12):
        if index == 3:
            results.append({"file_path": "Notes/empty.md", "content": "   "})
            continue
        results.append(
            {
                "file_path": "Notes/AI/rag.md" if index in (1, 2) else f"Notes/AI/{index}.md",
                "file_name": f"{index}.md",
                "content": f"素材内容 {index}",
                "source_label": f"素材 {index}",
                "section_title": f"小节 {index}",
                "topic": "AI",
                "doc_kind": "note",
                "score": 0.5,
            }
        )

    def fake_retrieve(query, **kwargs):
        assert query == "什么是 RAG"
        assert kwargs == {"doc_kinds": ["note", "survey"]}
        return {"results": results}

    monkeypatch.setattr("sidecar.rag.retriever.retrieve", fake_retrieve)
    payload = chat.build_payload(workspace, "b_unused", "", "source", "什么是 RAG")

    assert payload["book_title"] == ""
    assert payload["scope"] == "source"
    assert payload["chapters"] == []
    citations = payload["citations"]
    assert len(citations) == chat.MAX_SECTIONS
    # 同一文件只保留首个片段，空内容被跳过
    assert sum(1 for c in citations if c["file_path"] == "Notes/AI/rag.md") == 1
    assert all(c["file_path"] != "Notes/empty.md" for c in citations)
    assert citations[0]["index"] == 1
    assert citations[0]["source_label"] == "素材 0"
    assert citations[0]["heading"] == "小节 0"
    assert citations[0]["source_type"] == "note"
    assert citations[0]["score"] == 0.5


def test_build_source_payload_skips_missing_file_path_dedup(workspace: Path, monkeypatch) -> None:
    results = [
        {"file_path": "", "content": "片段一", "file_name": "a.md"},
        {"file_path": "", "content": "片段二"},
    ]
    monkeypatch.setattr("sidecar.rag.retriever.retrieve", lambda *a, **k: {"results": results})
    payload = chat._build_source_payload("问题")
    assert [c["index"] for c in payload["citations"]] == [1, 2]
    assert payload["citations"][1]["file_name"] == ""  # Path("").stem -> ""


def test_build_prompt_formats_scope_and_defaults() -> None:
    prompt = chat.build_prompt("我的书", "chapter", "", "", "为什么？")
    assert "《我的书》" in prompt
    assert chat.SCOPE_LABELS["chapter"] in prompt
    assert "（没有检索到直接相关的原文）" in prompt
    assert "无历史对话" in prompt
    assert "为什么？" in prompt

    prompt_unknown_scope = chat.build_prompt("", "unknown", "上下文", "历史", "问")
    assert "这本书" in prompt_unknown_scope
    assert chat.SCOPE_LABELS[chat.DEFAULT_SCOPE] in prompt_unknown_scope
    assert "上下文" in prompt_unknown_scope
