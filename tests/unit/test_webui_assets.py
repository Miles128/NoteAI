from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEBUI = ROOT / "webui"
GENERATED_ASSETS = frozenset(
    {
        "dist/main.js",
        "highlight.min.js",
        "js/storage.bundle.js",
        "js/error-handler.bundle.js",
        "lib/tiptap-bundle.js",
    }
)


def _missing_local_refs(root: Path, html: str, allowed_missing: frozenset[str] = frozenset()) -> list[str]:
    refs = re.findall(r"""(?:src|href)=["']([^"']+)["']""", html)
    missing = []
    for ref in refs:
        if ref.startswith(("http://", "https://", "mailto:", "data:", "#", "//")):
            continue
        rel = ref.split("?", 1)[0]
        if not (root / rel).is_file() and rel not in allowed_missing:
            missing.append(ref)
    return missing


def _registered_methods() -> set[str]:
    registered: set[str] = set()
    for path in (ROOT / "python" / "sidecar").rglob("*.py"):
        registered.update(re.findall(r"""router\.register\(\s*['"](\w+)['"]""", path.read_text(encoding="utf-8")))
    return registered


def _tauri_allowed_methods() -> set[str]:
    rpc_rs = (ROOT / "src-tauri" / "src" / "rpc.rs").read_text(encoding="utf-8")
    allowed_block = rpc_rs.split("static ALLOWED_PYTHON_METHODS", 1)[1].split("];", 1)[0]
    return set(re.findall(r'"([a-zA-Z0-9_]+)"', allowed_block))


def test_index_referenced_local_assets_exist() -> None:
    html = (WEBUI / "index.html").read_text(encoding="utf-8")
    assert _missing_local_refs(WEBUI, html, GENERATED_ASSETS) == []


def test_rpc_contract_is_consistent_across_frontend_python_and_tauri() -> None:
    api_ts = (WEBUI / "js" / "api.ts").read_text(encoding="utf-8")
    declared = set(re.findall(r"""method:\s*['"]([^'"]+)['"]""", api_ts))
    registered = _registered_methods()

    required = {"get_jobs", "get_link_stats", "run_kb_lint"}
    assert required <= declared
    assert declared <= registered
    assert _tauri_allowed_methods() == registered


def test_build_artifacts_are_gitignored_and_untracked() -> None:
    generated = [
        "webui/dist/main.js",
        "webui/highlight.min.js",
        "webui/js/storage.bundle.js",
        "webui/js/error-handler.bundle.js",
        "webui/lib/tiptap-bundle.js",
        "webui/app/index.html",
        "webui/app/dist/main.js",
    ]
    ignored = subprocess.run(
        ["git", "check-ignore", *generated],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert set(ignored.stdout.split()) == set(generated)

    tracked = subprocess.run(
        ["git", "ls-files", *generated],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert tracked.stdout.strip() == ""

    # `node_modules/` 是目录模式：目录尚未存在（如未跑 npm ci 的 python-test job）时
    # 探测子路径而非裸目录名，确保与文件系统是否已安装依赖无关。
    probe = subprocess.run(
        ["git", "check-ignore", "node_modules/.ci-ignore-probe"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0 and probe.stdout.strip()
    node_tracked = subprocess.run(
        ["git", "ls-files", "node_modules"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert node_tracked.stdout.strip() == ""

    gitignore_text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "!webui/" not in gitignore_text


def test_staged_frontend_is_self_contained() -> None:
    staged_root = WEBUI / "app"
    staged_index = staged_root / "index.html"
    if not staged_index.is_file():
        pytest.skip("staged frontend not built in this environment: webui/app/")

    assert _missing_local_refs(staged_root, staged_index.read_text(encoding="utf-8")) == []
    sources = [
        p.relative_to(staged_root).as_posix()
        for p in staged_root.rglob("*")
        if p.suffix == ".ts" or p.name in {"main.mjs", "package.json"}
    ]
    assert sources == []


def test_removed_rpcs_stay_unwired() -> None:
    removed = {
        "rag_chat_with_actions",
        "backfill_semantic_bidirectional",
        "purge_weak_links",
        "get_activity_log",
    }
    api_ts = (WEBUI / "js" / "api.ts").read_text(encoding="utf-8")
    declared = set(re.findall(r"""method:\s*['"]([^'"]+)['"]""", api_ts))
    assert declared.isdisjoint(removed)
    assert _tauri_allowed_methods().isdisjoint(removed)
    assert _registered_methods().isdisjoint(removed)


def test_web_search_setting_switch_is_opt_in_and_privacy_labeled() -> None:
    import json

    html = (WEBUI / "index.html").read_text(encoding="utf-8")
    input_tags = re.findall(r"<input\b[^>]*id=[\"']settings-rag-web-search-enabled[\"'][^>]*>", html)
    assert len(input_tags) == 1
    assert "checked" not in input_tags[0]

    rag_ts = (WEBUI / "js" / "settings-components" / "rag.ts").read_text(encoding="utf-8")
    assert "uiConfig.rag_web_search_enabled === true" in rag_ts
    assert "uiConfig.rag_web_search_enabled !== false" not in rag_ts

    zh = json.loads((WEBUI / "locales" / "zh-CN.json").read_text(encoding="utf-8"))["settings"]
    en = json.loads((WEBUI / "locales" / "en.json").read_text(encoding="utf-8"))["settings"]
    assert zh["ragWebSearchLabel"] == "联网 AI 搜索"
    assert en["ragWebSearchLabel"] == "Web AI search"
    assert "默认关闭" in zh["ragWebSearchDesc"] and "发送" in zh["ragWebSearchDesc"]
    assert "Off by default" in en["ragWebSearchDesc"] and "sent" in en["ragWebSearchDesc"]


def test_history_restore_populates_prompt_context_buffer() -> None:
    ts = (WEBUI / "js" / "assistant.ts").read_text(encoding="utf-8")
    start = ts.index("function renderHistoryMessages(")
    tail = ts[start + 1 :]
    end = tail.find("\n    function ")
    fn_body = ts[start : start + 1 + end]
    assert "_chatHistory = [];" in fn_body
    assert "_chatHistory = addedHistory;" in fn_body
    assert "addedHistory.concat(_chatHistory)" in fn_body


def test_design_doc_matches_css_tokens() -> None:
    css = (WEBUI / "css" / "variables.css").read_text(encoding="utf-8")
    doc = (ROOT / "docs" / "DESIGN.md").read_text(encoding="utf-8")

    def raw_block(selector: str) -> dict[str, str]:
        start = css.index(selector + " {")
        body = css[start : css.index("}", start)]
        out = {}
        for m in re.finditer(r"--([a-zA-Z0-9-]+)\s*:\s*([^;]+);", body):
            out[m.group(1)] = m.group(2).strip()
        return out

    root = raw_block(":root")

    def block_values(selector: str) -> dict[str, str]:
        return {**root, **raw_block(selector)}

    dark = block_values('[data-theme="dark"]')
    light = block_values('[data-theme="light"]')
    paper = block_values('[data-theme="paper"]')
    for val in (dark["bg"], dark["primary"], light["bg"], light["primary"], paper["bg"], paper["primary"]):
        assert val in doc

    for var in ("card-radius", "btn-radius", "input-radius"):
        assert f"`{var}`" in doc or f"--{var}" in doc
        assert dark[var] in doc and light[var] == dark[var] and paper[var] == dark[var]

    for accent in ("blue", "rust", "teal", "plum", "olive", "rose"):
        values = block_values(f'[data-accent="{accent}"]')
        assert values["primary"] in doc
