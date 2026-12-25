from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from sidecar import chat_store
from sidecar.rag.chat_context import build_limited_history, compress_history_text

from config import config


def _long_markdown(char_count: int) -> str:
    return "## 长回答\n\n" + ("这是用于测试压缩的正文段落。\n\n" * (char_count // 14))[:char_count]


def test_append_list_get_rename_delete(tmp_path: Path) -> None:
    workspace = str(tmp_path)
    saved = chat_store.append_message(workspace, {"role": "user", "content": "什么是向量检索？"})

    assert saved["success"] is True
    conversation_id = saved["conversation_id"]
    assert conversation_id.startswith("chat_")
    assert saved["conversation"]["title"] == "什么是向量检索？"
    assert (tmp_path / ".noteai" / "chat" / "chat.db").is_file()

    replied = chat_store.append_message(
        workspace,
        {
            "conversation_id": conversation_id,
            "role": "assistant",
            "content": "向量检索通过嵌入相似度召回 [1]。",
            "citations": [{"index": 1, "file_path": "Notes/a.md"}],
            "citation_quality": {"level": "focused", "source_count": 1},
            "suggestions": ["展开讲讲"],
        },
    )
    assert replied["success"] is True
    assert replied["message"]["seq"] == 2
    assert replied["conversation"]["message_count"] == 2

    listed = chat_store.list_conversations(workspace)
    assert listed["success"] is True
    assert listed["limit"] == 100
    assert listed["total"] == 1
    assert listed["conversations"][0]["id"] == conversation_id

    fetched = chat_store.get_conversation(workspace, {"id": conversation_id})
    assert fetched["success"] is True
    assert [m["role"] for m in fetched["messages"]] == ["user", "assistant"]
    assert fetched["messages"][1]["citations"][0]["file_path"] == "Notes/a.md"
    assert fetched["messages"][1]["suggestions"] == ["展开讲讲"]
    assert fetched["has_more"] is False

    renamed = chat_store.rename_conversation(workspace, {"id": conversation_id, "title": "向量检索入门"})
    assert renamed["success"] is True
    assert renamed["conversation"]["title"] == "向量检索入门"
    assert renamed["conversation"]["title_source"] == "user"

    assert saved["conversation"]["pinned"] is False
    pinned = chat_store.set_conversation_pinned(workspace, {"id": conversation_id, "pinned": True})
    assert pinned["success"] is True and pinned["conversation"]["pinned"] is True
    toggled = chat_store.set_conversation_pinned(workspace, {"id": conversation_id})
    assert toggled["conversation"]["pinned"] is False
    assert chat_store.set_conversation_pinned(workspace, {"id": "missing", "pinned": True})["success"] is False

    deleted = chat_store.delete_conversation(workspace, {"id": conversation_id})
    assert deleted == {"success": True, "deleted": True}
    assert chat_store.list_conversations(workspace)["total"] == 0
    assert chat_store.get_conversation(workspace, {"id": conversation_id})["success"] is False


def test_large_message_is_zlib_compressed_and_roundtrips(tmp_path: Path) -> None:
    workspace = str(tmp_path)
    content = _long_markdown(chat_store.COMPRESS_THRESHOLD_BYTES + 3000)
    saved = chat_store.append_message(workspace, {"role": "user", "content": "长问题"})
    conversation_id = saved["conversation_id"]
    appended = chat_store.append_message(
        workspace,
        {"conversation_id": conversation_id, "role": "assistant", "content": content},
    )
    assert appended["success"] is True
    assert appended["message"]["compressed"] is True

    fetched = chat_store.get_conversation(workspace, {"id": conversation_id})
    assistant_message = fetched["messages"][-1]
    assert assistant_message["compressed"] is True
    assert assistant_message["content"] == content

    # 磁盘里确实是压缩存储
    conn = chat_store._connect(workspace)
    try:
        row = conn.execute(
            "SELECT content, content_z, content_encoding FROM messages WHERE conversation_id = ? AND role = 'assistant'",
            (conversation_id,),
        ).fetchone()
    finally:
        conn.close()
    assert row["content_encoding"] == "zlib"
    assert row["content"] == ""
    assert row["content_z"] is not None


def test_default_limit_is_100_and_prunes_oldest(tmp_path: Path) -> None:
    workspace = str(tmp_path)
    ids = []
    for index in range(chat_store.MAX_CONVERSATIONS + 2):
        res = chat_store.append_message(workspace, {"role": "user", "content": f"问题 {index}"})
        ids.append(res["conversation_id"])
        if res["pruned"]:
            assert index >= chat_store.MAX_CONVERSATIONS

    listed = chat_store.list_conversations(workspace)
    assert listed["total"] == 100
    assert len(listed["conversations"]) == 100
    assert listed["conversations"][0]["id"] == ids[-1]
    assert listed["conversations"][-1]["id"] == ids[2]
    assert chat_store.get_conversation(workspace, {"id": ids[0]})["success"] is False


def test_pinned_conversations_are_excluded_from_pruning_and_sorted_first(tmp_path: Path) -> None:
    workspace = str(tmp_path)
    pinned_id = chat_store.append_message(workspace, {"role": "user", "content": "置顶问题"})["conversation_id"]
    assert chat_store.set_conversation_pinned(workspace, {"id": pinned_id, "pinned": True})["success"]

    ids = []
    for index in range(chat_store.MAX_CONVERSATIONS + 2):
        res = chat_store.append_message(workspace, {"role": "user", "content": f"问题 {index}"})
        ids.append(res["conversation_id"])

    # 置顶对话不参与淘汰；未置顶仍最多保留 100 条
    assert chat_store.get_conversation(workspace, {"id": pinned_id})["success"] is True
    assert chat_store.get_conversation(workspace, {"id": ids[0]})["success"] is False
    listed = chat_store.list_conversations(workspace)
    assert listed["total"] == chat_store.MAX_CONVERSATIONS + 1
    assert listed["limit"] == chat_store.MAX_CONVERSATIONS + 1
    assert listed["conversations"][0]["id"] == pinned_id
    assert listed["conversations"][0]["pinned"] is True
    assert len(listed["conversations"]) == chat_store.MAX_CONVERSATIONS + 1

    explicit = chat_store.list_conversations(workspace, {"limit": 5})
    assert len(explicit["conversations"]) == 5
    assert explicit["has_more"] is True
    assert explicit["conversations"][0]["id"] == pinned_id


def test_legacy_schema_gets_pinned_column_migrated(tmp_path: Path) -> None:
    import sqlite3

    workspace = str(tmp_path)
    path = chat_store.db_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        CREATE TABLE conversations (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, title_source TEXT NOT NULL DEFAULT 'auto',
            created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
            message_count INTEGER NOT NULL DEFAULT 0, preview TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE messages (
            id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, seq INTEGER NOT NULL, role TEXT NOT NULL,
            content TEXT NOT NULL DEFAULT '', content_z BLOB, content_encoding TEXT NOT NULL DEFAULT 'plain',
            content_chars INTEGER NOT NULL DEFAULT 0, citations_json TEXT, citation_quality_json TEXT,
            suggestions_json TEXT, created_at INTEGER NOT NULL, UNIQUE(conversation_id, seq)
        );
        INSERT INTO conversations(id, title, created_at, updated_at) VALUES('chat_old', '旧对话', 1, 1);
        """
    )
    conn.commit()
    conn.close()

    listed = chat_store.list_conversations(workspace)
    assert listed["total"] == 1
    assert listed["conversations"][0]["pinned"] is False


def test_pagination_before_seq_returns_older_messages(tmp_path: Path) -> None:
    workspace = str(tmp_path)
    conversation_id = chat_store.append_message(workspace, {"role": "user", "content": "q0"})["conversation_id"]
    for index in range(1, 8):
        chat_store.append_message(
            workspace,
            {
                "conversation_id": conversation_id,
                "role": "user" if index % 2 == 0 else "assistant",
                "content": f"m{index}",
            },
        )

    latest = chat_store.get_conversation(workspace, {"id": conversation_id, "limit": 3})
    assert [m["seq"] for m in latest["messages"]] == [6, 7, 8]
    assert latest["has_more"] is True
    assert latest["oldest_seq"] == 6

    older = chat_store.get_conversation(workspace, {"id": conversation_id, "limit": 3, "before_seq": 6})
    assert [m["seq"] for m in older["messages"]] == [3, 4, 5]
    assert older["has_more"] is True
    assert older["oldest_seq"] == 3


def test_workspace_isolation(tmp_path: Path) -> None:
    ws1 = tmp_path / "ws1"
    ws2 = tmp_path / "ws2"
    ws1.mkdir()
    ws2.mkdir()
    chat_store.append_message(str(ws1), {"role": "user", "content": "ws1 q"})
    assert chat_store.list_conversations(str(ws1))["total"] == 1
    assert chat_store.list_conversations(str(ws2))["total"] == 0


def test_chat_store_rpc_handlers_use_workspace(tmp_path: Path, monkeypatch) -> None:
    from sidecar.handlers.rag_handler import RagHandler

    monkeypatch.setattr(config, "workspace_path", str(tmp_path))
    handler = RagHandler(
        SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _send_response=lambda resp: None,
        )
    )
    saved = handler._chat_message_append({"role": "user", "content": "问题"})
    assert saved["success"] is True
    cid = saved["conversation_id"]
    assert handler._chat_conversation_list({})["total"] == 1
    assert handler._chat_conversation_get({"id": cid})["conversation"]["id"] == cid
    assert handler._chat_conversation_rename({"id": cid, "title": "新标题"})["conversation"]["title"] == "新标题"
    assert handler._chat_conversation_pin({"id": cid, "pinned": True})["conversation"]["pinned"] is True
    assert handler._chat_conversation_delete({"id": cid})["deleted"] is True


def test_limited_history_auto_compresses_long_answer_into_budget() -> None:
    long_answer = "开头结论：" + ("甲" * 5000) + "【中间唯一标记】" + ("乙" * 1000) + "结尾补充"
    history = [
        {"role": "user", "content": "请详细解释"},
        {"role": "assistant", "content": long_answer},
    ]

    result = build_limited_history(history)

    assert len(result) <= 5000
    assert "开头结论" in result
    assert "结尾补充" in result
    assert "【中间唯一标记】" not in result
    assert "…" in result
    assert len(compress_history_text("abcdefghij", 5)) <= 5


def test_limited_history_keeps_newest_and_respects_limits() -> None:
    history = [{"role": "user", "content": f"message-{i}"} for i in range(10)]

    result = build_limited_history(history, max_total_chars=120)

    assert len(result) <= 120
    assert "message-9" in result
    assert "message-0" not in result
