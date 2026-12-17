"""轻量「主题全景」：按 topic 聚合文档与高频实体（Leiden 社区摘要的替代）。

GraphRAG 的社区摘要是「图聚类 + 逐层 LLM 总结」。本模块只做确定性聚合：
文档主题 → 文档数、代表对象、已有综述；零额外依赖、零 LLM 调用，供全局性
提问（概览 / 主题 / 缺口）在 prompt 中获得鸟瞰视角。语义库缺失或异常时
静默返回空列表，不影响原问答链路。
"""

from __future__ import annotations

from pathlib import Path

from sidecar.semantic.store import SemanticStore

_MAX_TOPICS = 5
_MAX_OBJECTS_PER_TOPIC = 4
# 与语义工作台/主题页一致：低频且低置信度的对象视为偶发提及，不进全景。
_MIN_MENTIONS = 2
_MIN_CONFIDENCE = 0.6
_SURVEY_MARKER = "综述"


def _topic_rows(conn, limit: int) -> list:
    return conn.execute(
        """SELECT topic, COUNT(*) AS doc_count
           FROM documents
           WHERE topic IS NOT NULL AND topic != ''
           GROUP BY topic
           ORDER BY doc_count DESC, topic
           LIMIT ?""",
        (limit,),
    ).fetchall()


def _topic_objects(conn, topic: str) -> list[dict]:
    rows = conn.execute(
        """SELECT m.object_kind AS kind, m.object_id AS id,
                  CASE m.object_kind WHEN 'entity' THEN e.canonical_name ELSE c.canonical_name END AS name,
                  COALESCE(CASE m.object_kind WHEN 'entity' THEN e.confidence ELSE c.confidence END, 0.0)
                      AS confidence,
                  COUNT(*) AS mention_count
           FROM semantic_mentions m
           JOIN blocks b ON b.id = m.block_id
           JOIN documents d ON d.id = b.document_id
           LEFT JOIN entities e
             ON m.object_kind = 'entity' AND e.id = m.object_id AND e.status = 'active'
           LEFT JOIN concepts c
             ON m.object_kind = 'concept' AND c.id = m.object_id AND c.status = 'active'
           WHERE d.topic = ? AND m.object_kind IN ('entity', 'concept')
           GROUP BY m.object_kind, m.object_id
           ORDER BY mention_count DESC, name
           LIMIT ?""",
        (topic, _MAX_OBJECTS_PER_TOPIC * 2),
    ).fetchall()
    items: list[dict] = []
    for row in rows:
        if row["name"] is None:
            continue
        if row["mention_count"] < _MIN_MENTIONS and float(row["confidence"] or 0.0) < _MIN_CONFIDENCE:
            continue
        items.append(
            {
                "kind": row["kind"],
                "name": row["name"],
                "mention_count": int(row["mention_count"] or 0),
            }
        )
        if len(items) >= _MAX_OBJECTS_PER_TOPIC:
            break
    return items


def _topic_survey(conn, topic: str) -> str:
    row = conn.execute(
        """SELECT title, path FROM documents
           WHERE topic = ? AND (title LIKE ? OR path LIKE ?)
           ORDER BY path
           LIMIT 1""",
        (topic, f"%{_SURVEY_MARKER}%", f"%{_SURVEY_MARKER}%"),
    ).fetchone()
    if row is None:
        return ""
    return str(row["title"] or Path(row["path"]).stem)


def build_topic_overview(workspace: str | Path, *, limit: int = _MAX_TOPICS) -> list[dict]:
    """Return topic-level aggregates: docs count, top objects, existing survey.

    Deterministic and LLM-free. A missing or broken semantic DB yields an
    empty list.
    """
    if not workspace:
        return []
    try:
        store = SemanticStore(workspace)
        if not store.path.exists():
            return []
        with store.connect() as conn:
            rows = _topic_rows(conn, max(1, int(limit)))
            overview = [
                {
                    "topic": row["topic"],
                    "doc_count": int(row["doc_count"] or 0),
                    "objects": _topic_objects(conn, row["topic"]),
                    "survey": _topic_survey(conn, row["topic"]),
                }
                for row in rows
            ]
        return overview
    except Exception:
        # Overview is additive context; never break the conversation path.
        return []
