"""Retrieval result shaping policy: dynamic citation count and source limits."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Sequence
from typing import Any


def query_complexity(query: str) -> str:
    q = (query or "").strip()
    lower = q.lower()
    broad_terms = (
        "比较",
        "区别",
        "对比",
        "总结",
        "综述",
        "有哪些",
        "如何",
        "为什么",
        "方案",
        "路线",
        "步骤",
        "优缺点",
        "compare",
        "difference",
        "summarize",
        "overview",
        "strategy",
        "plan",
        "roadmap",
        "pros and cons",
        "why",
        "how",
    )
    broad_hits = sum(1 for term in broad_terms if term in lower)
    separators = sum(q.count(ch) for ch in "，,；;、/和与")
    if len(q) <= 24 and broad_hits == 0 and separators <= 1:
        return "easy"
    if broad_hits >= 2 or len(q) >= 80 or separators >= 4:
        return "broad"
    return "medium"


def result_score(row: dict) -> float:
    for key in ("rerank_score", "score", "dense_score", "sparse_score"):
        value = row.get(key)
        if value is None:
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return 0.0


def unique_count(results: list, key: str) -> int:
    return len({str(r.get(key) or "").strip() for r in results if str(r.get(key) or "").strip()})


def select_dynamic_top_k(query: str, results: list) -> int:
    """Choose how many retrieved chunks to cite based on query breadth and score shape."""
    if not results:
        return 0
    usable = [r for r in results if (r.get("content") or "").strip()]
    if not usable:
        return 0
    scores = [result_score(r) for r in usable]
    top = scores[0] if scores else 0.0
    second = scores[1] if len(scores) > 1 else 0.0
    gap = top - second
    complexity = query_complexity(query)

    if top < 0.22:
        return min(2, len(usable))

    if complexity == "easy":
        k = 2 if top >= 0.72 and gap >= 0.18 else 3
    elif complexity == "broad":
        k = 6
        if unique_count(usable[:10], "file_path") >= 6 or unique_count(usable[:10], "topic") >= 4:
            k = 8
    else:
        k = 4
        if len(scores) >= 5 and scores[4] >= max(0.38, top * 0.62):
            k = 5

    return min(max(k, 1), 8, len(usable))


def limit_unique_sources(results: list, max_sources: int) -> list:
    if max_sources <= 0:
        return []
    out = []
    seen: set[str] = set()
    for row in results:
        source = str(row.get("file_path") or row.get("id") or "").strip()
        ws = str(row.get("workspace") or "").strip()
        if ws and source:
            source = f"{ws}::{source}"
        if source and source not in seen and len(seen) >= max_sources:
            continue
        if source:
            seen.add(source)
        out.append(row)
    return out


_ALNUM_RE = re.compile(r"[A-Za-z0-9_]+")
_CN_RE = re.compile(r"[\u4e00-\u9fff]")


def make_cache_key(*parts: Any) -> str:
    """把可 JSON 化片段拼成稳定 sha1 键：忽略 None，字典键排序，保证键序无关。"""
    payload = [part for part in parts if part is not None]
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def _lexical_tokens(text: str) -> set[str]:
    text = text or ""
    tokens = {token.lower() for token in _ALNUM_RE.findall(text)}
    chars = _CN_RE.findall(text)
    for index in range(len(chars) - 1):
        tokens.add(chars[index] + chars[index + 1])
    if not chars:
        return tokens
    tokens.update(chars)
    return tokens


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    union = len(left | right)
    return len(left & right) / union if union else 0.0


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if not left or not right:
        return 0.0
    dot = 0.0
    norm_left = 0.0
    norm_right = 0.0
    for a, b in zip(left, right, strict=False):
        dot += a * b
        norm_left += a * a
        norm_right += b * b
    if norm_left <= 0 or norm_right <= 0:
        return 0.0
    return dot / (math.sqrt(norm_left) * math.sqrt(norm_right))


def mmr_select(
    items: list[dict],
    top_k: int,
    *,
    relevance_key: str = "score",
    vector_key: str | None = None,
    text_key: str = "text",
    lambda_param: float = 0.5,
    embed: Callable[[str], Sequence[float]] | None = None,
) -> list[dict]:
    """贪心 MMR 选 k 条：lambda_param 越大越偏相关性，越小越偏多样性。

    全部候选具备向量时用余弦相似度，否则整体退化为词集合 Jaccard（中文取字与二字组，
    英文/数字按整词），保证部分缺向量的候选池相似度尺度一致。
    """
    if top_k <= 0 or not items:
        return []
    if len(items) <= top_k:
        return list(items)

    vectors: list[Sequence[float] | None] = []
    for item in items:
        vector = item.get(vector_key) if vector_key else None
        if vector:
            vectors.append([float(value) for value in vector])
        elif embed is not None:
            vectors.append(list(embed(str(item.get(text_key) or ""))))
        else:
            vectors.append(None)

    use_dense = all(vector is not None for vector in vectors)
    token_sets: list[set[str]] = []
    if not use_dense:
        token_sets = [_lexical_tokens(str(item.get(text_key) or "")) for item in items]

    def similarity(left: int, right: int) -> float:
        if use_dense:
            return _cosine(vectors[left] or [], vectors[right] or [])
        return _jaccard(token_sets[left], token_sets[right])

    def relevance(index: int) -> float:
        try:
            return float(items[index].get(relevance_key) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    selected = [0]
    remaining = set(range(1, len(items)))
    while len(selected) < top_k and remaining:
        best_index = -1
        best_score = -math.inf
        for index in remaining:
            max_sim = max(similarity(index, chosen) for chosen in selected)
            score = lambda_param * relevance(index) - (1 - lambda_param) * max_sim
            if score > best_score:
                best_score = score
                best_index = index
        if best_index < 0:
            break
        selected.append(best_index)
        remaining.discard(best_index)

    return [items[index] for index in selected]
