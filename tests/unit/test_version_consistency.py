from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_all_manifest_versions_are_aligned() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    cargo = tomllib.loads((ROOT / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8"))
    tauri_conf = json.loads((ROOT / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))

    versions = {
        pyproject["project"]["version"],
        pkg["version"],
        lock["version"],
        lock["packages"][""]["version"],
        cargo["package"]["version"],
        tauri_conf["version"],
    }
    assert versions == {"1.1.0"}

    uv_lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    m = re.search(r'name = "noteai"\nversion = "([^"]+)"', uv_lock)
    assert m and m.group(1) == "1.1.0"

    assert pyproject["project"]["license"]["text"] == pkg["license"] == lock["packages"][""]["license"] == "MIT"
    assert pkg["private"] is True
    assert "main" not in pkg


def test_frontend_version_labels_use_tauri_get_version_with_fallback() -> None:
    html = (ROOT / "webui" / "index.html").read_text(encoding="utf-8")
    assert "v1.0.0" not in html
    assert html.count("data-app-version") == 2
    assert html.count(">v1.1.0</div>") >= 2

    caps = json.loads((ROOT / "src-tauri" / "capabilities" / "default.json").read_text(encoding="utf-8"))
    assert "core:app:allow-version" in caps["permissions"]

    app_ts = (ROOT / "webui" / "js" / "app.ts").read_text(encoding="utf-8")
    assert "getVersion" in app_ts and "syncAppVersionLabels()" in app_ts
