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
