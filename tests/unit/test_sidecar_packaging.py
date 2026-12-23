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
