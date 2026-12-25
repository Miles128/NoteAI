"""macOS Seatbelt（sandbox-exec）外层写沙箱（提案 D1）。

- 只包裹没有原生 OS 写沙箱的 CLI（Kimi / Gemini / OpenCode 子 shell）；Codex 自带 `--sandbox workspace-write` 不重复包裹。
- 使用 `sandbox-exec -p <profile>` 内联 profile（不写临时 profile 文件）。
- 非 macOS、找不到 `sandbox-exec` 或显式关闭时原样启动，并在返回 meta 中明确 `sandbox_enforced=False` 供前端提示降级。
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

_NATIVE_SANDBOX_AGENTS = frozenset({"codex"})
_AUTO_EXEC = object()

_AGENT_STATE_SUBDIRS: dict[str, tuple[str, ...]] = {
    "opencode": (".config/opencode", ".local/share/opencode", "Library/Application Support/opencode"),
    "kimi": (".kimi-code", ".kimi"),
    "gemini": (".gemini",),
}


def _sbpl_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _candidate_write_paths(workspace: str | Path, agent_id: str) -> list[str]:
    home = Path.home()
    raw_paths: list[str | Path] = [
        Path(workspace).expanduser().resolve(),
        "/tmp",
        "/private/tmp",
        tempfile.gettempdir(),
        "/var/folders",
        "/private/var/folders",
        home / ".cache",
    ]
    for sub in _AGENT_STATE_SUBDIRS.get(agent_id, ()):
        raw_paths.append(home / sub)

    deduped: list[str] = []
    seen: set[str] = set()
    for item in raw_paths:
        resolved = str(Path(item).expanduser().resolve())
        if resolved not in seen:
            seen.add(resolved)
            deduped.append(resolved)
    return deduped


def build_write_sandbox_profile(workspace: str | Path, *, agent_id: str = "") -> str:
    """生成 SBPL profile：默认允许读取/网络/执行，仅文件写入限制在白名单子路径（后写规则覆盖先写规则）。"""
    lines = ["(version 1)", "(allow default)", "(deny file-write*)"]
    for sub in _candidate_write_paths(workspace, agent_id):
        lines.append(f'(allow file-write* (subpath "{_sbpl_escape(sub)}"))')
    return "\n".join(lines) + "\n"


def wrap_command_for_sandbox(
    command: list[str],
    workspace: str | Path,
    *,
    agent_id: str = "",
    enabled: bool = True,
    platform_name: str | None = None,
    sandbox_exec_path: Any = _AUTO_EXEC,
) -> tuple[list[str], dict[str, Any]]:
    """按运行环境决定是否用 sandbox-exec 包裹命令，返回 (命令, 沙箱状态元数据)。"""
    plat = platform_name if platform_name is not None else sys.platform

    def _meta(enforced: bool, mode: str, reason: str) -> dict[str, Any]:
        return {"sandbox_enforced": enforced, "sandbox_mode": mode, "sandbox_reason": reason}

    if not enabled:
        return list(command), _meta(False, "disabled", "disabled_by_caller")

    if agent_id in _NATIVE_SANDBOX_AGENTS:
        return list(command), _meta(True, "native", "native_cli_sandbox")

    if plat != "darwin":
        return list(command), _meta(False, "unavailable", "platform_not_darwin")

    exec_path = shutil.which("sandbox-exec") if sandbox_exec_path is _AUTO_EXEC else sandbox_exec_path
    if not exec_path:
        return list(command), _meta(False, "unavailable", "sandbox_exec_not_found")

    profile = build_write_sandbox_profile(workspace, agent_id=agent_id)
    return [str(exec_path), "-p", profile] + list(command), _meta(True, "seatbelt", "sandbox_exec_seatbelt")
