"""回答阶段在线局部修复（critic pass），默认关闭、由设置开关授权。

仅在确定性检查发现契约违规（引用越界/顺序错/哨兵泄漏/综述被引用/降级仍引网页）时触发：
让 LLM 对最终答案做最小局部重写，返回后再次跑同一套确定性检查，通过且未引入新引用
编号才采用；超时、低置信、解析失败或无法改善时一律放行原答案。
"""

from __future__ import annotations

from collections.abc import Callable

from sidecar.rag.answer_eval import check_trace, citation_tokens

DEFAULT_CONFIDENCE = 0.6
DEFAULT_TIMEOUT_SECONDS = 6.0
MAX_CRITIC_CONTEXT_CHARS = 6000


def build_critic_prompt(
    question: str,
    answer: str,
    citations: list | None,
    violations: list[dict],
    context: str = "",
) -> str:
    from prompts import ANSWER_CRITIC_PROMPT

    evidence = str(context or "").strip()
    if len(evidence) > MAX_CRITIC_CONTEXT_CHARS:
        evidence = evidence[:MAX_CRITIC_CONTEXT_CHARS] + "\n…（证据已截断）"
    citation_lines = []
    for cite in citations or []:
        if not isinstance(cite, dict):
            continue
        label = cite.get("source_label") or cite.get("file_name") or cite.get("file_path") or cite.get("url") or ""
        citation_lines.append(f"[{cite.get('index')}] {label}")
    violation_lines = [f"- {v.get('code')}: {v.get('detail')}" for v in violations or []]
    return ANSWER_CRITIC_PROMPT.format(
        question=str(question or ""),
        context=evidence or "（无证据文本）",
        citations="\n".join(citation_lines) or "（无）",
        violations="\n".join(violation_lines) or "（无）",
        answer=str(answer or ""),
    )


def _extract_json(text: str) -> dict | None:
    from sidecar.rag.answer_judge import _extract_json_object

    try:
        return _extract_json_object(text)
    except Exception:
        return None


def _call_with_timeout(fn: Callable[[str], str], prompt: str, timeout: float | None) -> str:
    if not timeout or timeout <= 0:
        return fn(prompt)
    from concurrent.futures import ThreadPoolExecutor
    from concurrent.futures import TimeoutError as FutureTimeout

    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="answer-critic")
    try:
        future = executor.submit(fn, prompt)
        try:
            return future.result(timeout=timeout)
        except FutureTimeout:
            future.cancel()
            raise TimeoutError("critic timeout") from None
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def _default_call(prompt: str) -> str:
    from utils.llm_utils import call_llm_raw

    return call_llm_raw(prompt, temperature=0.1)


def _trace(answer: str, citations: list | None, degraded: list[str] | None) -> dict:
    return {"answer": answer, "citations": citations or [], "degraded": degraded or []}


def critic_repair(
    question: str,
    answer: str,
    citations: list | None,
    *,
    context: str = "",
    degraded: list[str] | None = None,
    call_fn: Callable[[str], str] | None = None,
    timeout: float | None = DEFAULT_TIMEOUT_SECONDS,
    min_confidence: float = DEFAULT_CONFIDENCE,
) -> dict:
    """检查并（必要时）局部重写答案；返回 ``{"applied", "answer", "reason", ...}``。"""
    original = str(answer or "")
    before = check_trace(_trace(original, citations, degraded))
    if before["passed"]:
        return {"applied": False, "reason": "clean", "answer": original, "violations_before": []}
    before_violations = before["violations"]
    allowed_keys = {str(c.get("index")) for c in citations or [] if isinstance(c, dict) and c.get("index") is not None}
    prompt = build_critic_prompt(question, original, citations, before_violations, context=context)
    try:
        output = _call_with_timeout(call_fn or _default_call, prompt, timeout)
    except TimeoutError:
        return {"applied": False, "reason": "timeout", "answer": original, "violations_before": before_violations}
    except Exception as e:
        return {
            "applied": False,
            "reason": f"error:{str(e)[:120]}",
            "answer": original,
            "violations_before": before_violations,
        }
    parsed = _extract_json(output)
    if not parsed or not parsed.get("changed"):
        return {"applied": False, "reason": "no_change", "answer": original, "violations_before": before_violations}
    rewritten = str(parsed.get("rewritten_answer") or "").strip()
    try:
        confidence = float(parsed.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    if not rewritten or confidence < min_confidence:
        return {
            "applied": False,
            "reason": "low_confidence",
            "answer": original,
            "violations_before": before_violations,
        }
    # 不允许引入新的引用编号（只允许删改或保留原有合法编号）。
    for key, _prefix in citation_tokens(rewritten):
        if key not in allowed_keys:
            return {
                "applied": False,
                "reason": "new_citation",
                "answer": original,
                "violations_before": before_violations,
            }
    after = check_trace(_trace(rewritten, citations, degraded))
    before_codes = {v["code"] for v in before_violations}
    after_codes = {v["code"] for v in after["violations"]}
    if after_codes - before_codes:
        # 修好了旧问题但引入了新类型违规，同样不采用。
        return {
            "applied": False,
            "reason": "regressed",
            "answer": original,
            "violations_before": before_violations,
        }
    if len(after["violations"]) >= len(before_violations):
        return {
            "applied": False,
            "reason": "not_improved",
            "answer": original,
            "violations_before": before_violations,
        }
    return {
        "applied": True,
        "reason": "fixed",
        "answer": rewritten,
        "confidence": confidence,
        "violations_before": before_violations,
        "violations_after": after["violations"],
    }
