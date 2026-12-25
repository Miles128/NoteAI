"""回答阶段离线自动修复提案闭环。

流程：收集失败样本（确定性检查失败轨迹 ∪ 人工负反馈）→ 归因过滤（只保留回答阶段
可修的问题）→ 按失败模式聚类（要求 ≥N 条不同 trace 印证，防单题过拟合）→ 调 LLM
生成结构化候选补丁 → 落盘为 ``proposed`` 提案，由人工审批（approved/rejected…）。

本模块**不会自动改写** prompts/yaml 或代码：只产出提案与回归清单，应用后需重新跑
``scripts/answer_eval.py``（确定性检查 + judge 回归）验证。
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from sidecar.rag.answer_eval import check_trace
from sidecar.rag.answer_feedback import (
    ATTR_ANSWER,
    FEEDBACK_TAGS,
    feedback_path,
    iter_feedback,
    latest_by_trace,
)
from sidecar.rag.answer_trace import iter_traces, trace_path
from utils.atomic_write import atomic_write_text

TRACE_DIR = Path(".noteai") / "answer_eval"
PROPOSALS_FILENAME = "repair_proposals.jsonl"
MIN_CLUSTER_SUPPORT = 2
PROPOSAL_STATUSES = ("proposed", "approved", "rejected", "applied", "dismissed")
MAX_ANSWER_PREVIEW = 500

_LOCK = threading.Lock()


def proposals_path(workspace: str | Path) -> Path:
    return Path(workspace) / TRACE_DIR / PROPOSALS_FILENAME


def _is_negative_feedback(record: dict) -> bool:
    rating = record.get("rating")
    if isinstance(rating, str):
        return rating == "down"
    if isinstance(rating, int | float) and not isinstance(rating, bool):
        return float(rating) <= 2
    return False


def _evidence_entry(trace: dict, violations: list[dict] | None = None, feedback: dict | None = None) -> dict:
    entry: dict = {
        "trace_id": str(trace.get("trace_id") or ""),
        "question": str(trace.get("question") or ""),
        "question_shape": str(trace.get("question_shape") or ""),
        "answer_preview": str(trace.get("answer") or "")[:MAX_ANSWER_PREVIEW],
        "violations": violations or [],
    }
    if feedback:
        entry["feedback"] = {
            "rating": feedback.get("rating"),
            "tags": feedback.get("tags") or [],
            "suggestion": str(feedback.get("suggestion") or "")[:500],
        }
    return entry


def collect_failure_clusters(
    workspace: str | Path,
    *,
    min_support: int = MIN_CLUSTER_SUPPORT,
    max_evidence: int = 5,
) -> list[dict]:
    """归因并聚类失败样本；返回按样本数降序的失败模式簇。"""
    traces = iter_traces(trace_path(workspace))
    by_trace = {str(t.get("trace_id") or ""): t for t in traces if t.get("trace_id")}
    feedback_latest = latest_by_trace(iter_feedback(feedback_path(workspace)))

    buckets: dict[str, dict] = {}

    def _bucket(mode: str, attribution: str, repairable: bool) -> dict:
        return buckets.setdefault(
            mode,
            {
                "failure_mode": mode,
                "attribution": attribution,
                "repairable_by_answer_stage": repairable,
                "trace_ids": [],
                "evidence": [],
            },
        )

    for trace_id, trace in by_trace.items():
        row = check_trace(trace)
        for violation in row["violations"]:
            code = violation["code"]
            bucket = _bucket(f"deterministic:{code}", ATTR_ANSWER, True)
            if trace_id not in bucket["trace_ids"]:
                bucket["trace_ids"].append(trace_id)
                if len(bucket["evidence"]) < max_evidence:
                    bucket["evidence"].append(
                        _evidence_entry(trace, violations=row["violations"], feedback=feedback_latest.get(trace_id))
                    )

    for trace_id, feedback in feedback_latest.items():
        if not _is_negative_feedback(feedback):
            continue
        attribution = str(feedback.get("attribution") or "")
        repairable = attribution == ATTR_ANSWER
        tags = [tag for tag in (feedback.get("tags") or []) if tag in FEEDBACK_TAGS] or ["free_text"]
        for tag in tags:
            bucket = _bucket(f"feedback:{tag}", attribution or ATTR_ANSWER, repairable)
            if trace_id not in bucket["trace_ids"]:
                bucket["trace_ids"].append(trace_id)
                trace = by_trace.get(trace_id, {"trace_id": trace_id})
                if len(bucket["evidence"]) < max_evidence:
                    bucket["evidence"].append(_evidence_entry(trace, feedback=feedback))

    clusters: list[dict] = []
    for bucket in buckets.values():
        count = len(bucket["trace_ids"])
        if count < max(1, int(min_support)):
            continue
        clusters.append(
            {
                "failure_mode": bucket["failure_mode"],
                "attribution": bucket["attribution"],
                "repairable_by_answer_stage": bucket["repairable_by_answer_stage"],
                "count": count,
                "trace_ids": bucket["trace_ids"][:50],
                "evidence": bucket["evidence"],
            }
        )
    clusters.sort(key=lambda c: (-c["count"], c["failure_mode"]))
    return clusters


def build_repair_prompt(cluster: dict) -> str:
    from prompts import ANSWER_REPAIR_PROPOSAL_PROMPT

    evidence_text = json.dumps(
        {
            "count": cluster.get("count"),
            "attribution": cluster.get("attribution"),
            "samples": cluster.get("evidence") or [],
        },
        ensure_ascii=False,
        indent=2,
    )
    return ANSWER_REPAIR_PROPOSAL_PROMPT.format(
        failure_mode=str(cluster.get("failure_mode") or ""),
        evidence=evidence_text[:8000],
    )


def _extract_json(text: str) -> dict:
    from sidecar.rag.answer_judge import JudgeError, _extract_json_object

    try:
        return _extract_json_object(text)
    except JudgeError:
        return {}


def parse_proposal(text: str, cluster: dict) -> dict | None:
    """解析 LLM 返回的修复提案 JSON；字段缺失时用簇信息兜底。"""
    raw = _extract_json(text)
    if not raw:
        return None
    patch_target = str(raw.get("patch_target") or "").strip()
    proposed_change = str(raw.get("proposed_change") or "").strip()
    if not patch_target or not proposed_change:
        return None
    checks = raw.get("regression_checks")
    if not isinstance(checks, list):
        checks = []
    return {
        "failure_mode": str(raw.get("failure_mode") or cluster.get("failure_mode") or ""),
        "attribution": str(raw.get("attribution") or cluster.get("attribution") or ATTR_ANSWER),
        "patch_target": patch_target[:200],
        "proposed_change": proposed_change[:4000],
        "rationale": str(raw.get("rationale") or "")[:2000],
        "regression_checks": [str(item)[:200] for item in checks][:10],
    }


def _default_call(prompt: str) -> str:
    from utils.llm_utils import call_llm_raw

    return call_llm_raw(prompt, temperature=0.2)


def _append_proposal(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def propose_for_cluster(
    workspace: str | Path,
    cluster: dict,
    *,
    call_fn: Callable[[str], str] | None = None,
    dry_run: bool = False,
) -> dict:
    """为单个失败簇生成提案并落盘（dry_run 只返回提示词，不调 LLM）。"""
    prompt = build_repair_prompt(cluster)
    if dry_run:
        return {"success": True, "dry_run": True, "prompt": prompt, "cluster": cluster}
    try:
        output = call_fn(prompt) if call_fn is not None else _default_call(prompt)
    except Exception as e:
        return {"success": False, "message": f"生成提案失败：{e}"}
    parsed = parse_proposal(output, cluster)
    if parsed is None:
        return {"success": False, "message": "LLM 返回的提案无法解析"}
    record = {
        "proposal_id": uuid.uuid4().hex[:12],
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "status": "proposed",
        "failure_mode": parsed["failure_mode"],
        "attribution": parsed["attribution"],
        "repairable_by_answer_stage": bool(cluster.get("repairable_by_answer_stage")),
        "evidence_trace_ids": list(cluster.get("trace_ids") or [])[:20],
        "count": int(cluster.get("count") or 0),
        "patch_target": parsed["patch_target"],
        "proposed_change": parsed["proposed_change"],
        "rationale": parsed["rationale"],
        "regression_checks": parsed["regression_checks"],
        "decision_note": "",
        "decided_at": "",
    }
    path = proposals_path(workspace)
    with _LOCK:
        _append_proposal(path, record)
    return {"success": True, "proposal": record}


def run_repair_proposals(
    workspace: str | Path,
    *,
    min_support: int = MIN_CLUSTER_SUPPORT,
    max_clusters: int = 5,
    call_fn: Callable[[str], str] | None = None,
    dry_run: bool = False,
    include_non_answer_stage: bool = False,
) -> dict:
    """收集失败簇并为可修的簇生成提案；只处理回答阶段可修项（可显式放开）。"""
    clusters = collect_failure_clusters(workspace, min_support=min_support)
    candidates = [c for c in clusters if include_non_answer_stage or c.get("repairable_by_answer_stage")][
        : max(1, int(max_clusters))
    ]
    proposals: list[dict] = []
    errors: list[str] = []
    for cluster in candidates:
        result = propose_for_cluster(workspace, cluster, call_fn=call_fn, dry_run=dry_run)
        if result.get("success") and result.get("proposal"):
            proposals.append(result["proposal"])
        elif not result.get("success"):
            errors.append(f"{cluster['failure_mode']}: {result.get('message')}")
    return {
        "cluster_count": len(clusters),
        "clusters": clusters,
        "candidate_count": len(candidates),
        "proposals": proposals,
        "errors": errors,
    }


def list_proposals(workspace: str | Path) -> list[dict]:
    records: list[dict] = []
    path = proposals_path(workspace)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return records
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(item, dict):
            records.append(item)
    return records


def update_proposal_status(workspace: str | Path, proposal_id: str, status: str, note: str = "") -> dict:
    """人工审批提案状态（原子重写 JSONL）。"""
    if status not in PROPOSAL_STATUSES:
        return {"success": False, "message": f"status 必须是 {', '.join(PROPOSAL_STATUSES)}"}
    path = proposals_path(workspace)
    with _LOCK:
        records = list_proposals(workspace)
        found = None
        for record in records:
            if str(record.get("proposal_id") or "") == str(proposal_id):
                record["status"] = status
                record["decision_note"] = str(note or "")[:500]
                record["decided_at"] = datetime.now(UTC).isoformat(timespec="seconds")
                found = record
                break
        if found is None:
            return {"success": False, "message": "提案不存在"}
        content = "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n"
        atomic_write_text(path, content, mkdir_parents=True)
    return {"success": True, "proposal": found}
