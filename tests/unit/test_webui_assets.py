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


def test_citation_display_classifies_and_labels_sources() -> None:
    import json
    import shutil

    node_bin = shutil.which("node")
    if not node_bin or not (ROOT / "node_modules" / "esbuild").exists():
        pytest.skip("node and esbuild required to execute pure TS citation helper")

    driver = r"""
const esbuild = require('esbuild');
const out = esbuild.buildSync({
    entryPoints: ['webui/js/citation-display.ts'],
    bundle: true,
    write: false,
    format: 'cjs',
    platform: 'node',
});
const mod = { exports: {} };
new Function('module', 'exports', 'require', out.outputFiles[0].text)(mod, mod.exports, require);
const m = mod.exports;
const web = { source_type: 'web', url: 'https://example.com/a' };
const local = { source_type: 'vector', file_path: 'Notes/a.md' };
const objectCite = { source_type: 'object', object_id: 'obj-1' };
console.log(JSON.stringify({
    webKind: m.citationOriginKind(web),
    urlOnlyKind: m.citationOriginKind({ url: 'https://example.com/b' }),
    localKind: m.citationOriginKind(local),
    objectKind: m.citationOriginKind(objectCite),
    webRefClass: m.citationRefClassName(web),
    localRefClass: m.citationRefClassName(local),
    objectRefClass: m.citationRefClassName(objectCite),
    webBadgeClass: m.citationKindBadgeClass(web),
    localBadgeClass: m.citationKindBadgeClass(local),
    keys: [
        m.citationBadgeKey(web), m.citationBadgeKey(objectCite), m.citationBadgeKey(local),
        m.citationOriginLabelKey(web), m.citationOriginLabelKey(objectCite), m.citationOriginLabelKey(local),
    ],
    allowParagraph: m.shouldLinkifyCitationNode(['SPAN', 'P', 'DIV']),
    allowCode: m.shouldLinkifyCitationNode(['SPAN', 'CODE', 'PRE', 'DIV']),
    allowInlineCode: m.shouldLinkifyCitationNode(['code', 'p']),
    allowLink: m.shouldLinkifyCitationNode(['a', 'p']),
}));
"""
    proc = subprocess.run([node_bin, "-e", driver], cwd=ROOT, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip())

    assert result["webKind"] == "web"
    assert result["urlOnlyKind"] == "web"
    assert result["localKind"] == "local"
    assert result["objectKind"] == "object"
    assert "ai-citation-ref-web" in result["webRefClass"]
    assert "ai-citation-ref-local" in result["localRefClass"]
    assert "ai-citation-ref-object" in result["objectRefClass"]
    assert "ai-citation-kind-web" in result["webBadgeClass"]
    assert "ai-citation-kind-local" in result["localBadgeClass"]

    assert result["allowParagraph"] is True
    assert result["allowCode"] is False
    assert result["allowInlineCode"] is False
    assert result["allowLink"] is False

    zh_flat: set[str] = set()
    en_flat: set[str] = set()

    def _walk(d: dict, out: set[str], prefix: str = "") -> None:
        for k, v in d.items():
            full = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                _walk(v, out, full)
            else:
                out.add(full)

    _walk(json.loads((WEBUI / "locales" / "zh-CN.json").read_text(encoding="utf-8")), zh_flat)
    _walk(json.loads((WEBUI / "locales" / "en.json").read_text(encoding="utf-8")), en_flat)
    assert len(result["keys"]) == 6 and len(set(result["keys"])) == 6
    assert set(result["keys"]) <= zh_flat
    assert set(result["keys"]) <= en_flat

    assistant_ts = (WEBUI / "js" / "assistant.ts").read_text(encoding="utf-8")
    for helper in (
        "citationRefClassName",
        "citationKindBadgeClass",
        "citationOriginLabelKey",
        "citationBadgeKey",
        "shouldLinkifyCitationNode",
    ):
        assert helper in assistant_ts


def test_history_restore_populates_prompt_context_buffer() -> None:
    ts = (WEBUI / "js" / "assistant.ts").read_text(encoding="utf-8")
    start = ts.index("function renderHistoryMessages(")
    tail = ts[start + 1 :]
    end = tail.find("\n    function ")
    fn_body = ts[start : start + 1 + end]
    assert "_chatHistory = [];" in fn_body
    assert "_chatHistory = addedHistory;" in fn_body
    assert "addedHistory.concat(_chatHistory)" in fn_body


def test_deepseek_flash_frontend_defaults_and_onboarding_prefill() -> None:
    html = (WEBUI / "index.html").read_text(encoding="utf-8")
    base_inputs = re.findall(r"<input\b[^>]*id=[\"']api-base[\"'][^>]*>", html)
    model_inputs = re.findall(r"<input\b[^>]*id=[\"']model-name[\"'][^>]*>", html)
    assert len(base_inputs) == 1 and 'placeholder="https://api.deepseek.com"' in base_inputs[0]
    assert len(model_inputs) == 1 and 'placeholder="deepseek-flash"' in model_inputs[0]

    settings_ts = (WEBUI / "js" / "settings-general.ts").read_text(encoding="utf-8")
    assert "https://api.deepseek.com" in settings_ts and "'deepseek-flash'" in settings_ts
    assert "api.openai.com" not in settings_ts
    assert "'gpt-4'" not in settings_ts and "'gpt-4o'" not in settings_ts

    onb_ts = (WEBUI / "js" / "onboarding.ts").read_text(encoding="utf-8")
    read_form = onb_ts[onb_ts.index("function _readApiForm(") :]
    read_form = read_form[: read_form.index("\nasync function ")]
    assert "https://api.deepseek.com" in read_form and "'deepseek-flash'" in read_form
    assert "api.openai.com" not in read_form and "gpt-4" not in read_form

    step1 = onb_ts[onb_ts.index("function renderStep1(") :]
    step1 = step1[: step1.index("\nfunction _field(")]
    assert "defaultBaseEl.value = 'https://api.deepseek.com'" in step1
    assert "defaultModelEl.value = 'deepseek-flash'" in step1
    assert "本地加密存储" not in onb_ts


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


def test_web_search_desc_documents_native_vs_fallback_models() -> None:
    import json

    from sidecar.rag import rag_config

    zh = json.loads((WEBUI / "locales" / "zh-CN.json").read_text(encoding="utf-8"))["settings"]
    en = json.loads((WEBUI / "locales" / "en.json").read_text(encoding="utf-8"))["settings"]
    for desc in (zh["ragWebSearchDesc"], en["ragWebSearchDesc"]):
        assert "deepseek-flash" in desc
        assert "deepseek-chat" in desc
        assert "deepseek-v4-pro" in desc
        assert "Bing" in desc and "DuckDuckGo" in desc
    assert "deepseek-v4-pro" not in rag_config._DEEPSEEK_SERVER_SEARCH_MODELS
    assert "deepseek-chat" in rag_config._DEEPSEEK_SERVER_SEARCH_MODELS


def test_citation_groups_partition_without_reordering_or_renumbering() -> None:
    import json
    import shutil

    node_bin = shutil.which("node")
    if not node_bin or not (ROOT / "node_modules" / "esbuild").exists():
        pytest.skip("node and esbuild required to execute pure TS citation helper")

    driver = r"""
const esbuild = require('esbuild');
const out = esbuild.buildSync({
    entryPoints: ['webui/js/citation-display.ts'],
    bundle: true,
    write: false,
    format: 'cjs',
    platform: 'node',
});
const mod = { exports: {} };
new Function('module', 'exports', 'require', out.outputFiles[0].text)(mod, mod.exports, require);
const m = mod.exports;
const mixed = [
    { index: 1, source_type: 'vector', file_path: 'Notes/a.md' },
    { index: 5, source_type: 'web', url: 'https://w1.example.com' },
    { index: 2, source_type: 'vector', file_path: 'Notes/b.md' },
    { index: 'O1', source_type: 'object', object_id: 'o1' },
    { index: 7, source_type: 'web', url: 'https://w2.example.com' },
];
const mixedGroups = m.groupCitationsByOrigin(mixed);
const onlyLocal = m.groupCitationsByOrigin([{ index: 3, source_type: 'vector', file_path: 'Notes/c.md' }]);
const onlyWeb = m.groupCitationsByOrigin([{ index: 9, source_type: 'web', url: 'https://w3.example.com' }]);
console.log(JSON.stringify({
    kinds: mixedGroups.map(g => g.kind),
    labelKeys: mixedGroups.map(g => g.labelKey),
    localIndexes: mixedGroups[0] ? mixedGroups[0].items.map(c => c.index) : [],
    webIndexes: mixedGroups[1] ? mixedGroups[1].items.map(c => c.index) : [],
    objectIndexes: mixedGroups[2] ? mixedGroups[2].items.map(c => c.index) : [],
    showMixedHeaders: m.shouldShowCitationGroupHeaders(mixedGroups),
    showOnlyLocalHeaders: m.shouldShowCitationGroupHeaders(onlyLocal),
    onlyLocalLen: onlyLocal.length,
    onlyWebLen: onlyWeb.length,
}));
"""
    proc = subprocess.run([node_bin, "-e", driver], cwd=ROOT, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip())

    assert result["kinds"] == ["local", "web", "object"]
    assert result["localIndexes"] == [1, 2]
    assert result["webIndexes"] == [5, 7]
    assert result["objectIndexes"] == ["O1"]
    assert result["showMixedHeaders"] is True
    assert result["showOnlyLocalHeaders"] is False
    assert result["onlyLocalLen"] == 1 and result["onlyWebLen"] == 1

    zh = json.loads((WEBUI / "locales" / "zh-CN.json").read_text(encoding="utf-8"))
    en = json.loads((WEBUI / "locales" / "en.json").read_text(encoding="utf-8"))

    def _flatten(d: dict, prefix: str = "") -> set[str]:
        out: set[str] = set()
        for k, v in d.items():
            full = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                out |= _flatten(v, full)
            else:
                out.add(full)
        return out

    for key in result["labelKeys"]:
        assert key in _flatten(zh)
        assert key in _flatten(en)

    assistant_ts = (WEBUI / "js" / "assistant.ts").read_text(encoding="utf-8")
    assert "groupCitationsByOrigin" in assistant_ts
    assert "shouldShowCitationGroupHeaders" in assistant_ts
    assistant_css = (WEBUI / "css" / "assistant.css").read_text(encoding="utf-8")
    assert ".ai-citation-group-header" in assistant_css


def test_user_profile_editor_ui_and_rpc_wired() -> None:
    import json

    html = (WEBUI / "index.html").read_text(encoding="utf-8")
    areas = re.findall(r"<textarea\b[^>]*id=[\"']settings-user-profile-md[\"'][^>]*>", html)
    assert len(areas) == 1
    assert 'maxlength="4000"' in areas[0]

    rag_ts = (WEBUI / "js" / "settings-components" / "rag.ts").read_text(encoding="utf-8")
    assert "window.api.getUserProfile" in rag_ts
    assert "window.api.saveUserProfile" in rag_ts

    api_ts = (WEBUI / "js" / "api.ts").read_text(encoding="utf-8")
    assert "method: 'get_user_profile'" in api_ts and "method: 'save_user_profile'" in api_ts

    zh = json.loads((WEBUI / "locales" / "zh-CN.json").read_text(encoding="utf-8"))["settings"]
    en = json.loads((WEBUI / "locales" / "en.json").read_text(encoding="utf-8"))["settings"]
    for key in (
        "profileTitle",
        "profileHint",
        "profilePlaceholder",
        "profileSaveBtn",
        "profileClearBtn",
        "profileSaved",
        "profileCleared",
    ):
        assert zh.get(key) and en.get(key)


def test_cooldown_retry_now_button_and_force_retry_param_wired() -> None:
    import json

    assistant_ts = (WEBUI / "js" / "assistant.ts").read_text(encoding="utf-8")
    assert "ai-cooldown-retry-btn" in assistant_ts
    assert "forceRetry" in assistant_ts
    assert "cooldown" in assistant_ts

    api_ts = (WEBUI / "js" / "api.ts").read_text(encoding="utf-8")
    rag_chat_line = next(ln for ln in api_ts.splitlines() if "method: 'rag_chat'" in ln)
    assert "force_retry" in rag_chat_line

    zh = json.loads((WEBUI / "locales" / "zh-CN.json").read_text(encoding="utf-8"))["assistant"]
    en = json.loads((WEBUI / "locales" / "en.json").read_text(encoding="utf-8"))["assistant"]
    assert zh.get("retryNow") and en.get("retryNow")


def test_api_settings_decoupled_test_clear_and_env_hint_ui() -> None:
    import json

    html = (WEBUI / "index.html").read_text(encoding="utf-8")
    assert 'id="api-key-source-hint"' in html
    assert 'onclick="testApiConfigConnection()"' in html
    assert 'onclick="clearApiKey()"' in html

    ts = (WEBUI / "js" / "settings-general.ts").read_text(encoding="utf-8")
    assert "window.api.testApiConfig" in ts
    assert "clear_api_key: true" in ts
    assert "api_key_source === 'env'" in ts
    assert "function testApiConfigConnection" in ts and "function clearApiKey" in ts

    zh = json.loads((WEBUI / "locales" / "zh-CN.json").read_text(encoding="utf-8"))["settings"]
    en = json.loads((WEBUI / "locales" / "en.json").read_text(encoding="utf-8"))["settings"]
    for key in (
        "savingConfig",
        "testConnectionBtn",
        "clearApiKeyBtn",
        "clearApiKeyConfirm",
        "apiKeyCleared",
        "apiKeyFromEnv",
        "saveNoTestHint",
    ):
        assert zh.get(key) and en.get(key)


def test_assistant_save_as_note_button_and_payload_wired() -> None:
    import json

    assistant_ts = (WEBUI / "js" / "assistant.ts").read_text(encoding="utf-8")
    assert "ai-msg-save-note-btn" in assistant_ts
    assert "archive_qa: true" in assistant_ts
    assert "qa_citations" in assistant_ts

    api_ts = (WEBUI / "js" / "api.ts").read_text(encoding="utf-8")
    draft_line = next(ln for ln in api_ts.splitlines() if "method: 'create_note_from_draft'" in ln)
    assert "archive_qa" in draft_line and "qa_citations" in draft_line

    zh = json.loads((WEBUI / "locales" / "zh-CN.json").read_text(encoding="utf-8"))["assistant"]
    en = json.loads((WEBUI / "locales" / "en.json").read_text(encoding="utf-8"))["assistant"]
    for key in ("saveAsNote", "noteSaved", "saveNoteFailed", "qaArchiveDefaultTitle"):
        assert zh.get(key) and en.get(key)


def test_books_regenerate_and_outline_editor_ui_wired() -> None:
    import json

    html = (WEBUI / "index.html").read_text(encoding="utf-8")
    assert 'id="book-edit-outline-btn"' in html
    assert 'id="book-regen-chapter-btn"' in html
    assert 'id="books-outline-overlay"' in html
    assert 'id="books-outline-editor-list"' in html
    assert 'id="books-outline-save-btn"' in html

    books_ts = (WEBUI / "js" / "books.ts").read_text(encoding="utf-8")
    for marker in (
        "function regenerateChapter(",
        "function openOutlineEditor(",
        "function saveOutlineEditor(",
        "window.api.bookGenerateChapter(",
        "window.api.bookOutlineSave(",
        "books-review-rewrite-btn",
        "book-toc-regen-btn",
        "entry.status === 'failed'",
    ):
        assert marker in books_ts, marker

    zh = json.loads((WEBUI / "locales" / "zh-CN.json").read_text(encoding="utf-8"))["books"]
    en = json.loads((WEBUI / "locales" / "en.json").read_text(encoding="utf-8"))["books"]
    for key in (
        "editOutline",
        "regenerateChapterBtn",
        "regenChapter",
        "failedBadge",
        "rewriteThisChapter",
        "confirmRegenChapter",
        "addChapter",
        "saveOutline",
        "regenOutlineAi",
        "confirmRegenOutline",
        "outlineSaved",
        "outlineSaveFailed",
        "emptyTitleError",
    ):
        assert zh.get(key) and en.get(key)


def test_semantic_graph_k2_split_module_contract() -> None:
    js_dir = WEBUI / "js"
    coordinator = (js_dir / "semantic-graph.ts").read_text(encoding="utf-8")
    renderer = (js_dir / "semantic-graph-renderer.ts").read_text(encoding="utf-8")
    interactions = (js_dir / "semantic-graph-interactions.ts").read_text(encoding="utf-8")
    toolbar = (js_dir / "semantic-graph-toolbar.ts").read_text(encoding="utf-8")

    assert len(coordinator.splitlines()) < 300
    assert "window.SemanticGraphModule = {" in coordinator
    assert "export function _render(" in renderer
    assert "export const _sg:" in renderer
    assert "export function togglePathMode(" in interactions
    assert "export function exportSvg(" in toolbar
    assert "semantic-graph-layout" in renderer
