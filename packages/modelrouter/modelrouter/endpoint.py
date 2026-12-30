"""Connection metadata with call-time key reads; secrets are never cached here.

Returned keyword dictionaries are transient call inputs and must not be logged
or persisted. CA paths compose the receivers' existing verified transports.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit

from modelrouter._reserved_env import RESERVED_AGENT_AUTH_ENV
from modelrouter.exceptions import ConfigurationError
from modelrouter.utils._secrets import validate_api_key

if TYPE_CHECKING:
    from modelrouter.audio import Transcriber
    from modelrouter.embeddings import Embedder
    from modelrouter.generation import LLM
    from modelrouter.utils.health import HealthReport

__all__ = ("Endpoint", "llm_for", "embedder_for", "transcriber_for", "probe", "wait_for")

_GEMINI_API_ORIGIN = "https://generativelanguage.googleapis.com"
_LOCALAI = {
    "qwen": ("https://192.0.2.10:8440", "qwen3.8-27b"),
    "gemma": ("https://192.0.2.10:8441", "gemma4:26b-a4b-it"),
    "whisper": ("https://192.0.2.10:8442", "whisper-large-v3-turbo"),
    "embed": ("https://192.0.2.10:8443", "embeddinggemma:300m"),
}
# Built-in coverage stays fixed when callers replace a LocalAI URL or served model.
_LOCALAI_ORIGINS = {service: (url,) for service, (url, _) in _LOCALAI.items()}


def _validate_timeout(value: object, name: str) -> None:
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0
            or (isinstance(value, float) and not math.isfinite(value))):
        raise ConfigurationError(f"{name} must be finite and positive")


@dataclass(frozen=True, slots=True, repr=False)
class Endpoint:
    """Immutable paths and metadata; keys are read at call time, never cached."""

    base_url: str
    model: str
    backend: Literal["vllm", "openai", "gemini", "llama_cpp", "anthropic"]
    key_file: Path | None = None
    ca_file: Path | None = None
    timeout_seconds: float = 120.0
    connect_timeout_seconds: float = 10.0
    request_retries: int = 1
    label: str = ""
    key_env: str | None = None
    key_origins: tuple[str, ...] = ()
    short_lived: bool = False
    readiness_timeout_seconds: float = 3.0
    readiness_check: bool | None = None

    def __post_init__(self) -> None:
        try:
            if not isinstance(self.base_url, str) or any(c.isspace() for c in self.base_url):
                raise ValueError
            url = urlsplit(self.base_url)
            if (url.scheme not in ("http", "https") or not url.hostname
                    or "?" in self.base_url or "#" in self.base_url or url.username is not None
                    or any(ord(c) < 32 or ord(c) == 127 for c in self.base_url)):
                raise ValueError
            _ = url.port
        except ValueError:
            raise ConfigurationError("base_url must be HTTP/HTTPS with a host and no query, fragment or credentials") \
                from None
        if not isinstance(self.model, str) or not self.model.strip():
            raise ConfigurationError("model must be a non-empty string")
        if self.backend not in ("vllm", "openai", "gemini", "llama_cpp", "anthropic"):
            raise ConfigurationError("backend is unsupported")
        if self.key_env is not None:
            if not isinstance(self.key_env, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", self.key_env):
                raise ConfigurationError("invalid key_env variable name")
            if self.key_env in RESERVED_AGENT_AUTH_ENV:
                raise ConfigurationError(f"reserved key_env: {self.key_env}")
            if self.key_file is not None:
                raise ConfigurationError("key_file and key_env are mutually exclusive")
        if not isinstance(self.key_origins, tuple) or any(
            not isinstance(origin, str) or not origin.strip() for origin in self.key_origins
        ):
            raise ConfigurationError("key_origins must be a tuple of non-empty strings")
        if not isinstance(self.short_lived, bool):
            raise ConfigurationError("short_lived must be boolean")
        if self.readiness_check is not None and not isinstance(self.readiness_check, bool):
            raise ConfigurationError("readiness_check must be boolean or None")
        if self.backend == "anthropic" and self.key_file is None and self.key_env is None:
            raise ConfigurationError("key_file or key_env is required by backend 'anthropic'")
        if self.backend == "gemini" and self.base_url != _GEMINI_API_ORIGIN:
            raise ConfigurationError("backend 'gemini' does not support a custom base_url")
        for name in ("key_file", "ca_file"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, Path):
                raise ConfigurationError(f"{name} must be a Path or None")
            if value is not None and (not str(value).strip() or str(value) == "."):
                raise ConfigurationError(f"{name} must be a non-empty path")
        for name in ("timeout_seconds", "connect_timeout_seconds", "readiness_timeout_seconds"):
            _validate_timeout(getattr(self, name), name)
        if (isinstance(self.request_retries, bool) or not isinstance(self.request_retries, int)
                or self.request_retries < 0):
            raise ConfigurationError("request_retries must be a non-negative integer")
        if not isinstance(self.label, str) or any(not " " <= c <= "~" for c in self.label):
            raise ConfigurationError("label must be printable ASCII")

    def __repr__(self) -> str:
        values = []
        for field in fields(self):
            value = getattr(self, field.name)
            if field.name in ("key_file", "ca_file") and value is not None:
                value = value.name
            values.append(f"{field.name}={value!r}")
        return f"Endpoint({', '.join(values)})"

    def read_key(self) -> str | None:
        """Read and validate a key at call time, without caching or registering it."""
        if self.key_env is not None:
            validated = validate_api_key(os.environ.get(self.key_env))
            if validated is None:
                raise ConfigurationError(f"key variable not set: {self.key_env}")
            return validated
        if self.key_file is None:
            return None
        key = None
        try:
            with self.key_file.open("r", encoding="utf-8", newline="") as stream:
                key = stream.read()
        except (OSError, UnicodeError):
            key = None
        # Raise outside the handler: suppressed chains still retain sensitive errors.
        if key is None:
            raise ConfigurationError(f"key file not readable: {self.key_file.name}")
        key = key.removesuffix("\r\n") if key.endswith("\r\n") else key.removesuffix("\n")
        validated = validate_api_key(key)
        if validated is None:
            raise ConfigurationError(f"key file empty: {self.key_file.name}")
        return validated

    def _backend_kwargs(self, *, generation: bool) -> dict[str, Any]:
        accepts_ca = self.backend in ("vllm", "anthropic") or (generation and self.backend == "openai")
        if not accepts_ca and self.ca_file is not None:
            raise ConfigurationError(f"ca_file is not accepted by backend '{self.backend}'")
        if self.backend == "llama_cpp":
            if self.key_file is not None or self.key_env is not None:
                raise ConfigurationError("key_file or key_env is not accepted by backend 'llama_cpp'")
            return {"model_id": self.model, "timeout_seconds": self.timeout_seconds}
        if self.backend in ("openai", "gemini") and self.key_file is None and self.key_env is None:
            raise ConfigurationError(f"key_file or key_env is required by backend '{self.backend}'")
        result: dict[str, Any] = {
            "model": self.model, "timeout_seconds": self.timeout_seconds, "request_retries": self.request_retries,
        }
        if self.backend != "gemini":
            result["base_url"] = self.base_url
        if accepts_ca:
            result["ca_file"] = self.ca_file
        result["api_key"] = self.read_key()
        return result

    def generation_kwargs(self) -> dict[str, Any]:
        """Project generation keywords, reading the key now without caching it."""
        return self._backend_kwargs(generation=True)

    def embedding_kwargs(self) -> dict[str, Any]:
        """Project embedding keywords, reading the key now without caching it."""
        if self.backend == "anthropic":
            raise ConfigurationError("embedding_kwargs(): backend 'anthropic' has no compatible server endpoint")
        return self._backend_kwargs(generation=False)

    def _direct_kwargs(self, method: str) -> dict[str, Any]:
        if self.backend not in ("vllm", "openai"):
            raise ConfigurationError(f"{method}(): backend '{self.backend}' has no compatible server endpoint")
        result: dict[str, Any] = {
            "base_url": self.base_url, "timeout": self.timeout_seconds, "ca_file": self.ca_file,
        }
        if method != "readiness_kwargs":
            result["model"] = self.model
            result["connect_timeout"] = self.connect_timeout_seconds
        result["api_key"] = self.read_key()
        return result

    def health_kwargs(self) -> dict[str, Any]:
        """Project health keywords, reading the key now without caching it."""
        return self._direct_kwargs("health_kwargs")

    def readiness_kwargs(self) -> dict[str, Any]:
        """Project readiness keywords, reading the key now without caching it."""
        return self._direct_kwargs("readiness_kwargs")

    def transcriber_kwargs(self) -> dict[str, Any]:
        """Project audio keywords, reading the key now without caching it."""
        return self._direct_kwargs("transcriber_kwargs")

    @classmethod
    def from_mapping(cls, table: Mapping[str, Any]) -> Endpoint:
        """Construct metadata, expanding paths; key reads are deferred and never cached."""
        names = {field.name for field in fields(cls)}
        for key in table:
            if key not in names:
                raise ConfigurationError(f"unknown Endpoint field: {key}")
        for key in ("base_url", "model", "backend"):
            if key not in table:
                raise ConfigurationError(f"missing Endpoint field: {key}")
        values = dict(table)
        if isinstance(values.get("key_origins"), list):
            values["key_origins"] = tuple(values["key_origins"])
        for key in ("key_file", "ca_file"):
            if isinstance(values.get(key), (str, Path)):
                if not str(values[key]).strip() or str(values[key]) == ".":
                    raise ConfigurationError(f"{key} must be a non-empty path")
                values[key] = Path(values[key]).expanduser()
        return cls(**values)

    @classmethod
    def localai(cls, service: str, **overrides: Any) -> Endpoint:
        """Resolve local service metadata now; keys are read only at use, never cached."""
        if service not in _LOCALAI:
            raise ConfigurationError("unknown localai service")
        base_url, model = _LOCALAI[service]
        values: dict[str, Any] = {
            "base_url": os.environ.get(f"LOCALAI_URL_{service.upper()}", base_url),
            "model": model, "backend": "vllm",
            "key_origins": _LOCALAI_ORIGINS[service],
            "key_file": None if overrides.get("key_env") is not None else Path.home() / ".config/ai-keys/agents.key",
            "ca_file": os.environ.get("LOCALAI_CA_FILE", str(Path.home() / ".config/ai-keys/ai-server-ca.crt")),
        }
        if service == "whisper":
            values["timeout_seconds"] = 600.0
        values.update(overrides)
        return cls.from_mapping(values)


def _merge(connection: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    for key in params:
        if key in connection:
            raise ConfigurationError(f"connection keyword collision: {key}")
    return {**connection, **params}


def llm_for(endpoint: Endpoint, **params: Any) -> LLM:
    """Construct an LLM with a fresh call-time key read; Endpoint never caches it."""
    from modelrouter.generation import LLM

    return LLM(**_merge({"backend": endpoint.backend, **endpoint.generation_kwargs()}, params))


def embedder_for(endpoint: Endpoint, **params: Any) -> Embedder:
    """Construct an Embedder with a fresh call-time key read, without Endpoint caching."""
    from modelrouter.embeddings import Embedder

    return Embedder(**_merge({"backend": endpoint.backend, **endpoint.embedding_kwargs()}, params))


def transcriber_for(endpoint: Endpoint, **params: Any) -> Transcriber:
    """Construct a Transcriber with a call-time key read, without Endpoint caching."""
    from modelrouter.audio import Transcriber

    return Transcriber(**_merge(endpoint.transcriber_kwargs(), params))


def probe(endpoint: Endpoint) -> HealthReport:
    """Probe with a fresh call-time key read; Endpoint never caches the key."""
    from modelrouter.utils.health import probe_health

    return probe_health(**endpoint.health_kwargs())


def wait_for(endpoint: Endpoint, timeout: float) -> list[str]:
    """Wait with an explicit deadline and a call-time key read, never cached here.

    For guarded ai-server wake, use modelrouter.wake.ensure_up first.
    """
    _validate_timeout(timeout, "timeout")
    from modelrouter.utils.readiness import wait_for_server

    kwargs = endpoint.readiness_kwargs()
    kwargs["timeout"] = timeout
    return wait_for_server(**kwargs)
