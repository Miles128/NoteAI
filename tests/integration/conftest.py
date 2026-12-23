from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from sidecar.server import SidecarServer

from config import config


@pytest.fixture
def rpc_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    workspace = tmp_path / "ws"
    (workspace / "Notes").mkdir(parents=True)
    (workspace / "wiki").mkdir()
    monkeypatch.setattr(config, "workspace_path", str(workspace))

    server = SidecarServer()
    responses: list[dict] = []
    server._router.send_response = responses.append
    sequence = 0

    def call(method: str, params: dict | None = None) -> dict:
        nonlocal sequence
        sequence += 1
        request_id = f"integration-{sequence}"
        server.handle_request({"id": request_id, "method": method, "params": params or {}})
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            for response in responses:
                if response.get("id") == request_id:
                    return response
            time.sleep(0.005)
        raise AssertionError(f"RPC {method} timed out; responses={responses}")

    yield SimpleNamespace(workspace=workspace, call=call, server=server)
    server._router.shutdown(wait=True)
