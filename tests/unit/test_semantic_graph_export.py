"""语义图谱快照导出测试（export.py）。"""

from __future__ import annotations

import base64
from pathlib import Path

from sidecar.semantic.export import export_graph_snapshot


def test_export_svg_writes_file_under_graph_exports(tmp_path: Path) -> None:
    result = export_graph_snapshot(str(tmp_path), content="<svg></svg>", fmt="svg", name="语义 图谱")
    assert result["success"] is True
    path = Path(result["path"])
    assert path.parent == tmp_path / "graph-exports"
    assert path.suffix == ".svg"
    assert path.read_text(encoding="utf-8") == "<svg></svg>"
    assert result["bytes"] == len("<svg></svg>")


def test_export_png_decodes_base64_payload(tmp_path: Path) -> None:
    raw = b"\x89PNG\r\n\x1a\nfake"
    payload = "data:image/png;base64," + base64.b64encode(raw).decode()
    result = export_graph_snapshot(str(tmp_path), content=payload, fmt="png")
    assert result["success"] is True
    assert Path(result["path"]).read_bytes() == raw


def test_export_rejects_bad_input(tmp_path: Path) -> None:
    assert export_graph_snapshot(str(tmp_path), content="x", fmt="pdf")["success"] is False
    assert export_graph_snapshot(str(tmp_path), content="", fmt="svg")["success"] is False
