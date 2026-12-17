"""语义库只读辅助：焦点对象、对象名称与来源块位置。

关系证据（1 跳）与关系路径（2 跳）共用同一套查询，避免两处各写一遍 SQL
与 JSON 解析。本模块不吞异常，调用方自行兜底（语义层不能阻断问答链路）。
"""

from __future__ import annotations

import json
import sqlite3

_OBJECT_KINDS = frozenset({"entity", "concept"})


def focus_object_ids(focus_objects: list[dict] | None) -> list[str]:
    """从对象层条目提取去重后的对象 id（保持输入顺序）。"""
    seen: set[str] = set()
    ids: list[str] = []
    for item in focus_objects or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("object_kind") or "") not in _OBJECT_KINDS:
            continue
        object_id = str(item.get("object_id") or "").strip()
        if not object_id or object_id in seen:
            continue
        seen.add(object_id)
        ids.append(object_id)
    return ids


def object_names(conn: sqlite3.Connection, ids: list[str]) -> dict[str, dict]:
    """对象 id → {id, kind, name}；实体覆盖概念，保证种类判定唯一。"""
    if not ids:
        return {}
    placeholders = ",".join("?" * len(ids))
    names: dict[str, dict] = {}
    for row in conn.execute(
        f"SELECT id, canonical_name FROM concepts WHERE id IN ({placeholders})", ids
    ).fetchall():
        names[row["id"]] = {"id": row["id"], "kind": "concept", "name": row["canonical_name"]}
    for row in conn.execute(
        f"SELECT id, canonical_name FROM entities WHERE id IN ({placeholders})", ids
    ).fetchall():
        names[row["id"]] = {"id": row["id"], "kind": "entity", "name": row["canonical_name"]}
    return names


def block_locations(conn: sqlite3.Connection, block_ids: list[str]) -> dict[str, dict]:
    """来源块 → 文件路径/小节/行号/正文，用于引用跳转与证据兜底。"""
    ids = sorted({str(block_id) for block_id in block_ids if block_id})
    if not ids:
        return {}
    placeholders = ",".join("?" * len(ids))
    locations: dict[str, dict] = {}
    rows = conn.execute(
        f"""SELECT b.id, b.heading_path_json, b.start_line, b.end_line, b.content, d.path
            FROM blocks b
            JOIN documents d ON d.id = b.document_id
            WHERE b.id IN ({placeholders})""",
        ids,
    ).fetchall()
    for row in rows:
        try:
            heading = json.loads(row["heading_path_json"] or "[]")
        except (TypeError, ValueError):
            heading = []
        if not isinstance(heading, list):
            heading = []
        locations[row["id"]] = {
            "file_path": row["path"] or "",
            "section_title": " > ".join(str(part) for part in heading if part),
            "start_line": row["start_line"],
            "end_line": row["end_line"],
            "content": str(row["content"] or ""),
        }
    return locations
