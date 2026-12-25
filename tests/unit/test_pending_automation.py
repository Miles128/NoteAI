import json
from pathlib import Path

import pytest
from sidecar.cascade_runner import load_cascade_failures, record_cascade_failure
from sidecar.ingest_pipeline import save_ingest_state
from sidecar.pending_automation import auto_resolve_pending

from config import config
from utils.link_indexer import load_links, save_links
from utils.topic.pending import load_pending, save_pending


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    d = tmp_path / "ws"
    (d / "Notes").mkdir(parents=True)
    (d / "wiki").mkdir()
    config.workspace_path = str(d)
    return d


class _FakeConverter:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def convert_batch(self, paths, _output, raw_path=None):
        self.calls.append(paths[0])
        return [{"success": False, "source": paths[0], "error": "依旧失败"}]


def test_auto_confirms_links_and_files_pending_topics(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "pending_auto_enabled", True, raising=False)
    monkeypatch.setattr(config, "auto_topic", True, raising=False)
    note = workspace / "Notes" / "新笔记.md"
    note.write_text("正文内容", encoding="utf-8")
    save_pending([{"file": "Notes/新笔记.md", "title": "新笔记", "candidates": ["AI > 测试"]}])
    save_links({"links": [{"from": "Notes/a.md", "to": "Notes/b.md", "status": "pending"}]})

    stats = auto_resolve_pending(str(workspace))

    assert stats["links"] == 1
    assert stats["topics"] == 1
    assert load_pending() == []
    assert (workspace / "Notes" / "AI" / "测试" / "新笔记.md").exists()
    assert load_links()["links"][0]["status"] == "confirmed"


def test_topic_without_candidates_stays_pending(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "pending_auto_enabled", True, raising=False)
    monkeypatch.setattr(config, "auto_topic", True, raising=False)
    (workspace / "Notes" / "无候选.md").write_text("正文", encoding="utf-8")
    save_pending([{"file": "Notes/无候选.md", "title": "无候选", "candidates": []}])

    stats = auto_resolve_pending(str(workspace))

    assert stats["topics"] == 0
    assert len(load_pending()) == 1


def test_convert_retry_is_capped(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "pending_auto_enabled", True, raising=False)
    from sidecar.convert_failures import record_convert_failure

    raw = workspace / "Raw" / "材料.pdf"
    raw.parent.mkdir(parents=True)
    raw.write_text("pdf", encoding="utf-8")
    record_convert_failure("Raw/材料.pdf", "转换失败")
    converter = _FakeConverter()

    auto_resolve_pending(str(workspace), converter=converter)
    auto_resolve_pending(str(workspace), converter=converter)
    stats = auto_resolve_pending(str(workspace), converter=converter)

    assert stats["convert_retries"] == 0
    assert len(converter.calls) == 2


def test_cascade_retry_skips_without_llm_config(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "pending_auto_enabled", True, raising=False)
    monkeypatch.setattr(config, "api_key", "", raising=False)
    record_cascade_failure("AI > 测试", "超时")
    calls: list[str] = []
    monkeypatch.setattr(
        "sidecar.cascade_runner.run_cascade_survey_update",
        lambda topic, send_response=None: calls.append(topic) or {"success": True},
    )

    stats = auto_resolve_pending(str(workspace))

    assert stats["cascade_retries"] == 0
    assert calls == []
    assert load_cascade_failures()


def test_cascade_retry_runs_and_attempts_are_persisted(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "pending_auto_enabled", True, raising=False)
    monkeypatch.setattr(config, "ai_enabled", True, raising=False)
    monkeypatch.setattr(config, "ai_compile_enabled", True, raising=False)
    monkeypatch.setattr(config, "api_key", "test-key", raising=False)
    record_cascade_failure("AI > 测试", "超时")
    calls: list[str] = []
    monkeypatch.setattr(
        "sidecar.cascade_runner.run_cascade_survey_update",
        lambda topic, send_response=None: calls.append(topic) or {"success": False},
    )

    auto_resolve_pending(str(workspace))
    auto_resolve_pending(str(workspace))
    stats = auto_resolve_pending(str(workspace))

    assert calls == ["AI > 测试", "AI > 测试"]
    assert stats["cascade_retries"] == 0
    assert load_cascade_failures() == []
    state = json.loads((workspace / ".noteai" / "pending_automation_state.json").read_text(encoding="utf-8"))
    assert state["attempts"] == {}


def test_ingest_retry_runs_once_per_failure(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "pending_auto_enabled", True, raising=False)
    monkeypatch.setattr(config, "ingest_auto_enabled", True, raising=False)
    save_ingest_state({"status": "failed", "updated_at": 100, "mode": "full"})
    calls: list[int] = []

    auto_resolve_pending(str(workspace), retry_ingest=lambda: calls.append(1))
    stats = auto_resolve_pending(str(workspace), retry_ingest=lambda: calls.append(1))

    assert calls == [1]
    assert stats["ingest_retries"] == 0


def test_stale_survey_is_auto_refreshed_and_attempts_cleared(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "pending_auto_enabled", True, raising=False)
    monkeypatch.setattr(config, "ai_enabled", True, raising=False)
    monkeypatch.setattr(config, "ai_compile_enabled", True, raising=False)
    monkeypatch.setattr(config, "api_key", "test-key", raising=False)
    app_dir = workspace / ".noteai"
    app_dir.mkdir(parents=True, exist_ok=True)
    (app_dir / "lint_report.json").write_text(
        json.dumps({"issues": [{"kind": "stale_survey", "topic": "AI > 测试", "file_path": "wiki/测试_综述.md"}]}),
        encoding="utf-8",
    )
    calls: list[str] = []
    monkeypatch.setattr(
        "sidecar.cascade_runner.run_cascade_survey_update",
        lambda topic, send_response=None: calls.append(topic) or {"success": True},
    )

    stats = auto_resolve_pending(str(workspace))

    assert stats["survey_refreshes"] == 1
    assert calls == ["AI > 测试"]
    state = json.loads((app_dir / "pending_automation_state.json").read_text(encoding="utf-8"))
    assert "survey:AI > 测试" not in state["attempts"]


def test_stale_survey_retry_is_capped(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "pending_auto_enabled", True, raising=False)
    monkeypatch.setattr(config, "ai_enabled", True, raising=False)
    monkeypatch.setattr(config, "ai_compile_enabled", True, raising=False)
    monkeypatch.setattr(config, "api_key", "test-key", raising=False)
    app_dir = workspace / ".noteai"
    app_dir.mkdir(parents=True, exist_ok=True)
    (app_dir / "lint_report.json").write_text(
        json.dumps({"issues": [{"kind": "stale_survey", "topic": "AI > 测试", "file_path": "wiki/测试_综述.md"}]}),
        encoding="utf-8",
    )
    calls: list[str] = []
    monkeypatch.setattr(
        "sidecar.cascade_runner.run_cascade_survey_update",
        lambda topic, send_response=None: calls.append(topic) or {"success": False},
    )

    auto_resolve_pending(str(workspace))
    auto_resolve_pending(str(workspace))
    stats = auto_resolve_pending(str(workspace))

    assert calls == ["AI > 测试", "AI > 测试"]
    assert stats["survey_refreshes"] == 0


def test_topic_without_candidates_uses_existing_topic(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "pending_auto_enabled", True, raising=False)
    monkeypatch.setattr(config, "auto_topic", True, raising=False)
    (workspace / "Notes" / "AI").mkdir()
    (workspace / "Notes" / "AI" / "已有.md").write_text("---\ntopic: AI\n---\n", encoding="utf-8")
    (workspace / "Notes" / "无候选.md").write_text("正文", encoding="utf-8")
    save_pending([{"file": "Notes/无候选.md", "title": "无候选", "candidates": []}])

    stats = auto_resolve_pending(str(workspace))

    assert stats["topics"] == 1
    assert load_pending() == []
    assert (workspace / "Notes" / "AI" / "无候选.md").exists()


def test_auto_merges_similar_topics_and_resolves_merge_group(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "pending_auto_enabled", True, raising=False)
    monkeypatch.setattr(config, "auto_topic", True, raising=False)
    monkeypatch.setattr(config, "api_key", "", raising=False)
    first = workspace / "Notes" / "AI"
    second = workspace / "Notes" / "AI 学习"
    first.mkdir()
    second.mkdir()
    (first / "a.md").write_text("---\ntopic: AI\n---\n\n正文", encoding="utf-8")
    (second / "b.md").write_text("---\ntopic: AI 学习\n---\n\n正文", encoding="utf-8")
    app_dir = workspace / ".noteai"
    app_dir.mkdir()
    (app_dir / "chunk_similarity_graph.json").write_text(
        json.dumps(
            {
                "chunks": [],
                "candidates": [
                    {
                        "files": ["Notes/AI/a.md", "Notes/AI 学习/b.md"],
                        "score": 0.9,
                        "reason": "chunk_overlap",
                        "pairs": [],
                    }
                ],
                "topic_candidates": [
                    {
                        "topics": ["AI", "AI 学习"],
                        "score": 0.9,
                        "name_score": 0.9,
                        "content_score": 0.9,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    stats = auto_resolve_pending(str(workspace))

    assert stats["topic_merge_resolved"] == 1
    assert stats["merge_groups"] == 1
    assert second.exists()
    assert (first / "a.md").exists()
    assert (second / "b.md").exists()
    from sidecar.pending_items import collect_pending_items

    items = collect_pending_items(str(workspace))
    assert not any(item.get("type") == "merge_candidate" for item in items)
    assert not any(item.get("type") == "topic_merge_candidate" for item in items)


def test_misplaced_note_is_auto_kept_and_leaves_inbox(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "pending_auto_enabled", True, raising=False)
    monkeypatch.setattr(config, "auto_topic", True, raising=False)
    topic_dir = workspace / "Notes" / "理财"
    topic_dir.mkdir()
    note = topic_dir / "投资.md"
    note.write_text("---\ntopic: 理财\n---\n\n正文", encoding="utf-8")
    app_dir = workspace / ".noteai"
    app_dir.mkdir()
    (app_dir / "lint_report.json").write_text(
        json.dumps(
            {
                "issues": [
                    {
                        "kind": "misplaced_note",
                        "file_path": "Notes/理财/投资.md",
                        "current_topic": "理财",
                        "topic": "烹饪",
                        "suggested_score": 0.4,
                        "message": "内容更接近「烹饪」",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    stats = auto_resolve_pending(str(workspace))

    assert stats["lint_resolved"] == 1
    from sidecar.pending_items import collect_pending_items

    assert not any(item.get("lint_kind") == "misplaced_note" for item in collect_pending_items(str(workspace)))


def test_disabled_flag_skips_everything(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "pending_auto_enabled", False, raising=False)
    save_links({"links": [{"from": "Notes/a.md", "to": "Notes/b.md", "status": "pending"}]})

    stats = auto_resolve_pending(str(workspace))

    assert stats == {"skipped": 1}
    assert load_links()["links"][0]["status"] == "pending"
    assert not (workspace / ".noteai" / "pending_automation_state.json").exists()
