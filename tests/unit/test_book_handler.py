"""单元测试：BookHandler 的 RPC 路由与各 book_* 方法。"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from sidecar.books import chat, pipeline, review, store
from sidecar.handlers.base import NO_WORKSPACE_MESSAGE
from sidecar.handlers.book_handler import BookHandler

from config import config

EXPECTED_ROUTES = {
    "book_list",
    "book_get",
    "book_chapter",
    "book_create",
    "book_outline_generate",
    "book_outline_save",
    "book_generate_all",
    "book_generate_chapter",
    "book_cancel_generation",
    "book_status",
    "book_review",
    "book_publish",
    "book_chat",
    "book_export_markdown",
}


class FakeRouter:
    def __init__(self) -> None:
        self.routes: dict[str, object] = {}

    def register(self, name: str, handler, **_kwargs) -> None:
        self.routes[name] = handler


@pytest.fixture
def ctx(tmp_path: Path, monkeypatch):
    ws = tmp_path / "ws"
    (ws / "Notes" / "AI").mkdir(parents=True)
    (ws / "Notes" / "AI" / "rag.md").write_text("# RAG\n\n混合检索结合向量与关键词。\n", encoding="utf-8")
    monkeypatch.setattr(config, "workspace_path", str(ws))
    monkeypatch.setattr(config, "rag_enabled", True)
    monkeypatch.setattr(config, "ai_chat_enabled", True)

    events: list[dict] = []
    progress: list[tuple[str, float, str]] = []
    tasks: dict[str, object] = {}
    started: list[dict] = []

    def start_task(task_name, target, args=(), kwargs=None, kind="task", label=None):
        if task_name in tasks:
            return False
        tasks[task_name] = target
        started.append({"name": task_name, "kind": kind, "label": label, "args": args, "kwargs": kwargs})
        return True

    server = SimpleNamespace(
        _ctx=SimpleNamespace(config=config, logger=None),
        _send_response=lambda resp: events.append(resp),
        _send_progress=lambda element_id, pct, message: progress.append((element_id, pct, message)),
        _start_task=start_task,
    )
    handler = BookHandler(server)
    book = store.create_book(ws, title="测试书", target_words=6000)
    book_id = book["id"]
    book_dir = ws / "books" / book_id

    yield SimpleNamespace(
        ws=ws,
        handler=handler,
        server=server,
        events=events,
        progress=progress,
        tasks=tasks,
        started=started,
        book_id=book_id,
        book_dir=book_dir,
    )

    with pipeline._CANCEL_LOCK:
        pipeline._RUNNING.discard(book_id)
        pipeline._CANCEL_EVENTS.pop(book_id, None)
    with chat._GATE_GUARD:
        for key in list(chat._GATE_LOCKS):
            if key.startswith(str(ws) + "|"):
                chat._GATE_LOCKS.pop(key, None)


def _seed_chapters(book_dir: Path) -> None:
    (book_dir / "chapters").mkdir(parents=True, exist_ok=True)
    (book_dir / "chapters" / "001-c01.md").write_text(
        "---\nbook_id: x\nchapter_id: c01\norder: 1\ntitle: 第一章\nstatus: draft\n---\n\n# 第一章\n\n正文一",
        encoding="utf-8",
    )
    (book_dir / "chapters" / "002-c02.md").write_text(
        "---\nbook_id: x\nchapter_id: c02\norder: 2\ntitle: 第二章\nstatus: draft\n---\n\n# 第二章\n\n正文二",
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# 路由与工具方法
# ---------------------------------------------------------------------------


def test_register_routes_covers_all_book_methods() -> None:
    router = FakeRouter()
    server = SimpleNamespace(_ctx=SimpleNamespace(config=config, logger=None))
    BookHandler(server).register_routes(router)
    assert set(router.routes) == EXPECTED_ROUTES


def test_parse_source_scope_normalizes_input() -> None:
    parse = BookHandler._parse_source_scope
    assert parse(None) == {"topics": [], "tags": [], "files": [], "use_surveys": True}
    assert parse("bad") == {"topics": [], "tags": [], "files": [], "use_surveys": True}
    assert parse({"topics": [" AI ", "", 3], "tags": ["#t"], "files": "x", "use_surveys": False}) == {
        "topics": ["AI", "3"],
        "tags": ["#t"],
        "files": [],
        "use_surveys": False,
    }


def test_progress_callback_rounds_and_swallows_errors(ctx) -> None:
    cb = ctx.handler._progress_callback("element-1")
    cb(0.3333, "moving")
    assert ctx.progress[-1] == ("element-1", 33.3, "moving")
    ctx.server._send_progress = lambda *a: (_ for _ in ()).throw(RuntimeError("closed"))
    cb(0.5, "ignored")  # 不向上抛出


# ---------------------------------------------------------------------------
# 书库读取 / 创建
# ---------------------------------------------------------------------------


def test_book_list(ctx) -> None:
    result = ctx.handler._book_list({})
    assert result["success"] is True
    assert [book["id"] for book in result["books"]] == [ctx.book_id]


def test_book_list_requires_workspace(ctx, monkeypatch) -> None:
    monkeypatch.setattr(config, "workspace_path", "")
    assert ctx.handler._book_list({}) == {"success": False, "message": NO_WORKSPACE_MESSAGE}


def test_book_get(ctx) -> None:
    missing = ctx.handler._book_get({})
    assert missing == {"success": False, "message": "缺少 book_id"}
    invalid = ctx.handler._book_get({"book_id": "../bad"})
    assert invalid["success"] is False
    not_found = ctx.handler._book_get({"book_id": "b_missing"})
    assert not_found == {"success": False, "message": "书籍不存在"}
    ok = ctx.handler._book_get({"book_id": ctx.book_id})
    assert ok["success"] is True
    assert ok["book"]["id"] == ctx.book_id
    assert ok["book"]["title"] == "测试书"


def test_book_chapter(ctx) -> None:
    _seed_chapters(ctx.book_dir)
    missing = ctx.handler._book_chapter({"book_id": ctx.book_id})
    assert missing == {"success": False, "message": "缺少 book_id 或 chapter_id"}
    not_found = ctx.handler._book_chapter({"book_id": ctx.book_id, "chapter_id": "c99"})
    assert not_found == {"success": False, "message": "章节不存在"}
    ok = ctx.handler._book_chapter({"book_id": ctx.book_id, "chapter_id": "c02"})
    assert ok["success"] is True
    assert ok["chapter"]["id"] == "c02"
    assert ok["prev_id"] == "c01"
    assert ok["next_id"] is None


def test_book_create(ctx) -> None:
    empty = ctx.handler._book_create({"title": "  "})
    assert empty["success"] is False
    bad_words = ctx.handler._book_create({"title": "新书", "target_words": "abc"})
    assert bad_words["success"] is False

    created = ctx.handler._book_create(
        {
            "title": "新书: 测试",
            "subtitle": "副标题",
            "audience": "读者",
            "style": "教材体",
            "target_words": 12000,
            "source_scope": {"topics": ["AI"], "tags": [], "files": [], "use_surveys": False},
        }
    )
    assert created["success"] is True
    book = created["book"]
    assert book["title"] == "新书 测试"
    assert book["target_words"] == 12000
    assert book["source_scope"] == {"topics": ["AI"], "tags": [], "files": [], "use_surveys": False}
    assert (ctx.ws / "books" / book["id"] / "book.json").is_file()


# ---------------------------------------------------------------------------
# 大纲 / 生成 / 取消 / 状态
# ---------------------------------------------------------------------------


def test_book_outline_generate_validation_and_task(ctx, monkeypatch) -> None:
    assert ctx.handler._book_outline_generate({}) == {"success": False, "message": "缺少 book_id"}

    event = pipeline.start_run(ctx.book_id)
    try:
        assert ctx.handler._book_outline_generate({"book_id": ctx.book_id}) == {
            "success": False,
            "message": "该书正在生成中",
        }
    finally:
        pipeline.finish_run(ctx.book_id)
    assert event is not None

    calls = []

    def fake_generate(workspace, book_id, progress_cb=None):
        calls.append((workspace, book_id))
        progress_cb(0.5, "生成中")
        return []

    monkeypatch.setattr(pipeline, "generate_outline", fake_generate)
    result = ctx.handler._book_outline_generate({"book_id": ctx.book_id})
    assert result == {
        "success": True,
        "started": True,
        "task": f"book_outline_{ctx.book_id}",
        "element_id": f"book_outline:{ctx.book_id}",
    }
    assert pipeline.is_running(ctx.book_id) is True
    ctx.tasks[result["task"]]()
    assert calls == [(str(ctx.ws), ctx.book_id)]
    assert ctx.progress == [(f"book_outline:{ctx.book_id}", 50.0, "生成中")]
    assert pipeline.is_running(ctx.book_id) is False


def test_book_outline_generate_handles_task_failure_and_duplicate(ctx, monkeypatch) -> None:
    def failing(workspace, book_id, progress_cb=None):
        raise RuntimeError("outline boom")

    monkeypatch.setattr(pipeline, "generate_outline", failing)
    result = ctx.handler._book_outline_generate({"book_id": ctx.book_id})
    with pytest.raises(RuntimeError, match="outline boom"):
        ctx.tasks[result["task"]]()
    assert pipeline.is_running(ctx.book_id) is False
    state = pipeline.read_state(ctx.book_dir)
    assert state["stage"] == "outline"
    assert state["status"] == "failed"
    assert "outline boom" in state["error"]

    # 同名任务已在执行时 _start_task 返回 False → 回滚 running
    ctx.tasks[f"book_outline_{ctx.book_id}"] = lambda: None
    duplicate = ctx.handler._book_outline_generate({"book_id": ctx.book_id})
    assert duplicate == {"success": False, "message": "该书籍的大纲正在生成中"}
    assert pipeline.is_running(ctx.book_id) is False


def test_book_outline_save(ctx) -> None:
    assert ctx.handler._book_outline_save({}) == {"success": False, "message": "缺少 book_id"}
    assert ctx.handler._book_outline_save({"book_id": ctx.book_id, "toc": []}) == {
        "success": False,
        "message": "大纲不能为空",
    }
    result = ctx.handler._book_outline_save(
        {"book_id": ctx.book_id, "toc": [{"title": "第一章", "estimated_words": 1500}]}
    )
    assert result["success"] is True
    assert result["toc"][0]["id"] == "c01"
    assert store.get_book(ctx.ws, ctx.book_id)["toc"][0]["title"] == "第一章"
    missing = ctx.handler._book_outline_save({"book_id": "b_missing", "toc": [{"title": "章"}]})
    assert missing == {"success": False, "message": "书籍不存在"}


def test_book_generate_all_validation_and_task(ctx, monkeypatch) -> None:
    assert ctx.handler._book_generate_all({}) == {"success": False, "message": "缺少 book_id"}

    pipeline.start_run(ctx.book_id)
    try:
        assert ctx.handler._book_generate_all({"book_id": ctx.book_id}) == {
            "success": False,
            "message": "该书正在生成中",
        }
    finally:
        pipeline.finish_run(ctx.book_id)

    captured = {}

    def fake_generate(workspace, book_id, progress_cb=None, cancel_event=None):
        captured["workspace"] = workspace
        captured["event"] = cancel_event
        progress_cb(1.0, "完成")
        return {"status": "review", "generated": 2, "failed_items": []}

    monkeypatch.setattr(pipeline, "generate_book", fake_generate)
    result = ctx.handler._book_generate_all({"book_id": ctx.book_id})
    assert result == {
        "success": True,
        "started": True,
        "task": f"book_generate_{ctx.book_id}",
        "element_id": f"book_generate:{ctx.book_id}",
    }
    assert pipeline.is_running(ctx.book_id) is True
    ctx.tasks[result["task"]]()
    assert captured["workspace"] == str(ctx.ws)
    assert captured["event"].is_set() is False
    assert ctx.progress == [(f"book_generate:{ctx.book_id}", 100.0, "完成")]
    assert pipeline.is_running(ctx.book_id) is False


def test_book_generate_all_failure_and_duplicate(ctx, monkeypatch) -> None:
    def failing(workspace, book_id, progress_cb=None, cancel_event=None):
        raise RuntimeError("write boom")

    monkeypatch.setattr(pipeline, "generate_book", failing)
    result = ctx.handler._book_generate_all({"book_id": ctx.book_id})
    with pytest.raises(RuntimeError, match="write boom"):
        ctx.tasks[result["task"]]()
    assert pipeline.is_running(ctx.book_id) is False
    state = pipeline.read_state(ctx.book_dir)
    assert state["stage"] == "writing"
    assert state["status"] == "failed"

    ctx.tasks[f"book_generate_{ctx.book_id}"] = lambda: None
    duplicate = ctx.handler._book_generate_all({"book_id": ctx.book_id})
    assert duplicate == {"success": False, "message": "该书正在生成中"}
    assert pipeline.is_running(ctx.book_id) is False


def test_book_generate_chapter_validation_and_task(ctx, monkeypatch) -> None:
    assert ctx.handler._book_generate_chapter({"book_id": ctx.book_id}) == {
        "success": False,
        "message": "缺少 book_id 或 chapter_id",
    }

    pipeline.start_run(ctx.book_id)
    try:
        assert ctx.handler._book_generate_chapter({"book_id": ctx.book_id, "chapter_id": "c01"}) == {
            "success": False,
            "message": "该书正在生成中",
        }
    finally:
        pipeline.finish_run(ctx.book_id)

    captured = {}

    def fake_chapter(workspace, book_id, chapter_id, progress_cb=None):
        captured.update(workspace=workspace, book_id=book_id, chapter_id=chapter_id)
        progress_cb(1.0, "章节完成")
        return {"status": "done", "chapter_id": chapter_id}

    monkeypatch.setattr(pipeline, "generate_chapter", fake_chapter)
    result = ctx.handler._book_generate_chapter({"book_id": ctx.book_id, "chapter_id": "c01"})
    assert result["success"] is True
    assert result["task"] == f"book_generate_{ctx.book_id}"
    assert pipeline.is_running(ctx.book_id) is True
    ctx.tasks[result["task"]]()
    assert captured == {"workspace": str(ctx.ws), "book_id": ctx.book_id, "chapter_id": "c01"}
    assert pipeline.is_running(ctx.book_id) is False
    assert ctx.progress[-1] == (f"book_generate:{ctx.book_id}", 100.0, "章节完成")


def test_book_generate_chapter_failure_and_duplicate(ctx, monkeypatch) -> None:
    def failing(workspace, book_id, chapter_id, progress_cb=None):
        raise RuntimeError("chapter boom")

    monkeypatch.setattr(pipeline, "generate_chapter", failing)
    result = ctx.handler._book_generate_chapter({"book_id": ctx.book_id, "chapter_id": "c01"})
    with pytest.raises(RuntimeError, match="chapter boom"):
        ctx.tasks[result["task"]]()
    assert pipeline.is_running(ctx.book_id) is False
    assert pipeline.read_state(ctx.book_dir)["status"] == "failed"

    ctx.tasks[f"book_generate_{ctx.book_id}"] = lambda: None
    duplicate = ctx.handler._book_generate_chapter({"book_id": ctx.book_id, "chapter_id": "c01"})
    assert duplicate == {"success": False, "message": "该书正在生成中"}
    assert pipeline.is_running(ctx.book_id) is False


def test_book_cancel_generation(ctx) -> None:
    assert ctx.handler._book_cancel_generation({}) == {"success": False, "message": "缺少 book_id"}
    assert ctx.handler._book_cancel_generation({"book_id": ctx.book_id}) == {
        "success": True,
        "running": False,
    }
    event = pipeline.start_run(ctx.book_id)
    try:
        result = ctx.handler._book_cancel_generation({"book_id": ctx.book_id})
        assert result == {"success": True, "running": True}
        assert event.is_set() is True
    finally:
        pipeline.finish_run(ctx.book_id)


def test_book_status(ctx) -> None:
    assert ctx.handler._book_status({}) == {"success": False, "message": "缺少 book_id"}
    assert ctx.handler._book_status({"book_id": "b_missing"}) == {
        "success": False,
        "message": "书籍不存在",
    }
    pipeline.write_state(ctx.book_dir, stage="outline", status="running", progress=0.2)
    status = ctx.handler._book_status({"book_id": ctx.book_id})
    assert status["success"] is True
    assert status["book_id"] == ctx.book_id
    assert status["status"] == "draft"
    assert status["running"] is False
    assert status["state"]["stage"] == "outline"
    assert status["toc"] == []


# ---------------------------------------------------------------------------
# 审校 / 发布 / 导出
# ---------------------------------------------------------------------------


def test_book_review(ctx) -> None:
    assert ctx.handler._book_review({}) == {"success": False, "message": "缺少 book_id"}
    assert ctx.handler._book_review({"book_id": "b_missing"}) == {
        "success": False,
        "message": "书籍不存在",
    }
    result = ctx.handler._book_review({"book_id": ctx.book_id})
    assert result["success"] is True
    assert result["book_id"] == ctx.book_id
    assert result["summary"]["publishable"] is False
    assert (ctx.book_dir / "review.json").is_file()


def test_book_publish_validation_and_failure(ctx, monkeypatch) -> None:
    assert ctx.handler._book_publish({}) == {"success": False, "message": "缺少 book_id"}

    pipeline.start_run(ctx.book_id)
    try:
        assert ctx.handler._book_publish({"book_id": ctx.book_id}) == {
            "success": False,
            "message": "该书正在生成中，无法发布",
        }
    finally:
        pipeline.finish_run(ctx.book_id)

    blocked = {"success": False, "message": "审校未通过"}
    monkeypatch.setattr(review, "publish_book", lambda workspace, book_id: blocked)
    assert ctx.handler._book_publish({"book_id": ctx.book_id}) == blocked

    monkeypatch.setattr(
        review,
        "publish_book",
        lambda workspace, book_id: {"success": True, "already_published": True, "review": {"ok": True}},
    )
    already = ctx.handler._book_publish({"book_id": ctx.book_id})
    assert already == {
        "success": True,
        "published": True,
        "already_published": True,
        "review": {"ok": True},
        "index_rebuild_started": False,
    }
    assert ctx.tasks == {}


def test_book_publish_success_starts_reindex(ctx, monkeypatch) -> None:
    _seed_chapters(ctx.book_dir)
    monkeypatch.setattr(
        review,
        "publish_book",
        lambda workspace, book_id: {"success": True, "published": True, "review": {"summary": {}}},
    )
    rebuilt = []

    def fake_rebuild(workspace=None):
        rebuilt.append(workspace)
        return {"success": True}

    monkeypatch.setattr("sidecar.rag.retriever.rebuild_index", fake_rebuild)
    result = ctx.handler._book_publish({"book_id": ctx.book_id})

    assert result == {
        "success": True,
        "published": True,
        "review": {"summary": {}},
        "index_rebuild_started": True,
    }
    assert len(ctx.started) == 1
    started = ctx.started[0]
    assert started["name"] == f"book_reindex_{ctx.book_id}"
    assert started["kind"] == "rag_index"
    ctx.tasks[started["name"]]()
    assert rebuilt == [str(ctx.ws)]


def test_book_publish_without_rag_skips_reindex(ctx, monkeypatch) -> None:
    monkeypatch.setattr(config, "rag_enabled", False)
    monkeypatch.setattr(
        review,
        "publish_book",
        lambda workspace, book_id: {"success": True, "published": True, "review": {}},
    )
    result = ctx.handler._book_publish({"book_id": ctx.book_id})
    assert result == {
        "success": True,
        "published": True,
        "review": {},
        "index_rebuild_started": False,
    }
    assert ctx.started == []


def test_book_export_markdown(ctx) -> None:
    assert ctx.handler._book_export_markdown({}) == {"success": False, "message": "缺少 book_id"}
    assert ctx.handler._book_export_markdown({"book_id": "b_missing"}) == {
        "success": False,
        "message": "书籍不存在",
    }
    _seed_chapters(ctx.book_dir)
    result = ctx.handler._book_export_markdown({"book_id": ctx.book_id})
    assert result["success"] is True
    assert result["chapter_count"] == 2
    assert Path(result["absolute_path"]).is_file()
    assert result["file_path"].startswith(f"books/{ctx.book_id}/exports/")


# ---------------------------------------------------------------------------
# 阅读问答
# ---------------------------------------------------------------------------


def test_book_chat_rejects_invalid_requests(ctx, monkeypatch) -> None:
    assert ctx.handler._book_chat({"question": "  "}) == {"success": False, "message": "问题不能为空"}

    monkeypatch.setattr(config, "ai_enabled", False)
    assert ctx.handler._book_chat({"question": "问", "book_id": ctx.book_id}) == {
        "success": False,
        "message": "AI 功能已关闭。请在 设置 → AI 功能 中开启",
    }

    monkeypatch.setattr(config, "ai_enabled", True)
    monkeypatch.setattr(config, "ai_chat_enabled", False)
    assert ctx.handler._book_chat({"question": "问", "book_id": ctx.book_id}) == {
        "success": False,
        "message": "AI 问答已关闭。请在 设置 → AI 功能 中开启",
    }

    monkeypatch.setattr(config, "ai_chat_enabled", True)
    monkeypatch.setattr(config, "workspace_path", "")
    assert ctx.handler._book_chat({"question": "问", "book_id": ctx.book_id}) == {
        "success": False,
        "message": NO_WORKSPACE_MESSAGE,
    }

    monkeypatch.setattr(config, "workspace_path", str(ctx.ws))
    assert ctx.handler._book_chat({"question": "问"}) == {"success": False, "message": "缺少 book_id"}

    monkeypatch.setattr(config, "rag_enabled", False)
    assert ctx.handler._book_chat({"question": "问", "book_id": ctx.book_id, "scope": "source"}) == {
        "success": False,
        "message": "向量 RAG 未启用。请在 设置 → RAG 检索 中开启「向量 RAG 检索」",
    }


def test_book_chat_rejects_when_gate_busy(ctx, monkeypatch) -> None:
    monkeypatch.setattr(config, "ai_enabled", True)
    monkeypatch.setattr(config, "ai_chat_enabled", True)
    key = f"{ctx.ws}|{ctx.book_id}|session-busy"
    lock = chat.acquire_gate(key)
    assert lock is not None
    try:
        result = ctx.handler._book_chat({"question": "问", "book_id": ctx.book_id, "session_id": "session-busy"})
        assert result == {"success": False, "message": "该书问答正在进行中，请稍候"}
    finally:
        lock.release()


def _wait_gate_free(key: str, timeout: float = 2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        lock = chat.acquire_gate(key)
        if lock is not None:
            lock.release()
            return True
        time.sleep(0.005)
    return False


def test_book_chat_streams_answer_and_releases_gate(ctx, monkeypatch) -> None:
    monkeypatch.setattr(config, "ai_enabled", True)
    monkeypatch.setattr(config, "ai_chat_enabled", True)
    payload = {
        "book_title": "测试书",
        "scope": "chapter",
        "context": "[1] 第一章\n内容",
        "citations": [
            {
                "index": 1,
                "file_path": "Notes/AI/rag.md",
                "chapter_id": "c01",
                "source_label": "第一章",
                "heading": "小节",
            }
        ],
        "chapters": ["c01"],
    }
    build_calls = []

    def fake_payload(workspace, book_id, chapter_id, scope, question):
        build_calls.append((workspace, book_id, chapter_id, scope, question))
        return payload

    monkeypatch.setattr(chat, "build_payload", fake_payload)
    monkeypatch.setattr(chat, "build_prompt", lambda *a, **k: "BOOK PROMPT")

    captured = {}

    def fake_stream(prompt, temperature=0.3, chunk_callback=None):
        captured["prompt"] = prompt
        captured["temperature"] = temperature
        chunk_callback("你好 ")
        chunk_callback("世界")
        return "你好 世界 [1]"

    monkeypatch.setattr("sidecar.handlers.book_handler.call_llm_raw_stream", fake_stream)
    done_event = []
    original_send = ctx.server._send_response

    def send_and_signal(resp):
        original_send(resp)
        result = resp.get("result") if isinstance(resp, dict) else None
        if isinstance(result, dict) and result.get("type") in ("book_chat_done", "book_chat_error"):
            done_event.append(result)

    ctx.server._send_response = send_and_signal

    result = ctx.handler._book_chat(
        {
            "question": "这本书讲了什么？",
            "book_id": ctx.book_id,
            "chapter_id": "c01",
            "scope": "unknown-scope",
            "session_id": "session-ok",
            "history": [{"role": "user", "content": "上一轮"}, "bad"],
        }
    )
    assert result == {"success": True, "started": True}

    deadline = time.time() + 2
    while not done_event and time.time() < deadline:
        time.sleep(0.005)
    assert done_event, "book_chat 未发出完成事件"
    done = done_event[0]
    assert done["type"] == "book_chat_done"
    assert done["answer"] == "你好 世界 [1]"
    assert done["scope"] == chat.DEFAULT_SCOPE
    assert done["chapters"] == ["c01"]
    assert done["citations"] == payload["citations"]
    assert captured == {"prompt": "BOOK PROMPT", "temperature": 0.3}
    assert build_calls == [(str(ctx.ws), ctx.book_id, "c01", chat.DEFAULT_SCOPE, "这本书讲了什么？")]

    chunk_tokens = [
        resp["result"]["token"]
        for resp in ctx.events
        if isinstance(resp, dict)
        and isinstance(resp.get("result"), dict)
        and resp["result"].get("type") == "book_chat_chunk"
    ]
    assert "".join(chunk_tokens) == "你好 世界"
    assert _wait_gate_free(f"{ctx.ws}|{ctx.book_id}|session-ok")


def test_book_chat_reports_stream_error_and_releases_gate(ctx, monkeypatch) -> None:
    monkeypatch.setattr(config, "ai_enabled", True)
    monkeypatch.setattr(config, "ai_chat_enabled", True)
    monkeypatch.setattr(
        chat,
        "build_payload",
        lambda *a, **k: {"book_title": "测试书", "context": "", "citations": [], "chapters": []},
    )
    monkeypatch.setattr(chat, "build_prompt", lambda *a, **k: "BOOK PROMPT")

    def failing_stream(prompt, temperature=0.3, chunk_callback=None):
        raise RuntimeError("stream failed")

    monkeypatch.setattr("sidecar.handlers.book_handler.call_llm_raw_stream", failing_stream)
    done_event = []
    original_send = ctx.server._send_response

    def send_and_signal(resp):
        original_send(resp)
        result = resp.get("result") if isinstance(resp, dict) else None
        if isinstance(result, dict) and result.get("type") in ("book_chat_done", "book_chat_error"):
            done_event.append(result)

    ctx.server._send_response = send_and_signal

    result = ctx.handler._book_chat({"question": "会失败的问题", "book_id": ctx.book_id, "session_id": "session-err"})
    assert result == {"success": True, "started": True}

    deadline = time.time() + 2
    while not done_event and time.time() < deadline:
        time.sleep(0.005)
    assert done_event
    assert done_event[0] == {"type": "book_chat_error", "message": "stream failed"}
    assert _wait_gate_free(f"{ctx.ws}|{ctx.book_id}|session-err")


def test_book_chat_normalizes_and_filters_citations(ctx, monkeypatch) -> None:
    from sidecar.handlers import book_handler as bh

    monkeypatch.setattr(config, "ai_enabled", True)
    monkeypatch.setattr(config, "ai_chat_enabled", True)
    monkeypatch.setattr(
        bh.chat,
        "build_payload",
        lambda *_a, **_kw: {
            "book_title": "测试书",
            "context": "上下文",
            "chapters": [],
            "citations": [
                {"index": 1, "source_type": "book", "chapter_id": "c1"},
                {"index": 2, "source_type": "book", "chapter_id": "c2"},
                {"index": 3, "source_type": "book", "chapter_id": "c3"},
            ],
        },
    )
    monkeypatch.setattr(bh.chat, "build_prompt", lambda *_a, **_kw: "prompt")

    def fake_stream(_prompt, **kwargs):
        text = "要点一【1】，要点二[1,3]。"
        kwargs["chunk_callback"](text)
        return text

    monkeypatch.setattr(bh, "call_llm_raw_stream", fake_stream)

    real_thread = bh.threading.Thread

    class SyncThread(real_thread):
        def start(self):
            self.run()

    monkeypatch.setattr(bh.threading, "Thread", SyncThread)

    result = ctx.handler._book_chat(
        {"question": "总结一下", "book_id": ctx.book_id, "chapter_id": "c1", "session_id": "norm-test"}
    )

    assert result["started"] is True
    done_list = [e["result"] for e in ctx.events if e.get("result", {}).get("type") == "book_chat_done"]
    assert len(done_list) == 1, ctx.events
    done = done_list[0]
    assert done["answer"] == "要点一[1]，要点二[1][3]。"
    assert [c["index"] for c in done["citations"]] == [1, 3]


def test_book_outline_save_rejected_while_running(ctx, monkeypatch) -> None:
    monkeypatch.setattr(pipeline, "is_running", lambda _bid: True)
    res = ctx.handler._book_outline_save({"book_id": ctx.book_id, "toc": [{"title": "章一"}]})
    assert res["success"] is False and "生成中" in res["message"]
