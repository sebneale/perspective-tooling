"""Closed behaviour dispositions and caller-over-profile precedence."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from modelrouter.exceptions import ConfigurationError

from ._schema import ModelProfile, _fail

# None is an explicit guard/runner disposition, not an omitted mapping.
CONSTRUCTOR_FIELDS: Mapping[str, str | None] = MappingProxyType({
    "generation.route": "route",
    "generation.include_reasoning": "include_reasoning",
    "generation.chat_template": "chat_template",
    "generation.max_concurrency": None,
    "embedding.family": "family",
    "embedding.prefixes": "prefixes",
    "embedding.request_batch_size": "request_batch_size",
    "audio.chunk_seconds": "chunk_seconds",
    "audio.max_upload_bytes": "max_upload_bytes",
    "audio.language": "language",
})
CALL_FIELDS: Mapping[str, str | None] = MappingProxyType({
    "generation.thinking": "thinking_config",
    "generation.stop_markers": "stop",
    "generation.max_new_tokens": "max_new_tokens",
    "embedding.dim": None,
    "generation.max_request_tokens": None,
    "generation.max_output_tokens": None,
})
DEFAULT_REQUEST_BATCH_SIZE = 64


def _validate_backend(profile: ModelProfile) -> None:
    backend = profile.endpoint.backend
    gen, emb, audio = profile.behaviour.generation, profile.behaviour.embedding, profile.behaviour.audio
    for key in ("route", "include_reasoning"):
        if getattr(gen, key) is not None and backend != "vllm":
            _fail("behaviour.generation." + key, "requires vllm", profile.name, validated_name=True)
    if gen.chat_template is not None and backend not in ("vllm", "llama_cpp"):
        _fail("behaviour.generation.chat_template", "unsupported constructor keyword",
              profile.name, validated_name=True)
    if emb.request_batch_size is not None and backend != "vllm":
        _fail("behaviour.embedding.request_batch_size", "requires vllm", profile.name, validated_name=True)
    if backend not in ("vllm", "openai") and any(
        getattr(audio, key) is not None for key in ("chunk_seconds", "max_upload_bytes", "language")
    ):
        _fail("behaviour.audio", "backend has no compatible transcriber endpoint", profile.name, validated_name=True)


def backend_params(profile: ModelProfile) -> dict[str, dict[str, Any]]:
    """Return fresh generation/embedding/audio constructor keyword dictionaries."""
    result: dict[str, dict[str, Any]] = {"generation": {}, "embedding": {}, "audio": {}}
    for path, keyword in CONSTRUCTOR_FIELDS.items():
        group, key = path.split(".")
        value = getattr(getattr(profile.behaviour, group), key)
        if keyword is not None and value is not None:
            result[group][keyword] = dict(value) if isinstance(value, Mapping) else value
    return result


def call_params(profile: ModelProfile, caller_kwargs: Mapping[str, Any]) -> dict[str, Any]:
    """Replace entire per-call fields, preserving explicit None and empty stops."""
    result: dict[str, Any] = {}
    for path, keyword in CALL_FIELDS.items():
        group, key = path.split(".")
        value = getattr(getattr(profile.behaviour, group), key)
        if keyword is None or value is None or (key == "stop_markers" and not value):
            continue
        if key == "thinking":
            if "thinking" in caller_kwargs or "thinking_config" in caller_kwargs:
                continue
            from modelrouter.generation.base import ThinkingConfig

            value = ThinkingConfig(**value)
        result[keyword] = value
    result.update(caller_kwargs)
    return result


def _retrieval_inputs(
    profile: ModelProfile, queries: Sequence[str], documents: Sequence[str],
) -> tuple[list[str], int]:
    from modelrouter.embeddings.prefixes import resolve_prefix

    emb = profile.behaviour.embedding
    limit = emb.request_batch_size if emb.request_batch_size is not None else DEFAULT_REQUEST_BATCH_SIZE
    if len(queries) + len(documents) > limit:
        raise ConfigurationError(f"profile {profile.name}: embedding.request_batch_size: retrieval exceeds one request")
    query_prefix = resolve_prefix("query", family=emb.family, prefixes=emb.prefixes)
    document_prefix = resolve_prefix("document", family=emb.family, prefixes=emb.prefixes)
    return ([query_prefix + text for text in queries] + [document_prefix + text for text in documents], len(queries))
