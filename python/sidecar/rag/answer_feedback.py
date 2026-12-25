"""回答阶段人工打分与建议存储（本地 JSONL）。

位置：``<工作区>/.noteai/answer_eval/feedback.jsonl``，记录与回答轨迹
``trace_id`` 绑定，支持：

- 评分：1-5 星或 up/down；
- 标签：结构化问题类型（见 ``FEEDBACK_TAGS``）；
- 建议：自由文本；
- 归因：按标签/关键词确定性映射到 ``answer_stage`` / ``retrieval_stage`` /
  ``data_gap`` / ``model_limit``，只有回答阶段问题进入自动修复提案池。
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

TRACE_DIR = Path(".noteai") / "answer_eval"
FEEDBACK_FILENAME = "feedback.jsonl"
MAX_FEEDBACK_BYTES = 2 * 1024 * 1024
MAX_SUGGESTION_CHARS = 1000
DEFAULT_LIST_LIMIT = 200

ATTR_ANSWER = "answer_stage"
ATTR_RETRIEVAL = "retrieval_stage"
ATTR_DATA = "data_gap"
ATTR_MODEL = "model_limit"
ATTRIBUTIONS = (ATTR_ANSWER, ATTR_RETRIEVAL, ATTR_DATA, ATTR_MODEL)

# tag -> (中文标签名, 归因)
FEEDBACK_TAGS: dict[str, tuple[str, str]] = {
    "fabricated": ("编造/无依据", ATTR_ANSWER),
    "citation_misplaced": ("引用错位", ATTR_ANSWER),
    "missing_citation": ("漏引", ATTR_ANSWER),
    "format_error": ("格式错误", ATTR_ANSWER),
    "too_verbose": ("太啰嗦", ATTR_ANSWER),
    "no_refusal": ("没素材硬答", ATTR_ANSWER),
    "shape_off": ("题型不符", ATTR_ANSWER),
    "wrong_source": ("召回来源不对", ATTR_RETRIEVAL),
    "missing_evidence": ("没给到原文", ATTR_RETRIEVAL),
    "data_gap": ("知识库缺少资料", ATTR_DATA),
    "model_limit": ("模型能力不足", ATTR_MODEL),
}

_KEYWORDS: dict[str, tuple[str, ...]] = {
    ATTR_RETRIEVAL: ("没检索", "没搜到", "召回", "漏了笔记", "没找到原文", "来源不对", "检索不到"),
    ATTR_DATA: ("知识库没有", "没有这篇", "没有相关笔记", "资料缺", "没记录"),
    ATTR_MODEL: ("模型不行", "模型能力", "换个模型"),
}

_WRITE_LOCK = threading.Lock()


def feedback_path(workspace: str | Path) -> Path:
    return Path(workspace) / TRACE_DIR / FEEDBACK_FILENAME


def _normalize_rating(raw: object) -> int | str | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int | float):
        value = int(round(float(raw)))
        return value if 1 <= value <= 5 else None
    if isinstance(raw, str):
        text = raw.strip().lower()
        if text in {"up", "down"}:
            return text
        try:
            value = int(float(text))
        except ValueError:
            return None
        return value if 1 <= value <= 5 else None
    return None


def _normalize_tags(raw: object) -> list[str]:
    if raw is None:
        return []
    items = raw if isinstance(raw, list) else [raw]
    tags: list[str] = []
    for item in items:
        text = str(item or "").strip()
        if text and text not in tags:
            tags.append(text)
    return tags


def derive_attribution(tags: list[str], suggestion: str = "") -> tuple[str, list[str]]:
    """返回 (主归因, 全部命中归因)。标签优先，无标签时按建议关键词兜底。"""
    attributions: list[str] = []
    for tag in tags:
        info = FEEDBACK_TAGS.get(tag)
        if info and info[1] not in attributions:
            attributions.append(info[1])
    if not attributions and suggestion:
        text = suggestion or ""
        for attr in (ATTR_RETRIEVAL, ATTR_DATA, ATTR_MODEL):
            if any(kw in text for kw in _KEYWORDS[attr]):
                attributions.append(attr)
                break
        if not attributions:
            attributions.append(ATTR_ANSWER)
    if not attributions:
        return "", []
    if ATTR_ANSWER in attributions:
        return ATTR_ANSWER, attributions
    return attributions[0], attributions


def _validate_dimensions(raw: object) -> dict[str, int]:
    if not isinstance(raw, dict):
        return {}
    dims: dict[str, int] = {}
    for key, value in raw.items():
        name = str(key or "").strip()
        if not name or isinstance(value, bool):
            continue
        try:
            score = int(round(float(value)))
        except (TypeError, ValueError):
            continue
        if 1 <= score <= 5:
            dims[name[:40]] = score
    return dims


def build_feedback(payload: dict) -> tuple[dict | None, str]:
    if not isinstance(payload, dict):
        return None, "参数无效"
    trace_id = str(payload.get("trace_id") or "").strip()
    if not trace_id or len(trace_id) > 128:
        return None, "trace_id 无效"
    rating = _normalize_rating(payload.get("rating"))
    if rating is None:
        return None, "rating 必须是 1-5 或 up/down"
    tags = _normalize_tags(payload.get("tags"))
    unknown = [tag for tag in tags if tag not in FEEDBACK_TAGS]
    if unknown:
        return None, f"未知标签：{', '.join(unknown)}"
    suggestion = str(payload.get("suggestion") or "").strip()
    if len(suggestion) > MAX_SUGGESTION_CHARS:
        return None, f"建议最多 {MAX_SUGGESTION_CHARS} 字"
    primary, attributions = derive_attribution(tags, suggestion)
    return {
        "feedback_id": uuid.uuid4().hex[:12],
        "trace_id": trace_id,
        "rating": rating,
        "tags": tags,
        "suggestion": suggestion,
        "dimensions": _validate_dimensions(payload.get("dimensions")),
        "attribution": primary,
        "attributions": attributions,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }, ""


def iter_feedback(path: str | Path) -> list[dict]:
    records: list[dict] = []
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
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


def _rotate_if_needed(path: Path, max_bytes: int) -> None:
    try:
        if path.exists() and path.stat().st_size >= max_bytes:
            path.replace(path.with_name(f"{path.name}.old"))
    except OSError:
        pass


def submit_feedback(
    workspace: str | Path,
    payload: dict,
    *,
    max_bytes: int = MAX_FEEDBACK_BYTES,
) -> dict:
    record, error = build_feedback(payload)
    if record is None:
        return {"success": False, "message": error}
    try:
        path = feedback_path(workspace)
        with _WRITE_LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            _rotate_if_needed(path, max_bytes)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as e:
        return {"success": False, "message": f"保存反馈失败：{e}"}
    return {"success": True, "feedback": record}


def list_feedback(workspace: str | Path, *, trace_id: str = "", limit: int = DEFAULT_LIST_LIMIT) -> dict:
    records = iter_feedback(feedback_path(workspace))
    if trace_id:
        records = [r for r in records if str(r.get("trace_id") or "") == trace_id]
    limit = max(1, min(int(limit or DEFAULT_LIST_LIMIT), 1000))
    return {"success": True, "total": len(records), "items": records[-limit:]}


def latest_by_trace(records: list[dict]) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for record in records or []:
        if isinstance(record, dict) and record.get("trace_id"):
            latest[str(record["trace_id"])] = record
    return latest


def feedback_stats(records: list[dict]) -> dict:
    total = len(records or [])
    numeric = [
        float(r["rating"])
        for r in records or []
        if isinstance(r.get("rating"), int | float) and not isinstance(r.get("rating"), bool)
    ]
    ups = len(
        [
            r
            for r in records or []
            if r.get("rating") == "up" or (isinstance(r.get("rating"), int | float) and r["rating"] >= 4)
        ]
    )
    downs = len(
        [
            r
            for r in records or []
            if r.get("rating") == "down" or (isinstance(r.get("rating"), int | float) and r["rating"] <= 2)
        ]
    )
    tag_counts: dict[str, int] = {}
    attribution_counts: dict[str, int] = {}
    for record in records or []:
        for tag in record.get("tags") or []:
            tag_counts[str(tag)] = tag_counts.get(str(tag), 0) + 1
        attr = str(record.get("attribution") or "")
        if attr:
            attribution_counts[attr] = attribution_counts.get(attr, 0) + 1
    return {
        "count": total,
        "positive": ups,
        "negative": downs,
        "avg_numeric_rating": round(sum(numeric) / len(numeric), 3) if numeric else 0.0,
        "tag_counts": dict(sorted(tag_counts.items())),
        "attribution_counts": dict(sorted(attribution_counts.items())),
    }
