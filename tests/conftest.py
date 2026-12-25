"""Global test setup.

Unit tests must never reach the real LLM API: with the AI master switch forced
off, code paths like the conversion LLM rewrite short-circuit before any
network I/O. Tests that intentionally exercise AI-gate behavior (test_ai_gate)
re-enable it on their own via monkeypatch, which runs after this fixture.

测试默认也不得写入开发机真实的凭据文件、API 配置或仓库 config/config.json：
全部重定向到当前测试独立的 tmp_path 目录，并禁用 macOS Keychain 子进程访问。
"""

from __future__ import annotations

import pytest

import config.app_config as app_config_module
import config.constants as config_constants
import config.settings as config_settings
from config import config


@pytest.fixture(autouse=True)
def _no_real_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "ai_enabled", False, raising=False)
    monkeypatch.setattr(config, "rag_web_search_enabled", False, raising=False)


@pytest.fixture(autouse=True)
def _isolate_real_credentials_and_config(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """把所有测试的持久化配置与 API Key 路径隔离到 tmp_path，杜绝污染本机真实配置。"""
    app_data = tmp_path / "app_data"
    cred_dir = app_data / "credentials"
    api_cfg = app_data / "api_config.json"
    proj_cfg = tmp_path / "project_config.json"

    monkeypatch.setattr(config_constants, "API_CONFIG_FILE", api_cfg, raising=False)
    monkeypatch.setattr(config_settings, "API_CONFIG_FILE", api_cfg, raising=False)
    monkeypatch.setattr(app_config_module, "API_CONFIG_FILE", api_cfg, raising=False)
    monkeypatch.setattr(app_config_module, "PROJECT_CONFIG_PATH", str(proj_cfg), raising=False)
    monkeypatch.setattr(app_config_module, "SYSTEM_APP_DATA_DIR", app_data, raising=False)

    monkeypatch.setattr(config_constants, "SYSTEM_APP_DATA_DIR", app_data, raising=False)
    monkeypatch.setattr("utils.keyring_store._read_legacy_macos_keychain", lambda: "", raising=False)
    monkeypatch.setattr("utils.keyring_store._delete_legacy_macos_keychain", lambda: None, raising=False)
