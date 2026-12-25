"""Multi-workspace (extra read-only knowledge bases) RAG citation tests."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from config import config


@pytest.fixture
def _restore_workspace_settings():
    snapshot = {
        "workspace_path": config.workspace_path,
        "rag_extra_workspaces": list(getattr(config, "rag_extra_workspaces", []) or []),
        "rag_rerank_enabled": config.rag_rerank_enabled,
        "rag_hyde_enabled": config.rag_hyde_enabled,
        "rag_semantic_expand": config.rag_semantic_expand,
        "rag_lightrag_mode": config.rag_lightrag_mode,
    }
    yield
    for key, value in snapshot.items():
        setattr(config, key, value)


def _mk_ws(base: Path, name: str) -> Path:
    ws = base / name
    (ws / "Notes").mkdir(parents=True)
    return ws


def test_sanitize_extra_workspaces_filters_invalid_and_active(tmp_path: Path, monkeypatch) -> None:
    from sidecar.rag.knowledge_scope import resolve_rag_workspaces, sanitize_extra_workspaces

    active = _mk_ws(tmp_path, "active")
    extra1 = _mk_ws(tmp_path, "extra1")
    extra2 = _mk_ws(tmp_path, "extra2")
    monkeypatch.setattr(config, "workspace_path", str(active), raising=False)
    monkeypatch.setattr(config, "rag_extra_workspaces", [], raising=False)

    cleaned = sanitize_extra_workspaces(
        [str(extra1), str(active), str(extra1), str(tmp_path / "missing"), 123, str(extra2)],
        str(active),
    )
    assert cleaned == [str(extra1.resolve()), str(extra2.resolve())]

    monkeypatch.setattr(config, "rag_extra_workspaces", [str(extra1), str(extra2)], raising=False)
    assert resolve_rag_workspaces() == [str(active.resolve()), str(extra1.resolve()), str(extra2.resolve())]

    monkeypatch.setattr(config, "workspace_path", "", raising=False)
    assert resolve_rag_workspaces() == []


def test_config_handler_roundtrips_extra_workspaces(tmp_path: Path, monkeypatch, _restore_workspace_settings) -> None:
    from sidecar.handlers.config_handler import ConfigHandler

    active = _mk_ws(tmp_path, "active")
    extra = _mk_ws(tmp_path, "extra")
    monkeypatch.setattr("config.app_config.AppConfig.save", lambda self, *a, **k: (True, "ok"))
    monkeypatch.setattr(config, "workspace_path", str(active), raising=False)
    monkeypatch.setattr(config, "rag_extra_workspaces", [], raising=False)
    handler = ConfigHandler(SimpleNamespace(_ctx=SimpleNamespace(config=config, logger=None)))

    assert handler._get_ui_config({})["rag_extra_workspaces"] == []
    result = handler._save_ui_config(
        {"rag_extra_workspaces": [str(extra), str(active), str(tmp_path / "missing"), str(extra)]}
    )
    assert result["success"] is True
    assert config.rag_extra_workspaces == [str(extra.resolve())]
    assert result["rag_extra_workspaces"] == [str(extra.resolve())]
    assert handler._get_ui_config({})["rag_extra_workspaces"] == [str(extra.resolve())]


def test_retrieve_fans_out_over_workspaces_and_tags_results(
    tmp_path: Path, monkeypatch, _restore_workspace_settings
) -> None:
    from sidecar.rag import retriever

    ws_a = _mk_ws(tmp_path, "alpha")
    ws_b = _mk_ws(tmp_path, "beta")
    ws_a_norm = str(ws_a.resolve())
    ws_b_norm = str(ws_b.resolve())
    monkeypatch.setattr(config, "workspace_path", str(ws_a), raising=False)
    monkeypatch.setattr(config, "rag_extra_workspaces", [str(ws_b)], raising=False)
    monkeypatch.setattr(config, "rag_rerank_enabled", False)
    monkeypatch.setattr(config, "rag_hyde_enabled", False)
    monkeypatch.setattr(config, "rag_semantic_expand", False)
    monkeypatch.setattr(config, "rag_lightrag_mode", "off")
    monkeypatch.setattr(retriever, "_get_cached", lambda *_a, **_k: None)
    monkeypatch.setattr(retriever, "_set_cached", lambda *_a, **_k: None)
    monkeypatch.setattr("sidecar.rag.embedder.encode_query", lambda _q: {"dense_vec": [0.1, 0.2]})
    calls: list[str] = []

    def fake_hybrid(workspace, **_kw):
        calls.append(workspace)
        if workspace == ws_b_norm:
            return [
                {"id": "b1", "content": "beta evidence", "file_path": "Notes/b.md", "file_name": "b.md", "score": 0.42}
            ]
        return [
            {"id": "a1", "content": "alpha one", "file_path": "Notes/a.md", "file_name": "a.md", "score": 0.9},
            {"id": "a2", "content": "alpha two", "file_path": "Notes/a2.md", "file_name": "a2.md", "score": 0.85},
        ]

    monkeypatch.setattr("sidecar.rag.index.hybrid_search", fake_hybrid)
    monkeypatch.setattr("sidecar.rag.index.index_exists", lambda _ws: True)
    monkeypatch.setattr("sidecar.rag.context_expand.expand_retrieval_context", lambda results, **_k: results)

    out = retriever.retrieve("问题")
    assert calls == [ws_a_norm, ws_b_norm]
    rows = out["results"]
    by_ws = {row["workspace"]: row for row in rows}
    assert set(by_ws) == {ws_a_norm, ws_b_norm}
    assert by_ws[ws_b_norm]["file_path"] == "Notes/b.md"
    assert all(row.get("workspace") for row in rows)
    debug = out["retrieval_debug"]
    assert debug["workspaces"] == [ws_a_norm, ws_b_norm]
    assert debug["kb_hits"] == {ws_a_norm: 2, ws_b_norm: 1}


def test_retrieve_single_workspace_when_no_extras(tmp_path: Path, monkeypatch, _restore_workspace_settings) -> None:
    from sidecar.rag import retriever

    ws = _mk_ws(tmp_path, "only")
    ws_norm = str(ws.resolve())
    monkeypatch.setattr(config, "workspace_path", str(ws), raising=False)
    monkeypatch.setattr(config, "rag_extra_workspaces", [], raising=False)
    monkeypatch.setattr(config, "rag_rerank_enabled", False)
    monkeypatch.setattr(config, "rag_hyde_enabled", False)
    monkeypatch.setattr(config, "rag_semantic_expand", False)
    monkeypatch.setattr(config, "rag_lightrag_mode", "off")
    monkeypatch.setattr(retriever, "_get_cached", lambda *_a, **_k: None)
    monkeypatch.setattr(retriever, "_set_cached", lambda *_a, **_k: None)
    monkeypatch.setattr("sidecar.rag.embedder.encode_query", lambda _q: {"dense_vec": [0.1]})
    calls: list[str] = []

    def fake_hybrid(workspace, **_kw):
        calls.append(workspace)
        return [{"id": "only1", "content": "solo", "file_path": "Notes/solo.md", "score": 0.8}]

    monkeypatch.setattr("sidecar.rag.index.hybrid_search", fake_hybrid)
    monkeypatch.setattr("sidecar.rag.context_expand.expand_retrieval_context", lambda results, **_k: results)

    out = retriever.retrieve("问题")
    assert calls == [ws_norm]
    assert [row["file_path"] for row in out["results"]] == ["Notes/solo.md"]
    assert out["results"][0]["workspace"] == ws_norm


def test_retrieve_skips_extra_workspace_without_index(tmp_path: Path, monkeypatch, _restore_workspace_settings) -> None:
    from sidecar.rag import retriever

    ws_a = _mk_ws(tmp_path, "alpha")
    ws_b = _mk_ws(tmp_path, "beta")
    monkeypatch.setattr(config, "workspace_path", str(ws_a), raising=False)
    monkeypatch.setattr(config, "rag_extra_workspaces", [str(ws_b)], raising=False)
    monkeypatch.setattr(config, "rag_rerank_enabled", False)
    monkeypatch.setattr(config, "rag_hyde_enabled", False)
    monkeypatch.setattr(config, "rag_semantic_expand", False)
    monkeypatch.setattr(config, "rag_lightrag_mode", "off")
    monkeypatch.setattr(retriever, "_get_cached", lambda *_a, **_k: None)
    monkeypatch.setattr(retriever, "_set_cached", lambda *_a, **_k: None)
    monkeypatch.setattr("sidecar.rag.embedder.encode_query", lambda _q: {"dense_vec": [0.1]})
    calls: list[str] = []

    def fake_hybrid(workspace, **_kw):
        calls.append(workspace)
        return [{"id": "a1", "content": "alpha", "file_path": "Notes/a.md", "score": 0.8}]

    monkeypatch.setattr("sidecar.rag.index.hybrid_search", fake_hybrid)
    monkeypatch.setattr("sidecar.rag.index.index_exists", lambda _ws: False)
    monkeypatch.setattr("sidecar.rag.context_expand.expand_retrieval_context", lambda results, **_k: results)

    out = retriever.retrieve("问题")
    assert calls == [str(ws_a.resolve())]
    assert [row["file_path"] for row in out["results"]] == ["Notes/a.md"]
    assert out["retrieval_debug"]["skipped_workspaces"] == [str(ws_b.resolve())]


def test_cache_key_distinguishes_workspace_sets(tmp_path: Path, monkeypatch, _restore_workspace_settings) -> None:
    from sidecar.rag import retriever

    monkeypatch.setattr(config, "workspace_path", str(tmp_path), raising=False)
    monkeypatch.setattr(config, "rag_lightrag_mode", "off")
    key_single = retriever._cache_key("q", None, None, workspaces=["/ws/a"])
    key_multi = retriever._cache_key("q", None, None, workspaces=["/ws/a", "/ws/b"])
    assert key_single != key_multi


def test_context_expand_reads_links_and_survey_from_requested_workspace(tmp_path: Path) -> None:
    from sidecar.rag.context_expand import expand_retrieval_context

    ws_a = _mk_ws(tmp_path, "active")
    ws_b = _mk_ws(tmp_path, "beta")
    (ws_b / "wiki").mkdir(parents=True)
    survey = ws_b / "wiki" / "Agent_综述.md"
    survey.write_text("---\ntopic: AI > Agent\n---\n\n# 综述\n\nBeta survey.", encoding="utf-8")
    (ws_b / "Notes" / "a.md").write_text("# A", encoding="utf-8")
    (ws_b / "Notes" / "b.md").write_text("# B linked", encoding="utf-8")
    links_path = ws_b / ".links.json"
    links_text = '{"links":[{"from":"Notes/a.md","to":"Notes/b.md","status":"confirmed","reason":"test"}]}'
    links_path.write_text(links_text, encoding="utf-8")
    config_snapshot = config.workspace_path
    try:
        config.workspace_path = str(ws_a)
        hits = [
            {
                "id": "chunk1",
                "content": "beta chunk",
                "file_path": "Notes/a.md",
                "file_name": "a.md",
                "topic": "AI > Agent",
                "score": 0.9,
            }
        ]
        expanded = expand_retrieval_context(hits, topics=["AI > Agent"], workspace=str(ws_b))
    finally:
        config.workspace_path = config_snapshot

    types = {row.get("source_type") for row in expanded}
    assert "survey" in types
    assert "backlink" in types
    backlink = next(row for row in expanded if row.get("source_type") == "backlink")
    assert backlink["file_path"] == "Notes/b.md"
    assert links_path.read_text(encoding="utf-8") == links_text


def test_build_rag_context_blocks_tags_external_workspace(tmp_path: Path, monkeypatch) -> None:
    from sidecar.rag.chat_answer import build_rag_context_blocks

    ws_a = _mk_ws(tmp_path, "alpha")
    ws_b = _mk_ws(tmp_path, "beta")
    monkeypatch.setattr(config, "workspace_path", str(ws_a), raising=False)

    blocks = build_rag_context_blocks(
        [
            {
                "source_type": "vector",
                "file_path": "Notes/a.md",
                "file_name": "a.md",
                "content": "active note body",
                "score": 0.9,
                "workspace": str(ws_a.resolve()),
            },
            {
                "source_type": "vector",
                "file_path": "Notes/b.md",
                "file_name": "b.md",
                "content": "extra note body",
                "score": 0.8,
                "workspace": str(ws_b.resolve()),
            },
        ],
        [
            {
                "content": "beta object",
                "source_label": "BetaObj",
                "mention_path": "Notes/b.md",
                "object_kind": "entity",
                "workspace": str(ws_b.resolve()),
            }
        ],
        [],
        [],
        [],
    )
    by_path = {c["file_path"]: c for c in blocks.citations if isinstance(c["index"], int)}
    assert by_path["Notes/a.md"]["workspace"] == str(ws_a.resolve())
    assert by_path["Notes/a.md"]["kb_name"] == "alpha"
    assert "external_workspace" not in by_path["Notes/a.md"]
    assert by_path["Notes/b.md"]["workspace"] == str(ws_b.resolve())
    assert by_path["Notes/b.md"]["kb_name"] == "beta"
    assert by_path["Notes/b.md"]["external_workspace"] is True
    object_cite = next(c for c in blocks.citations if c["source_type"] == "object")
    assert object_cite["external_workspace"] is True
    assert object_cite["kb_name"] == "beta"


def test_collect_object_and_relations_fans_out_per_workspace(tmp_path: Path, monkeypatch) -> None:
    from sidecar.rag import chat_answer

    ws_a = _mk_ws(tmp_path, "alpha")
    ws_b = _mk_ws(tmp_path, "beta")
    ws_a_norm = str(ws_a.resolve())
    ws_b_norm = str(ws_b.resolve())
    object_calls: list[str] = []
    relation_calls: list[tuple[str, list[str]]] = []

    def fake_objects(workspace, _question, **_kw):
        object_calls.append(workspace)
        return [{"object_id": f"o-{Path(workspace).name}", "content": "obj", "source_label": "Obj"}]

    def fake_relations(workspace, objects):
        relation_calls.append((workspace, [o["object_id"] for o in objects]))
        return [{"relation_id": f"r-{Path(workspace).name}", "source_name": "a", "target_name": "b"}]

    monkeypatch.setattr("sidecar.rag.object_context.retrieve_object_context", fake_objects)
    monkeypatch.setattr("sidecar.rag.relation_context.retrieve_relation_context", fake_relations)

    objects, relations, paths = chat_answer._collect_object_and_relations(
        {"degraded": []}, "问题", None, None, workspaces=[ws_a_norm, ws_b_norm]
    )
    assert object_calls == [ws_a_norm, ws_b_norm]
    assert relation_calls == [
        (ws_a_norm, ["o-alpha"]),
        (ws_b_norm, ["o-beta"]),
    ]
    assert [o["workspace"] for o in objects] == [ws_a_norm, ws_b_norm]
    assert [r["workspace"] for r in relations] == [ws_a_norm, ws_b_norm]
    assert paths == []


def test_read_file_raw_allows_whitelisted_extra_workspace_only(
    tmp_path: Path, monkeypatch, _restore_workspace_settings
) -> None:
    import base64

    from sidecar.handlers.files_handler import FilesHandler

    active = _mk_ws(tmp_path, "active")
    extra = _mk_ws(tmp_path, "extra")
    forbidden = _mk_ws(tmp_path, "forbidden")
    (active / "README.md").write_text("active", encoding="utf-8")
    extra_file = extra / "Notes" / "extra.md"
    extra_file.write_text("extra body", encoding="utf-8")
    (forbidden / "Notes" / "secret.md").write_text("secret", encoding="utf-8")
    monkeypatch.setattr(config, "workspace_path", str(active), raising=False)
    monkeypatch.setattr(config, "rag_extra_workspaces", [str(extra)], raising=False)
    handler = FilesHandler(SimpleNamespace())

    ok = handler._read_file_raw({"path": "Notes/extra.md", "workspace": str(extra)})
    assert ok["success"] is True
    assert base64.b64decode(ok["content"]).decode("utf-8") == "extra body"

    denied = handler._read_file_raw({"path": "Notes/secret.md", "workspace": str(forbidden)})
    assert denied["success"] is False

    traversal = handler._read_file_raw({"path": "../forbidden/Notes/secret.md", "workspace": str(extra)})
    assert traversal["success"] is False

    active_ok = handler._read_file_raw({"path": "README.md", "workspace": str(active)})
    assert active_ok["success"] is True
