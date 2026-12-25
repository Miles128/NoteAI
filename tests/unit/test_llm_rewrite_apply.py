from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from sidecar.handlers.intel_handler import IntelHandler
from sidecar.paths import resolve_workspace_path

from config import config
from utils.text_utils import parse_frontmatter


@pytest.fixture
def rewrite_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(config, "workspace_path", str(tmp_path), raising=False)
    monkeypatch.setattr(config, "ai_enabled", True, raising=False)
    monkeypatch.setattr(config, "ai_writing_enabled", True, raising=False)
    events: list[dict] = []
    server = SimpleNamespace(
        _ctx=SimpleNamespace(config=config),
        _resolve_path=resolve_workspace_path,
        _send_response=lambda payload: events.append(payload),
    )
    handler = IntelHandler(server)
    return tmp_path, handler, events


def test_apply_strips_llm_frontmatter_and_preserves_disk_fm(rewrite_env) -> None:
    ws, handler, _ = rewrite_env
    note = ws / "Notes" / "a.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text("---\ntopic: AI\ntags:\n- 原标签\n---\n\n旧正文\n", encoding="utf-8")

    llm_output = "---\ntitle: 模型幻觉标题\ntags: [错误标签]\n---\n\n# 新标题\n\n新正文第一段。\n"
    res = handler._llm_rewrite_apply({"file_path": "Notes/a.md", "rewritten_text": llm_output})
    assert res["success"] is True, res

    saved = note.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(saved)
    assert meta is not None
    assert meta.get("topic") == "AI"
    assert meta.get("tags") == ["原标签"]
    assert "模型幻觉标题" not in saved
    assert "错误标签" not in saved
    assert body.lstrip("\n").startswith("# 新标题")
    assert "---\ntitle:" not in body
    assert "content" in res and res["content"] == saved


def test_apply_without_frontmatter_does_not_inject_yaml_block(rewrite_env) -> None:
    ws, handler, _ = rewrite_env
    note = ws / "plain.md"
    note.write_text("纯文本正文，无 frontmatter。\n", encoding="utf-8")

    res = handler._llm_rewrite_apply({"file_path": "plain.md", "rewritten_text": "# 标题\n\n改写后的正文\n"})
    assert res["success"] is True, res
    saved = note.read_text(encoding="utf-8")
    assert saved == "# 标题\n\n改写后的正文\n"
    assert not saved.startswith("---")


@pytest.mark.parametrize(
    "original_fm",
    ["---\n\n---\n\n原正文\n", "---\n: broken: [\n---\n\n原正文\n"],
)
def test_apply_empty_or_invalid_fm_does_not_write_literal_braces(rewrite_env, original_fm: str) -> None:
    ws, handler, _ = rewrite_env
    note = ws / "empty_fm.md"
    note.write_text(original_fm, encoding="utf-8")

    res = handler._llm_rewrite_apply({"file_path": "empty_fm.md", "rewritten_text": "改写正文"})
    assert res["success"] is True, res
    saved = note.read_text(encoding="utf-8")
    assert "{}" not in saved
    assert "改写正文" in saved


def test_apply_rejects_missing_or_outside_or_nonexistent_and_keeps_original_on_write_error(
    rewrite_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws, handler, _ = rewrite_env
    note = ws / "safe.md"
    note.write_text("---\ntopic: T\n---\n\n原稿内容\n", encoding="utf-8")

    assert handler._llm_rewrite_apply({"file_path": "", "rewritten_text": "x"})["success"] is False
    assert handler._llm_rewrite_apply({"file_path": "safe.md", "rewritten_text": ""})["success"] is False

    outside = ws.parent / "outside_secret.md"
    outside.write_text("外部原文件", encoding="utf-8")
    rel_outside = f"../{outside.name}"
    r_out = handler._llm_rewrite_apply({"file_path": rel_outside, "rewritten_text": "被篡改"})
    assert r_out["success"] is False
    assert outside.read_text(encoding="utf-8") == "外部原文件"

    assert handler._llm_rewrite_apply({"file_path": "missing.md", "rewritten_text": "x"})["success"] is False
    assert not (ws / "missing.md").exists()

    import sidecar.handlers.intel_handler as intel_mod

    def boom(*_args, **_kwargs):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(intel_mod, "atomic_write_text", boom)
    before = note.read_text(encoding="utf-8")
    failed = handler._llm_rewrite_apply({"file_path": "safe.md", "rewritten_text": "新内容"})
    assert failed["success"] is False
    assert note.read_text(encoding="utf-8") == before


def test_rewrite_stream_sends_body_only_and_emits_chunk_and_done(rewrite_env, monkeypatch: pytest.MonkeyPatch) -> None:
    ws, handler, events = rewrite_env
    note = ws / "Notes" / "b.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text("---\ntopic: KeepMe\n---\n\n原始正文段落\n", encoding="utf-8")

    seen: list[str] = []

    def fake_stream(content: str, chunk_callback=None):
        seen.append(content)
        if chunk_callback:
            chunk_callback("改写")
            chunk_callback("正文")
        return "# 新题\n\n改写正文"

    monkeypatch.setattr("utils.llm_utils.rewrite_with_llm_stream", fake_stream)
    res = handler._llm_rewrite_stream({"file_path": "Notes/b.md"})
    assert res["success"] is True, res
    assert len(seen) == 1
    assert "topic: KeepMe" not in seen[0]
    assert "原始正文段落" in seen[0]

    results = [e.get("result", {}) for e in events]
    assert any(r.get("type") == "rewrite_chunk" and r.get("token") == "改写" for r in results)
    done = next(r for r in results if r.get("type") == "rewrite_done")
    assert done["success"] is True
    assert done["rewritten_text"] == "# 新题\n\n改写正文"


def test_llm_rewrite_prompt_matches_body_only_contract() -> None:
    from prompts import LLM_REWRITE_PROMPT

    assert "{content}" in LLM_REWRITE_PROMPT
    assert "不要输出 YAML frontmatter" in LLM_REWRITE_PROMPT
    assert "包含 YAML frontmatter" not in LLM_REWRITE_PROMPT


def test_rewrite_frontend_decodes_base64_and_syncs_saved_baseline() -> None:
    root = Path(__file__).resolve().parents[2]
    ts = (root / "webui" / "js" / "rewrite.ts").read_text(encoding="utf-8")
    assert "b64DecodeUtf8(" in ts
    assert "result.content" in ts
    assert "originalContent" in ts
