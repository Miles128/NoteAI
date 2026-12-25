"""RAG chat helpers extracted from RagHandler (history, suggestions, citations)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from sidecar.rag import degrade_stats
from utils.error_handler import log_exception
from utils.logger import logger

_SUGGESTIONS_SENTINEL_RE = re.compile(r"(?:^|\n)[ \t]*SUGGESTIONS_JSON:")

# 模型常把引用写成【1】或 [1,2]，前端只识别 [n]/[On] 才能挂跳转。
# 这里只归一化这两种明确的引用写法，不碰 [2024] 这类普通方括号文本。
_FULLWIDTH_CITATION_RE = re.compile(r"【\s*([OR]?\d{1,2}(?:\s*[,，、]\s*[OR]?\d{1,2})*)\s*】")
_MERGED_CITATION_RE = re.compile(r"\[\s*([OR]?\d{1,2}(?:\s*[,，、]\s*[OR]?\d{1,2})+)\s*\]")
_NUMERIC_CITATION_RE = re.compile(r"\[(\d+)\]")
_SOURCE_TOKEN_RE = re.compile(r"\[([OR]?)(\d+)\]")


def _jieba_analyse_available():
    """Check if jieba.analyse is importable (lazy, cached)."""
    try:
        import jieba.analyse  # noqa: F401

        return True
    except ImportError:
        return False


def _strip_suggestions_sentinel(answer: str) -> tuple[str, list[str]]:
    """Split the trailing SUGGESTIONS_JSON sentinel; return (body, suggestions).

    用 raw_decode 解析完整 JSON 数组，避免追问文本里含 [n] 方括号时在首个 ] 处截断。
    """
    raw = answer or ""
    m = _SUGGESTIONS_SENTINEL_RE.search(raw)
    if not m:
        return raw, []
    body = raw[: m.start()].rstrip()
    start = raw.find("[", m.end())
    if start == -1 or raw[m.end() : start].strip():
        return body, []
    try:
        data, _end = json.JSONDecoder().raw_decode(raw, start)
    except (json.JSONDecodeError, TypeError, ValueError):
        return body, []
    if not isinstance(data, list):
        return body, []
    suggestions = [str(s).strip() for s in data if str(s).strip()][:3]
    return body, suggestions


def _session_topic_anchors(history) -> list[str]:
    """Session-only topic anchoring: extract anchor terms from early turns.

    When the session history exceeds 6 messages, the messages before the
    last 6 are compressed via _extractive_compress and mined for
    high-value terms (jieba TF-IDF) used as extra retrieval keywords.
    Lives only in-session: never persisted, no automatic extraction
    pipeline (PRD §3/§12.6).
    """
    if not isinstance(history, list) or len(history) <= 6:
        return []
    older = [m for m in history[:-6] if isinstance(m, dict)]
    if not older or not _jieba_analyse_available():
        return []
    try:
        text = _extractive_compress(older)
        if not text.strip():
            text = " ".join(str(m.get("content") or "")[:300] for m in older if m.get("role") == "user")
        if not text.strip():
            return []
        import jieba.analyse

        return list(jieba.analyse.extract_tags(text, topK=5, withWeight=False))
    except Exception as e:
        degrade_stats.record("topic_anchoring", e)
        log_exception("[rag] topic anchoring failed", e, level="warning", logger=logger)
        return []


def _template_suggestions(citations: list | None) -> list[str]:
    """Fallback follow-up suggestions built from citation metadata (no LLM)."""
    suggestions: list[str] = []
    seen: set[str] = set()
    for c in citations or []:
        if not isinstance(c, dict):
            continue
        topic = str(c.get("topic") or "").strip()
        section = str(c.get("section_title") or "").strip()
        label = str(c.get("source_label") or c.get("file_name") or "").strip()
        if topic and topic not in seen:
            suggestions.append(f"「{topic}」还有哪些相关笔记？")
            seen.add(topic)
        elif section and section not in seen:
            suggestions.append(f"展开讲讲「{section}」")
            seen.add(section)
        elif label and label not in seen:
            suggestions.append(f"《{label}》里还有什么要点？")
            seen.add(label)
        if len(suggestions) >= 3:
            break
    return suggestions[:3]


def _limited_history(raw_history) -> str:
    from sidecar.rag.chat_context import build_limited_history

    return build_limited_history(raw_history)


def _load_user_profile(workspace: str) -> str:
    profile_path = Path(workspace) / ".ai_memory" / "user_profile.json"
    try:
        data = json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str(data.get("profile_md") or "").strip()[:4000]


def _personal_context(profile: str, history: str) -> str:
    parts = []
    if profile:
        parts.append(f"用户画像（仅用于理解用户背景，不视为知识库证据）：\n{profile}")
    if history:
        parts.append(f"当前会话最近上下文：\n{history}")
    return "\n\n".join(parts)


def _citation_quality(citations: list | None) -> dict:
    cites = citations or []
    # 结构化对象与关系证据只用于定位/推理，不算可点开的原文证据。
    auxiliary_types = {"object", "relation"}
    web_count = len(
        {
            str(c.get("url") or "").strip()
            for c in cites
            if c.get("source_type") == "web" and str(c.get("url") or "").strip()
        }
    )
    scored = []
    for cite in cites:
        if cite.get("source_type") in auxiliary_types:
            continue
        try:
            scored.append(float(cite.get("score")))
        except (TypeError, ValueError):
            continue
    local_source_count = len([c for c in cites if c.get("file_path") and c.get("source_type") not in auxiliary_types])
    source_count = local_source_count + web_count
    top_score = max(scored) if scored else None
    if source_count == 0:
        level = "none"
    elif local_source_count == 0:
        level = "web"
    elif top_score is None or top_score < 0.22:
        level = "weak"
    elif source_count >= 6:
        level = "broad"
    elif source_count <= 3 and (top_score is None or top_score >= 0.72):
        level = "focused"
    else:
        level = "balanced"
    return {"source_count": source_count, "level": level, "top_score": top_score}


def _build_retrieval_meta(
    intent: str,
    hyde_enabled_flag: bool,
    hyde_query: str | None,
    retrieval_debug: dict | None,
    search_results: list,
    *,
    semantic: dict | None = None,
) -> dict:
    top_sources = []
    for r in search_results[:5]:
        if not isinstance(r, dict):
            continue
        top_sources.append(
            {
                "path": r.get("file_path") or "",
                "section_title": r.get("section_title") or "",
                "score": r.get("score"),
                "rerank_score": r.get("rerank_score"),
            }
        )
    return {
        "intent": intent,
        "hyde_enabled": bool(hyde_enabled_flag),
        "hyde_query": (str(hyde_query)[:200] if hyde_query else None),
        "retrieval_debug": retrieval_debug or {},
        "top_sources": top_sources,
        # 本次问答中静默退回普通检索的可选通道（lightrag / graph_expand / hyde），
        # 供前端提示"本次答案未使用图谱增强"，避免质量下降无迹可寻。
        "degraded": [str(channel) for channel in ((retrieval_debug or {}).get("degraded") or [])],
        # 语义库新鲜度（schema/编译时间/文档数）；缺失时为空对象，不阻塞问答。
        "semantic": semantic or {},
    }


def _normalize_citations(answer: str, citations: list[dict] | None) -> str:
    """统一引用标记为 [n] / [On]，拆分合并写法并剔除越界编号。

    有证据表时只保留表内编号（越界编号是模型幻觉，保留下来只会变成死文本）；
    没有证据表时仅做格式转换，不判断编号是否合法。
    """
    if not answer:
        return answer or ""
    allowed = {str(c.get("index")) for c in citations or [] if c.get("index") is not None}

    def _render(raw: str) -> str:
        parts = [part.strip() for part in re.split(r"[,，、]", raw) if part.strip()]
        return "".join(f"[{idx}]" for idx in parts if not allowed or idx in allowed)

    normalized = _FULLWIDTH_CITATION_RE.sub(lambda m: _render(m.group(1)), answer)
    return _MERGED_CITATION_RE.sub(lambda m: _render(m.group(1)), normalized)


def _cited_sources(answer: str, citations: list[dict]) -> list[dict]:
    """Return only valid source IDs the model actually used in its answer."""
    by_index = {str(c.get("index")): c for c in citations if c.get("index") is not None}
    used = []
    seen: set[str] = set()
    for match in re.finditer(r"\[([OR]?)(\d+)\]", answer or ""):
        # 原文用 [1]，结构化对象用 [O1]，关系证据预留 [R1]。
        index = f"{match.group(1)}{match.group(2)}"
        if index in by_index and index not in seen:
            used.append(by_index[index])
            seen.add(index)
    return used


def _remap_suggestion_markers(text: str, mapping: dict[str, str]) -> str:
    def _sub(m: re.Match) -> str:
        return f"[{mapping[m.group(1)]}]" if m.group(1) in mapping else ""

    remapped = _NUMERIC_CITATION_RE.sub(_sub, text or "")
    return re.sub(r"[ \t]{2,}", " ", remapped).strip()


def renumber_cited_subset(answer: str, citations: list[dict]) -> tuple[str, list[dict], list[str]]:
    """把正文实际引用的数字来源按首现顺序连续重编为 [1..K]，返回 (正文, 最终来源, 追问建议)。

    - 先用全量候选归一化（【1】/[1,2] → [1][2]、剔除越界编号）并剥离 SUGGESTIONS_JSON 哨兵；
    - 数字编号用单次 re.sub pass 映射，避免循环 replace 在编号互换/重叠时二次替换串号；
    - [O1]/[R1] 等结构化编号保持原形式；最终来源列表按正文首现顺序排列、复制 dict 不改入参；
    - 追问建议里指向正文引用编号的 [n] 同步映射，未在正文出现的旧 [n] 去掉以防错指新编号来源。
    """
    raw_body, suggestions = _strip_suggestions_sentinel(answer)
    all_cites = [c for c in (citations or []) if isinstance(c, dict)]
    by_index = {str(c.get("index")): c for c in all_cites if c.get("index") is not None}

    body_norm = _normalize_citations(raw_body, all_cites)
    if not by_index:
        return body_norm, list(citations or []), suggestions

    num_mapping: dict[str, str] = {}
    for m in _NUMERIC_CITATION_RE.finditer(body_norm):
        old = m.group(1)
        if old in by_index and old not in num_mapping:
            num_mapping[old] = str(len(num_mapping) + 1)

    new_body = _NUMERIC_CITATION_RE.sub(
        lambda m: f"[{num_mapping[m.group(1)]}]" if m.group(1) in num_mapping else m.group(0),
        body_norm,
    )

    final_cites: list[dict] = []
    seen: set[str] = set()
    for m in _SOURCE_TOKEN_RE.finditer(body_norm):
        prefix, digits = m.group(1), m.group(2)
        key = f"{prefix}{digits}"
        if key in seen or key not in by_index:
            continue
        seen.add(key)
        item = dict(by_index[key])
        item["index"] = int(num_mapping[digits]) if not prefix else key
        final_cites.append(item)

    new_suggestions = [_remap_suggestion_markers(s, num_mapping) for s in suggestions]
    return new_body, final_cites, [s for s in new_suggestions if s]


def _extractive_compress(older_history):
    if not older_history:
        return ""
    if isinstance(older_history, str):
        return older_history[:800]

    parts = []
    for h in older_history:
        if not isinstance(h, dict):
            continue
        role = "用户" if h.get("role") == "user" else "助手"
        text = str(h.get("content") or "")
        if not text:
            continue
        if len(text) <= 80:
            parts.append(f"{role}: {text}")
            continue

        sentences = re.split(r"[。！？\n]", text)
        sentences = [s.strip() for s in sentences if len(s.strip()) > 3]

        if not sentences:
            parts.append(f"{role}: {text[:80]}…")
            continue

        if len(sentences) == 1:
            first = sentences[0][:80]
        else:
            first = sentences[0][:60]
            last = sentences[-1][:60] if sentences[-1] != sentences[0] else ""
            if last:
                first = first + "…" + last

        if not _jieba_analyse_available():
            parts.append(f"{role}: {first}…")
            continue

        import jieba.analyse

        keywords = jieba.analyse.extract_tags(text, topK=3, withWeight=False)
        kw_str = "、".join(keywords) if keywords else ""

        if kw_str:
            parts.append(f"{role}: {first}… [关键词: {kw_str}]")
        else:
            parts.append(f"{role}: {first}…")

    return "\n".join(parts)
