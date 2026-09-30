"""Ledger's Python client: a thin HTTP client and a `@trace` tracer. Needs only httpx.

    client = LedgerClient("http://127.0.0.1:8080", api_key)
    tracer = Tracer(client, agent="support-bot", model="some-model")

    @tracer.tool
    def lookup(order_id: str) -> dict: ...

    @tracer.trace
    def answer(question: str) -> str:
        tracer.record_context(docs)
        return ...

One call of a traced function is one trace with one turn: input = its first argument, output = its
return value, plus every `@tracer.tool` call and `record_context` made inside it. Sending happens on
a background thread through a bounded queue: the agent never waits on Ledger and never sees a Ledger
error; a full queue drops the trace and counts it (ADR-014). POST /v1/traces is idempotent, so the
client retries 429 / 5xx / network errors safely.
"""

from __future__ import annotations

import contextvars
import functools
import inspect
import logging
import queue
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx

log = logging.getLogger("ledger.client")

RETRYABLE = {429, 500, 502, 503, 504}


class LedgerError(Exception):
    def __init__(self, message: str, status: int | None = None, detail: Any = None):
        super().__init__(message)
        self.status, self.detail = status, detail


class TraceConflict(LedgerError):
    """The trace_id was already ingested with a different payload (409)."""


class LedgerClient:
    """Thin client over the HTTP API. Retries only what is safe and transient (ADR-014)."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 10.0,
        max_retries: int = 4,
        backoff_s: float = 0.5,
        max_backoff_s: float = 10.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
            transport=transport,
        )
        self.max_retries, self.backoff_s, self.max_backoff_s, self._sleep = (
            max_retries, backoff_s, max_backoff_s, sleep,
        )  # fmt: skip

    def __enter__(self) -> LedgerClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _delay(self, attempt: int, response: httpx.Response | None) -> float:
        if response is not None and response.status_code == 429:
            try:
                return min(float(response.headers.get("Retry-After", "")), self.max_backoff_s)
            except ValueError:
                pass
        return min(self.backoff_s * 2**attempt, self.max_backoff_s)

    def send(self, method: str, path: str, **kw) -> httpx.Response:
        """One logical request with the retry policy above; returns the successful response."""
        attempt = 0
        while True:
            response = None
            try:
                response = self._http.request(method, path, **kw)
            except httpx.TransportError as exc:
                error: LedgerError = LedgerError(f"{method} {path}: {type(exc).__name__}: {exc}")
            else:
                if response.status_code < 400:
                    return response
                detail = _detail(response)
                cls = TraceConflict if response.status_code == 409 else LedgerError
                error = cls(
                    f"{method} {path}: HTTP {response.status_code}: {detail}", response.status_code, detail
                )
                if response.status_code not in RETRYABLE:
                    raise error
            if attempt >= self.max_retries:
                raise error
            self._sleep(self._delay(attempt, response))
            attempt += 1

    def request(self, method: str, path: str, **kw) -> Any:
        return self.send(method, path, **kw).json()

    def post_trace(self, payload: dict) -> dict:
        return self.request("POST", "/v1/traces", json=payload)

    def ingest(self, payload: dict) -> tuple[dict, bool]:
        """POST a trace; returns (body, replayed). replayed = the server already had this exact trace."""
        response = self.send("POST", "/v1/traces", json=payload)
        return response.json(), response.headers.get("Idempotent-Replay") == "true"

    def get_turn(self, turn_id: str) -> dict:
        return self.request("GET", f"/v1/turns/{turn_id}")


def _detail(response: httpx.Response) -> Any:
    try:
        return response.json().get("detail")
    except (ValueError, AttributeError):
        return response.text[:200]


_current: contextvars.ContextVar[dict | None] = contextvars.ContextVar("ledger_turn", default=None)
_STOP = object()


class Tracer:
    """Records traced calls as Ledger turns and ships them without blocking the caller."""

    def __init__(
        self,
        client: Any,
        *,
        agent: str | None = None,
        model: str | None = None,
        queue_size: int = 1000,
        background: bool = True,
    ):
        self.client, self.agent, self.model = client, agent, model
        self._lock = threading.Lock()
        self._counts = {"sent": 0, "failed": 0, "dropped": 0}
        self._last_turn_ids: list[str] = []
        self._queue: queue.Queue | None = None
        if background:
            self._queue = queue.Queue(maxsize=queue_size)
            self._thread = threading.Thread(target=self._drain, name="ledger-tracer", daemon=True)
            self._thread.start()

    # -- recording

    def trace(self, fn: Callable | None = None) -> Callable:
        if fn is None:
            return self.trace

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args, **kwargs):
                if _current.get() is not None:
                    return await fn(*args, **kwargs)
                turn, token = self._begin(args, kwargs)
                try:
                    result = await fn(*args, **kwargs)
                except BaseException as exc:
                    self._end(turn, token, None, exc)
                    raise
                self._end(turn, token, result, None)
                return result

            return async_wrapper

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if _current.get() is not None:  # nested traced call: part of the outer turn
                return fn(*args, **kwargs)
            turn, token = self._begin(args, kwargs)
            try:
                result = fn(*args, **kwargs)
            except BaseException as exc:
                self._end(turn, token, None, exc)
                raise
            self._end(turn, token, result, None)
            return result

        return wrapper

    def tool(self, fn: Callable | None = None, *, name: str | None = None) -> Callable:
        if fn is None:
            return functools.partial(self.tool, name=name)
        tool_name = name or fn.__name__
        signature = inspect.signature(fn)

        def arguments(args, kwargs) -> dict:
            try:
                bound = signature.bind(*args, **kwargs)
                bound.apply_defaults()
                return {k: _jsonable(v) for k, v in bound.arguments.items()}
            except TypeError:
                return {}

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args, **kwargs):
                start = time.perf_counter()
                try:
                    result = await fn(*args, **kwargs)
                except Exception as exc:
                    self.record_tool_call(tool_name, arguments(args, kwargs), None, _err(exc), _ms(start))
                    raise
                self.record_tool_call(tool_name, arguments(args, kwargs), result, None, _ms(start))
                return result

            return async_wrapper

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            start = time.perf_counter()
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:
                self.record_tool_call(tool_name, arguments(args, kwargs), None, _err(exc), _ms(start))
                raise
            self.record_tool_call(tool_name, arguments(args, kwargs), result, None, _ms(start))
            return result

        return wrapper

    def record_tool_call(
        self, name: str, arguments: dict | None = None, result: Any = None, error: str | None = None,
        duration_ms: float | None = None,
    ) -> None:  # fmt: skip
        turn = _current.get()
        if turn is not None:
            turn["tool_calls"].append(
                {
                    "name": name,
                    "arguments": arguments or {},
                    "result": _jsonable(result),
                    "error": error,
                    "duration_ms": duration_ms,
                }  # fmt: skip
            )

    def record_context(self, documents: list[str]) -> None:
        turn = _current.get()
        if turn is not None:
            turn["retrieved_context"].extend(str(d) for d in documents)

    def _begin(self, args, kwargs):
        first = args[0] if args else next(iter(kwargs.values()), None)
        turn = {
            "turn_index": 0,
            "input": None if first is None else str(first),
            "output": None,
            "retrieved_context": [],
            "tool_calls": [],
            "model": self.model,
            "metadata": {},
        }
        return turn, _current.set(turn)

    def _end(self, turn: dict, token, result: Any, exc: BaseException | None) -> None:
        _current.reset(token)
        if exc is not None:
            turn["metadata"]["error"] = _err(exc)
        elif result is not None:
            turn["output"] = str(result)
        payload = {"trace_id": uuid.uuid4().hex, "agent": self.agent, "turns": [turn]}
        if self._queue is None:
            self._send(payload)
            return
        try:
            self._queue.put_nowait(payload)
        except queue.Full:
            self._count("dropped")

    # -- shipping

    def _send(self, payload: dict) -> None:
        try:
            response = self.client.post_trace(payload)
        except Exception as exc:  # noqa: BLE001 - a Ledger failure must never reach the agent
            log.warning("ledger: trace %s not sent: %s", payload["trace_id"], exc)
            self._count("failed")
            return
        with self._lock:
            self._counts["sent"] += 1
            self._last_turn_ids = list((response or {}).get("turn_ids", []))

    def _drain(self) -> None:
        assert self._queue is not None
        while True:
            item = self._queue.get()
            try:
                if item is _STOP:
                    return
                self._send(item)
            finally:
                self._queue.task_done()

    def _count(self, key: str) -> None:
        with self._lock:
            self._counts[key] += 1

    def stats(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)

    def last_turn_ids(self) -> list[str]:
        with self._lock:
            return list(self._last_turn_ids)

    def flush(self, timeout: float | None = None) -> bool:
        """Wait until every queued trace has been sent or failed. False on timeout."""
        if self._queue is None:
            return True
        deadline = None if timeout is None else time.monotonic() + timeout
        while self._queue.unfinished_tasks:
            if deadline is not None and time.monotonic() > deadline:
                return False
            time.sleep(0.01)
        return True

    def close(self, timeout: float = 10.0) -> None:
        if self._queue is not None and self._thread.is_alive():
            self.flush(timeout)
            self._queue.put(_STOP)
            self._thread.join(timeout)


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 3)


def _err(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    return repr(value)
