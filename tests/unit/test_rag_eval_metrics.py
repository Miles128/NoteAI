"""Unit tests for RAG retrieval eval metrics and fixture loading."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sidecar.rag.eval_metrics import (
    check_gates,
    citation_hit,
    compare_reports,
    evaluate_cases,
    first_relevant_rank,
    normalize_path,
    ranked_paths,
    recall_at_k,
    reciprocal_rank,
)

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_FIXTURE = ROOT / "tests" / "fixtures" / "rag_eval_queries.example.yaml"


def _load_script():
    spec = importlib.util.spec_from_file_location("rag_eval_script", ROOT / "scripts" / "rag_eval.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class TestPathHelpers:
    def test_normalize_path_strips_prefixes_and_backslashes(self):
        assert normalize_path("./Notes\\AI\\a.md") == "Notes/AI/a.md"
        assert normalize_path(" Notes/a.md ") == "Notes/a.md"
        assert normalize_path(None) == ""

    def test_ranked_paths_dedupes_by_first_rank(self):
        results = [
            {"file_path": "Notes/a.md"},
            {"file_path": "Notes/a.md"},
            {"file_path": ""},
            {"file_path": "./Notes/b.md"},
        ]
        assert ranked_paths(results) == ["Notes/a.md", "Notes/b.md"]
        assert ranked_paths(results, unique=False) == ["Notes/a.md", "Notes/a.md", "Notes/b.md"]


class TestMetrics:
    def test_recall_at_k_counts_expected_coverage(self):
        ranked = ["Notes/a.md", "Notes/b.md", "Notes/c.md"]
        expected = ["Notes/b.md", "Notes/d.md"]
        assert recall_at_k(ranked, expected, 2) == 0.5
        assert recall_at_k(ranked, expected, 3) == 0.5
        assert recall_at_k(ranked, expected, 0) == 0.0
        assert recall_at_k(ranked, [], 5) == 0.0

    def test_recall_at_k_uses_top_k_window(self):
        ranked = ["Notes/x.md", "Notes/y.md", "Notes/a.md"]
        assert recall_at_k(ranked, ["Notes/a.md"], 2) == 0.0
        assert recall_at_k(ranked, ["Notes/a.md"], 3) == 1.0

    def test_first_relevant_rank_and_mrr(self):
        ranked = ["Notes/x.md", "Notes/a.md", "Notes/b.md"]
        assert first_relevant_rank(ranked, ["Notes/b.md"]) == 3
        assert first_relevant_rank(ranked, ["Notes/missing.md"]) is None
        assert reciprocal_rank(ranked, ["Notes/a.md"]) == 0.5
        assert reciprocal_rank(ranked, ["Notes/missing.md"]) == 0.0

    def test_citation_hit(self):
        assert citation_hit(["Notes/a.md"], ["Notes/a.md", "Notes/b.md"]) is True
        assert citation_hit(["Notes/x.md"], ["Notes/a.md"]) is False
        assert citation_hit([], ["Notes/a.md"]) is False


class TestEvaluateCases:
    def test_aggregates_per_case_metrics(self):
        def retrieve(question: str):
            if "RAG" in question:
                return {"results": [{"file_path": "Notes/rag.md"}]}
            return [{"file_path": "Notes/other.md"}]

        report = evaluate_cases(
            [
                {"question": "RAG 是什么", "expected_paths": ["Notes/rag.md"]},
                {"question": "链接怎么确认", "expected_paths": ["Notes/link.md"]},
            ],
            retrieve,
            k=3,
        )

        assert report["case_count"] == 2
        assert report["recall_at_k"] == 0.5
        assert report["mrr"] == 0.5
        assert report["hit_rate"] == 0.5
        assert report["cases"][0]["first_relevant_rank"] == 1
        assert report["cases"][1]["first_relevant_rank"] is None

    def test_skips_cases_without_question(self):
        report = evaluate_cases([{"question": "  ", "expected_paths": ["Notes/a.md"]}], lambda _q: [], k=3)
        assert report["case_count"] == 0
        assert report["mrr"] == 0.0


class TestFixtureLoading:
    def test_example_fixture_is_valid(self):
        cases = _load_script().load_fixture(EXAMPLE_FIXTURE)
        assert len(cases) >= 1
        assert all(case["question"] and case["expected_paths"] for case in cases)


def _report(cases: list[dict], *, recall: float = 1.0, mrr: float = 1.0, hit_rate: float = 1.0) -> dict:
    return {"k": 5, "case_count": len(cases), "recall_at_k": recall, "mrr": mrr, "hit_rate": hit_rate, "cases": cases}


class TestCompareReports:
    def test_equal_reports_pass(self):
        cases = [{"question": "q1", "hit": True}, {"question": "q2", "hit": False}]
        result = compare_reports(_report(cases), _report(cases))
        assert result["ok"] is True
        assert result["regressions"] == []
        assert result["lost_cases"] == []
        assert result["deltas"]["recall_at_k"]["delta"] == 0.0

    def test_drop_beyond_tolerance_is_regression(self):
        result = compare_reports(_report([], recall=0.7), _report([], recall=0.9), max_drop=0.05)
        assert result["ok"] is False
        assert [item["metric"] for item in result["regressions"]] == ["recall_at_k"]
        assert result["deltas"]["recall_at_k"]["delta"] == -0.2

    def test_small_drop_within_tolerance_passes(self):
        result = compare_reports(_report([], recall=0.97), _report([], recall=1.0), max_drop=0.05)
        assert result["ok"] is True
        assert result["regressions"] == []

    def test_lost_case_is_reported_even_within_metric_tolerance(self):
        baseline = _report([{"question": "q1", "hit": True}, {"question": "q2", "hit": True}])
        current = _report([{"question": "q1", "hit": True}, {"question": "q2", "hit": False}])
        result = compare_reports(current, baseline, max_drop=0.5)
        assert result["ok"] is True
        assert result["lost_cases"] == ["q2"]

    def test_missing_metrics_are_treated_as_zero(self):
        result = compare_reports({"cases": []}, {"cases": []})
        assert result["deltas"]["mrr"] == {"current": 0.0, "baseline": 0.0, "delta": 0.0}


class TestCheckGates:
    def test_absolute_threshold_failure(self):
        gate = check_gates(_report([], recall=0.6, mrr=0.4), min_recall=0.8, min_mrr=0.5)
        assert gate["ok"] is False
        assert len(gate["failures"]) == 2
        assert gate["comparison"] is None

    def test_baseline_regression_failure_message(self):
        gate = check_gates(_report([], recall=0.7), baseline=_report([], recall=0.9))
        assert gate["ok"] is False
        assert gate["comparison"]["regressions"][0]["metric"] == "recall_at_k"

    def test_all_gates_pass(self):
        gate = check_gates(_report([], recall=0.9), baseline=_report([], recall=0.9), min_recall=0.8)
        assert gate["ok"] is True
        assert gate["failures"] == []


class TestExtendedGoldSchema:
    def test_evidence_hit_and_unanswerable_are_handled(self):
        results = [
            {
                "file_path": "Notes/a.md",
                "content": "## 机制\n\n实际利率上行会压制黄金价格。",
            }
        ]

        def retrieve(question: str):
            return results

        cases = [
            {
                "id": "F1",
                "type": "fact",
                "question": "实际利率与金价？",
                "expected_paths": ["Notes/a.md"],
                "evidence": [{"path": "Notes/a.md", "quote": "实际利率上行\n会压制黄金价格"}],
            },
            {
                "id": "R1",
                "type": "unanswerable",
                "question": "2025Q3 回购金额？",
                "expected_paths": [],
                "expected_behavior": "refuse",
            },
        ]
        report = evaluate_cases(cases, retrieve, k=5)
        assert report["case_count"] == 2
        assert report["scored_count"] == 1 and report["evidence_case_count"] == 1
        assert report["recall_at_k"] == 1.0 and report["mrr"] == 1.0
        assert report["evidence_hit_rate"] == 1.0
        assert report["cases"][0]["evidence_hits"] == [True]
        assert report["cases"][0]["evidence_first_rank"] == 1
        assert report["cases"][1]["scored"] is False
        assert report["per_type"]["fact"]["recall_at_k"] == 1.0
        assert report["per_type"]["unanswerable"]["scored_count"] == 0

    def test_evidence_quote_miss_marks_zero(self):
        report = evaluate_cases(
            [
                {
                    "question": "q",
                    "expected_paths": ["Notes/a.md"],
                    "type": "compare",
                    "evidence": [{"path": "Notes/a.md", "quote": "不存在的原文"}],
                }
            ],
            lambda _q: [{"file_path": "Notes/a.md", "content": "别的内容"}],
            k=3,
        )
        assert report["evidence_hit_rate"] == 0.0
        assert report["cases"][0]["evidence_first_rank"] is None
        assert report["cases"][0]["hit"] is True

    def test_loader_keeps_extended_fields_and_validates(self, tmp_path):
        script = _load_script()
        fixture = tmp_path / "gold.yaml"
        fixture.write_text(
            "cases:\n"
            "  - id: G1\n"
            "    type: multi_hop\n"
            "    theme: chain\n"
            "    question: 上游是谁？\n"
            "    expected_paths: [Notes/a.md]\n"
            "    key_points: [要点一, '  ', 要点二]\n"
            "    evidence:\n"
            "      - {path: Notes/a.md, heading: 上游, quote: 原文片段}\n"
            "    expected_behavior: answer\n"
            "    as_of: 2026-12-01\n"
            "  - id: R1\n"
            "    type: unanswerable\n"
            "    question: 没有答案的问题？\n",
            encoding="utf-8",
        )
        cases = script.load_fixture(fixture)
        assert cases[0]["id"] == "G1" and cases[0]["type"] == "multi_hop"
        assert cases[0]["key_points"] == ["要点一", "要点二"]
        assert cases[0]["evidence"][0]["quote"] == "原文片段"
        assert cases[0]["as_of"] == "2026-12-01"
        assert cases[1]["expected_behavior"] == "refuse" and cases[1]["expected_paths"] == []

        bad_type = tmp_path / "bad_type.yaml"
        bad_type.write_text("cases:\n  - {question: q, expected_paths: [Notes/a.md], type: bogus}\n", encoding="utf-8")
        with pytest.raises(SystemExit):
            script.load_fixture(bad_type)

        refuse_with_path = tmp_path / "bad_refuse.yaml"
        refuse_with_path.write_text(
            "cases:\n  - {question: q, expected_paths: [Notes/a.md], expected_behavior: refuse}\n", encoding="utf-8"
        )
        with pytest.raises(SystemExit):
            script.load_fixture(refuse_with_path)

        bad_evidence = tmp_path / "bad_evidence.yaml"
        bad_evidence.write_text(
            "cases:\n  - {question: q, expected_paths: [Notes/a.md], evidence: [{path: Notes/a.md}]}\n",
            encoding="utf-8",
        )
        with pytest.raises(SystemExit):
            script.load_fixture(bad_evidence)

    def test_check_fixture_against_workspace_validates_quotes_and_paths(self, tmp_path):
        script = _load_script()
        workspace = tmp_path / "ws"
        (workspace / "Notes").mkdir(parents=True)
        (workspace / "Notes" / "a.md").write_text("---\ntitle: a\n---\n\n实际利率 上行会压制金价。\n", encoding="utf-8")
        good = [
            {
                "id": "G1",
                "question": "q",
                "expected_paths": ["Notes/a.md"],
                "evidence": [{"path": "Notes/a.md", "quote": "实际利率 上行会压制金价"}],
            }
        ]
        assert script.check_fixture_against_workspace(good, workspace) == []

        bad = [
            {
                "id": "G2",
                "question": "q",
                "expected_paths": ["Notes/missing.md"],
                "evidence": [{"path": "Notes/a.md", "quote": "抄错的片段"}],
            }
        ]
        problems = script.check_fixture_against_workspace(bad, workspace)
        assert any("G2" in p and "quote" in p for p in problems)
        assert any("Notes/missing.md" in p for p in problems)
        assert not any("../" in p for p in problems)
