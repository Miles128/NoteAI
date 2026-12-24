"""
Integration-style checks for path resolution, topic tree payload, and preview path rules.

Requires project dependencies (see pyproject.toml). Run: pytest tests/integration/
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from sidecar.handlers.topics_handler import TopicsHandler
from sidecar.handlers.workspace_handler import WorkspaceHandler
from sidecar.paths import find_file_by_name_in_workspace, resolve_workspace_path
from sidecar.rag.index import _rag_index_dir
from sidecar.server import WATCHED_WORKSPACE_SUFFIXES, SidecarServer
from sidecar.workspace_watcher import is_relevant_workspace_change, workspace_change_affects_wiki

from config import config
from config.constants import TOPIC_SEP
from config.settings import RAG_INDEX_FOLDER, WORKSPACE_APP_FOLDER
from modules.file_preview import FilePreviewer
from utils.topic.assigner import (
    auto_assign_topic_for_file,
)
from utils.topic.manager import TopicManager
from utils.topic.pending import load_pending as load_pending_topics
from utils.wiki_store import (
    parse_wiki_headings,
    parse_wiki_structure,
    sync_wiki_with_files,
    topic_from_notes_path,
)
from utils.workspace_log import append_log, parse_log_entries


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    d = tmp_path / "ws"
    d.mkdir()
    (d / "Notes").mkdir()
    (d / "wiki").mkdir(parents=True, exist_ok=True)
    config.workspace_path = str(d)
    return d


class TestResolveWorkspacePath:
    def test_relative_path_inside_workspace(self, workspace: Path) -> None:
        rel = "Notes/hello.md"
        f = workspace / rel
        f.write_text("# x", encoding="utf-8")
        got = resolve_workspace_path(rel)
        assert got == str(f.resolve())

    def test_absolute_path_inside_workspace(self, workspace: Path) -> None:
        f = workspace / "Notes" / "a.md"
        f.write_text("y", encoding="utf-8")
        got = resolve_workspace_path(str(f))
        assert got == str(f.resolve())

    def test_rejects_escape_outside_workspace(self, workspace: Path) -> None:
        outside = workspace.parent / "evil.md"
        outside.write_text("z", encoding="utf-8")
        assert resolve_workspace_path(str(outside)) is None

    def test_returns_none_when_workspace_unset(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(config, "workspace_path", "", raising=False)
        assert resolve_workspace_path("Notes/x.md") is None


class TestFindFileByName:
    def test_finds_first_match_in_workspace(self, workspace: Path) -> None:
        (workspace / "wiki" / "dup.md").write_text("1", encoding="utf-8")
        got = find_file_by_name_in_workspace("wiki/dup.md")
        assert got is not None
        assert got.endswith("dup.md")


class TestWorkspaceTree:
    def test_watched_workspace_suffixes_match_user_visible_inputs(self) -> None:
        assert {".md", ".txt", ".pdf", ".docx", ".pptx", ".html", ".doc", ".ppt"} == WATCHED_WORKSPACE_SUFFIXES

    def test_only_supported_file_types_are_returned(self, workspace: Path) -> None:
        notes = workspace / "Notes"
        for name in ("a.md", "b.txt", "c.docx", "d.docx", "e.pptx", "f.html", "g.doc", "h.ppt", "i.pdf"):
            (notes / name).write_text("x", encoding="utf-8")
        for name in ("ignore.png", "ignore.jpg", "ignore.json"):
            (notes / name).write_text("x", encoding="utf-8")
        (workspace / "empty").mkdir()
        hidden = workspace / ".hidden"
        hidden.mkdir()
        (hidden / "secret.md").write_text("x", encoding="utf-8")
        node_modules = workspace / "node_modules"
        node_modules.mkdir()
        (node_modules / "package-note.md").write_text("x", encoding="utf-8")
        noteai = workspace / WORKSPACE_APP_FOLDER
        noteai.mkdir()
        (noteai / "GUIDE.md").write_text("x", encoding="utf-8")
        (workspace / "wiki" / "WIKI.md").write_text("x", encoding="utf-8")

        handler = WorkspaceHandler(SimpleNamespace(_ctx=SimpleNamespace(config=config, logger=None)))
        tree = handler._compute_workspace_tree()
        notes_node = next(node for node in tree if node["name"] == "Notes")
        names = {node["name"] for node in notes_node["children"]}

        assert names == {"b.txt", "c.docx", "d.docx", "e.pptx", "f.html", "g.doc", "h.ppt", "i.pdf"}
        root_names = {node["name"] for node in tree}
        assert "empty" not in root_names
        assert ".hidden" not in root_names
        assert "node_modules" not in root_names
        assert WORKSPACE_APP_FOLDER not in root_names
        assert "wiki" in root_names

    def test_workspace_watcher_treats_topic_directory_deletion_as_relevant(self, workspace: Path) -> None:
        assert is_relevant_workspace_change(workspace / "Notes" / "主题", is_directory=True)
        assert not is_relevant_workspace_change(workspace / ".trash" / "主题", is_directory=True)
        assert not is_relevant_workspace_change(workspace / "wiki" / "主题", is_directory=True)
        assert not is_relevant_workspace_change(workspace / WORKSPACE_APP_FOLDER, is_directory=True)

    def test_workspace_watcher_syncs_wiki_for_external_note_deletions(self, workspace: Path) -> None:
        note_path = workspace / "Notes" / "主题" / "文件.md"
        assert workspace_change_affects_wiki("deleted", note_path, is_directory=False)
        assert workspace_change_affects_wiki("deleted", workspace / "Notes" / "主题", is_directory=True)
        assert not workspace_change_affects_wiki("modified", note_path, is_directory=False)
        assert not workspace_change_affects_wiki("deleted", workspace / "wiki" / "WIKI.md", is_directory=False)
        assert not workspace_change_affects_wiki(
            "deleted", workspace / WORKSPACE_APP_FOLDER / "log.md", is_directory=False
        )

    def test_topic_from_notes_path_reads_folder_hierarchy(self, workspace: Path) -> None:
        note = workspace / "Notes" / "AI" / "产品" / "一篇.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text("x", encoding="utf-8")

        assert topic_from_notes_path(note) == f"AI{TOPIC_SEP}产品"
        assert topic_from_notes_path(workspace / "Notes" / "孤立.md") is None

    def test_watcher_keeps_file_when_moved_to_new_topic_folder(self, workspace: Path) -> None:
        server = SidecarServer.__new__(SidecarServer)

        new_dir = workspace / "Notes" / "AI" / "新主题"
        new_dir.mkdir(parents=True, exist_ok=True)
        note = new_dir / "笔记.md"
        note.write_text(f"---\ntopic: AI{TOPIC_SEP}旧主题\n---\n正文\n", encoding="utf-8")

        worker = server._auto_process_md_file(str(note))
        if worker is not None:
            worker.join(timeout=15)

        assert note.exists()
        text = note.read_text(encoding="utf-8")
        assert f"AI{TOPIC_SEP}新主题" in text
        assert f"AI{TOPIC_SEP}旧主题" not in text

    def test_sync_wiki_follows_notes_folder_after_move(self, workspace: Path) -> None:
        old = workspace / "Notes" / "主题A"
        new = workspace / "Notes" / "主题B"
        old.mkdir(parents=True)
        note = old / "文件.md"
        note.write_text("---\ntopic: 主题A\n---\n", encoding="utf-8")

        new.mkdir(parents=True, exist_ok=True)
        note.rename(new / "文件.md")

        sync_wiki_with_files()
        wiki = (workspace / "wiki" / "WIKI.md").read_text(encoding="utf-8")

        assert "主题B" in wiki
        assert "**文件**" in wiki
        assert "主题A" not in wiki or "1. **文件**" not in wiki.split("主题A")[0]

    def test_rag_index_lives_under_workspace_noteai_folder(self, workspace: Path) -> None:
        assert _rag_index_dir(str(workspace)) == workspace / WORKSPACE_APP_FOLDER / RAG_INDEX_FOLDER

        ok, _message = config.setup_workspace_folders()

        assert ok is True
        assert (workspace / WORKSPACE_APP_FOLDER / RAG_INDEX_FOLDER).is_dir()
        assert WORKSPACE_APP_FOLDER.startswith(".")

    def test_append_log_writes_unified_wiki_log(self, workspace: Path) -> None:
        append_log("test", "hello", "detail")

        log_path = workspace / "wiki" / "log.md"
        entries = parse_log_entries(10)

        assert log_path.exists()
        assert entries[-1]["msg"] == "hello"
        assert "hello" in log_path.read_text(encoding="utf-8")


class TestFilesHandler:
    def test_move_file_moves_within_workspace(self, rpc_client) -> None:
        workspace = rpc_client.workspace
        source = workspace / "Notes" / "source.md"
        target_dir = workspace / "Notes" / "Topic"
        target_dir.mkdir(parents=True)
        source.write_text("body", encoding="utf-8")

        response = rpc_client.call("move_file", {"file_path": "Notes/source.md", "target_folder": "Notes/Topic"})

        assert "error" not in response
        assert response["result"]["success"] is True
        assert not source.exists()
        assert (target_dir / "source.md").exists()

    def test_move_file_rejects_workspace_escape(self, rpc_client) -> None:
        workspace = rpc_client.workspace
        source = workspace / "Notes" / "source.md"
        source.write_text("body", encoding="utf-8")
        outside = workspace.parent / "outside"
        outside.mkdir()

        response = rpc_client.call("move_file", {"file_path": "Notes/source.md", "target_folder": str(outside)})

        assert response["result"]["success"] is False
        assert source.exists()


class TestParseWikiStructure:
    """parse_wiki_structure() parses WIKI.md into a list of topic dicts."""

    def test_returns_topic_list(self, workspace: Path) -> None:
        wiki_dir = workspace / "wiki"
        wiki_dir.mkdir(exist_ok=True)
        wiki = wiki_dir / "WIKI.md"
        wiki.write_text(
            "## AI产品经理之路\n\n1. **产品思维**\n2. **需求分析**\n\n### Agent 架构\n\n1. **Agent 设计**\n",
            encoding="utf-8",
        )
        topics = parse_wiki_structure()
        assert isinstance(topics, list)
        min_topic_count = 2
        assert len(topics) >= min_topic_count
        for t in topics:
            assert "name" in t
            assert "label" in t
            assert "files" in t
            assert isinstance(t["files"], list)

    def test_empty_when_no_wiki(self, workspace: Path) -> None:
        _ = workspace
        topics = parse_wiki_structure()
        assert topics == []

    def test_wiki_sync_uses_notes_folder_as_source_of_truth(self, workspace: Path) -> None:
        topic_dir = workspace / "Notes" / "普通人的AI指南" / "Agent 入门"
        topic_dir.mkdir(parents=True)
        note = topic_dir / "提示词.md"
        note.write_text("---\ntopic: 旧主题\n---\n正文", encoding="utf-8")
        root_note = workspace / "Notes" / "未分类.md"
        root_note.write_text("---\ntopic: 不应保留\n---\n正文", encoding="utf-8")

        result = sync_wiki_with_files()

        assert result["success"] is True
        wiki = (workspace / "wiki" / "WIKI.md").read_text(encoding="utf-8")
        assert "## 普通人的AI指南" in wiki
        assert "### Agent 入门" in wiki
        assert "1. **提示词**" in wiki
        assert "未分类" not in wiki
        assert "topic: 普通人的AI指南 > Agent 入门" in note.read_text(encoding="utf-8")
        assert "topic:" not in root_note.read_text(encoding="utf-8")

    def test_parse_wiki_headings_returns_full_topic_paths(self, workspace: Path) -> None:
        (workspace / "wiki" / "WIKI.md").write_text(
            "## 普通人的AI指南\n\n### Agent 入门\n\n#### 工具调用\n",
            encoding="utf-8",
        )

        names = [item["name"] for item in parse_wiki_headings()]

        assert names == [
            "普通人的AI指南",
            "普通人的AI指南 > Agent 入门",
            "普通人的AI指南 > Agent 入门 > 工具调用",
        ]


class TestPendingTopics:
    def test_pending_loads_empty_then_saved_items(self, workspace: Path) -> None:
        assert load_pending_topics() == []

        pending_path = workspace / ".pending_topics.json"
        sample = [{"file": "Notes/a.md", "title": "A", "candidates": ["T1"]}]
        pending_path.write_text(json.dumps(sample, ensure_ascii=False), encoding="utf-8")
        pending = load_pending_topics()
        assert len(pending) == 1
        assert pending[0]["file"] == "Notes/a.md"


class TestPreviewPathContract:
    @staticmethod
    def _decoded(data: dict) -> str:
        assert data.get("transport") == "base64_utf8"
        return base64.standard_b64decode(data["content_b64"]).decode("utf-8")

    @pytest.mark.parametrize(
        ("use_absolute_path", "content", "expected"),
        [
            (True, "# Title\n\nbody", "Title"),
            (False, "# R", "# R"),
        ],
    )
    def test_preview_accepts_absolute_and_relative_paths(
        self, workspace: Path, use_absolute_path: bool, content: str, expected: str
    ) -> None:
        file_path = workspace / "Notes" / "preview.md"
        file_path.write_text(content, encoding="utf-8")
        target = str(file_path.resolve()) if use_absolute_path else "Notes/preview.md"

        data = FilePreviewer(str(workspace)).get_preview_data(target)

        assert data.get("success") is True
        assert data.get("type") == "markdown"
        assert expected in self._decoded(data)

    def test_missing_file_returns_error_not_success(self, rpc_client) -> None:
        response = rpc_client.call("get_file_preview", {"path": "Notes/nope.md"})
        data = response["result"]
        assert data.get("success") is False
        assert data.get("message") == "路径无效"

    def test_large_markdown_preview_uses_binary_slices(self, rpc_client) -> None:
        rel = "Notes/big.md"
        expected = "# H\n\n" + ("测" * 190_000)
        (rpc_client.workspace / rel).write_text(expected, encoding="utf-8")

        head = rpc_client.call("get_file_preview", {"path": rel})["result"]
        assert head.get("success") is True
        assert head.get("preview_delivery") == "raw_slices"

        blobs: list[bytes] = []
        offset = 0
        while offset < head["total_byte_size"]:
            slab = rpc_client.call(
                "read_preview_raw_slice",
                {"path": rel, "byte_offset": offset, "byte_limit": 16384},
            )["result"]
            assert slab["success"] is True
            blobs.append(base64.standard_b64decode(slab["chunk_b64"]))
            offset = slab["next_byte_offset"]
            if slab["done"]:
                break

        assert b"".join(blobs).decode("utf-8") == expected

        semantic = rpc_client.call("get_file_preview", {"path": rel, "force_semantic_preview": True})["result"]
        assert semantic.get("preview_delivery") == "semantic_b64"
        assert self._decoded(semantic) == expected


class TestWorkspaceTreeContract:
    def test_get_workspace_tree_includes_standard_roots(self, rpc_client) -> None:
        (rpc_client.workspace / "Raw").mkdir(exist_ok=True)
        (rpc_client.workspace / "Notes" / "note.md").write_text("# n\n", encoding="utf-8")

        tree = rpc_client.call("get_workspace_tree")["result"]

        names = {item["name"] for item in tree if item.get("type") == "folder"}
        assert {"Notes", "wiki", "Raw"} <= names

    def test_get_workspace_tree_hides_root_md_files(self, rpc_client) -> None:
        workspace = rpc_client.workspace
        (workspace / "schema.md").write_text("# schema\n", encoding="utf-8")
        (workspace / "AGENTS.md").write_text("# agents\n", encoding="utf-8")
        topic_dir = workspace / "Notes" / "topic"
        topic_dir.mkdir(parents=True)
        (topic_dir / "nested.md").write_text("# nested\n", encoding="utf-8")
        (workspace / "Notes" / "loose.md").write_text("# loose\n", encoding="utf-8")

        tree = rpc_client.call("get_workspace_tree")["result"]

        top_names = {item["name"] for item in tree}
        assert "schema.md" not in top_names
        assert "AGENTS.md" not in top_names
        notes = next(item for item in tree if item["name"] == "Notes")
        note_paths = {c["path"] for c in notes.get("children", []) if c.get("type") == "file"}
        assert "Notes/loose.md" not in note_paths
        topic = next(c for c in notes.get("children", []) if c.get("name") == "topic")
        assert "Notes/topic/nested.md" in {c["path"] for c in topic.get("children", [])}

    def test_folder_file_count_is_recursive(self, rpc_client) -> None:
        workspace = rpc_client.workspace
        topic = workspace / "Notes" / "topic"
        sub = topic / "sub"
        sub.mkdir(parents=True)
        for path in (sub / "a.md", sub / "b.md", sub / "README.md", topic / "c.md", workspace / "Notes" / "loose.md"):
            path.write_text("# note\n", encoding="utf-8")

        tree = rpc_client.call("get_workspace_tree")["result"]

        notes = next(item for item in tree if item["name"] == "Notes")
        assert notes.get("file_count") == 4
        topic_node = next(c for c in notes["children"] if c["name"] == "topic")
        assert topic_node.get("file_count") == 3
        sub_node = next(c for c in topic_node["children"] if c["name"] == "sub")
        assert sub_node.get("file_count") == 2
        assert "README.md" not in {c["name"] for c in sub_node.get("children", [])}


class TestFilesHandlerPreviewContract:
    def test_get_file_preview_docx_semantic_html(self, rpc_client) -> None:
        rel = "Raw/preview.docx"
        path = rpc_client.workspace / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            from docx import Document
        except ImportError:
            pytest.skip("python-docx not installed")

        doc = Document()
        doc.add_heading("预览标题", level=1)
        doc.add_paragraph("contract body")
        doc.save(str(path))

        data = rpc_client.call("get_file_preview", {"path": rel})["result"]

        assert data.get("success") is True
        assert data.get("type") == "docx"
        assert data.get("content_kind") == "html"
        html = base64.standard_b64decode(data["content_b64"]).decode("utf-8")
        assert "预览标题" in html and "contract body" in html


class TestTopicAssignFromNotesFolder:
    def test_auto_assign_derives_topic_from_notes_path(self, workspace: Path) -> None:
        topic_dir = workspace / "Notes" / "普通人的AI指南" / "二级测试"
        topic_dir.mkdir(parents=True)
        note = topic_dir / "笔记.md"
        note.write_text("# 标题\n正文\n", encoding="utf-8")

        result = auto_assign_topic_for_file(str(note), use_llm=False)

        assert result is not None
        assert result.get("status") == "auto_assigned"
        assert result.get("topic") == "普通人的AI指南 > 二级测试"
        assert result.get("source") == "folder_path"


class TestCollectTopicLabelsForPendingUi:
    def test_collect_topic_labels_three_levels(self, workspace: Path) -> None:
        l1 = "普通人的AI指南"
        (workspace / "Notes" / l1 / "二级A" / "三级1").mkdir(parents=True)
        labels = TopicManager.collect_topic_labels(str(workspace))
        assert l1 in labels
        assert f"{l1}{TOPIC_SEP}二级A" in labels
        assert f"{l1}{TOPIC_SEP}二级A{TOPIC_SEP}三级1" in labels

    def test_get_all_pending_includes_topic_options(self, workspace: Path) -> None:
        l1 = "普通人的AI指南"
        (workspace / "Notes" / l1 / "待选二级").mkdir(parents=True)

        srv = SimpleNamespace(_ctx=SimpleNamespace(config=config, logger=None))
        handler = TopicsHandler(srv)
        payload = handler._get_all_pending({})

        assert "topic_options" in payload
        opts = payload["topic_options"]
        assert isinstance(opts, list)
        assert f"{l1}{TOPIC_SEP}待选二级" in opts

    def test_get_all_pending_schedules_auto_move_without_blocking_snapshot(self, workspace: Path, monkeypatch) -> None:
        started: list[tuple[str, object, tuple]] = []

        def start_task(name, target, args=(), **_kwargs):
            started.append((name, target, args))
            return True

        srv = SimpleNamespace(
            _ctx=SimpleNamespace(config=config, logger=None),
            _start_task=start_task,
        )
        handler = TopicsHandler(srv)

        payload = handler._get_all_pending({})

        assert payload["maintenance_started"] is True
        assert payload["auto_moved_count"] == 0
        assert payload["auto_move_errors"] == []
        assert [(name, args) for name, _target, args in started] == [("pending_maintenance", ())]
        assert started[0][1] == handler._run_pending_maintenance

        second = handler._get_all_pending({})
        assert second["maintenance_started"] is False
        assert len(started) == 1


class TestIngestAndSchemaHandlers:
    def test_get_ingest_status_idle(self, rpc_client) -> None:
        response = rpc_client.call("get_ingest_status")
        status = response["result"]
        assert status["success"] is True
        assert status["status"] == "idle"
        assert status["running"] is False


class TestRpcParamsModelContracts:
    def test_gated_methods_declare_models_and_others_unchanged(self, rpc_client) -> None:
        handlers = rpc_client.server._router._handlers
        for method in (
            "save_file_content",
            "move_file",
            "rag_chat",
            "book_get",
            "book_chapter",
            "book_outline_save",
            "book_generate_chapter",
            "save_ui_config",
        ):
            assert handlers[method].params_model is not None, method
        assert handlers["get_api_config"].params_model is None

    def test_save_file_content_invalid_params_have_zero_file_side_effect(self, rpc_client) -> None:
        ws = rpc_client.workspace
        note = ws / "Notes" / "keep.md"
        note.write_text("original", encoding="utf-8")

        for bad in (
            {},
            {"path": ""},
            {"path": "Notes/keep.md", "content": 123},
            {"path": 42, "content": "x"},
        ):
            resp = rpc_client.call("save_file_content", bad)
            assert resp["error"]["code"] == "INVALID_PARAMS", (bad, resp)
        assert note.read_text(encoding="utf-8") == "original"

        ok = rpc_client.call(
            "save_file_content",
            {"path": "Notes/keep.md", "frontmatter_patch": {"tags": ["AI"]}},
        )
        assert "error" not in ok, ok
        assert ok["result"]["success"] is True
        from utils.text_utils import parse_frontmatter

        meta, body = parse_frontmatter(note.read_text(encoding="utf-8"))
        assert meta.get("tags") == ["AI"]
        assert "original" in body

    def test_move_file_and_book_and_rag_chat_invalid_params(self, rpc_client) -> None:
        ws = rpc_client.workspace
        (ws / "Notes" / "src.md").write_text("body", encoding="utf-8")

        mv = rpc_client.call("move_file", {"file_path": "Notes/src.md"})
        assert mv["error"]["code"] == "INVALID_PARAMS"
        assert (ws / "Notes" / "src.md").exists()

        for method, params in (
            ("book_get", {}),
            ("book_get", {"book_id": 7}),
            ("book_chapter", {"book_id": "b1"}),
            ("book_outline_save", {"book_id": "b1", "toc": "nope"}),
            ("book_generate_chapter", {"book_id": "b1"}),
            ("rag_chat", {}),
            ("rag_chat", {"question": "   "}),
            ("rag_chat", {"question": 99}),
        ):
            resp = rpc_client.call(method, params)
            assert resp["error"]["code"] == "INVALID_PARAMS", (method, params, resp)

    def test_save_ui_config_accepts_empty_and_rejects_bad_types(self, rpc_client) -> None:
        from config import config as cfg

        ok = rpc_client.call("save_ui_config", {})
        assert ok.get("result", {}).get("success") is True, ok

        before_typography = dict(cfg.typography or {})
        bad = rpc_client.call("save_ui_config", {"typography": "broken"})
        assert bad["error"]["code"] == "INVALID_PARAMS"
        assert cfg.typography == before_typography

        bad_int = rpc_client.call("save_ui_config", {"rag_top_k": "abc"})
        assert bad_int["error"]["code"] == "INVALID_PARAMS"


class TestMoveFileSafetyContracts:
    def test_move_file_conflict_missing_folder_and_self_subdirectory(self, rpc_client) -> None:
        ws = rpc_client.workspace
        src = ws / "Notes" / "same.md"
        src.write_text("source-body", encoding="utf-8")
        dest_dir = ws / "Notes" / "Target"
        dest_dir.mkdir()
        (dest_dir / "same.md").write_text("dest-body", encoding="utf-8")

        conflict = rpc_client.call("move_file", {"file_path": "Notes/same.md", "target_folder": "Notes/Target"})
        assert conflict["result"]["success"] is False
        assert src.read_text(encoding="utf-8") == "source-body"
        assert (dest_dir / "same.md").read_text(encoding="utf-8") == "dest-body"

        missing_dir = rpc_client.call("move_file", {"file_path": "Notes/same.md", "target_folder": "Notes/NoSuch"})
        assert missing_dir["result"]["success"] is False
        assert src.exists()

        folder = ws / "Notes" / "FolderA"
        (folder / "Sub").mkdir(parents=True)
        self_sub = rpc_client.call(
            "move_file",
            {"file_path": "Notes/FolderA", "target_folder": "Notes/FolderA/Sub"},
        )
        assert self_sub["result"]["success"] is False
        assert folder.is_dir() and (folder / "Sub").is_dir()


class TestRelationDigestRpcContracts:
    def test_digest_semantic_relations_rpc_validation_and_run(self, rpc_client) -> None:
        bad = rpc_client.call("digest_semantic_relations", {"dry_run": "not-a-boolean"})
        assert bad["error"]["code"] == "INVALID_PARAMS"

        dry = rpc_client.call("digest_semantic_relations", {"dry_run": True})
        assert "error" not in dry, dry
        assert dry["result"]["success"] is True
        assert dry["result"]["dry_run"] is True

        ok = rpc_client.call("digest_semantic_relations", {})
        assert ok["result"]["success"] is True, ok
        assert "digest" in ok["result"]
