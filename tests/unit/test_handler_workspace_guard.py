"""Regression tests for BaseHandler._require_workspace."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sidecar.handlers.base import NO_WORKSPACE_MESSAGE, BaseHandler


def _make_handler(workspace_path):
    server = SimpleNamespace(_ctx=SimpleNamespace(config=SimpleNamespace(workspace_path=workspace_path)))
    return BaseHandler(server)


@pytest.mark.parametrize("extra", [None, {"started": False}])
def test_returns_workspace_when_set(extra) -> None:
    workspace, error = _make_handler("/tmp/example-workspace")._require_workspace(extra=extra)
    assert workspace == "/tmp/example-workspace"
    assert error is None


@pytest.mark.parametrize("workspace_path", [None, ""])
def test_missing_workspace_returns_default_error(workspace_path) -> None:
    workspace, error = _make_handler(workspace_path)._require_workspace()
    assert workspace is None
    assert error == {"success": False, "message": NO_WORKSPACE_MESSAGE}


def test_custom_message() -> None:
    _, error = _make_handler(None)._require_workspace(message="请先选择工作区")
    assert error["message"] == "请先选择工作区"


def test_extra_fields_merged() -> None:
    _, error = _make_handler(None)._require_workspace(extra={"started": False})
    assert error == {"success": False, "message": NO_WORKSPACE_MESSAGE, "started": False}
