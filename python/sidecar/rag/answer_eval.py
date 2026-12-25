"""回答阶段确定性检查：纯函数，不调 LLM、不依赖检索器。

对每条回答轨迹检查可客观判定的契约（引用编号、顺序、哨兵泄漏、降级诚实性等），
是回答阶段评测的第一层：零成本、零抖动，可在每次提示词/代码改动后离线回归。
语义维度（忠实度、完整性）留给后续 LLM judge 层。
"""

from __future__ import annotations

import re
from typing import cast

from sidecar.rag.eval_metrics import DEFAULT_MAX_DROP

_FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
_SOURCE_TOKEN_RE = re.compile(r"\[([ORP]?)(\d+)\]")
_SENTINEL_MARKER = "SUGGESTIONS_JSON"
_SKELETON_SOURCE_TYPES = frozenset({"survey"})
_AUXILIARY_SOURCE_TYPES = frozenset({"object", "relation"})
_MAX_PLAIN_BRACKET_NUMBER = 99

CHECK_DESCRIPTIONS = {
    "citation_out_of_range": "正文引用了不存在于最终 citations 的编号",
    "citation_gap": "最终 citations 数字编号不是从 1 起连续（1..K）",
    "citation_uncited": "最终 citations 含未被正文引用的数字来源",
    "citation_order_mismatch": "数字引用首现顺序与最终 citations 顺序不一致",
    "sentinel_leak": "展示答案泄漏了 SUGGESTIONS_JSON 哨兵",
    "skeleton_cited": "综述（讲解骨架）被当作可引用来源",
    "degraded_web_cited": "联网搜索降级后答案仍引用网页来源",
}


def strip_code_spans(text: str) -> str:
    """移除围栏代码块与行内代码，避免把代码里的 [n] 当引用。"""
    without_fences = _FENCED_CODE_RE.sub(" ", text or "")
    return _INLINE_CODE_RE.sub(" ", without_fences)


def citation_tokens(answer: str) -> list[tuple[str, str]]:
    """按出现顺序返回正文引用 token：``(key, prefix)``，key 如 ``"1"`` / ``"O1"``。"""
    tokens: list[tuple[str, str]] = []
    for match in _SOURCE_TOKEN_RE.finditer(strip_code_spans(answer)):
        prefix, digits = match.group(1), match.group(2)
        if not prefix and (int(digits) == 0 or int(digits) > _MAX_PLAIN_BRACKET_NUMBER):
            # [2024] 这类普通方括号文本不是引用编号。
            continue
        tokens.append((f"{prefix}{digits}", prefix))
    return tokens


def _is_numeric_index(value: object) -> bool:
    text = str(value if value is not None else "").strip()
    return text.isdigit() and 1 <= int(text) <= _MAX_PLAIN_BRACKET_NUMBER


def check_trace(trace: dict) -> dict:
    """对一条回答轨迹执行全部确定性检查，返回逐项违规与轻量指标。"""
    answer = str(trace.get("answer") or "")
    citations = [c for c in (trace.get("citations") or []) if isinstance(c, dict)]
    raw_degraded = trace.get("degraded")
    if not raw_degraded:
        debug = trace.get("retrieval_debug")
        raw_degraded = cast(dict, debug).get("degraded") if isinstance(debug, dict) else []
    degraded = {str(item) for item in (raw_degraded or [])}

    violations: list[dict] = []

    def _add(code: str, detail: str) -> None:
        violations.append({"code": code, "detail": detail})

    index_keys = {str(c.get("index")) for c in citations if c.get("index") is not None}
    tokens = citation_tokens(answer)
    seen_order: list[str] = []
    for key, _prefix in tokens:
        if key not in index_keys:
            _add("citation_out_of_range", f"正文引用了 [{key}]，最终 citations 中不存在")
        if key not in seen_order:
            seen_order.append(key)

    numeric_cites = [str(int(str(c.get("index")))) for c in citations if _is_numeric_index(c.get("index"))]
    if numeric_cites:
        expected = {str(i) for i in range(1, len(numeric_cites) + 1)}
        if set(numeric_cites) != expected:
            _add("citation_gap", f"数字编号为 {sorted(set(numeric_cites), key=int)}，应为 1..{len(numeric_cites)}")
        cited_numeric = [key for key in seen_order if key.isdigit()]
        for key in sorted(set(numeric_cites) - set(cited_numeric), key=int):
            _add("citation_uncited", f"最终来源 [{key}] 未被正文引用")
        cited_in_cites = [key for key in numeric_cites if key in cited_numeric]
        if cited_numeric != cited_in_cites:
            _add("citation_order_mismatch", f"正文首现顺序 {cited_numeric} 与 citations 顺序 {cited_in_cites} 不一致")

    if _SENTINEL_MARKER in answer:
        _add("sentinel_leak", "展示答案中仍包含 SUGGESTIONS_JSON")

    for cite in citations:
        source_type = str(cite.get("source_type") or "")
        if source_type in _SKELETON_SOURCE_TYPES:
            _add("skeleton_cited", f"综述来源 {cite.get('file_path') or cite.get('file_name') or '?'} 进入了引用列表")
        if source_type == "web" and "web_search" in degraded:
            _add("degraded_web_cited", "web_search 已降级但最终 citations 仍含网页来源")

    numeric_cited_count = len([key for key in seen_order if key.isdigit()])
    return {
        "trace_id": str(trace.get("trace_id") or ""),
        "question": str(trace.get("question") or ""),
        "question_shape": str(trace.get("question_shape") or ""),
        "prompt_version": str(trace.get("prompt_version") or ""),
        "passed": not violations,
        "violations": violations,
        "metrics": {
            "answer_chars": len(answer),
            "citation_count": len(citations),
            "numeric_citations_cited": numeric_cited_count,
            "auxiliary_citations": len(
                [c for c in citations if str(c.get("source_type") or "") in _AUXILIARY_SOURCE_TYPES]
            ),
        },
    }


def _group_by(rows: list[dict], field: str) -> dict:
    grouped: dict[str, dict] = {}
    for row in rows:
        key = str(row.get(field) or "")
        bucket = grouped.setdefault(key, {"count": 0, "passed": 0})
        bucket["count"] += 1
        bucket["passed"] += int(bool(row.get("passed")))
    return {
        key: {"count": value["count"], "pass_rate": round(value["passed"] / value["count"], 4)}
        for key, value in sorted(grouped.items())
    }


def evaluate_traces(traces: list[dict]) -> dict:
    """汇总一批回答轨迹的确定性检查结果。"""
    rows = [check_trace(t) for t in traces or [] if isinstance(t, dict)]
    total = len(rows)
    passed = len([r for r in rows if r["passed"]])
    failure_counts: dict[str, int] = {}
    for row in rows:
        for violation in row["violations"]:
            code = violation["code"]
            failure_counts[code] = failure_counts.get(code, 0) + 1
    avg_chars = round(sum(r["metrics"]["answer_chars"] for r in rows) / total, 1) if total else 0.0
    avg_cites = round(sum(r["metrics"]["citation_count"] for r in rows) / total, 1) if total else 0.0
    return {
        "trace_count": total,
        "passed_count": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "failure_counts": dict(sorted(failure_counts.items())),
        "avg_answer_chars": avg_chars,
        "avg_citations": avg_cites,
        "by_shape": _group_by(rows, "question_shape"),
        "by_prompt_version": _group_by(rows, "prompt_version"),
        "cases": rows,
    }


def compare_reports(current: dict, baseline: dict, *, max_drop: float = DEFAULT_MAX_DROP) -> dict:
    """与基线报告比较通过率；下降超过 ``max_drop``（绝对值）判回归。"""
    tolerance = abs(float(max_drop))
    cur = float(current.get("pass_rate") or 0.0)
    base = float(baseline.get("pass_rate") or 0.0)
    delta = round(cur - base, 4)
    regressions = []
    if delta < -tolerance:
        regressions.append({"metric": "pass_rate", "current": cur, "baseline": base, "delta": delta})
    return {
        "ok": not regressions,
        "max_drop": tolerance,
        "deltas": {"pass_rate": {"current": cur, "baseline": base, "delta": delta}},
        "regressions": regressions,
    }


def cohen_kappa(pairs: list[tuple[bool, bool]]) -> float:
    """二分类一致性的 Cohen's kappa；空样本或退化分布返回 0.0。"""
    n = len(pairs or [])
    if n == 0:
        return 0.0
    a = sum(1 for judge, human in pairs if judge and human)
    b = sum(1 for judge, human in pairs if judge and not human)
    c = sum(1 for judge, human in pairs if not judge and human)
    d = n - a - b - c
    observed = (a + d) / n
    expected = ((a + b) * (a + c) + (c + d) * (b + d)) / (n * n)
    if expected >= 1.0:
        return 1.0 if observed >= 1.0 else 0.0
    return round((observed - expected) / (1.0 - expected), 4)


def _average_ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def spearman_corr(xs: list[float], ys: list[float]) -> float:
    """Spearman 秩相关；样本不足或一侧无方差返回 0.0。"""
    n = len(xs or [])
    if n < 2 or len(ys or []) != n:
        return 0.0
    rx = _average_ranks([float(x) for x in xs])
    ry = _average_ranks([float(y) for y in ys])
    mean_x = sum(rx) / n
    mean_y = sum(ry) / n
    var_x = sum((x - mean_x) ** 2 for x in rx)
    var_y = sum((y - mean_y) ** 2 for y in ry)
    if var_x <= 0 or var_y <= 0:
        return 0.0
    cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(rx, ry, strict=True))
    return round(cov / (var_x * var_y) ** 0.5, 4)


def _human_label(record: dict) -> tuple[bool, float] | None:
    rating = record.get("rating")
    if isinstance(rating, str):
        text = rating.strip().lower()
        if text in {"up", "like", "good", "positive"}:
            return True, 5.0
        if text in {"down", "dislike", "bad", "negative"}:
            return False, 1.0
        try:
            rating = float(text)
        except ValueError:
            return None
    if isinstance(rating, bool) or not isinstance(rating, int | float):
        return None
    score = max(1.0, min(5.0, float(rating)))
    return score >= 4.0, score


def calibrate_judge(
    judge_cases: list[dict],
    feedback_records: list[dict],
    *,
    min_samples: int = 20,
    min_kappa: float = 0.6,
) -> dict:
    """用人工反馈校准 judge：对比二分类一致率（kappa）与均值分数相关性（Spearman）。

    ``feedback_records`` 按追加顺序给出，同一 trace_id 以最后一条为准。
    """
    latest: dict[str, dict] = {}
    for record in feedback_records or []:
        if isinstance(record, dict) and record.get("trace_id"):
            latest[str(record["trace_id"])] = record
    by_trace = {
        str(row.get("trace_id")): row
        for row in judge_cases or []
        if isinstance(row, dict) and row.get("trace_id") and not row.get("error") and row.get("scores")
    }
    pairs: list[tuple[bool, bool]] = []
    judge_scores: list[float] = []
    human_scores: list[float] = []
    for trace_id, record in latest.items():
        row = by_trace.get(trace_id)
        if row is None:
            continue
        label = _human_label(record)
        if label is None:
            continue
        human_passed, human_score = label
        pairs.append((bool(row.get("passed")), human_passed))
        avg = sum(float(row["scores"].get(dim, 0)) for dim in row["scores"]) / max(1, len(row["scores"]))
        judge_scores.append(avg)
        human_scores.append(human_score)
    agreement = round(sum(1 for j, h in pairs if j == h) / len(pairs), 4) if pairs else 0.0
    kappa = cohen_kappa(pairs)
    spearman = spearman_corr(judge_scores, human_scores)
    meets_samples = len(pairs) >= min_samples
    meets_kappa = kappa >= min_kappa
    return {
        "sample_count": len(pairs),
        "agreement": agreement,
        "kappa": kappa,
        "spearman": spearman,
        "min_samples": min_samples,
        "min_kappa": min_kappa,
        "meets_min_samples": meets_samples,
        "meets_kappa": meets_kappa,
        "ok": meets_samples and meets_kappa,
    }


def check_answer_gates(
    report: dict,
    *,
    baseline: dict | None = None,
    max_drop: float = DEFAULT_MAX_DROP,
    min_pass_rate: float = 0.0,
) -> dict:
    """通过率阈值 + 可选基线对比，返回是否放行及失败原因。"""
    failures: list[str] = []
    pass_rate = float(report.get("pass_rate") or 0.0)
    if pass_rate < float(min_pass_rate):
        failures.append(f"pass_rate={pass_rate:.3f} 低于阈值 {float(min_pass_rate):.3f}")
    comparison = None
    if baseline is not None:
        comparison = compare_reports(report, baseline, max_drop=max_drop)
        for item in comparison["regressions"]:
            failures.append(
                f"pass_rate 回归：{item['baseline']:.3f} → {item['current']:.3f}"
                f"（允许下降 {comparison['max_drop']:.3f}）"
            )
    return {"ok": not failures, "failures": failures, "comparison": comparison}
