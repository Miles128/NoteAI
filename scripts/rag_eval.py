"""RAG 检索离线评测：按 fixture 跑真实检索器，输出 recall@k / MRR / 命中率。

用法：
    uv run python scripts/rag_eval.py --fixture tests/fixtures/rag_eval_queries.example.yaml --workspace /path/to/workspace
    uv run python scripts/rag_eval.py --fixture ... --check   # 只校验 fixture 结构，不触发检索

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
    args = parser.parse_args(argv)

    cases = load_fixture(Path(args.fixture).expanduser())
    if args.check:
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

    from sidecar.rag.eval_metrics import evaluate_cases
    from sidecar.rag.retriever import retrieve

    report = evaluate_cases(cases, retrieve, k=max(1, args.top_k))
    _print_report(report)

    if args.json_out:
        out = Path(args.json_out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nJSON 报告：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
