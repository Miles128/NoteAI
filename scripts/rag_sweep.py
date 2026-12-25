"""RAG 检索参数对比扫描：Recall@K / MRR / 证据段落命中 / P95 延迟 / 上下文 token 成本。

在开发集（带 evidence 的金标 fixture）上跑多组检索参数组合，按事先给定的约束
（P95 延迟上限、上下文成本增幅上限）挑出平衡点；冻结测试集请只验证一次。

用法：
    uv run python scripts/rag_sweep.py --fixture dev.yaml --workspace ~/vault --json-out sweep.json
    uv run python scripts/rag_sweep.py --fixture dev.yaml --workspace ~/vault \\
        --top-k-grid 4,5,6,8 --dense-weight-grid 0.5,0.7,0.85 \\
        --rerank both --semantic-expand both --max-p95-ms 1500 --usd-per-1m-input 0.27

口径说明：
- 延迟只测单次 ``retrieve()`` 调用（先 warmup 再计时）；每次换参数都会清空查询缓存。
- 成本不是检索计费（embedding/rerank 都是本地模型），而是进入 LLM 的上下文：
  ``avg_context_tokens`` 用证据 chunk 文本估算，乘 ``--usd-per-1m-input`` 得到
  ``est_cost_per_1k_usd``（未给单价则只报 token 数）。
- 本脚本只做检索层；回答层的引用契约/要点覆盖请对入围配置的 traces 跑
  ``scripts/answer_eval.py --judge --gold <gold.yaml>``。
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "python"))

SWEEP_KEYS = (
    "rag_top_k",
    "rag_dense_weight",
    "rag_rerank_enabled",
    "rag_semantic_expand",
    "rag_hyde_enabled",
)


def _top_k_choices(raw: str) -> list[int]:
    from sidecar.rag.rag_config import MAX_TOP_K, MIN_TOP_K

    values: set[int] = set()
    for part in str(raw).split(","):
        text = part.strip()
        if not text:
            continue
        try:
            value = int(text)
        except ValueError as exc:
            raise SystemExit(f"非法 top_k：{text!r}") from exc
        # 与 rag_config 口径一致：超出 [MIN_TOP_K, MAX_TOP_K] 的取值会被夹到边界，等价点直接去掉。
        values.add(min(max(value, MIN_TOP_K), MAX_TOP_K))
    if not values:
        raise SystemExit("top_k 网格为空")
    return sorted(values)


def _weight_choices(raw: str) -> list[float]:
    values: set[float] = set()
    for part in str(raw).split(","):
        text = part.strip()
        if not text:
            continue
        try:
            value = float(text)
        except ValueError as exc:
            raise SystemExit(f"非法 dense_weight：{text!r}") from exc
        if not 0.0 <= value <= 1.0:
            raise SystemExit(f"dense_weight 需在 [0, 1]：{value}")
        values.add(round(value, 4))
    if not values:
        raise SystemExit("dense_weight 网格为空")
    return sorted(values)


def _bool_choices(raw: str, name: str) -> list[bool | None]:
    text = str(raw).strip().lower()
    if text == "current":
        return [None]
    if text == "on":
        return [True]
    if text == "off":
        return [False]
    if text == "both":
        return [True, False]
    raise SystemExit(f"{name} 只支持 current|on|off|both：{raw!r}")


def expand_grid(
    *,
    top_ks: list[int],
    dense_weights: list[float],
    rerank: list[bool | None],
    semantic_expand: list[bool | None],
    hyde: list[bool | None],
) -> list[dict[str, Any]]:
    """展开参数网格并去重；None 表示沿用当前配置（不覆盖该键）。"""
    grid: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    for top_k, weight, rerank_on, expand_on, hyde_on in itertools.product(
        top_ks, dense_weights, rerank, semantic_expand, hyde
    ):
        overrides: dict[str, Any] = {"rag_top_k": int(top_k), "rag_dense_weight": float(weight)}
        if rerank_on is not None:
            overrides["rag_rerank_enabled"] = bool(rerank_on)
        if expand_on is not None:
            overrides["rag_semantic_expand"] = bool(expand_on)
        if hyde_on is not None:
            overrides["rag_hyde_enabled"] = bool(hyde_on)
        key = tuple(sorted(overrides.items()))
        if key in seen:
            continue
        seen.add(key)
        grid.append(overrides)
    return grid


def describe_overrides(overrides: dict[str, Any]) -> str:
    if not overrides:
        return "baseline(current)"
    labels = {
        "rag_top_k": "top_k",
        "rag_dense_weight": "dense",
        "rag_rerank_enabled": "rerank",
        "rag_semantic_expand": "expand",
        "rag_hyde_enabled": "hyde",
    }
    parts: list[str] = []
    for key in SWEEP_KEYS:
        if key not in overrides:
            continue
        value = overrides[key]
        if isinstance(value, bool):
            text = "on" if value else "off"
        elif isinstance(value, float):
            text = f"{value:.2f}"
        else:
            text = str(value)
        parts.append(f"{labels.get(key, key)}={text}")
    return " ".join(parts) or "baseline(current)"


@contextmanager
def apply_overrides(overrides: dict[str, Any], *, cache_clear: Callable[[], None] | None = None) -> Iterator[None]:
    """进程内临时覆盖 config 字段，并清空检索查询缓存；退出时还原。"""
    from config import config

    saved = {key: getattr(config, key, None) for key in overrides}
    for key, value in overrides.items():
        setattr(config, key, value)

    def _clear() -> None:
        if cache_clear is not None:
            cache_clear()
            return
        from sidecar.rag.retriever import clear_query_cache

        clear_query_cache()

    if overrides:
        _clear()
    try:
        yield
    finally:
        for key, value in saved.items():
            setattr(config, key, value)
        if overrides:
            _clear()


def percentile(values: list[float], pct: float) -> float:
    """最近秩法分位数；空列表返回 0.0。"""
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    rank = max(1, min(len(ordered), int(-(-len(ordered) * pct // 100))))
    return round(ordered[rank - 1], 2)


def _evidence_text(results: list[dict] | None) -> str:
    parts: list[str] = []
    for row in results or []:
        if not isinstance(row, dict):
            continue
        content = str(row.get("content") or "")
        if not content:
            continue
        name = str(row.get("file_name") or row.get("file_path") or "")
        parts.append(f"[{name}]\n{content}" if name else content)
    return "\n\n".join(parts)


def _default_estimate_tokens(text: str) -> int:
    from utils.llm_utils import _estimate_tokens

    return int(_estimate_tokens(text))


def _run_config(
    cases: list[dict],
    overrides: dict[str, Any],
    *,
    k: int,
    latency_runs: int,
    warmup: bool,
    retrieve_fn: Callable[[str], Any],
    estimate_tokens: Callable[[str], int],
    cache_clear: Callable[[], None] | None,
) -> dict[str, Any]:
    from sidecar.rag.eval_metrics import evaluate_cases

    latencies: list[float] = []
    token_counts: list[int] = []
    report: dict[str, Any] | None = None
    with apply_overrides(overrides, cache_clear=cache_clear):
        if warmup and cases:
            retrieve_fn(str(cases[0].get("question") or ""))
        for _ in range(max(1, int(latency_runs))):

            def timed(question: str) -> Any:
                start = time.perf_counter()
                payload = retrieve_fn(question)
                latencies.append((time.perf_counter() - start) * 1000.0)
                results = payload.get("results") if isinstance(payload, dict) else payload
                token_counts.append(int(estimate_tokens(_evidence_text(results or []))))
                return payload

            run_report = evaluate_cases(cases, timed, k=k)
            report = report or run_report
        if report is None:
            report = evaluate_cases(cases, retrieve_fn, k=k)
    return {
        "label": describe_overrides(overrides),
        "overrides": dict(overrides),
        "recall_at_k": float(report.get("recall_at_k") or 0.0),
        "mrr": float(report.get("mrr") or 0.0),
        "hit_rate": float(report.get("hit_rate") or 0.0),
        "evidence_hit_rate": float(report.get("evidence_hit_rate") or 0.0),
        "p50_ms": percentile(latencies, 50),
        "p95_ms": percentile(latencies, 95),
        "latency_samples": len(latencies),
        "avg_context_tokens": round(sum(token_counts) / len(token_counts), 1) if token_counts else 0.0,
        "per_type": report.get("per_type") or {},
    }


def run_sweep(
    cases: list[dict],
    grid: list[dict[str, Any]],
    *,
    k: int = 5,
    latency_runs: int = 3,
    warmup: bool = True,
    usd_per_1m_input: float | None = None,
    baseline_overrides: dict[str, Any] | None = None,
    retrieve_fn: Callable[[str], Any] | None = None,
    estimate_tokens: Callable[[str], int] | None = None,
    cache_clear: Callable[[], None] | None = None,
) -> list[dict[str, Any]]:
    """依次跑 baseline + 每个网格组合，返回逐组合指标行。"""
    if retrieve_fn is None:
        from sidecar.rag.retriever import retrieve as _retrieve

        retrieve_fn = _retrieve
    if estimate_tokens is None:
        estimate_tokens = _default_estimate_tokens
    rows: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    configs: list[dict[str, Any]] = [dict(baseline_overrides or {})]
    configs.extend(dict(item) for item in grid)
    for overrides in configs:
        marker = tuple(sorted(overrides.items()))
        if marker in seen:
            continue
        seen.add(marker)
        row = _run_config(
            cases,
            overrides,
            k=k,
            latency_runs=latency_runs,
            warmup=warmup,
            retrieve_fn=retrieve_fn,
            estimate_tokens=estimate_tokens,
            cache_clear=cache_clear,
        )
        if usd_per_1m_input is not None:
            row["est_cost_per_1k_usd"] = round(
                row["avg_context_tokens"] / 1_000_000 * float(usd_per_1m_input) * 1000, 4
            )
        else:
            row["est_cost_per_1k_usd"] = None
        rows.append(row)
    return rows


def select_config(
    rows: list[dict[str, Any]],
    *,
    max_p95_ms: float | None = None,
    max_cost_increase: float = 0.2,
) -> dict[str, Any]:
    """按预注册规则选型：约束（P95 ≤ 上限、上下文 token ≤ 基线×(1+增幅)）内按效果取最优。

    规则：先满足约束，再按 (recall@k, mrr, evidence_hit_rate, -p95_ms, -avg_context_tokens)
    字典序取最大。没有候选时 selected=None（不放松约束，只报告最接近的基线）。
    """
    if not rows:
        raise SystemExit("select_config 需要至少一行结果")
    baseline = rows[0]
    base_tokens = float(baseline.get("avg_context_tokens") or 0.0)
    token_cap = base_tokens * (1.0 + float(max_cost_increase)) if base_tokens > 0 else None
    candidates: list[dict[str, Any]] = []
    for row in rows:
        if max_p95_ms is not None and float(row.get("p95_ms") or 0.0) > float(max_p95_ms):
            continue
        if token_cap is not None and float(row.get("avg_context_tokens") or 0.0) > token_cap + 1e-9:
            continue
        candidates.append(row)
    selected = None
    if candidates:
        selected = max(
            candidates,
            key=lambda r: (
                float(r.get("recall_at_k") or 0.0),
                float(r.get("mrr") or 0.0),
                float(r.get("evidence_hit_rate") or 0.0),
                -float(r.get("p95_ms") or 0.0),
                -float(r.get("avg_context_tokens") or 0.0),
            ),
        )
    rule = (
        f"满足 p95_ms <= {max_p95_ms if max_p95_ms is not None else '∞'} 且 "
        f"avg_context_tokens <= 基线×(1+{max_cost_increase:.0%}) 的配置中，"
        "按 recall@k > mrr > evidence_hit_rate > 更低延迟 > 更少上下文 取最优"
    )
    return {
        "rule": rule,
        "baseline_label": str(baseline.get("label") or ""),
        "baseline_recall_at_k": baseline.get("recall_at_k"),
        "baseline_p95_ms": baseline.get("p95_ms"),
        "baseline_avg_context_tokens": baseline.get("avg_context_tokens"),
        "candidate_count": len(candidates),
        "selected": selected.get("label") if selected else None,
        "selected_overrides": dict(selected.get("overrides") or {}) if selected else None,
        "selected_metrics": selected,
        "improved": bool(selected and selected is not baseline),
    }


def _fmt(value: Any) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float):
        return f"{value:.3f}" if abs(value) < 10 else f"{value:.1f}"
    return str(value)


def format_markdown_table(rows: list[dict[str, Any]]) -> str:
    headers = [
        "配置",
        "Recall@K",
        "MRR",
        "证据命中",
        "P50 ms",
        "P95 ms",
        "上下文 tokens",
        "估算成本/千次 $",
    ]
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        values = [
            str(row.get("label") or ""),
            _fmt(float(row.get("recall_at_k") or 0.0)),
            _fmt(float(row.get("mrr") or 0.0)),
            _fmt(float(row.get("evidence_hit_rate") or 0.0)),
            _fmt(float(row.get("p50_ms") or 0.0)),
            _fmt(float(row.get("p95_ms") or 0.0)),
            _fmt(float(row.get("avg_context_tokens") or 0.0)),
            _fmt(row.get("est_cost_per_1k_usd")),
        ]
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RAG 检索参数对比扫描（dev 集选型，冻结测试集另行验证）")
    parser.add_argument("--fixture", required=True, help="开发集 gold fixture YAML（建议带 evidence）")
    parser.add_argument("--workspace", default="", help="工作区路径；缺省使用当前配置")
    parser.add_argument("-k", "--recall-k", type=int, default=5, help="Recall@K 的 K（默认 5）")
    parser.add_argument("--top-k-grid", default="4,5,6,8", help="rag_top_k 网格，逗号分隔（会被夹到 [4,8]）")
    parser.add_argument("--dense-weight-grid", default="0.5,0.7,0.85", help="rag_dense_weight 网格，逗号分隔")
    parser.add_argument("--rerank", choices=["current", "on", "off", "both"], default="current")
    parser.add_argument("--semantic-expand", choices=["current", "on", "off", "both"], default="current")
    parser.add_argument("--hyde", choices=["current", "on", "off", "both"], default="current")
    parser.add_argument("--latency-runs", type=int, default=3, help="每个组合重复跑几遍取延迟分位（默认 3）")
    parser.add_argument("--no-warmup", action="store_true", help="不先预热一次（默认预热，避免冷加载污染延迟）")
    parser.add_argument(
        "--usd-per-1m-input", type=float, default=None, help="输入 token 单价（美元/百万），用于估算成本"
    )
    parser.add_argument("--max-p95-ms", type=float, default=None, help="选型约束：P95 检索延迟上限（毫秒）")
    parser.add_argument(
        "--max-cost-increase", type=float, default=0.2, help="选型约束：上下文 token 相对基线的增幅上限"
    )
    parser.add_argument("--json-out", default="", help="把完整扫描报告写入 JSON")
    args = parser.parse_args(argv)

    from scripts.rag_eval import load_fixture

    cases = load_fixture(Path(args.fixture).expanduser())
    if not args.workspace:
        from config import config

        args.workspace = str(getattr(config, "workspace_path", "") or "")
    if args.workspace:
        from config import config

        config.workspace_path = str(Path(args.workspace).expanduser().resolve())
    else:
        print("未设置工作区：请通过 --workspace 指定", file=sys.stderr)
        return 2

    grid = expand_grid(
        top_ks=_top_k_choices(args.top_k_grid),
        dense_weights=_weight_choices(args.dense_weight_grid),
        rerank=_bool_choices(args.rerank, "--rerank"),
        semantic_expand=_bool_choices(args.semantic_expand, "--semantic-expand"),
        hyde=_bool_choices(args.hyde, "--hyde"),
    )
    print(f"扫描组合数：{len(grid)}（+ 当前配置基线），题数：{len(cases)}，K={args.recall_k}")
    rows = run_sweep(
        cases,
        grid,
        k=max(1, args.recall_k),
        latency_runs=max(1, args.latency_runs),
        warmup=not args.no_warmup,
        usd_per_1m_input=args.usd_per_1m_input,
    )
    selection = select_config(rows, max_p95_ms=args.max_p95_ms, max_cost_increase=args.max_cost_increase)
    print("")
    print(format_markdown_table(rows))
    print("")
    print(f"选型规则：{selection['rule']}")
    if selection["selected"]:
        print(f"推荐配置：{selection['selected']}（候选 {selection['candidate_count']} 组）")
    else:
        print("推荐配置：无（没有配置同时满足约束，请放宽约束或回退基线）")

    if args.json_out:
        out = Path(args.json_out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "fixture": str(Path(args.fixture).expanduser()),
            "workspace": args.workspace,
            "k": max(1, args.recall_k),
            "latency_runs": max(1, args.latency_runs),
            "usd_per_1m_input": args.usd_per_1m_input,
            "rows": rows,
            "selection": selection,
        }
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nJSON 报告：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
