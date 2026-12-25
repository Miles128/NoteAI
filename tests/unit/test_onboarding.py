"""Tests for first-run onboarding RPCs.

Covers:
- workspace_handler.get_onboarding_status / mark_onboarding_done
- config_handler.test_api_config (connectivity check only, never persists)
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from sidecar.handlers.config_handler import ConfigHandler
from sidecar.handlers.workspace_handler import WorkspaceHandler
from sidecar.rag.model_preload import ModelWarmupManager

from config import config


def _config_handler() -> ConfigHandler:
    return ConfigHandler(SimpleNamespace(_ctx=SimpleNamespace(config=config, logger=None)))


def _workspace_handler() -> WorkspaceHandler:
    server = SimpleNamespace(_ctx=SimpleNamespace(config=config, logger=None))
    return WorkspaceHandler(server)


# ---------------------------------------------------------------------------
# get_onboarding_status
# ---------------------------------------------------------------------------


def test_get_onboarding_status_without_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "sidecar.handlers.workspace_handler.workspace_manager.load_workspace",
        lambda: (None, {}),
    )
    monkeypatch.setattr(ModelWarmupManager, "is_ready", classmethod(lambda cls: False))
    prev_key = config.api_key
    config.api_key = ""
    try:
        status = _workspace_handler()._get_onboarding_status({})
    finally:
        config.api_key = prev_key

    assert status["workspace_set"] is False
    assert status["workspace_path"] == ""
    assert status["api_key_configured"] is False
    assert status["models_ready"] is False
    assert status["onboarding_done"] is False


def test_get_onboarding_status_reflects_ready_states(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    monkeypatch.setattr(
        "sidecar.handlers.workspace_handler.workspace_manager.load_workspace",
        lambda: (str(workspace), {"workspace_path": str(workspace), "onboarding_done": True}),
    )
    monkeypatch.setattr(ModelWarmupManager, "is_ready", classmethod(lambda cls: True))
    prev_key = config.api_key
    config.api_key = "sk-test-key"
    try:
        status = _workspace_handler()._get_onboarding_status({})
    finally:
        config.api_key = prev_key

    assert status["workspace_set"] is True
    assert status["workspace_path"] == str(workspace)
    assert status["api_key_configured"] is True
    assert status["models_ready"] is True
    assert status["onboarding_done"] is True


def test_mark_onboarding_done_persists_additional_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    saved_calls: list[dict] = []

    monkeypatch.setattr(
        "sidecar.handlers.workspace_handler.workspace_manager.load_workspace",
        lambda: (str(workspace), {"workspace_path": str(workspace), "custom_flag": 1}),
    )

    def fake_save(path, additional_data=None):
        saved_calls.append({"path": path, "additional_data": additional_data})
        return True, "ok"

    monkeypatch.setattr("sidecar.handlers.workspace_handler.workspace_manager.save_workspace", fake_save)

    result = _workspace_handler()._mark_onboarding_done({})
    assert result == {"success": True, "persisted": True}
    assert len(saved_calls) == 1
    assert saved_calls[0]["path"] == str(workspace)
    extra = saved_calls[0]["additional_data"]
    assert extra["onboarding_done"] is True
    # 既有 additional_data 字段不丢失
    assert extra["custom_flag"] == 1
    # save_workspace 自身管理的字段不回传，避免覆盖新时间戳
    assert "workspace_path" not in extra
    assert "last_opened_at" not in extra
    assert "version" not in extra


def test_mark_onboarding_done_save_failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    monkeypatch.setattr(
        "sidecar.handlers.workspace_handler.workspace_manager.load_workspace",
        lambda: (str(workspace), {}),
    )
    monkeypatch.setattr(
        "sidecar.handlers.workspace_handler.workspace_manager.save_workspace",
        lambda path, additional_data=None: (False, "磁盘写入失败"),
    )
    result = _workspace_handler()._mark_onboarding_done({})
    assert result["success"] is False
    assert "磁盘写入失败" in result["message"]


# ---------------------------------------------------------------------------
# test_api_config（config_handler，仅测试不落盘）
# ---------------------------------------------------------------------------


def test_test_api_config_rejects_empty_and_masked_key(monkeypatch: pytest.MonkeyPatch) -> None:
    called = []

    def fake_test(*args, **kwargs):
        called.append(args)
        return True, "ok"

    monkeypatch.setattr("sidecar.handlers.config_handler.test_api_connection", fake_test)
    handler = _config_handler()

    empty = handler._test_api_config({"api_key": ""})
    assert empty["success"] is False
    masked = handler._test_api_config({"api_key": "sk-1■■■■abcd"})
    assert masked["success"] is False
    assert called == []  # 无效入参不触发真实连接测试


def test_test_api_config_does_not_persist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "sidecar.handlers.config_handler.test_api_connection",
        lambda k, b, m, disable_thinking=None: (True, "ok"),
    )
    prev_key, prev_base, prev_model = config.api_key, config.api_base, config.model_name
    try:
        _config_handler()._test_api_config(
            {"api_key": "sk-newkey-12345", "api_base": "http://localhost:11434/v1", "model_name": "qwen2.5:7b"}
        )
        assert config.api_key == prev_key
        assert config.api_base == prev_base
        assert config.model_name == prev_model
    finally:
        config.api_key, config.api_base, config.model_name = prev_key, prev_base, prev_model


def test_api_config_handler_defaults_to_deepseek_flash(monkeypatch: pytest.MonkeyPatch) -> None:
    """E2：test_api_config 走独立测连；save_api_config 不再联网测连。"""
    captured: list[tuple[str, str, str]] = []

    def fake_test(k, b, m, *args, **kwargs):
        captured.append((k, b, m))
        return True, "ok"

    monkeypatch.setattr("sidecar.handlers.config_handler.test_api_connection", fake_test)
    monkeypatch.setattr("config.app_config.AppConfig.save", lambda self: (True, "ok"))
    monkeypatch.delenv("NOTEAI_API_KEY", raising=False)
    handler = _config_handler()

    prev_key, prev_base, prev_model = config.api_key, config.api_base, config.model_name
    try:
        test_res = handler._test_api_config({"api_key": "sk-test-123456"})
        save_res = handler._save_api_config({"api_key": "sk-test-123456"})
    finally:
        config.api_key, config.api_base, config.model_name = prev_key, prev_base, prev_model

    assert test_res["success"] is True
    assert save_res["success"] is True
    assert captured == [("sk-test-123456", "https://api.deepseek.com", "deepseek-flash")]


def test_save_api_config_decoupled_validation_and_max_tokens_clamp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTEAI_API_KEY", raising=False)
    monkeypatch.setattr(
        "sidecar.handlers.config_handler.test_api_connection",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("save_api_config must never run connection test")),
    )
    saved: list[tuple] = []

    def _fake_save(self):
        saved.append((self.api_key, self.api_base, self.model_name, self.max_tokens))
        return True, "ok"

    monkeypatch.setattr("config.app_config.AppConfig.save", _fake_save)
    handler = _config_handler()

    prev = (
        config.api_key,
        config.api_base,
        config.model_name,
        config.temperature,
        config.max_tokens,
        config.max_context_tokens,
    )
    try:
        config.api_key = "sk-existing-123456"
        config.api_base = "https://api.deepseek.com"
        config.model_name = "deepseek-flash"

        r1 = handler._save_api_config(
            {
                "api_key": "",
                "api_base": "https://api.deepseek.com",
                "model_name": "deepseek-flash",
                "temperature": 0.4,
                "max_tokens": 8000,
                "max_context_tokens": 64000,
            }
        )
        assert r1["success"] is True
        assert config.api_key == "sk-existing-123456"
        assert len(saved) == 1

        bad_url = handler._save_api_config({"api_key": "sk-newkey-123456", "api_base": "not-a-url"})
        assert bad_url["success"] is False and "格式无效" in bad_url["message"]

        short_key = handler._save_api_config({"api_key": "abc", "api_base": "https://api.deepseek.com"})
        assert short_key["success"] is False and "API Key" in short_key["message"]

        masked = handler._save_api_config(
            {
                "api_key": "sk-■■■■abcd",
                "api_base": "https://api.deepseek.com",
                "model_name": "deepseek-flash",
            }
        )
        assert masked["success"] is True and config.api_key == "sk-existing-123456"

        config.api_key = ""
        empty_first = handler._save_api_config({"api_key": "   ", "api_base": "https://api.deepseek.com"})
        assert empty_first["success"] is False and "不能为空" in empty_first["message"]
        config.api_key = "sk-existing-123456"

        clamp = handler._save_api_config(
            {
                "api_key": "sk-existing-123456",
                "api_base": "https://api.deepseek.com",
                "model_name": "deepseek-flash",
                "temperature": 0.7,
                "max_tokens": 32000,
                "max_context_tokens": 16000,
            }
        )
        assert clamp["success"] is True
        assert config.max_tokens < config.max_context_tokens
        assert str(config.max_tokens) in clamp["message"]
    finally:
        (
            config.api_key,
            config.api_base,
            config.model_name,
            config.temperature,
            config.max_tokens,
            config.max_context_tokens,
        ) = prev


def test_clear_api_key_real_persistence_and_env_override(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    sys_dir = tmp_path / "appdata"
    cred_dir = sys_dir / "credentials"
    key_file = cred_dir / "api_key.dat"
    api_json = sys_dir / "api_config.json"
    main_json = tmp_path / "config.json"

    monkeypatch.setattr("config.app_config.SYSTEM_APP_DATA_DIR", sys_dir)
    monkeypatch.setattr("config.app_config.API_CONFIG_FILE", api_json)
    monkeypatch.setattr("config.app_config.PROJECT_CONFIG_PATH", str(main_json))
    monkeypatch.setattr("utils.keyring_store.SYSTEM_APP_DATA_DIR", sys_dir, raising=False)
    monkeypatch.setattr("utils.keyring_store._app_data_dir", lambda: sys_dir, raising=False)
    monkeypatch.setattr("utils.keyring_store._fallback_path", lambda: key_file)
    monkeypatch.setattr("utils.keyring_store._legacy_fallback_path", lambda: tmp_path / "legacy_api_key", raising=False)
    monkeypatch.setattr("utils.keyring_store._read_legacy_macos_keychain", lambda: "")
    monkeypatch.delenv("NOTEAI_API_KEY", raising=False)

    handler = _config_handler()
    prev_key = config.api_key
    try:
        config.api_key = ""
        r_save = handler._save_api_config(
            {
                "api_key": "sk-real-persist-123",
                "api_base": "https://api.deepseek.com",
                "model_name": "deepseek-flash",
            }
        )
        assert r_save["success"] is True, r_save
        assert key_file.is_file()
        assert "api_key" not in json.loads(api_json.read_text(encoding="utf-8"))
        assert "api_key" not in json.loads(main_json.read_text(encoding="utf-8"))
        assert handler._get_api_config({}).get("api_key_source") == "file"

        r_clear = handler._save_api_config({"clear_api_key": True})
        assert r_clear["success"] is True, r_clear
        assert not key_file.exists()
        assert config.api_key == ""
        assert handler._get_api_config({})["api_key_source"] == ""

        from config.app_config import AppConfig

        reloaded = AppConfig.load_from_file(str(main_json))
        assert reloaded.api_key == "", "cleared key must not resurrect on reload"

        # 环境变量只读覆盖
        monkeypatch.setenv("NOTEAI_API_KEY", "sk-env-readonly-123")
        monkeypatch.setattr(config, "api_key", "sk-env-readonly-123")
        assert handler._get_api_config({})["api_key_source"] == "env"
        overwrite = handler._save_api_config({"api_key": "sk-other-key-12345", "api_base": "https://api.deepseek.com"})
        assert overwrite["success"] is False and "NOTEAI_API_KEY" in overwrite["message"]
    finally:
        config.api_key = prev_key
