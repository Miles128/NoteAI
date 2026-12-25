"""judge_review.py 的盲评导出与一致率统计测试（不调用 LLM）。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_script():
    spec = importlib.util.spec_from_file_location("judge_review_script", ROOT / "scripts" / "judge_review.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _case(trace_id: str, *, passed: bool, scores: dict) -> dict:
    return {
        "trace_id": trace_id,
        "question": f"问题{trace_id}",
        "judge_model": "judge-x",
        "passed": passed,
        "verdict": "pass" if passed else "fail",
        "scores": scores,
        "issues": [],
        "error": "",
    }


def _traces() -> dict[str, dict]:
    return {
        f"t{idx}": {
            "trace_id": f"t{idx}",
            "question": f"问题t{idx}",
            "answer": f"回答正文{idx} [1]",
            "context": "证据" * 100,
            "citations": [{"index": 1, "file_name": "a.md", "section_title": "小节"}],
        }
        for idx in range(1, 4)
    }


class TestStrataAndSelection:
    def test_classify_stratum(self):
        script = _load_script()
        assert script.classify_stratum(_case("a", passed=False, scores={"faithful": 2})) == "fail"
        assert script.classify_stratum(_case("b", passed=True, scores={"faithful": 3})) == "borderline"
        assert script.classify_stratum(_case("c", passed=True, scores={"faithful": 5})) == "pass"
        assert script.classify_stratum({"trace_id": "d", "passed": False, "scores": {}, "error": "boom"}) == "fail"

    def test_select_stratified_caps_each_group_and_is_deterministic(self):
        script = _load_script()
        cases = [
            *[_case(f"p{i}", passed=True, scores={"faithful": 5}) for i in range(5)],
            *[_case(f"b{i}", passed=True, scores={"faithful": 3}) for i in range(2)],
            *[_case(f"f{i}", passed=False, scores={"faithful": 1}) for i in range(4)],
            _case("err", passed=False, scores={}),
        ]
        cases[-1]["error"] = "api down"
        first = script.select_stratified(cases, per_stratum=2, seed=7)
        second = script.select_stratified(cases, per_stratum=2, seed=7)
        assert [c["trace_id"] for c in first] == [c["trace_id"] for c in second]
        counts = {
            name: sum(1 for c in first if c["trace_id"].startswith(name[0])) for name in ("pass", "borderline", "fail")
        }
        assert counts["pass"] == 2 and counts["fail"] == 2 and counts["borderline"] == 2
        assert all(c["trace_id"] != "err" for c in first)

    def test_parse_score(self):
        script = _load_script()
        assert script.parse_score("4") == 4
        assert script.parse_score(" 5 ") == 5
        assert script.parse_score("9") == 5 and script.parse_score("0") == 1
        assert script.parse_score("") is None and script.parse_score("abc") is None


class TestExportReview:
    def test_export_hides_judge_scores_in_csv_and_keeps_them_in_key(self):
        script = _load_script()
        report = {
            "judge_model": "judge-x",
            "cases": [
                _case("t1", passed=True, scores={"faithful": 5, "coverage": 4}),
                _case("t2", passed=True, scores={"faithful": 3, "coverage": 3}),
                {"trace_id": "t3", "question": "q", "passed": False, "scores": {}, "error": "boom"},
            ],
        }
        rows, key = script.export_review(report, _traces(), per_stratum=2, seed=1, max_evidence_chars=10)
        assert len(rows) == 2  # error 轨迹不进入人工复核表
        assert set(rows[0]).isdisjoint({"scores", "judge_passed", "verdict", "failed"})
        assert rows[0]["answer"] == "回答正文1 [1]"
        assert rows[0]["citations"] == "[1] a.md › 小节"
        assert len(rows[0]["evidence"]) == 10
        assert rows[0]["case_id"] == "t1"
        keyed = key["cases"]["t1"]
        assert keyed["scores"]["coverage"] == 4 and keyed["passed"] is True
        assert key["judge_model"] == "judge-x"

    def test_csv_roundtrip_and_score_stats(self, tmp_path):
        script = _load_script()
        rows = [
            {
                "case_id": "t1",
                "stratum": "pass",
                "question": "q1",
                "answer": "a1",
                "evidence": "",
                "citations": "",
                "rater_a_faithful": "4",
                "rater_a_coverage": "",
                "rater_a_notes": "",
                "rater_b_faithful": "2",
                "rater_b_coverage": "",
                "rater_b_notes": "",
            },
            {
                "case_id": "t2",
                "stratum": "fail",
                "question": "q2",
                "answer": "a2",
                "evidence": "",
                "citations": "",
                "rater_a_faithful": "1",
                "rater_a_coverage": "1",
                "rater_a_notes": "",
                "rater_b_faithful": "1",
                "rater_b_coverage": "2",
                "rater_b_notes": "",
            },
            {
                "case_id": "t3",
                "stratum": "borderline",
                "question": "q3",
                "answer": "a3",
                "evidence": "",
                "citations": "",
                "rater_a_faithful": "2",
                "rater_a_coverage": "",
                "rater_a_notes": "",
                "rater_b_faithful": "",
                "rater_b_coverage": "",
                "rater_b_notes": "",
            },
            {
                "case_id": "t4",
                "stratum": "pass",
                "question": "q4",
                "answer": "a4",
                "evidence": "",
                "citations": "",
                "rater_a_faithful": "",
                "rater_a_coverage": "4",
                "rater_a_notes": "",
                "rater_b_faithful": "",
                "rater_b_coverage": "",
                "rater_b_notes": "",
            },
        ]
        csv_path = tmp_path / "review.csv"
        script.write_review_csv(csv_path, rows)
        loaded = script.read_review_csv(csv_path)
        assert len(loaded) == 4 and loaded[1]["rater_b_coverage"] == "2"

        key_cases = {
            "t1": {"scores": {"faithful": 5, "coverage": 2}, "passed": True},
            "t2": {"scores": {"faithful": 2, "coverage": 3}, "passed": False},
            "t3": {"scores": {"faithful": 5}, "passed": True},
            "t4": {"scores": {"coverage": 4}, "passed": True},
        }
        stats = script.compute_review_stats(loaded, key_cases, dims=("faithful", "coverage"), rater="a", pass_score=3)
        faithful = stats["dimensions"]["faithful"]
        assert faithful["sample_count"] == 3
        assert faithful["confusion"] == {"tp": 1, "fp": 1, "fn": 0, "tn": 1}
        assert faithful["agreement"] == round(2 / 3, 4)
        assert faithful["excluded"] == {"missing_judge": 1, "missing_human": 0}
        coverage = stats["dimensions"]["coverage"]
        assert coverage["sample_count"] == 2
        assert coverage["excluded"] == {"missing_judge": 1, "missing_human": 1}
        assert stats["inter_rater"]["faithful"]["overlap_count"] == 2
        assert stats["inter_rater"]["faithful"]["agreement"] == 0.5


class TestCli:
    def test_export_then_score(self, tmp_path, capsys):
        script = _load_script()
        report_path = tmp_path / "judge.json"
        report_path.write_text(
            json.dumps(
                {
                    "judge": {
                        "judge_model": "judge-x",
                        "cases": [
                            _case("t1", passed=True, scores={"faithful": 5, "coverage": 5}),
                            _case("t2", passed=False, scores={"faithful": 1, "coverage": 1}),
                        ],
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        traces_path = tmp_path / "traces.jsonl"
        traces = _traces()
        traces_path.write_text(
            "\n".join([json.dumps(traces["t1"], ensure_ascii=False), json.dumps(traces["t2"], ensure_ascii=False)])
            + "\n",
            encoding="utf-8",
        )
        out_csv = tmp_path / "review.csv"
        key_path = tmp_path / "review.key.json"
        code = script.main(
            [
                "export",
                "--report",
                str(report_path),
                "--traces",
                str(traces_path),
                "--out",
                str(out_csv),
                "--key-out",
                str(key_path),
                "--per-stratum",
                "1",
            ]
        )
        assert code == 0
        assert out_csv.exists() and key_path.exists()
        assert "已导出 2 条盲评表" in capsys.readouterr().out

        rows = script.read_review_csv(out_csv)
        for row in rows:
            row["rater_a_faithful"] = "5" if row["case_id"] == "t1" else "1"
            row["rater_a_coverage"] = "4" if row["case_id"] == "t1" else "1"
        script.write_review_csv(out_csv, rows)
        stats_path = tmp_path / "stats.json"
        code = script.main(["score", "--review", str(out_csv), "--key", str(key_path), "--json-out", str(stats_path)])
        assert code == 0
        stats = json.loads(stats_path.read_text(encoding="utf-8"))
        assert stats["dimensions"]["faithful"]["kappa"] == 1.0
        assert stats["dimensions"]["coverage"]["agreement"] == 1.0
        assert script.main(["score", "--review", str(out_csv), "--key", str(key_path), "--min-kappa", "1.0"]) == 0
        assert script.main(["score", "--review", str(out_csv), "--key", str(key_path), "--min-kappa", "1.01"]) == 1
