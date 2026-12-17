"""语义图谱快照导出：SVG 文本 / PNG(base64) 写入工作区 graph-exports/。

只写导出目录，不触碰 Notes 与语义库。
"""

from __future__ import annotations

import base64
import binascii
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

from utils.atomic_write import atomic_write_text

_EXPORT_DIR = "graph-exports"
_MAX_BYTES = 20 * 1024 * 1024
_SAFE_NAME = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff._-]+")


def _safe_name(raw: str) -> str:
    stem = _SAFE_NAME.sub("_", (raw or "semantic-graph").strip())[:80].strip("._-")
    return stem or "semantic-graph"


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    fd, temp_path = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except BaseException:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise


def export_graph_snapshot(
    workspace: str | Path,
    *,
    content: str,
    fmt: str = "svg",
    name: str = "",
) -> dict:
    """把图谱快照写入 workspace/graph-exports/，返回文件路径。"""
    fmt = (fmt or "svg").lower()
    if fmt not in ("svg", "png"):
        return {"success": False, "message": "不支持的导出格式"}
    if not content:
        return {"success": False, "message": "导出内容为空"}

    if fmt == "svg":
        payload = content.encode("utf-8")
    else:
        raw = content.split(",")[-1] if content.startswith("data:") else content
        try:
            payload = base64.b64decode(raw)
        except (binascii.Error, ValueError, TypeError):
            return {"success": False, "message": "PNG 数据解码失败"}
    if len(payload) > _MAX_BYTES:
        return {"success": False, "message": "导出内容过大"}

    out_dir = Path(workspace) / _EXPORT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"{stamp}-{_safe_name(name)}.{fmt}"
    if fmt == "svg":
        atomic_write_text(path, content, mkdir_parents=True)
    else:
        _atomic_write_bytes(path, payload)
    return {"success": True, "path": str(path), "format": fmt, "bytes": path.stat().st_size}
