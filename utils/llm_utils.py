"""LLM 调用相关的统一工具模块"""

import json
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypedDict

from utils.logger import logger


class APIConfigError(Exception):
    """API配置错误异常"""

    pass


class NetworkError(Exception):
    """网络连接错误异常"""

    pass


class LLMRateLimitError(Exception):
    """LLM 限流错误"""

    pass


# 全局信号量，限制并发 LLM 调用数（Semaphore 而非 BoundedSemaphore，
# 防止超时场景下后台线程释放时抛 ValueError 导致级联崩溃）
_LLM_SEMAPHORE = threading.Semaphore(4)

_LLM_EXECUTOR = None


class _LLMSlot:
    """LLM 并发槽位（_LLM_SEMAPHORE 的一个许可）的持有者，保证最多归还一次。

    流式调用超时时，后台线程可能永不退出（provider TCP 层挂死，而 stop 事件
    只在 chunk 之间检查），此时若槽位仅由后台线程的 finally 归还就会永久泄漏，
    累计耗尽全部槽位后整个进程的 AI 功能失效。因此允许调用线程在超时分支兜底
    归还，由本类去重，保证「谁归还、归还几次」始终收敛到一次。
    """

    __slots__ = ("_sem", "_lock", "_returned")

    def __init__(self, semaphore: threading.Semaphore):
        self._sem = semaphore
        self._lock = threading.Lock()
        self._returned = False

    def return_slot(self) -> None:
        with self._lock:
            if self._returned:
                return
            self._returned = True
        self._sem.release()


def _acquire_llm_slot(timeout: float = 60.0) -> _LLMSlot | None:
    """获取一个并发槽位；超时返回 None（由调用方决定报什么错）。"""
    if not _LLM_SEMAPHORE.acquire(timeout=timeout):
        return None
    return _LLMSlot(_LLM_SEMAPHORE)


class _StreamResult(TypedDict):
    text: str
    error: Exception | None
    done: bool
    started: bool


class StreamTimeoutError(RuntimeError):
    """LLM 流式调用超时。

    partial=True 表示已向客户端输出部分 token：此时若重试整条流，
    旧线程与新流 token 交错且重复计费，故标记 no_retry。
    """

    def __init__(self, message: str, *, partial: bool = False):
        super().__init__(message)
        self.partial = partial
        self.no_retry = partial


class StreamInterruptedError(RuntimeError):
    """流式输出向外部回调推送部分 token 后失败，整条流重试会重复推送，故 no_retry。"""

    def __init__(self, message: str, *, partial: bool = True):
        super().__init__(message)
        self.partial = partial
        self.no_retry = True


_EXECUTOR_LOCK = threading.Lock()


def _get_executor():
    global _LLM_EXECUTOR
    if _LLM_EXECUTOR is None:
        with _EXECUTOR_LOCK:
            if _LLM_EXECUTOR is None:
                _LLM_EXECUTOR = ThreadPoolExecutor(max_workers=4)
    return _LLM_EXECUTOR


def _retry_with_backoff(
    fn: Callable,
    max_retries: int = 3,
    base_delay: float = 2.0,
    max_delay: float = 30.0,
) -> str:
    """带指数退避的重试包装器"""
    last_error = None
    for attempt in range(max_retries + 1):
        try:
            slot = _acquire_llm_slot()
            if slot is None:
                raise RuntimeError("LLM 调用并发已满，请等待其他请求完成")
            try:
                return fn()
            finally:
                slot.return_slot()
        except Exception as e:
            last_error = e
            if getattr(e, "no_retry", False) or not _is_retryable_error(e) or attempt >= max_retries:
                break
            delay = min(base_delay * (2**attempt), max_delay)
            logger.warning(f"LLM 调用失败 (尝试 {attempt + 1}/{max_retries + 1})，{delay:.1f}s 后重试: {e}")
            time.sleep(delay)
    if last_error is not None:
        raise last_error
    raise RuntimeError("LLM retry loop completed without a result")


_RETRYABLE_KEYWORDS = frozenset(
    (
        "429",
        "rate limit",
        "too many",
        "503",
        "502",
        "504",
        "timeout",
        "timed out",
        "connection",
        "connect",
        "reset",
        "overloaded",
        "network",
        "socket",
        "dns",
        "unreachable",
        "refused",
        "abort",
        "closed",
        "ssl",
        "certificate",
        "handshake",
        "proxy",
        "tunnel",
        "gateway",
    )
)

_RETRYABLE_EXCEPTION_TYPES = frozenset(
    (
        "timeout",
        "connection",
        "socket",
        "ssl",
        "proxy",
        "http",
        "url",
        "network",
    )
)


def _is_retryable_error(exception: Exception) -> bool:
    """判断异常是否可重试（网络/限流错误）"""
    error_str = str(exception).lower()
    error_type = type(exception).__name__.lower()
    return any(kw in error_str for kw in _RETRYABLE_KEYWORDS) or any(
        t in error_type for t in _RETRYABLE_EXCEPTION_TYPES
    )


def is_network_error(exception: Exception) -> bool:
    """判断异常是否为网络相关错误"""
    return _is_retryable_error(exception)


_SDK_CLIENTS: dict[tuple[str, str], Any] = {}
_SDK_CLIENTS_LOCK = threading.Lock()


def _get_sdk_client(*, api_key: str, base_url: str):
    """按凭据复用 OpenAI SDK 客户端。

    每次新建会重建 httpx 连接池，白付一次 TCP+TLS 握手（约 100-300ms）；
    一次导入要发 6+ 次 LLM 调用，复用后只握手一次。改 API key / base_url
    会换 key，自然拿到新客户端。
    """
    key = (api_key, base_url)
    with _SDK_CLIENTS_LOCK:
        client = _SDK_CLIENTS.get(key)
        if client is None:
            from openai import OpenAI

            client = OpenAI(api_key=api_key, base_url=base_url, timeout=60, max_retries=0)
            _SDK_CLIENTS[key] = client
        return client


def _read_extra_field(obj: Any, field: str) -> Any:
    """读取 OpenAI SDK 未声明的 provider 扩展字段（DeepSeek annotations 等）。"""
    value = getattr(obj, field, None)
    if value is not None:
        return value
    for attr in ("model_extra", "__pydantic_extra__"):
        extra = getattr(obj, attr, None)
        if isinstance(extra, dict) and field in extra:
            return extra[field]
    return None


def _to_plain(value: Any) -> Any:
    """把 SDK 的 pydantic 对象递归转成可 JSON 序列化的普通结构。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {k: _to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_plain(v) for v in value]
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            return _to_plain(dump(exclude_none=True))
        except TypeError:
            return _to_plain(dump())
    return value


def _annotation_identity(item: Any) -> str:
    if isinstance(item, dict):
        nested = item.get("url_citation")
        payload = nested if isinstance(nested, dict) else item
        url = payload.get("url")
        start = payload.get("start_index")
        end = payload.get("end_index")
        if url is not None or start is not None or end is not None:
            return f"{url}|{start}|{end}"
    return json.dumps(_to_plain(item), sort_keys=True, ensure_ascii=False, default=str)


def _capture_stream_metadata(delta: Any, sink: dict) -> None:
    """收集流式响应里的服务端工具扩展字段。

    DeepSeek 官方在最后一个带 finish_reason 的 chunk delta 一次性下发完整
    annotations；对累计快照或分片增量下发的代理做幂等合并，避免丢引用或重复插入。
    """
    for field in ("annotations", "server_tool_calls"):
        value = _read_extra_field(delta, field)
        if value:
            plain = _to_plain(value)
            if not plain:
                continue
            if field == "annotations" and isinstance(plain, list):
                existing = sink.get("annotations")
                combined = (existing if isinstance(existing, list) else []) + plain
                merged: list = []
                seen_keys: set[str] = set()
                for item in combined:
                    key = _annotation_identity(item)
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    merged.append(item)
                if merged:
                    sink[field] = merged
            else:
                sink[field] = plain


class _ChatClient:
    """OpenAI 兼容 chat completions 直连封装（取代 langchain ChatOpenAI）。

    ``invoke`` 返回纯文本；``stream`` 逐 token 产出 str。
    SDK 自带重试关闭（max_retries=0），重试统一由 _retry_with_backoff 负责。
    ``tools`` 透传 provider 服务端工具（如 DeepSeek ``deepseek_web_search``）。
    """

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        temperature: float,
        max_tokens: int,
        extra_body: dict | None = None,
        tools: list[dict[str, Any]] | None = None,
    ):
        self._model = model
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._extra_body = extra_body
        self._tools = tools
        self._client = _get_sdk_client(api_key=api_key, base_url=base_url)

    def _params(self, text: str) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": "user", "content": text}],
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
            "extra_body": self._extra_body,
        }
        if self._tools:
            params["tools"] = self._tools
        return params

    def invoke(self, text: str) -> str:
        resp = self._client.chat.completions.create(**self._params(text))
        if not resp.choices:
            return ""
        return (resp.choices[0].message.content or "").strip()

    def stream(self, text: str, *, meta_sink: dict | None = None):
        stream = self._client.chat.completions.create(**self._params(text), stream=True)
        for chunk in stream:
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                error = _read_extra_field(chunk, "error")
                if error:
                    raise RuntimeError(f"LLM stream error: {_to_plain(error)}")
                continue
            delta = getattr(choices[0], "delta", None)
            if delta is None:
                continue
            if meta_sink is not None:
                _capture_stream_metadata(delta, meta_sink)
            token = getattr(delta, "content", None)
            if token:
                yield token


def _create_llm(
    temperature: float = 0.7,
    max_tokens: int | None = None,
    *,
    api_key: str | None = None,
    api_base: str | None = None,
    model_name: str | None = None,
    disable_thinking: bool | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> _ChatClient:
    """创建 OpenAI 兼容客户端（内部复用）

    api_key / api_base / model_name 未提供时从全局 config 读取；
    disable_thinking 未提供时取 config.disable_thinking。
    tools 仅透传给支持服务端工具的 provider（如 DeepSeek 官方联网工具）。
    """
    from config import config

    if disable_thinking is None:
        disable_thinking = bool(getattr(config, "disable_thinking", True))
    base_url = api_base if api_base is not None else config.api_base

    extra_body = None
    if disable_thinking and "deepseek.com" in base_url:
        # 仅 DeepSeek 支持该参数，其他 provider 一律不传。
        extra_body = {"thinking": {"type": "disabled"}}

    return _ChatClient(
        api_key=api_key if api_key is not None else config.api_key,
        base_url=base_url,
        model=model_name if model_name is not None else config.model_name,
        temperature=temperature,
        max_tokens=max_tokens or config.max_tokens,
        extra_body=extra_body,
        tools=tools,
    )


create_llm = _create_llm


def _run_llm_with_timeout(invoke_fn: Callable) -> Any:
    """在共享线程池中执行 LLM 调用，并施加 90 秒超时保护（与 call_llm_raw 语义一致）"""
    from concurrent.futures import TimeoutError as FutureTimeout

    executor = _get_executor()
    future = executor.submit(invoke_fn)
    try:
        return future.result(timeout=90)
    except FutureTimeout:
        future.cancel()
        raise RuntimeError("LLM 调用超时（90秒）")


def _ensure_ai_enabled() -> None:
    """总开关关闭时拒绝一切 LLM 调用（兜底，防止绕过 UI 直接触发 RPC）。"""
    from config import config

    if not getattr(config, "ai_enabled", True):
        raise RuntimeError("AI 功能已关闭，请在 设置 → AI 功能 中开启")


def call_llm(prompt_template: str, temperature: float = 0.7, max_tokens: int | None = None, **kwargs) -> str:
    """统一 LLM 调用入口（模板模式），带指数退避重试。无 kwargs 时自动回退到原始文本模式。"""
    if not kwargs:
        return call_llm_raw(prompt_template, temperature, max_tokens)
    return call_llm_raw(prompt_template.format(**kwargs), temperature, max_tokens)


def _clamp_prompt_text(prompt_text: str, max_tokens: int, model_name: str) -> str:
    """Clamp prompt text to fit within the configured context budget."""
    estimated = _estimate_tokens(prompt_text, model_name)
    if estimated <= max_tokens:
        return prompt_text
    logger.warning(f"Prompt too long ({estimated} > {max_tokens} tokens), compressing/truncating")
    processed, _, _, _ = process_content_with_llm(prompt_text, max_tokens=max_tokens, model_name=model_name)
    return processed


def call_llm_raw(
    prompt_text: str,
    temperature: float = 0.7,
    max_tokens: int | None = None,
    disable_thinking: bool | None = None,
    model_name: str | None = None,
) -> str:
    """统一 LLM 调用入口（原始文本模式），带指数退避重试。

    disable_thinking：None=跟随全局 config.disable_thinking；
    True/False=强制禁用/启用推理模式（仅对 deepseek.com 生效）。
    判断类任务（分类/核查等）可显式传 False 走 reasoning。
    model_name：可选模型覆盖（评测 judge 等场景与回答模型解耦）；缺省用 config.model_name。
    """
    if not prompt_text:
        return ""

    _ensure_ai_enabled()

    from config import config

    budget = config.max_context_tokens if config.max_context_tokens > 0 else 128000
    effective_model = model_name or config.model_name
    prompt_text = _clamp_prompt_text(prompt_text, budget, effective_model)

    def _invoke():
        llm = _create_llm(temperature, max_tokens, disable_thinking=disable_thinking, model_name=model_name)
        return llm.invoke(prompt_text)

    response = _retry_with_backoff(lambda: _run_llm_with_timeout(_invoke))
    return str(response).strip()


def call_llm_raw_stream(
    prompt_text: str,
    temperature: float = 0.7,
    max_tokens: int | None = None,
    chunk_callback=None,
    disable_thinking: bool | None = None,
    tools: list[dict[str, Any]] | None = None,
    response_meta: dict | None = None,
) -> str:
    """流式原始文本 LLM 调用，通过 chunk_callback(token) 推送每个 token。带重试。

    disable_thinking：None=跟随全局 config.disable_thinking；
    判断类任务（分类/核查等）可显式传 False 走 reasoning。
    tools / response_meta：声明 provider 服务端工具并收集响应扩展字段
    （如 DeepSeek 的 annotations / server_tool_calls）。
    """
    is_valid, error_msg = check_api_config()
    if not is_valid:
        raise RuntimeError(error_msg)

    if not prompt_text:
        return ""

    _ensure_ai_enabled()

    from config import config

    budget = config.max_context_tokens if config.max_context_tokens > 0 else 128000
    prompt_text = _clamp_prompt_text(prompt_text, budget, config.model_name)
    if response_meta is not None:
        response_meta.clear()

    def _invoke():
        return _do_stream(
            prompt_text,
            temperature,
            max_tokens,
            chunk_callback,
            disable_thinking,
            tools=tools,
            response_meta=response_meta,
        )

    return _retry_with_backoff(_invoke)


def _run_stream_with_timeout(
    stream_fn: Callable[[], Any],
    chunk_callback=None,
    join_timeout: int = 120,
    slot_held: bool = False,
) -> str:
    """流式执行通用包装：并发槽位 + 后台线程执行 + join 超时保护（_do_stream 同款结构）

    slot_held=True 表示调用方（_retry_with_backoff）已经持有槽位，此处不得重复获取：
    threading.Semaphore 不可重入，一次流式调用占用两个槽位会让有效并发直接减半。

    超时后置 stop 事件：旧线程停止继续迭代与推送 token；
    已输出部分内容时抛 StreamTimeoutError(partial=True)，上层不重试，避免重复计费。
    若流在已向非空 chunk_callback 推送部分 token 后抛出异常，包装为
    StreamInterruptedError(no_retry=True)，避免整条流重试向 UI 重复推 token；
    无 chunk_callback 时中途异常仍交由上层重试恢复。
    若旧线程挂死不退出，调用线程在此兜底归还槽位，避免并发许可被永久占死——
    代价是挂死的旧请求仍占着 provider 侧连接，极端情况下实际并发会短暂超过上限，
    这是「可恢复」优先于「严格限流」的有意取舍。
    """
    slot = None
    if not slot_held:
        slot = _acquire_llm_slot()
        if slot is None:
            raise RuntimeError("LLM 调用并发已满，请等待其他请求完成")

    result: _StreamResult = {"text": "", "error": None, "done": False, "started": False}
    stop = threading.Event()

    def _run():
        try:
            full_text = ""
            for chunk in stream_fn():
                if stop.is_set():
                    break
                token = chunk.content if hasattr(chunk, "content") else str(chunk)
                full_text += token
                result["started"] = True
                if chunk_callback:
                    chunk_callback(token)
            result["text"] = full_text.strip()
        except Exception as e:
            logger.warning(f"[llm_utils] stream error: {e}\n")
            result["error"] = e
        finally:
            result["done"] = True
            if slot is not None:
                slot.return_slot()

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout=join_timeout)

    if not result["done"]:
        stop.set()
        if slot is not None:
            slot.return_slot()
        logger.warning(f"[llm_utils] stream timeout after {join_timeout}s (partial={result['started']})")
        raise StreamTimeoutError(f"LLM 流式调用超时（{join_timeout}秒）", partial=result["started"])

    stream_error = result["error"]
    if stream_error is not None:
        if result["started"] and chunk_callback is not None and not getattr(stream_error, "no_retry", False):
            raise StreamInterruptedError(f"LLM 流式输出中途失败（已推送部分 token）: {stream_error}") from stream_error
        raise stream_error

    return result["text"]


def _do_stream(
    prompt_text,
    temperature,
    max_tokens,
    chunk_callback,
    disable_thinking=None,
    *,
    tools=None,
    response_meta=None,
):
    # 每次尝试用独立 meta 字典，避免超时后仍在跑的旧线程污染下一次重试结果。
    attempt_meta: dict | None = {} if response_meta is not None else None

    def _stream():
        logger.info(f"LLM stream starting, prompt length: {len(prompt_text)}")
        if tools is None:
            llm = _create_llm(temperature, max_tokens, disable_thinking=disable_thinking)
        else:
            llm = _create_llm(temperature, max_tokens, disable_thinking=disable_thinking, tools=tools)
        if attempt_meta is None:
            return llm.stream(prompt_text)
        return llm.stream(prompt_text, meta_sink=attempt_meta)

    # 槽位已由外层 _retry_with_backoff 持有，这里必须复用而非再取一个
    text = _run_stream_with_timeout(_stream, chunk_callback, slot_held=True)
    if response_meta is not None and attempt_meta is not None:
        response_meta.clear()
        response_meta.update(attempt_meta)
    logger.info(f"LLM stream done, response length: {len(text)}")
    return text


def check_api_config() -> tuple[bool, str]:
    """检查API配置是否完整且可用"""
    from config import config

    if not config.api_key or not config.api_key.strip():
        return False, "API Key 未配置，请先配置 API Key"

    api_key = config.api_key.strip()
    if len(api_key) < 10:
        return False, "API Key 格式无效，请检查配置"

    if not config.api_base or not config.api_base.strip():
        return False, "API Base URL 未配置，请先配置 API Base"

    if not config.model_name or not config.model_name.strip():
        return False, "模型名称未配置，请先配置模型"

    return True, ""


def _classify_api_error(error_msg: str, api_base: str, model_name: str) -> str:
    """分类 API 错误，返回更具体的错误信息"""
    error_str = error_msg.lower()

    _RULES: list[tuple[tuple[str, ...], str | None, str]] = [
        # (match_keywords, optional_sub_check, message)
        (("401", "unauthorized", "authentication"), None, "API 认证失败，请检查 API Key 是否正确"),
        (("403", "forbidden"), None, "API 访问被拒绝：可能是账户余额不足或权限受限"),
        (("429", "rate limit", "too many"), None, "API 请求频率超限，请稍后重试"),
        (("500", "502", "503", "504"), None, "API 服务器错误，请稍后重试或检查 API 状态"),
        (
            ("dns", "name or service not known", "nodename nor servname"),
            None,
            f"DNS 解析失败，无法解析 API 地址：{api_base}",
        ),
        (("ssl", "certificate"), None, "SSL 证书验证失败，请检查 API 地址是否正确或网络环境"),
        (("proxy",), None, "代理连接失败，请检查代理配置"),
        (("invalid url", "malformed"), None, f"API Base URL 格式无效：{api_base}"),
        (("insufficient_quota", "quota", "balance"), None, "API 配额不足或账户余额不足，请检查账户状态"),
        (("context_length", "maximum context"), None, "请求内容超出模型上下文长度限制"),
    ]

    for keywords, _, msg in _RULES:
        if any(kw in error_str for kw in keywords):
            return msg

    if "401" in error_str or "unauthorized" in error_str or "authentication" in error_str:
        if "api key" in error_str or "invalid" in error_str:
            return "API 认证失败：密钥无效或已过期"
        return "API 认证失败，请检查 API Key 是否正确"

    if "404" in error_str or "not found" in error_str:
        if "model" in error_str:
            return f"模型不存在或不可用：{model_name}"
        return f"API 端点不存在，请检查 API Base URL：{api_base}"

    if "connection" in error_str or "connect" in error_str:
        if "refused" in error_str:
            return f"无法连接到 API 服务器，连接被拒绝，请检查 API Base URL：{api_base}"
        if "reset" in error_str:
            return "API 连接被重置，请检查网络连接"
        return f"无法连接到 API 服务器，请检查网络和 API 地址：{api_base}"

    if "timeout" in error_str or "timed out" in error_str:
        return f"API 连接超时，请检查网络和 API 地址：{api_base}"

    return f"API 连接失败：{error_msg}"


_API_BASE_URL_RE = re.compile(
    r"^https?://"
    r"(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,6}\.?|"
    r"localhost|"
    r"\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})"
    r"(?::\d+)?"
    r"(?:/?|[/?]\S+)$",
    re.IGNORECASE,
)


def is_valid_api_base_url(api_base: str) -> bool:
    """校验 OpenAI 兼容 API Base URL 格式（保存配置与连接测试共用同一规则）。"""
    return bool(_API_BASE_URL_RE.match((api_base or "").strip()))


def test_api_connection(
    api_key: str, api_base: str, model_name: str, disable_thinking: bool | None = None
) -> tuple[bool, str]:
    """测试 API 连接是否可用"""
    logger.info("[API连接测试] 开始测试连接...")
    logger.info(f"[API连接测试] API Base: {api_base}")
    logger.info(f"[API连接测试] 模型名称: {model_name}")

    if not api_key or not api_key.strip():
        return False, "API Key 为空，请先配置 API Key"
    if len(api_key.strip()) < 10:
        return False, "API Key 格式无效，请检查配置"

    api_key = api_key.strip()
    api_base = api_base.strip() if api_base else "https://api.deepseek.com"
    model_name = model_name.strip() if model_name else "deepseek-flash"

    if not is_valid_api_base_url(api_base):
        return False, f"API Base URL 格式无效：{api_base}"

    if disable_thinking is None:
        try:
            from config import config as _config

            disable_thinking = bool(getattr(_config, "disable_thinking", True))
        except Exception:
            disable_thinking = True

    result: list[tuple[bool, str] | None] = [None]

    def _test():
        try:
            llm = _create_llm(
                temperature=0,
                # reasoning 模型需预留思考 token，10 会导致部分模型无响应；50 足以完成 "Hi" 的应答
                max_tokens=50,
                api_key=api_key,
                api_base=api_base,
                model_name=model_name,
                disable_thinking=disable_thinking,
            )
            response = llm.invoke("Hi")
            if response:
                result[0] = (True, "API 连接成功")
            else:
                result[0] = (False, "API 响应格式异常")
        except Exception as e:
            result[0] = (False, str(e))

    thread = threading.Thread(target=_test)
    thread.daemon = True
    thread.start()
    thread.join(timeout=30)

    if thread.is_alive():
        return False, f"API 连接超时（30秒），请检查 API 地址：{api_base}"

    if result[0]:
        is_connected, msg = result[0]
        if not is_connected:
            detailed_msg = _classify_api_error(msg, api_base, model_name)
            return False, detailed_msg
        return is_connected, msg

    return False, "未知错误"


def _estimate_tokens(text: str, model_name: str = "gpt-4") -> int:
    """估算文本的 token 数量"""
    try:
        import tiktoken

        encoding = tiktoken.encoding_for_model(model_name)
        return len(encoding.encode(text))
    except Exception:
        return len(text) // 4


def summarize_with_llm(content: str, target_ratio: float = 0.5) -> str:
    """使用 LLM 对内容进行智能摘要提取"""
    is_valid, error_msg = check_api_config()
    if not is_valid:
        logger.error(f"API配置检查失败: {error_msg}")
        return content

    from prompts import CONTENT_SUMMARIZE_PROMPT

    try:
        return call_llm(CONTENT_SUMMARIZE_PROMPT, temperature=0.3, content=content, target_ratio=target_ratio)
    except NetworkError:
        raise
    except Exception as e:
        if is_network_error(e):
            logger.error(f"大模型服务网络连接失败: {e}")
            raise NetworkError("大模型服务连接失败，请检查您的网络连接状态后重试")
        logger.error(f"LLM摘要失败: {e}, 返回原始内容")
        return content


def compress_with_llm(content: str, compression_level: str = "medium") -> str:
    """使用 LLM 对内容进行智能压缩"""
    is_valid, error_msg = check_api_config()
    if not is_valid:
        logger.error(f"API配置检查失败: {error_msg}")
        return content

    from prompts import CONTENT_COMPRESS_PROMPT

    try:
        return call_llm(CONTENT_COMPRESS_PROMPT, temperature=0.2, content=content, compression_level=compression_level)
    except NetworkError:
        raise
    except Exception as e:
        if is_network_error(e):
            logger.error(f"大模型服务网络连接失败: {e}")
            raise NetworkError("大模型服务连接失败，请检查您的网络连接状态后重试")
        logger.error(f"LLM压缩失败: {e}, 返回原始内容")
        return content


def process_content_with_llm(content: str, max_tokens: int = 131072, model_name: str = "gpt-4") -> tuple:
    """使用LLM智能处理内容，当超出上下文限制时进行摘要、压缩、截断"""
    estimated_tokens = _estimate_tokens(content, model_name)

    if estimated_tokens <= max_tokens:
        return (content, False, False, estimated_tokens)

    target_ratio = min(0.7, max_tokens / estimated_tokens)
    logger.info(f"内容超出限制({estimated_tokens} > {max_tokens} tokens)，开始LLM摘要和压缩")

    summarized_content = summarize_with_llm(content, target_ratio)
    summarized_tokens = _estimate_tokens(summarized_content, model_name)

    if summarized_tokens <= max_tokens:
        logger.info(f"LLM摘要成功，压缩至{summarized_tokens} tokens")
        return (summarized_content, True, False, summarized_tokens)

    logger.info(f"LLM摘要后仍超出限制({summarized_tokens} > {max_tokens} tokens)，进行智能压缩")
    compressed_content = compress_with_llm(summarized_content, "heavy")
    compressed_tokens = _estimate_tokens(compressed_content, model_name)

    if compressed_tokens <= max_tokens:
        logger.info(f"LLM压缩成功，压缩至{compressed_tokens} tokens")
        return (compressed_content, True, False, compressed_tokens)

    logger.info(f"LLM压缩后仍超出限制({compressed_tokens} > {max_tokens} tokens)，进行策略性截断")
    from utils.helpers import smart_truncate_text

    max_chars = int(len(compressed_content) * max_tokens / compressed_tokens)
    truncated_content = smart_truncate_text(
        compressed_content,
        max_length=max_chars,
        suffix="\n\n---\n\n[内容已截断，超出上下文限制。已优先保留核心信息和关键逻辑。]",
    )
    truncated_tokens = _estimate_tokens(truncated_content, model_name)
    logger.info(f"策略性截断完成，最终{truncated_tokens} tokens")
    return (truncated_content, True, True, truncated_tokens)


def rewrite_with_llm_stream(content: str, chunk_callback=None):
    if not content or not content.strip():
        if chunk_callback:
            chunk_callback(content)
        return content

    is_valid, error_msg = check_api_config()
    if not is_valid:
        raise APIConfigError(error_msg)

    from prompts import LLM_REWRITE_PROMPT

    def _stream():
        llm = _create_llm(temperature=0.3)
        return llm.stream(LLM_REWRITE_PROMPT.format(content=content))

    return _run_stream_with_timeout(_stream, chunk_callback)


def reformat_markdown_with_llm(content: str) -> str:
    """使用 LLM 重新格式化 Markdown 内容"""
    if not content or not content.strip():
        return content

    from config import config

    if not config.api_key:
        return content

    try:
        from prompts import MARKDOWN_REFORMAT_PROMPT

        result = call_llm(MARKDOWN_REFORMAT_PROMPT, temperature=0.2, content=content)
        if result and result.strip():
            return result
        return content
    except Exception as e:
        logger.warning(f"[reformat_markdown_with_llm] LLM formatting failed: {e}\n")
        return content
