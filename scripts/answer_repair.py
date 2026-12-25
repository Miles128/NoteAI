"""回答阶段离线自动修复提案 CLI。

    # 仅查看失败簇（不调 LLM）
    uv run python scripts/answer_repair.py --workspace ~/vault --dry-run
    # 为回答阶段可修的失败簇生成 LLM 提案（落盘 .noteai/answer_eval/repair_proposals.jsonl）
    uv run python scripts/answer_repair.py --workspace ~/vault
    # 查看/人工审批提案
    uv run python scripts/answer_repair.py --workspace ~/vault --list
    uv run python scripts/answer_repair.py --workspace ~/vault --decide <proposal_id> --status approved --note "同意"

提案不会自动改写提示词或代码；应用后请重跑 scripts/answer_eval.py（确定性检查 + judge）回归。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "python"))


def _resolve_workspace(raw: str) -> str:
    workspace = raw
    if not workspace:
        from config import config

        workspace = str(getattr(config, "workspace_path", "") or "")
    if not workspace:
        raise SystemExit("未设置工作区：请通过 --workspace 指定")
    return str(Path(workspace).expanduser().resolve())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="回答阶段离线修复提案")
    parser.add_argument("--workspace", default="", help="工作区路径；缺省使用当前配置")
    parser.add_argument("--min-support", type=int, default=2, help="失败模式簇最少独立 trace 数（默认 2）")
    parser.add_argument("--max-clusters", type=int, default=5, help="最多生成提案的失败簇数（默认 5）")
    parser.add_argument("--dry-run", action="store_true", help="只输出失败簇与提示词，不调 LLM、不落盘")
    parser.add_argument("--include-non-answer", action="store_true", help="也处理非回答阶段可修簇（仅提案记录）")
    parser.add_argument("--json-out", default="", help="把结果写入 JSON 文件")
    parser.add_argument("--list", action="store_true", help="列出已有提案")
    parser.add_argument("--decide", default="", help="提案 id：人工设置状态")
    parser.add_argument("--status", default="", help="审批状态：approved/rejected/applied/dismissed/proposed")
    parser.add_argument("--note", default="", help="审批备注")
    args = parser.parse_args(argv)

    from sidecar.rag.answer_repair import (
        list_proposals,
        run_repair_proposals,
        update_proposal_status,
    )

    workspace = _resolve_workspace(args.workspace)

    if args.decide:
        if not args.status:
            print("--decide 需要同时指定 --status", file=sys.stderr)
            return 2
        result = update_proposal_status(workspace, args.decide, args.status, args.note)
        if not result.get("success"):
            print(result.get("message") or "操作失败", file=sys.stderr)
            return 1
        print(f"提案 {args.decide} 状态已更新为 {result['proposal']['status']}")
        return 0

    if args.list:
        proposals = list_proposals(workspace)
        if not proposals:
            print("暂无修复提案")
            return 0
        for item in proposals:
            print(
                f"[{item.get('status')}] {item.get('proposal_id')} {item.get('failure_mode')} "
                f"({item.get('count')} 条) -> {item.get('patch_target')}"
            )
            print(f"    {item.get('proposed_change')}")
        return 0

    result = run_repair_proposals(
        workspace,
        min_support=args.min_support,
        max_clusters=args.max_clusters,
        dry_run=args.dry_run,
        include_non_answer_stage=args.include_non_answer,
    )
    print(
        f"失败簇 {result['cluster_count']} 个，可生成提案 {result['candidate_count']} 个，"
        f"新提案 {len(result['proposals'])} 个"
    )
    for cluster in result["clusters"]:
        flag = "可修" if cluster["repairable_by_answer_stage"] else "非回答阶段"
        print(f"  - {cluster['failure_mode']} [{flag}] x{cluster['count']} ({cluster['attribution']})")
    for item in result["proposals"]:
        print(f"  [提案] {item['proposal_id']} -> {item['patch_target']}: {item['proposed_change'][:200]}")
    for error in result["errors"]:
        print(f"[ERROR] {error}", file=sys.stderr)
    if args.json_out:
        out = Path(args.json_out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON 输出：{out}")
    return 0 if not result["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
