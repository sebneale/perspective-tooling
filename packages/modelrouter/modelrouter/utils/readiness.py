"""Synchronous model discovery and a schema-constrained readiness canary."""

from __future__ import annotations

import json
import os
import ssl
import time
import urllib.error as urllib_error
import urllib.request as urllib_request
from email.message import Message
from typing import IO, TYPE_CHECKING, Any

from modelrouter.exceptions import AuthenticationError, BackendError, BackendNotAvailable, ConfigurationError
from modelrouter.utils._secrets import validate_api_key
from modelrouter.utils._transport import build_ssl_context, system_context

if TYPE_CHECKING:
    from modelrouter.generation import LLM

__all__ = ["wait_for_server", "smoke_guided_json"]

_CANARY_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"const": "XJ-7"}},
    "required": ["answer"],
    "additionalProperties": False,
}
_CANARY_PROMPT = "Produce a JSON object conforming to the supplied schema."
_POLL_REQUEST_TIMEOUT = 3.0


def _model_names(payload: Any) -> list[str] | None:
    """Recognize string ids in an OpenAI-compatible data list."""
    if isinstance(payload, dict):
        values = payload.get("data")
        if isinstance(values, list):
            return [value["id"] for value in values if isinstance(value, dict) and isinstance(value.get("id"), str)]
    return None


class _NoRedirect(urllib_request.HTTPRedirectHandler):
    """A redirect must not carry the bearer key to another place."""

    def redirect_request(
        self, req: urllib_request.Request, fp: IO[bytes], code: int, msg: str, headers: Message, newurl: str,
    ) -> None:
        return None


def _open(request: str | urllib_request.Request, *, timeout: float, context: ssl.SSLContext | None) -> Any:
    return urllib_request.build_opener(
        urllib_request.ProxyHandler({}), _NoRedirect(), urllib_request.HTTPSHandler(context=context),
    ).open(request, timeout=timeout)


def _try_endpoint(
    url: str, request_timeout: float, *, api_key: str | None = None, context: ssl.SSLContext | None = None,
) -> list[str] | None:
    """Treat an unsuccessful transport or unrecognized body as not ready.

    A refused key raises at once, because waiting cannot repair it. Environment
    proxies are not used and redirects are not followed.
    """
    try:
        request: str | urllib_request.Request = url
        if api_key is not None:
            headers = {"Authorization": f"Bearer {api_key}"}
            request = urllib_request.Request(url, headers=headers)  # noqa: S310 (wait_for_server checks the scheme)
        with _open(request, timeout=request_timeout, context=context) as opened:
            return _model_names(json.loads(opened.read()))
    except urllib_error.HTTPError as exc:
        exc.close()
        if exc.code in (401, 403):
            raise AuthenticationError("Server refused the readiness request", status_code=exc.code) from None
        return None
    except (urllib_error.URLError, OSError):
        return None
    except Exception:
        return None


def wait_for_server(
    base_url: str, *, timeout: float = 60.0, interval: float = 1.0, api_key: str | None = None,
    ca_file: str | os.PathLike[str] | None = None,
) -> list[str]:
    """Poll model discovery until ready, validating configuration before timing."""
    root = base_url.strip()
    if not root:
        raise ConfigurationError("base_url must not be blank")
    if timeout <= 0:
        raise ConfigurationError("timeout must be positive")
    if interval <= 0:
        raise ConfigurationError("interval must be positive")
    if not root.startswith(("http://", "https://")):
        raise ConfigurationError("base_url must use an http:// or https:// scheme")
    key = validate_api_key(api_key)
    context = build_ssl_context(ca_file)
    if context is None and root.startswith("https://"):
        context = system_context()  # urllib would take trust from SSL_CERT_FILE and SSL_CERT_DIR.
    root = root.rstrip("/").removesuffix("/v1")
    deadline = time.monotonic() + timeout
    remaining = timeout
    while True:
        names = _try_endpoint(
            root + "/v1/models", min(remaining, _POLL_REQUEST_TIMEOUT), api_key=key, context=context,
        )
        if names is not None:
            return names
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise BackendNotAvailable("Server readiness deadline expired")
        time.sleep(min(interval, remaining))
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise BackendNotAvailable("Server readiness deadline expired")


def smoke_guided_json(llm: LLM, *, prompt: str = _CANARY_PROMPT) -> None:
    """Check that one guided generation returns exactly the canary object."""
    result = llm.generate_json(prompt=prompt, output_schema=_CANARY_SCHEMA, temperature=0.0, max_new_tokens=64)
    if result != {"answer": "XJ-7"}:
        raise BackendError("Guided JSON canary did not match the required object")
