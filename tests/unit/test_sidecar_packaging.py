from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_tauri_resource_map_and_before_commands_bundle_sidecar_runtime() -> None:
    conf = json.loads((ROOT / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    resources = conf["bundle"]["resources"]
    assert isinstance(resources, dict)
    assert resources == {"resources/sidecar-python": "sidecar-python"}

    for key in ("beforeDevCommand", "beforeBuildCommand"):
        cmd = conf["build"][key]
        assert "scripts/bundle_sidecar_python.sh" in cmd


def test_bundle_script_fails_closed_and_strips_editable_and_local_config() -> None:
    script_path = ROOT / "scripts" / "bundle_sidecar_python.sh"
    text = script_path.read_text(encoding="utf-8")
    assert subprocess.run(["bash", "-n", str(script_path)], check=False).returncode == 0
    assert "exit 0" not in text
    assert "__editable__*" in text
    assert 'rm -f "$DEST/config/config.json"' in text
    assert "smoke_sidecar_bundle.py" in text


def test_main_py_path_bootstrap_supports_flat_bundle_and_repo_layout(tmp_path: Path) -> None:
    main_source = (ROOT / "python" / "main.py").read_text(encoding="utf-8")

    flat = tmp_path / "flat-runtime"
    (flat / "sidecar").mkdir(parents=True)
    (flat / "config").mkdir()
    (flat / "main.py").write_text(main_source, encoding="utf-8")

    probe = (
        "import sys, types, runpy, json\n"
        "m = types.ModuleType('sidecar.server')\n"
        "m.main = lambda: None\n"
        "pkg = types.ModuleType('sidecar')\n"
        "pkg.__path__ = []\n"
        "sys.modules['sidecar'] = pkg\n"
        "sys.modules['sidecar.server'] = m\n"
        f"runpy.run_path({str(flat / 'main.py')!r}, run_name='__main__')\n"
        "print('PATHS=' + json.dumps(sys.path[:4]))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr
    paths_line = next(ln for ln in proc.stdout.splitlines() if ln.startswith("PATHS="))
    paths = json.loads(paths_line.removeprefix("PATHS="))
    assert paths[0] == str(flat)


def test_dmg_script_is_headless_and_tauri_targets_app_bundle() -> None:
    conf = json.loads((ROOT / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    assert conf["bundle"]["targets"] == ["app"]
    mac = conf["bundle"]["macOS"]
    assert mac["signingIdentity"] == "-"
    assert mac["hardenedRuntime"] is False

    script_path = ROOT / "scripts" / "build_macos_dmg.sh"
    script = script_path.read_text(encoding="utf-8")
    assert subprocess.run(["bash", "-n", str(script_path)], check=False).returncode == 0
    assert "hdiutil create" in script
    assert "hdiutil verify" in script
    assert "osascript" not in script

    release_yml = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "scripts/build_macos_dmg.sh" in release_yml
    assert "smoke_sidecar_bundle.py" in release_yml


def test_coverage_gate_enforced_in_ci_but_not_partial_runs() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    report = pyproject["tool"]["coverage"]["report"]
    assert report["fail_under"] >= 50

    pytest_cfg = pyproject["tool"]["pytest"]["ini_options"]
    assert "--cov" not in pytest_cfg.get("addopts", "")

    dev_deps = pyproject["project"]["optional-dependencies"]["dev"]
    assert any(dep.startswith("pytest-cov") for dep in dev_deps)

    ci_yml = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "--cov --cov-report=term" in ci_yml


def test_build_rs_ensures_resource_root_for_non_bundled_cargo_checks() -> None:
    build_rs = (ROOT / "src-tauri" / "build.rs").read_text(encoding="utf-8")
    assert "create_dir_all" in build_rs and "sidecar-python" in build_rs
    assert build_rs.index("create_dir_all") < build_rs.index("tauri_build::build()")


def test_identifier_has_no_app_suffix_conflict() -> None:
    conf = json.loads((ROOT / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    assert conf["identifier"] == "app.noteai.desktop"
    assert not conf["identifier"].endswith(".app")


def test_bundle_prune_block_strips_safe_targets_and_preserves_runtime(tmp_path: Path) -> None:
    script = (ROOT / "scripts" / "bundle_sidecar_python.sh").read_text(encoding="utf-8")
    start_marker = "python3 - \"$DEST\" <<'PYPRUNE'\n"
    start = script.index(start_marker) + len(start_marker)
    end = script.index("\nPYPRUNE\n", start)
    block = script[start:end]

    dest = tmp_path / "runtime"
    sp = dest / "lib" / "python3.12" / "site-packages"
    py_lib = dest / "lib" / "python3.12"

    def touch(rel: str, content: str = "x") -> Path:
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return p

    # Existing stdlib & build-only pruning
    touch("lib/python3.12/test/test_x.py")
    touch("lib/python3.12/tkinter/__init__.py")
    touch("include/Python.h")
    bin_py = touch("bin/python3.12", "binary")
    touch("bin/uv")

    # New slimming targets
    touch("lib/python3.12/site-packages/numpy/_core/tests/data.bin")
    touch("lib/python3.12/site-packages/regex/tests/t.py")
    touch("lib/python3.12/site-packages/somepkg/stubs.pyi")
    touch("lib/python3.12/site-packages/fb62009ad6f7d3457273__mypyc.cpython-312-darwin.so")
    touch("lib/python3.12/site-packages/mypy/__init__.py")
    touch(
        "lib/python3.12/site-packages/mypy-2.1.0.dist-info/RECORD",
        "mypy/__init__.py,,\nfb62009ad6f7d3457273__mypyc.cpython-312-darwin.so,,\nmypy-2.1.0.dist-info/METADATA,,\n",
    )
    touch("lib/python3.12/site-packages/81d243bd2c585b0f4821__mypyc.cpython-312-darwin.so")
    touch("lib/python3.12/site-packages/charset_normalizer/__init__.py")
    touch("lib/python3.12/site-packages/4ef79d6367bb14396397__mypyc.cpython-312-darwin.so")
    touch("lib/python3.12/site-packages/chardet/__init__.py")
    touch(
        "lib/python3.12/site-packages/charset_normalizer-3.4.7.dist-info/RECORD",
        "charset_normalizer/__init__.py,,\n81d243bd2c585b0f4821__mypyc.cpython-312-darwin.so,,\n",
    )
    touch(
        "lib/python3.12/site-packages/chardet-7.4.3.dist-info/RECORD",
        "chardet/__init__.py,,\n4ef79d6367bb14396397__mypyc.cpython-312-darwin.so,,\n",
    )
    touch("lib/python3.12/site-packages/ast_serialize/__init__.py")
    touch("lib/python3.12/site-packages/ast_serialize-0.5.0.dist-info/METADATA")
    touch("lib/python3.12/site-packages/jieba/lac_small/model_baseline/word_emb")
    touch("lib/python3.12/site-packages/py.py", "import _pytest")
    touch("lib/python3.12/site-packages/pkg/__pycache__/mod.cpython-312.pyc")

    # Must-preserve items
    touch("lib/python3.12/site-packages/numpy/testing/utils.py")
    touch("lib/python3.12/site-packages/numpy/_core/mod.py")
    touch("lib/python3.12/site-packages/somepkg/impl.py")
    touch("lib/python3.12/site-packages/somepkg/py.typed")
    touch("lib/python3.12/site-packages/somepkg-1.0.dist-info/RECORD")
    touch("lib/python3.12/site-packages/somepkg-1.0.dist-info/METADATA")
    touch("lib/python3.12/site-packages/somepkg-1.0.dist-info/tests_info.py")
    touch("lib/python3.12/site-packages/jieba/dict.txt")
    touch("lib/python3.12/site-packages/jieba/__init__.py")
    touch("lib/python3.12/site-packages/pdfminer/cmap/UniJIS-UCS2-H.gz")

    proc = subprocess.run(
        [sys.executable, "-", str(dest)],
        input=block,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

    assert bin_py.exists()
    assert not (dest / "bin" / "uv").exists()
    assert not (dest / "include").exists()
    assert not (py_lib / "test").exists()

    for removed in (
        "lib/python3.12/site-packages/numpy/_core/tests",
        "lib/python3.12/site-packages/regex/tests",
        "lib/python3.12/site-packages/somepkg/stubs.pyi",
        "lib/python3.12/site-packages/fb62009ad6f7d3457273__mypyc.cpython-312-darwin.so",
        "lib/python3.12/site-packages/ast_serialize",
        "lib/python3.12/site-packages/ast_serialize-0.5.0.dist-info",
        "lib/python3.12/site-packages/jieba/lac_small",
        "lib/python3.12/site-packages/py.py",
        "lib/python3.12/site-packages/pkg/__pycache__",
        "lib/python3.12/site-packages/mypy",
        "lib/python3.12/site-packages/mypy-2.1.0.dist-info",
    ):
        assert not (dest / removed).exists(), f"expected pruned: {removed}"

    for kept in (
        "lib/python3.12/site-packages/numpy/testing/utils.py",
        "lib/python3.12/site-packages/numpy/_core/mod.py",
        "lib/python3.12/site-packages/somepkg/impl.py",
        "lib/python3.12/site-packages/somepkg/py.typed",
        "lib/python3.12/site-packages/somepkg-1.0.dist-info/RECORD",
        "lib/python3.12/site-packages/somepkg-1.0.dist-info/METADATA",
        "lib/python3.12/site-packages/somepkg-1.0.dist-info/tests_info.py",
        "lib/python3.12/site-packages/jieba/dict.txt",
        "lib/python3.12/site-packages/jieba/__init__.py",
        "lib/python3.12/site-packages/pdfminer/cmap/UniJIS-UCS2-H.gz",
        "lib/python3.12/site-packages/81d243bd2c585b0f4821__mypyc.cpython-312-darwin.so",
        "lib/python3.12/site-packages/4ef79d6367bb14396397__mypyc.cpython-312-darwin.so",
        "lib/python3.12/site-packages/charset_normalizer/__init__.py",
        "lib/python3.12/site-packages/chardet/__init__.py",
    ):
        assert (dest / kept).exists(), f"expected preserved: {kept}"


def test_smoke_does_not_write_bytecode_and_bundle_cleans_after_smoke() -> None:
    from scripts import smoke_sidecar_bundle as smb

    env = smb._clean_env(Path("/tmp/rt"), Path("/tmp/home"))
    assert env.get("PYTHONDONTWRITEBYTECODE") == "1"
    assert '"-B"' in (ROOT / "scripts" / "smoke_sidecar_bundle.py").read_text(encoding="utf-8")
    code = smb.IMPORT_CHECK_CODE
    for token in ("pdfplumber", "pdfminer", "cmap", "jieba.lcut"):
        assert token in code, token

    script = (ROOT / "scripts" / "bundle_sidecar_python.sh").read_text(encoding="utf-8")
    smoke_pos = script.index('python3 "$ROOT/scripts/smoke_sidecar_bundle.py"')
    post_section = script[smoke_pos:]
    assert "__pycache__" in post_section
    assert "*.pyc" in post_section
