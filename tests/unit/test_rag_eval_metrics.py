"""Unit tests for RAG retrieval eval metrics and fixture loading."""

from __future__ import annotations

import importlib.util
from pathlib import Path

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

