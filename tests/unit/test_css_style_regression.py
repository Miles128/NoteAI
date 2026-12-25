"""Computed-style regression gate for webui CSS refactors (I4 CSS 归位).

主视图（首页/笔记/设置/语义工作台/书库/图谱/Inbox + 模态框/CSS 媒体查询断点）的
计算样式快照必须与基线一致；基线由 `node scripts/css-style-snapshot.mjs --out ...`
生成，仅在明确需要的 CSS 归位批次后用 `--update` 刷新。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "css-style-snapshot.mjs"
BASELINES = (
    ("1440x900", ROOT / "tests" / "fixtures" / "css_style_baseline.json.gz", ("--width", "1440", "--height", "900")),
    (
        "600x900",
        ROOT / "tests" / "fixtures" / "css_style_baseline_600x900.json.gz",
        ("--width", "600", "--height", "900"),
    ),
)

CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
)


def _has_chrome() -> bool:
    env = __import__("os").environ.get("CHROME_BIN")
    if env and Path(env).exists():
        return True
    return any(Path(p).exists() for p in CHROME_CANDIDATES)


@pytest.mark.parametrize("label,baseline,viewport_args", BASELINES, ids=[b[0] for b in BASELINES])
def test_css_snapshot_regression_matches_baseline(
    label: str, baseline: Path, viewport_args: tuple[str, str, str, str]
) -> None:
    if not shutil.which("node"):
        pytest.skip("node not available")
    if not _has_chrome():
        pytest.skip("Chrome/Chromium not available for computed-style snapshot")
    if sys.platform != "darwin":
        pytest.skip("CSS computed-style baseline is captured on macOS Chrome (system font metrics differ per OS)")
    assert SCRIPT.is_file() and baseline.is_file()
    proc = subprocess.run(
        ["node", str(SCRIPT), *viewport_args, "--baseline", str(baseline)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert proc.returncode == 0, f"CSS computed-style regression ({label}):\n{proc.stdout}\n{proc.stderr}"
    assert "computed styles match baseline" in proc.stdout
