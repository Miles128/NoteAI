"""RAG 检索离线评测：按 fixture 跑真实检索器，输出 recall@k / MRR / 命中率。

用法：
    uv run python scripts/rag_eval.py --fixture tests/fixtures/rag_eval_queries.example.yaml --workspace /path/to/workspace
    uv run python scripts/rag_eval.py --fixture ... --check   # 只校验 fixture 结构，不触发检索
    uv run python scripts/rag_eval.py --fixture ... --check --workspace /path/to/workspace  # 同时校验路径与 quote

回归门禁（改检索参数前后各跑一次）：
    # 第一次：把结果存成基线
    uv run python scripts/rag_eval.py --fixture gold.yaml --workspace ~/vault --json-out baseline.json
    # 之后：与基线对比，recall/mrr/hit_rate 任一下降超过 0.05 即失败
    uv run python scripts/rag_eval.py --fixture gold.yaml --workspace ~/vault --baseline baseline.json
    # 也可以只卡绝对下限
    uv run python scripts/rag_eval.py --fixture gold.yaml --workspace ~/vault --min-recall 0.8

fixture 形如（扩展字段均可缺省）：
    cases:
      - id: CHAIN-01
        type: multi_hop            # fact | compare | multi_hop | gap | time | unanswerable
        question: "..."
        expected_paths: ["Notes/AI/RAG 原理.md"]
        key_points: ["论断一", "论断二"]      # 供 LLM judge 评要点覆盖
        evidence:                            # 段落锚点：quote 需是 chunk 原文片段
          - {path: "Notes/AI/RAG 原理.md", heading: "流程", quote: "原文片段"}
        expected_behavior: answer            # answer | partial | refuse
        as_of: 2026-12-01
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "python"))


CASE_TYPES = ("fact", "compare", "multi_hop", "gap", "time", "unanswerable")
EXPECTED_BEHAVIORS = ("answer", "partial", "refuse")


def _normalize_key_points(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(p).strip() for p in raw if str(p).strip()]


def _normalize_evidence(raw, where: str) -> list[dict]:
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        raise SystemExit(f"{where} 的 evidence 需要列表")
    anchors: list[dict] = []
    for idx, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise SystemExit(f"{where} 的 evidence 第 {idx} 条不是对象")
        path = str(item.get("path") or "").strip()
        quote = str(item.get("quote") or "").strip()
        if not path or not quote:
            raise SystemExit(f"{where} 的 evidence 第 {idx} 条缺少 path 或 quote")
        anchor = {"path": path, "quote": quote}
        heading = str(item.get("heading") or "").strip()
        if heading:
            anchor["heading"] = heading
        anchors.append(anchor)
    return anchors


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

        case_type = str(item.get("type") or "").strip()
        if case_type and case_type not in CASE_TYPES:
            raise SystemExit(f"fixture 第 {idx} 条 type 非法：{case_type}（可选 {', '.join(CASE_TYPES)}）")
        behavior = str(item.get("expected_behavior") or "").strip()
        if behavior and behavior not in EXPECTED_BEHAVIORS:
            raise SystemExit(f"fixture 第 {idx} 条 expected_behavior 非法：{behavior}")

        refuse = behavior == "refuse" or case_type == "unanswerable"
        if refuse and expected:
            raise SystemExit(f"fixture 第 {idx} 条为拒答/无答案题，不应设置 expected_paths")
        if not expected and not refuse:
            raise SystemExit(f"fixture 第 {idx} 条缺少 expected_paths")
        if refuse and not behavior:
            behavior = "refuse"

        key_points = _normalize_key_points(item.get("key_points"))
        evidence = _normalize_evidence(item.get("evidence"), f"fixture 第 {idx} 条")
        if refuse and evidence:
            raise SystemExit(f"fixture 第 {idx} 条为拒答/无答案题，不应设置 evidence")
        cases.append(
            {
                "id": str(item.get("id") or "").strip(),
                "type": case_type or "unspecified",
                "theme": str(item.get("theme") or "").strip(),
                "question": question,
                "expected_paths": expected,
                "key_points": key_points,
                "evidence": evidence,
                "expected_behavior": behavior,
                "as_of": str(item.get("as_of") or "").strip(),
            }
        )
    if not cases:
        raise SystemExit(f"fixture 为空：{path}")
    return cases


def check_fixture_against_workspace(cases: list[dict], workspace: Path) -> list[str]:
    """校验 gold 的期望路径与证据 quote 在工作区仍能命中（防改名/抄错）。"""
    problems: list[str] = []
    text_cache: dict[str, str | None] = {}

    def _read(rel: str) -> str | None:
        if rel not in text_cache:
            candidate = (workspace / rel).resolve()
            root = workspace.resolve()
            if root not in candidate.parents or not candidate.is_file():
                text_cache[rel] = None
            else:
                try:
                    text_cache[rel] = "".join(candidate.read_text(encoding="utf-8").split())
                except OSError:
                    text_cache[rel] = None
        return text_cache[rel]

    missing_paths: set[str] = set()
    for case in cases:
        label = case.get("id") or case["question"]
        for path in case.get("expected_paths") or []:
            if _read(path) is None:
                missing_paths.add(path)
        for anchor in case.get("evidence") or []:
            text = _read(anchor["path"])
            if text is None:
                missing_paths.add(anchor["path"])
                continue
            quote = "".join(anchor["quote"].split())
            if quote not in text:
                problems.append(f"{label}: evidence.quote 未在 {anchor['path']} 中找到：{anchor['quote'][:40]}")
    for path in sorted(missing_paths):
        problems.append(f"gold 中存在工作区不存在的路径：{path}")
    return problems


def _print_report(report: dict) -> None:
    print(f"case_count={report['case_count']} k={report['k']}")
    print(f"recall@k={report['recall_at_k']:.3f}  mrr={report['mrr']:.3f}  hit_rate={report['hit_rate']:.3f}")
    if report.get("evidence_case_count"):
        print(f"evidence_hit_rate={report['evidence_hit_rate']:.3f}  evidence_cases={report['evidence_case_count']}")
    per_type = report.get("per_type") or {}
    if len(per_type) > 1 or (per_type and "unspecified" not in per_type):
        for name, stats in per_type.items():
            print(
                f"  [{name}] n={stats['count']} recall@k={stats['recall_at_k']:.3f} "
                f"mrr={stats['mrr']:.3f} evidence={stats['evidence_hit_rate']:.3f}"
            )
    print("")
    for row in report["cases"]:
        rank = row["first_relevant_rank"]
        rank_text = f"#{rank}" if rank else ("skip" if not row.get("scored") else "miss")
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
        # 给了工作区就顺手校验 gold set 的路径与证据 quote 是否还命中，避免笔记改名/抄错悄悄失效。
        if args.workspace:
            workspace = Path(args.workspace).expanduser().resolve()
            problems = check_fixture_against_workspace(cases, workspace)
            if problems:
                print(f"fixture 校验失败（{len(problems)} 条）：", file=sys.stderr)
                for problem in problems:
                    print(f"  - {problem}", file=sys.stderr)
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
