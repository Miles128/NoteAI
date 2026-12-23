"""一键准备 NoteAI 演示工作区：生成笔记 → 同步 WIKI → 建 RAG 索引 → 语义编译。

用法（在仓库根目录，确保应用已配置好 API Key）：
    uv run python scripts/demo_seed.py --workspace ~/NoteAI-Demo --reset --demo-config --activate

演示前自检：
    uv run python scripts/demo_verify.py --workspace ~/NoteAI-Demo
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "python"))

from config import config  # noqa: E402
from config.constants import PROJECT_CONFIG_PATH  # noqa: E402
from config.workspace_state import workspace_manager  # noqa: E402
from utils.atomic_write import atomic_write_text  # noqa: E402

DEMO_MARKER = ".noteai/demo_workspace.json"
DEFAULT_WORKSPACE = "~/NoteAI-Demo"

# 演示配置预设：只改 demo 相关键，保留用户其它设置。
DEMO_CONFIG: dict[str, Any] = {
    "ai_enabled": True,
    "ai_chat_enabled": True,
    "semantic_compile_enabled": True,
    "rag_enabled": True,
    "rag_hyde_enabled": True,
    "rag_rerank_enabled": True,
    "rag_semantic_expand": True,
    "rag_relation_paths": True,
    "rag_topic_overview": True,
    "rag_lightrag_mode": "off",
    "ingest_auto_enabled": True,
    "pending_auto_enabled": True,
}

# 18 篇演示笔记：刻意写入明确关系句，保证语义抽取能产出可展示的类型化边。
DEMO_NOTES: list[dict[str, Any]] = [
    {
        "topic": "大模型技术 > Transformer 原理",
        "title": "Transformer 架构总览",
        "tags": ["Transformer", "注意力机制", "大模型"],
        "body": (
            "## 核心结构\n\n"
            "Transformer 属于神经网络架构。Transformer 使用自注意力机制。Transformer 使用位置编码。"
            "编码器属于 Transformer 的核心组成部分，解码器也属于 Transformer 的核心组成部分。\n\n"
            "## 演进关系\n\n"
            "BERT 源自 Transformer。BERT 使用双向编码器。GPT 源自 Transformer。"
            "GPT 使用单向解码器。Transformer 需要自注意力机制，自注意力机制属于注意力机制。"
        ),
    },
    {
        "topic": "大模型技术 > Transformer 原理",
        "title": "自注意力机制",
        "tags": ["自注意力", "注意力机制", "多头注意力"],
        "body": (
            "## 原理\n\n"
            "自注意力机制属于注意力机制。自注意力机制使用查询、键、值三个向量。"
            "多头注意力源自自注意力机制，多头注意力属于注意力机制。\n\n"
            "## 应用\n\n"
            "注意力机制适用于序列建模。Transformer 需要自注意力机制。多层感知机属于 Transformer 的组成部分。"
            "残差连接属于 Transformer 的组成部分。"
        ),
    },
    {
        "topic": "大模型技术 > Transformer 原理",
        "title": "BERT 与 GPT 的演进",
        "tags": ["BERT", "GPT", "大语言模型"],
        "body": (
            "## 预训练模型\n\n"
            "BERT 属于预训练语言模型。GPT 属于预训练语言模型。大语言模型使用 Transformer。"
            "预训练属于大语言模型的核心阶段。BERT 需要预训练，GPT 需要预训练。\n\n"
            "## 产品化\n\n"
            "GPT 先于 ChatGPT。ChatGPT 属于对话式产品。ChatGPT 使用 GPT。"
            "微调属于模型适配方法。微调需要标注数据。提示词工程适用于大语言模型。"
        ),
    },
    {
        "topic": "大模型技术 > 检索增强生成",
        "title": "RAG 基本原理",
        "tags": ["RAG", "向量检索", "知识图谱"],
        "body": (
            "## RAG 的定位\n\n"
            "RAG 属于知识增强方法。RAG 使用向量检索。RAG 使用知识图谱。RAG 应用于知识问答。"
            "知识图谱属于结构化知识表示。\n\n"
            "## 依赖组件\n\n"
            "RAG 需要 Embedding 模型。RAG 需要大语言模型。RAG 需要重排序。"
            "RAG 使用混合检索。检索增强生成属于知识增强方法，RAG 是检索增强生成的关键实现。"
        ),
    },
    {
        "topic": "大模型技术 > 检索增强生成",
        "title": "RAG 检索流水线",
        "tags": ["RAG", "检索流水线", "重排序"],
        "body": (
            "## 处理顺序\n\n"
            "数据采集先于文档分块；文档分块先于向量检索；向量检索先于重排序；重排序先于大模型生成。"
            "RAG 使用重排序，RAG 使用混合检索。\n\n"
            "## 组件\n\n"
            "向量检索使用 Embedding 模型。重排序使用交叉编码器。交叉编码器属于重排序模型。"
            "文档分块属于文本处理阶段。文本切分器属于文档处理工具。噪声数据导致检索质量下降。"
            "过滤噪声数据可以提升检索质量。"
        ),
    },
    {
        "topic": "大模型技术 > 检索增强生成",
        "title": "混合检索与重排序",
        "tags": ["混合检索", "BM25", "Elasticsearch"],
        "body": (
            "## 混合检索\n\n"
            "混合检索属于检索策略。混合检索使用向量检索。混合检索使用关键词检索。"
            "BM25 属于关键词检索算法。Elasticsearch 使用 BM25，Elasticsearch 属于搜索引擎。\n\n"
            "## 重排序\n\n"
            "重排序属于检索优化阶段。重排序使用交叉编码器。交叉编码器适用于重排序。"
            "RAG 使用交叉编码器。关键词检索适用于精确匹配场景。噪声数据导致检索质量下降。"
        ),
    },
    {
        "topic": "知识工程 > 知识图谱",
        "title": "知识图谱基础",
        "tags": ["知识图谱", "本体", "图数据库"],
        "body": (
            "## 定义\n\n"
            "知识图谱属于图结构知识库。实体属于知识图谱的组成部分，关系也属于知识图谱的组成部分。"
            "知识图谱使用图数据库。知识图谱应用于语义检索。\n\n"
            "## 模式与查询\n\n"
            "本体属于知识图谱的模式层。知识图谱需要本体。知识图谱需要实体关系抽取。"
            "知识图谱适用于知识问答。图数据库属于数据库。"
        ),
    },
    {
        "topic": "知识工程 > 知识图谱",
        "title": "图数据库 Neo4j",
        "tags": ["Neo4j", "图数据库", "Cypher"],
        "body": (
            "## Neo4j\n\n"
            "Neo4j 属于图数据库。Neo4j 使用 Cypher。Cypher 属于图查询语言。"
            "图数据库适用于知识图谱。图数据库适用于路径查询。\n\n"
            "## 对比关系型数据库\n\n"
            "MySQL 属于关系数据库。MySQL 使用 SQL。SQL 属于查询语言。"
            "关系数据库适用于事务处理。图数据库使用节点和边存储数据。"
        ),
    },
    {
        "topic": "知识工程 > 知识图谱",
        "title": "知识抽取与实体关系",
        "tags": ["知识抽取", "实体链接", "关系抽取"],
        "body": (
            "## 抽取任务\n\n"
            "命名实体识别属于信息抽取任务。关系抽取属于信息抽取任务。命名实体识别先于关系抽取。"
            "知识抽取使用大语言模型。知识抽取需要命名实体识别。知识抽取需要关系抽取。\n\n"
            "## 实体消歧\n\n"
            "实体链接属于实体消歧方法。实体链接需要知识图谱。实体链接适用于知识图谱构建。"
            "知识图谱需要实体链接。"
        ),
    },
    {
        "topic": "知识工程 > 语义检索",
        "title": "语义检索原理",
        "tags": ["语义检索", "Embedding", "向量数据库"],
        "body": (
            "## 语义检索\n\n"
            "语义检索属于信息检索方法。语义检索使用 Embedding 模型。语义检索使用向量数据库。"
            "语义检索适用于知识问答。语义检索适用于 RAG。\n\n"
            "## 与关键词检索对比\n\n"
            "关键词检索属于信息检索方法。关键词检索使用 BM25。向量检索属于语义检索。"
            "语义检索先于重排序。向量数据库属于数据库。"
        ),
    },
    {
        "topic": "知识工程 > 语义检索",
        "title": "向量数据库 Milvus",
        "tags": ["Milvus", "向量数据库", "HNSW"],
        "body": (
            "## Milvus\n\n"
            "Milvus 属于向量数据库。Milvus 使用 HNSW 索引。HNSW 属于近似最近邻算法。"
            "向量数据库适用于语义检索。向量数据库使用 Embedding 向量。\n\n"
            "## 生态\n\n"
            "Redis 属于内存数据库。Redis 使用 HNSW 索引。向量数据库需要 Embedding 模型。"
            "RAG 使用向量数据库。"
        ),
    },
    {
        "topic": "知识工程 > 语义检索",
        "title": "Embedding 模型",
        "tags": ["Embedding", "向量表示", "语义检索"],
        "body": (
            "## 向量表示\n\n"
            "Embedding 模型属于神经网络模型。Embedding 模型生成向量表示。Embedding 模型适用于语义检索。"
            "Embedding 模型适用于 RAG。噪声数据会导致向量表示偏移。\n\n"
            "## 依赖关系\n\n"
            "RAG 使用 Embedding 模型。向量检索使用 Embedding 模型。Embedding 模型需要预训练。"
            "Embedding 模型属于语义检索的组成部分。"
        ),
    },
    {
        "topic": "智能体架构 > 工具调用",
        "title": "Agent 与工具调用",
        "tags": ["Agent", "工具调用", "MCP"],
        "body": (
            "## Agent\n\n"
            "Agent 属于智能体。Agent 使用工具调用。Agent 使用大语言模型。"
            "工具调用属于智能体能力。Agent 需要记忆系统。\n\n"
            "## 协议\n\n"
            "Agent 使用 MCP 协议。MCP 协议属于模型上下文协议。MCP 协议适用于 Agent 工具调用。"
            "工具调用需要函数定义。Agent 使用 ReAct。"
        ),
    },
    {
        "topic": "智能体架构 > 工具调用",
        "title": "MCP 协议",
        "tags": ["MCP", "JSON-RPC", "工具服务器"],
        "body": (
            "## MCP 架构\n\n"
            "MCP 协议属于模型上下文协议。MCP 协议使用 JSON-RPC。JSON-RPC 属于远程调用协议。"
            "MCP 协议适用于 Agent 工具调用。Agent 使用 MCP 协议。\n\n"
            "## 服务端\n\n"
            "工具服务器属于 MCP 架构的组成部分。MCP 协议需要工具服务器。"
            "工具服务器提供工具调用能力。"
        ),
    },
    {
        "topic": "智能体架构 > 工具调用",
        "title": "ReAct 推理范式",
        "tags": ["ReAct", "思维链", "推理"],
        "body": (
            "## ReAct\n\n"
            "ReAct 属于推理范式。ReAct 需要工具调用。ReAct 使用思维链。"
            "ReAct 适用于 Agent。\n\n"
            "## 思维链\n\n"
            "思维链属于提示词工程。思维链适用于复杂推理。"
            "提示词工程属于模型应用方法。提示词工程适用于大语言模型。"
        ),
    },
    {
        "topic": "智能体架构 > 记忆系统",
        "title": "Agent 记忆系统",
        "tags": ["Agent", "记忆系统", "向量数据库"],
        "body": (
            "## 记忆系统\n\n"
            "记忆系统属于 Agent 架构的组成部分。Agent 需要记忆系统。记忆系统使用向量数据库。"
            "记忆系统使用知识图谱。\n\n"
            "## 分层\n\n"
            "短期记忆属于记忆系统的组成部分。长期记忆属于记忆系统的组成部分。"
            "短期记忆属于会话上下文。长期记忆属于持久化存储。"
        ),
    },
    {
        "topic": "智能体架构 > 记忆系统",
        "title": "短期记忆与长期记忆",
        "tags": ["短期记忆", "长期记忆", "上下文窗口"],
        "body": (
            "## 区别\n\n"
            "短期记忆属于会话上下文。长期记忆属于持久化存储。短期记忆先于长期记忆。"
            "短期记忆使用上下文窗口。\n\n"
            "## 长期记忆\n\n"
            "长期记忆使用知识图谱。长期记忆需要 Embedding 模型。长期记忆使用向量数据库。"
            "记忆压缩属于记忆管理方法。记忆压缩使用大语言模型。"
        ),
    },
    {
        "topic": "智能体架构 > 记忆系统",
        "title": "提示词工程与思维链",
        "tags": ["提示词工程", "思维链", "上下文窗口"],
        "body": (
            "## 提示词工程\n\n"
            "提示词工程属于模型应用方法。提示词工程适用于大语言模型。提示词工程需要上下文窗口。"
            "上下文窗口属于大语言模型的组成部分。\n\n"
            "## 思维链\n\n"
            "思维链属于提示词工程。思维链先于答案生成。答案生成使用大语言模型。"
            "思维链适用于复杂推理。"
        ),
    },
]

DEMO_SURVEYS: dict[str, str] = {
    "Transformer 原理": (
        "## 核心结论\n\n"
        "- Transformer 是基于自注意力的神经网络架构，使用位置编码并支持并行训练。\n"
        "- BERT 源自 Transformer 的双向编码器，GPT 源自 Transformer 的单向解码器。\n"
        "- 自注意力机制与多头注意力是理解 Transformer 的关键概念。\n\n"
        "## 延伸阅读\n\n"
        "- 详见：Transformer 架构总览.md\n- 详见：自注意力机制.md\n- 详见：BERT 与 GPT 的演进.md\n"
    ),
    "检索增强生成": (
        "## 核心结论\n\n"
        "- RAG 把检索证据注入大语言模型上下文，用于知识问答，降低幻觉。\n"
        "- 检索流水线依次经过数据采集、文档分块、向量检索、重排序与大模型生成。\n"
        "- 混合检索结合向量检索与关键词检索，交叉编码器负责精排。\n\n"
        "## 延伸阅读\n\n"
        "- 详见：RAG 基本原理.md\n- 详见：RAG 检索流水线.md\n- 详见：混合检索与重排序.md\n"
    ),
    "知识图谱": (
        "## 核心结论\n\n"
        "- 知识图谱用实体、关系与本体刻画结构化知识，底层通常使用图数据库。\n"
        "- Neo4j 通过 Cypher 查询图数据；知识抽取与实体链接负责从文本构建图谱。\n"
        "- 知识图谱可服务于语义检索与知识问答。\n\n"
        "## 延伸阅读\n\n"
        "- 详见：知识图谱基础.md\n- 详见：图数据库 Neo4j.md\n- 详见：知识抽取与实体关系.md\n"
    ),
    "语义检索": (
        "## 核心结论\n\n"
        "- 语义检索依靠 Embedding 模型把文本映射为向量，再用向量数据库做近邻搜索。\n"
        "- Milvus 与 HNSW 支撑大规模向量检索；关键词检索以 BM25 为代表。\n"
        "- 语义检索是 RAG 的核心召回方式之一，并与关键词检索组成混合检索。\n\n"
        "## 延伸阅读\n\n"
        "- 详见：语义检索原理.md\n- 详见：向量数据库 Milvus.md\n- 详见：Embedding 模型.md\n"
    ),
    "工具调用": (
        "## 核心结论\n\n"
        "- 工具调用让 Agent 将大语言模型的推理结果落到外部函数与工具。\n"
        "- MCP 协议基于 JSON-RPC 连接工具服务器，为 Agent 提供标准工具接入。\n"
        "- ReAct 将思维链推理与工具调用交替进行。\n\n"
        "## 延伸阅读\n\n"
        "- 详见：Agent 与工具调用.md\n- 详见：MCP 协议.md\n- 详见：ReAct 推理范式.md\n"
    ),
    "记忆系统": (
        "## 核心结论\n\n"
        "- Agent 记忆系统分为短期记忆（会话上下文与上下文窗口）与长期记忆（持久化存储）。\n"
        "- 长期记忆通常借助向量数据库、Embedding 模型与知识图谱实现。\n"
        "- 记忆压缩用大语言模型提炼历史信息，提示词工程与思维链支撑推理过程。\n\n"
        "## 延伸阅读\n\n"
        "- 详见：Agent 记忆系统.md\n- 详见：短期记忆与长期记忆.md\n- 详见：提示词工程与思维链.md\n"
    ),
}

DEMO_QUESTIONS: list[dict[str, Any]] = [
    {
        "question": "RAG 的检索流水线是怎样的？",
        "expected_paths": ["Notes/大模型技术/检索增强生成/RAG 检索流水线.md"],
        "shape": "讲解",
    },
    {
        "question": "RAG 和知识图谱如何配合？",
        "expected_paths": [
            "Notes/大模型技术/检索增强生成/RAG 基本原理.md",
            "Notes/知识工程/知识图谱/知识图谱基础.md",
        ],
        "shape": "关系",
    },
    {
        "question": "Transformer、BERT 与 GPT 的演进关系是什么？",
        "expected_paths": ["Notes/大模型技术/Transformer 原理/BERT 与 GPT 的演进.md"],
        "shape": "对比",
    },
    {
        "question": "短期记忆和长期记忆有什么区别？",
        "expected_paths": ["Notes/智能体架构/记忆系统/短期记忆与长期记忆.md"],
        "shape": "对比",
    },
    {
        "question": "Agent 的记忆系统还缺什么？下一步读哪几篇？",
        "expected_paths": ["Notes/智能体架构/记忆系统/Agent 记忆系统.md"],
        "shape": "缺口",
    },
]


def note_rel_path(note: dict[str, Any]) -> str:
    folder = note["topic"].replace(" > ", "/")
    return f"Notes/{folder}/{note['title']}.md"


def _frontmatter(meta: dict[str, Any]) -> str:
    dumped = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).strip()
    return f"---\n{dumped}\n---\n\n"


def _demo_marker_path(workspace: Path) -> Path:
    return workspace / DEMO_MARKER


def _validate_workspace_target(workspace: Path) -> None:
    if workspace == Path.home() or workspace == Path("/") or workspace == ROOT:
        raise SystemExit(f"拒绝使用该路径作为演示工作区：{workspace}")


def _prepare_workspace_dir(workspace: Path, *, reset: bool) -> dict[str, Any]:
    _validate_workspace_target(workspace)
    marker_path = _demo_marker_path(workspace)
    previous: dict[str, Any] = {}
    if marker_path.exists():
        try:
            previous = json.loads(marker_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous = {}

    if workspace.exists() and any(workspace.iterdir()) and not previous:
        raise SystemExit(
            f"目录已存在且不是 demo 工作区，拒绝覆盖：{workspace}\n"
            "请换一个空目录，或确认是旧 demo 工作区后加 --reset 重建。"
        )

    if reset and workspace.exists():
        marker_path.unlink(missing_ok=True)
        for child in list(workspace.iterdir()):
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()

    workspace.mkdir(parents=True, exist_ok=True)
    return previous


def _remove_previous_generated(workspace: Path, previous: dict[str, Any]) -> None:
    root = workspace.resolve()
    for rel in [*(previous.get("notes") or []), *(previous.get("surveys") or [])]:
        candidate = (workspace / str(rel)).resolve()
        if root not in candidate.parents:
            continue
        # 只删除旧 demo 标记里记录、且仍位于 Notes/ 或 wiki/ 下的文件。
        rel_posix = candidate.relative_to(root).as_posix()
        if not (rel_posix.startswith("Notes/") or rel_posix.startswith("wiki/")):
            continue
        try:
            candidate.unlink(missing_ok=True)
        except OSError:
            pass


def write_demo_workspace(workspace: str | Path, *, reset: bool = False) -> dict[str, Any]:
    """生成（或覆盖）演示笔记、综述、schema、整理规则与 WIKI.md。"""
    workspace_path = Path(workspace).expanduser().resolve()
    previous = _prepare_workspace_dir(workspace_path, reset=reset)
    config.workspace_path = str(workspace_path)

    ok, message = config.setup_workspace_folders()
    if not ok:
        raise RuntimeError(message)

    _remove_previous_generated(workspace_path, previous)

    note_paths: list[str] = []
    for note in DEMO_NOTES:
        rel = note_rel_path(note)
        full = workspace_path / rel
        full.parent.mkdir(parents=True, exist_ok=True)
        meta = {
            "title": note["title"],
            "topic": note["topic"],
            "tags": list(note["tags"]),
            "source": "手写",
            "date": datetime.now(UTC).strftime("%Y-%m-%d"),
        }
        atomic_write_text(full, _frontmatter(meta) + f"# {note['title']}\n\n{note['body'].strip()}\n")
        note_paths.append(rel)

    survey_paths: list[str] = []
    for leaf, body in DEMO_SURVEYS.items():
        rel = f"wiki/{leaf}_综述.md"
        full = workspace_path / rel
        full.parent.mkdir(parents=True, exist_ok=True)
        meta = {"topic": leaf, "type": "survey", "tags": [leaf]}
        atomic_write_text(full, _frontmatter(meta) + body.strip() + "\n")
        survey_paths.append(rel)

    from sidecar.schema_manager import save_schema_options
    from sidecar.wiki_utils import sync_wiki_with_files
    from sidecar.workspace_rules import save_workspace_rules_options

    save_schema_options(
        {"max_topic_depth": 3, "auto_update_survey": True, "survey_at_level": 2},
        str(workspace_path),
    )
    save_workspace_rules_options(
        {"max_topic_depth": 3, "auto_update_survey": True, "survey_at_level": 2},
        str(workspace_path),
    )
    sync_result = sync_wiki_with_files()

    marker = {
        "version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
        "notes": note_paths,
        "surveys": survey_paths,
        "questions": DEMO_QUESTIONS,
    }
    marker_path = _demo_marker_path(workspace_path)
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(marker_path, json.dumps(marker, ensure_ascii=False, indent=2) + "\n")

    return {
        "workspace": str(workspace_path),
        "notes": len(note_paths),
        "surveys": len(survey_paths),
        "wiki": sync_result,
        "questions": DEMO_QUESTIONS,
    }


def apply_demo_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """把 demo 增强开关写入 config.json，同时更新当前进程内存配置。"""
    path = Path(config_path) if config_path else Path(PROJECT_CONFIG_PATH)
    data: dict[str, Any] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, json.JSONDecodeError):
            data = {}
    previous = {key: data.get(key) for key in DEMO_CONFIG}
    data.update(DEMO_CONFIG)
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", mkdir_parents=True)
    for key, value in DEMO_CONFIG.items():
        setattr(config, key, value)
    return {"path": str(path), "changed": {k: {"before": previous[k], "after": v} for k, v in DEMO_CONFIG.items()}}


def _progress_printer(prefix: str):
    last = {"key": None}

    def _callback(current: int, total: int, message: str) -> None:
        key = (message, current == 0, current >= total)
        if key == last["key"]:
            return
        last["key"] = key
        print(f"[{prefix}] {current}/{total} {message}", flush=True)

    return _callback


def build_rag_index(workspace: str | Path) -> dict[str, Any]:
    from sidecar.rag.retriever import rebuild_index

    result = rebuild_index(
        progress_callback=_progress_printer("index"),
        force_full=True,
        workspace=str(workspace),
    )
    if not result.get("success"):
        raise RuntimeError(f"RAG 索引构建失败：{result.get('message')}")
    return result


def run_semantic_compile(workspace: str | Path) -> dict[str, Any]:
    from sidecar.semantic.compiler import compile_semantic_batch
    from sidecar.semantic.object_wiki import materialize_object_collection
    from sidecar.semantic.store import SemanticStore
    from sidecar.semantic.topic_state import materialize_topic_state
    from sidecar.semantic.wiki import materialize_topic_wiki_page
    from sidecar.wiki_utils import sync_semantic_links

    from utils.note_scanner import iter_note_files

    workspace_path = Path(workspace)
    config.workspace_path = str(workspace_path)
    store = SemanticStore(workspace_path)
    store.initialize()
    paths = sorted(iter_note_files(workspace_path))
    removed_topics = store.purge_missing_documents(keep_paths=paths)
    stats = compile_semantic_batch(workspace_path, paths, progress_cb=_progress_printer("semantic"))

    topics = set(stats.get("affected_topics") or []) | set(stats.get("topics") or []) | set(removed_topics)
    for topic in sorted(topics):
        materialize_topic_state(store, topic)
        materialize_topic_wiki_page(store, topic)
    for kind in ("entity", "concept"):
        materialize_object_collection(store, kind)
    sync_semantic_links(str(workspace_path))

    return stats


def warm_models() -> dict[str, Any]:
    from sidecar.rag.embedder import encode_query
    from sidecar.rag.reranker import get_reranker, score_documents

    encode_query("RAG 检索模型预热")
    reranker = get_reranker()
    if reranker is not None:
        score_documents(reranker, "RAG 检索模型预热", ["RAG 使用向量检索。"])
    return {"embedder": True, "reranker": reranker is not None}


def retrieval_smoke_test(workspace: str | Path) -> dict[str, Any]:
    from sidecar.rag.retriever import retrieve

    config.workspace_path = str(Path(workspace))
    question = DEMO_QUESTIONS[0]["question"]
    result = retrieve(question)
    results = result.get("results") or []
    return {
        "question": question,
        "count": len(results),
        "top_paths": [item.get("file_path") for item in results[:3]],
        "debug": result.get("retrieval_debug") or {},
    }


def mark_ingest_complete(workspace: str | Path, stats: dict[str, Any] | None = None) -> None:
    """写入完成态与文件指纹，避免应用启动后重复跑自动化流水线。"""
    from sidecar.ingest_state import (
        _save_fingerprint,
        _workspace_file_fingerprint,
        save_ingest_state,
    )

    config.workspace_path = str(Path(workspace))
    now = time.time()
    payload = {
        "status": "complete",
        "mode": "full",
        "stage": "sync",
        "started_at": now,
        "finished_at": now,
        "last_complete_at": now,
        "completed_stages": [],
        "stats": stats or {},
    }
    save_ingest_state(payload)
    _save_fingerprint(str(workspace), _workspace_file_fingerprint(str(workspace)))


def activate_workspace(workspace: str | Path) -> tuple[bool, str]:
    workspace_path = Path(workspace).expanduser().resolve()
    _saved, existing = workspace_manager.load_workspace()
    extra = {k: v for k, v in existing.items() if k not in ("workspace_path", "last_opened_at", "version")}
    extra["onboarding_done"] = True
    return workspace_manager.save_workspace(str(workspace_path), additional_data=extra)


def _print_questions(questions: Iterable[dict[str, Any]]) -> None:
    print("\n推荐演示问题：")
    for idx, item in enumerate(questions, 1):
        print(f"  {idx}. [{item.get('shape', '问答')}] {item['question']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="准备 NoteAI 演示工作区")
    parser.add_argument("--workspace", default=DEFAULT_WORKSPACE, help=f"演示工作区路径（默认 {DEFAULT_WORKSPACE}）")
    parser.add_argument("--reset", action="store_true", help="重建已存在的 demo 工作区（仅清理带 demo 标记的目录）")
    parser.add_argument("--demo-config", action="store_true", help="写入 demo 增强配置（开启图谱扩展/关系路径）")
    parser.add_argument("--activate", action="store_true", help="把该工作区设为当前工作区并标记引导完成")
    parser.add_argument("--skip-index", action="store_true", help="跳过 RAG 索引构建（离线调试用）")
    parser.add_argument("--skip-semantic", action="store_true", help="跳过语义抽取（离线调试用）")
    parser.add_argument("--no-prewarm", action="store_true", help="跳过检索模型预热")
    args = parser.parse_args(argv)

    workspace = Path(args.workspace).expanduser().resolve()

    if args.demo_config:
        info = apply_demo_config()
        changed = ", ".join(f"{key}={item['after']}" for key, item in info["changed"].items())
        print(f"已写入 demo 配置：{info['path']}\n  {changed}")

    print(f"生成演示工作区：{workspace}")
    written = write_demo_workspace(workspace, reset=args.reset)
    print(
        f"  Notes: {written['notes']} 篇，主题综述: {written['surveys']} 篇，WIKI: {written['wiki'].get('topics', 0)} 个主题"
    )

    semantic_stats: dict[str, Any] = {}
    if not args.skip_semantic:
        from utils.llm_utils import check_api_config

        ready, message = check_api_config()
        if not ready:
            print(f"语义抽取无法进行：{message}", file=sys.stderr)
            print("请先在应用「设置 → 模型」配置 API Key，或加 --skip-semantic 跳过语义编译。", file=sys.stderr)
            return 1
        print("开始语义全库编译（调用 LLM 抽取实体/概念/关系）…")
        semantic_stats = run_semantic_compile(workspace)
        print(
            "  语义编译完成："
            f"{semantic_stats.get('documents', 0)} 篇 / {semantic_stats.get('blocks', 0)} 块，"
            f"失败块 {semantic_stats.get('failed_blocks', 0)}，待抽取文档 {semantic_stats.get('pending_documents', 0)}"
        )
        if semantic_stats.get("pending_documents") or semantic_stats.get("failed_blocks"):
            print(f"  存在未完成抽取：{semantic_stats.get('failures', [])[:3]}", file=sys.stderr)
            return 1

    index_result: dict[str, Any] = {}
    if not args.skip_index:
        print("开始构建 RAG 索引（首次会下载/加载 Embedding 模型）…")
        index_result = build_rag_index(workspace)
        print(f"  RAG 索引完成：{index_result.get('chunk_count', 0)} chunks")

    if not args.no_prewarm and not args.skip_index:
        print("预热检索模型与重排序模型…")
        try:
            warm = warm_models()
            print(f"  Embedding 就绪，Reranker 就绪={warm['reranker']}")
        except Exception as exc:
            print(f"  模型预热失败（演示前请排查）：{exc}", file=sys.stderr)
            return 1
        smoke = retrieval_smoke_test(workspace)
        print(f"  检索冒烟：{smoke['count']} 条结果，Top: {smoke['top_paths'][:2]}")

    mark_ingest_complete(
        workspace,
        {
            "demo_seed": True,
            "semantic_documents": semantic_stats.get("documents", 0),
            "semantic_blocks": semantic_stats.get("blocks", 0),
            "semantic_extracted_blocks": semantic_stats.get("extracted_blocks", 0),
            "indexed_files": written["notes"],
        },
    )

    if args.activate:
        ok, message = activate_workspace(workspace)
        print(f"{'已激活演示工作区' if ok else '激活失败'}：{message}")

    _print_questions(DEMO_QUESTIONS)
    print("\n下一步：")
    print(f"  uv run python scripts/demo_verify.py --workspace {workspace}")
    if not args.activate:
        print("  （应用内手动打开该工作区，或重新加 --activate 运行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
