"""Static smoke checks for the webui shell without a browser."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEBUI = Path(__file__).resolve().parents[2] / "webui"
GENERATED_ASSETS = frozenset(
    {
        "dist/main.js",
        "highlight.min.js",
        "js/storage.bundle.js",
        "lib/tiptap-bundle.js",
    }
)
REQUIRED_ASSETS = (
    "css/variables.css",
    "css/layout.css",
    "js/main.mjs",
    "js/api.ts",
    "js/preview.ts",
    "js/tiptap-editor.ts",
    "lib/tiptap-bundle.js",
    "d3.min.js",
    "marked.min.js",
)
REQUIRED_IDS = {
    "sidebar",
    "right-area",
    "content-panel",
    "preview-panel",
    "tiptap-editor",
    "tiptap-editor-container",
    "graph-panel",
    "ai-panel",
}


def test_shell_assets_exist() -> None:
    missing = []
    for rel in REQUIRED_ASSETS:
        path = WEBUI / rel
        if rel in GENERATED_ASSETS and not path.is_file():
            pytest.skip(f"generated asset not built in this environment: {rel}")
        if not path.is_file():
            missing.append(rel)
    assert missing == []


def test_core_panels_have_expected_layout() -> None:
    html = (WEBUI / "index.html").read_text(encoding="utf-8")
    found = set(re.findall(r'\bid="([^"]+)"', html))
    assert found >= REQUIRED_IDS
    assert re.search(r'</div>\s*<div class="preview-panel" id="preview-panel"', html)
