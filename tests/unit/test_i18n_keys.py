from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEBUI = ROOT / "webui"


def _flatten(data: dict, prefix: str = "") -> set[str]:
    keys: set[str] = set()
    for k, v in data.items():
        full = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            keys |= _flatten(v, full)
        else:
            keys.add(full)
    return keys


def _load_locales() -> tuple[set[str], set[str]]:
    zh = json.loads((WEBUI / "locales" / "zh-CN.json").read_text(encoding="utf-8"))
    en = json.loads((WEBUI / "locales" / "en.json").read_text(encoding="utf-8"))
    return _flatten(zh), _flatten(en)


def test_zh_and_en_locale_keys_match() -> None:
    zh_keys, en_keys = _load_locales()
    assert zh_keys == en_keys


def test_literal_i18n_keys_exist_in_both_locales() -> None:
    zh_keys, en_keys = _load_locales()

    html = (WEBUI / "index.html").read_text(encoding="utf-8")
    html_keys = set(
        re.findall(
            r"""data-i18n(?:-placeholder|-title|-aria|-html)?=["']([^"']+)["']""",
            html,
        )
    )

    ts_keys: set[str] = set()
    js_sources: list[str] = []
    for path in sorted((WEBUI / "js").glob("*.ts")):
        text = path.read_text(encoding="utf-8")
        js_sources.append(text)
        for match in re.finditer(r"""(?:window\.t|(?<![\w.])t|_tr)\(\s*['"]([A-Za-z0-9_.]+)['"]""", text):
            key = match.group(1)
            if key.endswith("."):
                continue
            ts_keys.add(key)

    assert ".auto." not in "\n".join(js_sources)
    missing_zh = sorted(k for k in html_keys | ts_keys if k not in zh_keys)
    missing_en = sorted(k for k in html_keys | ts_keys if k not in en_keys)
    assert missing_zh == []
    assert missing_en == []


def test_all_degrade_channels_have_frontend_labels() -> None:
    from sidecar.rag.degrade_stats import CHANNELS

    ts = (WEBUI / "js" / "assistant.ts").read_text(encoding="utf-8")
    block = ts.split("var channelNames: Record<string, string> = {", 1)[1].split("};", 1)[0]
    mapped = set(re.findall(r"(\w+):\s*", block))
    assert set(CHANNELS) <= mapped
