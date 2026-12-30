"""A bounded, synchronous health and model-membership probe."""

from __future__ import annotations

import math as _math
import os as _os
from collections.abc import Mapping as _Mapping
from dataclasses import dataclass as _dataclass
from typing import Any as _Any
from typing import Literal as _Literal

from modelrouter.utils._errors import bounded_excerpt as _bounded_excerpt
from modelrouter.utils._secrets import attach_log_filters, register_secret
from modelrouter.utils._secrets import redact_secret as _redact_secret
from modelrouter.utils._secrets import validate_api_key as _validate_api_key
from modelrouter.utils._transport import build_http_client
from modelrouter.utils._transport import loads_strict_json as _loads_strict_json
from modelrouter.utils.readiness import _model_names

__all__ = ["HealthReport", "probe_health"]


class _SecretOwner:
    """Weak-referenceable owner for one probe's credential."""


@_dataclass(frozen=True, slots=True)
class HealthReport:
    """Outcome of a health probe, including any parsed model names."""

    healthy: bool
    step: _Literal["health", "models"] | None
    status_code: int | None
    error: str | None
    models: tuple[str, ...]


def _exception_text(exc: Exception, key: str | None) -> str:
    name = type(exc).__name__
    try:
        message = str(exc)
    except Exception:
        message = ""
    return _bounded_excerpt(_redact_secret(name + ": " + message if message else name, key), limit=200)


def probe_health(
    base_url: str, *, model: str, api_key: str | None = None, timeout: float = 3.0,
    proxies: _Mapping[str, str] | str | None = None,
    ca_file: str | _os.PathLike[str] | None = None,
    connect_timeout: float | None = None,
) -> HealthReport:
    """Check health, then model membership; only invalid authentication raises."""
    key = _validate_api_key(api_key)
    client = None
    owner = None
    step: _Literal["health", "models"] = "health"
    status: int | None = None
    names: tuple[str, ...] = ()
    try:
        if not isinstance(base_url, str) or not base_url.strip():
            return HealthReport(False, "health", None, "base_url must not be blank", ())
        root = base_url.strip()
        if not root.startswith(("http://", "https://")):
            return HealthReport(False, "health", None, "base_url must use an http:// or https:// scheme", ())
        if not isinstance(model, str) or not model.strip():
            return HealthReport(False, "health", None, "model must not be blank", ())
        if (isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0
                or (isinstance(timeout, float) and not _math.isfinite(timeout))):
            return HealthReport(False, "health", None, "timeout must be positive", ())
        if connect_timeout is not None and (
            isinstance(connect_timeout, bool) or not isinstance(connect_timeout, (int, float))
            or connect_timeout <= 0 or not _math.isfinite(connect_timeout)
        ):
            return HealthReport(False, "health", None, "connect_timeout must be positive", ())
        connect_options: dict[str, _Any] = ({"connect_timeout": min(float(connect_timeout), float(timeout), 10.0)}
                           if connect_timeout is not None else {})
        root = root.rstrip("/")
        if root.endswith("/v1"):
            root = root[:-3]
        if ca_file is None:
            client = build_http_client(
                timeout=min(float(timeout), 10.0), proxies=proxies, async_=False, **connect_options,
            )
        else:
            client = build_http_client(
                timeout=min(float(timeout), 10.0), proxies=proxies, async_=False, ca_file=ca_file, **connect_options,
            )
        if key:
            owner = _SecretOwner()
            register_secret(owner, key)
            attach_log_filters()
        response = client.get(root + "/health")
        status = response.status_code
        if not 200 <= status < 300:
            report = HealthReport(False, step, status, f"HTTP {status}", ())
        else:
            step, status = "models", None
            headers = {"Authorization": "Bearer " + key} if key else {}
            response = client.get(root + "/v1/models", headers=headers)
            status = response.status_code
            if status != 200:
                excerpt = _bounded_excerpt(
                    _redact_secret(response.content.decode("utf-8", errors="replace"), key), limit=200,
                )
                error = f"HTTP {status}" + (": " + excerpt if excerpt else "")
                report = HealthReport(False, step, status, error, ())
            else:
                try:
                    parsed = _model_names(_loads_strict_json(response.content))
                except Exception:
                    parsed = None
                if parsed is None:
                    report = HealthReport(False, step, status, "malformed models reply", ())
                else:
                    names = tuple(parsed)
                    if model not in names:
                        error = _redact_secret("model not served: " + model, key)
                        if len(error) > 200:
                            error = error[:200] + " ... [truncated]"
                        report = HealthReport(False, step, status, error, names)
                    else:
                        report = HealthReport(True, None, None, None, names)
    except Exception as exc:
        report = HealthReport(False, step, status, _exception_text(exc, key), names)
    finally:
        try:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
        finally:
            # A propagated exception may keep this frame alive via its traceback.
            owner = None
    return report
