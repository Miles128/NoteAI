from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from sidecar.cli_agent.agents.codex import CodexAgent
from sidecar.cli_agent.agents.gemini import GeminiAgent
from sidecar.cli_agent.agents.kimi import KimiAgent
from sidecar.cli_agent.agents.opencode import OpenCodeAgent
from sidecar.handlers.cli_agent_handler import CliAgentHandler

WS = Path("/tmp/noteai-vault")


@pytest.mark.parametrize(
    ("agent", "flag"),
    [
        (OpenCodeAgent(), "-m"),
        (CodexAgent(), "--model"),
        (GeminiAgent(), "-m"),
        (KimiAgent(), "-m"),
    ],
)
def test_model_override_forwarded_for_all_agents(agent, flag: str) -> None:
    args = agent.build_args("整理笔记", WS, True, model="my-model-1")
    assert flag in args
    assert args[args.index(flag) + 1] == "my-model-1"

    default_args = agent.build_args("整理笔记", WS, True, model=None)
    assert flag not in default_args
    assert "my-model-1" not in default_args


def test_gemini_uses_official_approval_mode_flags() -> None:
    auto_args = GeminiAgent().build_args("任务", WS, True, model=None)
    assert "--mode" not in auto_args
    assert "autonomous" not in auto_args
    assert auto_args[:3] == ["--approval-mode", "yolo", "--skip-trust"]

    manual_args = GeminiAgent().build_args("任务", WS, False, model=None)
    assert "--approval-mode" not in manual_args


def test_codex_keeps_workspace_sandbox_with_model() -> None:
    args = CodexAgent().build_args("任务", WS, True, model="gpt-x")
    assert args[:3] == ["exec", "--sandbox", "workspace-write"]
    assert "-C" in args


def test_handler_passes_skip_permissions_and_keeps_default_true(monkeypatch) -> None:
    captured: list[dict] = []
    monkeypatch.setattr(
        "sidecar.handlers.cli_agent_handler.run_cli_agent",
        lambda **kw: captured.append(kw) or {"success": True, "output": "done"},
    )
    monkeypatch.setattr(
        "sidecar.handlers.cli_agent_handler.job_status",
        SimpleNamespace(
            start_job=lambda *_a, **_kw: None,
            update_job=lambda *_a, **_kw: None,
            fail_job=lambda *_a, **_kw: None,
            cancel_job=lambda *_a, **_kw: None,
            complete_job=lambda *_a, **_kw: None,
        ),
    )

    real_thread = threading.Thread

    class SyncThread(real_thread):
        def start(self):
            self.run()

    monkeypatch.setattr("sidecar.handlers.cli_agent_handler.threading.Thread", SyncThread)
    events: list = []
    handler = CliAgentHandler(SimpleNamespace(_send_response=lambda e: events.append(e)))

    r1 = handler._run_agent({"agent_id": "kimi", "prompt": "p", "skip_permissions": False, "model": "k2"})
    r2 = handler._run_agent({"agent_id": "kimi", "prompt": "p2"})

    assert r1["started"] and r2["started"]
    assert captured[0]["skip_permissions"] is False
    assert captured[0]["model"] == "k2"
    assert captured[1]["skip_permissions"] is True
