"""Global test setup.

Unit tests must never reach the real LLM API: with the AI master switch forced
off, code paths like the conversion LLM rewrite short-circuit before any
network I/O. Tests that intentionally exercise AI-gate behavior (test_ai_gate)
re-enable it on their own via monkeypatch, which runs after this fixture.
"""

from __future__ import annotations

import pytest

from config import config


@pytest.fixture(autouse=True)
def _no_real_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "ai_enabled", False, raising=False)
    # 问答联网搜索默认开启；单元测试不得访问真实搜索引擎，按需在用例内重新打开。
    monkeypatch.setattr(config, "rag_web_search_enabled", False, raising=False)
