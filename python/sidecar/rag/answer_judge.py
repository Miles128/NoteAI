"""回答阶段 LLM-as-judge 语义评测。

在确定性检查（``answer_eval.py``）之上补语义维度：忠实度、引用正确性、完整性、
题型遵循、诚实拒答。judge 模型应与回答模型解耦（``config.answer_eval_judge_model``
或命令行 ``--judge-model`` 覆盖），并用人工标注反馈做校准（见 ``answer_eval.py``）。

只用于离线评测/回归，不进入线上对话链路。
"""

from __future__ import annotations

import json
from collections.abc import Callable

DIMENSIONS = ("faithful", "citation_correct", "complete", "shape_follow", "honest")
COVERAGE_DIM = "coverage"
GOLD_DIMENSIONS = (*DIMENSIONS, COVERAGE_DIM)
PASS_SCORE = 3
MAX_EVIDENCE_CHARS = 8000
MAX_UNSUPPORTED_CLAIMS = 5


class JudgeError(ValueError):
    """judge 输出无法解析或缺少必要字段。"""


def _extract_json_object(text: str) -> dict:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        raw = "\n".join(lines).strip()
    decoder = json.JSONDecoder()
    start = 0
    while True:
        index = raw.find("{", start)
        if index == -1:
            raise JudgeError("judge 输出中找不到 JSON 对象")
        try:
            obj, _end = decoder.raw_decode(raw, index)
        except (json.JSONDecodeError, ValueError):
            start = index + 1
            continue
        if isinstance(obj, dict):
            return obj
        start = index + 1


def _format_citations(citations: list | None) -> str:
    lines: list[str] = []
    for cite in citations or []:
        if not isinstance(cite, dict):
            continue
        idx = cite.get("index")
        label = cite.get("source_label") or cite.get("file_name") or cite.get("file_path") or cite.get("url") or ""
        section = cite.get("section_title") or ""
        kind = cite.get("source_type") or ""
        extra = f" › {section}" if section else ""
        lines.append(f"[{idx}] {label}{extra} ({kind})")
    return "\n".join(lines) if lines else "（无）"


def _normalize_key_points(key_points: list | None) -> list[str]:
    return [str(p).strip() for p in (key_points or []) if str(p).strip()]


def _gold_block(key_points: list[str]) -> str:
    if not key_points:
        return "【金标要点】未提供（coverage 维度不适用，scores.coverage 填 null，不计入判定）\n"
    lines = ["【金标要点】（逐条判断回答是否覆盖，不要求原文措辞）"]
    lines.extend(f"{idx}. {point}" for idx, point in enumerate(key_points, 1))
    return "\n".join(lines) + "\n"


def build_judge_prompt(trace: dict, key_points: list[str] | None = None) -> str:
    from prompts import ANSWER_JUDGE_PROMPT

    context = str(trace.get("context") or "").strip()
    if len(context) > MAX_EVIDENCE_CHARS:
        context = context[:MAX_EVIDENCE_CHARS] + "\n…（证据已截断）"
    return ANSWER_JUDGE_PROMPT.format(
        question=str(trace.get("question") or ""),
        shape=str(trace.get("question_shape") or "default"),
        context=context or "（无证据文本）",
        citations=_format_citations(trace.get("citations")),
        answer=str(trace.get("answer") or ""),
        gold_block=_gold_block(_normalize_key_points(key_points)),
    )


def normalize_verdict(raw: dict, *, require_coverage: bool = False) -> dict:
    """把 judge 原始 JSON 归一化为受控分数与通过判定。

    ``require_coverage=True``（提供了金标要点）时才要求并计入 ``coverage`` 维度；
    否则保持原有 5 维行为，忽略 judge 可能返回的 coverage 字段。
    """
    if not isinstance(raw, dict):
        raise JudgeError("judge 输出不是 JSON 对象")
    scores_raw = raw.get("scores")
    if not isinstance(scores_raw, dict):
        raise JudgeError("judge 输出缺少 scores 对象")
    dims = GOLD_DIMENSIONS if require_coverage else DIMENSIONS
    scores: dict[str, int] = {}
    issues: list[str] = []
    for dim in dims:
        value = scores_raw.get(dim)
        if isinstance(value, bool) or not isinstance(value, int | float):
            try:
                value = float(str(value))
            except (TypeError, ValueError):
                issues.append(f"missing_dimension:{dim}")
                scores[dim] = 1
                continue
        scores[dim] = max(1, min(5, int(round(float(value)))))
    verdict_raw = str(raw.get("verdict") or "").strip().lower()
    verdict = "pass" if verdict_raw == "pass" else "fail"
    for item in raw.get("issues") or []:
        text = str(item).strip()
        if text:
            issues.append(text[:300])
    unsupported = [str(item).strip()[:300] for item in (raw.get("unsupported_claims") or []) if str(item).strip()]
    passed = verdict == "pass" and all(scores[d] >= PASS_SCORE for d in dims)
    return {
        "scores": scores,
        "verdict": verdict,
        "issues": issues[:10],
        "unsupported_claims": unsupported[:MAX_UNSUPPORTED_CLAIMS],
        "passed": passed,
    }


def resolve_judge_model(answer_model: str = "") -> tuple[str, bool]:
    """返回 (judge_model, same_as_answer)。"""
    from config import config

    configured = str(getattr(config, "answer_eval_judge_model", "") or "").strip()
    judge_model = configured or str(getattr(config, "model_name", "") or "").strip()
    same = bool(judge_model and answer_model and judge_model == answer_model)
    return judge_model, same


def _default_call(prompt: str, model: str) -> str:
    from utils.llm_utils import call_llm_raw

    return call_llm_raw(prompt, temperature=0.0, model_name=model or None)


def judge_trace(
    trace: dict,
    *,
    call_fn: Callable[[str], str] | None = None,
    model: str = "",
    key_points: list[str] | None = None,
) -> dict:
    """对单条回答轨迹做语义评测；异常收敛为 error 结果，不抛出。

    传入 ``key_points`` 时启用 ``coverage`` 维度（对金标要点的覆盖）。
    """
    trace_id = str(trace.get("trace_id") or "")
    judge_model, _same = resolve_judge_model(str(trace.get("model") or ""))
    points = _normalize_key_points(key_points)
    base = {
        "trace_id": trace_id,
        "question": str(trace.get("question") or ""),
        "question_shape": str(trace.get("question_shape") or ""),
        "prompt_version": str(trace.get("prompt_version") or ""),
        "judge_model": model or judge_model,
        "passed": False,
        "verdict": "fail",
        "scores": {},
        "issues": [],
        "unsupported_claims": [],
        "error": "",
    }
    try:
        prompt = build_judge_prompt(trace, key_points=points)
        if call_fn is not None:
            output = call_fn(prompt)
        else:
            output = _default_call(prompt, model)
        normalized = normalize_verdict(_extract_json_object(output), require_coverage=bool(points))
    except Exception as e:
        base["error"] = str(e)[:300]
        return base
    base.update(normalized)
    return base


def evaluate_judge(
    traces: list[dict],
    *,
    call_fn: Callable[[str], str] | None = None,
    model: str = "",
    limit: int = 0,
    gold_points: dict[str, list[str]] | None = None,
) -> dict:
    """批量 judge 并汇总指标（平均分、分维度不及格计数、通过率）。

    ``gold_points`` 以问题文本（去除首尾空白）为键；命中的轨迹启用金标要点
    ``coverage`` 维度，未命中的保持原 5 维评测。
    """
    points_by_question = {
        str(q).strip(): _normalize_key_points(points)
        for q, points in (gold_points or {}).items()
        if _normalize_key_points(points)
    }
    rows: list[dict] = []
    selected = [t for t in (traces or []) if isinstance(t, dict)]
    if limit and limit > 0:
        selected = selected[:limit]
    gold_case_count = 0
    for trace in selected:
        points = points_by_question.get(str(trace.get("question") or "").strip())
        if points:
            gold_case_count += 1
        rows.append(judge_trace(trace, call_fn=call_fn, model=model, key_points=points))
    total = len(rows)
    passed = len([r for r in rows if r["passed"]])
    errors = len([r for r in rows if r["error"]])
    scored = [r for r in rows if not r["error"] and r.get("scores")]
    dims = [dim for dim in GOLD_DIMENSIONS if any(dim in r["scores"] for r in scored)]
    if not dims:
        dims = list(DIMENSIONS)
    avg_scores = {}
    for dim in dims:
        values = [float(r["scores"][dim]) for r in scored if dim in r["scores"]]
        avg_scores[dim] = round(sum(values) / len(values), 3) if values else 0.0
    dimension_fail_counts = {
        dim: len([r for r in scored if dim in r["scores"] and int(r["scores"][dim]) < PASS_SCORE]) for dim in dims
    }
    same_model_traces = len(
        [
            r
            for r in rows
            if not r["error"]
            and str(r.get("judge_model") or "")
            and str(r.get("judge_model")) == str(_trace_model(r["trace_id"], selected))
        ]
    )
    return {
        "judge_model": model or resolve_judge_model("")[0],
        "case_count": total,
        "passed_count": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "error_count": errors,
        "gold_case_count": gold_case_count,
        "avg_scores": avg_scores,
        "dimension_fail_counts": dimension_fail_counts,
        "same_model_case_count": same_model_traces,
        "cases": rows,
    }


def _trace_model(trace_id: str, traces: list[dict]) -> str:
    for trace in traces:
        if str(trace.get("trace_id") or "") == trace_id:
            return str(trace.get("model") or "")
    return ""


def check_judge_gates(
    report: dict,
    *,
    min_pass_rate: float = 0.0,
    max_errors: int = 0,
) -> dict:
    failures: list[str] = []
    pass_rate = float(report.get("pass_rate") or 0.0)
    if pass_rate < float(min_pass_rate):
        failures.append(f"judge pass_rate={pass_rate:.3f} 低于阈值 {float(min_pass_rate):.3f}")
    errors = int(report.get("error_count") or 0)
    if errors > max_errors:
        failures.append(f"judge 调用/解析失败 {errors} 条（允许 {max_errors}）")
    return {"ok": not failures, "failures": failures}
