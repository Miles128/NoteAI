#!/usr/bin/env python3
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON_SIDECAR = ROOT / "python" / "sidecar"
RUST_RPC = ROOT / "src-tauri" / "src" / "rpc.rs"
WEBUI_JS = ROOT / "webui" / "js"
API_JS = WEBUI_JS / "api.ts"
RPC_TIMEOUTS_JSON = ROOT / "config" / "rpc_timeouts.json"

REGISTER_RE = re.compile(r"""router\.register\(\s*["'](\w+)["']""")

RUST_ARRAY_RE = re.compile(
    r"static\s+ALLOWED_PYTHON_METHODS\s*:\s*&\[&str\]\s*=\s*&\[(.*?)\];",
    re.DOTALL,
)
RUST_METHOD_RE = re.compile(r'"(\w+)"')

# api.ts 中的配置化定义：{ name: 'xxx', method: 'yyy', ... }
API_DEF_RE = re.compile(r"name:\s*'(\w+)'\s*,\s*method:\s*'(\w+)'")
# api.js 特殊函数中的直调 pyCall（多步逻辑 / 原生对话框 / 分页预览，无法配置化）
PYCALL_DIRECT_RE = re.compile(r"pyCall\('(\w+)'")
# 其他前端文件中绕过 API_DEFS 的裸调用：window.api.invoke('method', ...)
BARE_INVOKE_RE = re.compile(r"api\.invoke\(\s*'(\w+)'")

# 已注册于 Python / Rust 白名单，但仅供后端内部或其他客户端使用、
# 前端刻意不暴露的方法（新增此类方法时在此登记并注明原因）。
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


def read_rust_whitelist():
    text = RUST_RPC.read_text(encoding="utf-8")
    m = RUST_ARRAY_RE.search(text)
    if not m:
        print("ERROR: cannot find ALLOWED_PYTHON_METHODS in rpc.rs", file=sys.stderr)
        sys.exit(2)
    methods = RUST_METHOD_RE.findall(m.group(1))
    return set(methods), m.start(1), m.end(1)


def format_rust_array(methods_sorted):
    lines = []
    for name in methods_sorted:
        lines.append(f'    "{name}",')
    return "\n" + "\n".join(lines) + "\n"


def check_frontend_consistency(rust_names, py_names):
    """交叉校验 webui/js/api.ts 与 Rust 白名单（只读，返回是否有漂移）。"""
    api_text = API_JS.read_text(encoding="utf-8")

    api_defs = dict(API_DEF_RE.findall(api_text))  # name -> method
    pycall_direct = set(PYCALL_DIRECT_RE.findall(api_text))
    frontend_methods = set(api_defs.values()) | pycall_direct

    # 其他前端文件中绕过 API_DEFS 的裸 api.invoke('method', ...) 调用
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

    rust_only = sorted(rust_names - frontend_methods - KNOWN_BACKEND_ONLY_METHODS)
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
            f"{len(KNOWN_BACKEND_ONLY_METHODS)} known backend-only)."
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
    parser = argparse.ArgumentParser(description="Sync RPC whitelist between Python and Rust")
    parser.add_argument("--fix", action="store_true", help="Auto-update Rust whitelist")
    args = parser.parse_args()

    py_methods = scan_python_methods()
    py_names = set(py_methods.keys())

    rust_names, arr_start, arr_end = read_rust_whitelist()

    missing_in_rust = sorted(py_names - rust_names)
    stale_in_rust = sorted(rust_names - py_names)

    if missing_in_rust:
        print("=== Python methods MISSING from Rust whitelist (would be BLOCKED) ===")
        for name in missing_in_rust:
            print(f"  + {name}  (from {py_methods[name]})")
        print()

    if stale_in_rust:
        print("=== Rust whitelist methods NOT registered in Python (STALE) ===")
        for name in stale_in_rust:
            print(f"  - {name}")
        print()

    frontend_ok = check_frontend_consistency(rust_names, py_names)
    timeouts_ok = check_timeout_config(py_names)

    if not missing_in_rust and not stale_in_rust and frontend_ok and timeouts_ok:
        print("OK: Rust whitelist is in sync with Python RPC registrations.")
        return 0

    merged = sorted(py_names)

    if args.fix:
        rust_text = RUST_RPC.read_text(encoding="utf-8")
        new_body = format_rust_array(merged)
        new_text = rust_text[:arr_start] + new_body + rust_text[arr_end:]
        RUST_RPC.write_text(new_text, encoding="utf-8")
        print(f"FIXED: Updated Rust whitelist ({len(merged)} methods).")
        # --fix 只同步 Python↔Rust；前端漂移需要手工修复 api.ts
        return 0 if (frontend_ok and timeouts_ok) else 1

    print("Run with --fix to auto-update the Rust whitelist.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
