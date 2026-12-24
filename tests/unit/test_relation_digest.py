from __future__ import annotations

import ast
from pathlib import Path

import pytest
from sidecar.semantic import relation_digest
from sidecar.semantic.detail import build_object_detail
from sidecar.semantic.governance import update_relation_status
from sidecar.semantic.graph_data import get_semantic_graph_data
from sidecar.semantic.object_wiki import build_object_page
from sidecar.semantic.relation_types import (
    LLM_RELATION_TYPES,
    PENDING_RELATION_TYPES,
    RELATION_TYPE_CODES,
    RELATION_TYPES,
    SYMMETRIC_RELATION_TYPES,
)
from sidecar.semantic.store import SemanticStore

from config import config

PENDING_CODE = sorted(PENDING_RELATION_TYPES)[0]
ACTIVE_LLM_CODE = sorted(LLM_RELATION_TYPES - PENDING_RELATION_TYPES)[0]
SYM_CODE = sorted(SYMMETRIC_RELATION_TYPES)[0]
RULE_CODE = next(t.code for t in RELATION_TYPES if t.tier == "rule")


def _seed_store(ws: Path) -> SemanticStore:
    ws.mkdir(parents=True, exist_ok=True)
    store = SemanticStore(ws)
    store.initialize()
    with store.connect() as conn:
        for i in range(1, 5):
            conn.execute(
                """INSERT INTO documents(id, path, content_hash, title, topic, compiled_at)
                   VALUES(?, ?, ?, ?, 'AI', '2026-12-25T00:00:00Z')""",
                (f"d{i}", f"Notes/AI/doc{i}.md", f"h{i}", f"Doc {i}"),
            )
            for j in range(1, 4):
                conn.execute(
                    """INSERT INTO blocks(id, document_id, block_type, heading_path_json, ordinal,
                                          content, content_hash, start_line, end_line)
                       VALUES(?, ?, 'paragraph', '[]', ?, 'evidence body text', ?, ?, ?)""",
                    (f"d{i}b{j}", f"d{i}", j - 1, f"bh{i}{j}", 1, 10),
                )
        for eid, name in (
            ("e1", "AlphaCore"),
            ("e2", "BetaNet"),
            ("e3", "GammaX"),
            ("e4", "DeltaY"),
            ("e5", "ZetaRejectedNeighbor"),
        ):
            conn.execute(
                """INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)
                   VALUES(?, ?, 'product', 'desc', 0.9, 'active')""",
                (eid, name),
            )
            for bkid in ("d1b1", "d2b1"):
                conn.execute(
                    "INSERT INTO semantic_mentions(object_id, object_kind, block_id) VALUES(?, 'entity', ?)",
                    (eid, bkid),
                )
    return store


def _insert_edge(
    store: SemanticStore,
    rid: str,
    source: str,
    target: str,
    rtype: str,
    *,
    block_id: str | None = None,
    status: str = "active",
    confidence: float = 0.8,
    evidence: str = "evidence body text",
) -> None:
    with store.connect() as conn:
        conn.execute(
            """INSERT INTO relations(id, source_id, relation_type, target_id, confidence, block_id,
                                     origin, edge_status, evidence_text)
               VALUES(?, ?, ?, ?, ?, ?, 'llm', ?, ?)""",
            (rid, source, rtype, target, confidence, block_id, status, evidence),
        )


def _statuses(store: SemanticStore) -> dict[str, str]:
    with store.connect() as conn:
        return {row["id"]: row["edge_status"] for row in conn.execute("SELECT id, edge_status FROM relations")}


def test_module_has_zero_hardcoded_relation_type_strings_and_keeps_13_types() -> None:
    assert len(RELATION_TYPES) == 13
    path = Path(relation_digest.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    str_literals = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not (str_literals & RELATION_TYPE_CODES)


def test_new_metadata_pending_type_auto_joins_digestion_without_code_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _seed_store(tmp_path / "ws")
    extra_code = "FUTURE_SYNTH_EDGE"
    monkeypatch.setattr(relation_digest, "RELATION_TYPE_CODES", RELATION_TYPE_CODES | {extra_code})
    monkeypatch.setattr(relation_digest, "PENDING_RELATION_TYPES", PENDING_RELATION_TYPES | {extra_code})

    _insert_edge(store, "r-extra-1", "e1", "e2", extra_code, block_id="d1b1", status="pending", confidence=0.75)
    _insert_edge(store, "r-extra-2", "e1", "e2", extra_code, block_id="d2b1", status="pending", confidence=0.8)

    out = relation_digest.digest_relations(store, auto_confirm=True, materialize=False)
    assert out["corroborated_promoted"] == 2
    assert out["promoted_pending"] == 2
    assert out["remaining_pending"] == 0
    assert _statuses(store) == {"r-extra-1": "active", "r-extra-2": "active"}


def test_symmetric_canonicalization_and_same_block_dedup_preserves_block_weight(tmp_path: Path) -> None:
    store = _seed_store(tmp_path / "ws")
    s_lo, s_hi = sorted(("e1", "e2"))
    _insert_edge(store, "sym-rev", s_hi, s_lo, SYM_CODE, block_id="d1b1", confidence=0.7)
    _insert_edge(store, "sym-can", s_lo, s_hi, SYM_CODE, block_id="d1b1", confidence=0.92)
    _insert_edge(store, "sym-other-block", s_lo, s_hi, SYM_CODE, block_id="d2b1", confidence=0.6)

    out = relation_digest.digest_relations(store, auto_confirm=False, materialize=False)
    assert out["merged_duplicates"] == 1

    with store.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM relations")]
    assert len(rows) == 2
    assert all(r["source_id"] < r["target_id"] for r in rows)
    assert len({r["block_id"] for r in rows}) == 2
    b1_row = next(r for r in rows if r["block_id"] == "d1b1")
    assert b1_row["confidence"] == 0.92


def test_cleanup_invalid_selfloop_dangling_keeps_rule_document_edge(tmp_path: Path) -> None:
    store = _seed_store(tmp_path / "ws")
    _insert_edge(store, "rule-doc", "e1", "d1", RULE_CODE, block_id=None, status="active", confidence=1.0)
    _insert_edge(store, "self-loop", "e1", "e1", ACTIVE_LLM_CODE, block_id="d1b1")
    _insert_edge(store, "dangling", "e1", "no-such-object", ACTIVE_LLM_CODE, block_id="d1b1")
    _insert_edge(store, "unknown-type", "e1", "e2", "NOT_REGISTERED_TYPE", block_id="d1b1")
    _insert_edge(store, "good", "e1", "e2", ACTIVE_LLM_CODE, block_id="d1b1")

    out = relation_digest.digest_relations(store, auto_confirm=False, materialize=False)
    remaining = _statuses(store)
    assert set(remaining) == {"rule-doc", "good"}
    assert out["removed_invalid_type"] == 1
    assert out["removed_dangling_or_selfloop"] == 2


def test_manual_decision_survives_block_reextraction(tmp_path: Path) -> None:
    store = _seed_store(tmp_path / "ws")
    entities = [
        {"id": "e1", "canonical_name": "AlphaCore", "entity_type": "product", "description": "d", "confidence": 0.9},
        {"id": "e2", "canonical_name": "BetaNet", "entity_type": "product", "description": "d", "confidence": 0.9},
    ]
    relations = [
        {
            "source_name": "AlphaCore",
            "target_name": "BetaNet",
            "relation_type": PENDING_CODE,
            "confidence": 0.8,
            "evidence_text": "evidence body text",
        },
        {
            "source_name": "BetaNet",
            "target_name": "AlphaCore",
            "relation_type": ACTIVE_LLM_CODE,
            "confidence": 0.8,
            "evidence_text": "evidence body text",
        },
    ]
    store.save_block_extraction(
        block_id="d1b1",
        block_hash="v1",
        prompt_version=1,
        extracted_at="2026-12-25T00:00:00Z",
        concepts=[],
        entities=entities,
        relations=relations,
    )
    with store.connect() as conn:
        rows = {r["relation_type"]: r["id"] for r in conn.execute("SELECT id, relation_type FROM relations")}
    assert update_relation_status(store, relation_id=rows[PENDING_CODE], status="active")["success"] is True
    assert update_relation_status(store, relation_id=rows[ACTIVE_LLM_CODE], status="rejected")["success"] is True

    # Re-run block extraction (simulates recompile of unchanged note text).
    store.save_block_extraction(
        block_id="d1b1",
        block_hash="v1",
        prompt_version=1,
        extracted_at="2026-12-25T01:00:00Z",
        concepts=[],
        entities=entities,
        relations=relations,
    )
    after = {}
    with store.connect() as conn:
        for r in conn.execute("SELECT relation_type, edge_status FROM relations"):
            after[r["relation_type"]] = r["edge_status"]
    assert after[PENDING_CODE] == "active"
    assert after[ACTIVE_LLM_CODE] == "rejected"


def test_pending_absorption_cross_doc_corroboration_hold_and_idempotency(tmp_path: Path) -> None:
    store = _seed_store(tmp_path / "ws")
    # Triple T1 already active in doc1; identical pending in doc2 should be absorbed into active.
    _insert_edge(store, "t1-active", "e1", "e2", PENDING_CODE, block_id="d1b1", status="active", confidence=0.8)
    _insert_edge(store, "t1-pend", "e1", "e2", PENDING_CODE, block_id="d2b1", status="pending", confidence=0.5)
    # Triple T2 has two independent documents pending -> corroborated promotion.
    _insert_edge(store, "t2-a", "e2", "e3", PENDING_CODE, block_id="d1b2", status="pending", confidence=0.75)
    _insert_edge(store, "t2-b", "e2", "e3", PENDING_CODE, block_id="d2b2", status="pending", confidence=0.72)
    # Triple T3 only in one document and not active yet -> remains pending.
    _insert_edge(store, "t3-only", "e3", "e4", PENDING_CODE, block_id="d1b3", status="pending", confidence=0.85)
    # Triple T4 manually held pending by user despite existing active -> must NOT auto-promote.
    _insert_edge(store, "t4-active", "e4", "e1", PENDING_CODE, block_id="d1b1", status="active", confidence=0.8)
    _insert_edge(store, "t4-held", "e4", "e1", PENDING_CODE, block_id="d3b1", status="pending", confidence=0.9)
    update_relation_status(store, relation_id="t4-held", status="pending")

    out = relation_digest.digest_relations(
        store, auto_confirm=True, min_documents=2, min_confidence=0.6, materialize=False
    )
    st = _statuses(store)
    assert st["t1-pend"] == "active"
    assert st["t2-a"] == "active" and st["t2-b"] == "active"
    assert st["t3-only"] == "pending"
    assert st["t4-held"] == "pending"
    assert out["absorbed_into_active"] >= 1
    assert out["corroborated_promoted"] == 2
    assert out["promoted_pending"] == out["absorbed_into_active"] + out["corroborated_promoted"]

    second = relation_digest.digest_relations(store, auto_confirm=True, materialize=False)
    assert second["promoted_pending"] == 0
    assert second["merged_duplicates"] == 0
    assert second["removed_invalid_type"] + second["removed_dangling_or_selfloop"] == 0
    assert second["applied_decisions"] == 0


def test_dry_run_computes_counts_without_writing_db(tmp_path: Path) -> None:
    store = _seed_store(tmp_path / "ws")
    _insert_edge(store, "dry-a", "e1", "e2", PENDING_CODE, block_id="d1b1", status="pending", confidence=0.8)
    _insert_edge(store, "dry-b", "e1", "e2", PENDING_CODE, block_id="d2b1", status="pending", confidence=0.8)

    before = _statuses(store)
    assert relation_digest.load_last_digest_summary(store) is None
    out = relation_digest.digest_relations(store, auto_confirm=True, dry_run=True, materialize=True)
    assert out["dry_run"] is True
    assert out["promoted_pending"] == 2
    assert out["materialized_documents"] == 0
    assert _statuses(store) == before
    assert relation_digest.load_last_digest_summary(store) is None


def test_rejected_edges_hidden_from_graph_detail_and_wiki_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    store = _seed_store(ws)
    _insert_edge(store, "rel-live", "e1", "e5", ACTIVE_LLM_CODE, block_id="d1b1", status="active", confidence=0.9)
    _insert_edge(store, "rel-pend", "e1", "e2", PENDING_CODE, block_id="d1b1", status="pending", confidence=0.7)

    g_before = get_semantic_graph_data(str(ws), limit=50)
    assert any(e["relation_type"] == ACTIVE_LLM_CODE for e in g_before["edges"])
    d_before = build_object_detail(store, "entity", "e1")
    assert any(r["object_id"] == "e5" for r in d_before["item"]["related"])
    w_before = build_object_page(store, "entity", "e1")
    assert "ZetaRejectedNeighbor" in w_before["content"]

    update_relation_status(store, relation_id="rel-live", status="rejected")

    g_after = get_semantic_graph_data(str(ws), limit=50)
    assert not any(e["relation_type"] == ACTIVE_LLM_CODE for e in g_after["edges"])
    # Pending edges remain visible as dimmed graph edges per existing convention.
    assert any(e["relation_type"] == PENDING_CODE for e in g_after["edges"])
    d_after = build_object_detail(store, "entity", "e1")
    assert not any(r["object_id"] == "e5" for r in d_after["item"]["related"])
    w_after = build_object_page(store, "entity", "e1")
    assert "ZetaRejectedNeighbor" not in w_after["content"]
    assert "BetaNet" in w_after["content"]


def test_entity_merge_canonicalizes_symmetric_and_remaps_decisions(tmp_path: Path) -> None:
    from sidecar.semantic.entity_merge import merge_entities

    store = _seed_store(tmp_path / "ws")
    with store.connect() as conn:
        for eid, name in (("m_a_src", "MergeSrc"), ("m_z_keeper", "MergeKeeper"), ("m_c_third", "ThirdNode")):
            conn.execute(
                """INSERT INTO entities(id, canonical_name, entity_type, description, confidence, status)
                   VALUES(?, ?, 'product', 'd', 0.9, 'active')""",
                (eid, name),
            )
    # Canonical pre-merge edge c_third < m_a_src.
    _insert_edge(store, "s1", "m_c_third", "m_a_src", SYM_CODE, block_id="d1b1", confidence=0.9)
    # Also edge from keeper to third on another block (m_z_keeper > m_c_third so non-canonical order here is fixed by digest).
    _insert_edge(store, "s2", "m_c_third", "m_z_keeper", SYM_CODE, block_id="d2b1", confidence=0.85)
    update_relation_status(store, relation_id="s1", status="rejected")

    res = merge_entities(store, "m_a_src", "m_z_keeper", rebuild=False)
    assert res["success"] is True, res

    with store.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM relations WHERE relation_type = ?", (SYM_CODE,))]
    assert rows
    assert all(r["source_id"] < r["target_id"] for r in rows)
    # All endpoints now keeper + third; canonical pairs across distinct blocks keep block weight.
    assert all(r["source_id"] == "m_c_third" and r["target_id"] == "m_z_keeper" for r in rows)
    by_block = {r["block_id"]: r["edge_status"] for r in rows}
    # Decision was recorded for the d1b1 claim only; the independent d2b1 claim stays active.
    assert by_block.get("d1b1") == "rejected"
    assert by_block.get("d2b1") == "active"


def test_compiler_digest_hook_order_switch_and_failure_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sidecar.semantic import compiler

    ws = tmp_path / "ws"
    _seed_store(ws)
    note = ws / "Notes" / "AI" / "doc1.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text("# Doc 1\n\nevidence body text\n", encoding="utf-8")
    order: list[str] = []

    monkeypatch.setattr(
        compiler,
        "compile_note_semantics",
        lambda _w, _f: {
            "success": True,
            "file": "Notes/AI/doc1.md",
            "document_id": "d1",
            "blocks": 1,
            "affected_objects": [],
            "affected_topics": [],
        },
    )
    monkeypatch.setattr(
        "sidecar.semantic.extractor.extract_document_semantics",
        lambda _s, _d: {"extracted": 1, "failed": 0, "pending": False, "failures": []},
    )

    def fake_materialize(_store, _doc_ids, **_kw):
        order.append("materialize")
        return {"entities": 1, "concepts": 0, "topics": 0, "removed": {}, "failures": []}

    monkeypatch.setattr("sidecar.semantic.materializer.materialize_documents", fake_materialize)

    def fake_digest(_store, **kwargs):
        order.append("digest")
        assert kwargs.get("materialize") is False
        return {"promoted_pending": 3, "remaining_pending": 0}

    monkeypatch.setattr("sidecar.semantic.relation_digest.digest_relations", fake_digest)
    monkeypatch.setattr(config, "relation_digest_enabled", True, raising=False)
    stats = compiler.compile_semantic_batch(ws, [note])
    assert order == ["digest", "materialize"]
    assert stats["relation_digest"]["promoted_pending"] == 3

    order.clear()
    monkeypatch.setattr(config, "relation_digest_enabled", False, raising=False)
    compiler.compile_semantic_batch(ws, [note])
    assert order == ["materialize"]

    def boom_digest(_store, **kwargs):
        raise RuntimeError("digest boom")

    monkeypatch.setattr(config, "relation_digest_enabled", True, raising=False)
    monkeypatch.setattr("sidecar.semantic.relation_digest.digest_relations", boom_digest)
    stats_err = compiler.compile_semantic_batch(ws, [note])
    assert any(f.get("file") == "<relation-digest>" for f in stats_err["failures"])
    assert stats_err["documents"] == 1


def test_retry_failed_blocks_includes_digest_even_with_no_failed_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sidecar.semantic import compiler

    store = _seed_store(tmp_path / "ws")
    monkeypatch.setattr(config, "relation_digest_enabled", True, raising=False)
    out = compiler.retry_failed_blocks(store, limit=10)
    assert out["failed_blocks"] == 0
    assert "relation_digest" in out


def test_background_digest_if_due_runs_and_respects_switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = tmp_path / "ws"
    store = _seed_store(ws)
    _insert_edge(store, "bg-a", "e1", "e2", PENDING_CODE, block_id="d1b1", status="pending", confidence=0.8)
    _insert_edge(store, "bg-b", "e1", "e2", PENDING_CODE, block_id="d2b1", status="pending", confidence=0.8)

    monkeypatch.setattr(config, "relation_digest_enabled", True, raising=False)
    monkeypatch.setattr(relation_digest, "_AUTO_LAST_RUN", {}, raising=False)
    assert relation_digest.run_relation_digest_if_due(str(ws), interval_seconds=60.0) is True
    # Throttled immediately afterwards.
    assert relation_digest.run_relation_digest_if_due(str(ws), interval_seconds=60.0) is False
    st = _statuses(store)
    assert st["bg-a"] == "active" and st["bg-b"] == "active"

    monkeypatch.setattr(config, "relation_digest_enabled", False, raising=False)
    monkeypatch.setattr(relation_digest, "_AUTO_LAST_RUN", {}, raising=False)
    assert relation_digest.run_relation_digest_if_due(str(ws), interval_seconds=0) is False


def test_handler_config_and_frontend_wiring(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from sidecar.handlers.semantic_handler import SemanticHandler

    ws = tmp_path / "ws"
    _seed_store(ws)
    monkeypatch.setattr(config, "workspace_path", str(ws), raising=False)
    monkeypatch.setattr(config, "relation_digest_enabled", True, raising=False)

    server = SimpleNamespace(_ctx=SimpleNamespace(config=config), _send_response=lambda _p: None)
    handler = SemanticHandler(server)

    registered: list[tuple] = []

    class _R:
        def register(self, name, fn, **kw):
            registered.append((name, kw))

    handler.register_routes(_R())
    entry = next((kw for name, kw in registered if name == "digest_semantic_relations"), None)
    assert entry is not None
    assert entry.get("slow") is True
    assert entry.get("params_model") is not None

    res = handler._digest_relations({})
    assert res["success"] is True
    assert "digest" in res

    root = Path(__file__).resolve().parents[2]
    html = (root / "webui" / "index.html").read_text(encoding="utf-8")
    assert "settings-relation-digest-enabled" in html
    assert "relation-digest-run-btn" in html

    ts = (root / "webui" / "js" / "settings-ai.ts").read_text(encoding="utf-8")
    assert "relation_digest_enabled" in ts and "digestSemanticRelations" in ts and "relation-digest-run-btn" in ts
    assert ".auto." not in ts

    api_ts = (root / "webui" / "js" / "api.ts").read_text(encoding="utf-8")
    assert "digest_semantic_relations" in api_ts
    assert "digestSemanticRelations" in (root / "webui" / "js" / "globals.d.ts").read_text(encoding="utf-8")

    assert config.relation_digest_min_documents >= 1
    assert 0.0 < config.relation_digest_min_confidence <= 1.0

    import json

    for name in ("zh-CN.json", "en.json"):
        loc = json.loads((root / "webui" / "locales" / name).read_text(encoding="utf-8"))
        for key in (
            "relationDigestLabel",
            "relationDigestDesc",
            "relationDigestRunBtn",
            "relationDigestRunning",
            "relationDigestDone",
            "relationDigestFailed",
        ):
            assert loc["settings"].get(key), f"{name} missing settings.{key}"
