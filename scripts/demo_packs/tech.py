"""科技/知识工程演示 pack：沿用原有 18 篇演示笔记与 6 篇主题综述。

本模块是纯数据，不导入项目代码，便于复制为新的金融投研 pack。
"""

from __future__ import annotations

from typing import Any

NAME = "tech"
DESCRIPTION = "大模型技术 / 知识工程 / 智能体架构（原有默认演示数据）"

# 演示配置预设：只改 demo 相关键，保留用户其它设置。
CONFIG_OVERRIDES: dict[str, Any] = {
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
NOTES: list[dict[str, Any]] = [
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

SURVEYS: dict[str, str] = {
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

QUESTIONS: list[dict[str, Any]] = [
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
