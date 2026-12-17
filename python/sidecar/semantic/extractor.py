"""Schema-constrained semantic extraction with evidence validation."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime

from prompts import (
    SEMANTIC_BATCH_EXTRACT_PROMPT,
    SEMANTIC_EXTRACT_PROMPT,
    SEMANTIC_OBJECT_NAME_RULES,
    SEMANTIC_RELATION_RULES,
    SEMANTIC_REPAIR_SUFFIX,
)
from sidecar.semantic.english_common_words import _COMMON_ENGLISH_WORDS
from sidecar.semantic.ids import content_hash, normalize_text, stable_id
from sidecar.semantic.relation_types import LLM_RELATION_TYPES
from sidecar.semantic.store import SemanticStore

PROMPT_VERSION = 12
# Prompt-level gate, applied BEFORE the LLM generates: noise patterns and
# variant-spelling dedup rules are spelled out so the model never emits them
# in the first place. validate_extraction below remains the hard fallback.
_OBJECT_NAME_RULES = SEMANTIC_OBJECT_NAME_RULES
_RELATION_RULES = SEMANTIC_RELATION_RULES
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
_ENTITY_TYPES = {"person", "organization", "product", "model", "protocol", "artifact", "other"}
_BATCH_MAX_BLOCKS = 8
_BATCH_MAX_CHARS = 12_000
_MAX_RELATIONS_PER_BLOCK = 8
_SQLITE_LOCK_RETRIES = 4
_SQLITE_LOCK_RETRY_DELAY = 0.05

# 噪声对象名确定性过滤：拦截把文件名、章节标题、纯符号/数字等抽成实体/概念。
_FILE_SUFFIX_RE = re.compile(
    r"\.(?:md|markdown|txt|docx?|pdf|pptx?|xlsx?|yaml|yml|json|csv|py|js|ts|jsx|tsx|css|html?|sql|sh|toml|ini|cfg)$",
    re.IGNORECASE,
)
_VERSION_RE = re.compile(r"^\d+(?:\.\d+){1,3}(?:[-+][a-z0-9.-]+)?$", re.IGNORECASE)
# 文件/章节序号前缀（00_、01-、1.2_）：NoteAI 文件名规范 ``00_xxx.md`` 的头部。
_HEADING_NUMBER_RE = re.compile(r"^\d+(?:[._-]\d+)*[._-]")
# 多对象合并名：LLM 常把多个实体拼成一个（斜杠/全角斜杠/顿号分隔），如 ``GPT-4o/5``、
# ``华佗（华为）/ 润达医疗大模型``、``创客贴/来画/水母智能/Nui``。
_SEPARATOR_MERGE_RE = re.compile(r"[/、／]")
# 域名/网址样式（learnprompting.org、openai.com）：顶级域至少两个字母，
# 排除 ``Qwen2.5``、``GLM 5.2`` 这类带版本号的模型名。
_DOMAIN_RE = re.compile(r"^[\w-]+\.[a-zA-Z]{2,}$")
# 隐藏文件/目录样式（.env、.gitignore、.claude）：第二字符小写或数字；
# ``.NET``、``.NET Core`` 这类大写产品名不匹配，予以放行。
_DOTFILE_RE = re.compile(r"^\.[a-z0-9][\w.-]*$")
# MCP/工具引用语法（@file、@folder、@tool、@git）：LLM 把代码注释/提示词里的
# 引用记号当成了对象名。
_AT_REFERENCE_RE = re.compile(r"^@[\w-]+")
# 全大写+下划线环境变量/配置键（AGENT_TRIGGERS、API_KEY）：不是实体。
# 必须包含下划线，避免误杀 RAG、BM25 这类全大写缩写。
_UPPER_UNDERSCORE_RE = re.compile(r"^[A-Z][A-Z0-9_]*_[A-Z0-9_]+$")
# 数字+单位开头（200K token、8GB显存）：量纲描述不是实体。
# 要求数字后紧跟 K/M/B 单位字母，避免误杀 36 氪、11 Labs 这类专名。
_NUMERIC_PREFIX_RE = re.compile(r"^\d+[KMBkmb]+\s|^\d+\s*[×xX*]\s*\d")
# 中文量纲开头（200 份 JD、420亿美元、500+ 项目）：数量短语不是对象名。
# 单位词限定 个/份/篇/亿/万/+/%，避免误杀 36 氪、11 Labs、3Blue1Brown。
_QUANTITY_PREFIX_RE = re.compile(r"^\d+\s*[个份篇亿万+%]")
# HTTP 状态码（200 OK、404 找不到、503 服务不可用）：被 LLM 当成"协议实体"。
# 词表限定状态词/中文状态描述，避免误杀 360 安全卫士、101 大厦 这类 3 位数字专名。
_HTTP_STATUS_RE = re.compile(
    r"^[1-5]\d\d[\s\u4e00-\u9fffA-Za-z]*?"
    r"(?:OK|Created|Accepted|Moved|Found|Bad\s?Request|Unauthorized|Forbidden|Not\s?Found|"
    r"服务器|请求|错误|没登录|没权限|找不到|搬家|跳转|网关|炸了|服务不可用|响应超时)",
    re.IGNORECASE,
)
# 引文/论文标题（Rumelhart et al. (1986)、Andrej Karpathy. A Recipe (2019)）：
# 含 et al、作者名+年份、末尾/括号年份引注都是引用格式，不是知识对象。
# 括号年份命中时若同名主体对象存在（如 Batch Normalization（2015）），
# 杀注解变体正确；主体缺失的论文标题（Emergent Abilities of LLMs）也按噪音处理。
_CITATION_RE = re.compile(
    r"et al\.|,\s*[A-Z][a-z]+(?:\s*&\s*[A-Z][a-z]+)*\s*[（(](?:19|20)\d{2}[)）]|"
    r"[（(](?:19|20)\d{2}[)）]\s*$|(?:19|20)\d{2}\s*$",
    re.IGNORECASE,
)
# 随机混合码（5038HVQRHO、AEARMS3JN0、S9XTOGN1W1）：全大写数字 8+ 位且含数字。
# 纯字母缩写（REINFORCE、RAG、BM25）不含数字不命中；大小写混合（3Blue1Brown）不命中。
_RANDOM_CODE_RE = re.compile(r"^[A-Z0-9]{8,}$")

# 全小写英文词（3-12 字母）：普通英文常用词门禁。
_LOWERCASE_WORD_RE = re.compile(r"^[a-z]{3,12}$")

# 英文常用词黑名单（基础词 + 高频屈折形态）：普通名词/动词/形容词/副词、
# 功能词与技术泛词（data/model/system）在语义库里几乎不可能是具名对象。
# 词表来自 Google Trillion Word Corpus 词频表前 3000 词（english_common_words.py），
# 收录词干与常见 -s/-ed/-ing/-er 形态；弱词干兜底见 _is_common_english_word。

# 英文专名白名单（规则预设）：知名库/工具/框架/算法/平台/算子名，全小写且
# 不在常用词表内。命中白名单的对象名不被常用词门禁拦截。
_ALLOWED_ENGLISH_OBJECT_NAMES = frozenset(
    [
        "aider",
        "bcrypt",
        "checkpointer",
        "curl",
        "dotenv",
        "esbuild",
        "goose",
        "helmet",
        "jieba",
        "lucia",
        "matplotlib",
        "morgan",
        "npm",
        "numpy",
        "nvm",
        "openpyxl",
        "pandas",
        "pgvector",
        "pino",
        "pnpm",
        "postgres",
        "puppeteer",
        "pyenv",
        "pyqlib",
        "ripgrep",
        "seccomp",
        "stdio",
        "tiktoken",
        "uvicorn",
        "yarn",
        "yfinance",
        "grad",
        "tanh",
        "vmap",
        "pmap",
        "jit",
        "localhost",
        "fastapi",
        "flask",
        "django",
        "pytorch",
        "tensorflow",
        "redis",
        "kafka",
        "mysql",
        "sqlite",
        "python",
        "node",
        "docker",
        "git",
        "rust",
        "java",
        "golang",
        "postgresql",
        "mongodb",
        "elasticsearch",
        "chromadb",
        "vectorstore",
        "pandas",
        "numpy",
        "matplotlib",
        "scipy",
        "pillow",
        "ffmpeg",
        "gunicorn",
        "uvicorn",
        "celery",
        "sqlalchemy",
        "requests",
        "asyncio",
        "pytest",
        "prefect",
        "airflow",
        "dbt",
        "terraform",
        "ansible",
        "kubernetes",
        "prometheus",
        "grafana",
        "okta",
        "auth0",
        "sentry",
        "newrelic",
        "datadog",
    ]
)


def _is_common_english_word(name: str) -> bool:
    """True if a lowercase word is a common English word (direct or weak-stem
    match, e.g. ``managed`` → ``manage``, ``bundled`` → ``bundle``)."""
    if name in _COMMON_ENGLISH_WORDS:
        return True
    for suffix in ("ing", "ed", "er", "ies", "es", "s"):
        if len(name) > len(suffix) + 3 and name.endswith(suffix):
            stem = name[: -len(suffix)]
            if stem in _COMMON_ENGLISH_WORDS or stem + "e" in _COMMON_ENGLISH_WORDS:
                return True
    return False


# 长句含中文标点（3步申请，24小时放款）：广告/流程描述被当成概念。
_LONG_SENTENCE_RE = re.compile(r"[，。；、！？]")


# 文章标题/资料名特征：LLM 经常把文档标题、专栏名抽成对象。
_TITLE_MARKER_RE = re.compile(
    r"(?:报告|指南|路线图|全景|速成|学习笔记|白皮书|专栏|合集|面试题|实践指南|入门教程|官方文档|源码解析|全梳理|知识体系全梳理)",
    re.IGNORECASE,
)


def _is_noise_object_name(name: str) -> bool:
    """Return True for names that are almost certainly not a real entity/concept.

    Deterministic gate on top of the LLM schema: file names, heading-like names,
    pure symbols/digits, flag-style tokens (``--ar``), merged multi-object names
    (``A/B``), and domain names must never become semantic objects.  Keeps valid
    short names (e.g. ``RAG``, ``模型``), versioned model names (``GLM 5.2``)
    and capitalised product names (``.NET``).
    """
    if not name or len(name) < 2:
        return True
    stripped = name.strip()
    if stripped != name:
        return True  # 首尾空白说明抽取拼接了原文以外的内容
    if name.endswith((".", "-", "_")):
        return True
    if name.startswith("."):
        if _DOTFILE_RE.match(name):
            return True  # .env、.gitignore、.claude 这类隐藏文件/目录
    elif name.startswith(("-", "_", "--")):
        return True  # --ar、-s、_private 这类标志/临时命名
    if _AT_REFERENCE_RE.match(name):
        return True  # @file、@tool 这类 MCP/工具引用语法
    if _UPPER_UNDERSCORE_RE.fullmatch(name):
        return True  # AGENT_TRIGGERS 这类环境变量/配置键
    if _NUMERIC_PREFIX_RE.match(name):
        return True  # 200K token、8GB显存、3×3网格 这类量纲描述
    if _QUANTITY_PREFIX_RE.match(name):
        return True  # 200 份 JD、420亿美元、500+ 项目 这类数量短语
    if _HTTP_STATUS_RE.match(name):
        return True  # 200 OK、404 找不到、503 服务不可用 这类 HTTP 状态码
    if _CITATION_RE.search(name):
        return True  # Rumelhart et al. (1986)、Andrej Karpathy. A Recipe (2019) 这类引文
    if _RANDOM_CODE_RE.match(name) and any(c.isdigit() for c in name):
        return True  # 5038HVQRHO、AEARMS3JN0 这类随机混合码
    if _LOWERCASE_WORD_RE.match(name):
        # 普通英文常用词门禁：白名单（知名库/工具/算子名）放行，
        # 黑名单（常用词/技术泛词/屈折形态）一律拒绝。
        if name in _ALLOWED_ENGLISH_OBJECT_NAMES:
            pass
        elif _is_common_english_word(name):
            return True
    if len(name) > 20 and _LONG_SENTENCE_RE.search(name):
        return True  # 长句含中文标点：广告/流程描述被当成对象
    if _TITLE_MARKER_RE.search(name):
        return True  # 文章标题/资料名：xxx报告/指南/路线图/速成/CSDN
    if _FILE_SUFFIX_RE.search(name):
        return True
    if _VERSION_RE.fullmatch(name):
        return True
    if _HEADING_NUMBER_RE.match(name):
        return True  # ``06_四阶十二步法``、``01-基础`` 这类文件名/序号标题
    if _SEPARATOR_MERGE_RE.search(name):
        return True  # 斜杠/顿号分隔的多个对象被 LLM 合并成了一个名字
    if _DOMAIN_RE.fullmatch(name):
        return True  # ``learnprompting.org`` 域名不是实体
    if not any(ch.isalpha() for ch in name):
        return True  # 纯数字/符号/版本号（isalpha 覆盖中文）
    return False


class ExtractionValidationError(ValueError):
    pass


def _bounded_confidence(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ExtractionValidationError("confidence 必须是数字") from exc
    if not 0 <= number <= 1:
        raise ExtractionValidationError("confidence 必须在 0 到 1 之间")
    return number


def parse_extraction_json(raw: str) -> dict:
    text = _FENCE.sub("", raw.strip()).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ExtractionValidationError(f"LLM 输出不是合法 JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ExtractionValidationError("LLM 输出根节点必须是对象")
    return data


def _retry_sqlite_lock(operation: Callable[[], object]) -> object:
    """Retry a short semantic write only when SQLite reports lock contention."""
    for attempt in range(_SQLITE_LOCK_RETRIES):
        try:
            return operation()
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt == _SQLITE_LOCK_RETRIES - 1:
                raise
            time.sleep(_SQLITE_LOCK_RETRY_DELAY * (2**attempt))
    raise AssertionError("unreachable")


def _count_rejection(rejections: dict[str, int] | None, key: str) -> None:
    if rejections is not None:
        rejections[key] = rejections.get(key, 0) + 1


def validate_extraction(
    data: dict,
    *,
    block_id: str,
    block_content: str,
    block_type: str = "paragraph",
    rejections: dict[str, int] | None = None,
) -> dict:
    """Validate and canonicalize one block extraction.

    ``rejections`` collects per-rule drop counts for diagnostics.
    """
    result: dict[str, list[dict]] = {"concepts": [], "entities": [], "relations": []}

    for item in data.get("concepts", []):
        if not isinstance(item, dict):
            raise ExtractionValidationError("concepts 元素必须是对象")
        name = normalize_text(str(item.get("name") or ""))
        if not name:
            raise ExtractionValidationError("concept 缺少 name")
        if _is_noise_object_name(name):
            continue
        result["concepts"].append(
            {
                "id": stable_id("con", name.casefold()),
                "canonical_name": name,
                "description": normalize_text(str(item.get("description") or "")),
                "confidence": _bounded_confidence(item.get("confidence", 0.5)),
            }
        )

    for item in data.get("entities", []):
        if not isinstance(item, dict):
            raise ExtractionValidationError("entities 元素必须是对象")
        name = normalize_text(str(item.get("name") or ""))
        entity_type = normalize_text(str(item.get("type") or "other")).lower()
        if not name:
            raise ExtractionValidationError("entity 缺少 name")
        if entity_type not in _ENTITY_TYPES:
            # 非法类型降级为 other 并计数，而不是炸掉整块：与 claims 的
            # 单条拒绝哲学一致（一个坏候选不能丢弃同块其他有效对象）。
            entity_type = "other"
            if rejections is not None:
                rejections["entities_type_fallback"] = rejections.get("entities_type_fallback", 0) + 1
        if _is_noise_object_name(name):
            continue
        result["entities"].append(
            {
                # ID 只按名称生成，不包含 entity_type，确保同名实体合并为一个
                "id": stable_id("ent", name.casefold()),
                "canonical_name": name,
                "entity_type": entity_type,
                "description": normalize_text(str(item.get("description") or "")),
                "confidence": _bounded_confidence(item.get("confidence", 0.5)),
            }
        )

    # 关系校验（PRD §10.3 写入分级）：只接受 8 类 LLM 关系、端点必须是
    # 同一 Block 内已通过噪声门禁的对象、evidence 必须是原文子串，
    # 单 Block 上限 8 条。任一条件不满足只丢弃该条边，不炸整块。
    known_names = {
        obj["canonical_name"].casefold() for obj in [*result["concepts"], *result["entities"]]
    }
    compact_source = "".join(block_content.split())
    raw_relations = data.get("relations") or []
    if not isinstance(raw_relations, list):
        raise ExtractionValidationError("relations 必须是数组")
    seen: set[tuple[str, str, str]] = set()
    for item in raw_relations:
        if not isinstance(item, dict):
            raise ExtractionValidationError("relations 元素必须是对象")
        source_name = normalize_text(str(item.get("source") or ""))
        target_name = normalize_text(str(item.get("target") or ""))
        relation_type = normalize_text(str(item.get("relation") or "")).upper()
        evidence = normalize_text(str(item.get("evidence") or ""))
        if not source_name or not target_name:
            raise ExtractionValidationError("relation 缺少 source/target")
        if relation_type not in LLM_RELATION_TYPES:
            _count_rejection(rejections, "relations_type_rejected")
            continue
        source_key, target_key = source_name.casefold(), target_name.casefold()
        if source_key not in known_names or target_key not in known_names:
            _count_rejection(rejections, "relations_endpoint_rejected")
            continue
        if source_key == target_key:
            _count_rejection(rejections, "relations_self_rejected")
            continue
        if not evidence or "".join(evidence.split()) not in compact_source:
            _count_rejection(rejections, "relations_evidence_rejected")
            continue
        key = (source_key, relation_type, target_key)
        if key in seen:
            _count_rejection(rejections, "relations_duplicate_rejected")
            continue
        seen.add(key)
        result["relations"].append(
            {
                "source_name": source_name,
                "target_name": target_name,
                "relation_type": relation_type,
                "evidence_text": evidence,
                "confidence": _bounded_confidence(item.get("confidence", 0.6)),
            }
        )
    if len(result["relations"]) > _MAX_RELATIONS_PER_BLOCK:
        _count_rejection(rejections, "relations_overflow_rejected")
        result["relations"] = result["relations"][:_MAX_RELATIONS_PER_BLOCK]

    return result


def build_extraction_prompt(*, block_id: str, heading_path: str, content: str, block_type: str = "paragraph") -> str:
    return SEMANTIC_EXTRACT_PROMPT.format(
        block_id=block_id,
        block_type=block_type,
        heading_path=heading_path or "（无）",
        content=content,
        object_name_rules=_OBJECT_NAME_RULES,
        relation_rules=_RELATION_RULES,
    )


def build_repair_prompt(original_prompt: str, invalid_output: str, error: str) -> str:
    return f"""{original_prompt}

{SEMANTIC_REPAIR_SUFFIX.format(error=error, invalid_output=invalid_output[:6000])}"""


def build_batch_extraction_prompt(blocks: list[dict]) -> str:
    sources = []
    for block in blocks:
        sources.append(
            f"""<block id="{block["id"]}" type="{block["type"]}">
章节：{block["heading"] or "（无）"}
原文：
{block["content"]}
</block>"""
        )
    joined = "\n\n".join(sources)
    return SEMANTIC_BATCH_EXTRACT_PROMPT.format(
        blocks=joined,
        object_name_rules=_OBJECT_NAME_RULES,
        relation_rules=_RELATION_RULES,
    )


def validate_batch_extraction(
    data: dict, blocks: list[dict], rejections: dict[str, int] | None = None
) -> dict[str, dict]:
    raw_items = data.get("blocks")
    if not isinstance(raw_items, list):
        raise ExtractionValidationError("批量输出缺少 blocks 数组")
    expected = {block["id"]: block for block in blocks}
    actual: dict[str, dict] = {}
    for item in raw_items:
        if not isinstance(item, dict):
            raise ExtractionValidationError("blocks 元素必须是对象")
        block_id = str(item.get("block_id") or "")
        if block_id not in expected:
            raise ExtractionValidationError(f"未知 block_id: {block_id}")
        if block_id in actual:
            raise ExtractionValidationError(f"重复 block_id: {block_id}")
        actual[block_id] = validate_extraction(
            item,
            block_id=block_id,
            block_content=expected[block_id]["content"],
            block_type=expected[block_id]["type"],
            rejections=rejections,
        )
    missing = set(expected) - set(actual)
    if missing:
        raise ExtractionValidationError(f"批量输出遗漏 block_id: {', '.join(sorted(missing))}")
    return actual


def _group_extraction_blocks(blocks: list[dict]) -> list[list[dict]]:
    groups: list[list[dict]] = []
    current: list[dict] = []
    current_chars = 0
    for block in blocks:
        size = len(block["content"]) + len(block["heading"]) + 80
        if current and (len(current) >= _BATCH_MAX_BLOCKS or current_chars + size > _BATCH_MAX_CHARS):
            groups.append(current)
            current = []
            current_chars = 0
        current.append(block)
        current_chars += size
    if current:
        groups.append(current)
    return groups


def extract_document_semantics(
    store: SemanticStore,
    document_id: str,
    *,
    llm_call: Callable[[str], str] | None = None,
) -> dict:
    """Extract all pending blocks, degrading cleanly when no LLM is configured."""
    use_batch = llm_call is None
    if llm_call is None:
        from utils.llm_utils import call_llm_raw, check_api_config

        ready, message = check_api_config()
        if not ready:
            store.set_document_status(document_id, "pending_extraction")
            return {"success": True, "pending": True, "message": message, "extracted": 0, "failed": 0}

        def configured_llm_call(prompt: str) -> str:
            return call_llm_raw(prompt, temperature=0.1, max_tokens=6500)

        llm_call = configured_llm_call

    document = store.document_by_id(document_id)
    if document is None:
        raise ValueError(f"语义文档不存在: {document_id}")

    extracted = 0
    skipped = 0
    failures: list[dict] = []
    pending_blocks: list[dict] = []
    rejections: dict[str, int] = {}
    for stored_block in store.blocks_for_document(document_id):
        if store.extraction_is_current(stored_block["id"], stored_block["content_hash"], PROMPT_VERSION):
            skipped += 1
            continue
        pending_blocks.append(
            {
                "id": stored_block["id"],
                "hash": stored_block["content_hash"],
                "type": stored_block["block_type"],
                "heading": " > ".join(json.loads(stored_block["heading_path_json"])),
                "content": stored_block["content"],
            }
        )

    source_snapshot: list[tuple[int, int, str] | None] = [None]

    def source_is_current() -> bool:
        source = store.workspace / document["path"]
        if not source.is_file():
            return False
        stat = source.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = source_snapshot[0]
        if cached is not None and cached[:2] == stamp:
            return cached[2] == document["content_hash"]
        digest = content_hash(source.read_text(encoding="utf-8"))
        source_snapshot[0] = (*stamp, digest)
        return digest == document["content_hash"]

    def save_result(block: dict, parsed: dict, now: str) -> None:
        nonlocal extracted
        if not source_is_current():
            raise RuntimeError("源文件在语义抽取期间发生变化，已丢弃本次结果")
        _retry_sqlite_lock(
            lambda: store.save_block_extraction(
                block_id=block["id"],
                block_hash=block["hash"],
                prompt_version=PROMPT_VERSION,
                extracted_at=now,
                **parsed,
            )
        )
        extracted += 1

    def extract_single(block: dict) -> None:
        nonlocal failures
        now = datetime.now(UTC).isoformat()
        try:
            prompt = build_extraction_prompt(
                block_id=block["id"],
                heading_path=block["heading"],
                content=block["content"],
                block_type=block["type"],
            )
            raw = llm_call(prompt)
            try:
                parsed = validate_extraction(
                    parse_extraction_json(raw),
                    block_id=block["id"],
                    block_content=block["content"],
                    block_type=block["type"],
                    rejections=rejections,
                )
            except ExtractionValidationError as first_error:
                repaired = llm_call(build_repair_prompt(prompt, raw, str(first_error)))
                parsed = validate_extraction(
                    parse_extraction_json(repaired),
                    block_id=block["id"],
                    block_content=block["content"],
                    block_type=block["type"],
                    rejections=rejections,
                )
            save_result(block, parsed, now)
        except Exception as exc:
            error = str(exc)
            try:
                _retry_sqlite_lock(
                    lambda: store.mark_extraction_failed(block["id"], block["hash"], PROMPT_VERSION, now, error)
                )
            except Exception as marker_exc:
                error = f"{error}; 记录失败状态失败: {marker_exc}"
            failures.append({"block_id": block["id"], "error": error})

    if use_batch:
        for group in _group_extraction_blocks(pending_blocks):
            prompt = build_batch_extraction_prompt(group)
            try:
                raw = llm_call(prompt)
                try:
                    parsed_group = validate_batch_extraction(parse_extraction_json(raw), group, rejections=rejections)
                except ExtractionValidationError as first_error:
                    repaired = llm_call(build_repair_prompt(prompt, raw, str(first_error)))
                    parsed_group = validate_batch_extraction(
                        parse_extraction_json(repaired), group, rejections=rejections
                    )
                now = datetime.now(UTC).isoformat()
                for pending_block in group:
                    save_result(pending_block, parsed_group[pending_block["id"]], now)
            except Exception:
                # Preserve correctness over speed: a malformed batch falls back
                # to the established single-block validator and retry path.
                for pending_block in group:
                    extract_single(pending_block)
    else:
        for pending_block in pending_blocks:
            extract_single(pending_block)

    status = "semantic" if not failures else "partial"
    _retry_sqlite_lock(lambda: store.set_document_status(document_id, status))
    rejected_total = sum(rejections.values())
    if rejected_total:
        from utils.logger import logger

        logger.info(f"[semantic-extract] 文档 {document_id}: 拒绝 {rejected_total} 条对象候选 ({rejections})")
    return {
        "success": not failures,
        "pending": False,
        "extracted": extracted,
        "skipped": skipped,
        "failed": len(failures),
        "failures": failures,
    }
