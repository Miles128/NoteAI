from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from sidecar.convert_failures import record_convert_batch_results as real_record
from sidecar.handlers.transfer_handler import TransferHandler

from config import config
from config.settings import NOTES_FOLDER, RAW_FOLDER


class FakeConverter:
    def __init__(self) -> None:
        self.batch_calls: list[tuple] = []
        self.results: list[dict] = [{"success": True}]
        self.error: Exception | None = None

    def get_supported_formats(self):
        return [".pdf", ".docx", ".md", ".txt"]

    def convert_batch(self, paths, output_path, **kwargs):
        self.batch_calls.append((list(paths), output_path, dict(kwargs)))
        if self.error is not None:
            raise self.error
        return self.results


@pytest.fixture
def transfer_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ws = tmp_path / "ws"
    (ws / "Notes").mkdir(parents=True)
    monkeypatch.setattr(config, "workspace_path", str(ws), raising=False)

    sent: list[dict] = []
    progress: list[tuple] = []
    tasks: list[tuple] = []
    restarts: list[bool] = []
    converter = FakeConverter()
    downloader = SimpleNamespace(download_batch=lambda urls, save_path: [{"success": True}, {"success": False}])

    state = {"start_ok": True}

    def fake_start_task(name, fn, args=(), **kwargs):
        tasks.append((name, fn, args, kwargs))
        return state["start_ok"]

    server = SimpleNamespace(
        _ctx=SimpleNamespace(config=config),
        _send_response=lambda payload: sent.append(payload),
        _send_progress=lambda *a, **kw: progress.append((a, kw)),
        _start_task=fake_start_task,
        file_converter=converter,
        web_downloader=downloader,
        _restart_folder_monitor=lambda: restarts.append(True),
        _handle_watched_folder_files=lambda files: tasks.append(("watched_files", files)),
    )
    handler = TransferHandler(server)

    recorded: list[list[dict]] = []
    cleared: list[str] = []
    monkeypatch.setattr(
        "sidecar.convert_failures.record_convert_batch_results",
        lambda results: recorded.append(list(results)) or 0,
    )
    monkeypatch.setattr(
        "sidecar.handlers.transfer_handler.record_convert_batch_results",
        lambda results: recorded.append(list(results)) or 0,
    )
    monkeypatch.setattr(
        "sidecar.handlers.transfer_handler.clear_convert_failure",
        lambda p: cleared.append(p),
    )
    assert real_record is not None

    return SimpleNamespace(
        ws=ws,
        handler=handler,
        sent=sent,
        progress=progress,
        tasks=tasks,
        restarts=restarts,
        converter=converter,
        downloader=downloader,
        state=state,
        recorded=recorded,
        cleared=cleared,
    )


def test_import_files_validation_and_real_copy_collision_and_skips(transfer_env, tmp_path: Path) -> None:
    h = transfer_env.handler
    src_dir = tmp_path / "external"
    src_dir.mkdir()
    a_src = src_dir / "a.pdf"
    a_src.write_bytes(b"new-content")
    unsupported = src_dir / "notes.unsupported"
    unsupported.write_text("x", encoding="utf-8")

    assert h._import_files({"files": []})["success"] is False

    raw_dir = transfer_env.ws / RAW_FOLDER
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / "a.pdf").write_bytes(b"existing")

    res = h._import_files({"files": [str(a_src), str(unsupported), str(src_dir / "missing.pdf")]})
    assert res["success"] is True and res["file_count"] == 1, res
    # 占位任务只登记，复制发生在任务线程内：未跑任务前 Raw/ 不应出现副本
    assert not (raw_dir / "a_1.pdf").exists()
    assert a_src.exists(), "import must copy, not move source"

    assert len(transfer_env.tasks) == 1
    name, fn, args, kwargs = transfer_env.tasks[0]
    assert name == "file_import" and fn == h._do_file_import
    assert kwargs["kind"] == "conversion"
    sources, ws_arg, skipped = args
    assert sources == [str(a_src)]
    assert ws_arg == str(transfer_env.ws)
    assert len(skipped) == 2
    reasons = {item["reason"] for item in skipped}
    assert "文件不存在" in reasons and any("不支持的格式" in r for r in reasons)

    # 任务执行时复制进 Raw/，同名冲突自动 _1 后缀且不覆盖已有文件
    fn(*args)
    assert (raw_dir / "a_1.pdf").read_bytes() == b"new-content"
    assert (raw_dir / "a.pdf").read_bytes() == b"existing"
    assert a_src.exists()


def test_import_files_no_copied_and_busy_task_side_effect(transfer_env, tmp_path: Path) -> None:
    h = transfer_env.handler
    bad = tmp_path / "bad.xyz"
    bad.write_text("x", encoding="utf-8")
    res = h._import_files({"files": [str(bad)]})
    assert res["success"] is False and res["skipped"]
    assert transfer_env.tasks == []

    doc = tmp_path / "doc.pdf"
    doc.write_bytes(b"data")
    transfer_env.state["start_ok"] = False
    busy = h._import_files({"files": [str(doc)]})
    assert busy["success"] is False and "正在进行中" in busy["message"]
    # 先占位任务锁再复制：忙碌时不产生 Raw/ 残留副本
    assert not (transfer_env.ws / RAW_FOLDER / "doc.pdf").exists()
    assert doc.read_bytes() == b"data"


def test_do_file_import_success_and_error_events(transfer_env, tmp_path: Path) -> None:
    h = transfer_env.handler
    a_src = tmp_path / "a.pdf"
    a_src.write_bytes(b"a")
    b_src = tmp_path / "b.pdf"
    b_src.write_bytes(b"b")
    transfer_env.converter.results = [
        {"success": True, "source": "a"},
        {"success": False, "source": "b", "error": "bad"},
    ]
    h._do_file_import([str(a_src), str(b_src)], str(transfer_env.ws), [{"file": "c", "reason": "skip"}])
    assert len(transfer_env.progress) == 2
    done = next(e["result"] for e in transfer_env.sent if e.get("result", {}).get("type") == "file_import_complete")
    assert done["data"]["imported"] == 1
    assert done["data"]["failed"] == 2
    assert done["data"]["skipped"][0]["file"] == "c"
    assert transfer_env.recorded and transfer_env.recorded[0][0]["source"] == "a"
    assert transfer_env.converter.batch_calls[0][1] == str(transfer_env.ws / NOTES_FOLDER)
    raw_dir = transfer_env.ws / RAW_FOLDER
    assert transfer_env.converter.batch_calls[0][0] == [str(raw_dir / "a.pdf"), str(raw_dir / "b.pdf")]

    transfer_env.sent.clear()
    transfer_env.converter.error = RuntimeError("converter exploded")
    h._do_file_import([str(a_src)], str(transfer_env.ws), [])
    err_ev = next(e["result"] for e in transfer_env.sent if e.get("result", {}).get("type") == "file_import_error")
    assert "converter exploded" in err_ev["error"]

    transfer_env.sent.clear()
    h._do_file_import([str(tmp_path / "missing.pdf")], str(transfer_env.ws), [])
    done = next(e["result"] for e in transfer_env.sent if e.get("result", {}).get("type") == "file_import_complete")
    assert done["data"]["success"] is False
    assert done["data"]["imported"] == 0
    assert done["data"]["skipped"][0]["reason"] == "文件不存在"


def test_auto_convert_pending_and_do_auto_convert(transfer_env, monkeypatch: pytest.MonkeyPatch) -> None:
    h = transfer_env.handler
    monkeypatch.setattr("sidecar.ingest_scan.scan_convert_pending", lambda _ws: ["p1.pdf", "p2.pdf"])

    monkeypatch.setattr(config, "workspace_path", "", raising=False)
    assert h._auto_convert_pending({})["success"] is False
    monkeypatch.setattr(config, "workspace_path", str(transfer_env.ws), raising=False)

    monkeypatch.setattr("sidecar.ingest_scan.scan_convert_pending", lambda _ws: [])
    assert h._auto_convert_pending({})["pending"] == 0

    monkeypatch.setattr("sidecar.ingest_scan.scan_convert_pending", lambda _ws: ["p1.pdf", "p2.pdf"])
    transfer_env.state["start_ok"] = False
    busy = h._auto_convert_pending({})
    assert busy["success"] is False and busy["pending"] == 2

    transfer_env.state["start_ok"] = True
    ok = h._auto_convert_pending({})
    assert ok == {"success": True, "pending": 2, "converted": 0}
    assert transfer_env.tasks[-1][0] == "auto_convert"

    transfer_env.converter.results = [{"success": True}, {"success": False}]
    h._do_auto_convert(str(transfer_env.ws), ["p1.pdf", "p2.pdf"])
    call = transfer_env.converter.batch_calls[-1]
    assert call[2]["raw_path"] == str(transfer_env.ws / RAW_FOLDER)
    ev = next(e["result"] for e in transfer_env.sent if e.get("result", {}).get("type") == "auto_convert_complete")
    assert ev["data"] == {"total": 2, "converted": 1, "failed": 1}

    transfer_env.converter.error = RuntimeError("auto fail")
    h._do_auto_convert(str(transfer_env.ws), ["p1.pdf"])
    assert any(e.get("result", {}).get("type") == "auto_convert_error" for e in transfer_env.sent)


def test_retry_convert_and_dismiss_failure(transfer_env) -> None:
    h = transfer_env.handler
    assert h._retry_convert_file({})["success"] is False
    assert h._dismiss_convert_failure({"file": "   "})["success"] is False
    dismissed = h._dismiss_convert_failure({"file": "Raw/x.pdf"})
    assert dismissed["success"] is True and transfer_env.cleared == ["Raw/x.pdf"]

    ok = h._retry_convert_file({"path": "Raw/retry.pdf"})
    assert ok["success"] is True
    name, _fn, args, _kw = transfer_env.tasks[-1]
    assert name == "convert_retry_retry"
    assert args == ("Raw/retry.pdf", str(transfer_env.ws))

    h._do_retry_convert("Raw/not_here.pdf", str(transfer_env.ws))
    assert transfer_env.converter.batch_calls == []
    assert transfer_env.recorded[-1][0]["error"] == "文件不存在"

    raw_file = transfer_env.ws / RAW_FOLDER / "here.pdf"
    raw_file.parent.mkdir(parents=True, exist_ok=True)
    raw_file.write_bytes(b"pdf")
    transfer_env.converter.results = [{"success": True, "source": str(raw_file)}]
    h._do_retry_convert("Raw/here.pdf", str(transfer_env.ws))
    last_call = transfer_env.converter.batch_calls[-1]
    assert last_call[0] == [str(raw_file)]
    assert last_call[2]["raw_path"] == str(transfer_env.ws / RAW_FOLDER)

    h._do_retry_convert(str(raw_file), str(transfer_env.ws))
    assert transfer_env.converter.batch_calls[-1][0] == [str(raw_file)]


def test_web_download_start_and_batch_events(transfer_env) -> None:
    h = transfer_env.handler
    assert h._start_web_download({"urls": []})["success"] is False
    transfer_env.state["start_ok"] = False
    assert h._start_web_download({"urls": ["https://example.com"]})["success"] is False
    transfer_env.state["start_ok"] = True
    ok = h._start_web_download({"urls": ["https://example.com"], "ai_assist": True, "include_images": False})
    assert ok["success"] is True

    h._do_web_download(["u1", "u2"], str(transfer_env.ws), True, False)
    assert transfer_env.downloader.ai_assist is True
    assert transfer_env.downloader.include_images is False
    complete = next(
        e["result"] for e in transfer_env.sent if e.get("result", {}).get("type") == "web_download_complete"
    )
    assert complete["success_count"] == 1 and complete["total"] == 2

    def boom(urls, save_path):
        raise RuntimeError("net down")

    transfer_env.downloader.download_batch = boom
    h._do_web_download(["u1"], str(transfer_env.ws), False, True)
    assert any(e.get("result", {}).get("type") == "web_download_error" for e in transfer_env.sent)


def test_watched_folder_routes_with_mocked_watcher_store(
    transfer_env, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = transfer_env.handler
    store = {"folders": []}

    monkeypatch.setattr("modules.folder_watcher.load_watched_folders", lambda ws: list(store["folders"]))
    monkeypatch.setattr(
        "modules.folder_watcher.add_watched_folder",
        lambda ws, path, recursive: (
            store["folders"].append({"path": path, "recursive": recursive}) or {"success": True}
        ),
    )
    monkeypatch.setattr(
        "modules.folder_watcher.remove_watched_folder",
        lambda ws, path: store["folders"].clear() or {"success": True},
    )
    watch_dir = tmp_path / "watch"
    watch_dir.mkdir()

    listed0 = h._list_watched_folders({})
    assert listed0 == {"success": True, "folders": []}
    added = h._add_watched_folder({"path": str(watch_dir), "recursive": False})
    assert added["success"] is True and transfer_env.restarts == [True]
    assert store["folders"][0]["recursive"] is False

    monkeypatch.setattr(
        "modules.folder_watcher.collect_ingestible_files",
        lambda p, r: [str(watch_dir / "b.pdf"), str(watch_dir / "a.pdf"), str(watch_dir / "b.pdf")],
    )
    scanned = h._scan_watched_folder({})
    assert scanned["success"] is True and scanned["scanned"] == 2
    assert transfer_env.tasks[-1][2] == ([str(watch_dir / "a.pdf"), str(watch_dir / "b.pdf")],)

    transfer_env.state["start_ok"] = False
    busy = h._scan_watched_folder({"path": str(watch_dir)})
    assert busy["success"] is False

    transfer_env.state["start_ok"] = True
    monkeypatch.setattr("modules.folder_watcher.collect_ingestible_files", lambda p, r: [])
    assert h._scan_watched_folder({})["scanned"] == 0

    removed = h._remove_watched_folder({"path": str(watch_dir)})
    assert removed["success"] is True and transfer_env.restarts == [True, True]
