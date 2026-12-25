"""演示数据集 pack 注册表。

一个 pack 是纯数据模块（``scripts/demo_packs/<name>.py``），导出：

- ``NAME`` / ``DESCRIPTION``
- ``NOTES``：``list[dict]``，每条含 ``topic`` / ``title`` / ``tags`` / ``body``；
  可选来源字段 ``source`` / ``source_url`` / ``publisher`` / ``published_at`` /
  ``as_of`` / ``doc_type`` / ``date``（有则写入 frontmatter，用于时效题与溯源）。
- ``SURVEYS``：``dict[leaf_topic, markdown_body]``
- ``QUESTIONS``：``list[dict]``，每条含 ``question`` / ``expected_paths`` / ``shape``
- ``CONFIG_OVERRIDES``：``dict``（可选，缺省沿用默认 demo 配置）
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import import_module
from typing import Any

DEFAULT_PACK = "tech"
PACK_MODULES: dict[str, str] = {"tech": "scripts.demo_packs.tech"}

# pack 笔记里允许透传到 frontmatter 的可选来源字段。
OPTIONAL_NOTE_META_KEYS = ("source", "source_url", "publisher", "published_at", "as_of", "doc_type", "date")


@dataclass(frozen=True)
class DemoPack:
    name: str
    description: str
    notes: list[dict[str, Any]] = field(default_factory=list)
    surveys: dict[str, str] = field(default_factory=dict)
    questions: list[dict[str, Any]] = field(default_factory=list)
    config_overrides: dict[str, Any] = field(default_factory=dict)


def available_packs() -> list[str]:
    return sorted(PACK_MODULES)


def load_pack(name: str = DEFAULT_PACK) -> DemoPack:
    module_name = PACK_MODULES.get(name)
    if not module_name:
        raise SystemExit(f"未知的演示 pack：{name}（可选：{', '.join(available_packs())}）")
    module = import_module(module_name)
    return DemoPack(
        name=str(getattr(module, "NAME", name)),
        description=str(getattr(module, "DESCRIPTION", "")),
        notes=list(getattr(module, "NOTES", []) or []),
        surveys=dict(getattr(module, "SURVEYS", {}) or {}),
        questions=list(getattr(module, "QUESTIONS", []) or []),
        config_overrides=dict(getattr(module, "CONFIG_OVERRIDES", {}) or {}),
    )


def validate_pack(pack: DemoPack) -> list[str]:
    """返回 pack 的致命问题列表（空列表表示可用）。"""
    issues: list[str] = []
    if not pack.notes:
        issues.append("NOTES 为空")
    if not pack.surveys:
        issues.append("SURVEYS 为空")
    if not pack.questions:
        issues.append("QUESTIONS 为空")

    titles: set[str] = set()
    topics: set[str] = set()
    paths: set[str] = set()
    for idx, note in enumerate(pack.notes, 1):
        if not isinstance(note, dict):
            issues.append(f"NOTES 第 {idx} 条不是对象")
            continue
        topic = str(note.get("topic") or "").strip()
        title = str(note.get("title") or "").strip()
        body = str(note.get("body") or "").strip()
        if not topic or " > " not in topic:
            issues.append(f"NOTES 第 {idx} 条 topic 需形如「一级 > 二级」：{topic!r}")
        if not title:
            issues.append(f"NOTES 第 {idx} 条缺少 title")
        if not body:
            issues.append(f"NOTES 第 {idx} 条缺少 body")
        if title in titles:
            issues.append(f"NOTES 标题重复：{title}")
        titles.add(title)
        topics.add(topic)
        paths.add(f"Notes/{topic.replace(' > ', '/')}/{title}.md")
        tags = note.get("tags")
        if not isinstance(tags, list) or not tags:
            issues.append(f"NOTES 第 {idx} 条缺少 tags 列表")

    leaf_topics = {topic.rsplit(" > ", 1)[-1] for topic in topics if " > " in topic}
    missing_surveys = sorted(leaf_topics - set(pack.surveys))
    if missing_surveys:
        issues.append(f"缺少主题综述：{missing_surveys}")

    for idx, item in enumerate(pack.questions, 1):
        if not isinstance(item, dict):
            issues.append(f"QUESTIONS 第 {idx} 条不是对象")
            continue
        if not str(item.get("question") or "").strip():
            issues.append(f"QUESTIONS 第 {idx} 条缺少 question")
        expected = item.get("expected_paths")
        if not isinstance(expected, list) or not expected:
            issues.append(f"QUESTIONS 第 {idx} 条缺少 expected_paths 列表")
            continue
        for path in expected:
            if str(path) not in paths:
                issues.append(f"QUESTIONS 第 {idx} 条期望文件不存在于 NOTES：{path}")
    return issues
