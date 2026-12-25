"""回答阶段离线评测：确定性契约检查 + 可选 LLM judge / 人工反馈校准。

用法：
    uv run python scripts/answer_eval.py --workspace /path/to/workspace
    uv run python scripts/answer_eval.py --traces .noteai/answer_eval/traces.jsonl --json-out report.json
    uv run python scripts/answer_eval.py --traces ... --baseline baseline.json   # 通过率下降 >0.05 判回归
    uv run python scripts/answer_eval.py --traces ... --min-pass-rate 0.95
    uv run python scripts/answer_eval.py --workspace ... --judge --judge-model deepseek-reasoner
    uv run python scripts/answer_eval.py --workspace ... --judge --calibrate   # 用人工反馈校准 judge

轨迹由 RAG 对话自动写入工作区 ``.noteai/answer_eval/traces.jsonl``（见
``sidecar/rag/answer_trace.py``）；确定性检查项见 ``sidecar/rag/answer_eval.py``；
语义 judge 见 ``sidecar/rag/answer_judge.py``。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "python"))


def _default_trace_path(workspace: str) -> Path:
    from sidecar.rag.answer_trace import trace_path

    return trace_path(workspace)


def load_gold_points(path: Path) -> dict[str, list[str]]:
    """从 gold fixture 读取 question → key_points（只保留带 key_points 的题）。"""
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SystemExit(f"gold 文件无法读取：{path}（{exc}）") from exc
    raw_cases = data.get("cases") if isinstance(data, dict) else data
    if not isinstance(raw_cases, list):
        raise SystemExit(f"gold 格式错误：{path} 需要 cases 列表")
    points_by_question: dict[str, list[str]] = {}
    for idx, item in enumerate(raw_cases, 1):
        if not isinstance(item, dict):
            raise SystemExit(f"gold 第 {idx} 条不是对象")
        question = str(item.get("question") or "").strip()
        if not question:
            raise SystemExit(f"gold 第 {idx} 条缺少 question")
        points = [str(p).strip() for p in (item.get("key_points") or []) if str(p).strip()]
        if points:
            points_by_question[question] = points
    if not points_by_question:
        raise SystemExit(f"gold 文件里没有任何带 key_points 的用例：{path}")
    return points_by_question


def _print_report(report: dict, *, max_cases: int) -> None:
    print(f"trace_count={report['trace_count']}  passed={report['passed_count']}  pass_rate={report['pass_rate']:.3f}")
    print(f"avg_answer_chars={report['avg_answer_chars']}  avg_citations={report['avg_citations']}")
    if report["failure_counts"]:
        print("")
        print("失败项计数：")
        for code, count in report["failure_counts"].items():
            print(f"  - {code}: {count}")
    failed = [row for row in report["cases"] if not row["passed"]]
    if failed:
        print("")
        print(f"失败明细（展示前 {min(len(failed), max_cases)} / {len(failed)} 条）：")
        for row in failed[:max_cases]:
            print(f"[FAIL] {row['trace_id']} {row['question']}")
            for violation in row["violations"]:
                print(f"    - {violation['code']}: {violation['detail']}")


def _print_judge_report(report: dict, *, max_cases: int) -> None:
    print("")
    print(
        f"[judge] judge_model={report['judge_model']}  case_count={report['case_count']}  "
        f"pass_rate={report['pass_rate']:.3f}  errors={report['error_count']}"
    )
    avg = "  ".join(f"{dim}={report['avg_scores'][dim]:.2f}" for dim in report["avg_scores"])
    print(f"[judge] avg_scores: {avg}")
    fails = ", ".join(f"{dim}:{count}" for dim, count in report["dimension_fail_counts"].items() if count)
    if fails:
        print(f"[judge] 分维度不及格计数: {fails}")
    if report.get("same_model_case_count"):
        print(
            f"[judge] 注意：{report['same_model_case_count']} 条记录的 judge 模型与回答模型相同，建议解耦后用人工标注校准"
        )
    failed = [row for row in report["cases"] if not row["passed"]]
    for row in failed[:max_cases]:
        detail = row["error"] or "; ".join(row.get("issues") or [])
        print(f"[judge:FAIL] {row['trace_id']} {row['question']} -> {detail}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="回答阶段离线评测")
    parser.add_argument("--workspace", default="", help="工作区路径；缺省使用当前配置")
    parser.add_argument(
        "--traces", default="", help="轨迹 JSONL 路径；缺省为 <工作区>/.noteai/answer_eval/traces.jsonl"
    )
    parser.add_argument("--json-out", default="", help="把完整报告写入 JSON 文件")
    parser.add_argument("--baseline", default="", help="基线报告 JSON（由 --json-out 产生），用于对比回归")
    parser.add_argument("--max-drop", type=float, default=0.05, help="通过率允许下降幅度（默认 0.05）")
    parser.add_argument("--min-pass-rate", type=float, default=0.0, help="确定性检查通过率绝对下限")
    parser.add_argument("--max-cases", type=int, default=20, help="终端最多展示多少条失败明细")
    parser.add_argument("--judge", action="store_true", help="额外运行 LLM-as-judge 语义评测")
    parser.add_argument("--judge-model", default="", help="judge 模型名覆盖（缺省取 config.answer_eval_judge_model）")
    parser.add_argument("--judge-limit", type=int, default=0, help="只评测前 N 条轨迹（0=全部）")
    parser.add_argument("--min-judge-pass-rate", type=float, default=0.0, help="judge 通过率绝对下限")
    parser.add_argument("--max-judge-errors", type=int, default=0, help="允许的 judge 调用/解析失败条数")
    parser.add_argument("--calibrate", action="store_true", help="用工作区人工反馈校准 judge（隐含 --judge）")
    parser.add_argument(
        "--gold",
        default="",
        help="gold fixture YAML（含 key_points）：只评命中金标问题的轨迹，并为 judge 启用 coverage 维度",
    )
    parser.add_argument("--min-kappa", type=float, default=0.6, help="校准 kappa 下限（默认 0.6）")
    parser.add_argument("--min-calibration-samples", type=int, default=20, help="校准所需最少配对样本数")
    args = parser.parse_args(argv)

    from sidecar.rag.answer_eval import calibrate_judge, check_answer_gates, evaluate_traces
    from sidecar.rag.answer_trace import iter_traces

    workspace = args.workspace
    if not workspace:
        from config import config

        workspace = str(getattr(config, "workspace_path", "") or "")
    if workspace:
        workspace = str(Path(workspace).expanduser().resolve())

    if args.traces:
        trace_file = Path(args.traces).expanduser()
    else:
        if not workspace:
            print("未设置工作区：请通过 --workspace 或 --traces 指定", file=sys.stderr)
            return 2
        trace_file = _default_trace_path(workspace)

    traces = iter_traces(trace_file)
    if not traces:
        print(f"没有可评测的回答轨迹：{trace_file}", file=sys.stderr)
        return 2

    gold_points: dict[str, list[str]] = {}
    if args.gold:
        gold_points = load_gold_points(Path(args.gold).expanduser())
        selected_traces = [t for t in traces if str(t.get("question") or "").strip() in gold_points]
        if not selected_traces:
            print(f"gold 中的问题在轨迹里一条也没命中（gold={len(gold_points)} 题）：{trace_file}", file=sys.stderr)
            return 2
        print(
            f"[gold] {Path(args.gold).name}: {len(gold_points)} 题带要点，"
            f"匹配轨迹 {len(selected_traces)}/{len(traces)} 条",
            file=sys.stderr,
        )
        traces = selected_traces

    report = evaluate_traces(traces)
    _print_report(report, max_cases=max(0, args.max_cases))

    failures: list[str] = []

    do_judge = args.judge or args.calibrate
    if do_judge:
        from sidecar.rag.answer_judge import check_judge_gates, evaluate_judge

        judge_kwargs: dict = {"model": args.judge_model, "limit": max(0, args.judge_limit)}
        if gold_points:
            judge_kwargs["gold_points"] = gold_points
        judge_report = evaluate_judge(traces, **judge_kwargs)
        if args.gold:
            judge_report["gold_path"] = str(Path(args.gold).expanduser())
        report["judge"] = judge_report
        _print_judge_report(judge_report, max_cases=max(0, args.max_cases))
        judge_gate = check_judge_gates(
            judge_report,
            min_pass_rate=args.min_judge_pass_rate,
            max_errors=args.max_judge_errors,
        )
        failures.extend(judge_gate["failures"])

    if args.calibrate:
        if not workspace:
            print("校准需要 --workspace（读取人工反馈）", file=sys.stderr)
            return 2
        from sidecar.rag.answer_feedback import feedback_path, iter_feedback

        records = iter_feedback(feedback_path(workspace))
        calibration = calibrate_judge(
            report["judge"]["cases"],
            records,
            min_samples=args.min_calibration_samples,
            min_kappa=args.min_kappa,
        )
        report["calibration"] = calibration
        print("")
        print(
            f"[calibrate] sample_count={calibration['sample_count']}  agreement={calibration['agreement']:.3f}  "
            f"kappa={calibration['kappa']:.3f}  spearman={calibration['spearman']:.3f}"
        )
        if not calibration["meets_min_samples"]:
            failures.append(f"校准样本不足：{calibration['sample_count']} < {calibration['min_samples']}")
        if not calibration["meets_kappa"]:
            failures.append(f"judge 与人工一致性 kappa={calibration['kappa']:.3f} 低于 {calibration['min_kappa']:.3f}")

    if args.json_out:
        out = Path(args.json_out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nJSON 报告：{out}")

    baseline = None
    if args.baseline:
        baseline_path = Path(args.baseline).expanduser()
        try:
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"基线报告无法读取：{baseline_path}（{exc}）", file=sys.stderr)
            return 2

    gate = check_answer_gates(
        report,
        baseline=baseline,
        max_drop=args.max_drop,
        min_pass_rate=args.min_pass_rate,
    )
    comparison = gate["comparison"]
    if comparison:
        item = comparison["deltas"]["pass_rate"]
        print(
            f"\npass_rate: {item['baseline']:.3f} → {item['current']:.3f}"
            f"（{item['delta']:+.3f}，允许下降 {comparison['max_drop']:.3f}）"
        )
    failures.extend(gate["failures"])
    if not failures:
        print("\n门禁通过")
        return 0
    print("", file=sys.stderr)
    for failure in failures:
        print(f"[FAIL] {failure}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
