"""回答阶段确定性检查与评测脚本测试。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from sidecar.rag.answer_eval import (
    check_answer_gates,
    check_trace,
    citation_tokens,
    compare_reports,
    evaluate_traces,
    strip_code_spans,
)

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_TRACES = ROOT / "tests" / "fixtures" / "answer_traces.example.jsonl"


def _load_script():
    spec = importlib.util.spec_from_file_location("answer_eval_script", ROOT / "scripts" / "answer_eval.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _trace(**overrides) -> dict:
    base = {
        "trace_id": "t1",
        "question": "什么是 RAG？",
        "question_shape": "define",
        "prompt_version": "abc123",
        "answer": "RAG 是检索增强生成。[1] 它结合了检索与生成。[1]",
        "citations": [{"index": 1, "source_type": "vector", "file_path": "Notes/RAG.md"}],
        "degraded": [],
        "retrieval_debug": {},
    }
    base.update(overrides)
    return base


def _codes(trace: dict) -> set[str]:
    return {v["code"] for v in check_trace(trace)["violations"]}


class TestCitationTokens:
    def test_extracts_tokens_and_ignores_years(self) -> None:
        assert citation_tokens("发布于 [2024] 的证据 [1] 与 [O2]。") == [("1", ""), ("O2", "O")]

    def test_code_spans_are_ignored(self) -> None:
        text = "说明 [1]\n```python\narr[9] = 1\n```\n行内 `x[8]` 也不算 [2]"
        assert citation_tokens(text) == [("1", ""), ("2", "")]
        assert "[9]" not in strip_code_spans(text) and "[8]" not in strip_code_spans(text)


class TestCheckTrace:
    def test_clean_trace_passes(self) -> None:
        row = check_trace(_trace())
        assert row["passed"] is True
        assert row["violations"] == []
        assert row["metrics"]["citation_count"] == 1
        assert row["metrics"]["answer_chars"] == len(_trace()["answer"])

    def test_out_of_range_citation(self) -> None:
        assert "citation_out_of_range" in _codes(_trace(answer="结论 [1][3]。"))
        assert "citation_out_of_range" in _codes(_trace(answer="结论 [1]。", citations=[]))

    def test_structured_unknown_token_is_out_of_range(self) -> None:
        row = _trace(answer="按路径推导 [P1]。", citations=[])
        assert "citation_out_of_range" in _codes(row)

    def test_object_citation_is_allowed(self) -> None:
        trace = _trace(
            answer="对象解释 [O1]，原文 [1]。",
            citations=[
                {"index": "O1", "source_type": "object", "file_path": "Notes/a.md"},
                {"index": 1, "source_type": "vector", "file_path": "Notes/b.md"},
            ],
        )
        assert check_trace(trace)["passed"] is True

    def test_citation_gap(self) -> None:
        trace = _trace(
            answer="先 [1] 后 [3]。",
            citations=[
                {"index": 1, "source_type": "vector"},
                {"index": 3, "source_type": "vector"},
            ],
        )
        assert "citation_gap" in _codes(trace)

    def test_uncited_citation(self) -> None:
        trace = _trace(
            answer="只引 [1]。",
            citations=[
                {"index": 1, "source_type": "vector"},
                {"index": 2, "source_type": "vector"},
            ],
        )
        assert "citation_uncited" in _codes(trace)

    def test_order_mismatch(self) -> None:
        trace = _trace(
            answer="先 [2] 后 [1]。",
            citations=[
                {"index": 1, "source_type": "vector"},
                {"index": 2, "source_type": "vector"},
            ],
        )
        assert "citation_order_mismatch" in _codes(trace)
        assert "citation_uncited" not in _codes(trace)

    def test_sentinel_leak(self) -> None:
        assert "sentinel_leak" in _codes(_trace(answer='结论 [1]\nSUGGESTIONS_JSON:["追问"]'))

    def test_skeleton_cited(self) -> None:
        trace = _trace(
            answer="综述观点 [1]。",
            citations=[{"index": 1, "source_type": "survey", "file_path": "wiki/topic.md"}],
        )
        assert "skeleton_cited" in _codes(trace)

    def test_degraded_web_cited(self) -> None:
        trace = _trace(
            answer="网上说 [1]。",
            citations=[{"index": 1, "source_type": "web", "url": "https://example.com"}],
            degraded=["web_search"],
        )
        assert "degraded_web_cited" in _codes(trace)

    def test_degraded_falls_back_to_retrieval_debug(self) -> None:
        trace = _trace(
            answer="网上说 [1]。",
            citations=[{"index": 1, "source_type": "web", "url": "https://example.com"}],
            degraded=[],
            retrieval_debug={"degraded": ["web_search"]},
        )
        assert "degraded_web_cited" in _codes(trace)

    def test_code_block_citations_do_not_trigger_violations(self) -> None:
        trace = _trace(answer="说明 [1]\n```js\nfoo[7]\n```\n完成。")
        assert check_trace(trace)["passed"] is True


class TestEvaluateTraces:
    def test_aggregates_counts_and_groups(self) -> None:
        good = _trace(trace_id="good")
        bad = _trace(
            trace_id="bad", answer="结论 [9]。", citations=[], question_shape="compare", prompt_version="def456"
        )
        bad2 = _trace(
            trace_id="bad2", answer="结论 [9]。", citations=[], question_shape="compare", prompt_version="def456"
        )
        report = evaluate_traces([good, bad, bad2])

        assert report["trace_count"] == 3
        assert report["passed_count"] == 1
        assert report["pass_rate"] == 0.3333
        assert report["failure_counts"] == {"citation_out_of_range": 2}
        assert report["by_shape"]["define"] == {"count": 1, "pass_rate": 1.0}
        assert report["by_shape"]["compare"] == {"count": 2, "pass_rate": 0.0}
        assert report["by_prompt_version"]["def456"] == {"count": 2, "pass_rate": 0.0}
        assert len(report["cases"]) == 3

    def test_empty_traces(self) -> None:
        report = evaluate_traces([])
        assert report["trace_count"] == 0 and report["pass_rate"] == 0.0


class TestGates:
    def test_min_pass_rate(self) -> None:
        report = {"pass_rate": 0.75}
        assert check_answer_gates(report, min_pass_rate=0.9)["ok"] is False
        assert check_answer_gates(report, min_pass_rate=0.7)["ok"] is True

    def test_baseline_regression_and_tolerance(self) -> None:
        baseline = {"pass_rate": 0.9}
        assert compare_reports({"pass_rate": 0.86}, baseline, max_drop=0.05)["ok"] is True
        assert compare_reports({"pass_rate": 0.8}, baseline, max_drop=0.05)["ok"] is False
        gate = check_answer_gates({"pass_rate": 0.8}, baseline=baseline, max_drop=0.05)
        assert gate["ok"] is False and "回归" in gate["failures"][0]


class TestScript:
    def test_example_fixture_passes(self, tmp_path, capsys) -> None:
        module = _load_script()
        out = tmp_path / "report.json"
        code = module.main(["--traces", str(EXAMPLE_TRACES), "--json-out", str(out), "--min-pass-rate", "0.9"])
        assert code == 0
        report = json.loads(out.read_text(encoding="utf-8"))
        assert report["trace_count"] == 1 and report["pass_rate"] == 1.0
        assert "门禁通过" in capsys.readouterr().out

    def test_failing_traces_exit_one(self, tmp_path) -> None:
        module = _load_script()
        traces = tmp_path / "traces.jsonl"
        traces.write_text(
            json.dumps(_trace(trace_id="ok"), ensure_ascii=False)
            + "\n{bad json}\n"
            + json.dumps(_trace(trace_id="bad", answer="结论 [9]。"), ensure_ascii=False)
            + "\n",
            encoding="utf-8",
        )
        report_path = tmp_path / "report.json"
        assert module.main(["--traces", str(traces), "--json-out", str(report_path)]) == 0
        assert module.main(["--traces", str(traces), "--min-pass-rate", "1.0"]) == 1
        report = json.loads(report_path.read_text(encoding="utf-8"))
        assert report["failure_counts"]["citation_out_of_range"] == 1

    def test_baseline_regression_exit_one(self, tmp_path) -> None:
        module = _load_script()
        traces = tmp_path / "traces.jsonl"
        traces.write_text(json.dumps(_trace(answer="结论 [9]。"), ensure_ascii=False) + "\n", encoding="utf-8")
        baseline = tmp_path / "baseline.json"
        baseline.write_text(json.dumps({"pass_rate": 1.0}), encoding="utf-8")
        assert module.main(["--traces", str(traces), "--baseline", str(baseline), "--max-drop", "0.01"]) == 1

    def test_missing_traces_exit_two(self, tmp_path) -> None:
        module = _load_script()
        assert module.main(["--traces", str(tmp_path / "nope.jsonl")]) == 2

    def test_judge_and_calibrate(self, tmp_path, monkeypatch, capsys) -> None:
        from sidecar.rag.answer_feedback import submit_feedback
        from sidecar.rag.answer_judge import DIMENSIONS

        module = _load_script()
        traces = tmp_path / "traces.jsonl"
        traces.write_text(json.dumps(_trace(trace_id="t1"), ensure_ascii=False) + "\n", encoding="utf-8")
        submit_feedback(tmp_path, {"trace_id": "t1", "rating": 5})

        fake_report = {
            "judge_model": "judge-x",
            "case_count": 1,
            "passed_count": 1,
            "pass_rate": 1.0,
            "error_count": 0,
            "avg_scores": dict.fromkeys(DIMENSIONS, 5.0),
            "dimension_fail_counts": dict.fromkeys(DIMENSIONS, 0),
            "same_model_case_count": 0,
            "cases": [
                {
                    "trace_id": "t1",
                    "question": "什么是 RAG？",
                    "question_shape": "define",
                    "prompt_version": "abc123",
                    "judge_model": "judge-x",
                    "passed": True,
                    "verdict": "pass",
                    "scores": dict.fromkeys(DIMENSIONS, 5),
                    "issues": [],
                    "error": "",
                }
            ],
        }
        monkeypatch.setattr(
            "sidecar.rag.answer_judge.evaluate_judge",
            lambda traces, *, model="", limit=0: fake_report,
        )
        out = tmp_path / "report.json"
        code = module.main(
            [
                "--workspace",
                str(tmp_path),
                "--traces",
                str(traces),
                "--judge",
                "--judge-model",
                "judge-x",
                "--calibrate",
                "--min-calibration-samples",
                "1",
                "--min-kappa",
                "0.5",
                "--min-judge-pass-rate",
                "0.9",
                "--json-out",
                str(out),
            ]
        )
        assert code == 0
        captured = capsys.readouterr().out
        assert "[judge]" in captured and "[calibrate]" in captured and "门禁通过" in captured
        report = json.loads(out.read_text(encoding="utf-8"))
        assert report["judge"]["judge_model"] == "judge-x"
        assert report["calibration"]["kappa"] == 1.0
        assert report["calibration"]["ok"] is True

    def test_judge_gate_failure(self, tmp_path, monkeypatch) -> None:
        from sidecar.rag.answer_judge import DIMENSIONS

        module = _load_script()
        traces = tmp_path / "traces.jsonl"
        traces.write_text(json.dumps(_trace(trace_id="t1"), ensure_ascii=False) + "\n", encoding="utf-8")
        fake_report = {
            "judge_model": "judge-x",
            "case_count": 1,
            "passed_count": 0,
            "pass_rate": 0.0,
            "error_count": 1,
            "avg_scores": dict.fromkeys(DIMENSIONS, 0.0),
            "dimension_fail_counts": dict.fromkeys(DIMENSIONS, 0),
            "same_model_case_count": 0,
            "cases": [
                {
                    "trace_id": "t1",
                    "question": "q",
                    "passed": False,
                    "verdict": "fail",
                    "scores": {},
                    "issues": [],
                    "error": "boom",
                }
            ],
        }
        monkeypatch.setattr(
            "sidecar.rag.answer_judge.evaluate_judge",
            lambda traces, *, model="", limit=0: fake_report,
        )
        code = module.main(["--traces", str(traces), "--judge", "--min-judge-pass-rate", "0.5"])
        assert code == 1


class TestGoldPoints:
    def test_load_gold_points(self, tmp_path) -> None:
        module = _load_script()
        fixture = tmp_path / "gold.yaml"
        fixture.write_text(
            "cases:\n"
            "  - question: 甲题\n"
            "    expected_paths: [Notes/a.md]\n"
            "    key_points: [ ' 要点一 ', '', 要点二 ]\n"
            "  - question: 乙题\n"
            "    expected_paths: [Notes/b.md]\n",
            encoding="utf-8",
        )
        assert module.load_gold_points(fixture) == {"甲题": ["要点一", "要点二"]}
        empty = tmp_path / "empty.yaml"
        empty.write_text("cases:\n  - {question: 丙题, expected_paths: [Notes/c.md]}\n", encoding="utf-8")
        try:
            module.load_gold_points(empty)
        except SystemExit:
            pass
        else:
            raise AssertionError("expected SystemExit")

    def test_gold_filters_traces_and_passes_points_to_judge(self, tmp_path, monkeypatch) -> None:
        from sidecar.rag.answer_judge import DIMENSIONS, evaluate_judge

        module = _load_script()
        traces = tmp_path / "traces.jsonl"
        rows = [_trace(trace_id="t1"), _trace(trace_id="t2", question="不在金标里的题")]
        traces.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        fixture = tmp_path / "gold.yaml"
        fixture.write_text(
            "cases:\n  - question: 什么是 RAG？\n    expected_paths: [Notes/RAG.md]\n    key_points: [要点一]\n",
            encoding="utf-8",
        )
        captured: dict = {}

        def fake_eval(selected, *, model="", limit=0, gold_points=None):
            captured["traces"] = selected
            captured["gold_points"] = gold_points
            return {
                "judge_model": model or "judge-x",
                "case_count": len(selected),
                "passed_count": len(selected),
                "pass_rate": 1.0,
                "error_count": 0,
                "gold_case_count": len(selected),
                "avg_scores": {**dict.fromkeys(DIMENSIONS, 5.0), "coverage": 5.0},
                "dimension_fail_counts": {**dict.fromkeys(DIMENSIONS, 0), "coverage": 0},
                "same_model_case_count": 0,
                "cases": [],
            }

        monkeypatch.setattr("sidecar.rag.answer_judge.evaluate_judge", fake_eval)
        out = tmp_path / "report.json"
        code = module.main(
            [
                "--traces",
                str(traces),
                "--judge",
                "--gold",
                str(fixture),
                "--json-out",
                str(out),
            ]
        )
        assert code == 0
        assert [t["trace_id"] for t in captured["traces"]] == ["t1"]
        assert captured["gold_points"] == {"什么是 RAG？": ["要点一"]}
        report = json.loads(out.read_text(encoding="utf-8"))
        assert report["trace_count"] == 1
        assert report["judge"]["gold_path"] == str(fixture)
        assert report["judge"]["avg_scores"]["coverage"] == 5.0
        assert evaluate_judge is not None

    def test_gold_without_matching_traces_exit_two(self, tmp_path) -> None:
        module = _load_script()
        traces = tmp_path / "traces.jsonl"
        traces.write_text(json.dumps(_trace(trace_id="t1"), ensure_ascii=False) + "\n", encoding="utf-8")
        fixture = tmp_path / "gold.yaml"
        fixture.write_text(
            "cases:\n  - question: 完全不同的题\n    expected_paths: [Notes/x.md]\n    key_points: [要点]\n",
            encoding="utf-8",
        )
        assert module.main(["--traces", str(traces), "--judge", "--gold", str(fixture)]) == 2
