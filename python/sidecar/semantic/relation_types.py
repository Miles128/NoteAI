"""语义关系类型的单一事实源（PRD §10.3，固定 14 类）。

抽取提示词、落库校验与查询闸门都从这里取类型集合，禁止各处再写死字符串。
新增类型必须同时合并或删除一条既有类型，保持总量不变。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class RelationType:
    """一类语义边的定义。

    tier/origin 表示主要写入来源：rule（规则派生）、llm（LLM 抽取）、
    manual（人工或高置信候选）。pending 表示默认以待确认状态写入。
    """

    code: str
    label: str
    dimension: str
    directed: bool
    transitive: bool
    tier: str
    pending: bool = False
    neighbor: bool = True
    shortest_path: bool = True
    rag_evidence: bool = False


RELATION_TYPES: tuple[RelationType, ...] = (
    # ---- LLM 抽取（前 8 类）----
    RelationType("IS_A", "属于", "层级", True, True, "llm"),
    RelationType("PART_OF", "组成", "层级", True, True, "llm"),
    RelationType("USES", "使用", "功能", True, False, "llm"),
    RelationType("APPLIES_TO", "适用于", "功能", True, False, "llm"),
    RelationType("DERIVES_FROM", "源自", "演化", True, False, "llm"),
    RelationType("PRECEDES", "先于", "时序", True, False, "llm"),
    RelationType("REQUIRES", "需要", "功能", True, False, "llm"),
    RelationType("CAUSES", "导致", "时序", True, False, "llm", pending=True),
    # ---- 人工 / 合并流程 ----
    RelationType("SAME_AS", "同一对象", "演化", False, False, "manual", shortest_path=False),
    RelationType("COMPARES_WITH", "对比", "对比", False, False, "manual", shortest_path=False),
    RelationType("CONTRADICTS", "冲突", "对比", False, False, "manual", shortest_path=False),
    RelationType("SUPPORTS", "支持", "对比", True, False, "manual", shortest_path=False),
    # ---- 规则派生 ----
    RelationType("MENTIONED_IN", "出现于", "结构", True, False, "rule", rag_evidence=True),
    RelationType("RELATED_TO", "相关", "结构", False, False, "rule", shortest_path=False),
)

RELATION_TYPE_CODES: frozenset[str] = frozenset(item.code for item in RELATION_TYPES)
RELATION_TYPE_LABELS: dict[str, str] = {item.code: item.label for item in RELATION_TYPES}

# LLM 抽取允许的 8 类（同一 Block 内已抽取对象之间）。
LLM_RELATION_TYPES: frozenset[str] = frozenset(item.code for item in RELATION_TYPES if item.tier == "llm")
# 对称关系只存一份（source_id < target_id），查询时双向展开。
SYMMETRIC_RELATION_TYPES: frozenset[str] = frozenset(item.code for item in RELATION_TYPES if not item.directed)
# 默认以 pending 写入、需人工确认后生效的关系。
PENDING_RELATION_TYPES: frozenset[str] = frozenset(item.code for item in RELATION_TYPES if item.pending)
# 两节点最短路可用的关系（排除兜底与人工判定类）。
SHORTEST_PATH_RELATION_TYPES: frozenset[str] = frozenset(item.code for item in RELATION_TYPES if item.shortest_path)
# 传递闭包只沿层级关系（IS_A / PART_OF）展开。
CLOSURE_RELATION_TYPES: frozenset[str] = frozenset(item.code for item in RELATION_TYPES if item.transitive)
# RAG 证据扩展：MENTIONED_IN + active 的 LLM 抽取关系。
RAG_EVIDENCE_RELATION_TYPES: frozenset[str] = frozenset(
    item.code for item in RELATION_TYPES if item.rag_evidence or item.tier == "llm"
)

# RELATED_TO 占全部边的比例上限，超过即告警（PRD §10.3 查询闸门）。
RELATED_TO_RATIO_LIMIT = 0.20


def describe_relation_types() -> list[dict]:
    """序列化为前端可用的类型清单（只读 RPC 载荷）。"""
    return [asdict(item) for item in RELATION_TYPES]
