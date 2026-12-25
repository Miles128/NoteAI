"""Runtime RAG config helpers."""

from __future__ import annotations

import pytest
from sidecar.rag import rag_config

from config import config


@pytest.fixture
def _restore_rag_settings():
    snapshot = {
        "rag_hyde_enabled": config.rag_hyde_enabled,
        "rag_hyde_threshold": config.rag_hyde_threshold,
        "rag_rerank_enabled": config.rag_rerank_enabled,
        "rag_dense_weight": config.rag_dense_weight,
        "rag_top_k": config.rag_top_k,
        "rag_web_search_enabled": config.rag_web_search_enabled,
    }
    yield
    for key, value in snapshot.items():
        setattr(config, key, value)


def test_hybrid_weights_from_config(_restore_rag_settings) -> None:
    config.rag_dense_weight = 0.8
    dense, sparse = rag_config.hybrid_weights()
    assert dense == pytest.approx(0.8)
    assert sparse == pytest.approx(0.2)


def test_top_k_from_config(_restore_rag_settings) -> None:
    config.rag_top_k = 4
    assert rag_config.top_k() == 4


def test_hyde_can_be_disabled(_restore_rag_settings) -> None:
    config.rag_hyde_enabled = False
    assert rag_config.hyde_enabled() is False


def test_web_search_can_be_disabled(_restore_rag_settings) -> None:
    config.rag_web_search_enabled = False
    assert rag_config.web_search_enabled() is False
    config.rag_web_search_enabled = True
    assert rag_config.web_search_enabled() is True


def test_web_search_defaults_off_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(config, "rag_web_search_enabled", raising=False)
    assert rag_config.web_search_enabled() is False


def test_web_search_timeout_seconds_default_and_clamp(monkeypatch: pytest.MonkeyPatch) -> None:
    from config.app_config import AppConfig

    assert AppConfig().rag_web_search_timeout_seconds == 3.5

    monkeypatch.setattr(config, "rag_web_search_timeout_seconds", 3.5, raising=False)
    assert rag_config.web_search_timeout_seconds() == 3.5

    monkeypatch.setattr(config, "rag_web_search_timeout_seconds", 0.1, raising=False)
    assert rag_config.web_search_timeout_seconds() == 1.0

    monkeypatch.setattr(config, "rag_web_search_timeout_seconds", 99.0, raising=False)
    assert rag_config.web_search_timeout_seconds() == 12.0

    monkeypatch.setattr(config, "rag_web_search_timeout_seconds", "bad", raising=False)
    assert rag_config.web_search_timeout_seconds() == 3.5


def test_deepseek_web_search_available_requires_official_config(monkeypatch) -> None:
    monkeypatch.setattr(config, "rag_web_search_enabled", True)
    monkeypatch.setattr(config, "api_key", "sk-test-123456")
    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com")
    monkeypatch.setattr(config, "model_name", "deepseek-flash")

    assert rag_config.deepseek_web_search_available() is True

    monkeypatch.setattr(config, "api_base", "https://api.openai.com/v1")
    assert rag_config.deepseek_web_search_available() is False

    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com")
    monkeypatch.setattr(config, "model_name", "gpt-4o")
    assert rag_config.deepseek_web_search_available() is False

    monkeypatch.setattr(config, "model_name", "deepseek-flash")
    # 可用性只看 providers/凭据；是否在问答中自动启用由 rag_web_search_enabled 控制。
    monkeypatch.setattr(config, "rag_web_search_enabled", False)
    assert rag_config.deepseek_web_search_available() is True


@pytest.mark.parametrize(
    "model",
    ["deepseek-flash", "deepseek-v4-flash", "deepseek-v4-flash-vision-exp", "deepseek-chat", "deepseek-reasoner"],
)
def test_deepseek_web_search_supported_aliases_empirically_verified(monkeypatch, model: str) -> None:
    """2026-12-24 对 api.deepseek.com 实测：这些模型名声明 deepseek_web_search 均返回 HTTP 200。"""
    monkeypatch.setattr(config, "api_key", "sk-test-123456")
    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com/v1")
    monkeypatch.setattr(config, "model_name", model)
    assert model in rag_config._DEEPSEEK_SERVER_SEARCH_MODELS
    assert rag_config.deepseek_web_search_available() is True


@pytest.mark.parametrize("model", ["deepseek-v4-pro", "gpt-4o"])
def test_deepseek_web_search_rejects_unsupported_models(monkeypatch, model: str) -> None:
    """deepseek-v4-pro 实测 HTTP 400 明确不支持服务端联网工具，必须回退客户端抓取。"""
    monkeypatch.setattr(config, "api_key", "sk-test-123456")
    monkeypatch.setattr(config, "api_base", "https://api.deepseek.com")
    monkeypatch.setattr(config, "model_name", model)
    assert model not in rag_config._DEEPSEEK_SERVER_SEARCH_MODELS
    assert rag_config.deepseek_web_search_available() is False
