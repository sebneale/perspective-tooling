"""Gemini generation with per-loop clients and SDK-independent response handling."""
from __future__ import annotations

import asyncio
import logging
import random
import time
import weakref
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from types import SimpleNamespace as _Namespace
from typing import Any, ClassVar, cast

from modelrouter.exceptions import (
    BackendError,
    BackendNotAvailable,
    BackendTimeout,
    ConfigurationError,
    MalformedResponse,
    ModelWrappersError,
    OutputTruncatedError,
    _NonRetriableBackendError,
)
from modelrouter.utils._async import bounded_map
from modelrouter.utils._errors import bounded_excerpt
from modelrouter.utils._secrets import (
    attach_log_filters,
    module_logger,
    register_secret,
    scrub_exception_chain,
    validate_api_key,
)
from modelrouter.utils.images import _decode_or_raise, sniff_media_type
from modelrouter.utils.media import Attachment

from ._model_capabilities import gemini_thinking_limits
from .base import (
    BackendCapabilities,
    FinishReason,
    GenerationResult,
    LLMBackend,
    StopSeq,
    ThinkingConfig,
    Usage,
    _reject_unsupported_kinds,
    _validate_attachments,
    resolve_thinking_config,
    unsupported_thinking_fields,
)
from .streaming import StreamDelta

__all__ = ("GeminiBackend",)
logger: logging.Logger = module_logger(__name__)
_SUPPORTED_KINDS: frozenset[str] = frozenset({"image"})

genai: Any
types: Any
try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = types = None
    HAS_GOOGLE_GENAI = False
else:
    HAS_GOOGLE_GENAI = True

httpx: Any
try:
    import httpx
except ImportError:
    httpx = None

_FINISH_REASON_MAP: dict[str, FinishReason] = {
    "STOP": "stop",
    "MAX_TOKENS": "length",
    "SAFETY": "content_filter",
    "RECITATION": "content_filter",
    "BLOCKLIST": "content_filter",
    "PROHIBITED_CONTENT": "content_filter",
    "SPII": "content_filter",
}


def _map_sdk_exception(exc: BaseException, *, async_path: bool = False) -> ModelWrappersError:
    label = "Gemini async SDK" if async_path else "Gemini SDK"
    message = f"{label}: {type(exc).__name__}: {bounded_excerpt(exc)}"
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return BackendTimeout(message)
    if httpx is not None:
        if isinstance(exc, httpx.TimeoutException):
            return BackendTimeout(message)
        if isinstance(exc, httpx.TransportError):
            return BackendNotAvailable(message)
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        if code in (401, 403):
            return ConfigurationError(message)
        if code in (408, 504):
            return BackendTimeout(message)
        if code == 429 or 500 <= code <= 599:
            return BackendError(message)
        return _NonRetriableBackendError(message)
    if any(fragment in type(exc).__name__ for fragment in ("Connection", "Network", "Transport", "Resolve", "DNS")):
        return BackendNotAvailable(message)
    return BackendError(message)


def _map_finish_reason(fr_name: str | None) -> FinishReason:
    return _FINISH_REASON_MAP.get(fr_name, "unknown") if fr_name is not None else "unknown"


def _split_response_text(response: Any) -> tuple[str | None, str | None]:
    candidates = getattr(response, "candidates", None)
    content = getattr(candidates[0], "content", None) if candidates else None
    answers: list[str] = []
    thoughts: list[str] = []
    found = False
    for part in getattr(content, "parts", None) or ():
        text = part.get("text") if isinstance(part, dict) else getattr(part, "text", None)
        thought = part.get("thought", False) if isinstance(part, dict) else getattr(part, "thought", False)
        if text is not None:
            found = True
            (thoughts if thought else answers).append(str(text))
    if found:
        return "".join(answers), "".join(thoughts).strip() or None
    text = getattr(response, "text", None)
    return (str(text) if text is not None else None), None


def _extract_text_or_raise(
    response: Any, *, structured: bool = False, max_new_tokens: int | None = None,
    partial_reasoning: str | None = None, usage: Usage | None = None,
) -> tuple[str, FinishReason]:
    candidates = getattr(response, "candidates", None)
    signal = getattr(candidates[0], "finish_reason", None) if candidates else None
    name = str(getattr(signal, "name", signal)).upper() if signal is not None else None
    text, _ = _split_response_text(response)
    if structured and name == "MAX_TOKENS":
        partial = (text or "").strip()
        raise OutputTruncatedError(
            f"Gemini structured generation hit the max_new_tokens budget ({max_new_tokens}). "
            f"Partial output ({len(partial)} chars) is available on .partial_text. "
            "Raise max_new_tokens or shorten the schema.",
            partial_text=partial, max_new_tokens=max_new_tokens, backend="gemini",
            partial_reasoning=partial_reasoning,
            reasoning_kind="summary" if partial_reasoning is not None else None, usage=usage,
        )
    if text:
        return text.strip(), _map_finish_reason(name)
    blocked = getattr(getattr(response, "prompt_feedback", None), "block_reason", None)
    if blocked:
        raise BackendError(f"Gemini blocked the prompt: {getattr(blocked, 'name', blocked)}")
    if name not in (None, "STOP", "MAX_TOKENS", "FINISH_REASON_UNSPECIFIED"):
        raise BackendError(f"Gemini finish_reason={name}")
    return "", _map_finish_reason(name)


def _stream_field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, Mapping) else getattr(value, name, None)


class _StreamAggregate:
    """Private response shape, independent of the SDK's model constructors."""

    def __init__(self) -> None:
        self.candidates = [_Namespace(content=_Namespace(parts=[]), finish_reason=None)]
        self.usage_metadata: Any = None
        self.prompt_feedback: Any = None

    def append(self, chunk: Any, key: str | None) -> Iterator[tuple[str, bool]]:
        def malformed() -> MalformedResponse:
            error = MalformedResponse("Malformed Gemini stream chunk", raw_text=repr(chunk))
            scrub_exception_chain(error, key)
            error.raw_text = (error.raw_text or "")[:1000]
            return error

        def sequence(value: Any) -> bool:
            return isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray))

        def shaped(value: Any, field: str) -> bool:
            return isinstance(value, Mapping) or hasattr(value, field)

        if not shaped(chunk, "candidates"):
            raise malformed()
        for name in ("usage_metadata", "prompt_feedback"):
            value = _stream_field(chunk, name)
            if value is not None:
                setattr(self, name, value)
        candidates = _stream_field(chunk, "candidates")
        if candidates is None:
            return
        if not sequence(candidates):
            raise malformed()
        if not candidates:
            return
        candidate = candidates[0]
        if not shaped(candidate, "content"):
            raise malformed()
        finish = _stream_field(candidate, "finish_reason")
        if finish is not None:
            self.candidates[0].finish_reason = finish
        content = _stream_field(candidate, "content")
        if content is None:
            return
        if not shaped(content, "parts"):
            raise malformed()
        parts = _stream_field(content, "parts")
        if parts is None:
            return
        if not sequence(parts):
            raise malformed()
        for part in parts:
            if not shaped(part, "text") and not hasattr(part, "__dict__"):
                raise malformed()
            text = _stream_field(part, "text")
            thought = bool(_stream_field(part, "thought"))
            if text is not None and not isinstance(text, str):
                raise malformed()
            self.candidates[0].content.parts.append(dict(part) if isinstance(part, Mapping) else part)
            if text:
                yield text, thought


class GeminiBackend(LLMBackend):
    _lifecycle_drains_deferred: ClassVar[bool] = True

    supports_images = True
    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        supports_images=True, supports_thinking=True, supports_json_mode=True, supports_json_schema=True,
        supports_streaming=True,
    )

    def __init__(
        self, *, api_key: str, model: str, api_version: str | None = None,
        timeout_seconds: float | None = 60.0, request_retries: int | None = 1,
        request_retry_backoff: float | None = 0.5, num_ctx: int | None = None, verbose: bool = True,
        thinking_include_thoughts: bool | None = None, thinking_budget: int | None = None,
        thinking_level: str | None = None, response_mime_type: str | None = None,
        response_schema: dict[str, Any] | None = None, safety_settings: list[dict[str, Any]] | None = None,
        max_concurrency: int = 16, **unknown_kwargs: Any,
    ) -> None:
        self._sync_clients: list[Any] = []
        self._async_clients: list[tuple[Any, asyncio.AbstractEventLoop | None]] = []
        if not HAS_GOOGLE_GENAI:
            raise ConfigurationError("Install modelrouter[gemini] to use Gemini")
        if unknown_kwargs:
            logger.warning("unrecognised constructor kwargs: %s", sorted(unknown_kwargs))
        model = str(model).strip()
        version = str(api_version).strip() if api_version is not None else None
        retries = 1 if request_retries is None else int(request_retries)
        backoff = 0.5 if request_retry_backoff is None else float(request_retry_backoff)
        timeout = None if timeout_seconds is None else float(timeout_seconds)
        key = validate_api_key(api_key)
        if key is None:
            raise ConfigurationError("api_key must not be empty")
        register_secret(self, key)
        if not model:
            raise ConfigurationError("`model` must not be empty")
        if retries < 0:
            raise ConfigurationError("request_retries must be non-negative")
        if backoff < 0:
            raise ConfigurationError("request_retry_backoff must be non-negative")
        if timeout is not None and timeout <= 0:
            raise ConfigurationError("timeout_seconds must be positive")
        if num_ctx is not None:
            raise ConfigurationError("num_ctx is not supported")
        concurrency = int(max_concurrency)
        if concurrency < 1:
            raise ConfigurationError("max_concurrency must be positive")
        self.model, self.timeout = model, timeout
        self.retries, self.backoff = retries, backoff
        self._max_concurrency = concurrency
        options: dict[str, Any] = {}
        if version:
            options["api_version"] = version
        if timeout is not None:
            options["timeout"] = int(timeout * 1000)
        self._client_options = {
            "api_key": key,
            "http_options": types.HttpOptions(**options) if options else None,
        }
        self.client = self._construct_client()
        if not any(client is self.client for client in self._sync_clients):
            self._sync_clients.append(self.client)
        if not any(client is self.client for client, _ in self._async_clients):
            self._async_clients.append((self.client, None))
        self._client_loop: asyncio.AbstractEventLoop | None = None
        self._closed = False
        self._semaphores: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
            weakref.WeakKeyDictionary()
        )
        self._default_thinking: Any = None
        if thinking_budget is not None and thinking_level:
            raise ConfigurationError("thinking budget and level are mutually exclusive")
        if thinking_include_thoughts is False and thinking_budget is None and not thinking_level:
            self._default_thinking = types.ThinkingConfig(include_thoughts=False)
        elif thinking_include_thoughts is not None or thinking_budget is not None or thinking_level:
            defaults: dict[str, Any] = {
                "effort": thinking_level or None,
                "budget_tokens": "auto" if thinking_budget == -1 else thinking_budget,
                "include_reasoning": thinking_include_thoughts is True,
            }
            self._default_thinking = self._thinking(ThinkingConfig(**defaults), None)
        from copy import deepcopy

        self._schema = deepcopy(response_schema)
        self._safety = deepcopy(safety_settings)
        self._mime = response_mime_type

    def _construct_client(self) -> Any:
        try:
            client = genai.Client(**self._client_options)
            attach_log_filters()
            return client
        except Exception as exc:
            mapped = ConfigurationError(f"Failed to initialise Gemini client: {type(exc).__name__}")
            mapped.__cause__ = exc
            scrub_exception_chain(mapped, self._client_options["api_key"])
            raise mapped from exc

    def _thinking(self, thinking_config: ThinkingConfig | None, thinking: bool | None) -> Any:
        if thinking_config is None and thinking is None:
            return self._default_thinking
        config, legacy = resolve_thinking_config(thinking_config, thinking)
        if config is None or not config.requested:
            return None
        if unsupported_thinking_fields(
            config, allowed=frozenset({"enabled", "effort", "budget_tokens", "include_reasoning", "summary"}),
        ):
            raise ConfigurationError("Unsupported thinking fields")
        if config.summary not in (None, "auto"):
            raise ConfigurationError("Unsupported thinking summary style")
        limits = gemini_thinking_limits(self.model)
        if limits is None:
            if legacy:
                return self._default_thinking
            raise ConfigurationError("No thinking mapping for this model")
        fields: dict[str, Any] = {}
        if limits.levels is not None:
            if config.budget_tokens is not None:
                raise ConfigurationError("This model uses levels, not numeric budgets")
            if config.enabled is False or config.effort == "none":
                if legacy:
                    return self._default_thinking
                if not limits.can_disable:
                    raise ConfigurationError("Thinking cannot be disabled")
            if config.effort is not None:
                if config.effort not in limits.levels:
                    raise ConfigurationError("Choose one of the supported levels")
                fields["thinking_level"] = config.effort
        elif limits.budget_range is not None:
            if config.effort is not None:
                raise ConfigurationError("This model requires a numeric thinking budget")
            budget = -1 if config.budget_tokens == "auto" else config.budget_tokens
            if config.enabled is False:
                budget = 0
            elif config.enabled is True and budget is None:
                budget = -1
            if budget == 0 and not limits.can_disable:
                if legacy:
                    return self._default_thinking
                raise ConfigurationError("Cannot disable thinking")
            if isinstance(budget, int) and budget not in (-1, 0):
                low, high = limits.budget_range
                if not low <= budget <= high:
                    raise ConfigurationError("thinking budget is out of range")
            if budget is not None:
                fields["thinking_budget"] = budget
        if config.include_reasoning or config.summary == "auto":
            fields["include_thoughts"] = True
        return types.ThinkingConfig(**fields) if fields else None

    def _config(
        self, temperature: float, top_p: float | None, top_k: int | None, max_new_tokens: int,
        stop: StopSeq, json_mode: bool, thinking: bool | None, thinking_config: ThinkingConfig | None,
        output_schema: dict[str, Any] | None,
    ) -> tuple[Any, bool, bool]:
        mapped = self._thinking(thinking_config, thinking)
        schema = self._schema if output_schema is None else output_schema
        mime = self._mime
        if output_schema is not None or (not mime and (json_mode or schema is not None)):
            mime = "application/json"
        fields: dict[str, Any] = {
            "temperature": temperature, "top_k": top_k, "max_output_tokens": max_new_tokens,
            "stop_sequences": [item for item in stop if item] or None,
            "response_mime_type": mime, "response_schema": schema,
            "thinking_config": mapped, "safety_settings": self._safety,
        }
        if top_p is not None:
            fields["top_p"] = top_p
        structured = json_mode or output_schema is not None or self._schema is not None
        structured = structured or self._mime == "application/json"
        disclose = bool(cast(bool, getattr(mapped, "include_thoughts", False)))
        return types.GenerateContentConfig(**fields), structured, disclose

    def _contents(self, prompt: str, attachments: list[Attachment]) -> Any:
        if not attachments:
            return prompt
        parts = [
            types.Part.from_bytes(
                data=_decode_or_raise(item.data, what="Image"),
                mime_type=item.media_type or sniff_media_type(item.data),
            )
            for item in attachments
        ]
        return [*parts, prompt]

    def _result(self, response: Any, structured: bool, disclose: bool, budget: int) -> GenerationResult:
        reasoning = _split_response_text(response)[1] if disclose else None
        usage = None
        metadata = getattr(response, "usage_metadata", None)
        if metadata is not None:
            counts = tuple(getattr(metadata, name, None) for name in (
                "prompt_token_count", "candidates_token_count", "total_token_count",
            ))
            if all(
                value is None or (isinstance(value, int) and not isinstance(value, bool)) for value in counts
            ):
                usage = Usage(*counts)
            else:
                usage = Usage()
        text, finish = _extract_text_or_raise(
            response, structured=structured, max_new_tokens=budget, partial_reasoning=reasoning, usage=usage,
        )
        return GenerationResult(
            text=text, finish_reason=finish, reasoning=reasoning,
            reasoning_kind="summary" if reasoning is not None else None,
            usage=usage,
        )

    def _delay(self, error: ModelWrappersError, attempt: int) -> float | None:
        if isinstance(error, (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError)):
            return None
        if not isinstance(error, BackendError) or attempt == self.retries:
            return None
        return random.uniform(0, self.backoff * 2**attempt) if self.backoff else 0.0

    def _async_resources(self) -> tuple[Any, asyncio.Semaphore]:
        self._check_open()
        loop = asyncio.get_running_loop()
        if self._client_loop is not None and self._client_loop is not loop:
            self.client = self._construct_client()
            if not any(client is self.client for client in self._sync_clients):
                self._sync_clients.append(self.client)
            if not any(client is self.client for client, _ in self._async_clients):
                self._async_clients.append((self.client, None))
        self._client_loop = loop
        self._async_clients = [
            (client, loop if client is self.client else owner)
            for client, owner in self._async_clients
        ]
        for previous in list(self._semaphores):
            if previous.is_closed():
                self._semaphores.pop(previous, None)
        semaphore = self._semaphores.get(loop)
        if semaphore is None:
            semaphore = asyncio.Semaphore(self._max_concurrency)
            self._semaphores[loop] = semaphore
        return self.client, semaphore

    def _check_open(self) -> None:
        if getattr(self, "_closed", False):
            raise ConfigurationError("client is closed")

    async def _drain_async(self) -> None:
        loop = asyncio.get_running_loop()
        for client, owner in list(getattr(self, "_async_clients", ())):
            if owner is not None and owner is not loop and not owner.is_closed():
                continue
            try:
                await client.aio.aclose()
            except Exception:
                logger.debug("client cleanup failed")
            else:
                self._async_clients = [
                    entry for entry in self._async_clients if entry[0] is not client
                ]

    def close(self) -> None:
        self._closed = True
        if hasattr(self, "_semaphores"):
            self._semaphores.clear()
        for client in list(getattr(self, "_sync_clients", ())):
            try:
                client.close()
            except Exception:
                logger.debug("client cleanup failed")
            else:
                self._sync_clients = [owned for owned in self._sync_clients if owned is not client]
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            if any(owner is None or owner.is_closed() for _, owner in getattr(self, "_async_clients", ())):
                asyncio.run(self._drain_async())

    async def aclose(self) -> None:
        self._closed = True
        try:
            await self._drain_async()
        finally:
            self.close()

    def stream_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> Iterator[StreamDelta]:
        self._check_open()
        if len(prompts) != 1:
            raise ConfigurationError("Gemini streaming requires exactly one prompt")
        _validate_attachments(attachments, len(prompts))
        _reject_unsupported_kinds(attachments, supported=_SUPPORTED_KINDS, backend_label="gemini")
        config, structured, disclose = self._config(
            temperature, top_p, top_k, max_new_tokens, stop, json_mode, thinking, thinking_config, output_schema,
        )
        for attempt in range(self.retries + 1):
            aggregate = _StreamAggregate()
            sequence = 0
            try:
                try:
                    contents = self._contents(prompts[0], attachments[0] if attachments is not None else [])
                    stream = self.client.models.generate_content_stream(
                        model=self.model, contents=contents, config=config,
                    )
                    try:
                        for chunk in stream:
                            for text, thought in aggregate.append(chunk, self._client_options["api_key"]):
                                if thought and not disclose:
                                    continue
                                delta = StreamDelta(
                                    "reasoning" if thought else "text", sequence, text=text,
                                    reasoning_kind="summary" if thought else None,
                                )
                                sequence += 1
                                yield delta
                        result = self._result(aggregate, structured, disclose, max_new_tokens)
                    finally:
                        stream.close()
                except ModelWrappersError:
                    raise
                except Exception as exc:
                    mapped = _map_sdk_exception(exc)
                    mapped.__cause__ = exc
                    scrub_exception_chain(mapped, self._client_options["api_key"])
                    raise mapped from exc
            except OutputTruncatedError as exc:
                if exc.usage is not None:
                    yield StreamDelta("usage", sequence, usage=exc.usage)
                raise
            except ModelWrappersError as exc:
                delay = None if sequence else self._delay(exc, attempt)
                if delay is None:
                    raise
                if delay:
                    time.sleep(delay)
            else:
                if result.usage is not None:
                    yield StreamDelta("usage", sequence, usage=result.usage)
                    sequence += 1
                yield StreamDelta("finish", sequence, result=result)
                return

    async def astream_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> AsyncIterator[StreamDelta]:
        self._check_open()
        if len(prompts) != 1:
            raise ConfigurationError("Gemini streaming requires exactly one prompt")
        _validate_attachments(attachments, len(prompts))
        _reject_unsupported_kinds(attachments, supported=_SUPPORTED_KINDS, backend_label="gemini")
        config, structured, disclose = self._config(
            temperature, top_p, top_k, max_new_tokens, stop, json_mode, thinking, thinking_config, output_schema,
        )
        client, semaphore = self._async_resources()
        for attempt in range(self.retries + 1):
            aggregate = _StreamAggregate()
            sequence = 0
            try:
                try:
                    contents = self._contents(prompts[0], attachments[0] if attachments is not None else [])
                    async with semaphore:
                        stream = await client.aio.models.generate_content_stream(
                            model=self.model, contents=contents, config=config,
                        )
                        try:
                            async for chunk in stream:
                                for text, thought in aggregate.append(chunk, self._client_options["api_key"]):
                                    if thought and not disclose:
                                        continue
                                    delta = StreamDelta(
                                        "reasoning" if thought else "text", sequence, text=text,
                                        reasoning_kind="summary" if thought else None,
                                    )
                                    sequence += 1
                                    yield delta
                            result = self._result(aggregate, structured, disclose, max_new_tokens)
                        finally:
                            await stream.aclose()
                except ModelWrappersError:
                    raise
                except Exception as exc:
                    mapped = _map_sdk_exception(exc, async_path=True)
                    mapped.__cause__ = exc
                    scrub_exception_chain(mapped, self._client_options["api_key"])
                    raise mapped from exc
            except OutputTruncatedError as exc:
                if exc.usage is not None:
                    yield StreamDelta("usage", sequence, usage=exc.usage)
                raise
            except ModelWrappersError as exc:
                delay = None if sequence else self._delay(exc, attempt)
                if delay is None:
                    raise
                if delay:
                    await asyncio.sleep(delay)
            else:
                if result.usage is not None:
                    yield StreamDelta("usage", sequence, usage=result.usage)
                    sequence += 1
                yield StreamDelta("finish", sequence, result=result)
                return

    def batch_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResult]:
        self._check_open()
        _validate_attachments(attachments, len(prompts))
        _reject_unsupported_kinds(attachments, supported=_SUPPORTED_KINDS, backend_label="gemini")
        config, structured, disclose = self._config(
            temperature, top_p, top_k, max_new_tokens, stop, json_mode, thinking, thinking_config, output_schema,
        )
        results = []
        for index, prompt in enumerate(prompts):
            for attempt in range(self.retries + 1):
                try:
                    try:
                        contents = self._contents(prompt, attachments[index] if attachments is not None else [])
                        response = self.client.models.generate_content(
                            model=self.model, contents=contents, config=config,
                        )
                        result = self._result(response, structured, disclose, max_new_tokens)
                    except ModelWrappersError:
                        raise
                    except Exception as exc:
                        mapped = _map_sdk_exception(exc)
                        mapped.__cause__ = exc
                        scrub_exception_chain(mapped, self._client_options["api_key"])
                        raise mapped from exc
                except ModelWrappersError as exc:
                    delay = self._delay(exc, attempt)
                    if delay is None:
                        raise
                    if delay:
                        time.sleep(delay)
                else:
                    results.append(result)
                    break
        return results

    async def abatch_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResult]:
        self._check_open()
        _validate_attachments(attachments, len(prompts))
        _reject_unsupported_kinds(attachments, supported=_SUPPORTED_KINDS, backend_label="gemini")
        config, structured, disclose = self._config(
            temperature, top_p, top_k, max_new_tokens, stop, json_mode, thinking, thinking_config, output_schema,
        )
        client, semaphore = self._async_resources()

        async def generate(index: int) -> GenerationResult:
            for attempt in range(self.retries + 1):
                try:
                    try:
                        contents = self._contents(prompts[index], attachments[index] if attachments is not None else [])
                        async with semaphore:
                            response = await client.aio.models.generate_content(
                                model=self.model, contents=contents, config=config,
                            )
                        return self._result(response, structured, disclose, max_new_tokens)
                    except ModelWrappersError:
                        raise
                    except Exception as exc:
                        mapped = _map_sdk_exception(exc, async_path=True)
                        mapped.__cause__ = exc
                        scrub_exception_chain(mapped, self._client_options["api_key"])
                        raise mapped from exc
                except ModelWrappersError as exc:
                    delay = self._delay(exc, attempt)
                    if delay is None:
                        raise
                    if delay:
                        await asyncio.sleep(delay)
            raise AssertionError("Retry loop exhausted without a result or error")

        return await bounded_map(list(range(len(prompts))), generate, max_workers=self._max_concurrency)

    def batch_generate(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[str]:
        self._check_open()
        return [result.text for result in self.batch_generate_detailed(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            keep_alive, thinking, thinking_config, output_schema, attachments,
        )]

    async def abatch_generate(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[str]:
        self._check_open()
        return [result.text for result in await self.abatch_generate_detailed(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            keep_alive, thinking, thinking_config, output_schema, attachments,
        )]
