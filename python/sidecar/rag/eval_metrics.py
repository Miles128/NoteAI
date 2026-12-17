"""RAG 检索评测指标：纯函数实现，不依赖检索器与第三方库。

指标口径（检索粒度均为「文件」）：
- recall@k：期望文件被 top-k 命中的比例；
- MRR：第一个期望文件排名的倒数；
- citation_hit：答案实际引用的来源中是否命中期望文件。

仅用于离线评测与回归对比，不进入线上对话链路。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import cast


def normalize_path(path) -> str:
    """统一工作区相对路径写法，便于跨平台比较。"""
    p = str(path or "").strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p.strip("/")


def _expected_set(expected: Iterable) -> set[str]:
    return {normalize_path(p) for p in expected or [] if normalize_path(p)}


def ranked_paths(results: list[dict], *, unique: bool = True) -> list[str]:
    """把检索结果转成按排名去重（默认）的文件路径列表。"""
    paths: list[str] = []
    seen: set[str] = set()
    for row in results or []:
        if not isinstance(row, dict):
            continue
        path = normalize_path(row.get("file_path"))
        if not path:
            continue
        if unique and path in seen:
            continue
        seen.add(path)
        paths.append(path)
    return paths


def recall_at_k(ranked: list[str], expected: Iterable, k: int) -> float:
    """top-k 覆盖了多少比例的期望文件。"""
    wanted = _expected_set(expected)
    if not wanted or k <= 0:
        return 0.0
    hits = wanted & set(ranked[:k])
    return len(hits) / len(wanted)


def first_relevant_rank(ranked: list[str], expected: Iterable) -> int | None:
    """第一个期望文件的 1-based 排名；未命中返回 None。"""
    wanted = _expected_set(expected)
    if not wanted:
        return None
    for index, path in enumerate(ranked, 1):
        if path in wanted:
            return index
    return None


def reciprocal_rank(ranked: list[str], expected: Iterable) -> float:
    rank = first_relevant_rank(ranked, expected)
    return 1.0 / rank if rank else 0.0


def citation_hit(cited_paths: Iterable, expected: Iterable) -> bool:
    """答案引用来源是否命中任一期望文件。"""
    wanted = _expected_set(expected)
    if not wanted:
        return False
    return bool(wanted & _expected_set(cited_paths))


def evaluate_cases(
    cases: list[dict],
    retrieve_fn: Callable[[str], object],
    *,
    k: int = 5,
) -> dict:
    """逐题执行检索并汇总指标。

    ``retrieve_fn`` 接收问题文本，返回检索结果列表，或
    ``{"results": [...]}`` 形式的结果字典。
    """
    rows: list[dict] = []
    for case in cases or []:
        question = str(case.get("question") or "").strip()
        expected = case.get("expected_paths") or []
        if not question:
            continue
        raw = retrieve_fn(question)
        results = cast(list, raw.get("results") if isinstance(raw, dict) else raw) or []
        ranked = ranked_paths(results)
        rank = first_relevant_rank(ranked, expected)
        rows.append(
            {
                "question": question,
                "expected_paths": list(expected),
                "ranked_paths": ranked[: max(k, 5)],
                "recall_at_k": round(recall_at_k(ranked, expected, k), 4),
                "first_relevant_rank": rank,
                "reciprocal_rank": round(reciprocal_rank(ranked, expected), 4),
                "hit": rank is not None,
            }
        )

    total = len(rows)
    return {
        "k": k,
        "case_count": total,
        "recall_at_k": round(sum(r["recall_at_k"] for r in rows) / total, 4) if total else 0.0,
        "mrr": round(sum(r["reciprocal_rank"] for r in rows) / total, 4) if total else 0.0,
        "hit_rate": round(sum(1 for r in rows if r["hit"]) / total, 4) if total else 0.0,
        "cases": rows,
    }


REPORT_METRICS = ("recall_at_k", "mrr", "hit_rate")
DEFAULT_MAX_DROP = 0.05


def compare_reports(current: dict, baseline: dict, *, max_drop: float = DEFAULT_MAX_DROP) -> dict:
    """对比两次评测报告，找出指标回归与逐题退化。

    聚合指标低于基线超过 ``max_drop``（绝对值）即判为回归；逐题层面，
    基线命中而当前未命中的问题单独列出，便于定位是"检索变差"还是"fixture 过期"。
    """
    tolerance = abs(float(max_drop))
    deltas: dict[str, dict[str, float]] = {}
    regressions: list[dict] = []
    for metric in REPORT_METRICS:
        cur = float(current.get(metric) or 0.0)
        base = float(baseline.get(metric) or 0.0)
        delta = round(cur - base, 4)
        deltas[metric] = {"current": cur, "baseline": base, "delta": delta}
        if delta < -tolerance:
            regressions.append({"metric": metric, "current": cur, "baseline": base, "delta": delta})

    def _hits(report: dict) -> dict[str, bool]:
        return {
            str(row.get("question")): bool(row.get("hit"))
            for row in report.get("cases") or []
            if isinstance(row, dict) and row.get("question")
        }

    base_hits = _hits(baseline)
    cur_hits = _hits(current)
    lost_cases = sorted(q for q, hit in base_hits.items() if hit and not cur_hits.get(q, False))

    return {
        "ok": not regressions,
        "max_drop": tolerance,
        "deltas": deltas,
        "regressions": regressions,
        "lost_cases": lost_cases,
    }


def check_gates(
    report: dict,
    *,
    baseline: dict | None = None,
    max_drop: float = DEFAULT_MAX_DROP,
    min_recall: float = 0.0,
    min_mrr: float = 0.0,
    min_hit_rate: float = 0.0,
) -> dict:
    """把评测报告与绝对阈值、可选基线对比，返回是否放行及失败原因。"""
    failures: list[str] = []
    thresholds = (
        ("recall_at_k", min_recall),
        ("mrr", min_mrr),
        ("hit_rate", min_hit_rate),
    )
    for metric, threshold in thresholds:
        value = float(report.get(metric) or 0.0)
        if value < float(threshold):
            failures.append(f"{metric}={value:.3f} 低于阈值 {float(threshold):.3f}")

    comparison = None
    if baseline is not None:
        comparison = compare_reports(report, baseline, max_drop=max_drop)
        for item in comparison["regressions"]:
            failures.append(
                f"{item['metric']} 回归：{item['baseline']:.3f} → {item['current']:.3f}"
                f"（允许下降 {comparison['max_drop']:.3f}）"
            )
        for question in comparison["lost_cases"]:
            failures.append(f"从命中变为未命中：{question}")

    return {"ok": not failures, "failures": failures, "comparison": comparison}

