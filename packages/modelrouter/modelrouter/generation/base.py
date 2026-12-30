"""Generation contracts, boundary validation, and synchronous/asynchronous facades."""
from __future__ import annotations

import json
import logging
import math
import re
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from types import MappingProxyType, TracebackType
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol, runtime_checkable

from modelrouter.exceptions import (
    BackendError,
    ConfigurationError,
    OutputTruncatedError,
    SchemaValidationError,
    StructuredOutputError,
)
from modelrouter.generation.strict_json import parse_strict_json
from modelrouter.utils._errors import redact_params
from modelrouter.utils.chat import ChatMessage, ChatTemplate, ChatTemplateName, UnsafeContentPolicy, apply_chat_template
from modelrouter.utils.media import Attachment
from modelrouter.utils.stopping import StopSeq as StopSeq
from modelrouter.utils.stopping import truncate_on_stops

if TYPE_CHECKING:
    from .streaming import StreamDelta

__all__ = (
    "BackendCapabilities",
    "DetailedLLMBackend",
    "GenerationResponse",
    "GenerationResult",
    "LLM",
    "LLMBackend",
    "RawLLMBackend",
    "StreamingLLMBackend",
    "ThinkingConfig",
    "Usage",
    "load_generation_backend",
    "resolve_thinking_config",
    "unsupported_thinking_fields",
)

PromptLike = str | Sequence[ChatMessage]
BackendName = Literal["llama_cpp", "vllm", "gemini", "openai", "anthropic"]
FinishReason = Literal["stop", "length", "content_filter", "refusal", "unknown"]
ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]
ReasoningSummary = Literal["auto", "concise", "detailed"]
ReasoningKind = Literal["trace", "summary"]
ThinkingBudget = int | Literal["auto"]

logger = logging.getLogger(__name__)
_DEFAULT_MAX_NEW_TOKENS: Final = 256
_MAX_JSON_CANDIDATES = 64
_MAX_SCHEMA_ERRORS: Final = 5
_REASONING_EFFORTS: Final = frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max"})
_REASONING_SUMMARIES: Final = frozenset({"auto", "concise", "detailed"})
_REASONING_KINDS: Final = frozenset({"trace", "summary"})
_warned_images_deprecated = False
_warned_thinking_deprecated = False
_prompted_strict: ContextVar[bool] = ContextVar("_prompted_strict", default=False)


def _candidate_runs_off_end(s: str, exc: json.JSONDecodeError) -> bool:
    return exc.msg.startswith("Unterminated string") or not s[exc.pos:].strip()


def _extract_json_snippet(text: str) -> str | None:
    document = re.sub(r"\s*\[end of text\]\s*$", "", text.strip(), flags=re.IGNORECASE).strip()
    if not document:
        return None
    if document.startswith(("{", "[")):
        try:
            if isinstance(json.loads(document), (dict, list)):
                return document
        except json.JSONDecodeError:
            pass
    fence = re.search(r"```(?:json)?\s*([\[{].*?[\]}])\s*```", document, flags=re.DOTALL)
    if fence is not None:
        body = fence.group(1).strip()
        try:
            json.loads(body)
        except json.JSONDecodeError:
            pass
        else:
            return body
    decoder = json.JSONDecoder()
    for index, match in enumerate(re.finditer(r"[\[{]", document)):
        if index == _MAX_JSON_CANDIDATES:
            break
        candidate = document[match.start():]
        try:
            value, end = decoder.raw_decode(candidate)
        except json.JSONDecodeError as exc:
            if _candidate_runs_off_end(candidate, exc):
                return None
        else:
            if isinstance(value, (dict, list)):
                return candidate[:end].strip() or None
    return None


def _validate_output_schema(schema: dict[str, Any] | None) -> None:
    if schema is None:
        return
    try:
        json.dumps(schema)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError("output_schema must be JSON-serialisable") from exc


def _validate_generation_parameters(
    *, temperature: float, top_p: float | None, top_k: int | None, max_new_tokens: int | None,
) -> None:
    for name, value in (("temperature", temperature), ("top_p", top_p)):
        if name == "top_p" and value is None:
            continue
        if (
            isinstance(value, bool) or not isinstance(value, (int, float))
            or (isinstance(value, float) and not math.isfinite(value))
            or value < 0 or (name == "top_p" and value > 1)
        ):
            raise ConfigurationError(f"Invalid {name}")
    for name, value, lower in (("top_k", top_k, 0), ("max_new_tokens", max_new_tokens, 1)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < lower):
            raise ConfigurationError(f"Invalid {name}")


def _validate_against_schema(
    parsed: dict[str, Any] | list[Any], schema: dict[str, Any], *, label: str, idx: int | None = None,
) -> None:
    try:
        import jsonschema
    except ImportError as exc:
        raise ConfigurationError(
            'Schema validation requires the "jsonschema" package; install modelrouter[schema].'
        ) from exc
    validator = jsonschema.validators.validator_for(schema)
    try:
        validator.check_schema(schema)
    except jsonschema.exceptions.SchemaError as exc:
        raise ConfigurationError("output_schema is not a valid JSON Schema") from exc
    errors: list[str] = []
    for error in validator(schema).iter_errors(parsed):
        errors.append(f"{error.json_path}: {error.message}")
        if len(errors) == _MAX_SCHEMA_ERRORS:
            break
    if errors:
        location = "" if idx is None else f" at index {idx}"
        raise SchemaValidationError(
            f"{label}{location}: errors capped at 5: {errors[0]}", errors=tuple(errors),
        )


def _validate_media_shape(batch: object, n_prompts: int, name: str, item_type: type, description: str) -> None:
    if batch is None:
        return
    if not isinstance(batch, list):
        raise ConfigurationError(f"`{name}` must be a list")
    if len(batch) != n_prompts:
        raise ConfigurationError(f"{name} must align one-to-one with prompts")
    for i, group in enumerate(batch):
        if not isinstance(group, list):
            raise ConfigurationError(f"`{name}[{i}]` must be a list")
        for j, item in enumerate(group):
            if not isinstance(item, item_type):
                raise ConfigurationError(f"`{name}[{i}][{j}]` must be {description}")


def _validate_images(images: list[list[str]] | None, n_prompts: int) -> None:
    _validate_media_shape(images, n_prompts, "images", str, "a str")


def _validate_attachments(attachments: list[list[Attachment]] | None, n_prompts: int) -> None:
    _validate_media_shape(attachments, n_prompts, "attachments", Attachment, "an Attachment")


def _warn_images_deprecated() -> None:
    global _warned_images_deprecated
    if _warned_images_deprecated:
        return
    _warned_images_deprecated = True
    logger.warning("`images=` is deprecated; use attachments= and Attachment.image")


def _warn_thinking_deprecated() -> None:
    global _warned_thinking_deprecated
    if _warned_thinking_deprecated:
        return
    _warned_thinking_deprecated = True
    logger.warning("thinking= is deprecated; use thinking_config=")


def _resolve_attachments(
    attachments: list[list[Attachment]] | None, images: list[list[str]] | None, n_prompts: int,
) -> list[list[Attachment]] | None:
    if attachments is not None and images is not None:
        raise ConfigurationError("images is a deprecated alias of `attachments`; provide exactly one")
    if images is not None:
        _warn_images_deprecated()
        _validate_images(images, n_prompts)
        return [[Attachment.image(value) for value in group] for group in images]
    _validate_attachments(attachments, n_prompts)
    return attachments


def _reject_unsupported_kinds(
    attachments: list[list[Attachment]] | None, *, supported: frozenset[str], backend_label: str,
) -> None:
    for group in attachments or []:
        for item in group:
            if item.kind not in supported:
                raise ConfigurationError(f"{backend_label} backend cannot attach {item.kind}")


def _normalise_generation_backend_params(
    backend: BackendName, *, num_ctx: int | None, params: Mapping[str, Any],
) -> dict[str, Any]:
    copied = dict(params)
    if num_ctx is None:
        return copied
    context = int(num_ctx)
    if context <= 0:
        raise ConfigurationError("num_ctx must be > 0")
    if backend in ("gemini", "openai", "vllm", "anthropic"):
        raise ConfigurationError(f"num_ctx is not supported by {backend}")
    if backend == "llama_cpp":
        existing = copied.get("ctx_size")
        if existing is not None and int(existing) != context:
            raise ConfigurationError("num_ctx and ctx_size disagree")
    if backend == "llama_cpp":
        copied["num_ctx"] = context
    return copied


@dataclass(frozen=True, slots=True)
class ThinkingConfig:
    """Optional reasoning controls, validated together."""

    enabled: bool | None = None
    effort: ReasoningEffort | None = None
    budget_tokens: ThinkingBudget | None = None
    include_reasoning: bool = False
    summary: ReasoningSummary | None = None

    def __post_init__(self) -> None:
        if self.enabled is not None and not isinstance(self.enabled, bool):
            raise ConfigurationError("enabled must be a bool or None")
        if self.effort is not None and (
            not isinstance(self.effort, str) or self.effort not in _REASONING_EFFORTS
        ):
            raise ConfigurationError("Invalid effort")
        budget = self.budget_tokens
        if budget is not None and budget != "auto" and (
            isinstance(budget, bool) or not isinstance(budget, int) or budget < 0
        ):
            raise ConfigurationError("Invalid budget_tokens")
        if not isinstance(self.include_reasoning, bool):
            raise ConfigurationError("include_reasoning must be a bool")
        if self.summary is not None and (
            not isinstance(self.summary, str) or self.summary not in _REASONING_SUMMARIES
        ):
            raise ConfigurationError("Invalid summary")
        disabled = self.enabled is False or self.effort == "none" or budget == 0
        enabled = (
            self.enabled is True or self.effort not in (None, "none") or budget not in (None, 0)
            or self.include_reasoning or self.summary is not None
        )
        if disabled and enabled:
            raise ConfigurationError("Thinking controls are conflicting")

    @property
    def requested(self) -> bool:
        return (
            self.enabled is not None or self.effort is not None or self.budget_tokens is not None
            or self.include_reasoning or self.summary is not None
        )

    @property
    def disable_only(self) -> bool:
        return (
            self.enabled is False and self.effort is None and self.budget_tokens is None
            and not self.include_reasoning and self.summary is None
        )


def resolve_thinking_config(
    thinking_config: ThinkingConfig | None, thinking: bool | None,
) -> tuple[ThinkingConfig | None, bool]:
    if thinking_config is not None and thinking is not None:
        raise ConfigurationError("thinking_config and thinking are mutually exclusive")
    if thinking_config is not None:
        if not isinstance(thinking_config, ThinkingConfig):
            raise ConfigurationError("thinking_config must be a ThinkingConfig")
        return thinking_config, False
    if thinking is None:
        return None, False
    if not isinstance(thinking, bool):
        raise ConfigurationError("thinking must be a bool")
    _warn_thinking_deprecated()
    return ThinkingConfig(enabled=thinking), True


def unsupported_thinking_fields(config: ThinkingConfig, *, allowed: frozenset[str]) -> tuple[str, ...]:
    populated = (
        ("enabled", config.enabled is not None),
        ("effort", config.effort is not None),
        ("budget_tokens", config.budget_tokens is not None),
        ("include_reasoning", config.include_reasoning),
        ("summary", config.summary is not None),
    )
    return tuple(name for name, present in populated if present and name not in allowed)


@dataclass(frozen=True, slots=True)
class Usage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class GenerationResult:
    text: str
    finish_reason: FinishReason = "unknown"
    reasoning: str | None = None
    reasoning_kind: ReasoningKind | None = None
    usage: Usage | None = None

    def __post_init__(self) -> None:
        if self.reasoning is not None and not isinstance(self.reasoning, str):
            raise ConfigurationError("reasoning must be a str")
        if self.reasoning_kind is not None and (
            not isinstance(self.reasoning_kind, str) or self.reasoning_kind not in _REASONING_KINDS
        ):
            raise ConfigurationError("Invalid reasoning_kind")
        if (self.reasoning is None) != (self.reasoning_kind is None):
            raise ConfigurationError("reasoning and reasoning_kind must be set together")

    @property
    def truncated(self) -> bool:
        return self.finish_reason == "length"


@dataclass(frozen=True, slots=True)
class GenerationResponse:
    envelope: Mapping[str, Any]
    usage: Usage | None = None
    finish_reason: str | None = None
    result: GenerationResult | None = None


@dataclass(frozen=True, slots=True)
class BackendCapabilities:
    supports_images: bool = False
    supports_audio: bool = False
    supports_json_mode: bool = False
    supports_json_schema: bool = False
    supports_tools: bool = False
    supports_thinking: bool = False
    supports_video: bool = False
    supports_streaming: bool = False


@runtime_checkable
class LLMBackend(Protocol):

    def batch_generate(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[str]: ...

    async def abatch_generate(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[str]: ...


@runtime_checkable
class DetailedLLMBackend(LLMBackend, Protocol):

    def batch_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResult]: ...

    async def abatch_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResult]: ...


@runtime_checkable
class RawLLMBackend(LLMBackend, Protocol):

    def batch_generate_raw(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResponse]: ...

    async def abatch_generate_raw(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResponse]: ...


@runtime_checkable
class StreamingLLMBackend(LLMBackend, Protocol):

    def stream_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> Iterator[StreamDelta]: ...

    def astream_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> AsyncIterator[StreamDelta]: ...


def load_generation_backend(backend: BackendName, *, num_ctx: int | None = None, **params: Any) -> LLMBackend:
    options = _normalise_generation_backend_params(backend, num_ctx=num_ctx, params=params)
    if backend == "llama_cpp":
        from ._llama_cpp import LlamaCppBackend
        return LlamaCppBackend(**options)
    if backend == "vllm":
        from ._vllm import VLLMBackend
        return VLLMBackend(**options)
    if backend == "gemini":
        from ._gemini import GeminiBackend
        return GeminiBackend(**options)
    if backend == "openai":
        from ._openai import OpenAIBackend
        return OpenAIBackend(**options)
    if backend == "anthropic":
        from ._anthropic import AnthropicBackend
        return AnthropicBackend(**options)
    raise ConfigurationError(f"Unknown LLM backend: {backend}")


@dataclass(slots=True)
class LLM:
    """Render prompts, enforce declared capabilities, and dispatch generation."""

    backend_name: BackendName = field(init=False)
    backend_params: Mapping[str, Any] = field(init=False, repr=False)
    backend: LLMBackend = field(init=False, repr=False)
    on_unsafe_content: UnsafeContentPolicy = field(init=False)
    _warned_structured_budget: bool = field(init=False, repr=False)
    _closed: bool = field(default=False, init=False, repr=False)

    def __init__(
        self, *, backend: BackendName, num_ctx: int | None = None,
        on_unsafe_content: UnsafeContentPolicy = "warn", **params: Any,
    ) -> None:
        self._closed = False
        self.backend_name = backend
        saved = dict(params)
        if num_ctx is not None:
            saved["num_ctx"] = num_ctx
        self.backend_params = MappingProxyType(saved)
        self.on_unsafe_content = on_unsafe_content
        self._warned_structured_budget = False
        self.backend = load_generation_backend(backend, num_ctx=num_ctx, **params)

    def _check_open(self) -> None:
        if getattr(self, "_closed", False):
            raise ConfigurationError("client is closed")

    def _close_backend(self) -> None:
        hook = getattr(getattr(self, "backend", None), "close", None)
        if callable(hook):
            try:
                hook()
            except Exception:
                pass

    def close(self) -> None:
        backend = getattr(self, "backend", None)
        governed = getattr(type(backend), "_lifecycle_drains_deferred", False)
        if getattr(self, "_closed", False) and not governed:
            return
        self._closed = True
        self._close_backend()

    async def aclose(self) -> None:
        backend = getattr(self, "backend", None)
        governed = getattr(type(backend), "_lifecycle_drains_deferred", False)
        if getattr(self, "_closed", False) and not governed:
            return
        self._closed = True
        try:
            hook = getattr(backend, "aclose", None)
            if callable(hook):
                await hook()
        except Exception:
            pass
        finally:
            if governed:
                self.close()
            else:
                self._close_backend()

    def __enter__(self) -> LLM:
        self._check_open()
        return self

    async def __aenter__(self) -> LLM:
        self._check_open()
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    def __repr__(self) -> str:
        return f"LLM(backend={self.backend_name!r}, params={self.redacted_params!r})"

    @property
    def redacted_params(self) -> dict[str, Any]:
        return redact_params(self.backend_params)

    @property
    def capabilities(self) -> BackendCapabilities:
        declaration = getattr(self.backend, "capabilities", None)
        return declaration if isinstance(declaration, BackendCapabilities) else BackendCapabilities()

    def generate(
        self, prompt: str | None = None, *,
        messages: Sequence[ChatMessage] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None = None,
        temperature: float = 0.7, top_p: float | None = 0.95, top_k: int | None = 40,
        max_new_tokens: int | None = None, stop: StopSeq = (), json_mode: bool = False,
        keep_alive: str | int | None = None, thinking: bool | None = None,
        thinking_config: ThinkingConfig | None = None, output_schema: dict[str, Any] | None = None,
        attachments: list[Attachment] | None = None,
        images: list[str] | None = None,
    ) -> str:
        self._check_open()
        options = self._prepare(
            "generate", prompt=prompt, messages=messages, single=True,
            chat_template=chat_template, temperature=temperature, top_p=top_p, top_k=top_k,
            max_new_tokens=max_new_tokens, stop=stop, json_mode=json_mode, keep_alive=keep_alive,
            thinking=thinking, thinking_config=thinking_config, output_schema=output_schema,
            attachments=None if attachments is None else [attachments or []],
            images=None if images is None else [images or []],
        )
        results = self._dispatch(options)
        return results[0].text

    def generate_detailed(
        self, prompt: str | None = None, *,
        messages: Sequence[ChatMessage] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None = None,
        temperature: float = 0.7, top_p: float | None = 0.95, top_k: int | None = 40,
        max_new_tokens: int | None = None, stop: StopSeq = (), json_mode: bool = False,
        keep_alive: str | int | None = None, thinking: bool | None = None,
        thinking_config: ThinkingConfig | None = None, output_schema: dict[str, Any] | None = None,
        attachments: list[Attachment] | None = None,
        images: list[str] | None = None,
    ) -> GenerationResult:
        self._check_open()
        options = self._prepare(
            "generate_detailed", prompt=prompt, messages=messages, single=True,
            chat_template=chat_template, temperature=temperature, top_p=top_p, top_k=top_k,
            max_new_tokens=max_new_tokens, stop=stop, json_mode=json_mode, keep_alive=keep_alive,
            thinking=thinking, thinking_config=thinking_config, output_schema=output_schema,
            attachments=None if attachments is None else [attachments or []],
            images=None if images is None else [images or []],
        )
        results = self._dispatch(options)
        return results[0]

    def stream_detailed(
        self, prompt: str | None = None, *,
        messages: Sequence[ChatMessage] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None = None,
        temperature: float = 0.7, top_p: float | None = 0.95, top_k: int | None = 40,
        max_new_tokens: int | None = None, stop: StopSeq = (), json_mode: bool = False,
        keep_alive: str | int | None = None, thinking: bool | None = None,
        thinking_config: ThinkingConfig | None = None, output_schema: dict[str, Any] | None = None,
        attachments: list[Attachment] | None = None,
        images: list[str] | None = None,
    ) -> Iterator[StreamDelta]:
        self._check_open()
        if not isinstance(self.backend, StreamingLLMBackend):
            raise ConfigurationError(f"{self.backend_name} backend does not support streaming")
        options = self._prepare(
            "stream_detailed", prompt=prompt, messages=messages, single=True,
            chat_template=chat_template, temperature=temperature, top_p=top_p, top_k=top_k,
            max_new_tokens=max_new_tokens, stop=stop, json_mode=json_mode, keep_alive=keep_alive,
            thinking=thinking, thinking_config=thinking_config, output_schema=output_schema,
            attachments=None if attachments is None else [attachments or []],
            images=None if images is None else [images or []],
        )
        from .streaming import finish_stream

        stream = self.backend.stream_generate_detailed(**options)
        closed = False
        try:
            for delta in stream:
                if delta.kind == "finish":
                    assert delta.result is not None  # Guaranteed by StreamDelta validation.
                    terminal = replace(delta, result=finish_stream(delta.result, options))
                    closed = True
                    close = getattr(stream, "close", None)
                    if close is not None:
                        close()
                    yield terminal
                    return
                yield delta
            raise BackendError("Stream ended without finish")
        finally:
            if not closed:
                close = getattr(stream, "close", None)
                if close is not None:
                    close()

    def batch_generate(
        self, prompts: list[PromptLike], *,
        chat_template: ChatTemplateName | ChatTemplate | None = None,
        temperature: float = 0.7, top_p: float | None = 0.95, top_k: int | None = 40,
        max_new_tokens: int | None = None, stop: StopSeq = (), json_mode: bool = False,
        keep_alive: str | int | None = None, thinking: bool | None = None,
        thinking_config: ThinkingConfig | None = None, output_schema: dict[str, Any] | None = None,
        attachments: list[list[Attachment]] | None = None,
        images: list[list[str]] | None = None,
    ) -> list[str]:
        self._check_open()
        options = self._prepare(
            "batch_generate", prompts=prompts, single=False,
            chat_template=chat_template, temperature=temperature, top_p=top_p, top_k=top_k,
            max_new_tokens=max_new_tokens, stop=stop, json_mode=json_mode, keep_alive=keep_alive,
            thinking=thinking, thinking_config=thinking_config, output_schema=output_schema,
            attachments=attachments,
            images=images,
        )
        results = self._dispatch(options)
        return [result.text for result in results]

    def batch_generate_detailed(
        self, prompts: list[PromptLike], *,
        chat_template: ChatTemplateName | ChatTemplate | None = None,
        temperature: float = 0.7, top_p: float | None = 0.95, top_k: int | None = 40,
        max_new_tokens: int | None = None, stop: StopSeq = (), json_mode: bool = False,
        keep_alive: str | int | None = None, thinking: bool | None = None,
        thinking_config: ThinkingConfig | None = None, output_schema: dict[str, Any] | None = None,
        attachments: list[list[Attachment]] | None = None,
        images: list[list[str]] | None = None,
    ) -> list[GenerationResult]:
        self._check_open()
        options = self._prepare(
            "batch_generate_detailed", prompts=prompts, single=False,
            chat_template=chat_template, temperature=temperature, top_p=top_p, top_k=top_k,
            max_new_tokens=max_new_tokens, stop=stop, json_mode=json_mode, keep_alive=keep_alive,
            thinking=thinking, thinking_config=thinking_config, output_schema=output_schema,
            attachments=attachments,
            images=images,
        )
        results = self._dispatch(options)
        return results

    async def agenerate(
        self, prompt: str | None = None, *,
        messages: Sequence[ChatMessage] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None = None,
        temperature: float = 0.7, top_p: float | None = 0.95, top_k: int | None = 40,
        max_new_tokens: int | None = None, stop: StopSeq = (), json_mode: bool = False,
        keep_alive: str | int | None = None, thinking: bool | None = None,
        thinking_config: ThinkingConfig | None = None, output_schema: dict[str, Any] | None = None,
        attachments: list[Attachment] | None = None,
        images: list[str] | None = None,
    ) -> str:
        self._check_open()
        options = self._prepare(
            "agenerate", prompt=prompt, messages=messages, single=True,
            chat_template=chat_template, temperature=temperature, top_p=top_p, top_k=top_k,
            max_new_tokens=max_new_tokens, stop=stop, json_mode=json_mode, keep_alive=keep_alive,
            thinking=thinking, thinking_config=thinking_config, output_schema=output_schema,
            attachments=None if attachments is None else [attachments or []],
            images=None if images is None else [images or []],
        )
        results = await self._adispatch(options)
        return results[0].text

    async def agenerate_detailed(
        self, prompt: str | None = None, *,
        messages: Sequence[ChatMessage] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None = None,
        temperature: float = 0.7, top_p: float | None = 0.95, top_k: int | None = 40,
        max_new_tokens: int | None = None, stop: StopSeq = (), json_mode: bool = False,
        keep_alive: str | int | None = None, thinking: bool | None = None,
        thinking_config: ThinkingConfig | None = None, output_schema: dict[str, Any] | None = None,
        attachments: list[Attachment] | None = None,
        images: list[str] | None = None,
    ) -> GenerationResult:
        self._check_open()
        options = self._prepare(
            "agenerate_detailed", prompt=prompt, messages=messages, single=True,
            chat_template=chat_template, temperature=temperature, top_p=top_p, top_k=top_k,
            max_new_tokens=max_new_tokens, stop=stop, json_mode=json_mode, keep_alive=keep_alive,
            thinking=thinking, thinking_config=thinking_config, output_schema=output_schema,
            attachments=None if attachments is None else [attachments or []],
            images=None if images is None else [images or []],
        )
        results = await self._adispatch(options)
        return results[0]

    async def astream_detailed(
        self, prompt: str | None = None, *,
        messages: Sequence[ChatMessage] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None = None,
        temperature: float = 0.7, top_p: float | None = 0.95, top_k: int | None = 40,
        max_new_tokens: int | None = None, stop: StopSeq = (), json_mode: bool = False,
        keep_alive: str | int | None = None, thinking: bool | None = None,
        thinking_config: ThinkingConfig | None = None, output_schema: dict[str, Any] | None = None,
        attachments: list[Attachment] | None = None,
        images: list[str] | None = None,
    ) -> AsyncIterator[StreamDelta]:
        self._check_open()
        if not isinstance(self.backend, StreamingLLMBackend):
            raise ConfigurationError(f"{self.backend_name} backend does not support streaming")
        options = self._prepare(
            "astream_detailed", prompt=prompt, messages=messages, single=True,
            chat_template=chat_template, temperature=temperature, top_p=top_p, top_k=top_k,
            max_new_tokens=max_new_tokens, stop=stop, json_mode=json_mode, keep_alive=keep_alive,
            thinking=thinking, thinking_config=thinking_config, output_schema=output_schema,
            attachments=None if attachments is None else [attachments or []],
            images=None if images is None else [images or []],
        )
        from .streaming import finish_stream

        stream = self.backend.astream_generate_detailed(**options)
        closed = False
        try:
            async for delta in stream:
                if delta.kind == "finish":
                    assert delta.result is not None  # Guaranteed by StreamDelta validation.
                    terminal = replace(delta, result=finish_stream(delta.result, options))
                    closed = True
                    close = getattr(stream, "aclose", None)
                    if close is not None:
                        await close()
                    yield terminal
                    return
                yield delta
            raise BackendError("Stream ended without finish")
        finally:
            if not closed:
                close = getattr(stream, "aclose", None)
                if close is not None:
                    await close()

    async def abatch_generate(
        self, prompts: list[PromptLike], *,
        chat_template: ChatTemplateName | ChatTemplate | None = None,
        temperature: float = 0.7, top_p: float | None = 0.95, top_k: int | None = 40,
        max_new_tokens: int | None = None, stop: StopSeq = (), json_mode: bool = False,
        keep_alive: str | int | None = None, thinking: bool | None = None,
        thinking_config: ThinkingConfig | None = None, output_schema: dict[str, Any] | None = None,
        attachments: list[list[Attachment]] | None = None,
        images: list[list[str]] | None = None,
    ) -> list[str]:
        self._check_open()
        options = self._prepare(
            "abatch_generate", prompts=prompts, single=False,
            chat_template=chat_template, temperature=temperature, top_p=top_p, top_k=top_k,
            max_new_tokens=max_new_tokens, stop=stop, json_mode=json_mode, keep_alive=keep_alive,
            thinking=thinking, thinking_config=thinking_config, output_schema=output_schema,
            attachments=attachments,
            images=images,
        )
        results = await self._adispatch(options)
        return [result.text for result in results]

    async def abatch_generate_detailed(
        self, prompts: list[PromptLike], *,
        chat_template: ChatTemplateName | ChatTemplate | None = None,
        temperature: float = 0.7, top_p: float | None = 0.95, top_k: int | None = 40,
        max_new_tokens: int | None = None, stop: StopSeq = (), json_mode: bool = False,
        keep_alive: str | int | None = None, thinking: bool | None = None,
        thinking_config: ThinkingConfig | None = None, output_schema: dict[str, Any] | None = None,
        attachments: list[list[Attachment]] | None = None,
        images: list[list[str]] | None = None,
    ) -> list[GenerationResult]:
        self._check_open()
        options = self._prepare(
            "abatch_generate_detailed", prompts=prompts, single=False,
            chat_template=chat_template, temperature=temperature, top_p=top_p, top_k=top_k,
            max_new_tokens=max_new_tokens, stop=stop, json_mode=json_mode, keep_alive=keep_alive,
            thinking=thinking, thinking_config=thinking_config, output_schema=output_schema,
            attachments=attachments,
            images=images,
        )
        results = await self._adispatch(options)
        return results

    def generate_raw(
        self, prompt: str | None = None, *,
        messages: Sequence[ChatMessage] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None = None,
        temperature: float = 0.7, top_p: float | None = 0.95, top_k: int | None = 40,
        max_new_tokens: int | None = None, stop: StopSeq = (), json_mode: bool = False,
        keep_alive: str | int | None = None, thinking: bool | None = None,
        thinking_config: ThinkingConfig | None = None, output_schema: dict[str, Any] | None = None,
        attachments: list[Attachment] | None = None,
        images: list[str] | None = None,
    ) -> GenerationResponse:
        self._check_open()
        if not isinstance(self.backend, RawLLMBackend):
            raise ConfigurationError(f"{self.backend_name} backend does not support raw generation")
        options = self._prepare(
            "generate_raw", prompt=prompt, messages=messages, single=True,
            chat_template=chat_template, temperature=temperature, top_p=top_p, top_k=top_k,
            max_new_tokens=max_new_tokens, stop=stop, json_mode=json_mode, keep_alive=keep_alive,
            thinking=thinking, thinking_config=thinking_config, output_schema=output_schema,
            attachments=None if attachments is None else [attachments or []],
            images=None if images is None else [images or []],
        )
        responses = self.backend.batch_generate_raw(**options)
        _check_alignment(responses, options["prompts"])
        return responses[0]

    async def agenerate_raw(
        self, prompt: str | None = None, *,
        messages: Sequence[ChatMessage] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None = None,
        temperature: float = 0.7, top_p: float | None = 0.95, top_k: int | None = 40,
        max_new_tokens: int | None = None, stop: StopSeq = (), json_mode: bool = False,
        keep_alive: str | int | None = None, thinking: bool | None = None,
        thinking_config: ThinkingConfig | None = None, output_schema: dict[str, Any] | None = None,
        attachments: list[Attachment] | None = None,
        images: list[str] | None = None,
    ) -> GenerationResponse:
        self._check_open()
        if not isinstance(self.backend, RawLLMBackend):
            raise ConfigurationError(f"{self.backend_name} backend does not support raw generation")
        options = self._prepare(
            "agenerate_raw", prompt=prompt, messages=messages, single=True,
            chat_template=chat_template, temperature=temperature, top_p=top_p, top_k=top_k,
            max_new_tokens=max_new_tokens, stop=stop, json_mode=json_mode, keep_alive=keep_alive,
            thinking=thinking, thinking_config=thinking_config, output_schema=output_schema,
            attachments=None if attachments is None else [attachments or []],
            images=None if images is None else [images or []],
        )
        responses = await self.backend.abatch_generate_raw(**options)
        _check_alignment(responses, options["prompts"])
        return responses[0]

    def generate_json(
        self, prompt: str | None = None, *,
        messages: Sequence[ChatMessage] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None = None, validate: bool = False,
        **kwargs: Any,
    ) -> dict[str, Any] | list[Any] | None:
        self._check_open()
        schema = kwargs.get("output_schema")
        if validate and schema is None:
            raise ConfigurationError("generate_json: nothing to validate against")
        kwargs["json_mode"] = True
        raw = self.generate(
            prompt, messages=messages, chat_template=chat_template, **kwargs,
        )
        parsed = _parse_extracted_json(raw)
        if validate and schema is not None and parsed is not None:
            _validate_against_schema(parsed, schema, label="generate_json")
        return parsed

    def batch_generate_json(
        self, prompts: list[PromptLike], *,
        chat_template: ChatTemplateName | ChatTemplate | None = None, validate: bool = False,
        **kwargs: Any,
    ) -> list[dict[str, Any] | list[Any] | None]:
        self._check_open()
        schema = kwargs.get("output_schema")
        if validate and schema is None:
            raise ConfigurationError("batch_generate_json: nothing to validate against")
        kwargs["json_mode"] = True
        raw = self.batch_generate(
            prompts, chat_template=chat_template, **kwargs,
        )
        parsed = [_parse_extracted_json(text) for text in raw]
        if validate and schema is not None:
            for index, value in enumerate(parsed):
                if value is not None:
                    _validate_against_schema(value, schema, label="batch_generate_json", idx=index)
        return parsed

    async def agenerate_json(
        self, prompt: str | None = None, *,
        messages: Sequence[ChatMessage] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None = None, validate: bool = False,
        **kwargs: Any,
    ) -> dict[str, Any] | list[Any] | None:
        self._check_open()
        schema = kwargs.get("output_schema")
        if validate and schema is None:
            raise ConfigurationError("agenerate_json: nothing to validate against")
        kwargs["json_mode"] = True
        raw = await self.agenerate(
            prompt, messages=messages, chat_template=chat_template, **kwargs,
        )
        parsed = _parse_extracted_json(raw)
        if validate and schema is not None and parsed is not None:
            _validate_against_schema(parsed, schema, label="agenerate_json")
        return parsed

    async def abatch_generate_json(
        self, prompts: list[PromptLike], *,
        chat_template: ChatTemplateName | ChatTemplate | None = None, validate: bool = False,
        **kwargs: Any,
    ) -> list[dict[str, Any] | list[Any] | None]:
        self._check_open()
        schema = kwargs.get("output_schema")
        if validate and schema is None:
            raise ConfigurationError("abatch_generate_json: nothing to validate against")
        kwargs["json_mode"] = True
        raw = await self.abatch_generate(
            prompts, chat_template=chat_template, **kwargs,
        )
        parsed = [_parse_extracted_json(text) for text in raw]
        if validate and schema is not None:
            for index, value in enumerate(parsed):
                if value is not None:
                    _validate_against_schema(value, schema, label="abatch_generate_json", idx=index)
        return parsed

    def generate_strict(
        self, prompt: str | None = None, *, messages: Sequence[ChatMessage] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None = None, **kwargs: Any,
    ) -> object:
        self._check_open()
        # Decoder truncation propagates unchanged before parsing or the defensive fallback.
        declaration = getattr(self.backend, "capabilities", None)
        prompted = isinstance(declaration, BackendCapabilities) and not declaration.supports_json_mode
        kwargs["json_mode"] = not prompted
        token = _prompted_strict.set(True) if prompted else None
        try:
            result = self.generate_detailed(
                prompt, messages=messages, chat_template=chat_template, **kwargs,
            )
        finally:
            if token is not None:
                _prompted_strict.reset(token)
        if result.truncated:
            budget = kwargs.get("max_new_tokens")
            raise OutputTruncatedError(
                "Structured generation was truncated", partial_text=result.text,
                max_new_tokens=_DEFAULT_MAX_NEW_TOKENS if budget is None else budget,
                backend=self.backend_name, finish_reason="length",
                partial_reasoning=result.reasoning, reasoning_kind=result.reasoning_kind, usage=result.usage,
            )
        candidate = result.text
        if prompted:
            fence = re.fullmatch(r"```(?:json)?\r?\n(.*?)\r?\n```", candidate.strip(), flags=re.DOTALL)
            if fence is not None:
                candidate = fence.group(1)
        try:
            return parse_strict_json(candidate)
        except StructuredOutputError as exc:
            if prompted:
                exc.raw_text = result.text
            raise

    async def agenerate_strict(
        self, prompt: str | None = None, *, messages: Sequence[ChatMessage] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None = None, **kwargs: Any,
    ) -> object:
        self._check_open()
        # Keep the decoder's exception instance and attachments across the async facade.
        declaration = getattr(self.backend, "capabilities", None)
        prompted = isinstance(declaration, BackendCapabilities) and not declaration.supports_json_mode
        kwargs["json_mode"] = not prompted
        token = _prompted_strict.set(True) if prompted else None
        try:
            result = await self.agenerate_detailed(
                prompt, messages=messages, chat_template=chat_template, **kwargs,
            )
        finally:
            if token is not None:
                _prompted_strict.reset(token)
        if result.truncated:
            budget = kwargs.get("max_new_tokens")
            raise OutputTruncatedError(
                "Structured generation was truncated", partial_text=result.text,
                max_new_tokens=_DEFAULT_MAX_NEW_TOKENS if budget is None else budget,
                backend=self.backend_name, finish_reason="length",
                partial_reasoning=result.reasoning, reasoning_kind=result.reasoning_kind, usage=result.usage,
            )
        candidate = result.text
        if prompted:
            fence = re.fullmatch(r"```(?:json)?\r?\n(.*?)\r?\n```", candidate.strip(), flags=re.DOTALL)
            if fence is not None:
                candidate = fence.group(1)
        try:
            return parse_strict_json(candidate)
        except StructuredOutputError as exc:
            if prompted:
                exc.raw_text = result.text
            raise

    def _prepare(
        self, label: str, *, single: bool, prompt: str | None = None,
        messages: Sequence[ChatMessage] | None = None, prompts: list[PromptLike] | None = None,
        chat_template: ChatTemplateName | ChatTemplate | None, temperature: float, top_p: float | None,
        top_k: int | None, max_new_tokens: int | None, stop: StopSeq, json_mode: bool,
        keep_alive: str | int | None, thinking: bool | None, thinking_config: ThinkingConfig | None,
        output_schema: dict[str, Any] | None, attachments: list[list[Attachment]] | None,
        images: list[list[str]] | None,
    ) -> dict[str, Any]:
        _validate_generation_parameters(
            temperature=temperature, top_p=top_p, top_k=top_k, max_new_tokens=max_new_tokens,
        )
        config, legacy = resolve_thinking_config(thinking_config, thinking)
        effective = config if config is not None and config.requested and not legacy else None
        declaration = getattr(self.backend, "capabilities", None)
        caps = declaration if isinstance(declaration, BackendCapabilities) else None
        if effective is not None and caps is not None and not caps.supports_thinking:
            raise ConfigurationError(f"{self.backend_name} declares it cannot honor `thinking_config`")
        if not single and isinstance(prompts, str):
            raise ConfigurationError(f"{label} does not accept a bare string for prompts")
        _validate_output_schema(output_schema)
        if caps is not None:
            if output_schema is not None and not caps.supports_json_schema:
                raise ConfigurationError(f"{self.backend_name} declares it cannot honor `output_schema`")
            if json_mode and not caps.supports_json_mode:
                raise ConfigurationError(f"{self.backend_name} declares it cannot honor `json_mode`")
        items = prompts if prompts is not None else []
        resolved = _resolve_attachments(attachments, images, 1 if single else len(items))
        for group in resolved or []:
            for attachment in group:
                kind = attachment.kind
                if kind == "image":
                    supported = caps.supports_images if caps is not None else getattr(
                        self.backend, "supports_images", False,
                    )
                    label_kind = "images"
                elif kind == "audio":
                    supported = caps is not None and caps.supports_audio
                    label_kind = "audio"
                else:
                    supported = caps is not None and caps.supports_video
                    label_kind = "video"
                if not supported:
                    raise ConfigurationError(f"{self.backend_name} backend cannot attach {label_kind}")
        templated = (
            chat_template is not None or (single and messages is not None)
            or (not single and any(not isinstance(item, str) for item in items))
        )
        if templated:
            resolver = getattr(self.backend, "resolved_chat_template_for_call", None)
            if resolver is not None and resolver(effective, thinking) is not None:
                raise ConfigurationError("Double chat-templating is not supported")
        rendered: list[str] = []
        if single:
            if prompt is not None and messages is not None:
                raise ConfigurationError("prompt and messages are mutually exclusive")
            if prompt is None and messages is None:
                raise ConfigurationError("Either `prompt` or `messages` must be provided")
            if messages is not None:
                rendered.append(apply_chat_template(
                    messages, chat_template or "generic", on_unsafe_content=self.on_unsafe_content,
                ))
            elif prompt is not None:
                rendered.append(prompt)
        else:
            for item in items:
                rendered.append(item if isinstance(item, str) else apply_chat_template(
                    item, chat_template or "generic", on_unsafe_content=self.on_unsafe_content,
                ))
        if (
            (json_mode or output_schema is not None or _prompted_strict.get()) and max_new_tokens is None
            and not getattr(self, "_warned_structured_budget", False)
        ):
            self._warned_structured_budget = True
            logger.warning("Structured output requested with max_new_tokens left at the default (256)")
        options: dict[str, Any] = {
            "prompts": rendered, "temperature": temperature, "top_p": top_p, "top_k": top_k,
            "max_new_tokens": _DEFAULT_MAX_NEW_TOKENS if max_new_tokens is None else max_new_tokens,
            "stop": stop, "json_mode": json_mode, "keep_alive": keep_alive, "thinking": thinking,
            "output_schema": output_schema, "attachments": resolved,
        }
        if effective is not None:
            options["thinking_config"] = effective
        return options

    def _dispatch(self, options: dict[str, Any]) -> list[GenerationResult]:
        detailed = getattr(self.backend, "batch_generate_detailed", None)
        results: list[GenerationResult]
        if detailed is not None:
            results = detailed(**options)
        else:
            results = [GenerationResult(text=text) for text in self.backend.batch_generate(**options)]
        return _finish_results(results, options)

    async def _adispatch(self, options: dict[str, Any]) -> list[GenerationResult]:
        detailed = getattr(self.backend, "abatch_generate_detailed", None)
        results: list[GenerationResult]
        if detailed is not None:
            results = await detailed(**options)
        else:
            results = [GenerationResult(text=text) for text in await self.backend.abatch_generate(**options)]
        return _finish_results(results, options)


def _check_alignment(results: Sequence[object], prompts: list[str]) -> None:
    if len(results) != len(prompts):
        raise BackendError(
            f"Backend returned {len(results)} completions for {len(prompts)} prompts; alignment is broken"
        )


def _finish_results(results: list[GenerationResult], options: dict[str, Any]) -> list[GenerationResult]:
    _check_alignment(results, options["prompts"])
    if options["json_mode"] or options["output_schema"] is not None or _prompted_strict.get():
        return results
    return [
        replace(result, text=truncate_on_stops(result.text, options["stop"])) if result.text else result
        for result in results
    ]


def _parse_extracted_json(text: str) -> dict[str, Any] | list[Any] | None:
    snippet = _extract_json_snippet(text)
    if snippet is None:
        return None
    try:
        value = json.loads(snippet)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, (dict, list)) else None
