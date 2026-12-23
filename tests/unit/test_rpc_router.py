"""Tests for RPC router."""

import time
from pathlib import Path

import pytest
from sidecar.rpc_router import RpcRouter, _sanitize_error_message


def _wait_for_responses(cap, count=1, timeout=2.0):
    """Poll until at least `count` responses arrive (handlers run async)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if len(cap.responses) >= count:
            return
        time.sleep(0.005)
    raise AssertionError(f"Timed out waiting for {count} response(s), got {len(cap.responses)}")


class TestRpcRouter:
    @pytest.fixture
    def captured(self):
        class Capture:
            def __init__(self):
                self.responses = []

            def send(self, resp):
                self.responses.append(resp)

        capture = Capture()
        router = RpcRouter(send_response=capture.send)
        return router, capture

    def test_known_sync_method(self, captured):
        router, cap = captured

        def echo(params):
            return {"msg": params.get("text", "")}

        router.register("echo", echo)
        router.handle({"id": "1", "method": "echo", "params": {"text": "hello"}})

        _wait_for_responses(cap)
        assert len(cap.responses) == 1
        assert cap.responses[0]["id"] == "1"
        assert cap.responses[0]["result"] == {"msg": "hello"}

    def test_unknown_method(self, captured):
        router, cap = captured
        router.handle({"id": "2", "method": "nonexistent", "params": {}})
        assert len(cap.responses) == 1
        assert "error" in cap.responses[0]
        err = cap.responses[0]["error"]
        assert isinstance(err, dict)
        assert err["code"] == "METHOD_NOT_FOUND"
        assert "Unknown method" in err["message"]

    def test_async_method(self, captured):
        """All handlers run in the thread pool; a slow handler must not block
        the router and must still deliver its result."""
        import threading

        router, cap = captured
        event = threading.Event()

        def slow(params):
            event.set()
            return {"done": True}

        router.register("slow", slow)
        router.handle({"id": "3", "method": "slow", "params": {}})
        event.wait(timeout=2)
        assert len(cap.responses) >= 1
        assert cap.responses[0]["result"] == {"done": True}

    def test_error_propagation(self, captured):
        router, cap = captured

        def failing(params):
            raise ValueError("boom")

        router.register("fail", failing)
        router.handle({"id": "4", "method": "fail", "params": {}})
        _wait_for_responses(cap)
        assert "error" in cap.responses[0]
        err = cap.responses[0]["error"]
        assert isinstance(err, dict)
        assert err["code"] == "INTERNAL_ERROR"
        assert "boom" in err["message"]

    def test_error_message_sanitizes_workspace_and_home_paths(self, captured, tmp_path):
        router, cap = captured
        ws = tmp_path / "workspace"
        ws.mkdir()
        home = Path.home()

        from config import config

        config.workspace_path = str(ws)

        def failing_with_paths(params):
            raise RuntimeError(f"Failed at {ws} under {home}")

        router.register("fail_paths", failing_with_paths)
        router.handle({"id": "5", "method": "fail_paths", "params": {}})
        _wait_for_responses(cap)
        assert "error" in cap.responses[0]
        err = cap.responses[0]["error"]
        assert isinstance(err, dict)
        msg = err["message"]
        assert str(ws) not in msg
        assert str(home) not in msg
        assert "<workspace>" in msg
        assert "<home>" in msg

    def test_slow_handler_does_not_block_fast_pool(self, captured):
        """慢池被占满时，快方法仍应立即返回（不能被长任务拖住）。"""
        import threading

        router, cap = captured
        first_started = threading.Event()
        release = threading.Event()

        def blocking(params):
            first_started.set()
            release.wait(timeout=5)
            return {"done": params["n"]}

        router.register("slow_a", blocking, slow=True)
        router.register("slow_b", blocking, slow=True)
        router.register("fast", lambda _params: {"ok": True})

        try:
            router.handle({"id": "s1", "method": "slow_a", "params": {"n": 1}})
            router.handle({"id": "s2", "method": "slow_b", "params": {"n": 2}})
            assert first_started.wait(timeout=2)

            router.handle({"id": "f1", "method": "fast", "params": {}})
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                if any(resp["id"] == "f1" for resp in cap.responses):
                    break
                time.sleep(0.005)
            assert any(resp["id"] == "f1" for resp in cap.responses), "快方法被慢池阻塞"
        finally:
            release.set()
            _wait_for_responses(cap, count=3)

    def test_registration_defaults_to_fast_pool(self, captured):
        router, _cap = captured
        router.register("normal", lambda _params: {})
        assert router._handlers["normal"].slow is False
        router.register("heavy", lambda _params: {}, slow=True)
        assert router._handlers["heavy"].slow is True


def test_sanitize_error_message_replaces_paths():
    home = str(Path.home())
    raw = f"cannot read {home}/secret/workspace/file.txt"
    sanitized = _sanitize_error_message(raw)
    assert home not in sanitized
    assert "<home>" in sanitized
    assert "secret" in sanitized


def test_rpc_timeout_config_single_source_valid_and_synced():
    import json

    from scripts.sync_rpc_whitelist import scan_python_methods

    root = Path(__file__).resolve().parents[2]
    data = json.loads((root / "config" / "rpc_timeouts.json").read_text(encoding="utf-8"))
    overrides = data["method_timeouts"]
    registered = set(scan_python_methods())

    assert data["default_timeout_secs"] == 60
    assert set(overrides) <= registered
    assert overrides["uninstall_component"] > 300
    assert overrides["llm_rewrite_stream"] > 120 + 60

    rpc_rs = (root / "src-tauri" / "src" / "rpc.rs").read_text(encoding="utf-8")
    assert 'include_str!("../../config/rpc_timeouts.json")' in rpc_rs
