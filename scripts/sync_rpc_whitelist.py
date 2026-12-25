#!/usr/bin/env python3
"""RPC contract sync/check (pure stdlib, CI `rpc-contract` runs with --no-project).

Single source of truth: ``config/rpc_contract.json`` (I1 stage 2).
It declares, for every RPC method: ``slow``, ``write``, ``frontend`` exposure,
optional ``params_model`` (pydantic model name in ``python/sidecar/rpc_schemas.py``)
and optional ``ts`` block used to generate type-safe frontend wrapper signatures.

This script:
1. validates the contract against Python registrations, ``api.ts`` wrappers and
   ``rpc_schemas.py`` models;
2. validates/generates the Rust ``ALLOWED_PYTHON_METHODS`` whitelist from the contract;
3. validates/generates ``webui/js/rpc-types.generated.d.ts`` from the contract;
4. validates ``config/rpc_timeouts.json`` against registered Python methods.

Usage:
    python3 scripts/sync_rpc_whitelist.py          # check only (CI)
    python3 scripts/sync_rpc_whitelist.py --fix    # rewrite Rust whitelist + TS types from contract
"""

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON_SIDECAR = ROOT / "python" / "sidecar"
RUST_RPC = ROOT / "src-tauri" / "src" / "rpc.rs"
WEBUI_JS = ROOT / "webui" / "js"
API_JS = WEBUI_JS / "api.ts"
RPC_SCHEMAS = PYTHON_SIDECAR / "rpc_schemas.py"
CONTRACT_JSON = ROOT / "config" / "rpc_contract.json"
RPC_TIMEOUTS_JSON = ROOT / "config" / "rpc_timeouts.json"
TS_TYPES_PATH = WEBUI_JS / "rpc-types.generated.d.ts"

REGISTER_RE = re.compile(r"""router\.register\(\s*["'](\w+)["']""")

RUST_ARRAY_RE = re.compile(
    r"static\s+ALLOWED_PYTHON_METHODS\s*:\s*&\[&str\]\s*=\s*&\[(.*?)\];",
    re.DOTALL,
)
RUST_METHOD_RE = re.compile(r'"(\w+)"')

# api.ts 中的配置化定义：{ name: 'xxx', method: 'yyy', ... }
API_DEF_RE = re.compile(r"name:\s*'(\w+)'\s*,\s*method:\s*'(\w+)'")
# api.js 特殊函数中的直调 pyCall（多步逻辑 / 原生对话框 / 分页预览）
PYCALL_DIRECT_RE = re.compile(r"pyCall\('(\w+)'")
# 其他前端文件中绕过 API_DEFS 的裸调用：window.api.invoke('method', ...)
BARE_INVOKE_RE = re.compile(r"api\.invoke\(\s*'(\w+)'")

# 已注册于 Python / Rust 白名单，但仅供后端内部或其他客户端使用、
# 前端刻意不暴露的方法（新增此类方法时在 contract 标记 frontend=false）。
KNOWN_BACKEND_ONLY_METHODS: set[str] = set()


def scan_python_methods():
    methods = {}
    search_dirs = [
        PYTHON_SIDECAR / "handlers",
        PYTHON_SIDECAR / "mixins",
    ]
    for search_dir in search_dirs:
        if not search_dir.is_dir():
            continue
        for py_file in sorted(search_dir.rglob("*.py")):
            text = py_file.read_text(encoding="utf-8")
            for m in REGISTER_RE.finditer(text):
                method_name = m.group(1)
                rel = py_file.relative_to(ROOT)
                methods[method_name] = str(rel)
    return methods


def _iter_register_calls(text: str):
    """Yield raw argument source of every ``router.register(...)`` call."""
    marker = "router.register("
    idx = 0
    while True:
        start = text.find(marker, idx)
        if start < 0:
            return
        pos = start + len(marker)
        depth = 1
        in_str: str | None = None
        while pos < len(text) and depth:
            ch = text[pos]
            if in_str:
                if ch == "\\":
                    pos += 1
                elif ch == in_str:
                    in_str = None
            elif ch in ("'", '"'):
                in_str = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            pos += 1
        yield text[start + len(marker) : pos - 1]
        idx = pos


def scan_python_registrations() -> dict[str, dict]:
    """Parse method metadata (slow / params_model) from Python router.register calls."""
    regs: dict[str, dict] = {}
    for search_dir in (PYTHON_SIDECAR / "handlers", PYTHON_SIDECAR / "mixins"):
        if not search_dir.is_dir():
            continue
        for py_file in sorted(search_dir.rglob("*.py")):
            text = py_file.read_text(encoding="utf-8")
            for call in _iter_register_calls(text):
                m = re.match(r"\s*[\"'](\w+)[\"']", call)
                if not m:
                    continue
                pm = re.search(r"params_model\s*=\s*(\w+)", call)
                regs[m.group(1)] = {
                    "slow": bool(re.search(r"\bslow\s*=\s*True\b", call)),
                    "params_model": pm.group(1) if pm else None,
                    "file": str(py_file.relative_to(ROOT)),
                }
    return regs


def scan_schema_classes() -> set[str]:
    tree = ast.parse(RPC_SCHEMAS.read_text(encoding="utf-8"))
    return {node.name for node in tree.body if isinstance(node, ast.ClassDef)}


def scan_api_defs() -> dict[str, dict]:
    """Return method -> {name, write} parsed from api.ts API_DEFS entries."""
    text = API_JS.read_text(encoding="utf-8")
    defs: dict[str, dict] = {}
    for line in text.splitlines():
        m = re.search(r"\{\s*name:\s*'(\w+)'\s*,\s*method:\s*'(\w+)'", line)
        if not m:
            continue
        defs[m.group(2)] = {"name": m.group(1), "write": "write: true" in line}
    return defs


def load_contract() -> dict:
    data = json.loads(CONTRACT_JSON.read_text(encoding="utf-8"))
    methods = data.get("methods")
    if not isinstance(methods, dict):
        print(f"ERROR: {CONTRACT_JSON}: `methods` object missing", file=sys.stderr)
        sys.exit(2)
    return methods


def render_ts_types(contract: dict[str, dict]) -> str:
    lines = [
        "// AUTO-GENERATED by scripts/sync_rpc_whitelist.py from config/rpc_contract.json.",
        "// Do not edit by hand. Change the contract and run: python3 scripts/sync_rpc_whitelist.py --fix",
        "",
        "interface RpcResult {",
        "    success?: boolean;",
        "    message?: string;",
        "    error?: string;",
        "    [key: string]: any;",
        "}",
        "",
        "interface RpcTypedApi {",
    ]
    for method in sorted(contract):
        ts = contract[method].get("ts")
        if not ts:
            continue
        params = ", ".join(ts.get("params") or [])
        result = ts.get("result") or "RpcResult"
        lines.append(f"    {ts['name']}({params}): Promise<{result}>;")
    lines.append("}")
    lines.append("")
    names = " | ".join(f"'{name}'" for name in sorted(contract))
    lines.append(f"type RpcMethodName = {names};")
    lines.append("")
    return "\n".join(lines)


def read_rust_whitelist():
    text = RUST_RPC.read_text(encoding="utf-8")
    m = RUST_ARRAY_RE.search(text)
    if not m:
        print("ERROR: cannot find ALLOWED_PYTHON_METHODS in rpc.rs", file=sys.stderr)
        sys.exit(2)
    methods = RUST_METHOD_RE.findall(m.group(1))
    return set(methods), m.start(1), m.end(1)


def format_rust_array(methods_sorted):
    return "\n" + "\n".join(f'    "{name}",' for name in methods_sorted) + "\n"


def check_contract(py_regs: dict[str, dict], contract: dict[str, dict]) -> bool:
    """Validate contract against Python registrations, api.ts and rpc_schemas."""
    ok = True
    py_names = set(py_regs)
    contract_names = set(contract)
    schema_classes = scan_schema_classes()
    api_defs = scan_api_defs()
    api_text = API_JS.read_text(encoding="utf-8")
    direct = set(PYCALL_DIRECT_RE.findall(api_text))

    missing = sorted(py_names - contract_names)
    if missing:
        ok = False
        print("=== Python methods MISSING from rpc_contract.json ===")
        for name in missing:
            print(f"  + {name}  (from {py_regs[name]['file']})")
        print()
    stale = sorted(contract_names - py_names)
    if stale:
        ok = False
        print("=== rpc_contract.json methods NOT registered in Python (STALE) ===")
        for name in stale:
            print(f"  - {name}")
        print()

    frontend_missing = sorted(name for name in contract_names - set(api_defs) - direct)
    flagged = sorted(name for name, meta in contract.items() if meta.get("frontend") and not meta.get("ts"))
    # frontend flag must match api.ts exposure
    for name in sorted(contract_names):
        meta = contract[name]
        exposed = name in api_defs or name in direct
        if bool(meta.get("frontend")) != exposed:
            ok = False
            print(
                f"  contract frontend mismatch: {name} declared frontend={meta.get('frontend')} but api.ts exposed={exposed}"
            )

    for name, meta in contract.items():
        reg = py_regs.get(name)
        if reg is None:
            continue
        if bool(meta.get("slow")) != reg["slow"]:
            ok = False
            print(f"  contract slow mismatch: {name} declared slow={meta.get('slow')} but Python slow={reg['slow']}")
        if (meta.get("params_model") or None) != reg["params_model"]:
            ok = False
            print(
                f"  contract params_model mismatch: {name} declared {meta.get('params_model')} "
                f"but Python registration has {reg['params_model']}"
            )
        model = meta.get("params_model")
        if model and model not in schema_classes:
            ok = False
            print(f"  contract params_model not defined in rpc_schemas.py: {name} -> {model}")

    for name, info in sorted(api_defs.items()):
        meta = contract.get(name)
        if meta is None:
            continue
        if bool(meta.get("write")) != bool(info["write"]):
            ok = False
            print(
                f"  contract write mismatch: {name} declared write={meta.get('write')} "
                f"but api.ts `{info['name']}` write={info['write']}"
            )
        ts = meta.get("ts")
        if ts and ts.get("name") != info["name"]:
            ok = False
            print(f"  contract ts.name mismatch: {name} declares `{ts.get('name')}` but api.ts uses `{info['name']}`")

    # Every generated TS method must map to a real api.ts wrapper or special direct wrapper.
    generated_names = {meta["ts"]["name"] for meta in contract.values() if meta.get("ts")}
    known_names = {info["name"] for info in api_defs.values()}
    for name in sorted(generated_names - known_names):
        if name not in {
            "getFilePreview",
            "getThemePreference",
            "saveThemePreference",
            "getWorkspaceStatus",
            "addFiles",
            "importFilesToWorkspace",
            "browseFolder",
            "openArchiveDialog",
            "openWorkspace",
            "openFileInNewWindow",
        }:
            ok = False
            print(f"  contract ts.name unknown in api.ts: {name}")

    # `flagged` / `frontend_missing` are informational helpers; exposure drift above already reports.
    _ = (frontend_missing, flagged)

    if ok:
        print(
            f"OK: rpc_contract.json matches Python registrations ({len(py_names)} methods), "
            f"api.ts ({len(api_defs)} defs + {len(direct)} direct), "
            f"{sum(1 for m in contract.values() if m.get('params_model'))} params models."
        )
    return ok


def check_ts_types(contract: dict[str, dict]) -> tuple[bool, str]:
    expected = render_ts_types(contract)
    if not TS_TYPES_PATH.exists():
        print(f"ERROR: missing generated TS types file: {TS_TYPES_PATH.relative_to(ROOT)}")
        return False, expected
    actual = TS_TYPES_PATH.read_text(encoding="utf-8")
    if actual != expected:
        print(f"ERROR: {TS_TYPES_PATH.relative_to(ROOT)} is out of date; run with --fix")
        return False, expected
    print(
        f"OK: {TS_TYPES_PATH.relative_to(ROOT)} matches rpc_contract.json ({sum(1 for m in contract.values() if m.get('ts'))} typed wrappers)."
    )
    return True, expected


def check_frontend_consistency(rust_names, py_names, contract: dict[str, dict] | None = None):
    """交叉校验 webui/js/api.ts 与 Rust 白名单（只读，返回是否有漂移）。"""
    api_text = API_JS.read_text(encoding="utf-8")
    backend_only = set(KNOWN_BACKEND_ONLY_METHODS)
    if contract:
        backend_only |= {name for name, meta in contract.items() if not meta.get("frontend")}

    api_defs = dict(API_DEF_RE.findall(api_text))  # name -> method
    pycall_direct = set(PYCALL_DIRECT_RE.findall(api_text))
    frontend_methods = set(api_defs.values()) | pycall_direct

    # 其他前端文件中绕过 API_DEFS 的裸调用：window.api.invoke('method', ...)
    bare_invokes = []
    for src_file in sorted(
        p for p in WEBUI_JS.rglob("*") if p.is_file() and p.suffix in (".js", ".ts", ".mjs") and p != API_JS
    ):
        for m in BARE_INVOKE_RE.finditer(src_file.read_text(encoding="utf-8")):
            bare_invokes.append((str(src_file.relative_to(ROOT)), m.group(1)))

    ok = True

    api_only = sorted(frontend_methods - rust_names)
    if api_only:
        ok = False
        print("=== api.ts methods MISSING from Rust whitelist (would be BLOCKED) ===")
        for name in api_only:
            print(f"  + {name}")
        print()

    rust_only = sorted(rust_names - frontend_methods - backend_only)
    if rust_only:
        ok = False
        print("=== Rust whitelist methods NOT exposed in api.ts (DRIFT) ===")
        for name in rust_only:
            registered = name in py_names
            hint = "" if registered else "  (also NOT registered in Python)"
            print(f"  - {name}{hint}")
        print()

    unknown_exempt = sorted(KNOWN_BACKEND_ONLY_METHODS - rust_names)
    if unknown_exempt:
        ok = False
        print("=== KNOWN_BACKEND_ONLY_METHODS entries absent from Rust whitelist (STALE) ===")
        for name in unknown_exempt:
            print(f"  - {name}")
        print()

    if bare_invokes:
        ok = False
        print("=== Bare api.invoke() calls bypassing API_DEFS ===")
        for rel_path, method in bare_invokes:
            print(f"  - {rel_path}: {method}")
        print()

    if ok:
        print(
            f"OK: api.ts is consistent with Rust whitelist "
            f"({len(frontend_methods)} frontend methods, "
            f"{len(backend_only)} backend-only methods)."
        )
    return ok


def check_timeout_config(py_names):
    """校验 config/rpc_timeouts.json（Rust 与 pytest 共用的超时单一事实源）。"""
    try:
        data = json.loads(RPC_TIMEOUTS_JSON.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"ERROR: cannot read {RPC_TIMEOUTS_JSON}: {exc}", file=sys.stderr)
        return False
    default_timeout = data.get("default_timeout_secs")
    overrides = data.get("method_timeouts")

    def _pos_int(v):
        return isinstance(v, int) and not isinstance(v, bool) and v > 0

    ok = True
    if not _pos_int(default_timeout):
        print("ERROR: default_timeout_secs must be a positive integer", file=sys.stderr)
        ok = False
    if not isinstance(overrides, dict):
        print("ERROR: method_timeouts must be an object", file=sys.stderr)
        return False
    bad_values = sorted(k for k, v in overrides.items() if not _pos_int(v))
    stale = sorted(k for k in overrides if k not in py_names)
    if bad_values:
        print(f"ERROR: non-positive/non-integer timeout values for: {bad_values}", file=sys.stderr)
        ok = False
    if stale:
        print(f"ERROR: timeout entries for unregistered Python RPCs: {stale}", file=sys.stderr)
        ok = False
    if ok:
        print(
            f"OK: rpc_timeouts.json has {len(overrides)} overrides on top of "
            f"{default_timeout}s default, all mapped to registered RPCs."
        )
    return ok


def main():
    parser = argparse.ArgumentParser(description="Sync RPC contract / whitelist between Python, Rust and TS")
    parser.add_argument("--fix", action="store_true", help="Rewrite Rust whitelist and TS types from contract")
    args = parser.parse_args()

    py_regs = scan_python_registrations()
    py_names = set(py_regs.keys())
    contract = load_contract()

    contract_ok = check_contract(py_regs, contract)

    rust_names, arr_start, arr_end = read_rust_whitelist()
    expected_rust = set(contract.keys())

    missing_in_rust = sorted(expected_rust - rust_names)
    stale_in_rust = sorted(rust_names - expected_rust)
    if missing_in_rust:
        print("=== Contract methods MISSING from Rust whitelist (would be BLOCKED) ===")
        for name in missing_in_rust:
            print(f"  + {name}")
        print()
    if stale_in_rust:
        print("=== Rust whitelist methods NOT in contract (STALE) ===")
        for name in stale_in_rust:
            print(f"  - {name}")
        print()
    rust_ok = not missing_in_rust and not stale_in_rust

    ts_ok, expected_ts = check_ts_types(contract)

    if args.fix:
        rust_text = RUST_RPC.read_text(encoding="utf-8")
        new_body = format_rust_array(sorted(expected_rust))
        new_text = rust_text[:arr_start] + new_body + rust_text[arr_end:]
        if new_text != rust_text:
            RUST_RPC.write_text(new_text, encoding="utf-8")
            print(f"FIXED: Updated Rust whitelist ({len(expected_rust)} methods) from rpc_contract.json.")
        if not ts_ok:
            TS_TYPES_PATH.write_text(expected_ts, encoding="utf-8")
            print(f"FIXED: Wrote {TS_TYPES_PATH.relative_to(ROOT)} from rpc_contract.json.")
        # Re-read after fix for downstream consistency checks
        rust_names, _, _ = read_rust_whitelist()
        frontend_ok = check_frontend_consistency(rust_names, py_names, contract)
        timeouts_ok = check_timeout_config(py_names)
        return 0 if (contract_ok and frontend_ok and timeouts_ok) else 1

    frontend_ok = check_frontend_consistency(rust_names, py_names, contract)
    timeouts_ok = check_timeout_config(py_names)

    if contract_ok and rust_ok and ts_ok and frontend_ok and timeouts_ok:
        if not missing_in_rust and not stale_in_rust:
            print("OK: Rust whitelist is in sync with rpc_contract.json.")
        return 0

    if not rust_ok:
        print("Run with --fix to auto-update Rust whitelist and TS types from rpc_contract.json.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
