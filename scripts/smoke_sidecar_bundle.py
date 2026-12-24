#!/usr/bin/env python3
"""Isolated smoke test for a staged/bundled sidecar runtime (stdlib only).

Verifies, from an unrelated cwd and a fresh temporary HOME (never touching the
developer's real workspace or settings):
1. No editable .pth finders and all project/dependency imports resolve inside runtime.
2. Bundled config.json target lives in the user app-data dir, not inside the bundle.
3. Full sidecar process answers an RPC over stdio JSON-RPC and exits cleanly on stdin EOF.
"""

from __future__ import annotations

import argparse
import json
import os
import selectors
import subprocess
import tempfile
from pathlib import Path

IMPORT_CHECK_CODE = r"""
import json
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import config
import sidecar.server
import modules.file_converter
import utils.llm_utils
import prompts
import openai
import yaml
import pydantic
import jieba
import zvec
import onnxruntime
import pdfplumber
import pdfminer
from modules.pdf_markdown import ScannedPdfError, pdf_to_markdown

jieba_tokens = jieba.lcut("知识库混合检索测试")
assert isinstance(jieba_tokens, list) and jieba_tokens and "".join(jieba_tokens) == "知识库混合检索测试"
cmap_dir = Path(pdfminer.__file__).resolve().parent / "cmap"
cmap_count = len(list(cmap_dir.glob("*.gz"))) if cmap_dir.is_dir() else 0
assert cmap_count >= 100, f"pdfminer cmap resources missing: {cmap_count}"

root = Path(sys.argv[1]).resolve()
paths = {
    name: str(Path(mod.__file__).resolve())
    for name, mod in [
        ("config", config),
        ("sidecar", sidecar.server),
        ("modules", modules.file_converter),
        ("utils", utils.llm_utils),
        ("prompts", prompts),
        ("openai", openai),
        ("pdfplumber", pdfplumber),
    ]
}
outside = {k: p for k, p in paths.items() if not Path(p).is_relative_to(root)}
cfg_target = config.constants.PROJECT_CONFIG_PATH
print("SMOKE_JSON=" + json.dumps({"paths": paths, "outside": outside, "cfg_target": cfg_target, "cmap_count": cmap_count}))
assert not outside, f"modules resolved outside bundle: {outside}"
assert str(cfg_target).startswith(sys.argv[2]), f"PROJECT_CONFIG_PATH not under temp HOME: {cfg_target}"
"""


def _clean_env(runtime: Path, home: Path) -> dict[str, str]:
    env = {
        "HOME": str(home),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "NOTEAI_BUNDLED_RUNTIME": "1",
        "HF_HOME": str(home / "hf"),
        "NOTEAI_LOG_DIR": str(home / "logs"),
    }
    return env


def smoke(runtime_arg: str) -> None:
    runtime = Path(runtime_arg).resolve()
    main_py = runtime / "main.py"
    python_bin = runtime / "bin" / "python3"
    if not python_bin.exists():
        python_bin = runtime / "bin" / "python"
    if not runtime.is_dir() or not main_py.is_file() or not python_bin.is_file():
        raise SystemExit(f"Invalid sidecar runtime at {runtime} (need main.py and bin/python3)")

    editable = list(runtime.rglob("__editable__*"))
    if editable:
        raise SystemExit(f"Editable finder artifacts leaked into bundle: {editable[:5]}")

    with tempfile.TemporaryDirectory(prefix="noteai-sidecar-smoke-") as tmp:
        tmp_path = Path(tmp)
        workdir = tmp_path / "cwd-outside-bundle"
        home = tmp_path / "home"
        workdir.mkdir()
        home.mkdir()
        env = _clean_env(runtime, home)

        imp = subprocess.run(
            [str(python_bin), "-B", "-c", IMPORT_CHECK_CODE, str(runtime), str(home)],
            cwd=str(workdir),
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        if imp.returncode != 0:
            raise SystemExit(f"Bundled import check failed ({imp.returncode}):\n{imp.stderr[-3000:]}")
        line = next((ln for ln in imp.stdout.splitlines() if ln.startswith("SMOKE_JSON=")), "")
        if not line:
            raise SystemExit(f"Import check produced no result JSON:\n{imp.stdout}\n{imp.stderr[-2000:]}")

        proc = subprocess.Popen(
            [str(python_bin), "-B", str(main_py)],
            cwd=str(workdir),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        try:
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(json.dumps({"id": "smoke-ui", "method": "get_ui_config", "params": {}}) + "\n")
            proc.stdin.flush()

            selector = selectors.DefaultSelector()
            selector.register(proc.stdout, selectors.EVENT_READ)
            deadline_response = None
            try:
                import time

                deadline = time.monotonic() + 25
                while time.monotonic() < deadline:
                    events = selector.select(timeout=max(0.1, deadline - time.monotonic()))
                    if not events:
                        break
                    raw = proc.stdout.readline()
                    if not raw:
                        break
                    try:
                        msg = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if msg.get("id") == "smoke-ui":
                        deadline_response = msg
                        break
            finally:
                selector.close()

            if deadline_response is None:
                raise SystemExit(f"Sidecar RPC timed out; returncode={proc.poll()}")
            result = deadline_response.get("result")
            if not isinstance(result, dict) or "auto_topic" not in result:
                raise SystemExit(f"Unexpected RPC payload: {deadline_response}")

            proc.stdin.close()
            rc = proc.wait(timeout=20)
            if rc != 0:
                stderr_tail = proc.stderr.read()[-2000:] if proc.stderr else ""
                raise SystemExit(f"Sidecar exited with rc={rc} on stdin EOF:\n{stderr_tail}")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    print(f"SMOKE OK: {runtime}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, help="Path to sidecar-python runtime root")
    args = parser.parse_args()
    smoke(args.runtime)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
