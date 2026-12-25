from __future__ import annotations

import json
from pathlib import Path

import pytest

from config.workspace_state import WorkspaceStateError, WorkspaceStateManager


def test_save_and_load_roundtrip_and_backup_rotation(tmp_path: Path) -> None:
    state_file = tmp_path / "state_dir" / "workspace.json"
    mgr = WorkspaceStateManager(state_file)
    ws1 = tmp_path / "ws1"
    ws2 = tmp_path / "ws2"
    ws1.mkdir()
    ws2.mkdir()

    ok, _ = mgr.save_workspace(str(ws1), {"custom": "v1"})
    assert ok is True
    loaded_path, data = mgr.load_workspace()
    assert loaded_path == str(ws1)
    assert data["custom"] == "v1" and data["version"] == "1.0.0"
    assert not list(state_file.parent.glob("*.tmp"))

    ok2, _ = mgr.save_workspace(str(ws2))
    assert ok2 is True
    backup = state_file.with_suffix(".json.bak")
    assert backup.exists()
    assert json.loads(backup.read_text(encoding="utf-8"))["workspace_path"] == str(ws1)
    loaded_path2, _ = mgr.load_workspace()
    assert loaded_path2 == str(ws2)


def test_save_rejects_empty_or_missing_workspace(tmp_path: Path) -> None:
    state_file = tmp_path / "ws.json"
    mgr = WorkspaceStateManager(state_file)
    assert mgr.save_workspace("") == (False, "工作区路径为空")
    ok, msg = mgr.save_workspace(str(tmp_path / "does_not_exist"))
    assert ok is False and "不存在" in msg
    assert not state_file.exists()


def test_load_missing_deleted_workspace_and_corrupt_fallback(tmp_path: Path) -> None:
    state_file = tmp_path / "ws.json"
    mgr = WorkspaceStateManager(state_file)
    assert mgr.load_workspace() == (None, {})

    ws1 = tmp_path / "ws_a"
    ws2 = tmp_path / "ws_b"
    ws1.mkdir()
    ws2.mkdir()
    mgr.save_workspace(str(ws1))
    mgr.save_workspace(str(ws2))

    state_file.write_text("{not valid json", encoding="utf-8")
    restored_path, restored = mgr.load_workspace()
    assert restored_path == str(ws1)
    assert restored["workspace_path"] == str(ws1)

    state_file.unlink()
    state_file.with_suffix(".json.bak").write_text("also bad", encoding="utf-8")
    assert mgr.load_workspace() == (None, {})

    mgr.save_workspace(str(ws2))
    ws2.rmdir()
    p, d = mgr.load_workspace()
    assert p is None and d.get("workspace_path") == str(ws2)


def test_clear_workspace_state_creates_backup_and_is_idempotent(tmp_path: Path) -> None:
    state_file = tmp_path / "ws.json"
    mgr = WorkspaceStateManager(state_file)
    ws = tmp_path / "w"
    ws.mkdir()
    mgr.save_workspace(str(ws))

    ok, _ = mgr.clear_workspace_state()
    assert ok is True
    assert not state_file.exists()
    backup = state_file.with_suffix(".json.bak")
    assert backup.exists()
    assert json.loads(backup.read_text(encoding="utf-8"))["workspace_path"] == str(ws)
    assert mgr.load_workspace() == (None, {})
    assert mgr.clear_workspace_state()[0] is True


def test_atomic_write_errors_raise_and_clean_temp_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mgr = WorkspaceStateManager(tmp_path / "sub" / "ws.json")
    ws = tmp_path / "w"
    ws.mkdir()

    with pytest.MonkeyPatch.context() as m:
        m.setattr(
            "config.workspace_state.tempfile.mkstemp",
            lambda **kw: (_ for _ in ()).throw(PermissionError("denied")),
        )
        ok, msg = mgr.save_workspace(str(ws))
        assert ok is False and "没有写入权限" in msg

    monkeypatch.setattr(
        "config.workspace_state.shutil.move",
        lambda a, b: (_ for _ in ()).throw(OSError("move failed")),
    )
    ok2, msg2 = mgr.save_workspace(str(ws))
    assert ok2 is False and "move failed" in msg2
    assert not list((tmp_path / "sub").glob("*.tmp"))


def test_atomic_write_direct_permission_error_maps_to_domain_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr = WorkspaceStateManager(tmp_path / "ws.json")
    monkeypatch.setattr("config.workspace_state.json.dump", lambda *a, **kw: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(WorkspaceStateError):
        mgr._atomic_write({"a": 1})
