"""OpenCode CLI agent。"""

from __future__ import annotations

import os
from pathlib import Path

from config.settings import ABSTRACT_FOLDER, NOTES_FOLDER, RAW_FOLDER
from sidecar.cli_agent.base import BaseCliAgent
from sidecar.cli_agent.workspace_bounds import append_workspace_boundary, boundary_block


class OpenCodeAgent(BaseCliAgent):
    agent_id = "opencode"
    display_name = "OpenCode"
    description = "Open source terminal AI coding assistant"
    command = "opencode"
    aliases = ["oc"]
    env_keys = ["OPENCODE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"]

    @classmethod
    def _saved_auth_exists(cls) -> bool:
        """OpenCode 已登录凭据（auth.json）是否已保存。

        opencode 自己维护登录态（`opencode auth login`），凭据存于
        XDG data dir 下的 auth.json，无需环境变量。
        """
        candidates = []
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        if xdg:
            candidates.append(Path(xdg) / "opencode" / "auth.json")
        candidates.append(Path.home() / ".local" / "share" / "opencode" / "auth.json")
        candidates.append(Path.home() / "Library" / "Application Support" / "opencode" / "auth.json")
        return any(p.is_file() for p in candidates)

    def has_api_key(self) -> bool:
        """环境变量 key 或 opencode 已保存的登录凭据，满足其一即可。"""
        if super().has_api_key():
            return True
        return self._saved_auth_exists()

    @staticmethod
    def _example_note_path(workspace: Path) -> str:
        """取当前工作区真实存在的一篇笔记相对路径作示例，无真实文件时用通用占位。"""
        ws = Path(workspace)
        notes_dir = ws / NOTES_FOLDER
        try:
            if notes_dir.is_dir():
                for topic_entry in sorted(notes_dir.iterdir(), key=lambda p: p.name):
                    if not topic_entry.is_dir() or topic_entry.name.startswith("."):
                        continue
                    for md in topic_entry.rglob("*.md"):
                        if md.is_file() and not md.name.startswith("."):
                            return md.relative_to(ws).as_posix()
                for md in sorted(notes_dir.glob("*.md")):
                    if md.is_file() and not md.name.startswith("."):
                        return md.relative_to(ws).as_posix()
        except OSError:
            pass
        return f"{NOTES_FOLDER}/主题A/术语手册.md"

    @staticmethod
    def enrich_prompt(prompt: str, workspace: Path) -> str:
        """为 OpenCode 注入工作区上下文，避免在错误目录搜索笔记。"""
        from prompts import OPENCODE_WORKSPACE_PROMPT

        ws = Path(workspace)
        return OPENCODE_WORKSPACE_PROMPT.format(
            workspace=ws,
            notes=ws / NOTES_FOLDER,
            wiki=ws / ABSTRACT_FOLDER,
            raw=ws / RAW_FOLDER,
            path_example=OpenCodeAgent._example_note_path(ws),
            boundary=boundary_block(ws),
            task=prompt.strip(),
        )

    def build_args(
        self,
        prompt: str,
        workspace: Path,
        skip_permissions: bool = True,
        *,
        continue_session: bool = False,
        model: str | None = None,
        variant: str | None = None,
    ) -> list[str]:
        args: list[str] = ["run", "--dir", str(workspace)]
        if skip_permissions:
            args.append("--dangerously-skip-permissions")
        if model:
            args += ["-m", model]
        if variant:
            args += ["--variant", variant]
        if continue_session:
            args.append("-c")
        body = prompt.strip()
        if not continue_session:
            body = self.enrich_prompt(prompt, workspace)
        else:
            body = append_workspace_boundary(prompt, workspace, continue_session=True)
        args.append(body)
        return args
