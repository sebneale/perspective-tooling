"""Module modelrouter.utils._errors."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_SECRET_PARAM_SEGMENTS = frozenset((
    "key", "apikey", "token", "password", "passwd", "secret", "credential", "credentials", "authorization", "auth",
))
_REDACTED = "***"
__all__ = ("bounded_excerpt", "is_secret_param", "redact_params")
def bounded_excerpt(value: object, *, limit: int=1000) -> str:
    text = str(value).strip()
    return text[:limit] + " ... [truncated]" if len(text) > limit else text
def is_secret_param(name: str) -> bool:
    return re.split(r"[_\-.]", name.lower())[-1] in _SECRET_PARAM_SEGMENTS
def redact_params(params: Mapping[str, Any]) -> dict[str, Any]:
    return {key: _REDACTED if is_secret_param(key) else value for key, value in params.items()}
