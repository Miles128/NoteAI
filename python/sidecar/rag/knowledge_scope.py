"""附加只读知识库作用域：解析问答可引用的工作区集合（当前工作区 + 设置中的附加知识库）。"""

from __future__ import annotations

from pathlib import Path

from config import config

MAX_EXTRA_WORKSPACES = 12


def normalize_workspace_path(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    text = raw.strip()
    if not text:
        return ""
    try:
        return str(Path(text).expanduser().resolve())
    except (OSError, RuntimeError):
        return ""


def sanitize_extra_workspaces(raw: object, active: str | None = None) -> list[str]:
    """Return existing, de-duplicated, non-active workspace paths (order preserved)."""
    if not isinstance(raw, (list, tuple)):
        return []
    active_norm = normalize_workspace_path(
        active if active is not None else getattr(config, "workspace_path", "")
    )
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        norm = normalize_workspace_path(item)
        if not norm or norm in seen or (active_norm and norm == active_norm):
            continue
        try:
            if not Path(norm).is_dir():
                continue
        except OSError:
            continue
        seen.add(norm)
        out.append(norm)
        if len(out) >= MAX_EXTRA_WORKSPACES:
            break
    return out


def resolve_rag_workspaces() -> list[str]:
    """Active workspace first, then configured extra read-only knowledge bases."""
    active = normalize_workspace_path(getattr(config, "workspace_path", ""))
    if not active:
        return []
    extras = sanitize_extra_workspaces(getattr(config, "rag_extra_workspaces", []) or [], active)
    return [active, *extras]


def workspace_kb_name(workspace: str) -> str:
    text = str(workspace or "").strip()
    if not text:
        return ""
    try:
        return Path(text).name or text
    except (OSError, ValueError):
        return text


def resolve_allowed_workspace(raw: object) -> str | None:
    """Normalized workspace path if it is the active workspace or a configured extra KB."""
    candidate = normalize_workspace_path(raw)
    if not candidate:
        return None
    allowed = set(resolve_rag_workspaces())
    if candidate not in allowed:
        return None
    return candidate
