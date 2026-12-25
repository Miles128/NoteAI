"""rag_sweep.py 的纯函数与注入式扫描测试（不加载真实模型）。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_script():
    spec = importlib.util.spec_from_file_location("rag_sweep_script", ROOT / "scripts" / "rag_sweep.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _cases():
    return [
        {
            "id": "C1",
            "type": "fact",
            "question": "实际利率如何影响金价？",
            "expected_paths": ["Notes/a.md"],
            "evidence": [{"path": "Notes/a.md", "quote": "实际利率上行压制金价"}],
        }
    ]


class TestGridExpansion:
    def test_top_k_is_clamped_and_deduped_like_rag_config(self):
        sweep = _load_script()
        assert sweep._top_k_choices("1,3,4,8,9,20") == [4, 8]
        assert sweep._top_k_choices("5, 5, 6") == [5, 6]

    def test_weight_choices_validate_range(self):
        sweep = _load_script()
        assert sweep._weight_choices("0.7, 0.5,0.70, 0.85") == [0.5, 0.7, 0.85]
        try:
            sweep._weight_choices("1.5")
        except SystemExit:
            pass
        else:
            raise AssertionError("expected SystemExit")

    def test_bool_choices_and_expand_grid(self):
        sweep = _load_script()
        assert sweep._bool_choices("current", "x") == [None]
        assert sweep._bool_choices("both", "x") == [True, False]
        grid = sweep.expand_grid(
            top_ks=[4, 8],
            dense_weights=[0.7],
            rerank=[True, False],
            semantic_expand=[False],
            hyde=[None],
        )
        assert len(grid) == 4
        first = grid[0]
        assert first["rag_top_k"] == 4 and first["rag_semantic_expand"] is False
        assert "rag_hyde_enabled" not in first
        assert len({sweep.describe_overrides(item) for item in grid}) == 4
        assert sweep.describe_overrides({}) == "baseline(current)"
        assert "rerank=on" in sweep.describe_overrides({"rag_top_k": 5, "rag_rerank_enabled": True})

    def test_percentile_nearest_rank(self):
        sweep = _load_script()
        assert sweep.percentile([10, 20, 30, 40], 50) == 20.0
        assert sweep.percentile([10, 20, 30, 40], 95) == 40.0
        assert sweep.percentile([], 95) == 0.0


class TestSelectConfig:
    def _row(self, label, recall, mrr, evidence, p95, tokens):
        return {
            "label": label,
            "overrides": {},
            "recall_at_k": recall,
            "mrr": mrr,
            "evidence_hit_rate": evidence,
            "hit_rate": recall,
            "avg_context_tokens": tokens,
            "p95_ms": p95,
        }

    def test_respects_latency_and_cost_constraints(self):
        sweep = _load_script()
        rows = [
            self._row("baseline(current)", 0.6, 0.5, 0.5, 100, 100),
            self._row("top_k=5 dense=0.70 rerank=on", 0.9, 0.8, 0.8, 900, 100),
            self._row("top_k=8 dense=0.70 rerank=off", 0.85, 0.7, 0.7, 200, 130),
            self._row("top_k=5 dense=0.70 rerank=off", 0.75, 0.6, 0.6, 250, 110),
        ]
        result = sweep.select_config(rows, max_p95_ms=500, max_cost_increase=0.2)
        assert result["candidate_count"] == 2
        assert result["selected"] == "top_k=5 dense=0.70 rerank=off"
        assert result["improved"] is True
        assert result["selected_metrics"]["recall_at_k"] == 0.75

    def test_no_candidate_returns_none(self):
        sweep = _load_script()
        rows = [
            self._row("baseline(current)", 0.6, 0.5, 0.5, 100, 100),
            self._row("slow", 0.9, 0.8, 0.8, 9999, 100),
        ]
        result = sweep.select_config(rows, max_p95_ms=50, max_cost_increase=0.0)
        assert result["selected"] is None and result["improved"] is False

    def test_tie_breaks_on_mrr_and_latency(self):
        sweep = _load_script()
        rows = [
            self._row("baseline(current)", 0.6, 0.5, 0.5, 100, 100),
            self._row("fast", 0.8, 0.7, 0.7, 120, 100),
            self._row("slow", 0.8, 0.7, 0.7, 180, 100),
        ]
        result = sweep.select_config(rows, max_p95_ms=500, max_cost_increase=0.5)
        assert result["selected"] == "fast"


class TestRunSweepInjected:
    def test_runs_grid_computes_cost_and_restores_config(self, monkeypatch):
        from config import config

        sweep = _load_script()
        monkeypatch.setattr(config, "rag_top_k", 5, raising=False)
        monkeypatch.setattr(config, "rag_dense_weight", 0.7, raising=False)
        seen: list[tuple[str, int]] = []

        def fake_retrieve(question: str):
            seen.append((question, int(config.rag_top_k)))
            return {
                "results": [
                    {"file_path": "Notes/a.md", "file_name": "a.md", "content": "实际利率上行压制金价。"},
                ]
            }

        rows = sweep.run_sweep(
            _cases(),
            [{"rag_top_k": 4}],
            k=2,
            latency_runs=2,
            warmup=False,
            usd_per_1m_input=1000.0,
            retrieve_fn=fake_retrieve,
            estimate_tokens=lambda text: len(text),
            cache_clear=lambda: None,
        )
        assert [row["label"] for row in rows][0] == "baseline(current)"
        assert len(rows) == 2
        assert rows[0]["overrides"] == {} and rows[1]["overrides"] == {"rag_top_k": 4}
        assert rows[1]["recall_at_k"] == 1.0
        assert rows[1]["evidence_hit_rate"] == 1.0
        assert rows[1]["latency_samples"] == 2 and rows[1]["p95_ms"] >= 0.0
        expected_tokens = rows[1]["avg_context_tokens"]
        assert expected_tokens > 0
        assert rows[1]["est_cost_per_1k_usd"] == round(expected_tokens / 1_000_000 * 1000.0 * 1000, 4)
        assert [top_k for _q, top_k in seen] == [5, 5, 4, 4]
        assert config.rag_top_k == 5

    def test_without_price_cost_is_none_and_markdown_table(self):
        sweep = _load_script()
        rows = sweep.run_sweep(
            _cases(),
            [],
            k=2,
            latency_runs=1,
            warmup=False,
            retrieve_fn=lambda _q: [{"file_path": "Notes/a.md", "content": "实际利率上行压制金价。"}],
            estimate_tokens=lambda text: len(text),
            cache_clear=lambda: None,
        )
        assert len(rows) == 1 and rows[0]["est_cost_per_1k_usd"] is None
        table = sweep.format_markdown_table(rows)
        assert "| 配置 |" in table and "baseline(current)" in table and "n/a" in table
