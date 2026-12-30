"""OpenAI Responses API generation with validated credentials and optional sampling."""
from __future__ import annotations

import asyncio
import logging
import os
import random
import time
from collections.abc import AsyncIterator, Iterator, Mapping
from typing import Any, ClassVar

from modelrouter.exceptions import (
    AuthenticationError,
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
from modelrouter.utils._transport import _retry_after_s, build_http_client, close_http_client, map_sdk_error
from modelrouter.utils.media import Attachment, as_data_url

from ._model_capabilities import OPENAI_REASONING_EFFORTS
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

__all__ = ("OpenAIBackend",)
logger: logging.Logger = module_logger(__name__)
_SUPPORTED_KINDS: frozenset[str] = frozenset({"image"})
_FACADE_DEFAULT_TEMPERATURE = 0.7
_FACADE_DEFAULT_TOP_P = 0.95

OpenAI: Any
AsyncOpenAI: Any
APIConnectionError: Any
APIStatusError: Any
APITimeoutError: Any
APIError: Any
try:
    from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, AsyncOpenAI, OpenAI
except ImportError:
    OpenAI = AsyncOpenAI = APIConnectionError = APIStatusError = APITimeoutError = None
    APIError = None
    HAS_OPENAI = False
else:
    HAS_OPENAI = True


def _is_instance(exc: BaseException, klass: Any) -> bool:
    return isinstance(klass, type) and isinstance(exc, klass)


def _map_sdk_exception(exc: BaseException, *, async_path: bool = False) -> ModelWrappersError:
    label = "OpenAI async SDK" if async_path else "OpenAI SDK"
    message = f"{label} request failed: {type(exc).__name__}: {bounded_excerpt(exc)}"
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or _is_instance(exc, APITimeoutError):
        return BackendTimeout(message)
    if _is_instance(exc, APIConnectionError):
        return BackendNotAvailable(message)
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        if 300 <= status < 400:
            return BackendNotAvailable("Redirect refused", status_code=status)
        if status in (401, 403):
            return AuthenticationError(f"{label} authentication failed: {status}", status_code=status)
        retry_after = _retry_after_s(exc)
        if status in (408, 504):
            return BackendTimeout(message, status_code=status, retry_after_s=retry_after)
        if status == 429 or 500 <= status <= 599:
            return BackendError(message, status_code=status, retry_after_s=retry_after)
        return _NonRetriableBackendError(message, status_code=status, retry_after_s=retry_after)
    if _is_instance(exc, APIStatusError):
        return BackendError(message)
    if any(fragment in type(exc).__name__ for fragment in ("Connection", "Network", "Transport", "Resolve", "DNS")):
        return BackendNotAvailable(message)
    return BackendError(message)


def _map_finish_reason(status: Any, incomplete_reason: Any) -> FinishReason:
    if status == "completed":
        return "stop"
    if status == "incomplete" and incomplete_reason == "max_output_tokens":
        return "length"
    if status == "incomplete" and incomplete_reason == "content_filter":
        return "content_filter"
    return "unknown"


def _raise_if_refused(response: Any) -> None:
    for output in getattr(response, "output", None) or ():
        if getattr(output, "refusal", None):
            raise BackendError("OpenAI refused the request")
        for part in getattr(output, "content", None) or ():
            if getattr(part, "type", None) == "refusal":
                raise BackendError("OpenAI refused the request")


def _extract_reasoning_summary(response: Any) -> str | None:
    summaries: list[str] = []
    for output in getattr(response, "output", None) or ():
        if getattr(output, "type", None) != "reasoning":
            continue
        summary = getattr(output, "summary", None)
        if isinstance(summary, str):
            if summary.strip():
                summaries.append(summary.strip())
            continue
        for part in summary or ():
            text = part.get("text") if isinstance(part, dict) else getattr(part, "text", None)
            if text is not None and str(text).strip():
                summaries.append(str(text).strip())
    return "\n\n".join(summaries) or None


def _reasoning_summary_requested(request: dict[str, Any]) -> bool:
    reasoning = request.get("reasoning")
    return isinstance(reasoning, dict) and reasoning.get("summary") is not None


def _extract_text_or_raise(
    response: Any, *, structured: bool = False, max_new_tokens: int | None = None,
    partial_reasoning: str | None = None, usage: Usage | None = None,
) -> tuple[str, FinishReason]:
    status = getattr(response, "status", None)
    incomplete = getattr(response, "incomplete_details", None) if status == "incomplete" else None
    finish_reason = _map_finish_reason(status, getattr(incomplete, "reason", None))
    if finish_reason == "length":
        partial = str(getattr(response, "output_text", None) or "").strip()
        if structured:
            raise OutputTruncatedError(
                f"OpenAI structured generation hit the max_new_tokens budget ({max_new_tokens}). "
                f"Partial output ({len(partial)} chars) is available on .partial_text. "
                "Raise max_new_tokens or shorten the schema.",
                partial_text=partial, max_new_tokens=max_new_tokens, backend="openai",
                partial_reasoning=partial_reasoning,
                reasoning_kind="summary" if partial_reasoning is not None else None, usage=usage,
            )
        if not partial:
            _raise_if_refused(response)
        return partial, finish_reason
    text = getattr(response, "output_text", None)
    if text:
        return str(text).strip(), finish_reason
    _raise_if_refused(response)
    if status not in (None, "completed"):
        raise BackendError(f"OpenAI response status={status}")
    return "", finish_reason


class OpenAIBackend(LLMBackend):
    _lifecycle_drains_deferred: ClassVar[bool] = True

    supports_images = True
    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        supports_images=True, supports_thinking=True, supports_json_mode=True, supports_json_schema=True,
        supports_streaming=True,
    )

    def __init__(
        self, *, api_key: str, model: str, base_url: str | None = None,
        timeout_seconds: float | None = 60.0, request_retries: int | None = 1,
        request_retry_backoff: float | None = 0.5, num_ctx: int | None = None,
        verbose: bool = True, response_schema: dict[str, Any] | None = None,
        max_concurrency: int = 16, system_prompt: str | None = None,
        ca_file: str | os.PathLike[str] | None = None, redirect_guard: bool = False,
        proxies: Mapping[str, str] | str | None = None, **unknown_kwargs: Any,
    ) -> None:
        self._sync_clients: list[Any] = []
        self._async_clients: list[tuple[Any, asyncio.AbstractEventLoop | None]] = []
        if not HAS_OPENAI:
            raise ConfigurationError("Install modelrouter[openai] to use OpenAI")
        if unknown_kwargs:
            logger.warning("unrecognised constructor kwargs: %s", sorted(unknown_kwargs))
        model = str(model).strip()
        base_url = base_url.strip() if base_url is not None else None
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
        self.system_prompt = system_prompt
        self._ca_file = ca_file
        self._proxies = proxies  # redirect_guard is accepted for old callers. Redirects are always refused.
        self.retries, self.backoff = retries, backoff
        self._max_concurrency = concurrency
        self._schema = dict(response_schema) if response_schema is not None else None
        self._client_options: dict[str, Any] = {"api_key": key, "max_retries": 0}
        if base_url:
            self._client_options["base_url"] = base_url
        if timeout is not None:
            self._client_options["timeout"] = timeout
        try:
            self.client = self._new_client(async_=False)
            if not any(client is self.client for client in self._sync_clients):
                self._sync_clients.append(self.client)
            attach_log_filters()
            self.async_client = self._new_client(async_=True)
            if not any(client is self.async_client for client, _ in self._async_clients):
                self._async_clients.append((self.async_client, None))
            attach_log_filters()
        except ConfigurationError:
            raise
        except Exception as exc:
            mapped = ConfigurationError(f"Failed to initialise OpenAI client: {type(exc).__name__}")
            mapped.__cause__ = exc
            scrub_exception_chain(mapped, self._client_options["api_key"])
            raise mapped from exc
        self._async_loop: asyncio.AbstractEventLoop | None = None
        self._async_closed = False
        self._semaphore: asyncio.Semaphore | None = asyncio.Semaphore(concurrency)
        if verbose:
            logger.info("OpenAI backend ready for %s", model)

    def _new_client(self, *, async_: bool) -> Any:
        transport = build_http_client(timeout=self.timeout, proxies=self._proxies, async_=async_, ca_file=self._ca_file)
        factory = AsyncOpenAI if async_ else OpenAI
        try:
            return factory(**self._client_options, http_client=transport)
        except Exception:
            close_http_client(transport, async_=async_)
            raise

    def _async_resources(self) -> tuple[Any, asyncio.Semaphore]:
        self._check_open()
        loop = asyncio.get_running_loop()
        if self._async_loop is not None and self._async_loop is not loop:
            try:
                self.async_client = self._new_client(async_=True)
                if not any(client is self.async_client for client, _ in self._async_clients):
                    self._async_clients.append((self.async_client, None))
                attach_log_filters()
            except ConfigurationError:
                raise
            except Exception as exc:
                mapped = ConfigurationError(f"Failed to initialise OpenAI client: {type(exc).__name__}")
                mapped.__cause__ = exc
                scrub_exception_chain(mapped, self._client_options["api_key"])
                raise mapped from exc
        if self._async_loop is not loop:
            self._semaphore = asyncio.Semaphore(self._max_concurrency)
        self._async_loop = loop
        self._async_clients = [
            (client, loop if client is self.async_client else owner)
            for client, owner in self._async_clients
        ]
        assert self._semaphore is not None
        return self.async_client, self._semaphore

    def _check_open(self) -> None:
        if getattr(self, "_async_closed", False):
            raise ConfigurationError("client is closed")

    async def _drain_async(self) -> None:
        loop = asyncio.get_running_loop()
        for client, owner in list(getattr(self, "_async_clients", ())):
            if owner is not None and owner is not loop and not owner.is_closed():
                continue
            try:
                await client.close()
            except Exception:
                logger.debug("client cleanup failed")
            else:
                self._async_clients = [
                    entry for entry in self._async_clients if entry[0] is not client
                ]

    def close(self) -> None:
        self._async_closed = True
        self._semaphore = None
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
        self._async_closed = True
        try:
            await self._drain_async()
        finally:
            self.close()

    def retrieve_model(self) -> str:
        """Probe model identity once over the generation transport."""
        self._check_open()
        try:
            response = self.client.models.retrieve(self.model)
        except Exception as exc:
            raise map_sdk_error(exc, api_key=self._client_options["api_key"]) from exc
        return str(response.id)

    async def aretrieve_model(self) -> str:
        client, semaphore = self._async_resources()
        try:
            async with semaphore:
                response = await client.models.retrieve(self.model)
        except Exception as exc:
            raise map_sdk_error(exc, api_key=self._client_options["api_key"]) from exc
        return str(response.id)

    def _build_request(
        self, prompt: str, temperature: float, top_p: float | None, max_new_tokens: int,
        json_mode: bool, thinking: bool | None, thinking_config: ThinkingConfig | None,
        output_schema: dict[str, Any] | None, attachments: list[Attachment],
    ) -> dict[str, Any]:
        config, _ = resolve_thinking_config(thinking_config, thinking)
        reasoning: dict[str, Any] = {}
        if config is not None and config.requested and not config.disable_only:
            if unsupported_thinking_fields(
                config, allowed=frozenset({"enabled", "effort", "include_reasoning", "summary"}),
            ):
                raise ConfigurationError("OpenAI does not support a numeric reasoning budget")
            if config.effort is not None and config.effort not in OPENAI_REASONING_EFFORTS:
                raise ConfigurationError(f"OpenAI does not support reasoning effort '{config.effort}'")
            if (config.enabled is False or config.effort == "none") and (
                config.include_reasoning or config.summary is not None
            ):
                raise ConfigurationError("Reasoning summaries require enabled reasoning")
            if config.effort is not None:
                reasoning["effort"] = config.effort
            elif config.enabled is not None:
                reasoning["effort"] = "medium" if config.enabled else "none"
            if config.summary is not None:
                reasoning["summary"] = config.summary
            elif config.include_reasoning:
                reasoning["summary"] = "auto"
        request: dict[str, Any] = {"model": self.model, "input": prompt, "max_output_tokens": max_new_tokens}
        if self.system_prompt:
            request["instructions"] = self.system_prompt
        if attachments:
            content = [{"type": "input_text", "text": prompt}]
            content.extend({"type": "input_image", "image_url": as_data_url(item)} for item in attachments)
            request["input"] = [{"role": "user", "content": content}]
        if reasoning:
            request["reasoning"] = reasoning
        if temperature != _FACADE_DEFAULT_TEMPERATURE:
            request["temperature"] = temperature
        if top_p is not None and top_p != _FACADE_DEFAULT_TOP_P:
            request["top_p"] = top_p
        schema = self._schema if output_schema is None else output_schema
        if schema is not None:
            request["text"] = {"format": {
                "type": "json_schema", "name": "structured_output", "strict": True, "schema": schema,
            }}
        elif json_mode:
            request["text"] = {"format": {"type": "json_object"}}
        return request

    def _read_result(self, response: Any, request: dict[str, Any], structured: bool) -> GenerationResult:
        truncating = structured and _map_finish_reason(
            getattr(response, "status", None),
            getattr(getattr(response, "incomplete_details", None), "reason", None),
        ) == "length"
        summary = None
        summary_error = None
        if _reasoning_summary_requested(request):
            try:
                summary = _extract_reasoning_summary(response)
            except Exception as exc:
                if not truncating:
                    summary_error = exc
                # Extract outside the handler so its errors have no parsing context.
        usage = None
        metadata = getattr(response, "usage", None)
        if metadata is not None:
            counts = tuple(getattr(metadata, name, None) for name in ("input_tokens", "output_tokens", "total_tokens"))
            if all(value is None or (isinstance(value, int) and not isinstance(value, bool)) for value in counts):
                usage = Usage(*counts)
            else:
                usage = Usage()
        answer, finish = _extract_text_or_raise(
            response, structured=structured, max_new_tokens=request["max_output_tokens"],
            partial_reasoning=summary, usage=usage,
        )
        if summary_error is not None:
            raise summary_error
        return GenerationResult(
            text=answer, finish_reason=finish, reasoning=summary,
            reasoning_kind="summary" if summary is not None else None,
            usage=usage,
        )

    def _malformed_event(self, event: Any) -> MalformedResponse:
        error = MalformedResponse("Malformed OpenAI streaming event", raw_text=repr(event))
        scrub_exception_chain(error, self._client_options["api_key"])
        error.raw_text = (error.raw_text or "")[:1000]
        return error

    def _stream_event(
        self, event: Any, stream: Any, request: dict[str, Any], structured: bool, sequence: int,
    ) -> StreamDelta | GenerationResult | None:
        kind = getattr(event, "type", None)
        if not isinstance(kind, str):
            raise self._malformed_event(event)
        if kind in ("response.output_text.delta", "response.reasoning_summary_text.delta"):
            fragment = getattr(event, "delta", None)
            if not isinstance(fragment, str):
                raise self._malformed_event(event)
            if fragment:
                if kind == "response.output_text.delta":
                    return StreamDelta("text", sequence, text=fragment)
                if _reasoning_summary_requested(request):
                    return StreamDelta("reasoning", sequence, text=fragment, reasoning_kind="summary")
        elif kind in ("response.completed", "response.incomplete"):
            response = getattr(event, "response", None)
            if response is None:
                raise self._malformed_event(event)
            return self._read_result(response, request, structured)
        elif kind in ("response.failed", "error"):
            payload = getattr(getattr(event, "response", None), "error", None) if kind == "response.failed" else event
            message = getattr(payload, "message", None)
            code, param = getattr(payload, "code", None), getattr(payload, "param", None)
            if not isinstance(message, str) or any(value is not None and not isinstance(value, str)
                                                   for value in (code, param)):
                raise self._malformed_event(event)
            raise APIError(message, stream.response.request, body={"message": message, "code": code, "param": param})
        return None

    def stream_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> Iterator[StreamDelta]:
        self._check_open()
        if len(prompts) != 1:
            raise ConfigurationError("OpenAI streaming requires exactly one prompt")
        _validate_attachments(attachments, len(prompts))
        _reject_unsupported_kinds(attachments, supported=_SUPPORTED_KINDS, backend_label="openai")
        structured = json_mode or output_schema is not None or self._schema is not None
        request = self._build_request(
            prompts[0], temperature, top_p, max_new_tokens, json_mode, thinking, thinking_config,
            output_schema, attachments[0] if attachments is not None else [],
        )
        for attempt in range(self.retries + 1):
            sequence = 0
            result = None
            try:
                try:
                    stream = self.client.responses.create(**request, stream=True)
                    try:
                        for event in stream:
                            try:
                                decoded = self._stream_event(event, stream, request, structured, sequence)
                            except OutputTruncatedError as exc:
                                if exc.usage is not None:
                                    sequence += 1
                                    yield StreamDelta("usage", sequence - 1, usage=exc.usage)
                                raise
                            if isinstance(decoded, GenerationResult):
                                result = decoded
                                break
                            if decoded is not None:
                                sequence += 1
                                yield decoded
                        if result is None:
                            raise self._malformed_event(None)
                    finally:
                        stream.close()
                except ModelWrappersError:
                    raise
                except Exception as exc:
                    mapped = _map_sdk_exception(exc)
                    mapped.__cause__ = exc
                    scrub_exception_chain(mapped, self._client_options["api_key"])
                    raise mapped from exc
            except (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError):
                raise
            except BackendError:
                if sequence or attempt == self.retries:
                    raise
                time.sleep(random.uniform(0, self.backoff * 2**attempt))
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
            raise ConfigurationError("OpenAI streaming requires exactly one prompt")
        _validate_attachments(attachments, len(prompts))
        _reject_unsupported_kinds(attachments, supported=_SUPPORTED_KINDS, backend_label="openai")
        structured = json_mode or output_schema is not None or self._schema is not None
        request = self._build_request(
            prompts[0], temperature, top_p, max_new_tokens, json_mode, thinking, thinking_config,
            output_schema, attachments[0] if attachments is not None else [],
        )
        client, semaphore = self._async_resources()
        for attempt in range(self.retries + 1):
            sequence = 0
            result = None
            try:
                try:
                    async with semaphore:
                        stream = await client.responses.create(**request, stream=True)
                        try:
                            async for event in stream:
                                try:
                                    decoded = self._stream_event(event, stream, request, structured, sequence)
                                except OutputTruncatedError as exc:
                                    if exc.usage is not None:
                                        sequence += 1
                                        yield StreamDelta("usage", sequence - 1, usage=exc.usage)
                                    raise
                                if isinstance(decoded, GenerationResult):
                                    result = decoded
                                    break
                                if decoded is not None:
                                    sequence += 1
                                    yield decoded
                            if result is None:
                                raise self._malformed_event(None)
                        finally:
                            await stream.close()
                except ModelWrappersError:
                    raise
                except Exception as exc:
                    mapped = _map_sdk_exception(exc, async_path=True)
                    mapped.__cause__ = exc
                    scrub_exception_chain(mapped, self._client_options["api_key"])
                    raise mapped from exc
            except (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError):
                raise
            except BackendError:
                if sequence or attempt == self.retries:
                    raise
                await asyncio.sleep(random.uniform(0, self.backoff * 2**attempt))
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
        _reject_unsupported_kinds(attachments, supported=_SUPPORTED_KINDS, backend_label="openai")
        structured = json_mode or output_schema is not None or self._schema is not None
        results = []
        for index, prompt in enumerate(prompts):
            request = self._build_request(
                prompt, temperature, top_p, max_new_tokens, json_mode, thinking, thinking_config,
                output_schema, attachments[index] if attachments is not None else [],
            )
            for attempt in range(self.retries + 1):
                try:
                    try:
                        result = self._read_result(self.client.responses.create(**request), request, structured)
                    except ModelWrappersError:
                        raise
                    except Exception as exc:
                        mapped = _map_sdk_exception(exc)
                        mapped.__cause__ = exc
                        scrub_exception_chain(mapped, self._client_options["api_key"])
                        raise mapped from exc
                except (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError):
                    raise
                except BackendError:
                    if attempt == self.retries:
                        raise
                    time.sleep(random.uniform(0, self.backoff * 2**attempt))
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
        _reject_unsupported_kinds(attachments, supported=_SUPPORTED_KINDS, backend_label="openai")
        structured = json_mode or output_schema is not None or self._schema is not None
        client, semaphore = self._async_resources()

        async def generate(index: int) -> GenerationResult:
            request = self._build_request(
                prompts[index], temperature, top_p, max_new_tokens, json_mode, thinking, thinking_config,
                output_schema, attachments[index] if attachments is not None else [],
            )
            for attempt in range(self.retries + 1):
                try:
                    try:
                        async with semaphore:
                            response = await client.responses.create(**request)
                        return self._read_result(response, request, structured)
                    except ModelWrappersError:
                        raise
                    except Exception as exc:
                        mapped = _map_sdk_exception(exc, async_path=True)
                        mapped.__cause__ = exc
                        scrub_exception_chain(mapped, self._client_options["api_key"])
                        raise mapped from exc
                except (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError):
                    raise
                except BackendError:
                    if attempt == self.retries:
                        raise
                    await asyncio.sleep(random.uniform(0, self.backoff * 2**attempt))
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
