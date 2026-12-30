"""Immutable profile declarations and dependency-free boundary validation."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta
from types import MappingProxyType
from typing import Any, get_args

from modelrouter._secret import _explicit_secret as _explicit_secret
from modelrouter._secret import _secret as _secret
from modelrouter.endpoint import Endpoint
from modelrouter.exceptions import ConfigurationError

_IDENTIFIERS = frozenset({
    "name", "served_name", "provenance.checkpoint", "endpoint.model", "endpoint.localai",
    "endpoint.base_url", "endpoint.key_env", "endpoint.key_origins",
})
DEFAULT_CHUNK_SECONDS = 600
DEFAULT_MAX_UPLOAD_BYTES = 24 * 1024 * 1024


def _with_profile(
    error: ConfigurationError, name: str, *, validated_name: bool = False,
) -> ConfigurationError:
    message = str(error)
    prefix = f"profile {name if validated_name else _safe(name)}: "
    for existing in (prefix, "profile <construction>: "):
        if message.startswith(existing):
            message = message.removeprefix(existing)
            break
    else:
        if message.startswith("profile "):
            return error
    return ConfigurationError(prefix + message)


def _safe(value: object) -> str:
    return value if isinstance(value, str) and not _secret(value) else "<redacted>"


def _fail(key: str, reason: str, name: str = "<construction>", *, validated_name: bool = False) -> None:
    raise ConfigurationError(f"profile {name if validated_name else _safe(name)}: {_safe(key)}: {reason}")


def _string(value: object, key: str) -> None:
    secret = _explicit_secret if key in _IDENTIFIERS else _secret
    if not isinstance(value, str) or not value.strip() or secret(value):
        _fail(key, "expected non-empty non-secret string")


def _positive(value: object, key: str) -> None:
    if value is not None and (type(value) is not int or value < 1):
        _fail(key, "expected positive integer")


def _bool(value: object, key: str) -> None:
    if type(value) is not bool:
        _fail(key, "expected bool")


def _enum(value: object, choices: tuple[str, ...], key: str) -> None:
    if not isinstance(value, str) or value not in choices:
        _fail(key, "invalid enum")


def _strings(value: object, key: str) -> tuple[str, ...]:
    if not isinstance(value, (tuple, list, set, frozenset)):
        _fail(key, "expected string collection")
    assert isinstance(value, (tuple, list, set, frozenset))
    for item in value:
        _string(item, key)
    return tuple(value)


def _stops(value: object, key: str) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        _fail(key, "expected ordered list or tuple")
    assert isinstance(value, (list, tuple))
    for item in value:
        if not isinstance(item, str) or not item or _secret(item):
            _fail(key, "expected non-empty non-secret string")
    return tuple(value)


@dataclass(frozen=True, slots=True)
class Capabilities:
    structured_output: bool = False
    json_mode: bool = False
    thinking: bool = False
    reasoning_trace: bool = False
    attachments: bool = False
    tool_calls: bool = False
    logprobs: bool = False

    def __post_init__(self) -> None:
        for item in fields(self):
            _bool(getattr(self, item.name), "capabilities." + item.name)


@dataclass(frozen=True, slots=True)
class GenerationBehaviour:
    route: str | None = None
    include_reasoning: bool | None = None
    chat_template: str | None = None
    max_concurrency: int | None = None
    thinking: Mapping[str, Any] | None = None
    stop_markers: tuple[str, ...] = ()
    max_new_tokens: int | None = None
    max_request_tokens: int | None = None
    max_output_tokens: int | None = None

    def __post_init__(self) -> None:
        if self.route is not None:
            _enum(self.route, ("auto", "chat"), "behaviour.generation.route")
        if self.include_reasoning is not None:
            _bool(self.include_reasoning, "behaviour.generation.include_reasoning")
        if self.chat_template is not None:
            from modelrouter.utils.chat import ChatTemplateName

            _string(self.chat_template, "behaviour.generation.chat_template")
            _enum(self.chat_template, ("auto", *get_args(ChatTemplateName)), "behaviour.generation.chat_template")
        for key in ("max_concurrency", "max_new_tokens", "max_request_tokens", "max_output_tokens"):
            _positive(getattr(self, key), "behaviour.generation." + key)
        if (self.max_output_tokens is not None and self.max_new_tokens is not None
                and self.max_new_tokens > self.max_output_tokens):
            _fail("behaviour.generation.max_new_tokens", "exceeds max_output_tokens")
        object.__setattr__(self, "stop_markers", _stops(self.stop_markers, "behaviour.generation.stop_markers"))
        if self.thinking is not None:
            if not isinstance(self.thinking, Mapping):
                _fail("behaviour.generation.thinking", "expected table, never a mode string")
            from modelrouter.generation.base import ThinkingConfig

            invalid = False
            try:
                ThinkingConfig(**self.thinking)
            except (TypeError, ConfigurationError):
                invalid = True
            if invalid:
                _fail("behaviour.generation.thinking", "invalid ThinkingConfig block")
            object.__setattr__(self, "thinking", MappingProxyType(dict(self.thinking)))


@dataclass(frozen=True, slots=True)
class EmbeddingBehaviour:
    family: str | None = None
    prefixes: Mapping[str, str] | None = None
    request_batch_size: int | None = None
    dim: int | None = None

    def __post_init__(self) -> None:
        from modelrouter.embeddings.prefixes import resolve_prefix

        invalid = False
        try:
            resolve_prefix("raw", family=self.family, prefixes=self.prefixes)
        except ConfigurationError:
            invalid = True
        if invalid:
            _fail("behaviour.embedding.family/prefixes", "invalid prefix configuration")
        if self.prefixes is not None:
            for value in self.prefixes.values():
                if _secret(value):
                    _fail("behaviour.embedding.prefixes", "secret-shaped value")
            object.__setattr__(self, "prefixes", MappingProxyType(dict(self.prefixes)))
        _positive(self.request_batch_size, "behaviour.embedding.request_batch_size")
        _positive(self.dim, "behaviour.embedding.dim")


@dataclass(frozen=True, slots=True)
class AudioBehaviour:
    chunk_seconds: int | None = None
    max_upload_bytes: int | None = None
    language: str | None = None

    def __post_init__(self) -> None:
        _positive(self.chunk_seconds, "behaviour.audio.chunk_seconds")
        _positive(self.max_upload_bytes, "behaviour.audio.max_upload_bytes")
        if self.chunk_seconds is not None:
            from modelrouter.audio._split import validate_chunk_seconds

            try:
                validate_chunk_seconds(self.chunk_seconds)
            except ConfigurationError:
                _fail("behaviour.audio.chunk_seconds", "expected integer from 1 to 786")
        chunk = self.chunk_seconds if self.chunk_seconds is not None else DEFAULT_CHUNK_SECONDS
        limit = self.max_upload_bytes if self.max_upload_bytes is not None else DEFAULT_MAX_UPLOAD_BYTES
        if 44 + chunk * 32000 > limit:
            _fail("behaviour.audio.max_upload_bytes", "must fit one full chunk_seconds chunk")
        if self.language is not None:
            _string(self.language, "behaviour.audio.language")
            if any(c in self.language for c in "\r\n\0"):
                _fail("behaviour.audio.language", "must not contain CR, LF or NUL")


@dataclass(frozen=True, slots=True)
class Behaviour:
    generation: GenerationBehaviour = field(default_factory=GenerationBehaviour)
    embedding: EmbeddingBehaviour = field(default_factory=EmbeddingBehaviour)
    audio: AudioBehaviour = field(default_factory=AudioBehaviour)

    def __post_init__(self) -> None:
        for key, cls in (("generation", GenerationBehaviour), ("embedding", EmbeddingBehaviour),
                         ("audio", AudioBehaviour)):
            if not isinstance(getattr(self, key), cls):
                _fail("behaviour." + key, "invalid value type")


@dataclass(frozen=True, slots=True)
class Provenance:
    checkpoint: str
    server_kind: str
    declared_at: str
    source: str
    quantisation: str | None = None
    server_version: str | None = None

    def __post_init__(self) -> None:
        for key in ("checkpoint", "server_kind", "declared_at", "quantisation", "server_version"):
            value = getattr(self, key)
            if value is not None:
                _string(value, "provenance." + key)
            elif key in ("checkpoint", "server_kind", "declared_at"):
                _fail("provenance." + key, "required string")
        _enum(self.source, ("declared", "heuristic"), "provenance.source")
        try:
            date.fromisoformat(self.declared_at)
        except ValueError:
            _fail("provenance.declared_at", "expected ISO date")


@dataclass(frozen=True, slots=True)
class Eligibility:
    served_on_host: bool
    freeze_status: str
    data_classes_allowed: frozenset[str]
    agentic_only: bool
    remote_authorised: bool = False

    def __post_init__(self) -> None:
        for key in ("served_on_host", "agentic_only", "remote_authorised"):
            _bool(getattr(self, key), "eligibility." + key)
        _enum(self.freeze_status, ("served", "not-served", "unknown"), "eligibility.freeze_status")
        values = _strings(self.data_classes_allowed, "eligibility.data_classes_allowed")
        if any(re.fullmatch(r"[a-z][a-z0-9-]*", value) is None for value in values):
            _fail("eligibility.data_classes_allowed", "invalid data class")
        object.__setattr__(self, "data_classes_allowed", frozenset(values))


def validate_remote_authorised(backend: str, eligibility: Eligibility) -> None:
    """Validate the override-only remote authorisation class."""
    if backend == "anthropic" and not eligibility.remote_authorised:
        _fail("eligibility.remote_authorised", "required for anthropic")
    if eligibility.remote_authorised and not (
        backend == "anthropic" and not eligibility.served_on_host
        and eligibility.freeze_status == "not-served"
        and eligibility.data_classes_allowed == frozenset({"synthetic"}) and eligibility.agentic_only
    ):
        _fail("eligibility.remote_authorised", "invalid remote authorisation class")


@dataclass(frozen=True, slots=True)
class VerificationRecord:
    at: str
    wrapper_version: str
    models_reply_sha256: str
    report_sha256: str
    server_version: str | None = None

    def __post_init__(self) -> None:
        _string(self.at, "verified.at")
        invalid = False
        try:
            timestamp = datetime.fromisoformat(self.at)
            invalid = timestamp.utcoffset() != timedelta(0)
        except ValueError:
            invalid = True
        if invalid:
            _fail("verified.at", "expected ISO-8601 UTC timestamp")
        _string(self.wrapper_version, "verified.wrapper_version")
        if self.server_version is not None:
            _string(self.server_version, "verified.server_version")
        for key in ("models_reply_sha256", "report_sha256"):
            value = getattr(self, key)
            if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
                _fail("verified." + key, "expected 64 lowercase hex characters")


@dataclass(frozen=True, slots=True)
class ModelProfile:
    name: str
    served_name: str
    endpoint: Endpoint
    modalities: frozenset[str]
    capabilities: Capabilities
    context_window: int | None
    max_request_tokens: int | None
    thinking: str
    stop_markers: tuple[str, ...]
    embedding_prefix_family: str | None
    embedding_dim: int | None
    behaviour: Behaviour
    provenance: Provenance
    eligibility: Eligibility
    verified: VerificationRecord | None = None

    def __post_init__(self) -> None:
        try:
            self._validate()
        except ConfigurationError as exc:
            raise _with_profile(
                exc, self.name, validated_name=(isinstance(self.name, str) and bool(self.name.strip())
                                                and not _explicit_secret(self.name)),
            ) from None

    def _validate(self) -> None:
        _string(self.name, "name")
        _string(self.served_name, "served_name")
        for key, cls in (("endpoint", Endpoint), ("capabilities", Capabilities), ("behaviour", Behaviour),
                         ("provenance", Provenance), ("eligibility", Eligibility)):
            if not isinstance(getattr(self, key), cls):
                _fail(key, "invalid value type")
        if self.verified is not None and not isinstance(self.verified, VerificationRecord):
            _fail("verified", "expected verification record")
        _string(self.endpoint.model, "endpoint.model")
        if self.served_name != self.endpoint.model:
            _fail("served_name", "served_name must equal endpoint.model")
        modalities = frozenset(_strings(self.modalities, "modalities"))
        if not modalities or not modalities <= {"text", "image", "video", "audio", "embedding"}:
            _fail("modalities", "invalid enum")
        object.__setattr__(self, "modalities", modalities)
        object.__setattr__(self, "stop_markers", _stops(self.stop_markers, "stop_markers"))
        _positive(self.context_window, "context_window")
        _positive(self.max_request_tokens, "max_request_tokens")
        _positive(self.embedding_dim, "embedding_dim")
        if self.provenance.source != "heuristic":
            if self.context_window is None and not modalities <= {"audio", "embedding"}:
                _fail("context_window", "required integer for declared profile")
            if not self.eligibility.data_classes_allowed:
                _fail("eligibility.data_classes_allowed", "must not be empty")
        if (self.max_request_tokens is not None and self.context_window is not None
                and self.max_request_tokens > self.context_window):
            _fail("max_request_tokens", "exceeds context_window")
        _enum(self.thinking, ("none", "prefilled", "toggle", "effort"), "thinking")
        gen, emb = self.behaviour.generation, self.behaviour.embedding
        for key, value in (("stop_markers", gen.stop_markers), ("max_request_tokens", gen.max_request_tokens),
                           ("embedding_prefix_family", emb.family), ("embedding_dim", emb.dim)):
            if getattr(self, key) != value:
                _fail(key, "disagrees with behaviour declaration")
        if self.thinking == "none" and gen.thinking is not None:
            block = gen.thinking
            if (block.get("enabled") is True or block.get("effort") not in (None, "none")
                    or block.get("budget_tokens") not in (None, 0) or block.get("include_reasoning") is True
                    or block.get("summary") is not None):
                _fail("behaviour.generation.thinking", "enabled block forbidden for mode none")
        caps = self.capabilities
        if caps.tool_calls or caps.logprobs or "video" in modalities:
            _fail("capabilities/modalities", "unverifiable flag")
        if ("image" in modalities) != caps.attachments:
            _fail("capabilities.attachments", "must agree with image modality")
        if self.thinking == "none":
            if caps.thinking:
                _fail("capabilities.thinking", "forbidden when thinking is none")
            if caps.reasoning_trace:
                _fail("capabilities.reasoning_trace", "forbidden when thinking is none")
        if caps.reasoning_trace and not caps.thinking:
            _fail("capabilities.reasoning_trace", "requires thinking capability")
        if any(getattr(caps, item.name) for item in fields(caps)) and self.verified is None:
            _fail("capabilities", "declared true without verification record")
        validate_remote_authorised(self.endpoint.backend, self.eligibility)
        from .resolve import _validate_backend

        _validate_backend(self)
