"""回答阶段 LLM judge 与人工校准测试。"""

from __future__ import annotations

import json

from sidecar.rag.answer_eval import calibrate_judge, cohen_kappa, spearman_corr
from sidecar.rag.answer_judge import (
    DIMENSIONS,
    JudgeError,
    build_judge_prompt,
    check_judge_gates,
    evaluate_judge,
    judge_trace,
    normalize_verdict,
    resolve_judge_model,
)


def _trace(**overrides) -> dict:
    base = {
        "trace_id": "t1",
        "question": "什么是 RAG？",
        "question_shape": "define",
        "prompt_version": "v1",
        "model": "deepseek-flash",
        "answer": "RAG 是检索增强生成。[1]",
        "citations": [{"index": 1, "source_type": "vector", "file_path": "Notes/RAG.md", "file_name": "RAG.md"}],
        "context": "[1] RAG.md\nRAG 是检索增强生成。",
    }
    base.update(overrides)
    return base


def _raw(scores: dict | None = None, verdict: str = "pass", issues: list | None = None) -> dict:
    base_scores = dict.fromkeys(DIMENSIONS, 5)
    if scores:
        base_scores.update(scores)
    return {"scores": base_scores, "verdict": verdict, "issues": issues or []}


class TestJudgePrompt:
    def test_prompt_contains_trace_fields_and_truncates_context(self) -> None:
        prompt = build_judge_prompt(_trace(context="证据" * 6000))
        assert "什么是 RAG？" in prompt
        assert "define" in prompt
        assert "RAG 是检索增强生成。[1]" in prompt
        assert "[1] RAG.md" in prompt
        assert "证据已截断" in prompt

    def test_prompt_handles_missing_context(self) -> None:
        prompt = build_judge_prompt(_trace(context="", citations=[]))
        assert "（无证据文本）" in prompt and "（无）" in prompt


class TestParseAndNormalize:
    def test_parses_fenced_json(self) -> None:
        from sidecar.rag.answer_judge import _extract_json_object

        obj = _extract_json_object('```json\n{"verdict": "pass", "scores": {"faithful": 4}}\n```')
        assert obj["verdict"] == "pass"

    def test_invalid_output_raises(self) -> None:
        from sidecar.rag.answer_judge import _extract_json_object

        try:
            _extract_json_object("not json at all")
        except JudgeError:
            pass
        else:
            raise AssertionError("expected JudgeError")

    def test_normalize_clamps_scores_and_derives_pass(self) -> None:
        verdict = normalize_verdict(_raw(scores={"faithful": 9, "complete": 0}, verdict="pass"))
        assert verdict["scores"]["faithful"] == 5
        assert verdict["scores"]["complete"] == 1
        assert verdict["passed"] is False

    def test_fail_verdict_forces_fail(self) -> None:
        verdict = normalize_verdict(_raw(verdict="fail", issues=["引用错位"]))
        assert verdict["passed"] is False and verdict["issues"] == ["引用错位"]

    def test_missing_dimension_recorded_as_issue(self) -> None:
        verdict = normalize_verdict({"scores": {"faithful": 4}, "verdict": "pass"})
        assert verdict["scores"]["complete"] == 1
        assert "missing_dimension:complete" in verdict["issues"]

    def test_non_dict_scores_raises(self) -> None:
        try:
            normalize_verdict({"verdict": "pass"})
        except JudgeError:
            pass
        else:
            raise AssertionError("expected JudgeError")


class TestJudgeTrace:
    def test_judge_trace_success(self) -> None:
        seen: list[str] = []

        def fake(prompt: str) -> str:
            seen.append(prompt)
            return json.dumps(_raw(scores={"faithful": 4}), ensure_ascii=False)

        row = judge_trace(_trace(), call_fn=fake)
        assert row["passed"] is True and row["verdict"] == "pass"
        assert row["scores"]["faithful"] == 4
        assert row["error"] == ""
        assert seen and "什么是 RAG？" in seen[0]

    def test_judge_trace_error_is_contained(self) -> None:
        def boom(_prompt: str) -> str:
            raise RuntimeError("api down")

        row = judge_trace(_trace(), call_fn=boom)
        assert row["passed"] is False and row["error"] == "api down"
        assert row["scores"] == {}

    def test_judge_trace_bad_payload(self) -> None:
        row = judge_trace(_trace(), call_fn=lambda _p: "oops")
        assert row["passed"] is False and row["error"]

    def test_resolve_judge_model_flags_same_model(self, monkeypatch) -> None:
        from config import config

        monkeypatch.setattr(config, "answer_eval_judge_model", "", raising=False)
        monkeypatch.setattr(config, "model_name", "deepseek-flash", raising=False)
        assert resolve_judge_model("deepseek-flash") == ("deepseek-flash", True)
        monkeypatch.setattr(config, "answer_eval_judge_model", "deepseek-reasoner", raising=False)
        assert resolve_judge_model("deepseek-flash") == ("deepseek-reasoner", False)


class TestEvaluateJudge:
    def test_evaluate_aggregates(self) -> None:
        good = _trace(trace_id="good")
        bad = _trace(trace_id="bad", answer="BAD-MARKER [1]")

        def fake(prompt: str) -> str:
            if "BAD-MARKER" in prompt:
                return json.dumps(_raw(scores={"faithful": 1}, verdict="fail", issues=["编造"]), ensure_ascii=False)
            return json.dumps(_raw(), ensure_ascii=False)

        report = evaluate_judge([good, bad], call_fn=fake)
        assert report["case_count"] == 2
        assert report["passed_count"] == 1 and report["pass_rate"] == 0.5
        assert report["error_count"] == 0
        assert report["dimension_fail_counts"]["faithful"] == 1
        assert report["avg_scores"]["faithful"] == 3.0

    def test_evaluate_limit_and_errors(self) -> None:
        traces = [_trace(trace_id=f"t{i}") for i in range(3)]

        def fake(_prompt: str) -> str:
            raise RuntimeError("boom")

        report = evaluate_judge(traces, call_fn=fake, limit=2)
        assert report["case_count"] == 2 and report["error_count"] == 2
        assert report["avg_scores"]["faithful"] == 0.0

    def test_gates(self) -> None:
        report = {"pass_rate": 0.5, "error_count": 2}
        gate = check_judge_gates(report, min_pass_rate=0.8, max_errors=1)
        assert gate["ok"] is False and len(gate["failures"]) == 2
        assert check_judge_gates({"pass_rate": 0.9, "error_count": 0}, min_pass_rate=0.8)["ok"] is True


class TestCalibration:
    def test_cohen_kappa_perfect_and_chance(self) -> None:
        assert cohen_kappa([(True, True), (False, False), (True, True)]) == 1.0
        assert cohen_kappa([(True, False), (False, True)]) == -1.0
        assert cohen_kappa([]) == 0.0

    def test_spearman_monotonic(self) -> None:
        assert spearman_corr([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0
        assert spearman_corr([1, 2, 3], [3, 2, 1]) == -1.0
        assert spearman_corr([1, 1, 1], [1, 2, 3]) == 0.0

    def test_calibrate_judge_matches_latest_feedback(self) -> None:
        cases = []
        feedback = []
        for i in range(20):
            passed = i % 2 == 0
            cases.append(
                {"trace_id": f"t{i}", "passed": passed, "scores": dict.fromkeys(DIMENSIONS, 5 if passed else 1)}
            )
            feedback.append({"trace_id": f"t{i}", "rating": 5 if passed else 1})
            # 旧反馈应被最后一条覆盖（先给反向，后面再给正确）
            feedback.insert(0, {"trace_id": f"t{i}", "rating": 1 if passed else 5})
        result = calibrate_judge(cases, feedback, min_samples=20, min_kappa=0.6)
        assert result["sample_count"] == 20
        assert result["kappa"] == 1.0
        assert result["spearman"] == 1.0
        assert result["ok"] is True

    def test_calibrate_judge_fails_when_insufficient_or_disagreeing(self) -> None:
        cases = [{"trace_id": "t1", "passed": True, "scores": dict.fromkeys(DIMENSIONS, 5)}]
        result = calibrate_judge(cases, [{"trace_id": "t1", "rating": "down"}], min_samples=20)
        assert result["sample_count"] == 1
        assert result["meets_min_samples"] is False and result["ok"] is False
        cases = [{"trace_id": f"t{i}", "passed": True, "scores": dict.fromkeys(DIMENSIONS, 5)} for i in range(25)]
        feedback = [{"trace_id": f"t{i}", "rating": "down"} for i in range(25)]
        result = calibrate_judge(cases, feedback, min_samples=20, min_kappa=0.6)
        assert result["meets_min_samples"] is True
        assert result["meets_kappa"] is False and result["ok"] is False


class TestGoldPointCoverage:
    def _raw_with_coverage(self, coverage, verdict: str = "pass") -> dict:
        payload = _raw(verdict=verdict)
        payload["scores"]["coverage"] = coverage
        payload["unsupported_claims"] = ["无出处的断言"]
        return payload

    def test_prompt_with_and_without_key_points(self) -> None:
        prompt = build_judge_prompt(_trace(), key_points=["要点甲", "要点乙"])
        assert "【金标要点】" in prompt and "1. 要点甲" in prompt and "2. 要点乙" in prompt
        plain = build_judge_prompt(_trace())
        assert "未提供" in plain and "要点甲" not in plain

    def test_normalize_requires_coverage_only_when_asked(self) -> None:
        ignored = normalize_verdict(self._raw_with_coverage(1), require_coverage=False)
        assert "coverage" not in ignored["scores"]
        assert ignored["passed"] is True
        assert ignored["unsupported_claims"] == ["无出处的断言"]

        strict = normalize_verdict(self._raw_with_coverage(1), require_coverage=True)
        assert strict["scores"]["coverage"] == 1 and strict["passed"] is False

        missing = normalize_verdict(_raw(), require_coverage=True)
        assert "missing_dimension:coverage" in missing["issues"]
        assert missing["scores"]["coverage"] == 1 and missing["passed"] is False

        good = normalize_verdict(self._raw_with_coverage(4), require_coverage=True)
        assert good["scores"]["coverage"] == 4 and good["passed"] is True

    def test_judge_trace_with_key_points_uses_coverage(self) -> None:
        seen: list[str] = []

        def fake(prompt: str) -> str:
            seen.append(prompt)
            return json.dumps(self._raw_with_coverage(5), ensure_ascii=False)

        row = judge_trace(_trace(), call_fn=fake, key_points=["要点甲"])
        assert "要点甲" in seen[0]
        assert row["scores"]["coverage"] == 5 and row["passed"] is True
        assert row["unsupported_claims"] == ["无出处的断言"]

    def test_evaluate_judge_with_gold_points_mixes_coverage(self) -> None:
        traces = [_trace(trace_id="g1", question="金标题"), _trace(trace_id="n1", question="普通题")]
        prompts: dict[str, str] = {}

        def fake(prompt: str) -> str:
            if "金标题" in prompt:
                prompts["gold"] = prompt
                return json.dumps(self._raw_with_coverage(5), ensure_ascii=False)
            prompts["plain"] = prompt
            return json.dumps(_raw(), ensure_ascii=False)

        report = evaluate_judge(traces, call_fn=fake, gold_points={"金标题": ["要点甲"]})
        assert report["gold_case_count"] == 1
        assert report["case_count"] == 2 and report["passed_count"] == 2
        assert report["avg_scores"]["coverage"] == 5.0
        assert report["dimension_fail_counts"]["coverage"] == 0
        assert "coverage" not in report["cases"][1]["scores"]
        assert "要点甲" in prompts["gold"] and "要点甲" not in prompts["plain"]
