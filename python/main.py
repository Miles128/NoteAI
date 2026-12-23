#!/usr/bin/env python3
"""NoteAI Python sidecar entrypoint (Tauri loads python/main.py)."""

import os

# fastembed/onnxruntime ship libomp; without this, first RAG chat can abort on macOS.
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
os.environ.setdefault("OMP_NUM_THREADS", "4")

import sys
from pathlib import Path

script_dir = Path(__file__).resolve().parent
for candidate in reversed((script_dir, script_dir.parent, script_dir / "python", script_dir.parent / "python")):
    if (candidate / "config").is_dir() or (candidate / "sidecar").is_dir():
        sys.path.insert(0, str(candidate))

from sidecar.server import main

if __name__ == "__main__":
    main()
