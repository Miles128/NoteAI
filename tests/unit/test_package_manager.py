from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import utils.package_manager as pm


@pytest.fixture
def isolated_pm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    app_venv = tmp_path / "app_venv"
    wheel_cache = tmp_path / "wheel_cache"
    lock_file = tmp_path / "requirements-lock.json"
    monkeypatch.setattr(pm, "_APP_VENV_DIR", app_venv)
    monkeypatch.setattr(pm, "_WHEEL_CACHE_DIR", wheel_cache)
    monkeypatch.setattr(pm, "_REQUIREMENTS_LOCK", lock_file)
    monkeypatch.delenv("NOTEAI_BUNDLED_RUNTIME", raising=False)
    monkeypatch.setattr(
        "utils.component_state.is_component_removed",
        lambda _name: False,
    )
    monkeypatch.setattr("utils.component_state.get_removed_components", lambda: {})
    return SimpleEnv(tmp_path, app_venv, wheel_cache, lock_file)


class SimpleEnv:
    def __init__(self, root: Path, app_venv: Path, wheel_cache: Path, lock_file: Path):
        self.root = root
        self.app_venv = app_venv
        self.wheel_cache = wheel_cache
        self.lock_file = lock_file
        self.calls: list[tuple[list[str], dict]] = []
        self.next_result: object = subprocess.CompletedProcess([], 0, stdout="ok", stderr="")

    def fake_run(self, cmd, **kwargs):
        self.calls.append((list(cmd), dict(kwargs)))
        if isinstance(self.next_result, BaseException):
            raise self.next_result
        return self.next_result


def test_uninstall_bundled_runtime_refused_and_list_components_removable(isolated_pm, monkeypatch) -> None:
    monkeypatch.setenv("NOTEAI_BUNDLED_RUNTIME", "1")
    monkeypatch.setattr(pm, "is_feature_available", lambda _f: False)
    monkeypatch.setattr(pm.subprocess, "run", isolated_pm.fake_run)

    ok, msg = pm.uninstall_feature("rag")
    assert ok is False
    assert "内置" in msg
    assert isolated_pm.calls == []

    comps = pm.list_components()
    assert len(comps) == 1
    assert comps[0]["id"] == "rag"
    assert comps[0]["removable"] is False


def test_list_components_non_bundled_is_removable(isolated_pm, monkeypatch) -> None:
    monkeypatch.setattr(pm, "is_feature_available", lambda _f: True)
    comps = pm.list_components()
    assert comps[0]["removable"] is True
    assert comps[0]["installed"] is True


def test_uninstall_unknown_feature_and_pip_fallback_and_uv_args(isolated_pm, monkeypatch) -> None:
    monkeypatch.setattr(pm.subprocess, "run", isolated_pm.fake_run)
    ok, msg = pm.uninstall_feature("not_a_feature")
    assert ok is False and "unknown feature" in msg
    assert isolated_pm.calls == []

    py_dir = isolated_pm.app_venv / "bin"
    py_dir.mkdir(parents=True)
    py_exe = py_dir / "python3"
    py_exe.write_bytes(b"")
    monkeypatch.setattr(pm, "_uv_bin", lambda: "/opt/homebrew/bin/uv")

    isolated_pm.lock_file.write_text(
        json.dumps({"rag": {"packages": ["zvec>=0.8.0"]}, "keep": {"packages": ["foo"]}}),
        encoding="utf-8",
    )
    ok, msg = pm.uninstall_feature("rag")
    assert (ok, msg) == (True, "uninstalled")
    cmd, kwargs = isolated_pm.calls[0]
    assert cmd == [
        "/opt/homebrew/bin/uv",
        "pip",
        "uninstall",
        "--python",
        str(py_exe),
        "-y",
        "zvec",
        "fastembed",
    ]
    assert kwargs["timeout"] == 300 and kwargs["capture_output"] is True and kwargs["text"] is True
    assert kwargs["env"]["PIP_DISABLE_PIP_VERSION_CHECK"] == "1"
    saved = json.loads(isolated_pm.lock_file.read_text(encoding="utf-8"))
    assert "rag" not in saved and saved["keep"] == {"packages": ["foo"]}

    isolated_pm.calls.clear()
    monkeypatch.setattr(pm, "_uv_bin", lambda: "/usr/bin/pip")
    ok, _ = pm.uninstall_feature("rag")
    assert ok is True
    assert isolated_pm.calls[0][0] == [str(py_exe), "-m", "pip", "uninstall", "-y", "zvec", "fastembed"]


def test_uninstall_failure_timeout_and_missing_manager_preserve_lock(isolated_pm, monkeypatch) -> None:
    monkeypatch.setattr(pm, "_target_python", lambda: sys.executable)
    monkeypatch.setattr(pm, "_uv_bin", lambda: None)
    monkeypatch.setattr(pm.subprocess, "run", isolated_pm.fake_run)

    isolated_pm.lock_file.write_text(json.dumps({"rag": {"packages": ["zvec"]}}), encoding="utf-8")
    isolated_pm.next_result = subprocess.CompletedProcess([], 1, stdout="", stderr="permission denied")
    ok, msg = pm.uninstall_feature("rag")
    assert ok is False and "uninstall failed: permission denied" in msg
    assert isolated_pm.calls[0][0] == [sys.executable, "-m", "pip", "uninstall", "-y", "zvec", "fastembed"]
    assert json.loads(isolated_pm.lock_file.read_text(encoding="utf-8")) == {"rag": {"packages": ["zvec"]}}

    isolated_pm.next_result = subprocess.TimeoutExpired(cmd="pip", timeout=300)
    ok, msg = pm.uninstall_feature("rag")
    assert ok is False and msg == "uninstall timed out"

    isolated_pm.next_result = FileNotFoundError("missing pip")
    ok, msg = pm.uninstall_feature("rag")
    assert ok is False and "package manager not found" in msg


def test_ensure_feature_paths_and_lock_and_no_real_subprocess(isolated_pm, monkeypatch) -> None:
    monkeypatch.setattr(pm, "is_feature_available", lambda _f: True)
    monkeypatch.setattr(pm.subprocess, "run", isolated_pm.fake_run)
    assert pm.ensure_feature("rag") == (True, "already installed")
    assert isolated_pm.calls == []

    states = iter([False, True])
    monkeypatch.setattr(pm, "is_feature_available", lambda _f: next(states))
    assert pm.ensure_feature("rag") == (True, "installed by another thread")
    assert isolated_pm.calls == []

    monkeypatch.setattr(pm, "is_feature_available", lambda _f: False)
    assert pm.ensure_feature("nope") == (False, "unknown feature: nope")
    assert isolated_pm.calls == []

    monkeypatch.setattr(pm, "_target_python", lambda: "/venv/bin/python")
    monkeypatch.setattr(pm, "_uv_bin", lambda: "/usr/local/bin/uv")
    isolated_pm.next_result = subprocess.CompletedProcess([], 0, stdout="done", stderr="")
    ok, msg = pm.ensure_feature("rag", show_progress=True)
    assert (ok, msg) == (True, "installed")
    cmd, kwargs = isolated_pm.calls[0]
    assert cmd[:6] == ["/usr/local/bin/uv", "pip", "install", "--python", "/venv/bin/python", "--cache-dir"]
    assert cmd[6] == str(isolated_pm.wheel_cache)
    assert cmd[7:] == ["zvec>=0.8.0", "fastembed>=0.4.0"]
    assert kwargs["capture_output"] is False
    assert json.loads(isolated_pm.lock_file.read_text(encoding="utf-8")) == {
        "rag": {"packages": ["zvec>=0.8.0", "fastembed>=0.4.0"]}
    }

    isolated_pm.calls.clear()
    monkeypatch.setattr(pm, "_uv_bin", lambda: None)
    ok, msg = pm.ensure_feature("rag", show_progress=False)
    assert (ok, msg) == (True, "installed")
    assert isolated_pm.calls[0][0] == ["/venv/bin/python", "-m", "pip", "install", "zvec>=0.8.0", "fastembed>=0.4.0"]
    assert isolated_pm.calls[0][1]["capture_output"] is True


def test_ensure_feature_failure_and_exceptions_do_not_crash(isolated_pm, monkeypatch) -> None:
    monkeypatch.setattr(pm, "is_feature_available", lambda _f: False)
    monkeypatch.setattr(pm, "_target_python", lambda: sys.executable)
    monkeypatch.setattr(pm, "_uv_bin", lambda: "/usr/local/bin/uv")
    monkeypatch.setattr(pm.subprocess, "run", isolated_pm.fake_run)

    isolated_pm.next_result = subprocess.CompletedProcess([], 2, stdout="", stderr="network down")
    ok, msg = pm.ensure_feature("rag")
    assert ok is False and "install failed: network down" in msg
    assert not isolated_pm.lock_file.exists()

    isolated_pm.next_result = subprocess.TimeoutExpired(cmd="uv", timeout=300)
    assert pm.ensure_feature("rag") == (False, "install timed out")

    isolated_pm.next_result = FileNotFoundError("no uv")
    ok, msg = pm.ensure_feature("rag")
    assert ok is False and "package manager not found" in msg


def test_feature_helpers_and_preferred_python(isolated_pm) -> None:
    assert pm._feature_package_names("rag") == ["zvec", "fastembed"]
    assert pm._feature_package_names("unknown") == []
    missing = pm.get_missing_features()
    assert set(missing) == {"rag"}
    assert isinstance(missing["rag"], bool)

    app_py = isolated_pm.app_venv / "bin" / "python"
    app_py.parent.mkdir(parents=True, exist_ok=True)
    app_py.write_bytes(b"")
    assert pm._app_python() == str(app_py)
    pm.preferred_python.cache_clear()
    assert pm.preferred_python() == str(app_py)
    assert pm._target_python() == str(app_py)
    pm.preferred_python.cache_clear()
