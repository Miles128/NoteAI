#!/usr/bin/env bash
# Deterministic headless DMG packager for the macOS release .app bundle.
#
# Avoids Tauri/create-dmg's Finder AppleScript step (AppleEvent -1712 timeout in
# non-Aqua / headless shells). Produces a standard UDZO DMG containing NoteAI.app
# and an /Applications symlink, then verifies checksum and ad-hoc seals.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [[ "$(uname)" != "Darwin" ]]; then
  echo "build_macos_dmg.sh only runs on macOS" >&2
  exit 1
fi

META_LINE="$(python3 -c '
import json, platform, subprocess, sys
meta = json.loads(subprocess.check_output(["cargo", "metadata", "--format-version", "1", "--no-deps", "--manifest-path", sys.argv[1]], text=True))
conf = json.load(open(sys.argv[2], encoding="utf-8"))
arch = {"arm64": "aarch64", "x86_64": "x86_64"}.get(platform.machine(), platform.machine())
print(meta["target_directory"], conf["version"], arch)
' "$ROOT/src-tauri/Cargo.toml" "$ROOT/src-tauri/tauri.conf.json")"
read -r TARGET_DIR VERSION ARCH <<< "$META_LINE"

APP_PATH="$TARGET_DIR/release/bundle/macos/NoteAI.app"
OUT_DIR="$TARGET_DIR/release/bundle/dmg"
OUT_DMG="$OUT_DIR/NoteAI_${VERSION}_${ARCH}.dmg"

if [[ ! -d "$APP_PATH" ]]; then
  echo "Missing release app bundle: $APP_PATH (run cargo tauri build first)" >&2
  exit 1
fi

STAGING="$(mktemp -d "${TMPDIR:-/tmp}/noteai-dmg-stage.XXXXXX")"
trap 'rm -rf "$STAGING"' EXIT
mkdir -p "$OUT_DIR"

ditto "$APP_PATH" "$STAGING/NoteAI.app"
ln -s /Applications "$STAGING/Applications"
rm -f "$OUT_DMG"

hdiutil create -volname "NoteAI" -srcfolder "$STAGING" -ov -format UDZO -fs HFS+ "$OUT_DMG"
if command -v codesign >/dev/null 2>&1; then
  codesign --force -s - "$OUT_DMG"
fi
hdiutil verify "$OUT_DMG"

echo "DMG OK: $OUT_DMG"
