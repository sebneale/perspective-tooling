"""Google SDK client over the package's own HTTP clients."""

from __future__ import annotations

import os
import ssl
from collections.abc import Mapping
from typing import Any, NamedTuple

from modelrouter.endpoint import _GEMINI_API_ORIGIN
from modelrouter.utils._transport import build_http_client, close_http_client


class GeminiClient(NamedTuple):
    """An SDK client with the two HTTP clients made for it, which the SDK never closes itself."""

    sdk: Any
    http: Any
    async_http: Any

    def close(self) -> None:
        try:
            self.sdk.close()
        finally:
            self.http.close()

    async def aclose(self) -> None:
        try:
            await self.sdk.aio.aclose()
        finally:
            await self.async_http.aclose()


def build_gemini_client(
    genai: Any, types: Any, *, api_key: str, api_version: str | None, timeout: float | None,
    proxies: Mapping[str, str] | str | None, ca_file: str | os.PathLike[str] | None,
) -> GeminiClient:
    """Give the SDK both HTTP clients and the address: then no environment variable decides where the key goes."""
    # The SDK would otherwise read SSL_CERT_FILE for its websocket feature. This package does not use that
    # feature, so its context trusts no certificate.
    options: dict[str, Any] = {
        "async_client_args": {"ssl": ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)}, "base_url": _GEMINI_API_ORIGIN,
    }
    if api_version:
        options["api_version"] = api_version
    if timeout is not None:
        options["timeout"] = int(timeout * 1000)
    http = build_http_client(timeout=timeout, proxies=proxies, async_=False, ca_file=ca_file)
    async_http = None
    try:
        async_http = build_http_client(timeout=timeout, proxies=proxies, async_=True, ca_file=ca_file)
        http_options = types.HttpOptions(**options, httpx_client=http, httpx_async_client=async_http)
        sdk = genai.Client(vertexai=False, api_key=api_key, http_options=http_options)
        return GeminiClient(sdk, http, async_http)
    except Exception:
        close_http_client(http, async_=False)
        if async_http is not None:
            close_http_client(async_http, async_=True)
        raise
