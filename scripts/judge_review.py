"""LLM judge 人工复核：导出盲评表 → 计算逐维一致率 / Cohen's kappa / 混淆矩阵。

用法：
    # 1) 先跑 answer_eval 产出 judge 报告，例如：
    #    uv run python scripts/answer_eval.py --workspace ~/vault --judge --gold gold.yaml --json-out judge.json
    # 2) 按 judge 结果分层抽样（pass / borderline / fail 各 15 条 → 共 45 条）导出盲评表
    uv run python scripts/judge_review.py export --report judge.json --traces ~/vault/.noteai/answer_eval/traces.jsonl \\
        --out review.csv --key-out review.key.json --per-stratum 15
    # 3) 两位评审填写 rater_a_* / rater_b_* 列（1-5 分，3=合格；空=未评）后计分
    uv run python scripts/judge_review.py score --review review.csv --key review.key.json --min-kappa 0.6

盲评表不含 judge 分数；judge 结果只写入 key 文件（勿发给评审）。一致率/κ 按
「维度分数 >= 3 视为通过」二值化计算；重叠样本同时给出评审员之间（a vs b）的 κ。
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "python"))

DIMENSIONS = ("faithful", "coverage")
STRATA = ("pass", "borderline", "fail")
PASS_SCORE = 3
REVIEW_COLUMNS = [
    "case_id",
    "stratum",
    "question",
    "answer",
    "evidence",
    "citations",
    "rater_a_faithful",
    "rater_a_coverage",
    "rater_a_notes",
    "rater_b_faithful",
    "rater_b_coverage",
    "rater_b_notes",
]


def classify_stratum(case: dict) -> str:
    """按 judge 结果分层：未通过=fail；通过但存在 3 分边缘维=borderline；否则 pass。"""
    if not case.get("passed"):
        return "fail"
    scores = case.get("scores") or {}
    for value in scores.values():
        if isinstance(value, (int, float)) and not isinstance(value, bool) and int(value) <= PASS_SCORE:
            return "borderline"
    return "pass"


def select_stratified(cases: list[dict], *, per_stratum: int = 15, seed: int = 42) -> list[dict]:
    """按分层各抽最多 per_stratum 条；先按 trace_id 排序再洗牌，保证可复现。"""
    usable = [c for c in cases or [] if isinstance(c, dict) and not c.get("error") and c.get("trace_id")]
    groups: dict[str, list[dict]] = {name: [] for name in STRATA}
    for case in usable:
        groups[classify_stratum(case)].append(case)
    rng = random.Random(int(seed))
    picked: list[dict] = []
    for name in STRATA:
        rows = sorted(groups[name], key=lambda r: str(r.get("trace_id") or ""))
        rng.shuffle(rows)
        picked.extend(rows[: max(0, int(per_stratum))])
    return picked


def parse_score(raw: Any) -> int | None:
    text = str(raw if raw is not None else "").strip()
    if not text:
        return None
    try:
        value = int(round(float(text)))
    except ValueError:
        return None
    return max(1, min(5, value))


def _format_citations(citations: list | None, *, limit: int = 12) -> str:
    rows: list[str] = []
    for cite in (citations or [])[:limit]:
        if not isinstance(cite, dict):
            continue
        idx = cite.get("index")
        label = cite.get("source_label") or cite.get("file_name") or cite.get("file_path") or cite.get("url") or ""
        section = cite.get("section_title") or ""
        rows.append(f"[{idx}] {label}" + (f" › {section}" if section else ""))
    return "; ".join(rows)


def _load_json_report(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _judge_cases_from_report(report: dict) -> list[dict]:
    judge = report.get("judge") if isinstance(report.get("judge"), dict) else report
    cases = judge.get("cases") if isinstance(judge, dict) else None
    return [c for c in (cases or []) if isinstance(c, dict)]


def _load_traces(path: Path) -> dict[str, dict]:
    from sidecar.rag.answer_trace import iter_traces

    return {str(t.get("trace_id") or ""): t for t in iter_traces(path) if isinstance(t, dict)}


def export_review(
    report: dict,
    traces: dict[str, dict],
    *,
    per_stratum: int = 15,
    seed: int = 42,
    max_evidence_chars: int = 2500,
) -> tuple[list[dict], dict]:
    """返回 (csv 行列表, key 字典)。key 里只放 judge 原始分数，不进盲评表。"""
    picked = select_stratified(_judge_cases_from_report(report), per_stratum=per_stratum, seed=seed)
    rows: list[dict] = []
    key_cases: dict[str, dict] = {}
    for case in picked:
        trace_id = str(case.get("trace_id") or "")
        trace = traces.get(trace_id) or {}
        key_cases[trace_id] = {
            "stratum": classify_stratum(case),
            "scores": case.get("scores") or {},
            "passed": bool(case.get("passed")),
            "verdict": str(case.get("verdict") or ""),
            "issues": list(case.get("issues") or []),
            "judge_model": str(case.get("judge_model") or ""),
        }
        rows.append(
            {
                "case_id": trace_id,
                "stratum": classify_stratum(case),
                "question": str(case.get("question") or trace.get("question") or ""),
                "answer": str(trace.get("answer") or ""),
                "evidence": str(trace.get("context") or "")[:max_evidence_chars],
                "citations": _format_citations(trace.get("citations")),
                "rater_a_faithful": "",
                "rater_a_coverage": "",
                "rater_a_notes": "",
                "rater_b_faithful": "",
                "rater_b_coverage": "",
                "rater_b_notes": "",
            }
        )
    key = {"judge_model": str(report.get("judge_model") or ""), "per_stratum": per_stratum, "cases": key_cases}
    return rows, key


def write_review_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=REVIEW_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_review_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as fh:
        return [dict(row) for row in csv.DictReader(fh)]


def _binary(value: int | None) -> bool | None:
    return None if value is None else value >= PASS_SCORE


def compute_review_stats(
    review_rows: list[dict],
    key_cases: dict[str, dict],
    *,
    dims: tuple[str, ...] = DIMENSIONS,
    rater: str = "a",
    pass_score: int = PASS_SCORE,
) -> dict:
    """逐维计算 judge vs 人工一致率/κ/混淆矩阵，以及评审员之间的重叠一致率/κ。"""
    from sidecar.rag.answer_eval import cohen_kappa

    def _rater_score(row: dict, who: str, dim: str) -> int | None:
        return parse_score(row.get(f"rater_{who}_{dim}"))

    dims_report: dict[str, dict] = {}
    for dim in dims:
        pairs: list[tuple[bool, bool]] = []
        confusion = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
        excluded = {"missing_judge": 0, "missing_human": 0}
        for row in review_rows:
            case_id = str(row.get("case_id") or "")
            judge_scores = ((key_cases.get(case_id) or {}).get("scores") or {})
            judge_value = judge_scores.get(dim)
            human_value = _rater_score(row, rater, dim)
            if judge_value is None or isinstance(judge_value, bool):
                excluded["missing_judge"] += 1
                continue
            if human_value is None:
                excluded["missing_human"] += 1
                continue
            judge_pass = int(judge_value) >= pass_score
            human_pass = human_value >= pass_score
            pairs.append((judge_pass, human_pass))
            if judge_pass and human_pass:
                confusion["tp"] += 1
            elif judge_pass and not human_pass:
                confusion["fp"] += 1
            elif not judge_pass and human_pass:
                confusion["fn"] += 1
            else:
                confusion["tn"] += 1
        count = len(pairs)
        agreement = round(sum(1 for j, h in pairs if j == h) / count, 4) if count else 0.0
        dims_report[dim] = {
            "sample_count": count,
            "agreement": agreement,
            "kappa": cohen_kappa(pairs),
            "confusion": confusion,
            "excluded": excluded,
        }

    overlap_pairs: dict[str, list[tuple[bool, bool]]] = {dim: [] for dim in dims}
    for row in review_rows:
        for dim in dims:
            a = _rater_score(row, "a", dim)
            b = _rater_score(row, "b", dim)
            if a is None or b is None:
                continue
            overlap_pairs[dim].append((a >= pass_score, b >= pass_score))
    inter_rater = {
        dim: {
            "overlap_count": len(pairs),
            "agreement": round(sum(1 for x, y in pairs if x == y) / len(pairs), 4) if pairs else 0.0,
            "kappa": cohen_kappa(pairs),
        }
        for dim, pairs in overlap_pairs.items()
    }
    return {
        "rater": rater,
        "pass_score": pass_score,
        "review_count": len(review_rows),
        "dimensions": dims_report,
        "inter_rater": inter_rater,
    }


def _print_stats(stats: dict) -> None:
    print(f"review_count={stats['review_count']}  rater={stats['rater']}  pass_score={stats['pass_score']}")
    for dim, item in stats["dimensions"].items():
        print(
            f"[{dim}] n={item['sample_count']} agreement={item['agreement']:.3f} kappa={item['kappa']:.3f} "
            f"confusion={item['confusion']} excluded={item['excluded']}"
        )
    for dim, item in stats["inter_rater"].items():
        if item["overlap_count"]:
            print(
                f"[rater a vs b · {dim}] overlap={item['overlap_count']} "
                f"agreement={item['agreement']:.3f} kappa={item['kappa']:.3f}"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LLM judge 人工复核（导出盲评表 / 计算一致率）")
    sub = parser.add_subparsers(dest="command", required=True)

    export = sub.add_parser("export", help="导出盲评表 CSV 与 judge key JSON")
    export.add_argument("--report", required=True, help="answer_eval --json-out 产出的报告 JSON")
    export.add_argument("--traces", required=True, help="回答轨迹 JSONL（traces.jsonl）")
    export.add_argument("--out", required=True, help="输出盲评表 CSV")
    export.add_argument("--key-out", default="", help="judge key JSON（默认 <out>.key.json）")
    export.add_argument("--per-stratum", type=int, default=15, help="每层最多抽取条数（默认 15）")
    export.add_argument("--seed", type=int, default=42, help="抽样随机种子")
    export.add_argument("--max-evidence-chars", type=int, default=2500, help="盲评表里展示的证据字符上限")

    score = sub.add_parser("score", help="读回盲评表并计算一致率")
    score.add_argument("--review", required=True, help="已填写的盲评表 CSV")
    score.add_argument("--key", required=True, help="export 产出的 judge key JSON")
    score.add_argument("--rater", choices=["a", "b"], default="a", help="用哪位评审员与 judge 对比（默认 a）")
    score.add_argument("--dims", default=",".join(DIMENSIONS), help="参与统计的维度（逗号分隔）")
    score.add_argument("--min-kappa", type=float, default=0.0, help="任一维 κ 低于该值时退出码 1")
    score.add_argument("--json-out", default="", help="把统计结果写入 JSON")
    args = parser.parse_args(argv)

    if args.command == "export":
        report = _load_json_report(Path(args.report).expanduser())
        traces = _load_traces(Path(args.traces).expanduser())
        rows, key = export_review(
            report,
            traces,
            per_stratum=args.per_stratum,
            seed=args.seed,
            max_evidence_chars=args.max_evidence_chars,
        )
        out = Path(args.out).expanduser()
        key_out = Path(args.key_out).expanduser() if args.key_out else out.with_suffix(out.suffix + ".key.json")
        write_review_csv(out, rows)
        key_out.parent.mkdir(parents=True, exist_ok=True)
        key_out.write_text(json.dumps(key, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        counts = {name: sum(1 for r in rows if r["stratum"] == name) for name in STRATA}
        print(f"已导出 {len(rows)} 条盲评表：{out}（{counts}）\njudge key：{key_out}")
        missing = sorted({r["case_id"] for r in rows if r["case_id"] not in traces})
        if missing:
            print(f"警告：{len(missing)} 条 case 在 traces 中找不到，回答列为空：{missing[:3]}", file=sys.stderr)
        return 0

    review_rows = read_review_csv(Path(args.review).expanduser())
    key_data = json.loads(Path(args.key).expanduser().read_text(encoding="utf-8"))
    key_cases = key_data.get("cases") if isinstance(key_data, dict) else {}
    dims = tuple(d.strip() for d in str(args.dims).split(",") if d.strip())
    stats = compute_review_stats(review_rows, key_cases or {}, dims=dims, rater=args.rater)
    _print_stats(stats)
    if args.json_out:
        out = Path(args.json_out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.min_kappa > 0:
        below = [
            dim
            for dim, item in stats["dimensions"].items()
            if item["sample_count"] and item["kappa"] < args.min_kappa
        ]
        if below:
            print(f"[FAIL] κ 低于 {args.min_kappa:.3f} 的维度：{', '.join(below)}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
