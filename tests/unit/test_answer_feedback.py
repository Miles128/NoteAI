"""回答阶段人工反馈存储与归因测试。"""

from __future__ import annotations

import json

from sidecar.rag.answer_feedback import (
    ATTR_ANSWER,
    ATTR_DATA,
    ATTR_MODEL,
    ATTR_RETRIEVAL,
    build_feedback,
    derive_attribution,
    feedback_path,
    feedback_stats,
    iter_feedback,
    latest_by_trace,
    list_feedback,
    submit_feedback,
)


class TestBuildFeedback:
    def test_valid_numeric_rating(self) -> None:
        record, error = build_feedback(
            {"trace_id": "t1", "rating": 4, "tags": ["fabricated"], "suggestion": "引用了错误来源"}
        )
        assert error == ""
        assert record is not None
        assert record["rating"] == 4
        assert record["attribution"] == ATTR_ANSWER
        assert record["feedback_id"]

    def test_valid_up_down_and_string_rating(self) -> None:
        assert build_feedback({"trace_id": "t1", "rating": "up"})[0]["rating"] == "up"
        assert build_feedback({"trace_id": "t1", "rating": "5"})[0]["rating"] == 5
        assert build_feedback({"trace_id": "t1", "rating": "down"})[0]["rating"] == "down"

    def test_rejects_bad_inputs(self) -> None:
        assert build_feedback({"trace_id": "", "rating": 5})[0] is None
        assert build_feedback({"trace_id": "t1", "rating": 9})[0] is None
        assert build_feedback({"trace_id": "t1", "rating": True})[0] is None
        assert build_feedback({"trace_id": "t1", "rating": 3, "tags": ["nope"]})[0] is None
        assert build_feedback({"trace_id": "t1", "rating": 3, "suggestion": "x" * 1001})[0] is None

    def test_dimensions_validated(self) -> None:
        record, _ = build_feedback(
            {"trace_id": "t1", "rating": 4, "dimensions": {"faithful": 5, "complete": 9, "bad": "x"}}
        )
        assert record["dimensions"] == {"faithful": 5}


class TestAttribution:
    def test_tag_attribution(self) -> None:
        assert derive_attribution(["fabricated"])[0] == ATTR_ANSWER
        assert derive_attribution(["wrong_source"])[0] == ATTR_RETRIEVAL
        assert derive_attribution(["data_gap"])[0] == ATTR_DATA
        assert derive_attribution(["model_limit"])[0] == ATTR_MODEL

    def test_mixed_tags_prefers_answer_stage(self) -> None:
        primary, all_attrs = derive_attribution(["wrong_source", "format_error"])
        assert primary == ATTR_ANSWER and set(all_attrs) == {ATTR_RETRIEVAL, ATTR_ANSWER}

    def test_keyword_fallback_without_tags(self) -> None:
        assert derive_attribution([], "没有召回正确的笔记")[0] == ATTR_RETRIEVAL
        assert derive_attribution([], "知识库里没有这篇资料")[0] == ATTR_DATA
        assert derive_attribution([], "模型能力不够")[0] == ATTR_MODEL
        assert derive_attribution([], "回答编造了内容")[0] == ATTR_ANSWER
        assert derive_attribution([], "") == ("", [])


class TestStorage:
    def test_submit_list_roundtrip(self, tmp_path) -> None:
        result = submit_feedback(tmp_path, {"trace_id": "t1", "rating": 5, "suggestion": "很好"})
        assert result["success"] is True
        assert result["feedback"]["trace_id"] == "t1"

    def test_list_filter_and_latest(self, tmp_path) -> None:
        submit_feedback(tmp_path, {"trace_id": "t1", "rating": "down", "tags": ["fabricated"]})
        submit_feedback(tmp_path, {"trace_id": "t2", "rating": "up"})
        submit_feedback(tmp_path, {"trace_id": "t1", "rating": 4})
        records = iter_feedback(feedback_path(tmp_path))
        assert len(records) == 3
        listed = list_feedback(tmp_path, trace_id="t1")
        assert listed["total"] == 2 and [r["rating"] for r in listed["items"]] == ["down", 4]
        latest = latest_by_trace(records)
        assert latest["t1"]["rating"] == 4 and latest["t2"]["rating"] == "up"

    def test_corrupt_lines_skipped_and_rotation(self, tmp_path) -> None:
        path = feedback_path(tmp_path)
        path.parent.mkdir(parents=True)
        path.write_text("not json\n", encoding="utf-8")
        assert iter_feedback(path) == []
        submit_feedback(tmp_path, {"trace_id": "t1", "rating": 5})
        submit_feedback(tmp_path, {"trace_id": "t2", "rating": 4}, max_bytes=10)
        assert [r["trace_id"] for r in iter_feedback(path)] == ["t2"]
        assert path.with_name(f"{path.name}.old").exists()

    def test_stats(self, tmp_path) -> None:
        submit_feedback(tmp_path, {"trace_id": "t1", "rating": 5, "tags": ["fabricated"]})
        submit_feedback(tmp_path, {"trace_id": "t2", "rating": 1, "tags": ["fabricated", "data_gap"]})
        submit_feedback(tmp_path, {"trace_id": "t3", "rating": "down", "suggestion": "召回不对"})
        stats = feedback_stats(iter_feedback(feedback_path(tmp_path)))
        assert stats["count"] == 3
        assert stats["positive"] == 1 and stats["negative"] == 2
        assert stats["avg_numeric_rating"] == 3.0
        assert stats["tag_counts"] == {"data_gap": 1, "fabricated": 2}
        assert stats["attribution_counts"][ATTR_ANSWER] == 2
        assert stats["attribution_counts"][ATTR_RETRIEVAL] == 1

    def test_invalid_submit_does_not_write(self, tmp_path) -> None:
        result = submit_feedback(tmp_path, {"trace_id": "t1", "rating": "bad"})
        assert result["success"] is False
        assert not feedback_path(tmp_path).exists()

    def test_jsonl_is_parseable(self, tmp_path) -> None:
        submit_feedback(tmp_path, {"trace_id": "t1", "rating": 4})
        line = feedback_path(tmp_path).read_text(encoding="utf-8").splitlines()[0]
        assert json.loads(line)["trace_id"] == "t1"
