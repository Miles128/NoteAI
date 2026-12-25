"""标签规则测试：冷启动修正、Markdown 导入补全与属性补丁（提案 G4 T1）。"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from sidecar.folder_import import import_markdown_file
from sidecar.handlers.files_handler import FilesHandler

from config import config
from utils.tag_extractor import extract_tags_from_filename
from utils.text_utils import _is_generic_word, parse_frontmatter


def test_cold_start_extracts_tags_without_occurrence_threshold(tmp_path, monkeypatch) -> None:
    ws = tmp_path / "ws"
    (ws / "Notes").mkdir(parents=True)
    note = ws / "Notes" / "量子计算-纠错码.md"
    note.write_text("---\ntags: []\n---\n\n# 量子计算\n\n正文", encoding="utf-8")
    monkeypatch.setattr(config, "workspace_path", str(ws), raising=False)

    tags = extract_tags_from_filename(str(note))
    assert "纠错码" in tags, f"cold-start vault should tag filename core words, got {tags}"
    assert 1 <= len(tags) <= 5
    assert all(not _is_generic_word(t) for t in tags)

    # 空库尚未写入任何 md 文件名时也能提取（转换首篇 DOCX 的场景）
    empty_ws = tmp_path / "empty_vault"
    empty_ws.mkdir()
    monkeypatch.setattr(config, "workspace_path", str(empty_ws), raising=False)
    tags_empty = extract_tags_from_filename(str(tmp_path / "量子计算-纠错码.docx"))
    assert "纠错码" in tags_empty


def test_non_cold_start_keeps_occurrence_threshold(tmp_path, monkeypatch) -> None:
    ws = tmp_path / "ws"
    (ws / "Notes").mkdir(parents=True)
    monkeypatch.setattr(config, "workspace_path", str(ws), raising=False)
    for i in range(22):
        (ws / "Notes" / f"无关背景主题{i}.md").write_text("x", encoding="utf-8")
    unique = ws / "Notes" / "独一无二新术语.md"
    unique.write_text("x", encoding="utf-8")
    tags = extract_tags_from_filename(str(unique))
    assert tags == [], f"non-cold-start must keep >3 occurrence rule, got {tags}"


def test_import_markdown_fills_only_missing_or_empty_tags(tmp_path, monkeypatch) -> None:
    ws = tmp_path / "ws"
    notes_dir = ws / "Notes"
    notes_dir.mkdir(parents=True)
    monkeypatch.setattr(config, "workspace_path", str(ws), raising=False)
    src_dir = tmp_path / "external"
    src_dir.mkdir()

    # 1. 有 frontmatter 但缺 tags 字段
    s1 = src_dir / "量子计算-纠错码.md"
    s1.write_text("---\ntitle: 量子计算专题\n---\n\n# 正文\n\n内容保持不变", encoding="utf-8")
    r1 = import_markdown_file(s1, notes_dir)
    assert r1["success"] is True
    m1, b1 = parse_frontmatter((notes_dir / f"{Path(r1['output_path']).name}").read_text(encoding="utf-8"))
    assert isinstance(m1["tags"], list) and "纠错码" in m1["tags"]
    assert m1["title"] == "量子计算专题"
    assert "内容保持不变" in b1

    # 2. 已有非空 tags 不覆盖
    s2 = src_dir / "另一篇-量子.md"
    s2.write_text("---\ntitle: 保留标签\ntags: [保留标签, 手动]\n---\n\n正文", encoding="utf-8")
    r2 = import_markdown_file(s2, notes_dir)
    assert r2["success"] is True
    m2, _ = parse_frontmatter(Path(r2["output_path"]).read_text(encoding="utf-8"))
    assert m2["tags"] == ["保留标签", "手动"]

    # 3. 完全无 frontmatter 的普通 md
    s3 = src_dir / "纠错码-综述笔记.md"
    s3.write_text("# 标题\n\n正文内容", encoding="utf-8")
    r3 = import_markdown_file(s3, notes_dir)
    assert r3["success"] is True
    m3, _ = parse_frontmatter(Path(r3["output_path"]).read_text(encoding="utf-8"))
    assert isinstance(m3.get("tags"), list) and len(m3["tags"]) >= 1

    # 4. tags 为空列表视为缺失补全
    s4 = src_dir / "量子比特-编码.md"
    s4.write_text("---\ntags: []\n---\n\n正文", encoding="utf-8")
    r4 = import_markdown_file(s4, notes_dir)
    m4, _ = parse_frontmatter(Path(r4["output_path"]).read_text(encoding="utf-8"))
    assert isinstance(m4.get("tags"), list) and len(m4["tags"]) >= 1


def _files_handler(tmp_path: Path, tasks: list) -> FilesHandler:
    def _resolve(p: str) -> str:
        return p if Path(p).is_absolute() else str(tmp_path / p)

    host = SimpleNamespace(
        _ctx=SimpleNamespace(config=config, logger=None),
        _send_response=lambda _r: None,
        _resolve_path=_resolve,
        _start_task=lambda *a, **kw: tasks.append(a) or True,
    )
    return FilesHandler(host)


def test_frontmatter_patch_tags_updates_only_tags_safely(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config, "workspace_path", str(tmp_path), raising=False)
    notes = tmp_path / "Notes"
    notes.mkdir()
    note = notes / "a.md"
    note.write_text("---\ntitle: 原题\ntopic: AI\ntags: [旧]\n---\n\n正文保持不变\n", encoding="utf-8")

    tasks: list = []
    handler = _files_handler(tmp_path, tasks)

    res = handler._save_file_content(
        {
            "path": "Notes/a.md",
            "content": "",
            "frontmatter_patch": {"tags": ["新标签", "#混合检索", "新标签"]},
        }
    )
    assert res["success"] is True, res
    meta, body = parse_frontmatter(note.read_text(encoding="utf-8"))
    assert meta["tags"] == ["新标签", "混合检索"]
    assert meta["title"] == "原题" and meta["topic"] == "AI"
    assert body.strip() == "正文保持不变"

    # 非 tags 字段补丁拒绝且不改动文件
    before = note.read_text(encoding="utf-8")
    bad = handler._save_file_content({"path": "Notes/a.md", "content": "", "frontmatter_patch": {"title": "篡改"}})
    assert bad["success"] is False
    assert note.read_text(encoding="utf-8") == before

    bad_type = handler._save_file_content(
        {"path": "Notes/a.md", "content": "", "frontmatter_patch": {"tags": "not-a-list"}}
    )
    assert bad_type["success"] is False

    bad_len = handler._save_file_content(
        {"path": "Notes/a.md", "content": "", "frontmatter_patch": {"tags": ["长" * 45]}}
    )
    assert bad_len["success"] is False
    assert note.read_text(encoding="utf-8") == before


def test_inspector_tags_inline_editor_wired() -> None:
    root = Path(__file__).resolve().parents[2]
    inspector_ts = (root / "webui" / "js" / "inspector.ts").read_text(encoding="utf-8")
    assert "inspector-tag-edit-input" in inspector_ts
    assert "inspector-tag-save-btn" in inspector_ts
    assert "frontmatter_patch" in inspector_ts

    api_ts = (root / "webui" / "js" / "api.ts").read_text(encoding="utf-8")
    sf_line = next(ln for ln in api_ts.splitlines() if "method: 'save_file_content'" in ln)
    assert "frontmatter_patch" in sf_line

    zh = json.loads((root / "webui" / "locales" / "zh-CN.json").read_text(encoding="utf-8"))["inspector"]
    en = json.loads((root / "webui" / "locales" / "en.json").read_text(encoding="utf-8"))["inspector"]
    for key in ("tagEditPlaceholder", "tagSaveBtn", "tagSaved"):
        assert zh.get(key) and en.get(key)
