"""工作区级 AI 对话历史存储（SQLite + WAL）。

位置：``<workspace>/.noteai/chat/chat.db``
- 默认最多保留 100 个对话，超出按 updated_at 淘汰最旧记录（级联删除消息）；
  置顶（pinned）对话不参与淘汰、不占 100 条额度，列表排序置顶优先。
- 单条消息原始 Markdown 始终保留；超过 ``COMPRESS_THRESHOLD_BYTES`` 时使用
  zlib 无损压缩存盘，读取时透明解压。
- 对话按工作区隔离，不参与文件树、索引、链接图等知识库流程。
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
import zlib
from pathlib import Path
from typing import Any

from config.settings import WORKSPACE_APP_FOLDER
from utils.logger import logger

DB_FILENAME = "chat.db"
SCHEMA_VERSION = 3
MAX_CONVERSATIONS = 100
COMPRESS_THRESHOLD_BYTES = 16 * 1024
TITLE_MAX_CHARS = 40
PREVIEW_MAX_CHARS = 160
DEFAULT_PAGE_SIZE = 200
MAX_PAGE_SIZE = 1000

_conversation_id_re = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_store_lock = threading.RLock()
_last_timestamp_ms = 0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    title_source TEXT NOT NULL DEFAULT 'auto',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    message_count INTEGER NOT NULL DEFAULT 0,
    preview TEXT NOT NULL DEFAULT '',
    pinned INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    content_z BLOB,
    content_encoding TEXT NOT NULL DEFAULT 'plain',
    content_chars INTEGER NOT NULL DEFAULT 0,
    citations_json TEXT,
    citation_quality_json TEXT,
    suggestions_json TEXT,
    trace_id TEXT,
    created_at INTEGER NOT NULL,
    FOREIGN KEY(conversation_id) REFERENCES conversations(id) ON DELETE CASCADE,
    UNIQUE(conversation_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_conv_updated ON conversations(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_msg_conv_seq ON messages(conversation_id, seq);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def _now_ms() -> int:
    global _last_timestamp_ms
    with _store_lock:
        now = int(time.time() * 1000)
        if now <= _last_timestamp_ms:
            now = _last_timestamp_ms + 1
        _last_timestamp_ms = now
        return now


def db_path(workspace: str) -> Path:
    return Path(workspace) / WORKSPACE_APP_FOLDER / "chat" / DB_FILENAME


def _connect(workspace: str) -> sqlite3.Connection:
    path = db_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.executescript(_SCHEMA)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(conversations)")}
    if "pinned" not in columns:
        conn.execute("ALTER TABLE conversations ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
        conn.commit()
    message_columns = {row["name"] for row in conn.execute("PRAGMA table_info(messages)")}
    if "trace_id" not in message_columns:
        conn.execute("ALTER TABLE messages ADD COLUMN trace_id TEXT")
        conn.commit()
    conn.execute(
        "INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    return conn


def _collapse(text: str) -> str:
    return " ".join(str(text or "").split())


def _derive_title(messages_text: str) -> str:
    text = _collapse(messages_text)
    if not text:
        return "新对话"
    if len(text) > TITLE_MAX_CHARS:
        return text[:TITLE_MAX_CHARS].rstrip() + "…"
    return text


def _make_preview(text: str) -> str:
    clean = _collapse(text)
    if len(clean) > PREVIEW_MAX_CHARS:
        return clean[:PREVIEW_MAX_CHARS].rstrip() + "…"
    return clean


def _normalize_conversation_id(raw: Any) -> str:
    value = str(raw or "").strip()
    if value and _conversation_id_re.match(value):
        return value
    return f"chat_{uuid.uuid4().hex[:12]}"


def _encode_content(content: str) -> tuple[str, bytes | None, str, int]:
    raw = (content or "").encode("utf-8")
    if len(raw) > COMPRESS_THRESHOLD_BYTES:
        return "", zlib.compress(raw, level=6), "zlib", len(raw)
    return content or "", None, "plain", len(raw)


def _decode_content(row: sqlite3.Row) -> str:
    encoding = row["content_encoding"]
    if encoding == "zlib" and row["content_z"] is not None:
        try:
            blob = row["content_z"]
            if isinstance(blob, memoryview):
                blob = blob.tobytes()
            return zlib.decompress(blob).decode("utf-8", errors="replace")
        except (zlib.error, OSError, ValueError) as e:
            logger.warning(f"[chat_store] failed to decompress message {row['id']}: {e}")
            return ""
    return str(row["content"] or "")


def _row_summary(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "created_at": int(row["created_at"] or 0),
        "updated_at": int(row["updated_at"] or 0),
        "message_count": int(row["message_count"] or 0),
        "preview": row["preview"] or "",
        "title_source": row["title_source"] or "auto",
        "pinned": bool(row["pinned"]),
    }


def _normalize_json_field(value: Any, *, max_items: int | None = None) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, list) and max_items is not None:
        value = value[:max_items]
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return None


def _load_conversation(conn: sqlite3.Connection, conversation_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()


def append_message(workspace: str, payload: dict[str, Any]) -> dict[str, Any]:
    """原子追加一条消息；会话不存在时自动创建并生成标题。"""
    if not isinstance(payload, dict):
        return {"success": False, "message": "参数无效"}
    role = str(payload.get("role") or "user").strip().lower()
    if role not in {"user", "assistant", "system"}:
        return {"success": False, "message": "消息角色无效"}
    raw_content = payload.get("content")
    if raw_content is None:
        raw_content = ""
    content = raw_content if isinstance(raw_content, str) else str(raw_content)
    content_chars = len(content)
    if not content and role != "user":
        return {"success": False, "message": "消息内容为空"}

    conversation_id = _normalize_conversation_id(payload.get("conversation_id"))
    created_at = _now_ms()
    message_id = f"msg_{uuid.uuid4().hex[:16]}"
    stored_content, content_z, encoding, content_bytes = _encode_content(content)
    preview = _make_preview(content)

    citations_json = _normalize_json_field(payload.get("citations"), max_items=50) if role == "assistant" else None
    quality_json = (
        _normalize_json_field(payload.get("citation_quality"))
        if role == "assistant" and isinstance(payload.get("citation_quality"), dict)
        else None
    )
    suggestions_json = _normalize_json_field(payload.get("suggestions"), max_items=3) if role == "assistant" else None
    trace_id: str | None = str(payload.get("trace_id") or "").strip()[:128] if role == "assistant" else ""
    trace_id = trace_id or None

    with _store_lock:
        try:
            conn = _connect(workspace)
        except Exception as e:
            logger.error(f"[chat_store] open db failed: {e}")
            return {"success": False, "message": f"打开对话存储失败：{e}"}
        try:
            with conn:
                existing = _load_conversation(conn, conversation_id)
                if existing is None:
                    title = _derive_title(content if role == "user" else "")
                    conn.execute(
                        "INSERT INTO conversations(id, title, title_source, created_at, updated_at, message_count, preview)"
                        " VALUES(?, ?, 'auto', ?, ?, 0, '')",
                        (conversation_id, title, created_at, created_at),
                    )
                    existing = _load_conversation(conn, conversation_id)
                next_seq = int(
                    conn.execute(
                        "SELECT COALESCE(MAX(seq), 0) + 1 FROM messages WHERE conversation_id = ?",
                        (conversation_id,),
                    ).fetchone()[0]
                )
                conn.execute(
                    "INSERT INTO messages("
                    "id, conversation_id, seq, role, content, content_z, content_encoding, content_chars,"
                    " citations_json, citation_quality_json, suggestions_json, trace_id, created_at"
                    ") VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        message_id,
                        conversation_id,
                        next_seq,
                        role,
                        stored_content,
                        content_z,
                        encoding,
                        content_chars,
                        citations_json,
                        quality_json,
                        suggestions_json,
                        trace_id,
                        created_at,
                    ),
                )
                if role == "assistant" or role == "user":
                    conn.execute(
                        "UPDATE conversations SET message_count = message_count + 1, updated_at = ?, preview = ? WHERE id = ?",
                        (created_at, preview, conversation_id),
                    )
                else:
                    conn.execute(
                        "UPDATE conversations SET message_count = message_count + 1, updated_at = ? WHERE id = ?",
                        (created_at, conversation_id),
                    )

                cursor = conn.execute(
                    "DELETE FROM conversations WHERE id IN ("
                    " SELECT id FROM conversations WHERE pinned = 0"
                    " ORDER BY updated_at DESC, created_at DESC LIMIT -1 OFFSET ?"
                    ")",
                    (MAX_CONVERSATIONS,),
                )
                pruned = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0

                row = _load_conversation(conn, conversation_id)
                if row is None:
                    return {"success": False, "message": "对话已被清理"}
                summary = _row_summary(row)
        except sqlite3.Error as e:
            logger.error(f"[chat_store] append failed: {e}")
            return {"success": False, "message": f"保存对话失败：{e}"}
        finally:
            conn.close()

    return {
        "success": True,
        "conversation_id": conversation_id,
        "conversation": summary,
        "pruned": pruned,
        "message": {
            "id": message_id,
            "seq": next_seq,
            "role": role,
            "compressed": encoding == "zlib",
            "bytes": content_bytes,
            "chars": content_chars,
            "created_at": created_at,
        },
    }


def list_conversations(workspace: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    params = params or {}
    try:
        offset = max(0, int(params.get("offset") or 0))
    except (TypeError, ValueError):
        offset = 0

    with _store_lock:
        try:
            conn = _connect(workspace)
        except Exception as e:
            logger.error(f"[chat_store] open db failed: {e}")
            return {"success": False, "message": f"打开对话存储失败：{e}"}
        try:
            pinned_row = conn.execute("SELECT COUNT(*) AS c FROM conversations WHERE pinned = 1").fetchone()
            pinned_count = int(pinned_row["c"]) if pinned_row is not None else 0
            capacity = MAX_CONVERSATIONS + pinned_count
            try:
                raw_limit = params.get("limit")
                raw_limit = params.get("limit")
                if raw_limit not in (None, "") and isinstance(raw_limit, (int, str)):
                    limit = int(raw_limit)
                else:
                    limit = 0
            except (TypeError, ValueError):
                limit = 0
            limit = capacity if limit <= 0 else limit
            limit = max(1, min(limit, MAX_PAGE_SIZE))
            total = int(conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0])
            rows = conn.execute(
                "SELECT * FROM conversations ORDER BY pinned DESC, updated_at DESC, created_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            summaries = [_row_summary(row) for row in rows]
        except sqlite3.Error as e:
            logger.error(f"[chat_store] list failed: {e}")
            return {"success": False, "message": f"读取对话列表失败：{e}"}
        finally:
            conn.close()

    return {
        "success": True,
        "conversations": summaries,
        "total": total,
        "limit": capacity,
        "offset": offset,
        "has_more": offset + len(summaries) < total,
    }


def get_conversation(workspace: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    params = params or {}
    conversation_id = str(params.get("id") or "").strip()
    if not conversation_id:
        return {"success": False, "message": "对话 ID 无效"}
    try:
        limit = int(params.get("limit") or DEFAULT_PAGE_SIZE)
    except (TypeError, ValueError):
        limit = DEFAULT_PAGE_SIZE
    limit = max(1, min(limit, MAX_PAGE_SIZE))
    before_seq = params.get("before_seq")
    try:
        before_seq_int = int(before_seq) if before_seq is not None and before_seq != "" else None
    except (TypeError, ValueError):
        before_seq_int = None

    with _store_lock:
        try:
            conn = _connect(workspace)
        except Exception as e:
            logger.error(f"[chat_store] open db failed: {e}")
            return {"success": False, "message": f"打开对话存储失败：{e}"}
        try:
            conv_row = _load_conversation(conn, conversation_id)
            if conv_row is None:
                return {"success": False, "message": "对话不存在或已被清理"}
            if before_seq_int is not None:
                rows = conn.execute(
                    "SELECT * FROM messages WHERE conversation_id = ? AND seq < ? ORDER BY seq DESC LIMIT ?",
                    (conversation_id, before_seq_int, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM messages WHERE conversation_id = ? ORDER BY seq DESC LIMIT ?",
                    (conversation_id, limit),
                ).fetchall()
            has_older_row = None
            if rows:
                oldest_seq = int(rows[-1]["seq"])
                has_older_row = conn.execute(
                    "SELECT 1 FROM messages WHERE conversation_id = ? AND seq < ? LIMIT 1",
                    (conversation_id, oldest_seq),
                ).fetchone()
            rows = list(reversed(rows))
            messages: list[dict[str, Any]] = []
            for row in rows:
                item: dict[str, Any] = {
                    "id": row["id"],
                    "seq": int(row["seq"]),
                    "role": row["role"],
                    "content": _decode_content(row),
                    "created_at": int(row["created_at"] or 0),
                }
                if row["content_encoding"] == "zlib":
                    item["compressed"] = True
                if row["citations_json"]:
                    try:
                        item["citations"] = json.loads(row["citations_json"])
                    except (json.JSONDecodeError, ValueError):
                        pass
                if row["citation_quality_json"]:
                    try:
                        item["citation_quality"] = json.loads(row["citation_quality_json"])
                    except (json.JSONDecodeError, ValueError):
                        pass
                if row["suggestions_json"]:
                    try:
                        item["suggestions"] = json.loads(row["suggestions_json"])
                    except (json.JSONDecodeError, ValueError):
                        pass
                if row["trace_id"]:
                    item["trace_id"] = str(row["trace_id"])
                messages.append(item)
            summary = _row_summary(conv_row)
        except sqlite3.Error as e:
            logger.error(f"[chat_store] get failed: {e}")
            return {"success": False, "message": f"读取对话失败：{e}"}
        finally:
            conn.close()

    return {
        "success": True,
        "conversation": summary,
        "messages": messages,
        "has_more": bool(has_older_row),
        "oldest_seq": int(messages[0]["seq"]) if messages else None,
    }


def rename_conversation(workspace: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    params = params or {}
    conversation_id = str(params.get("id") or "").strip()
    title = _collapse(str(params.get("title") or ""))
    if not conversation_id:
        return {"success": False, "message": "对话 ID 无效"}
    if not title:
        return {"success": False, "message": "标题不能为空"}
    if len(title) > 80:
        title = title[:80].rstrip() + "…"

    with _store_lock:
        try:
            conn = _connect(workspace)
        except Exception as e:
            return {"success": False, "message": f"打开对话存储失败：{e}"}
        try:
            with conn:
                cursor = conn.execute(
                    "UPDATE conversations SET title = ?, title_source = 'user' WHERE id = ?",
                    (title, conversation_id),
                )
                if cursor.rowcount <= 0:
                    return {"success": False, "message": "对话不存在"}
                row = _load_conversation(conn, conversation_id)
                summary = _row_summary(row) if row else None
        except sqlite3.Error as e:
            logger.error(f"[chat_store] rename failed: {e}")
            return {"success": False, "message": f"重命名失败：{e}"}
        finally:
            conn.close()

    return {"success": True, "conversation": summary}


def set_conversation_pinned(workspace: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    params = params or {}
    conversation_id = str(params.get("id") or "").strip()
    if not conversation_id:
        return {"success": False, "message": "对话 ID 无效"}
    pinned_raw = params.get("pinned")
    with _store_lock:
        try:
            conn = _connect(workspace)
        except Exception as e:
            return {"success": False, "message": f"打开对话存储失败：{e}"}
        try:
            with conn:
                row = _load_conversation(conn, conversation_id)
                if row is None:
                    return {"success": False, "message": "对话不存在"}
                if pinned_raw is None:
                    pinned = 0 if row["pinned"] else 1
                else:
                    pinned = 1 if bool(pinned_raw) else 0
                conn.execute(
                    "UPDATE conversations SET pinned = ? WHERE id = ?",
                    (pinned, conversation_id),
                )
                updated = _load_conversation(conn, conversation_id)
                summary = _row_summary(updated) if updated else None
        except sqlite3.Error as e:
            logger.error(f"[chat_store] pin failed: {e}")
            return {"success": False, "message": f"更新置顶失败：{e}"}
        finally:
            conn.close()
    return {"success": True, "conversation": summary}


def delete_conversation(workspace: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    params = params or {}
    conversation_id = str(params.get("id") or "").strip()
    if not conversation_id:
        return {"success": False, "message": "对话 ID 无效"}
    with _store_lock:
        try:
            conn = _connect(workspace)
        except Exception as e:
            return {"success": False, "message": f"打开对话存储失败：{e}"}
        try:
            with conn:
                cursor = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
                deleted = cursor.rowcount > 0
        except sqlite3.Error as e:
            logger.error(f"[chat_store] delete failed: {e}")
            return {"success": False, "message": f"删除失败：{e}"}
        finally:
            conn.close()
    return {"success": True, "deleted": deleted}
