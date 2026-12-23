from __future__ import annotations

import json
from pathlib import Path

import pytest

from config import config
from scripts import demo_seed, demo_verify


def test_demo_notes_and_questions_are_consistent() -> None:
    assert len(demo_seed.DEMO_NOTES) == 18
    topics: set[str] = set()
    titles: set[str] = set()
    paths: set[str] = set()
    for note in demo_seed.DEMO_NOTES:
        parts = [part.strip() for part in note["topic"].split(" > ")]
        assert 2 <= len(parts) <= 3
        assert len(set(parts)) == len(parts)
        assert note["title"] not in titles
        titles.add(note["title"])
        topics.add(note["topic"])
        paths.add(demo_seed.note_rel_path(note))
        assert any(
            cue in note["body"] for cue in ("属于", "使用", "需要", "源自", "先于", "导致", "适用于", "组成部分")
        )

    leaf_topics = {topic.rsplit(" > ", 1)[-1] for topic in topics}
    assert leaf_topics == set(demo_seed.DEMO_SURVEYS)
    for leaf, body in demo_seed.DEMO_SURVEYS.items():
        assert "https://" not in body
        assert leaf in body or "详见：" in body
        for line in body.splitlines():
            if "详见：" in line:
                referenced = line.split("详见：", 1)[1].removesuffix(".md").strip()
                assert referenced in titles

    assert demo_seed.DEMO_QUESTIONS
    for item in demo_seed.DEMO_QUESTIONS:
        assert item["question"].strip()
        assert item["expected_paths"]
        for expected in item["expected_paths"]:
            assert expected in paths


def test_write_demo_workspace_creates_ready_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "demo"
    monkeypatch.setattr(config, "workspace_path", config.workspace_path)

    result = demo_seed.write_demo_workspace(workspace, reset=True)
    assert result["notes"] == 18
    assert result["surveys"] == 6
    assert result["wiki"]["success"] is True

    notes = sorted((workspace / "Notes").rglob("*.md"))
    assert len(notes) == 18
    assert all(path.read_text(encoding="utf-8").startswith("---\n") for path in notes)
    for leaf in demo_seed.DEMO_SURVEYS:
        assert (workspace / "wiki" / f"{leaf}_综述.md").exists()
    assert (workspace / "wiki" / "WIKI.md").exists()
    assert (workspace / "schema.md").exists()
    rules = json.loads((workspace / ".noteai" / "workspace_rules.json").read_text(encoding="utf-8"))
    assert rules["configured"] is True
    marker = json.loads((workspace / demo_seed.DEMO_MARKER).read_text(encoding="utf-8"))
    assert len(marker["notes"]) == 18

    # 再次运行（不 reset）应覆盖自己的文件，不报“非 demo 目录”。
    again = demo_seed.write_demo_workspace(workspace, reset=False)
    assert again["notes"] == 18
    assert len(list((workspace / "Notes").rglob("*.md"))) == 18


def test_write_demo_workspace_refuses_foreign_non_empty_dir(tmp_path: Path) -> None:
    workspace = tmp_path / "occupied"
    workspace.mkdir()
    (workspace / "important.md").write_text("keep", encoding="utf-8")
    with pytest.raises(SystemExit):
        demo_seed.write_demo_workspace(workspace, reset=True)
    assert (workspace / "important.md").read_text(encoding="utf-8") == "keep"


def test_apply_demo_config_preserves_other_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"api_base": "https://example.invalid", "theme": "dark"}), encoding="utf-8")
    for key in demo_seed.DEMO_CONFIG:
        monkeypatch.setattr(config, key, getattr(config, key))

    info = demo_seed.apply_demo_config(config_path)
    assert info["changed"]["rag_semantic_expand"]["after"] is True
    saved = json.loads(config_path.read_text(encoding="utf-8"))
    assert saved["api_base"] == "https://example.invalid"
    assert saved["theme"] == "dark"
    assert saved["rag_semantic_expand"] is True
    assert saved["rag_relation_paths"] is True
    assert saved["rag_lightrag_mode"] == "off"
    assert config.rag_semantic_expand is True


def test_verify_missing_workspace_fails(tmp_path: Path) -> None:
    report = demo_verify.verify_workspace(tmp_path / "missing", skip_models=True, skip_retrieval=True)
    assert report.failed
    assert any(level == "FAIL" for level, _name, _detail in report.checks)
