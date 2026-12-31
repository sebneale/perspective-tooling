"""Optional HTTP transport, shared error mapping and strict JSON decoding."""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import json
import math
import os
import re
import ssl
import stat
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from types import ModuleType
from typing import Any

from modelrouter.exceptions import (
    AuthenticationError,
    BackendError,
    BackendNotAvailable,
    BackendTimeout,
    ConfigurationError,
    ModelWrappersError,
    RequestRejected,
)
from modelrouter.utils._errors import bounded_excerpt
from modelrouter.utils._secrets import redact_secret, scrub_exception_chain

OPENAI_API_URL = "https://api.openai.com/v1"


def _httpx() -> ModuleType | None:
    try:
        return importlib.import_module("httpx2")
    except Exception:
        return None


def system_context() -> ssl.SSLContext:
    """Trust the system's certificates, without the places named by SSL_CERT_FILE and SSL_CERT_DIR."""
    if sys.platform == "win32":
        return ssl.create_default_context()  # Only this reads the certificate store of Windows.
    system = ssl.get_default_verify_paths()
    context = ssl.create_default_context(capath=system.openssl_capath)
    with contextlib.suppress(OSError):  # Many systems have only the folder.
        context.load_verify_locations(cafile=system.openssl_cafile)
    return context


def build_ssl_context(ca_file: str | os.PathLike[str] | None) -> ssl.SSLContext | None:
    """Add a configured certificate file to the system's default trust, without SSL_CERT_FILE and SSL_CERT_DIR.

    The file may hold CA certificates or a server certificate. Partial-chain verification in the
    standard-library default context adds a non-CA certificate as an extra trust anchor for itself only;
    neither its issuer nor other certificates from that issuer become trusted. This is not exclusive
    pinning: certificates that chain to the default trust store are still accepted.
    """
    if ca_file is None:
        return None
    if not isinstance(ca_file, (str, os.PathLike)):
        raise ConfigurationError("ca_file must be a string path or os.PathLike[str]")
    try:
        path = os.fspath(ca_file)
    except Exception as exc:
        raise ConfigurationError("Invalid ca_file path") from exc
    if not isinstance(path, str):
        raise ConfigurationError("ca_file must be a string path or os.PathLike[str]")
    if not path:
        raise ConfigurationError("ca_file must not be empty")
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            raise ConfigurationError(f"ca_file must be a regular file: {path}")
        context = system_context()
        context.load_verify_locations(cafile=path)
        # Examine the file independently: a CRL alone loads successfully, and
        # an already trusted certificate need not increase the default store.
        probe = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        probe.load_verify_locations(cafile=path)
        if not probe.cert_store_stats()["x509"]:
            raise ConfigurationError(f"ca_file contains no loadable certificate: {path}")
    except (OSError, TypeError, ValueError) as exc:
        raise ConfigurationError(f"Cannot load ca_file: {path}") from exc
    return context


def build_http_client(
    *, timeout: float | None, proxies: Mapping[str, str] | str | None = None, async_: bool,
    ca_file: str | os.PathLike[str] | None = None,
    connect_timeout: float | None = None,
) -> Any:
    if ca_file is not None:
        context = build_ssl_context(ca_file)
    httpx = _httpx()
    if httpx is None:
        raise ConfigurationError("httpx2 is required for HTTP transport")
    options: dict[str, Any] = {
        "trust_env": False, "follow_redirects": False,
        "timeout": None if timeout is None else float(timeout),
    }
    if connect_timeout is not None:
        options["timeout"] = httpx.Timeout(timeout, connect=connect_timeout)
    tls_options = {"verify": context} if ca_file is not None else {}
    options.update(tls_options)
    if proxies is not None and not isinstance(proxies, (str, Mapping)):
        raise ConfigurationError("proxies must be a proxy URL string, a mapping, or None")
    client = httpx.AsyncClient if async_ else httpx.Client
    if proxies is None:
        try:
            from modelrouter.utils._wake_transport import mounts
        except ImportError:
            pass
        else:
            wake_mounts = mounts(async_=async_, tls_options=tls_options)
            if wake_mounts:
                options["mounts"] = wake_mounts
        return client(**options)
    try:
        if isinstance(proxies, str):
            if not proxies:
                raise ValueError
            options["proxy"] = proxies
        else:
            if any(not isinstance(pattern, str) or not pattern or not isinstance(proxy, str) or not proxy
                   for pattern, proxy in proxies.items()):
                raise ValueError
            transport = httpx.AsyncHTTPTransport if async_ else httpx.HTTPTransport
            options["mounts"] = {
                pattern: transport(proxy=proxy, trust_env=False, **tls_options) for pattern, proxy in proxies.items()
            }
        return client(**options)
    except Exception:
        raise ConfigurationError("Invalid proxy configuration") from None


def close_http_client(client: Any, *, async_: bool) -> None:
    """Close a client that no SDK client took over."""
    if not async_:
        client.close()
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(client.aclose())
    else:
        loop.create_task(client.aclose())


def _read_failure(exc: BaseException, httpx: ModuleType | None) -> bool:
    pending = [exc]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        cls = type(current)
        if httpx is not None and isinstance(current, (httpx.ReadError, httpx.RemoteProtocolError)):
            return True
        if cls.__name__ in ("ReadError", "RemoteProtocolError") and any(
            cls.__module__ == root or cls.__module__.startswith(root + ".") for root in ("httpcore", "httpcore2")
        ):
            return True
        for child in (current.__cause__, current.__context__):
            if child is not None:
                pending.append(child)
    return False


def map_sdk_error(exc: BaseException, *, api_key: str | None = None) -> ModelWrappersError:
    try:
        mapped = _classify_sdk_error(exc, api_key=api_key)
    except Exception:
        mapped = BackendError("Backend request failed")
    mapped.__cause__ = exc
    scrub_exception_chain(mapped, api_key)
    return mapped


def _retry_after_s(exc: BaseException) -> float | None:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if not isinstance(headers, Mapping):
        return None
    value = next((v for k, v in headers.items() if str(k).lower() == "retry-after"), None)
    if not isinstance(value, str):
        return None
    value = value.strip(" \t")
    if value.isascii() and value.isdecimal():
        seconds = float(value)
        return seconds if math.isfinite(seconds) else None
    # Accept IMF-fixdate and the two obsolete HTTP-date formats, all in GMT.
    if not re.fullmatch(
        r"(?:[A-Za-z]{3}, [0-9]{2} [A-Za-z]{3} [0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT"
        r"|[A-Za-z]+, [0-9]{2}-[A-Za-z]{3}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT"
        r"|[A-Za-z]{3} [A-Za-z]{3} [ 0-9][0-9] [0-9]{2}:[0-9]{2}:[0-9]{2} [0-9]{4})", value,
    ):
        return None
    try:
        when = parsedate_to_datetime(value).replace(tzinfo=UTC)
    except (ValueError, OverflowError):
        return None
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


def _classify_sdk_error(exc: BaseException, *, api_key: str | None) -> ModelWrappersError:
    name = type(exc).__name__
    httpx = _httpx()
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(exc, "code", None)  # The Google SDK keeps the HTTP status there.
    code: int | None = None
    server_message: str | None = None
    category: type[BackendError] | type[BackendNotAvailable] | type[AuthenticationError] = BackendError
    message = "Backend request failed"
    if isinstance(exc, TimeoutError) or "Timeout" in name:
        category = BackendTimeout
    elif _read_failure(exc, httpx):
        message = "Backend transient response read failure"
    elif "Connection" in name:
        category = BackendNotAvailable
    elif isinstance(status, int) and not isinstance(status, bool):
        code = status
        text = getattr(exc, "message", None)
        if not isinstance(text, str) or not text:
            text = str(exc)
        if text:
            server_message = bounded_excerpt(redact_secret(text, api_key))
        if status in (401, 403):
            category = AuthenticationError
        elif status in (408, 504):
            category = BackendTimeout
        elif status == 429:
            category = BackendError
        elif 400 <= status < 500:
            category = RequestRejected
        elif 300 <= status < 400:
            category = BackendNotAvailable
            message = "Redirect refused"
    elif httpx is not None and isinstance(exc, (httpx.HTTPError, httpx.InvalidURL, httpx.CookieConflict)):
        if isinstance(exc, httpx.TimeoutException):
            category = BackendTimeout
        elif isinstance(exc, (httpx.NetworkError, httpx.ProxyError, httpx.UnsupportedProtocol)):
            category = BackendNotAvailable
    elif any(word in name for word in ("Connection", "Network", "Transport", "Resolve", "DNS")):
        category = BackendNotAvailable
    body = getattr(exc, "body", None)
    if code is None and category is BackendError and isinstance(body, Mapping) and isinstance(body.get("message"), str):
        server_message = bounded_excerpt(redact_secret(body["message"], api_key))  # An error event inside a stream.
    error = category(message, status_code=code, server_message=server_message)
    if isinstance(error, BackendError):
        error.retry_after_s = _retry_after_s(exc)
    return error


def loads_strict_json(text: str | bytes | bytearray) -> Any:
    def constant(value: str) -> Any:
        raise ValueError("Non-finite JSON constant: " + value)

    def finite_float(value: str) -> float:
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("Non-finite JSON number")
        return result

    try:
        return json.loads(text, parse_constant=constant, parse_float=finite_float)
    except (TypeError, RecursionError) as exc:
        raise ValueError("Invalid JSON input") from exc
