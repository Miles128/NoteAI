"""回答阶段离线修复提案闭环测试。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from sidecar.rag.answer_feedback import submit_feedback
from sidecar.rag.answer_repair import (
    collect_failure_clusters,
    list_proposals,
    parse_proposal,
    proposals_path,
    propose_for_cluster,
    run_repair_proposals,
    update_proposal_status,
)
from sidecar.rag.answer_trace import record_answer_trace

ROOT = Path(__file__).resolve().parents[2]


def _load_script():
    spec = importlib.util.spec_from_file_location("answer_repair_script", ROOT / "scripts" / "answer_repair.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _seed_bad_trace(tmp_path, trace_id: str, answer: str = "结论 [9]。") -> None:
    record_answer_trace(
        tmp_path,
        trace_id=trace_id,
        question=f"问题 {trace_id}",
        answer=answer,
        citations=[],
        question_shape="define",
    )


def _proposal_json(**overrides) -> str:
    base = {
        "failure_mode": "deterministic:citation_out_of_range",
        "attribution": "answer_stage",
        "patch_target": "prompts/yaml/rag_assistant.yaml",
        "proposed_change": "在引用规则中明确禁止编造编号，并强化 [n] 仅能来自引用列表。",
        "rationale": "多例正文引用了不存在的编号",
        "regression_checks": ["scripts/answer_eval.py 确定性通过率不下降"],
    }
    base.update(overrides)
    return json.dumps(base, ensure_ascii=False)


class TestCollectClusters:
    def test_groups_deterministic_failures_by_code(self, tmp_path) -> None:
        _seed_bad_trace(tmp_path, "t1")
        _seed_bad_trace(tmp_path, "t2")
        clusters = collect_failure_clusters(tmp_path, min_support=2)
        assert len(clusters) == 1
        cluster = clusters[0]
        assert cluster["failure_mode"] == "deterministic:citation_out_of_range"
        assert cluster["count"] == 2 and cluster["repairable_by_answer_stage"] is True
        assert {e["trace_id"] for e in cluster["evidence"]} == {"t1", "t2"}
        assert collect_failure_clusters(tmp_path, min_support=3) == []

    def test_groups_negative_feedback_and_attribution(self, tmp_path) -> None:
        for trace_id in ("t1", "t2", "t3", "t4"):
            record_answer_trace(
                tmp_path,
                trace_id=trace_id,
                question=f"q-{trace_id}",
                answer="正常 [1]。",
                citations=[{"index": 1, "source_type": "vector"}],
            )
        submit_feedback(tmp_path, {"trace_id": "t1", "rating": "down", "tags": ["fabricated"]})
        submit_feedback(tmp_path, {"trace_id": "t2", "rating": 1, "tags": ["fabricated"]})
        # missing_evidence 只有 t3 一条，未达 min_support=2
        submit_feedback(tmp_path, {"trace_id": "t3", "rating": "down", "tags": ["missing_evidence"]})
        clusters = collect_failure_clusters(tmp_path, min_support=2)
        by_mode = {c["failure_mode"]: c for c in clusters}
        assert by_mode["feedback:fabricated"]["count"] == 2
        assert by_mode["feedback:fabricated"]["repairable_by_answer_stage"] is True
        assert "feedback:missing_evidence" not in by_mode
        # 正反馈不进簇
        submit_feedback(tmp_path, {"trace_id": "t4", "rating": "up"})
        assert "feedback:free_text" not in {c["failure_mode"] for c in collect_failure_clusters(tmp_path)}

    def test_non_answer_stage_repairable_false(self, tmp_path) -> None:
        record_answer_trace(tmp_path, trace_id="t1", question="q1", answer="a1", citations=[])
        record_answer_trace(tmp_path, trace_id="t2", question="q2", answer="a2", citations=[])
        submit_feedback(tmp_path, {"trace_id": "t1", "rating": "down", "tags": ["missing_evidence"]})
        submit_feedback(tmp_path, {"trace_id": "t2", "rating": "down", "tags": ["missing_evidence"]})
        clusters = collect_failure_clusters(tmp_path, min_support=2)
        target = [c for c in clusters if c["failure_mode"] == "feedback:missing_evidence"][0]
        assert target["attribution"] == "retrieval_stage"
        assert target["repairable_by_answer_stage"] is False


class TestProposals:
    def test_parse_proposal_requires_fields(self) -> None:
        cluster = {
            "failure_mode": "m",
            "attribution": "answer_stage",
            "trace_ids": [],
            "count": 1,
            "repairable_by_answer_stage": True,
        }
        assert parse_proposal("not json", cluster) is None
        assert parse_proposal('{"patch_target": "x"}', cluster) is None
        parsed = parse_proposal(_proposal_json(regression_checks="bad"), cluster)
        assert parsed["regression_checks"] == []

    def test_propose_persists_and_updates_status(self, tmp_path) -> None:
        _seed_bad_trace(tmp_path, "t1")
        _seed_bad_trace(tmp_path, "t2")
        seen: list[str] = []

        def fake(prompt: str) -> str:
            seen.append(prompt)
            return _proposal_json()

        result = run_repair_proposals(tmp_path, call_fn=fake)
        assert result["errors"] == []
        assert len(result["proposals"]) == 1
        proposal = result["proposals"][0]
        assert proposal["status"] == "proposed"
        assert "citation_out_of_range" in seen[0]
        assert proposals_path(tmp_path).exists()
        assert len(list_proposals(tmp_path)) == 1

        bad = update_proposal_status(tmp_path, proposal["proposal_id"], "nope")
        assert bad["success"] is False
        decided = update_proposal_status(tmp_path, proposal["proposal_id"], "approved", "同意试试")
        assert decided["success"] is True
        assert list_proposals(tmp_path)[0]["status"] == "approved"
        assert list_proposals(tmp_path)[0]["decision_note"] == "同意试试"
        missing = update_proposal_status(tmp_path, "missing", "approved")
        assert missing["success"] is False

    def test_excludes_non_repairable_clusters_unless_opted_in(self, tmp_path) -> None:
        record_answer_trace(tmp_path, trace_id="t1", question="q1", answer="a1", citations=[])
        record_answer_trace(tmp_path, trace_id="t2", question="q2", answer="a2", citations=[])
        submit_feedback(tmp_path, {"trace_id": "t1", "rating": "down", "tags": ["data_gap"]})
        submit_feedback(tmp_path, {"trace_id": "t2", "rating": "down", "tags": ["data_gap"]})
        result = run_repair_proposals(tmp_path, call_fn=lambda _p: _proposal_json())
        assert result["cluster_count"] == 1
        assert result["candidate_count"] == 0
        assert result["proposals"] == []
        opted = run_repair_proposals(tmp_path, call_fn=lambda _p: _proposal_json(), include_non_answer_stage=True)
        assert opted["candidate_count"] == 1 and len(opted["proposals"]) == 1

    def test_dry_run_does_not_call_llm_or_write(self, tmp_path) -> None:
        _seed_bad_trace(tmp_path, "t1")
        _seed_bad_trace(tmp_path, "t2")

        def boom(_prompt: str) -> str:
            raise AssertionError("must not call LLM in dry_run")

        result = run_repair_proposals(tmp_path, call_fn=boom, dry_run=True)
        assert result["proposals"] == [] and result["candidate_count"] == 1
        assert not proposals_path(tmp_path).exists()

    def test_llm_and_parse_errors_are_reported(self, tmp_path) -> None:
        _seed_bad_trace(tmp_path, "t1")
        _seed_bad_trace(tmp_path, "t2")
        cluster = collect_failure_clusters(tmp_path, min_support=2)[0]
        err = propose_for_cluster(tmp_path, cluster, call_fn=lambda _p: (_ for _ in ()).throw(RuntimeError("down")))
        assert err["success"] is False and "down" in err["message"]
        bad = propose_for_cluster(tmp_path, cluster, call_fn=lambda _p: "garbage")
        assert bad["success"] is False and "无法解析" in bad["message"]


class TestScript:
    def test_dry_run_list_and_decide_cli(self, tmp_path, capsys) -> None:
        module = _load_script()
        _seed_bad_trace(tmp_path, "t1")
        _seed_bad_trace(tmp_path, "t2")
        assert module.main(["--workspace", str(tmp_path), "--dry-run"]) == 0
        out = capsys.readouterr().out
        assert "citation_out_of_range" in out and "可修" in out
        assert module.main(["--workspace", str(tmp_path), "--list"]) == 0
        assert "暂无修复提案" in capsys.readouterr().out

        result = run_repair_proposals(tmp_path, call_fn=lambda _p: _proposal_json())
        pid = result["proposals"][0]["proposal_id"]
        assert module.main(["--workspace", str(tmp_path), "--list"]) == 0
        assert pid in capsys.readouterr().out
        assert (
            module.main(["--workspace", str(tmp_path), "--decide", pid, "--status", "rejected", "--note", "不采纳"])
            == 0
        )
        assert list_proposals(tmp_path)[0]["status"] == "rejected"
        assert module.main(["--workspace", str(tmp_path), "--decide", pid]) == 2
        assert module.main(["--workspace", str(tmp_path), "--decide", "missing", "--status", "approved"]) == 1
