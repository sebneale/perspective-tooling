"""Module modelrouter.utils._http."""
from __future__ import annotations

import asyncio
import http.client
import io
import json
import threading
import time
from collections.abc import Awaitable, Callable
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, getproxies, proxy_bypass, urlopen

from modelrouter.exceptions import BackendError, BackendNotAvailable, BackendTimeout, ConfigurationError
from modelrouter.utils._errors import bounded_excerpt

TRANSIENT_STATUSES = frozenset((408, 429, 500, 502, 503, 504))
_NullLog = Callable[[str], None]
__all__ = ("KeepAliveConnection", "apost_json", "post_json", "TRANSIENT_STATUSES")
def _sleep_backoff(delay: float) -> float:
    if delay > 0:
        time.sleep(delay)
    return delay * 2.0
async def _asleep_backoff(delay: float) -> float:
    if delay > 0:
        await asyncio.sleep(delay)
    return delay * 2.0
class KeepAliveConnection:
    """A lazy connection restricted to one origin."""
    def __init__(self, base_url: str, *, timeout: float) -> None:
        self._lock = threading.Lock()
        self._conn: http.client.HTTPConnection | None = None
        self._timeout = timeout
        try:
            base = urlsplit(base_url)
            self._origin = (base.scheme.lower(), base.hostname, base.port)
        except ValueError:
            self._origin = ("", None, None)

    def _connect(self) -> http.client.HTTPConnection:
        scheme, host, port = self._origin
        # Keep invalid-origin handling in the stdlib constructor, including None hosts.
        factory: Callable[..., http.client.HTTPConnection] = (
            http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
        )
        return factory(host, port, timeout=self._timeout)
    def usable_for(self, url: str) -> bool:
        try:
            target = urlsplit(url)
            origin = (target.scheme.lower(), target.hostname, target.port)
            return bool(origin[0] in ("http", "https") and origin[1]
                        and origin == self._origin
                        and (not getproxies().get(origin[0]) or proxy_bypass(target.netloc)))
        except Exception:
            return False
    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def _close_locked(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    def request(self, url: str, body: bytes, headers: dict[str, str]) -> tuple[int, str, str]:
        with self._lock:
            return self._request_locked(url, body, headers)

    def _request_locked(self, url: str, body: bytes, headers: dict[str, str]) -> tuple[int, str, str]:
        target = urlsplit(url)
        path = (target.path or "/") + ("?" + target.query if target.query else "")
        attempt = 0
        while True:
            try:
                if self._conn is None:
                    self._conn = self._connect()
                self._conn.request("POST", path, body, headers)
                response = self._conn.getresponse()
                raw = response.read().decode("utf-8", errors="replace")
                if response.will_close:
                    self._close_locked()
                if response.status in (301, 302, 303, 307, 308):
                    raise _RedirectNotFollowed(response.status)
                return response.status, response.reason, raw
            except http.client.RemoteDisconnected:
                self._close_locked()
                if attempt:
                    raise
                attempt += 1
            except (HTTPException, OSError):
                self._close_locked()
                raise
class _RedirectNotFollowed(Exception):
    """Signal that urllib must handle a redirect."""
    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status
def _decoded_object(raw: str) -> dict[str, Any]:
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value
def post_json(
    url: str, payload: dict[str, Any], *, timeout: float, retries: int, backoff: float,
    status_exc: Callable[[int], type[Exception]], subject: str, parse_subject: str, log: _NullLog,
    log_prefix: str, connection: KeepAliveConnection | None=None,
) -> dict[str, Any]:
    if retries < 0:
        raise ConfigurationError("request_retries must be non-negative")
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    for attempt in range(retries + 1):
        try:
            pooled = None
            if connection is not None and connection.usable_for(url) and connection._lock.acquire(blocking=False):
                try:
                    try:
                        pooled = connection._request_locked(url, body, headers)
                    except _RedirectNotFollowed:
                        pass
                finally:
                    connection._lock.release()
            if pooled is None:
                # noqa reason: the caller of this helper chooses the address.
                with urlopen(Request(url, data=body, headers=headers), timeout=timeout) as response:  # noqa: S310
                    raw = response.read().decode("utf-8", errors="replace")
                    status = getattr(response, "status", 200)
                    reason = getattr(response, "reason", "")
            else:
                status, reason, raw = pooled
            if status != 200:
                # urllib accepts absent headers at runtime; preserve the exception's hdrs.
                error_factory: Callable[..., HTTPError] = HTTPError
                raise error_factory(url, status, reason, None, io.BytesIO(raw.encode("utf-8")))
            return _decoded_object(raw)
        except HTTPError as exc:
            try:
                raw = exc.read().decode("utf-8", errors="replace")
            except Exception:
                raw = ""
            if exc.code not in TRANSIENT_STATUSES or attempt == retries:
                raise status_exc(exc.code)(
                    f"{subject} HTTP {exc.code} at {url}: {bounded_excerpt(raw or exc.reason)}"
                ) from exc
        except (TimeoutError, URLError, HTTPException, OSError, ValueError) as exc:
            if attempt == retries:
                if isinstance(exc, TimeoutError) or (
                    isinstance(exc, URLError)
                    and (isinstance(exc.reason, TimeoutError) or "timed out" in str(exc.reason).lower())
                ):
                    raise BackendTimeout(f"{subject} timed out") from exc
                if isinstance(exc, ValueError):
                    raise BackendError(f"Failed to parse JSON from {parse_subject}.") from exc
                raise BackendNotAvailable(f"{subject} connection dropped at {url}") from exc
        log(f"{log_prefix} Retrying request")
        backoff = _sleep_backoff(backoff)
    raise AssertionError("Retry loop exhausted without a result")
async def apost_json(
    url: str, payload: dict[str, Any], *, session_provider: Callable[[], Awaitable[Any]], aiohttp: Any,
    timeout: float, retries: int, backoff: float, status_exc: Callable[[int], type[Exception]],
    parse_subject: str, log: _NullLog, log_prefix: str,
) -> dict[str, Any]:
    if retries < 0:
        raise ConfigurationError("request_retries must be non-negative")
    for attempt in range(retries + 1):
        try:
            session = await session_provider()
            async with session.post(
                url, json=payload, headers={"Content-Type": "application/json"},
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as response:
                if response.status != 200:
                    raw = await response.text()
                    if response.status not in TRANSIENT_STATUSES or attempt == retries:
                        raise status_exc(response.status)(f"HTTP {response.status}: {bounded_excerpt(raw)}")
                else:
                    value = await response.json()
                    if not isinstance(value, dict):
                        raise ValueError("Expected a JSON object")
                    return value
        except (TimeoutError, aiohttp.ClientError, ValueError, RuntimeError) as exc:
            if isinstance(exc, RuntimeError) and "Session is closed" not in str(exc):
                raise
            if attempt == retries:
                error: type[BackendError | BackendNotAvailable]
                if isinstance(exc, TimeoutError):
                    error = BackendTimeout
                elif isinstance(exc, (aiohttp.ContentTypeError, ValueError)):
                    error = BackendError
                else:
                    error = BackendNotAvailable
                raise error(f"Request failed for {parse_subject}") from exc
        log(f"{log_prefix} Retrying request")
        backoff = await _asleep_backoff(backoff)
    raise AssertionError("Retry loop exhausted without a result")
