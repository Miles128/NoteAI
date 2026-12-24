"""语义关系自动整合消化引擎（G1 后续：保留 13 类、关系总量变化由整合消化处理）。

原则：
- 类型集合与特性全部取自 ``relation_types.py`` 导出的元数据/集合（``directed``、``pending`` 等），
  本模块不出现任何具体关系类型代码字符串，未来类型增减或调整时自动进入整合消化，无需改代码。
- 人工确认/驳回/挂起决策按「块 + 规范三元组」持久化在 ``relation_decisions``，重抽或合并后回放，
  不被重新抽取覆盖；自动消化跳过人工挂起项。
- 只做 ``relations`` / ``relation_decisions`` / ``schema_meta`` 的 SQLite 事务写入，不改 Notes、不删语义对象、
  不跨不同关系类型强并语义；跨块证据行保留（图谱 weight 依赖块数），块内重复/反向重复合并。
- 自动消化 ``pending`` 类型（元数据 ``pending=True``）：已有同三元组 active 证据时吸收为 active（保留各自块证据），
  或跨独立文档达到 ``min_documents`` 且置信度达到下限才提升；其余保留 pending 供人工审阅，绝不盲拒。
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import UTC, datetime
from typing import Any

from config import config
from sidecar.semantic.ids import stable_id
from sidecar.semantic.relation_types import (
    PENDING_RELATION_TYPES,
    RELATION_TYPE_CODES,
    SYMMETRIC_RELATION_TYPES,
)
from utils.error_handler import log_exception
from utils.logger import logger

LAST_RUN_META_KEY = "relation_digest_last_run"
_STATUS_PRECEDENCE = {"rejected": 3, "active": 2, "pending": 1}

_DECISIONS_DDL = """CREATE TABLE IF NOT EXISTS relation_decisions (
    block_key TEXT NOT NULL,
    source_id TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    edge_status TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (block_key, source_id, relation_type, target_id)
)"""
_DECISIONS_INDEX_DDL = "CREATE INDEX IF NOT EXISTS idx_relation_decisions_block ON relation_decisions(block_key)"

_DECISIONS_SQL_FOR_STORE = f"{_DECISIONS_DDL};\n{_DECISIONS_INDEX_DDL};"

_AUTO_LOCK = threading.Lock()
_AUTO_LAST_RUN: dict[str, float] = {}


def ensure_digest_schema(conn: sqlite3.Connection) -> None:
    conn.execute(_DECISIONS_DDL)
    conn.execute(_DECISIONS_INDEX_DDL)


def canonical_pair(relation_type: str, source_id: str, target_id: str) -> tuple[str, str]:
    if relation_type in SYMMETRIC_RELATION_TYPES and source_id > target_id:
        return target_id, source_id
    return source_id, target_id


def merge_edge_status(left: str, right: str) -> str:
    rank_left = _STATUS_PRECEDENCE.get(left, 0)
    rank_right = _STATUS_PRECEDENCE.get(right, 0)
    if rank_left >= rank_right and left:
        return left
    return right or left


def record_relation_decision(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    relation_type: str,
    target_id: str,
    block_id: str | None,
    edge_status: str,
) -> None:
    ensure_digest_schema(conn)
    cs, ct = canonical_pair(relation_type, source_id, target_id)
    conn.execute(
        """INSERT INTO relation_decisions(block_key, source_id, relation_type, target_id, edge_status, updated_at)
           VALUES(?, ?, ?, ?, ?, ?)
           ON CONFLICT(block_key, source_id, relation_type, target_id) DO UPDATE SET
               edge_status=excluded.edge_status,
               updated_at=excluded.updated_at""",
        (str(block_id or ""), cs, relation_type, ct, edge_status, datetime.now(UTC).isoformat()),
    )


def apply_block_decisions(conn: sqlite3.Connection, block_id: str) -> int:
    ensure_digest_schema(conn)
    bk = str(block_id or "")
    rows = conn.execute(
        "SELECT source_id, relation_type, target_id, edge_status FROM relation_decisions WHERE block_key = ?",
        (bk,),
    ).fetchall()
    changed = 0
    for d in rows:
        cur = conn.execute(
            """UPDATE relations SET edge_status = ?
               WHERE COALESCE(block_id, '') = ? AND source_id = ? AND relation_type = ? AND target_id = ?
                 AND edge_status != ?""",
            (d["edge_status"], bk, d["source_id"], d["relation_type"], d["target_id"], d["edge_status"]),
        )
        if cur.rowcount and cur.rowcount > 0:
            changed += int(cur.rowcount)
    return changed


def remap_decisions_for_merge(conn: sqlite3.Connection, source_id: str, target_id: str) -> None:
    ensure_digest_schema(conn)
    rows = conn.execute(
        """SELECT block_key, source_id, relation_type, target_id, edge_status, updated_at
           FROM relation_decisions WHERE source_id = ? OR target_id = ?""",
        (source_id, source_id),
    ).fetchall()
    if not rows:
        return
    conn.execute("DELETE FROM relation_decisions WHERE source_id = ? OR target_id = ?", (source_id, source_id))
    for d in rows:
        ns = target_id if d["source_id"] == source_id else d["source_id"]
        nt = target_id if d["target_id"] == source_id else d["target_id"]
        if ns == nt:
            continue
        cs, ct = canonical_pair(d["relation_type"], ns, nt)
        existing = conn.execute(
            """SELECT edge_status, updated_at FROM relation_decisions
               WHERE block_key = ? AND source_id = ? AND relation_type = ? AND target_id = ?""",
            (d["block_key"], cs, d["relation_type"], ct),
        ).fetchone()
        status = (
            merge_edge_status(existing["edge_status"], d["edge_status"]) if existing is not None else d["edge_status"]
        )
        ts = max(d["updated_at"], existing["updated_at"]) if existing is not None else d["updated_at"]
        conn.execute(
            """INSERT OR REPLACE INTO relation_decisions(block_key, source_id, relation_type, target_id, edge_status, updated_at)
               VALUES(?, ?, ?, ?, ?, ?)""",
            (d["block_key"], cs, d["relation_type"], ct, status, ts),
        )


def _placeholders(n: int) -> str:
    return ",".join("?" for _ in range(n))


def _scope_sql(only_object_ids: set[str] | None) -> tuple[str, list[Any]]:
    if only_object_ids is None:
        return "", []
    ids = sorted({str(i) for i in only_object_ids if i})
    if not ids:
        return " AND 0", []
    ph = _placeholders(len(ids))
    return f" AND (source_id IN ({ph}) OR target_id IN ({ph}))", [*ids, *ids]


def _collect_view_targets(
    conn: sqlite3.Connection,
    doc_ids: set[str],
    obj_ids: set[str],
) -> tuple[list[str], list[dict]]:
    docs = {str(d) for d in doc_ids if d}
    objs = {str(o) for o in obj_ids if o}
    obj_list = sorted(objs)
    for start in range(0, len(obj_list), 500):
        chunk = obj_list[start : start + 500]
        ph = _placeholders(len(chunk))
        for r in conn.execute(
            f"""SELECT DISTINCT b.document_id AS doc FROM semantic_mentions m
                JOIN blocks b ON b.id = m.block_id
                WHERE m.object_id IN ({ph})""",
            chunk,
        ):
            if r["doc"]:
                docs.add(str(r["doc"]))

    prev: list[dict] = []
    for table, kind in (("entities", "entity"), ("concepts", "concept")):
        for start in range(0, len(obj_list), 500):
            chunk = obj_list[start : start + 500]
            ph = _placeholders(len(chunk))
            for r in conn.execute(
                f"SELECT id, canonical_name AS name FROM {table} WHERE id IN ({ph})",
                chunk,
            ):
                prev.append({"kind": kind, "id": str(r["id"]), "name": str(r["name"])})
    return sorted(docs), prev


def _run_dedup_and_canonical(
    conn: sqlite3.Connection,
    stats: dict[str, Any],
    touched_blocks: set[str],
    touched_objs: set[str],
    scope_sql: str = "",
    scope_params: list[Any] | None = None,
) -> None:
    scope_params = list(scope_params or [])
    sym_codes = tuple(sorted(SYMMETRIC_RELATION_TYPES))
    candidate_ckeys: set[tuple[str, str, str, str, str]] = set()

    if sym_codes:
        rows = conn.execute(
            f"SELECT source_id, relation_type, target_id, COALESCE(block_id, '') AS bk, COALESCE(evidence_id, '') AS ek FROM relations WHERE relation_type IN ({_placeholders(len(sym_codes))}) AND source_id > target_id{scope_sql}",
            [*sym_codes, *scope_params],
        ).fetchall()
        for r in rows:
            cs, ct = canonical_pair(r["relation_type"], r["source_id"], r["target_id"])
            candidate_ckeys.add((r["bk"], r["ek"], cs, r["relation_type"], ct))

    dup_groups = conn.execute(
        f"""SELECT COALESCE(block_id, '') AS bk, COALESCE(evidence_id, '') AS ek, source_id AS s, relation_type AS rt, target_id AS t
           FROM relations WHERE 1 = 1{scope_sql}
           GROUP BY COALESCE(block_id, ''), COALESCE(evidence_id, ''), source_id, relation_type, target_id
           HAVING COUNT(*) > 1""",
        scope_params,
    ).fetchall()
    for g in dup_groups:
        cs, ct = canonical_pair(g["rt"], g["s"], g["t"])
        candidate_ckeys.add((g["bk"], g["ek"], cs, g["rt"], ct))

    if not candidate_ckeys:
        return

    for bk, ek, cs, rtype, ct in sorted(candidate_ckeys):
        sym = rtype in SYMMETRIC_RELATION_TYPES
        extra = " OR (source_id = ? AND target_id = ?)" if sym else ""
        scoped_extra = f" AND ({scope_sql[len(' AND ') :]})" if scope_sql else ""
        sql = f"""SELECT * FROM relations
                  WHERE COALESCE(block_id, '') = ? AND COALESCE(evidence_id, '') = ?
                    AND relation_type = ? AND (source_id = ? AND target_id = ?{extra}){scoped_extra}"""
        base_params: list[Any] = [bk, ek, rtype, cs, ct]
        if sym:
            base_params += [ct, cs]
        params: tuple[Any, ...] = tuple(base_params + list(scope_params))
        members = [dict(r) for r in conn.execute(sql, params).fetchall()]
        if not members:
            continue
        if len(members) == 1 and members[0]["source_id"] == cs and members[0]["target_id"] == ct:
            continue

        max_conf = max(float(m["confidence"] or 0.0) for m in members)
        merged_status = members[0]["edge_status"] or "active"
        origin = "llm" if any(m["origin"] == "llm" for m in members) else (members[0]["origin"] or "rule")
        evidence_text = ""
        for m in sorted(members, key=lambda m: len(str(m["evidence_text"] or "")), reverse=True):
            if str(m["evidence_text"] or "").strip():
                evidence_text = str(m["evidence_text"])
                break
        for m in members:
            merged_status = merge_edge_status(merged_status, m["edge_status"] or "active")
        if any(m["origin"] == "manual" for m in members):
            origin = "manual"

        member_ids = sorted({str(m["id"]) for m in members})
        if len(member_ids) > 1:
            stats["merged_duplicates"] += len(member_ids) - 1
        swapped = any((m["source_id"], m["target_id"]) != (cs, ct) for m in members)
        if swapped:
            stats["symmetric_canonicalized"] += 1

        ph = _placeholders(len(member_ids))
        block_id_val = next((m["block_id"] for m in members if m["block_id"]), None)
        evidence_id_val = next((m["evidence_id"] for m in members if m["evidence_id"]), None)
        conn.execute(f"DELETE FROM relations WHERE id IN ({ph})", member_ids)

        preferred_id = stable_id("relation", block_id_val, cs, rtype, ct) if block_id_val else min(member_ids)
        collision = conn.execute("SELECT 1 FROM relations WHERE id = ?", (preferred_id,)).fetchone()
        if collision is not None:
            preferred_id = min(member_ids)

        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence, evidence_id, block_id,
                                    origin, edge_status, evidence_text)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                preferred_id,
                cs,
                rtype,
                ct,
                max_conf,
                evidence_id_val,
                block_id_val,
                origin,
                merged_status,
                evidence_text,
            ),
        )
        if block_id_val:
            touched_blocks.add(str(block_id_val))
        touched_objs.add(cs)
        touched_objs.add(ct)


def digest_relations(
    store,
    *,
    auto_confirm: bool = True,
    min_documents: int = 2,
    min_confidence: float = 0.6,
    max_promotions: int = 500,
    dry_run: bool = False,
    materialize: bool = True,
    touched_out: dict[str, Any] | None = None,
    only_object_ids: set[str] | None = None,
) -> dict[str, Any]:
    """执行一次关系整合消化，返回 JSON 可序列化摘要。

    ``dry_run=True`` 时在 SAVEPOINT 内完整试算后回滚，不落任何关系/元表变更也不做物化。
    ``touched_out`` 传入 dict 时可带出受影响的文档与对象信息供外层统一物化。
    """
    stats: dict[str, Any] = {
        "dry_run": bool(dry_run),
        "removed_invalid_type": 0,
        "removed_dangling_or_selfloop": 0,
        "merged_duplicates": 0,
        "symmetric_canonicalized": 0,
        "applied_decisions": 0,
        "absorbed_into_active": 0,
        "corroborated_promoted": 0,
        "promoted_pending": 0,
        "promotions_capped": False,
        "remaining_pending": 0,
        "materialized_documents": 0,
    }
    touched_blocks: set[str] = set()
    touched_objs: set[str] = set()
    view_doc_ids: list[str] = []
    view_prev_objects: list[dict] = []

    with store.connect() as conn:
        ensure_digest_schema(conn)
        scope_sql, scope_params = _scope_sql(only_object_ids)
        conn.execute("SAVEPOINT relation_digest_sp")
        try:
            codes = tuple(sorted(RELATION_TYPE_CODES))
            if codes:
                ph = _placeholders(len(codes))
                rows = conn.execute(
                    f"SELECT id, block_id FROM relations WHERE relation_type NOT IN ({ph}){scope_sql}",
                    [*codes, *scope_params],
                ).fetchall()
                if rows:
                    stats["removed_invalid_type"] = len(rows)
                    conn.executemany("DELETE FROM relations WHERE id = ?", [(r["id"],) for r in rows])
                    for r in rows:
                        if r["block_id"]:
                            touched_blocks.add(str(r["block_id"]))

            invalid = conn.execute(
                f"""SELECT id, block_id, source_id, target_id FROM relations
                   WHERE (source_id = target_id
                      OR source_id NOT IN (
                          SELECT id FROM entities WHERE status = 'active'
                          UNION SELECT id FROM concepts WHERE status = 'active'
                          UNION SELECT id FROM documents
                      )
                      OR target_id NOT IN (
                          SELECT id FROM entities WHERE status = 'active'
                          UNION SELECT id FROM concepts WHERE status = 'active'
                          UNION SELECT id FROM documents
                      )){scope_sql}""",
                scope_params,
            ).fetchall()
            if invalid:
                stats["removed_dangling_or_selfloop"] = len(invalid)
                conn.executemany("DELETE FROM relations WHERE id = ?", [(r["id"],) for r in invalid])
                for r in invalid:
                    if r["block_id"]:
                        touched_blocks.add(str(r["block_id"]))
                    touched_objs.add(str(r["source_id"]))
                    touched_objs.add(str(r["target_id"]))

            _run_dedup_and_canonical(conn, stats, touched_blocks, touched_objs, scope_sql, scope_params)

            decisions = conn.execute(
                f"SELECT block_key, source_id, relation_type, target_id, edge_status FROM relation_decisions WHERE 1 = 1{scope_sql}",
                scope_params,
            ).fetchall()
            for d in decisions:
                cur = conn.execute(
                    """UPDATE relations SET edge_status = ?
                       WHERE COALESCE(block_id, '') = ? AND source_id = ? AND relation_type = ? AND target_id = ?
                         AND edge_status != ?""",
                    (
                        d["edge_status"],
                        d["block_key"],
                        d["source_id"],
                        d["relation_type"],
                        d["target_id"],
                        d["edge_status"],
                    ),
                )
                n = int(cur.rowcount or 0)
                if n > 0:
                    stats["applied_decisions"] += n
                    touched_objs.add(str(d["source_id"]))
                    touched_objs.add(str(d["target_id"]))
                    if d["block_key"]:
                        touched_blocks.add(str(d["block_key"]))

            pending_codes = tuple(sorted(PENDING_RELATION_TYPES))
            if auto_confirm and pending_codes:
                pph = _placeholders(len(pending_codes))
                active_triples: set[tuple[str, str, str]] = set()
                for r in conn.execute(
                    f"SELECT DISTINCT source_id, relation_type, target_id FROM relations WHERE edge_status = 'active' AND relation_type IN ({pph})",
                    pending_codes,
                ):
                    cs, ct = canonical_pair(r["relation_type"], r["source_id"], r["target_id"])
                    active_triples.add((cs, r["relation_type"], ct))

                manual_holds = {
                    (r["block_key"], r["source_id"], r["relation_type"], r["target_id"])
                    for r in conn.execute(
                        "SELECT block_key, source_id, relation_type, target_id FROM relation_decisions WHERE edge_status = 'pending'"
                    )
                }

                doc_counts: dict[tuple[str, str, str], int] = {}
                for r in conn.execute(
                    f"""SELECT r.source_id AS s, r.relation_type AS rt, r.target_id AS t,
                               COUNT(DISTINCT b.document_id) AS cnt
                        FROM relations r LEFT JOIN blocks b ON b.id = r.block_id
                        WHERE r.edge_status IN ('active', 'pending') AND r.relation_type IN ({pph})
                        GROUP BY r.source_id, r.relation_type, r.target_id""",
                    pending_codes,
                ):
                    cs, ct = canonical_pair(r["rt"], r["s"], r["t"])
                    doc_counts[(cs, r["rt"], ct)] = int(r["cnt"] or 0)

                candidates = conn.execute(
                    f"""SELECT id, source_id, relation_type, target_id, confidence, block_id
                        FROM relations WHERE edge_status = 'pending' AND relation_type IN ({pph})
                        ORDER BY confidence DESC, id""",
                    pending_codes,
                ).fetchall()

                limit_n = max(0, int(max_promotions))
                min_docs = max(1, int(min_documents))
                min_conf = float(min_confidence)
                block_doc_cache: dict[str, str] = {}
                promoted_count = 0
                for row in candidates:
                    rtype = row["relation_type"]
                    cs, ct = canonical_pair(rtype, row["source_id"], row["target_id"])
                    triple = (cs, rtype, ct)
                    bk = str(row["block_id"] or "")
                    if (bk, cs, rtype, ct) in manual_holds:
                        continue
                    already_active = triple in active_triples
                    corroborated = doc_counts.get(triple, 0) >= min_docs and float(row["confidence"] or 0.0) >= min_conf
                    if not (already_active or corroborated):
                        continue
                    if promoted_count >= limit_n:
                        stats["promotions_capped"] = True
                        break
                    cur = conn.execute(
                        "UPDATE relations SET edge_status = 'active' WHERE id = ? AND edge_status = 'pending'",
                        (row["id"],),
                    )
                    if not cur.rowcount:
                        continue
                    promoted_count += 1
                    if already_active:
                        stats["absorbed_into_active"] += 1
                    else:
                        stats["corroborated_promoted"] += 1
                    touched_objs.add(cs)
                    touched_objs.add(ct)
                    if bk:
                        if bk not in block_doc_cache:
                            b_row = conn.execute("SELECT document_id FROM blocks WHERE id = ?", (bk,)).fetchone()
                            block_doc_cache[bk] = str(b_row["document_id"]) if b_row and b_row["document_id"] else ""
                        if block_doc_cache[bk]:
                            touched_blocks.add(bk)

            stats["promoted_pending"] = stats["absorbed_into_active"] + stats["corroborated_promoted"]
            stats["remaining_pending"] = int(
                conn.execute("SELECT COUNT(*) FROM relations WHERE edge_status = 'pending'").fetchone()[0]
            )

            doc_ids_from_blocks: set[str] = set()
            for bkid in sorted(touched_blocks):
                b_row = conn.execute("SELECT document_id FROM blocks WHERE id = ?", (bkid,)).fetchone()
                if b_row and b_row["document_id"]:
                    doc_ids_from_blocks.add(str(b_row["document_id"]))
            view_doc_ids, view_prev_objects = _collect_view_targets(conn, doc_ids_from_blocks, touched_objs)
        except Exception:
            conn.execute("ROLLBACK TO SAVEPOINT relation_digest_sp")
            conn.execute("RELEASE SAVEPOINT relation_digest_sp")
            raise

        if dry_run:
            conn.execute("ROLLBACK TO SAVEPOINT relation_digest_sp")
            conn.execute("RELEASE SAVEPOINT relation_digest_sp")
            if touched_out is not None:
                touched_out["document_ids"] = []
                touched_out["previous_objects"] = []
            return stats

        conn.execute("RELEASE SAVEPOINT relation_digest_sp")

    if touched_out is not None:
        touched_out["document_ids"] = view_doc_ids
        touched_out["previous_objects"] = view_prev_objects

    if materialize and view_doc_ids:
        try:
            from sidecar.semantic.materializer import materialize_documents

            materialize_documents(store, set(view_doc_ids), previous_objects=view_prev_objects)
            stats["materialized_documents"] = len(view_doc_ids)
        except Exception as exc:
            log_exception("[semantic/digest] materialize after digest failed", exc, level="warning", logger=logger)

    if not dry_run:
        summary = dict(stats)
        summary["ran_at"] = datetime.now(UTC).isoformat()
        summary["auto_confirm"] = bool(auto_confirm)
        summary["min_documents"] = int(min_documents)
        summary["min_confidence"] = float(min_confidence)
        try:
            with store.connect() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO schema_meta(key, value) VALUES(?, ?)",
                    (LAST_RUN_META_KEY, json.dumps(summary, ensure_ascii=False)),
                )
        except sqlite3.Error as exc:
            log_exception("[semantic/digest] persist last run summary failed", exc, level="debug", logger=logger)

    return stats


def load_last_digest_summary(store) -> dict[str, Any] | None:
    if not store.path.exists():
        return None
    try:
        with store.connect() as conn:
            row = conn.execute("SELECT value FROM schema_meta WHERE key = ?", (LAST_RUN_META_KEY,)).fetchone()
        if not row:
            return None
        data = json.loads(row["value"] or "{}")
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def run_relation_digest_if_due(workspace: str | None, *, interval_seconds: float = 60.0) -> bool:
    if not workspace or not bool(getattr(config, "relation_digest_enabled", True)):
        return False
    from sidecar.semantic.store import SemanticStore

    store = SemanticStore(workspace)
    if not store.path.exists():
        return False
    key = str(store.path.resolve())
    now = time.monotonic()
    with _AUTO_LOCK:
        last = _AUTO_LAST_RUN.get(key)
        if last is not None and (now - last) < max(0.0, float(interval_seconds)):
            return False
        _AUTO_LAST_RUN[key] = now

    try:
        digest_relations(
            store,
            auto_confirm=True,
            min_documents=int(getattr(config, "relation_digest_min_documents", 2)),
            min_confidence=float(getattr(config, "relation_digest_min_confidence", 0.6)),
            materialize=True,
        )
        return True
    except Exception as exc:
        log_exception("[semantic/digest] background relation digest failed", exc, level="warning", logger=logger)
        return False
