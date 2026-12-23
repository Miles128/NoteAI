#!/usr/bin/env bash
# Stage a self-contained macOS Python runtime + app source tree into
# src-tauri/resources/sidecar-python for Tauri bundle.resources (Map -> sidecar-python).
#
# Layout inside staged root (and inside .app/Contents/Resources/sidecar-python/):
#   bin/python3 (+ lib/ stdlib & site-packages, pyvenv.cfg)
#   main.py  sidecar/  config/  modules/  prompts/  utils/
#
# Third-party packages come from .venv without editable .pth finders (which hardcode
# developer absolute paths), and local config/config.json is excluded so developer
# machine settings never ship in release bundles. Any failure exits non-zero.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/.venv"
DEST="$ROOT/src-tauri/resources/sidecar-python"

if [[ ! -e "$SRC/bin/python3" && ! -e "$SRC/bin/python" ]]; then
  echo "Missing $SRC — run: uv sync --extra dev --extra rag --extra ingest" >&2
  exit 1
fi

if [[ "$(uname)" != "Darwin" ]]; then
  echo "bundle_sidecar_python.sh currently supports macOS self-contained bundles only." >&2
  exit 1
fi

echo "Bundling sidecar Python: $SRC -> $DEST"
rm -rf "$DEST"
mkdir -p "$(dirname "$DEST")"
cp -R "$SRC" "$DEST"
chmod -R u+w "$DEST" 2>/dev/null || true

find "$DEST" -name '__pycache__' -type d -prune -exec rm -rf {} +
find "$DEST" -name '*.pyc' -type f -delete
find "$DEST" -name '*.pyo' -type f -delete
find "$DEST" -name '.DS_Store' -type f -delete

find "$DEST/lib" \( -name '__editable__*' -o -name 'noteai-*.dist-info' \) -exec rm -rf {} + 2>/dev/null || true

REAL_PY="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$DEST/bin/python3" 2>/dev/null || true)"
if [[ -z "$REAL_PY" || ! -x "$REAL_PY" ]]; then
  echo "ERROR: could not resolve real Python interpreter from $SRC/bin/python3" >&2
  exit 1
fi

BASE="$(cd "$(dirname "$REAL_PY")/.." && pwd)"
python3 - "$BASE/lib" "$DEST/lib" <<'PYMERGE'
import os
import shutil
import sys
from pathlib import Path

src_lib, dst_lib = Path(sys.argv[1]), Path(sys.argv[2])
dst_lib.mkdir(parents=True, exist_ok=True)
for item in sorted(src_lib.iterdir()):
    if item.name == "site-packages":
        continue
    dst = dst_lib / item.name
    if item.is_symlink():
        target = item.resolve()
        if dst.exists() or dst.is_symlink():
            if dst.is_dir() and not dst.is_symlink():
                shutil.rmtree(dst)
            else:
                dst.unlink()
        if target.is_dir():
            shutil.copytree(target, dst, symlinks=False)
        else:
            shutil.copy2(target, dst)
    elif item.is_dir():
        shutil.copytree(
            item,
            dst,
            dirs_exist_ok=True,
            symlinks=True,
            ignore=shutil.ignore_patterns("site-packages", "__pycache__"),
        )
    else:
        shutil.copy2(item, dst)
PYMERGE

rm -f "$DEST/bin/python" "$DEST/bin/python3" "$DEST/bin/python3."*
BIN_NAME="$(basename "$REAL_PY")"
cp -f "$REAL_PY" "$DEST/bin/$BIN_NAME"
chmod +x "$DEST/bin/$BIN_NAME"
ln -sf "$BIN_NAME" "$DEST/bin/python3"
ln -sf python3 "$DEST/bin/python"

if [[ -f "$DEST/pyvenv.cfg" ]]; then
  python3 - "$DEST/pyvenv.cfg" "$DEST/bin" <<'PYEOF'
import sys
from pathlib import Path

cfg = Path(sys.argv[1])
lines = []
for line in cfg.read_text(encoding="utf-8").splitlines():
    if line.strip().startswith("home"):
        lines.append(f"home = {sys.argv[2]}")
    else:
        lines.append(line)
cfg.write_text("\n".join(lines) + "\n", encoding="utf-8")
PYEOF
fi

for pair in \
  "python/sidecar:sidecar" \
  "config:config" \
  "modules:modules" \
  "prompts:prompts" \
  "utils:utils"; do
  src_rel="${pair%%:*}"
  dst_name="${pair##*:}"
  rm -rf "$DEST/$dst_name"
  cp -R "$ROOT/$src_rel" "$DEST/$dst_name"
done
cp "$ROOT/python/main.py" "$DEST/main.py"

rm -f "$DEST/config/config.json" "$DEST/config/config.json.example"
for d in sidecar config modules prompts utils; do
  find "$DEST/$d" -name '__pycache__' -type d -prune -exec rm -rf {} +
  find "$DEST/$d" -name '*.pyc' -type f -delete
done

python3 - "$DEST" <<'PYPRUNE'
import os
import shutil
import sys
from pathlib import Path

dest = Path(sys.argv[1])
py_ver_dirs = list((dest / "lib").glob("python3.*"))
for py_lib in py_ver_dirs:
    for build_only in ("test", "idlelib", "tkinter", "turtledemo", "turtle.py", "ensurepip"):
        target = py_lib / build_only
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        elif target.exists() or target.is_symlink():
            target.unlink()
    sp = py_lib / "site-packages"
    if sp.is_dir():
        for child in sp.iterdir():
            name = child.name
            if (
                name in {"pip", "_pytest", "pytest", "ruff", "mypy", "mypyc"}
                or name.startswith(("pip-", "pytest-", "_pytest-", "mypy-", "mypyc-"))
                or name.startswith("ruff-")
            ):
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
                elif child.exists() or child.is_symlink():
                    child.unlink()

include_dir = dest / "include"
if include_dir.exists():
    shutil.rmtree(include_dir)

bin_dir = dest / "bin"
real_bins = {p.resolve() for p in bin_dir.iterdir() if p.name.startswith("python3.") and not p.is_symlink()}
for entry in list(bin_dir.iterdir()):
    if entry.name in {"python", "python3"} or entry.resolve() in real_bins:
        continue
    if entry.is_dir() and not entry.is_symlink():
        shutil.rmtree(entry)
    else:
        entry.unlink()

removed_links = 0
for root, dirs, files in os.walk(dest, followlinks=False):
    for name in dirs + files:
        p = Path(root) / name
        if p.is_symlink() and not os.path.exists(p):
            p.unlink()
            removed_links += 1
for a in dest.rglob("*.a"):
    a.unlink()
print(f"[bundle_sidecar] pruned dangling symlinks={removed_links}")
PYPRUNE

cat > "$DEST/RUNTIME_MANIFEST.json" <<EOF
{"layout": "sidecar-flat-runtime-v1", "interpreter": "$BIN_NAME"}
EOF

if [[ "${NOTEAI_SKIP_BUNDLE_SMOKE:-0}" != "1" ]]; then
  python3 "$ROOT/scripts/smoke_sidecar_bundle.py" --runtime "$DEST"
fi
echo "Done. Bundled sidecar runtime staged at $DEST"
