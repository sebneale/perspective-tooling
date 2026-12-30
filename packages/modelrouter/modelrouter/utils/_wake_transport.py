"""Caller-owned readiness observations and narrowly classified wake retries."""
from __future__ import annotations

import asyncio
import concurrent.futures
import ssl
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from typing import Any, cast

import httpx2 as httpx

from modelrouter import wake
from modelrouter.endpoint import _LOCALAI
from modelrouter.exceptions import AuthenticationError

OBSERVATION_BOUND = 3.0
_replay_enabled = ContextVar("wake_replay_enabled", default=True)


def with_current_context[T](operation: Callable[[], T]) -> Callable[[], T]:
    """Capture the caller's context for one thread or worker submission."""
    context = copy_context()
    return lambda: context.run(operation)


@contextmanager
def disable_replay() -> Iterator[None]:
    """Prevent wake mounts and replay in this context, including lazy client creation.

    Threads may start with a fresh context. Wrap each worker operation with
    with_current_context inside this block before submitting it.
    """
    token = _replay_enabled.set(False)
    try:
        yield
    finally:
        _replay_enabled.reset(token)


def permitted() -> bool:
    """Invalid configuration is inert, including when a client is constructed."""
    try:
        return _replay_enabled.get() and not wake._disabled() and wake.test_run_reason() is None and wake.configured()
    except Exception:
        return False


def _tls(exc: BaseException) -> bool:
    pending = [exc]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, ssl.SSLError):
            return True
        pending.extend(child for child in (current.__cause__, current.__context__) if child is not None)
    return False


def _service(request: httpx.Request) -> str | None:
    if (not _replay_enabled.get() or request.method != "POST" or request.extensions.get("modelrouter_wake") is False
            or request.extensions.get("pbawrapper_wake") is False):
        return None
    for service, (origin, _) in _LOCALAI.items():
        url = httpx.URL(origin)
        if (request.url.scheme, request.url.host, request.url.port) == ("https", url.host, url.port):
            return service
    return None


def _replayable(request: httpx.Request) -> bool:
    try:
        _ = request.content
        return True
    except httpx.RequestNotRead:
        # SDK multipart-from-bytes is finite and repeatable. Do not consume
        # arbitrary user streams or file handles to discover replayability.
        fields = getattr(request.stream, "fields", None)
        if fields is None or not all(isinstance(getattr(field, "file", b""), (bytes, str)) for field in fields):
            return False
        request.read()
        return True


def _poll_request(original: httpx.Request, service: str, path: str, bearer: str | None) -> httpx.Request:
    url = httpx.URL(_LOCALAI[service][0] + path)
    headers = {}
    if (bearer is not None and url.scheme == "https"
            and (url.host, url.port) == (original.url.host, original.url.port)):
        headers["Authorization"] = bearer
    return httpx.Request("GET", url, headers=headers,
                         extensions={"timeout": dict.fromkeys(("connect", "read", "write", "pool"),
                                                              OBSERVATION_BOUND)})


class _CancelledObservation(Exception):
    pass


class _Common:
    def __init__(self, inner: Any, *, permission: Callable[[], bool] = permitted,
                 gate: Callable[[], bool] = wake._gate_active,
                 join: Any = wake._join, clock: Any = None,
                 waiter_factory: Any = wake._Waiter, ssh: Any = None) -> None:
        self.inner, self.permission, self.gate, self.join = inner, permission, gate, join
        self.clock = clock or wake._Clock()
        self.waiter_factory, self.ssh = waiter_factory, ssh

    def _waiter(self, request: httpx.Request, service: str, observe: wake.Observe,
                start: bool, arrived: float, *, cancelled: threading.Event | None = None) -> Any:
        def join() -> Any:
            # This narrows the cancellation window; it does not close it atomically.
            if cancelled is not None and cancelled.is_set():
                return None, 0
            # Permission can change while a waiter is polling. Never start a
            # flight after that change, even if the gate originally allowed it.
            return self.join(start=start) if self.permission() else (None, 0)

        waiter = self.waiter_factory(service, wake.DEFAULT_TIMEOUT, observe,
                                     key=request.headers.get("Authorization"), clock=self.clock,
                                     join=join, ssh=self.ssh)
        waiter.started = arrived
        waiter.next_progress = arrived + wake.PROGRESS
        return waiter


class WakeTransport(_Common, httpx.BaseTransport):
    def _wait(self, request: httpx.Request, service: str, start: bool, arrived: float) -> None:
        def observe(service: str, path: str, bearer: str | None) -> int | None:
            try:
                response = self.inner.handle_request(_poll_request(request, service, path, bearer))
                try:
                    return int(response.status_code)
                finally:
                    response.close()
            except (httpx.HTTPError, ssl.SSLError) as exc:
                if _tls(exc):
                    raise wake.WakeError("tls", port=httpx.URL(_LOCALAI[service][0]).port) from None
                return None

        try:
            self._waiter(request, service, observe, start, arrived).wait()
        except AuthenticationError:
            pass

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        arrived = self.clock.monotonic()
        service = _service(request)
        replay = _replayable(request) if service else False
        if service and self.permission() and self.gate():
            self._wait(request, service, False, arrived)
        try:
            return cast(httpx.Response, self.inner.handle_request(request))
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            if not service or not replay or _tls(exc) or not self.permission():
                raise
            self._wait(request, service, True, arrived)
        # Outside the handler: a second connection failure cannot re-enter it.
        return cast(httpx.Response, self.inner.handle_request(request))

    def close(self) -> None:
        self.inner.close()


class AsyncWakeTransport(_Common, httpx.AsyncBaseTransport):
    async def _wait(self, request: httpx.Request, service: str, start: bool, arrived: float) -> None:
        loop = asyncio.get_running_loop()
        cancelled = threading.Event()

        async def poll(service: str, path: str, bearer: str | None) -> int | None:
            try:
                response = await self.inner.handle_async_request(_poll_request(request, service, path, bearer))
                try:
                    return int(response.status_code)
                finally:
                    await response.aclose()
            except (httpx.HTTPError, ssl.SSLError) as exc:
                if _tls(exc):
                    raise wake.WakeError("tls", port=httpx.URL(_LOCALAI[service][0]).port) from None
                return None

        def observe(service: str, path: str, bearer: str | None) -> int | None:
            if cancelled.is_set():
                raise _CancelledObservation
            future = asyncio.run_coroutine_threadsafe(poll(service, path, bearer), loop)
            try:
                return future.result(OBSERVATION_BOUND)
            except concurrent.futures.TimeoutError:
                future.cancel()
                if cancelled.is_set():
                    raise _CancelledObservation from None
                return None

        try:
            await self._waiter(request, service, observe, start, arrived, cancelled=cancelled).await_ready()
        except AuthenticationError:
            pass
        finally:
            cancelled.set()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        arrived = self.clock.monotonic()
        service = _service(request)
        replay = _replayable(request) if service else False
        if service and self.permission() and self.gate():
            await self._wait(request, service, False, arrived)
        try:
            return cast(httpx.Response, await self.inner.handle_async_request(request))
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            if not service or not replay or _tls(exc) or not self.permission():
                raise
            await self._wait(request, service, True, arrived)
        return cast(httpx.Response, await self.inner.handle_async_request(request))

    async def aclose(self) -> None:
        await self.inner.aclose()


def mounts(*, async_: bool, tls_options: dict[str, Any]) -> dict[str, Any]:
    if not _replay_enabled.get() or not permitted():
        return {}
    host = httpx.URL(next(iter(_LOCALAI.values()))[0]).host
    transport = httpx.AsyncHTTPTransport if async_ else httpx.HTTPTransport
    wrapper = AsyncWakeTransport if async_ else WakeTransport
    return {f"https://{host}": wrapper(transport(trust_env=False, **tls_options))}
