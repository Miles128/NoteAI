from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sidecar.cli_agent import env as agent_env

from config import config


@pytest.fixture(autouse=True)
def reset_login_shell_cache(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(agent_env, "_login_shell_env", None)
    monkeypatch.setattr(agent_env, "_login_shell_env_fetched", False)


def test_get_login_shell_env_parsing_and_caching(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(
            cmd, 0, stdout="PATH=/a/bin:/usr/bin\nMY_TOKEN=val=with=eq\n_no=skip\n\nnoequals\n=empty\n", stderr=""
        )

    monkeypatch.setattr(agent_env, "get_login_shell", lambda: "/bin/sh")
    monkeypatch.setattr(agent_env.subprocess, "run", fake_run)
    first = agent_env.get_login_shell_env()
    assert first == {"PATH": "/a/bin:/usr/bin", "MY_TOKEN": "val=with=eq"}
    second = agent_env.get_login_shell_env()
    assert second == first and len(calls) == 1

    monkeypatch.setattr(agent_env, "_login_shell_env", None)
    monkeypatch.setattr(agent_env, "_login_shell_env_fetched", False)

    def fail_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="boom")

    monkeypatch.setattr(agent_env.subprocess, "run", fail_run)
    assert agent_env.get_login_shell_env() == {}

    monkeypatch.setattr(agent_env, "_login_shell_env_fetched", False)
    monkeypatch.setattr(
        agent_env.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired("sh", 10))
    )
    assert agent_env.get_login_shell_env() == {}


def test_get_login_shell_prefers_existing_shell_and_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    custom_shell = tmp_path / "mysh"
    custom_shell.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv("SHELL", str(custom_shell))
    assert agent_env.get_login_shell() == str(custom_shell)

    monkeypatch.setenv("SHELL", str(tmp_path / "missing_shell"))
    assert agent_env.get_login_shell() in {"/bin/zsh", "/bin/bash", "/bin/sh"}


def test_which_via_login_shell_checks_executable_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    exe = tmp_path / "mycli"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setattr(agent_env, "get_login_shell", lambda: "/bin/sh")

    monkeypatch.setattr(
        agent_env.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess([], 0, stdout=f"{exe}\n", stderr=""),
    )
    assert agent_env.which_via_login_shell("mycli") == str(exe)

    monkeypatch.setattr(
        agent_env.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess([], 0, stdout=f"{tmp_path / 'nonexistent'}\n", stderr=""),
    )
    assert agent_env.which_via_login_shell("mycli") is None

    monkeypatch.setattr(
        agent_env.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess([], 1, stdout="", stderr="not found"),
    )
    assert agent_env.which_via_login_shell("mycli") is None


def test_merge_path_and_lookup_api_key_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    assert agent_env.merge_path("/usr/bin:/cur/bin", "/login/bin:/usr/bin") == "/login/bin:/usr/bin:/cur/bin"
    assert agent_env.merge_path("", "/only") == "/only"

    monkeypatch.setenv("NOTEAI_TEST_KEY", "from_os_env")
    assert agent_env.lookup_api_key("NOTEAI_TEST_KEY", {"NOTEAI_TEST_KEY": "from_shell"}) == "from_os_env"

    monkeypatch.delenv("NOTEAI_TEST_KEY", raising=False)
    assert agent_env.lookup_api_key("NOTEAI_TEST_KEY", {"NOTEAI_TEST_KEY": "from_shell"}) == "from_shell"

    monkeypatch.setattr(config, "noteai_test_key", "from_config", raising=False)
    assert agent_env.lookup_api_key("NOTEAI_TEST_KEY", {}) == "from_config"

    monkeypatch.setattr(config, "api_key", "main_api_key_value", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert agent_env.lookup_api_key("OPENAI_API_KEY", {}) == "main_api_key_value"


def test_build_agent_env_merges_path_and_preserves_os_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        agent_env,
        "get_login_shell_env",
        lambda: {"PATH": "/login/bin:/usr/bin", "ONLY_LOGIN": "yes", "KEEP_ME": "shell_should_not_overwrite"},
    )
    monkeypatch.setenv("PATH", "/usr/bin:/current/bin")
    monkeypatch.setenv("KEEP_ME", "os_value")
    monkeypatch.setenv("AGENT_TEST_TOKEN", "token_from_env")

    env = agent_env.build_agent_env(["AGENT_TEST_TOKEN"])
    assert env["PATH"] == "/login/bin:/usr/bin:/current/bin"
    assert env["ONLY_LOGIN"] == "yes"
    assert env["KEEP_ME"] == "os_value"
    assert env["NO_COLOR"] == "1" and env["FORCE_COLOR"] == "0"
    assert env["AGENT_TEST_TOKEN"] == "token_from_env"


def test_validate_prompt_guards() -> None:
    assert agent_env.validate_prompt("  正常任务  ") == (True, "")
    assert agent_env.validate_prompt("   ")[0] is False
    assert agent_env.validate_prompt("x" * 20, max_length=10)[0] is False
    assert agent_env.validate_prompt("abc\x00def")[0] is False
    assert agent_env.validate_prompt("abc\x07def")[0] is False
    assert agent_env.validate_prompt("  -rf /")[0] is False
    assert agent_env.validate_prompt("-- help")[0] is False
