"""RAG 检索离线评测：按 fixture 跑真实检索器，输出 recall@k / MRR / 命中率。

用法：
    uv run python scripts/rag_eval.py --fixture tests/fixtures/rag_eval_queries.example.yaml --workspace /path/to/workspace
    uv run python scripts/rag_eval.py --fixture ... --check   # 只校验 fixture 结构，不触发检索

回归门禁（改检索参数前后各跑一次）：
    # 第一次：把结果存成基线
    uv run python scripts/rag_eval.py --fixture gold.yaml --workspace ~/vault --json-out baseline.json
    # 之后：与基线对比，recall/mrr/hit_rate 任一下降超过 0.05 即失败
    uv run python scripts/rag_eval.py --fixture gold.yaml --workspace ~/vault --baseline baseline.json
    # 也可以只卡绝对下限
    uv run python scripts/rag_eval.py --fixture gold.yaml --workspace ~/vault --min-recall 0.8

fixture 形如：
    cases:
      - question: "RAG 的检索是怎么做的？"
        expected_paths: ["Notes/AI/RAG 原理.md"]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "python"))


def load_fixture(path: Path) -> list[dict]:
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw_cases = data.get("cases") if isinstance(data, dict) else data
    if not isinstance(raw_cases, list):
        raise SystemExit(f"fixture 格式错误：{path} 需要 cases 列表")

    cases: list[dict] = []
    for idx, item in enumerate(raw_cases, 1):
        if not isinstance(item, dict):
            raise SystemExit(f"fixture 第 {idx} 条不是对象")
        question = str(item.get("question") or "").strip()
        expected = [str(p) for p in (item.get("expected_paths") or []) if str(p).strip()]
        if not question:
            raise SystemExit(f"fixture 第 {idx} 条缺少 question")
        if not expected:
            raise SystemExit(f"fixture 第 {idx} 条缺少 expected_paths")
        cases.append({"question": question, "expected_paths": expected})
    if not cases:
        raise SystemExit(f"fixture 为空：{path}")
    return cases


def _print_report(report: dict) -> None:
    print(f"case_count={report['case_count']} k={report['k']}")
    print(f"recall@k={report['recall_at_k']:.3f}  mrr={report['mrr']:.3f}  hit_rate={report['hit_rate']:.3f}")
    print("")
    for row in report["cases"]:
        rank = row["first_relevant_rank"]
        rank_text = f"#{rank}" if rank else "miss"
        print(f"[{rank_text}] {row['question']}")
        for path in row["ranked_paths"]:
            print(f"    - {path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RAG 检索离线评测")
    parser.add_argument("--fixture", required=True, help="gold fixture YAML 路径")
    parser.add_argument("--workspace", default="", help="工作区路径；缺省使用当前配置")
    parser.add_argument("-k", "--top-k", type=int, default=5, help="recall@k 的 k（默认 5）")
    parser.add_argument("--json-out", default="", help="把逐题结果写入 JSON 文件")
    parser.add_argument(
        "--lightrag-mode",
        choices=["off", "chunks", "graph"],
        default="",
        help="临时覆盖 LightRAG 召回模式，用于三模式对比（不写回配置）",
    )
    parser.add_argument("--check", action="store_true", help="只校验 fixture，不执行检索")
    parser.add_argument("--baseline", default="", help="基线报告 JSON（由 --json-out 产生），用于对比回归")
    parser.add_argument(
        "--max-drop",
        type=float,
        default=0.05,
        help="与基线对比时允许的指标下降幅度（默认 0.05）",
    )
    parser.add_argument("--min-recall", type=float, default=0.0, help="recall@k 绝对下限，低于则失败")
    parser.add_argument("--min-mrr", type=float, default=0.0, help="MRR 绝对下限，低于则失败")
    parser.add_argument("--min-hit-rate", type=float, default=0.0, help="命中率绝对下限，低于则失败")
    args = parser.parse_args(argv)

    cases = load_fixture(Path(args.fixture).expanduser())
    if args.check:
        # 给了工作区就顺手校验 gold set 的路径是否还存在，避免笔记改名后 fixture 悄悄失效。
        if args.workspace:
            workspace = Path(args.workspace).expanduser().resolve()
            missing = sorted(
                {
                    path
                    for case in cases
                    for path in case["expected_paths"]
                    if not (workspace / path).exists()
                }
            )
            if missing:
                print(f"fixture 中存在工作区不存在的路径（{len(missing)} 条）：", file=sys.stderr)
                for path in missing:
                    print(f"  - {path}", file=sys.stderr)
                return 1
        print(f"fixture OK: {len(cases)} 条用例")
        return 0

    from config import config

    if args.workspace:
        config.workspace_path = str(Path(args.workspace).expanduser().resolve())
    if not config.workspace_path:
        print("未设置工作区：请通过 --workspace 指定", file=sys.stderr)
        return 1
    if args.lightrag_mode:
        config.rag_lightrag_mode = args.lightrag_mode
    print(f"LightRAG 模式：{getattr(config, 'rag_lightrag_mode', 'off')}", file=sys.stderr)

    from sidecar.rag.eval_metrics import check_gates, evaluate_cases
    from sidecar.rag.retriever import retrieve

    report = evaluate_cases(cases, retrieve, k=max(1, args.top_k))
    _print_report(report)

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

    gate = check_gates(
        report,
        baseline=baseline,
        max_drop=args.max_drop,
        min_recall=args.min_recall,
        min_mrr=args.min_mrr,
        min_hit_rate=args.min_hit_rate,
    )
    comparison = gate["comparison"]
    if comparison:
        print("")
        for metric, item in comparison["deltas"].items():
            print(
                f"{metric}: {item['baseline']:.3f} → {item['current']:.3f}"
                f"（{item['delta']:+.3f}，允许下降 {comparison['max_drop']:.3f}）"
            )

    if gate["ok"]:
        print("\n门禁通过")
        return 0
    print("", file=sys.stderr)
    for failure in gate["failures"]:
        print(f"[FAIL] {failure}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
