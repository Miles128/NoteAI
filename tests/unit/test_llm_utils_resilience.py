"""单元测试：utils/llm_utils.py 的韧性逻辑。

覆盖 _retry_with_backoff（重试次数/退避/可重试性）、_is_retryable_error
判定分支，以及 _run_llm_with_timeout / _run_stream_with_timeout 的
超时与信号量路径（全部使用 mock，不产生真实网络调用）。
"""

import threading
from concurrent.futures import TimeoutError as FutureTimeout

import pytest

from config import config
from utils.llm_utils import (
    StreamInterruptedError,
    StreamTimeoutError,
    _is_retryable_error,
    _retry_with_backoff,
    _run_llm_with_timeout,
    _run_stream_with_timeout,
    call_llm_raw_stream,
)

# ---------------------------------------------------------------------------
# _is_retryable_error
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc",
    [
        RuntimeError("Error code: 429 - rate limit exceeded"),
        Exception("Request timed out after 60s"),
        RuntimeError("503 Service Unavailable"),
        Exception("connection reset by peer"),
        Exception("SSL: CERTIFICATE_VERIFY_FAILED"),
        TimeoutError("invoke hang"),  # 类型名含 timeout
        ConnectionError(),  # 消息为空，靠类型名 connection 命中
    ],
)
def test_is_retryable_error_true_branches(exc: Exception):
    assert _is_retryable_error(exc) is True


@pytest.mark.parametrize(
    "exc",
    [
        ValueError("Invalid API key provided"),
        KeyError("model not found"),
        RuntimeError("context_length_exceeded: prompt too long"),
        TypeError("unsupported operand"),
    ],
)
def test_is_retryable_error_false_branches(exc: Exception):
    assert _is_retryable_error(exc) is False


# ---------------------------------------------------------------------------
# _retry_with_backoff
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_sleep(monkeypatch):
    """替换 time.sleep，记录退避时长而不真实等待。"""
    sleeps: list[float] = []
    monkeypatch.setattr("utils.llm_utils.time.sleep", lambda s: sleeps.append(s))
    return sleeps


def test_retry_succeeds_first_attempt_without_sleep(mock_sleep):
    calls = []

    def fn():
        calls.append(1)
        return "ok"

    assert _retry_with_backoff(fn) == "ok"
    assert calls == [1]
    assert mock_sleep == []


def test_retry_recovers_after_retryable_failures(mock_sleep):
    outcomes = [RuntimeError("connection reset"), RuntimeError("timed out"), "ok"]

    def fn():
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    result = _retry_with_backoff(fn, max_retries=3, base_delay=2.0)
    assert result == "ok"
    assert len(outcomes) == 0  # 共调用 3 次
    # 指数退避：2.0 * 2^0, 2.0 * 2^1
    assert mock_sleep == [2.0, 4.0]


def test_retry_exhausts_attempts_and_raises_last_error(mock_sleep):
    last_error = RuntimeError("503 overloaded")

    def fn():
        raise last_error

    with pytest.raises(RuntimeError, match="503 overloaded"):
        _retry_with_backoff(fn, max_retries=2, base_delay=2.0)
    assert mock_sleep == [2.0, 4.0]  # 3 次尝试，2 次退避

    # 失败路径不得泄漏信号量
    from utils.llm_utils import _LLM_SEMAPHORE

    assert _LLM_SEMAPHORE.acquire(timeout=0.5) is True
    _LLM_SEMAPHORE.release()


def test_retry_stops_immediately_on_non_retryable_error(mock_sleep):
    calls = []

    def fn():
        calls.append(1)
        raise ValueError("Invalid API key")

    with pytest.raises(ValueError, match="Invalid API key"):
        _retry_with_backoff(fn, max_retries=3)
    assert calls == [1]
    assert mock_sleep == []


def test_retry_respects_max_delay_cap(mock_sleep):
    def fn():
        raise RuntimeError("rate limit")

    with pytest.raises(RuntimeError):
        _retry_with_backoff(fn, max_retries=3, base_delay=10.0, max_delay=15.0)
    # 10 → 15（封顶）→ 15
    assert mock_sleep == [10.0, 15.0, 15.0]


def test_retry_zero_retries_single_attempt(mock_sleep):
    calls = []

    def fn():
        calls.append(1)
        raise RuntimeError("timeout")

    with pytest.raises(RuntimeError):
        _retry_with_backoff(fn, max_retries=0)
    assert calls == [1]
    assert mock_sleep == []


# ---------------------------------------------------------------------------
# _run_llm_with_timeout
# ---------------------------------------------------------------------------


class _FakeFuture:
    def __init__(self, value=None, error=None):
        self._value = value
        self._error = error
        self.cancel_called = False
        self.result_timeout = None

    def result(self, timeout=None):
        self.result_timeout = timeout
        if self._error is not None:
            raise self._error
        return self._value

    def cancel(self):
        self.cancel_called = True


class _FakeExecutor:
    def __init__(self, future):
        self._future = future

    def submit(self, fn):
        return self._future


def test_run_llm_with_timeout_returns_value(monkeypatch):
    future = _FakeFuture(value="result-text")
    monkeypatch.setattr("utils.llm_utils._get_executor", lambda: _FakeExecutor(future))

    assert _run_llm_with_timeout(lambda: "ignored") == "result-text"
    assert future.result_timeout == 90


def test_run_llm_with_timeout_raises_runtime_error_on_timeout(monkeypatch):
    future = _FakeFuture(error=FutureTimeout())
    monkeypatch.setattr("utils.llm_utils._get_executor", lambda: _FakeExecutor(future))

    with pytest.raises(RuntimeError, match="LLM 调用超时"):
        _run_llm_with_timeout(lambda: None)
    assert future.cancel_called is True


# ---------------------------------------------------------------------------
# _run_stream_with_timeout
# ---------------------------------------------------------------------------


class _Chunk:
    def __init__(self, content: str):
        self.content = content


def test_run_stream_concatenates_chunks_and_invokes_callback():
    received: list[str] = []

    def stream_fn():
        return iter([_Chunk("hello "), _Chunk("world  ")])

    text = _run_stream_with_timeout(stream_fn, chunk_callback=received.append)
    assert text == "hello world"  # 结果会被 strip
    assert received == ["hello ", "world  "]


def test_run_stream_supports_plain_string_chunks_without_callback():
    text = _run_stream_with_timeout(lambda: iter(["abc", "def"]))
    assert text == "abcdef"


def test_run_stream_reraises_producer_error():
    def stream_fn():
        raise RuntimeError("boom upstream")
        yield  # 使函数成为生成器（不可达，仅为满足协议）

    with pytest.raises(RuntimeError, match="boom upstream"):
        _run_stream_with_timeout(stream_fn)


def test_run_stream_reraises_error_raised_mid_iteration():
    def stream_fn():
        yield _Chunk("partial")
        raise ConnectionError("reset mid-stream")

    with pytest.raises(ConnectionError, match="reset mid-stream"):
        _run_stream_with_timeout(stream_fn)


def test_run_stream_times_out_when_stream_hangs():
    import time

    def stream_fn():
        time.sleep(5)
        yield _Chunk("too late")

    with pytest.raises(RuntimeError, match="流式调用超时"):
        _run_stream_with_timeout(stream_fn, join_timeout=0.2)


def test_run_stream_releases_semaphore_after_error():
    from utils.llm_utils import _LLM_SEMAPHORE

    def stream_fn():
        raise ValueError("bad stream")

    with pytest.raises(ValueError):
        _run_stream_with_timeout(stream_fn)

    # 异常路径也必须释放信号量
    assert _LLM_SEMAPHORE.acquire(timeout=0.5) is True
    _LLM_SEMAPHORE.release()


def test_run_stream_stops_emitting_after_timeout():
    """超时后旧线程不得继续向 chunk_callback 推送 token（防止新旧流交错）。"""
    import time

    received: list[str] = []
    emitted = threading.Event()

    def stream_fn():
        yield _Chunk("first")
        emitted.set()
        time.sleep(3)  # 模拟挂死
        yield _Chunk("late")

    with pytest.raises(StreamTimeoutError, match="流式调用超时"):
        _run_stream_with_timeout(stream_fn, chunk_callback=received.append, join_timeout=0.2)

    emitted.wait(timeout=2)
    time.sleep(0.3)  # 给旧线程一点时间（若未停止会推送 late）
    assert received == ["first"]


def test_run_stream_partial_timeout_is_no_retry():
    """已输出部分 token 的超时不得重试（重复计费）。"""
    import time

    def stream_fn():
        yield _Chunk("partial ")
        time.sleep(5)

    with pytest.raises(StreamTimeoutError) as exc_info:
        _run_stream_with_timeout(stream_fn, join_timeout=0.2)
    assert exc_info.value.partial is True
    assert exc_info.value.no_retry is True


def test_run_stream_clean_timeout_is_retryable():
    """未输出任何 token 的超时仍可重试（网络层问题）。"""
    import time

    def stream_fn():
        time.sleep(5)
        yield _Chunk("never")

    with pytest.raises(StreamTimeoutError) as exc_info:
        _run_stream_with_timeout(stream_fn, join_timeout=0.2)
    assert exc_info.value.partial is False
    assert exc_info.value.no_retry is False


def test_retry_skips_no_retry_errors(mock_sleep):
    """no_retry 异常（partial 流式超时）不得触发重试。"""
    calls = []

    def fn():
        calls.append(1)
        raise StreamTimeoutError("LLM 流式调用超时（120秒）", partial=True)

    with pytest.raises(StreamTimeoutError):
        _retry_with_backoff(fn, max_retries=3)
    assert calls == [1]
    assert mock_sleep == []


# ---------------------------------------------------------------------------
# 并发槽位：单次调用只占一个许可 + 超时后不泄漏许可
# ---------------------------------------------------------------------------


class _TrackingSemaphore:
    """记录实时占用数的信号量代理，用于断言槽位不会被重复获取/重复归还。"""

    def __init__(self, limit: int = 4):
        self._sem = threading.Semaphore(limit)
        self._lock = threading.Lock()
        self.live = 0
        self.peak = 0

    def acquire(self, timeout=None):
        acquired = self._sem.acquire(timeout=timeout)
        if acquired:
            with self._lock:
                self.live += 1
                self.peak = max(self.peak, self.live)
        return acquired

    def release(self):
        with self._lock:
            self.live -= 1
        self._sem.release()


def _patch_fake_stream_llm(monkeypatch, semaphore, stream_factory):
    monkeypatch.setattr("utils.llm_utils._LLM_SEMAPHORE", semaphore)
    monkeypatch.setattr("utils.llm_utils.check_api_config", lambda: (True, ""))

    class _FakeLLM:
        def stream(self, prompt):
            return stream_factory()

    monkeypatch.setattr("utils.llm_utils._create_llm", lambda *a, **k: _FakeLLM())


def test_stream_call_holds_exactly_one_slot(monkeypatch):
    """流式调用只占一个槽位：外层 _retry_with_backoff 持有后不得在内层重复获取。"""
    monkeypatch.setattr(config, "ai_enabled", True, raising=False)
    semaphore = _TrackingSemaphore(4)
    _patch_fake_stream_llm(monkeypatch, semaphore, lambda: iter([_Chunk("a"), _Chunk("b")]))

    assert call_llm_raw_stream("prompt") == "ab"
    assert semaphore.peak == 1
    assert semaphore.live == 0


def test_four_concurrent_stream_calls_are_all_admitted(monkeypatch):
    """4 个并发流式调用应同时在飞（历史上双重获取导致有效并发只有 2）。"""
    monkeypatch.setattr(config, "ai_enabled", True, raising=False)
    semaphore = _TrackingSemaphore(4)
    barrier = threading.Barrier(4, timeout=3)

    def stream_factory():
        barrier.wait()  # 只有 4 个调用同时在飞才能通过，否则 BrokenBarrierError
        return iter([_Chunk("ok")])

    _patch_fake_stream_llm(monkeypatch, semaphore, stream_factory)

    results: list[str] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def worker():
        try:
            value = call_llm_raw_stream("prompt")
        except BaseException as exc:  # noqa: BLE001 - 记录后由断言暴露
            with lock:
                errors.append(exc)
        else:
            with lock:
                results.append(value)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    assert not errors, f"并发流式调用失败: {errors}"
    assert sorted(results) == ["ok"] * 4
    assert semaphore.live == 0


def test_run_stream_timeout_returns_slot_when_worker_never_exits(monkeypatch):
    """旧线程挂死不退出时，超时分支必须兜底归还槽位；旧线程随后退出也不得重复归还。"""
    import time

    semaphore = _TrackingSemaphore(4)
    monkeypatch.setattr("utils.llm_utils._LLM_SEMAPHORE", semaphore)
    worker_will_exit = threading.Event()

    def stream_fn():
        worker_will_exit.wait(timeout=5)  # 模拟 provider 层挂死
        yield _Chunk("too late")

    with pytest.raises(StreamTimeoutError):
        _run_stream_with_timeout(stream_fn, join_timeout=0.2)

    assert semaphore.live == 0  # 超时分支已兜底归还

    worker_will_exit.set()
    time.sleep(0.3)  # 旧线程退出，其 finally 归还被去重，不应把计数压成负数
    assert semaphore.live == 0


def test_run_stream_timeout_keeps_outer_slot_intact(monkeypatch):
    """slot_held=True 时本函数不碰信号量，归还责任留给外层 _retry_with_backoff。"""
    import time

    semaphore = _TrackingSemaphore(4)
    monkeypatch.setattr("utils.llm_utils._LLM_SEMAPHORE", semaphore)

    def stream_fn():
        time.sleep(3)
        yield _Chunk("too late")

    with pytest.raises(StreamTimeoutError):
        _run_stream_with_timeout(stream_fn, join_timeout=0.2, slot_held=True)

    assert semaphore.live == 0
    assert semaphore.peak == 0


def test_run_stream_partial_error_with_callback_is_no_retry():
    received: list[str] = []

    def stream_fn():
        yield _Chunk("part ")
        raise ConnectionError("connection reset by peer")

    with pytest.raises(StreamInterruptedError) as exc_info:
        _run_stream_with_timeout(stream_fn, chunk_callback=received.append)
    assert exc_info.value.partial is True
    assert exc_info.value.no_retry is True
    assert received == ["part "]


def test_call_llm_raw_stream_no_retry_after_partial_callback(monkeypatch, mock_sleep):
    import utils.llm_utils as lu

    calls: list[int] = []
    received: list[str] = []

    class FakeLLM:
        def stream(self, _text, **kwargs):
            yield "片段"
            raise ConnectionError("connection reset by peer")

    monkeypatch.setattr(config, "ai_enabled", True)
    monkeypatch.setattr(lu, "check_api_config", lambda: (True, ""))
    monkeypatch.setattr(lu, "_clamp_prompt_text", lambda text, *_a: text)
    monkeypatch.setattr(lu, "_create_llm", lambda *_a, **_kw: calls.append(1) or FakeLLM())

    with pytest.raises(StreamInterruptedError):
        lu.call_llm_raw_stream("prompt", chunk_callback=received.append)

    assert len(calls) == 1
    assert received == ["片段"]
    assert mock_sleep == []


def test_call_llm_raw_stream_retries_partial_error_without_callback(monkeypatch, mock_sleep):
    import utils.llm_utils as lu

    calls: list[int] = []

    class FakeLLM:
        def stream(self, _text, **kwargs):
            if len(calls) == 1:
                yield "partial"
                raise ConnectionError("connection reset by peer")
            yield "完整回复"

    monkeypatch.setattr(config, "ai_enabled", True)
    monkeypatch.setattr(lu, "check_api_config", lambda: (True, ""))
    monkeypatch.setattr(lu, "_clamp_prompt_text", lambda text, *_a: text)
    monkeypatch.setattr(lu, "_create_llm", lambda *_a, **_kw: calls.append(1) or FakeLLM())

    assert lu.call_llm_raw_stream("prompt") == "完整回复"
    assert len(calls) == 2
    assert mock_sleep == [2.0]
