"""CLI Agent 工作区强约束（D3）与 macOS sandbox-exec 外层写沙箱（D1）测试。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

from sidecar.cli_agent.agents.opencode import OpenCodeAgent
from sidecar.cli_agent.sandbox import build_write_sandbox_profile, wrap_command_for_sandbox
from sidecar.handlers.cli_agent_handler import CliAgentHandler

from config import config


def test_seatbelt_profile_escapes_paths_and_limits_write_to_workspace(tmp_path) -> None:
    ws = tmp_path / 'my "vault" dir'
    ws.mkdir(parents=True)
    profile = build_write_sandbox_profile(ws, agent_id="kimi")

    assert "(version 1)" in profile
    assert "(deny file-write*)" in profile
    assert "(allow default)" in profile
    escaped_ws = str(ws.resolve()).replace("\\", "\\\\").replace('"', '\\"')
    assert f'(subpath "{escaped_ws}")' in profile
    assert '\\"' in profile
    # 不能把整个用户家目录作为可写子树放行
    home_str = str(Path.home())
    assert f'(subpath "{home_str}")' not in profile


def test_wrap_command_for_sandbox_modes() -> None:
    cmd = ["kimi", "-p", "整理笔记"]
    ws = "/tmp/vault-test"

    wrapped, meta = wrap_command_for_sandbox(
        cmd, ws, agent_id="kimi", platform_name="darwin", sandbox_exec_path="/usr/bin/sandbox-exec"
    )
    assert wrapped[0] == "/usr/bin/sandbox-exec" and wrapped[1] == "-p"
    assert wrapped[3:] == cmd
    assert meta["sandbox_enforced"] is True and meta["sandbox_mode"] == "seatbelt"

    codex_cmd = ["codex", "exec", "--sandbox", "workspace-write"]
    wrapped_c, meta_c = wrap_command_for_sandbox(
        codex_cmd, ws, agent_id="codex", platform_name="darwin", sandbox_exec_path="/usr/bin/sandbox-exec"
    )
    assert wrapped_c == codex_cmd
    assert meta_c["sandbox_enforced"] is True and meta_c["sandbox_mode"] == "native"

    wrapped_l, meta_l = wrap_command_for_sandbox(
        cmd, ws, agent_id="kimi", platform_name="linux", sandbox_exec_path="/usr/bin/sandbox-exec"
    )
    assert wrapped_l == cmd
    assert meta_l["sandbox_enforced"] is False and meta_l["sandbox_mode"] == "unavailable"

    wrapped_missing, meta_missing = wrap_command_for_sandbox(
        cmd, ws, agent_id="kimi", platform_name="darwin", sandbox_exec_path=None
    )
    assert wrapped_missing == cmd and meta_missing["sandbox_enforced"] is False

    wrapped_off, meta_off = wrap_command_for_sandbox(
        cmd, ws, agent_id="kimi", enabled=False, platform_name="darwin", sandbox_exec_path="/usr/bin/sandbox-exec"
    )
    assert wrapped_off == cmd and meta_off["sandbox_enforced"] is False and meta_off["sandbox_mode"] == "disabled"


def _fake_popen_factory(captured: dict):
    class _FakeProc:
        returncode = 0
        pid = 43210
        stdout = iter([])

        def poll(self):
            return 0

    def fake_popen(cmd, **kwargs):
        captured["cmd"] = list(cmd)
        captured["kwargs"] = kwargs
        return _FakeProc()

    return fake_popen


def test_base_run_wraps_sandbox_on_darwin_and_marks_degraded_elsewhere(tmp_path, monkeypatch) -> None:
    ws = tmp_path / "vault"
    ws.mkdir(parents=True)
    monkeypatch.setattr(config, "workspace_path", str(ws), raising=False)
    monkeypatch.setattr(OpenCodeAgent, "resolved_path", property(lambda self: "/usr/local/bin/opencode"))
    monkeypatch.setattr(OpenCodeAgent, "has_api_key", lambda self: True)
    monkeypatch.setattr("sidecar.cli_agent.base.build_agent_env", lambda *_a: {})
    monkeypatch.setattr("sidecar.cli_agent.base.apply_workspace_bounds_env", lambda env, *_a: env)
    monkeypatch.setattr("sidecar.cli_agent.base.register", lambda *a, **kw: SimpleNamespace())
    monkeypatch.setattr("sidecar.cli_agent.base.clear", lambda *a, **kw: None)
    monkeypatch.setattr(
        OpenCodeAgent,
        "_stream_output",
        lambda self, proc, send_event, handle, timeout=None: {"output": "ok", "reason": ""},
    )
    monkeypatch.setattr(
        "sidecar.cli_agent.sandbox.shutil.which",
        lambda name: "/usr/bin/sandbox-exec" if name == "sandbox-exec" else None,
    )

    captured: dict = {}
    monkeypatch.setattr("sidecar.cli_agent.base.subprocess.Popen", _fake_popen_factory(captured))

    monkeypatch.setattr(sys, "platform", "darwin")
    events_mac: list[dict] = []
    agent = OpenCodeAgent()
    res_mac = agent.run("整理", workspace_path=str(ws), send_event=events_mac.append, skip_permissions=True)
    assert res_mac.success is True
    assert captured["cmd"][0] == "/usr/bin/sandbox-exec" and captured["cmd"][1] == "-p"
    assert captured["cmd"][3] == "/usr/local/bin/opencode"
    start_ev = next(e for e in events_mac if e["type"] == "cli_agent_start")
    assert start_ev["sandbox_enforced"] is True and start_ev["sandbox_mode"] == "seatbelt"

    monkeypatch.setattr(sys, "platform", "linux")
    events_linux: list[dict] = []
    res_lin = agent.run("整理", workspace_path=str(ws), send_event=events_linux.append, skip_permissions=True)
    assert res_lin.success is True
    assert captured["cmd"][0] == "/usr/local/bin/opencode"
    start_lin = next(e for e in events_linux if e["type"] == "cli_agent_start")
    assert start_lin["sandbox_enforced"] is False and start_lin["sandbox_mode"] == "unavailable"


def test_d3_workspace_containment_and_symlink_escape(tmp_path, monkeypatch) -> None:
    from sidecar.cli_agent.env import resolve_workspace_within_vault

    vault = tmp_path / "vault"
    sub = vault / "Notes" / "sub"
    sub.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    link_out = vault / "link_outside"
    link_out.symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(config, "workspace_path", str(vault), raising=False)

    ok_sub, err_sub = resolve_workspace_within_vault(str(sub), str(vault))
    assert ok_sub == sub.resolve() and err_sub == ""

    for bad in (str(outside), str(vault / ".." / "outside"), str(link_out)):
        got, err = resolve_workspace_within_vault(bad, str(vault))
        assert got is None and "当前工作区" in err

    # BaseCliAgent._validate_and_prepare 同样强制
    agent = OpenCodeAgent()
    ws_got, err_res = agent._validate_and_prepare("整理笔记", str(outside))
    assert ws_got is None and err_res is not None and err_res.success is False

    # Handler 同步拒绝（不启动任务、不占锁、不调 run_cli_agent）
    called: list = []
    monkeypatch.setattr(
        "sidecar.handlers.cli_agent_handler.run_cli_agent", lambda **kw: called.append(kw) or {"success": True}
    )
    handler = CliAgentHandler(
        SimpleNamespace(_ctx=SimpleNamespace(config=config, logger=None), _send_response=lambda e: None)
    )
    CliAgentHandler._cli_agent_lock.release() if CliAgentHandler._cli_agent_lock.locked() else None

    for bad in (str(outside), str(link_out), str(vault / ".." / "outside")):
        res = handler._run_agent({"agent_id": "kimi", "prompt": "p", "workspace_path": bad})
        assert res["success"] is False and "当前工作区" in res["message"]
        assert CliAgentHandler._cli_agent_lock.locked() is False
    assert called == []


def test_g5_opencode_prompt_uses_real_or_generic_path_example(tmp_path) -> None:
    vault = tmp_path / "vault"
    real_dir = vault / "Notes" / "真实主题甲" / "子题"
    real_dir.mkdir(parents=True)
    (real_dir / "术语手册.md").write_text("# 术语", encoding="utf-8")

    enriched_real = OpenCodeAgent.enrich_prompt("整理", vault)
    assert "Notes/真实主题甲/子题/术语手册.md" in enriched_real
    assert "AI产品经理之路" not in enriched_real

    generic_ws = tmp_path / "empty_vault"
    generic_ws.mkdir()
    enriched_generic = OpenCodeAgent.enrich_prompt("整理", generic_ws)
    assert "Notes/主题A/" in enriched_generic
    assert "AI产品经理之路" not in enriched_generic


def test_cli_frontend_shows_sandbox_degradation_warning() -> None:
    import json

    root = Path(__file__).resolve().parents[2]
    cli_ts = (root / "webui" / "js" / "cli-agent.ts").read_text(encoding="utf-8")
    assert "sandbox_enforced === false" in cli_ts
    assert "sandboxDegradedNotice" in cli_ts

    zh = json.loads((root / "webui" / "locales" / "zh-CN.json").read_text(encoding="utf-8"))["cliAgent"]
    en = json.loads((root / "webui" / "locales" / "en.json").read_text(encoding="utf-8"))["cliAgent"]
    assert zh.get("sandboxDegradedNotice") and en.get("sandboxDegradedNotice")

    dt = (root / "webui" / "js" / "globals.d.ts").read_text(encoding="utf-8")
    assert "sandbox_enforced" in dt
