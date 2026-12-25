"""CLI agent 工作区边界：限制读写范围在当前 vault 内。"""

from __future__ import annotations

import json
from pathlib import Path

from prompts import WORKSPACE_BOUNDARY_REMINDER, WORKSPACE_BOUNDARY_TEMPLATE

WORKSPACE_BOUNDARY_HEADER = "[工作区安全边界 — 必须遵守]"


def boundary_block(workspace: Path) -> str:
    return WORKSPACE_BOUNDARY_TEMPLATE.format(
        header=WORKSPACE_BOUNDARY_HEADER,
        workspace=workspace,
    ).strip()


def append_workspace_boundary(
    prompt: str,
    workspace: Path,
    *,
    continue_session: bool = False,
) -> str:
    """在 prompt 前注入工作区边界说明。"""
    body = (prompt or "").strip()
    if continue_session:
        reminder = WORKSPACE_BOUNDARY_REMINDER.format(workspace=workspace)
        return f"{body}\n\n{reminder}"
    return f"{boundary_block(workspace)}\n\n{body}"


# OpenCode: external_directory=deny 阻止工作区外路径（deny 优先于 skip-permissions）
OPENCODE_BOUNDS_CONFIG: dict = {
    "permission": {
        "external_directory": "deny",
    },
}


def apply_workspace_bounds_env(
    env: dict[str, str],
    agent_id: str,
    workspace: Path,
) -> dict[str, str]:
    """为各 CLI 注入运行时工作区限制环境变量。"""
    merged = dict(env)
    if agent_id == "opencode":
        merged["OPENCODE_CONFIG_CONTENT"] = json.dumps(
            OPENCODE_BOUNDS_CONFIG,
            ensure_ascii=False,
        )
    return merged
