"""gold set 草稿生成脚本的单元测试（不调用真实 LLM）。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _load_module():
    spec = importlib.util.spec_from_file_location("rag_goldset_draft", ROOT / "scripts" / "rag_goldset_draft.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def draft():
    return _load_module()


def _make_note(root: Path, rel: str, body: str, title: str = "") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    front = f"---\ntitle: {title}\n---\n\n" if title else ""
    path.write_text(front + body, encoding="utf-8")


class TestQuestionGeneration:
    def test_section_hint_skips_numbering_only_headings(self, draft):
        body = "## 一\n\n内容\n\n## 二、检索流程\n\n内容\n\n## 3.1 重排序\n\n内容\n"

        assert draft._section_hint(body) == "检索流程、重排序"

    def test_template_uses_first_heading(self, draft):
        question = draft.template_question("RAG 原理", "检索流程、重排序")

        assert "RAG 原理" in question
        assert "检索流程" in question

    def test_template_without_heading(self, draft):
        assert draft.template_question("RAG 原理", "") == "RAG 原理主要讲了哪些内容？"

    def test_parse_question_accepts_json_code_block(self, draft):
        raw = '```json\n{"question": "检索为什么会失败？"}\n```'

        assert draft._parse_question(raw) == "检索为什么会失败？"

    def test_parse_question_returns_empty_on_garbage(self, draft):
        assert draft._parse_question("抱歉，我无法回答") == ""


class TestSampling:
    def test_round_robin_across_folders(self, draft):
        notes = [{"rel": f"Notes/{folder}/{i}.md"} for folder in ("A", "B", "C") for i in range(3)]

        picked = draft.sample_notes(notes, 3, seed=1)

        assert {Path(n["rel"]).parts[1] for n in picked} == {"A", "B", "C"}

    def test_sampling_is_deterministic(self, draft):
        notes = [{"rel": f"Notes/A/{i}.md"} for i in range(10)]

        first = [n["rel"] for n in draft.sample_notes(notes, 5, seed=7)]
        second = [n["rel"] for n in draft.sample_notes(notes, 5, seed=7)]

        assert first == second


class TestBuildCases:
    def test_builds_fixture_compatible_cases(self, draft, tmp_path):
        workspace = tmp_path / "ws"
        _make_note(workspace, "Notes/AI/rag.md", "## 检索流程\n\n" + "检索增强生成的内容。" * 30)
        _make_note(workspace, "Notes/产品/link.md", "## 确认\n\n" + "双向链接需要人工确认。" * 30)
        _make_note(workspace, "Notes/short.md", "太短")

        cases, stats = draft.build_cases(workspace, limit=10, use_llm=False)

        assert [c["expected_paths"][0] for c in cases] == ["Notes/AI/rag.md", "Notes/产品/link.md"]
        assert stats["template"] == 2
        assert all(c["question"] for c in cases)

    def test_written_fixture_parses_as_yaml(self, draft, tmp_path):
        cases = [{"question": "问题？", "expected_paths": ["Notes/a.md"], "source": "Notes/a.md"}]
        out = tmp_path / "fixtures" / "gold.yaml"

        draft._write_fixture(out, cases)

        data = yaml.safe_load(out.read_text(encoding="utf-8"))
        assert data["cases"][0]["question"] == "问题？"
        assert out.read_text(encoding="utf-8").startswith("#")

    def test_llm_failure_falls_back_to_template(self, draft, tmp_path, monkeypatch):
        workspace = tmp_path / "ws"
        _make_note(workspace, "Notes/AI/rag.md", "## 检索流程\n\n" + "检索增强生成的内容。" * 30)

        def _boom(*_args, **_kwargs):
            raise RuntimeError("no api key")

        monkeypatch.setattr(draft, "llm_question", _boom)

        cases, stats = draft.build_cases(workspace, limit=1, use_llm=True)

        assert stats["template"] == 1
        assert "检索流程" in cases[0]["question"]
