"""单元测试：书稿素材收集与作用域过滤（P1 前置）。"""

from __future__ import annotations

import json
from pathlib import Path

from sidecar.books import materials


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_frontmatter_tags_supports_string_and_list() -> None:
    assert materials._frontmatter_tags(None) == []
    assert materials._frontmatter_tags({"tags": "#AI, 读书，RAG"}) == ["AI", "读书", "RAG"]
    assert materials._frontmatter_tags({"tags": ["#AI", " 检索 "]}) == ["AI", "检索"]
    assert materials._frontmatter_tags({"tags": 123}) == []


def test_collect_sources_reads_notes_and_wiki_but_not_books(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    _write(
        ws / "Notes" / "AI" / "retrieval.md",
        "---\ntitle: 检索笔记\ntags: [检索]\n---\n\n# 忽略的标题\n\n向量检索正文。\n",
    )
    _write(ws / "Notes" / "AI" / "untitled.md", "# 无标题字段\n\n正文。\n")
    _write(ws / "Notes" / "AI" / "empty.md", "---\ntitle: 空\n---\n\n   \n")
    _write(ws / "wiki" / "AI" / "AI综述.md", "# AI 综述\n\n综述内容。\n")
    _write(ws / "wiki" / "AI" / "concept.md", "---\ntype: survey\n---\n\n概念页。\n")
    _write(ws / "books" / "b_1" / "chapters" / "001.md", "# 成品\n\n不该被读入。\n")

    items = materials.collect_sources(ws, {})
    by_path = {item["path"]: item for item in items}

    assert "books/b_1/chapters/001.md" not in by_path
    assert "Notes/AI/empty.md" not in by_path
    assert by_path["Notes/AI/retrieval.md"] == {
        "path": "Notes/AI/retrieval.md",
        "title": "检索笔记",
        "kind": "note",
        "tags": ["检索"],
        "content": "# 忽略的标题\n\n向量检索正文。",
    }
    assert by_path["Notes/AI/untitled.md"]["title"] == "无标题字段"
    assert by_path["wiki/AI/AI综述.md"]["kind"] == "survey"
    assert by_path["wiki/AI/concept.md"]["kind"] == "survey"


def test_collect_sources_scope_filters_by_file_tag_and_topic(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    _write(ws / "Notes" / "AI" / "retrieval.md", "---\ntags: [检索]\n---\n\n内容一\n")
    _write(ws / "Notes" / "ML" / "tree.md", "---\ntags: [模型]\n---\n\n内容二\n")
    _write(ws / "wiki" / "AI" / "sur.md", "# 综述\n\n内容三\n")

    by_file = materials.collect_sources(ws, {"files": ["Notes/ML/tree.md"], "topics": [], "tags": []})
    assert [item["path"] for item in by_file] == ["Notes/ML/tree.md"]

    by_basename = materials.collect_sources(ws, {"files": ["retrieval.md"], "topics": [], "tags": []})
    assert [item["path"] for item in by_basename] == ["Notes/AI/retrieval.md"]

    by_tag = materials.collect_sources(ws, {"files": [], "topics": [], "tags": ["#检索"]})
    assert [item["path"] for item in by_tag] == ["Notes/AI/retrieval.md"]

    by_topic = materials.collect_sources(ws, {"files": [], "topics": ["AI > RAG"], "tags": []})
    assert {item["path"] for item in by_topic} == {"Notes/AI/retrieval.md", "wiki/AI/sur.md"}

    without_wiki = materials.collect_sources(ws, {"files": [], "topics": ["AI"], "tags": [], "use_surveys": False})
    assert [item["path"] for item in without_wiki] == ["Notes/AI/retrieval.md"]


def test_collect_sources_limits_files_and_total_chars(tmp_path: Path, monkeypatch) -> None:
    ws = tmp_path / "ws"
    for i in range(4):
        _write(ws / "Notes" / f"{i}.md", f"# 笔记 {i}\n\n" + "字" * 50)

    monkeypatch.setattr(materials, "MAX_FILES", 2)
    assert len(materials.collect_sources(ws, {})) == 2

    monkeypatch.setattr(materials, "MAX_FILES", 120)
    monkeypatch.setattr(materials, "MAX_TOTAL_CHARS", 60)
    items = materials.collect_sources(ws, {})
    assert len(items) == 1
    assert items[0]["path"] == "Notes/0.md"


def test_collect_sources_truncates_long_material(tmp_path: Path, monkeypatch) -> None:
    ws = tmp_path / "ws"
    _write(ws / "Notes" / "long.md", "# 长文\n\n" + "字" * 200)
    monkeypatch.setattr(materials, "MAX_CHARS_PER_FILE", 50)
    item = materials.collect_sources(ws, {})[0]
    assert len(item["content"]) == 50


def test_build_catalog_collapses_and_truncates() -> None:
    items = [
        {"path": "Notes/a.md", "title": "甲", "content": "第一段   \n\n  第二段内容很长"},
    ]
    catalog = materials.build_catalog(items, excerpt_chars=6)
    assert catalog == "- Notes/a.md | 甲 | 第一段 第二…"


def test_select_sources_prefers_refs_then_keyword_then_fallback() -> None:
    items = [
        {"path": "Notes/a.md", "title": "强化学习", "content": "策略梯度"},
        {"path": "Notes/b.md", "title": "检索", "content": "向量搜索"},
        {"path": "Notes/c.md", "title": "无关", "content": "其他"},
    ]
    selected = materials.select_sources(items, ["Notes/b.md", "Notes/a.md"], "强化学习 方法", limit=2)
    assert [item["path"] for item in selected] == ["Notes/b.md", "Notes/a.md"]

    selected = materials.select_sources(items, [], "向量搜索", limit=2)
    assert [item["path"] for item in selected] == ["Notes/b.md"]

    selected = materials.select_sources(items, [], "完全不匹配", limit=2)
    assert [item["path"] for item in selected] == ["Notes/a.md", "Notes/b.md"]

    selected = materials.select_sources(items, [], "方法", limit=5)
    assert [item["path"] for item in selected] == ["Notes/a.md", "Notes/b.md", "Notes/c.md"]

    assert materials.select_sources([], [], "任意") == []


def test_build_source_bundle_marks_truncation() -> None:
    items = [{"path": "Notes/a.md", "title": "甲", "content": "x" * 20}]
    bundle = materials.build_source_bundle(items, char_limit=10)
    assert "### Notes/a.md\n标题：甲" in bundle
    assert "x" * 10 + "\n…（素材已截断）" in bundle
    assert "x" * 20 not in bundle


def test_scope_summary_serializes_json() -> None:
    assert json.loads(materials.scope_summary({"topics": ["AI"]})) == {"topics": ["AI"]}
    assert json.loads(materials.scope_summary(None)) == {}
