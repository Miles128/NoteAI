from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_prd_single_source_and_content_guard_passes() -> None:
    proc = subprocess.run(
        [sys.executable, "scripts/check_prd_single_source.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_docs_do_not_reintroduce_known_stale_claims() -> None:
    prd = (ROOT / "documents" / "PRD.md").read_text(encoding="utf-8")
    proposals = (ROOT / "docs" / "PROPOSALS.md").read_text(encoding="utf-8")
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert "非生效 PRD" in proposals
    assert "docs/PROPOSALS.md" in prd
    assert "Notes/RAG对话" not in readme
    assert "Claude Code / OpenCode" not in readme and "Claude Code、OpenCode" not in readme
    assert "3 秒防抖" not in agents and "5 秒" in agents
    assert "暂存到 `src-tauri/resources/release/`" not in agents

    unit_modules = len(list((ROOT / "tests" / "unit").glob("test_*.py")))
    int_modules = len(list((ROOT / "tests" / "integration").glob("test_*.py")))
    assert f"{unit_modules} 单元 + {int_modules} 集成测试模块" in agents
    assert f"{unit_modules} 个单元测试模块" in agents
