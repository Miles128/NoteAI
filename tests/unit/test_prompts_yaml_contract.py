"""prompts YAML 单源契约守护测试。

prompts/__init__.py 在导入期通过 get_prompt(module, key) 解析全部常量，
任一 YAML key 缺失都会导致 sidecar 进程 import 失败。本测试在提交前
交叉校验常量清单与 prompts/yaml/*.yaml 的实际 key，把错误前移到测试阶段。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROMPTS_INIT = PROJECT_ROOT / "prompts" / "__init__.py"
YAML_DIR = PROJECT_ROOT / "prompts" / "yaml"


def _get_prompt_calls() -> list[tuple[str, str]]:
    """解析 prompts/__init__.py 中全部 get_prompt(module, key) 调用。"""
    tree = ast.parse(PROMPTS_INIT.read_text(encoding="utf-8"))
    pairs: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Name) and func.id == "get_prompt"):
            continue
        assert len(node.args) == 2, f"get_prompt 调用参数异常: line {node.lineno}"
        module_arg, key_arg = node.args
        assert isinstance(module_arg, ast.Constant) and isinstance(module_arg.value, str), (
            f"get_prompt module 参数必须是字符串字面量: line {node.lineno}"
        )
        assert isinstance(key_arg, ast.Constant) and isinstance(key_arg.value, str), (
            f"get_prompt key 参数必须是字符串字面量: line {node.lineno}"
        )
        pairs.append((module_arg.value, key_arg.value))
    return pairs


@pytest.fixture(scope="module")
def yaml_data_cache() -> dict[str, dict]:
    cache: dict[str, dict] = {}
    for yaml_file in YAML_DIR.glob("*.yaml"):
        data = yaml.safe_load(yaml_file.read_text(encoding="utf-8"))
        cache[yaml_file.stem] = data if isinstance(data, dict) else {}
    return cache


def test_prompt_constants_resolve_from_yaml_at_import_time(yaml_data_cache) -> None:
    import prompts
    from prompts.loader import get_prompt

    pairs = _get_prompt_calls()
    assert len(pairs) >= 30, f"prompts/__init__.py 中 get_prompt 调用数量异常: {len(pairs)}"

    missing = []
    for module, key in pairs:
        data = yaml_data_cache.get(module)
        if data is None or key not in data:
            missing.append(f"{module}.{key}")
            continue
        value = data[key]
        if not isinstance(value, str) or not value.strip() or get_prompt(module, key) != value:
            missing.append(f"{module}.{key} 不是非空字符串或加载结果不一致")
    assert not missing, "以下 prompt key 无法从 YAML 解析:\n" + "\n".join(missing)
    assert all(hasattr(prompts, name) for name in prompts.__all__)


def test_relocated_prompts_preserve_exact_rendered_text() -> None:
    from sidecar.cli_agent.agents.opencode import OpenCodeAgent
    from sidecar.cli_agent.workspace_bounds import boundary_block

    from prompts import (
        BOOK_DEFAULT_STYLE_BIBLE,
        SELECTION_QUICK_EXPLAIN_PROMPT,
        TOPIC_MERGE_NAMES_PROMPT,
    )

    assert SELECTION_QUICK_EXPLAIN_PROMPT.format(selection="词A", current_file="未知", context="未提供") == (
        "你在帮助用户阅读笔记。先给出简洁、明确的快速解释；这不是检索结论，"
        "不要编造来源。\n\n选中文本：词A\n当前文件：未知\n上下文：未提供"
    )

    assert TOPIC_MERGE_NAMES_PROMPT.format(samples="甲\n\n乙") == (
        "请为两个准备合并的知识主题提出 3 个简洁、准确、互不重复的新中文主题名。\n"
        "参考以下笔记片段、主题综述与代表性片段；新主题名应同时覆盖两边的核心内容。\n"
        '返回严格 JSON：{"names":[{"name":"名称","reason":"理由"}]}。不要输出其他内容。\n\n'
        "甲\n\n乙"
    )

    assert BOOK_DEFAULT_STYLE_BIBLE.format(title="书", audience="新手", style="教程体") == (
        "《书》面向新手，采用教程体。\n"
        "叙述使用第三人称、克制而清晰；术语首次出现时给出定义。\n"
        "章节结构：问题引入 → 概念解释 → 方法/示例 → 小结。\n"
        "引用格式：`[^1]: 素材相对路径 · 小节标题`，路径必须来自给定素材。\n"
        "禁止编造来源，禁止大段复制素材原文。"
    )

    ws = Path("/tmp/vault-test")
    b = boundary_block(ws)
    assert b == (
        f"[工作区安全边界 — 必须遵守]\n"
        "- 你只能读取、创建、修改、删除当前工作区目录内的文件\n"
        f"- 工作区根目录: {ws}\n"
        "- 禁止访问或修改工作区外的任何路径（包括用户主目录、/tmp、NoteAI 源码、其他项目）\n"
        "- shell / bash 命令的工作目录必须在工作区内；不要使用 cd 跳出工作区\n"
        "- 若任务必须涉及工作区外路径，请向用户说明并停止，不要尝试操作"
    )
    oc = OpenCodeAgent.enrich_prompt("  做事  ", ws)
    assert oc.endswith(f"{b}\n\n[用户任务]\n做事\n")
