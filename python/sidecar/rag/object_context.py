"""RAG 对象层注入：把知识库内已提炼的实体/概念（含描述）注入问答上下文。

检索是确定性的（名称/别名子串匹配 + jieba 词重叠打分），不依赖 embedding
或额外 LLM 调用；semantic.db 不存在或为空时静默返回空列表，不影响原有链路。

对象快照（对象、别名、提及计数、主题映射）在进程内按 DB 版本缓存 5 分钟，
一次提问最多一次全量装载 + 一次定向提及查询。

低频对象（mention < 2 且 confidence < 0.6）视为偶发提及，默认不注入，
与语义工作台的降级策略（semantic.detail.LOW_FREQ_DEGRADE）保持一致。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from sidecar.semantic.detail import LOW_FREQ_DEGRADE
from sidecar.semantic.store import SemanticStore

try:
    import jieba  # type: ignore[import-untyped]

    _HAS_JIEBA = True
except ImportError:  # pragma: no cover - jieba is a project dependency
    _HAS_JIEBA = False

_MAX_OBJECTS = 4
_MIN_OVERLAP_RATIO = 0.25
_MIN_COMMON_TOKENS = 2
_MAX_DESC_CHARS = 200
_MAX_ALIASES = 3
# 与 semantic.detail.LOW_FREQ_DEGRADE 保持一致的降级门槛。
_DEGRADE_MIN_MENTIONS = int(LOW_FREQ_DEGRADE["min_mentions"])
_DEGRADE_MIN_CONFIDENCE = float(LOW_FREQ_DEGRADE["min_confidence"])
_CACHE_TTL_SECONDS = 300.0
_MAX_CACHE_ENTRIES = 4

_CACHE_LOCK = threading.Lock()
# db_path -> (db_version, loaded_at, snapshot)
_CACHE: dict[str, tuple[tuple[float, int, float, int], float, dict]] = {}

_STOPWORDS = frozenset(
    {
        "的",
        "了",
        "吗",
        "呢",
        "啊",
        "吧",
        "是",
        "在",
        "与",
        "和",
        "或",
        "也",
        "都",
        "更",
        "最",
        "比",
        "对",
        "用",
        "中",
        "下",
        "上",
        "里",
        "如何",
        "怎么",
        "怎样",
        "什么",
        "为什么",
        "为何",
        "是否",
        "哪些",
        "哪个",
        "谁",
        "何时",
        "哪里",
        "请",
        "帮我",
        "我",
        "你",
        "他",
        "她",
        "它",
        "这",
        "那",
        "有",
        "没有",
        "不",
        "很",
        "比较",
        "一下",
        "the",
        "a",
        "an",
        "of",
        "to",
        "in",
        "on",
        "for",
        "and",
        "or",
        "is",
        "are",
    }
)


def _normalize_token(token: str) -> str:
    token = token.strip().casefold()
    # 英文复数归一：transformer(s) / tool(s) 与单数形式对齐。
    if token.isascii() and token.endswith("s") and not token.endswith(("ss", "us", "is", "os", "as")):
        token = token[:-1]
    return token


def _tokens(text: str) -> set[str]:
    if not text:
        return set()
    if _HAS_JIEBA:
        raw = {_normalize_token(token) for token in jieba.cut_for_search(text)}
    else:  # pragma: no cover - fallback without jieba
        raw = {_normalize_token(char) for char in text if not char.isspace()}
    return {token for token in raw if len(token) >= 2 and token not in _STOPWORDS}


def _overlap_score(query_tokens: set[str], statement_tokens: set[str]) -> float:
    if not query_tokens or not statement_tokens:
        return 0.0
    common = query_tokens & statement_tokens
    return len(common) / len(query_tokens)


def _db_version(path: Path) -> tuple[float, int, float, int] | None:
    """主库 + WAL 的版本指纹；WAL 里的新写入同样会让缓存失效。"""
    try:
        main = path.stat()
    except OSError:
        return None
    wal_mtime = 0.0
    wal_size = 0
    try:
        wal = path.with_name(path.name + "-wal").stat()
        wal_mtime = wal.st_mtime
        wal_size = wal.st_size
    except OSError:
        pass
    return (main.st_mtime, main.st_size, wal_mtime, wal_size)


def _query_snapshot(store: SemanticStore) -> dict:
    """一次连接装载对象、别名、提及计数与主题映射。"""
    with store.connect() as conn:
        rows = conn.execute(
            """SELECT 'concept' AS kind, id, canonical_name, description,
                      COALESCE(confidence, 0.0) AS confidence, '' AS entity_type
               FROM concepts
               WHERE status = 'active'
               UNION ALL
               SELECT 'entity', id, canonical_name, description,
                      COALESCE(confidence, 0.0), entity_type
               FROM entities
               WHERE status = 'active'"""
        ).fetchall()
        counts = {
            (row["object_kind"], row["object_id"]): int(row["total"])
            for row in conn.execute(
                """SELECT object_kind, object_id, count(*) AS total
                   FROM semantic_mentions
                   GROUP BY object_kind, object_id"""
            )
        }
        aliases: dict[tuple[str, str], list[str]] = {}
        for row in conn.execute(
            """SELECT 'entity' AS kind, entity_id AS object_id, alias FROM entity_aliases
               UNION ALL
               SELECT 'concept', concept_id, alias FROM concept_aliases"""
        ):
            alias = str(row["alias"] or "").strip()
            if alias:
                aliases.setdefault((row["kind"], row["object_id"]), []).append(alias)
        topics: dict[tuple[str, str], list[str]] = {}
        for row in conn.execute(
            """SELECT DISTINCT m.object_kind, m.object_id, d.topic
               FROM semantic_mentions m
               JOIN blocks b ON b.id = m.block_id
               JOIN documents d ON d.id = b.document_id
               WHERE d.topic IS NOT NULL AND d.topic != ''"""
        ):
            topics.setdefault((row["object_kind"], row["object_id"]), []).append(row["topic"] or "")

    objects = []
    for row in rows:
        item = dict(row)
        key = (item["kind"], item["id"])
        item["mention_count"] = counts.get(key, 0)
        item["aliases"] = aliases.get(key, [])
        item["topics"] = topics.get(key, [])
        # 预计算分词，避免每次提问都对全部对象重新分词。
        name_tokens = _tokens(item["canonical_name"] or "")
        corpus_tokens = name_tokens | _tokens(item.get("description") or "")
        for alias in item["aliases"]:
            corpus_tokens |= _tokens(alias)
        item["_name_tokens"] = name_tokens
        item["_corpus_tokens"] = corpus_tokens
        objects.append(item)
    return {"objects": objects}


def _load_snapshot(store: SemanticStore) -> dict | None:
    version = _db_version(store.path)
    if version is None:
        return None
    key = str(store.path)
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached and cached[0] == version and now - cached[1] < _CACHE_TTL_SECONDS:
            return cached[2]
    try:
        snapshot = _query_snapshot(store)
    except Exception:
        return None
    with _CACHE_LOCK:
        if len(_CACHE) >= _MAX_CACHE_ENTRIES and key not in _CACHE:
            oldest = min(_CACHE.items(), key=lambda item: item[1][1])[0]
            _CACHE.pop(oldest, None)
        _CACHE[key] = (version, now, snapshot)
    return snapshot


def _score_object(question: str, question_tokens: set[str], obj: dict) -> float:
    """0.0 表示不相关；规范名子串命中 1.0，别名命中 0.95。"""
    name = (obj.get("canonical_name") or "").strip()
    if not name:
        return 0.0
    lowered = question.casefold()
    if name.casefold() in lowered:
        return 1.0
    for alias in obj.get("aliases") or []:
        if str(alias).strip().casefold() in lowered:
            return 0.95
    if not question_tokens:
        return 0.0
    name_tokens = obj.get("_name_tokens") or _tokens(name)
    corpus = obj.get("_corpus_tokens") or name_tokens
    ratio = _overlap_score(question_tokens, corpus)
    common = len(question_tokens & corpus)
    if ratio < _MIN_OVERLAP_RATIO and common < _MIN_COMMON_TOKENS:
        return 0.0
    # 名称命中权重高于描述命中。
    name_ratio = _overlap_score(question_tokens, name_tokens)
    return ratio * 0.5 + name_ratio * 0.5


def _object_entry(obj: dict, score: float) -> dict:
    name = obj["canonical_name"] or ""
    desc = (obj.get("description") or "").strip()
    if len(desc) > _MAX_DESC_CHARS:
        desc = desc[:_MAX_DESC_CHARS] + "…"
    kind = obj["kind"]
    label = "知识库对象·概念" if kind == "concept" else f"知识库对象·实体（{obj.get('entity_type') or '未分类'}）"
    content = f"{name}：{desc}" if desc else name
    aliases = [str(alias) for alias in (obj.get("aliases") or [])][:_MAX_ALIASES]
    return {
        "id": f"{kind}::{obj['id']}",
        "content": content,
        "file_path": "",
        "file_name": "",
        "topic": (obj.get("topics") or [""])[0],
        "source_type": "object",
        "source_label": label,
        "score": round(score, 4),
        "object_id": obj["id"],
        "object_kind": kind,
        "aliases": aliases,
        "mention_count": obj.get("mention_count", 0),
        "confidence": obj.get("confidence", 0.0),
    }


def _attach_mentions(store: SemanticStore, entries: list[dict]) -> None:
    """给每个对象补一条可点开的来源块（用于问答引用跳转）。"""
    if not entries:
        return
    pairs = [(entry["object_kind"], entry["object_id"]) for entry in entries]
    clause = " OR ".join(["(m.object_kind = ? AND m.object_id = ?)"] * len(pairs))
    args = [value for pair in pairs for value in pair]
    try:
        with store.connect() as conn:
            rows = conn.execute(
                f"""SELECT m.object_kind, m.object_id, d.path,
                           b.heading_path_json, b.start_line, b.end_line
                    FROM semantic_mentions m
                    JOIN blocks b ON b.id = m.block_id
                    JOIN documents d ON d.id = b.document_id
                    WHERE {clause}
                    ORDER BY d.path, b.start_line, b.id""",
                args,
            ).fetchall()
    except Exception:
        return
    first: dict[tuple[str, str], dict] = {}
    for row in rows:
        first.setdefault((row["object_kind"], row["object_id"]), dict(row))
    for entry in entries:
        row = first.get((entry["object_kind"], entry["object_id"]))
        if not row:
            continue
        try:
            heading = json.loads(row.get("heading_path_json") or "[]")
        except (TypeError, ValueError):
            heading = []
        if not isinstance(heading, list):
            heading = []
        entry["file_path"] = row["path"]
        entry["mention_path"] = row["path"]
        entry["section_title"] = " > ".join(str(part) for part in heading if part)
        entry["start_line"] = row["start_line"]
        entry["end_line"] = row["end_line"]


def retrieve_object_context(
    workspace: str | Path,
    question: str,
    topics: list | None = None,
    tags: list | None = None,
    limit: int = _MAX_OBJECTS,
) -> list[dict]:
    """Return top entity/concept entries relevant to the question (deterministic).

    Each entry carries the object's canonical name and its extracted
    description, so the RAG prompt can ground answers in the knowledge base's
    structured objects. Best-effort: a missing/broken semantic DB yields [].
    """
    del tags  # objects have no tag dimension yet
    if not workspace or not question:
        return []
    try:
        store = SemanticStore(workspace)
        if not store.path.exists():
            return []
        snapshot = _load_snapshot(store)
        if not snapshot:
            return []
        objs = snapshot["objects"]
        if topics:
            topic_set = {str(topic).strip().casefold() for topic in topics if topic}
            if topic_set:
                objs = [
                    obj
                    for obj in objs
                    if any(str(t).casefold() in topic_set for t in obj.get("topics") or [])
                ]
        if not objs:
            return []
        query_lower = question.casefold()
        query_tokens = _tokens(question)
        scored: list[tuple[float, dict]] = []
        for obj in objs:
            # 低频降级过滤：偶发提及（mention 少且置信度低）不注入。
            if obj["mention_count"] < _DEGRADE_MIN_MENTIONS and obj["confidence"] < _DEGRADE_MIN_CONFIDENCE:
                continue
            # 名称/别名不在问题中且问题与名称/描述无重叠 → 跳过。
            score = _score_object(query_lower, query_tokens, obj)
            if score <= 0.0:
                continue
            scored.append((score, obj))
        # 同分时短名称优先（更接近问题里的核心词），其次提及更多者优先。
        scored.sort(
            key=lambda item: (
                -item[0],
                len(item[1].get("canonical_name") or ""),
                -int(item[1].get("mention_count") or 0),
                item[1]["kind"],
                item[1]["id"],
            )
        )
        entries = [
            _object_entry(obj, score)
            for score, obj in scored[: max(1, min(int(limit), _MAX_OBJECTS))]
        ]
        _attach_mentions(store, entries)
        return entries
    except Exception:
        # Object injection is best-effort; a broken semantic DB must never
        # break the conversation path.
        return []
