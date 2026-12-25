"""Runtime RAG retrieval settings read from AppConfig."""

from __future__ import annotations

from urllib.parse import urlparse

from config import config

DEFAULT_TOP_K = 5
# 召回深度只有这一段真正改变检索候选数：候选数 = top_k * 3，并被夹在 [12, 24]
# （retriever._retrieve），所以 1-3 全等于 12、9 以上全等于 24。
MIN_TOP_K = 4
MAX_TOP_K = 8
DEFAULT_HYDE_THRESHOLD = 0.33
DEFAULT_RERANK_SKIP_SCORE = 0.75
DEFAULT_DENSE_WEIGHT = 0.7
# INT8 量化 ONNX（Xenova/bge-reranker-base，约 280MB），中英都可用；不下载 1GB fp32。
RERANK_MODEL_NAME = "Xenova/bge-reranker-base"
RERANK_MODEL_FILE = "onnx/model_quantized.onnx"
# 精排器（约 500MB 常驻）空闲这么久后卸载，下一次使用再加载。
RERANK_IDLE_UNLOAD_SECONDS = 600
# 向量模型（约 150MB 常驻）同理，按需加载、空闲卸载。
EMBED_IDLE_UNLOAD_SECONDS = 600


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def top_k() -> int:
    try:
        raw = int(getattr(config, "rag_top_k", DEFAULT_TOP_K))
    except (TypeError, ValueError):
        raw = DEFAULT_TOP_K
    return int(_clamp(float(raw), float(MIN_TOP_K), float(MAX_TOP_K)))


def hyde_enabled() -> bool:
    return bool(getattr(config, "rag_hyde_enabled", True))


def web_search_enabled() -> bool:
    """知识问答是否补充联网搜索结果，默认关闭（由设置「联网 AI 搜索」开关显式开启）。"""
    return bool(getattr(config, "rag_web_search_enabled", False))


def answer_critic_enabled() -> bool:
    """回答阶段在线 critic 自修复是否开启，默认关闭（由设置开关显式开启）。"""
    return bool(getattr(config, "answer_eval_critic_enabled", False))


DEFAULT_WEB_SEARCH_TIMEOUT_SECONDS = 3.5


def web_search_timeout_seconds() -> float:
    """客户端联网抓取总预算（秒），夹在 [1.0, 12.0]，默认 3.5s。"""
    try:
        raw = float(getattr(config, "rag_web_search_timeout_seconds", DEFAULT_WEB_SEARCH_TIMEOUT_SECONDS))
    except (TypeError, ValueError):
        raw = DEFAULT_WEB_SEARCH_TIMEOUT_SECONDS
    return _clamp(raw, 1.0, 12.0)


# 2026-12-24 对 api.deepseek.com 实测：以下模型名声明 deepseek_web_search 均返回 HTTP 200。
# deepseek-chat / deepseek-reasoner / deepseek-v4-flash(-vision-exp) 为兼容别名，同样由 Flash 系列承接；
# deepseek-v4-pro 实测 HTTP 400 明确拒绝（服务端报错要求改用 deepseek-flash），不在白名单、回退客户端抓取。
_DEEPSEEK_SERVER_SEARCH_MODELS = frozenset(
    {
        "deepseek-flash",
        "deepseek-v4-flash",
        "deepseek-v4-flash-vision-exp",
        "deepseek-chat",
        "deepseek-reasoner",
    }
)


def deepseek_web_search_available() -> bool:
    """当前配置是否可用 DeepSeek 官方服务端联网工具（与问答总开关无关）。"""
    if not str(getattr(config, "api_key", "") or "").strip():
        return False
    api_base = str(getattr(config, "api_base", "") or "").strip()
    if not api_base:
        return False
    try:
        parsed = urlparse(api_base if "://" in api_base else f"https://{api_base}")
        host = (parsed.hostname or "").lower()
    except ValueError:
        return False
    if host != "api.deepseek.com":
        return False
    model = str(getattr(config, "model_name", "") or "").strip().lower()
    return model in _DEEPSEEK_SERVER_SEARCH_MODELS


def hyde_threshold() -> float:
    try:
        raw = float(getattr(config, "rag_hyde_threshold", DEFAULT_HYDE_THRESHOLD))
    except (TypeError, ValueError):
        raw = DEFAULT_HYDE_THRESHOLD
    return _clamp(raw, 0.0, 1.0)


def rerank_enabled() -> bool:
    return bool(getattr(config, "rag_rerank_enabled", True))


def rerank_skip_score() -> float:
    try:
        raw = float(getattr(config, "rag_rerank_skip_score", DEFAULT_RERANK_SKIP_SCORE))
    except (TypeError, ValueError):
        raw = DEFAULT_RERANK_SKIP_SCORE
    return _clamp(raw, 0.0, 1.0)


def hybrid_weights() -> tuple[float, float]:
    try:
        dense = float(getattr(config, "rag_dense_weight", DEFAULT_DENSE_WEIGHT))
    except (TypeError, ValueError):
        dense = DEFAULT_DENSE_WEIGHT
    dense = _clamp(dense, 0.0, 1.0)
    return dense, 1.0 - dense


LIGHTRAG_MODES = ("off", "chunks", "graph")


def lightrag_mode() -> str:
    """LightRAG 召回模式；非法值一律按 off 处理。"""
    raw = str(getattr(config, "rag_lightrag_mode", "off") or "off").strip().lower()
    return raw if raw in LIGHTRAG_MODES else "off"


def lightrag_enabled() -> bool:
    return lightrag_mode() != "off"


def graph_expand_enabled() -> bool:
    """语义图谱扩展召回开关（Stage B），默认关闭。"""
    return bool(getattr(config, "rag_semantic_expand", False))
