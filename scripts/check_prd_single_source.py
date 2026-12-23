"""Fail CI if NoteAI regains a second active PRD."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CANONICAL_PRD = ROOT / "documents" / "PRD.md"
ARCHIVE_DIR = ROOT / "docs" / "archive"


def main() -> int:
    errors: list[str] = []
    if not CANONICAL_PRD.is_file():
        errors.append("Missing canonical PRD: documents/PRD.md")
    for path in ROOT.rglob("PRD.md"):
        if path == CANONICAL_PRD or path.is_relative_to(ARCHIVE_DIR):
            continue
        errors.append(f"Active duplicate PRD found: {path.relative_to(ROOT)}; archive it under docs/archive/")

    if CANONICAL_PRD.is_file():
        body = CANONICAL_PRD.read_text(encoding="utf-8")
        forbidden_stale = [
            "固定支持以下 14 种",
            "14 种关系",
            "每个正式 Claim 必须包含",
            "数据库中不存在没有 Evidence 的正式 Claim",
            "Claim-only",
            "源证据覆盖率为 100%",
            "Claim、Evidence 与 Topic",
            "Notes/RAG对话/",
            "仅比较同一主体/谓词/适用范围下的候选命题",
        ]
        for phrase in forbidden_stale:
            if phrase in body:
                errors.append(f"Stale/removed scope phrase reintroduced in canonical PRD: {phrase!r}")
        for required in ("relation_types.py", "docs/PROPOSALS.md"):
            if required not in body:
                errors.append(f"Canonical PRD missing expected reference: {required}")
        if "13 类" not in body and "13 种" not in body:
            errors.append("Canonical PRD must state the 13 relation types count matching relation_types.py")

    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
