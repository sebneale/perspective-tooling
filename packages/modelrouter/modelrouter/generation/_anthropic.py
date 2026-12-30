"""Anthropic Messages generation with explicit credentials and bounded retries."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import random
import re
import time
from collections.abc import AsyncIterator, Iterator, Mapping
from types import SimpleNamespace
from typing import Any, ClassVar

from modelrouter.exceptions import BackendError, ConfigurationError, MalformedResponse
from modelrouter.utils._async import bounded_map
from modelrouter.utils._secrets import (
    attach_log_filters,
    module_logger,
    redact_secret,
    register_secret,
    scrub_exception_chain,
    validate_api_key,
)
from modelrouter.utils._transport import build_http_client, close_http_client, map_sdk_error
from modelrouter.utils.media import Attachment, as_data_url

from .base import (
    BackendCapabilities,
    DetailedLLMBackend,
    FinishReason,
    GenerationResult,
    StopSeq,
    ThinkingConfig,
    Usage,
    _reject_unsupported_kinds,
    _validate_attachments,
    resolve_thinking_config,
    unsupported_thinking_fields,
)
from .streaming import StreamDelta

__all__ = ("AnthropicBackend",)
logger: logging.Logger = module_logger(__name__)
_MAX_RETRY_AFTER = 60.0
# Names up to Claude 3 have the version before the family: claude-3-7-sonnet-20250219, claude-2.1.
_VERSION = re.compile(r"claude-(?:(?:fable|mythos|opus|sonnet|haiku|instant)-)?(\d+)(?:[-.](\d{1,2})(?!\d))?")
_ADAPTIVE_FROM = (4, 6)  # Older models return a 400 for adaptive thinking.
_ADAPTIVE_ONLY_FROM = (4, 7)  # These return a 400 for a thinking budget.

Anthropic: Any
AsyncAnthropic: Any
APIConnectionError: Any
try:
    from anthropic import Anthropic, APIConnectionError, AsyncAnthropic
except ImportError:
    Anthropic = AsyncAnthropic = APIConnectionError = None
    HAS_ANTHROPIC = False
else:
    HAS_ANTHROPIC = True


def _model_version(model: str) -> tuple[int, int] | None:
    match = _VERSION.search(model)
    return None if match is None else (int(match[1]), int(match[2] or 0))


def thinking_options(model: str, config: ThinkingConfig, max_tokens: int) -> dict[str, Any]:
    """Return the request fields for thinking, or refuse what the model does not accept."""
    version = _model_version(model)
    budget = config.budget_tokens
    # A name without a version, such as claude-mythos-preview, follows what the caller asks for.
    adaptive = version >= _ADAPTIVE_FROM if version else config.effort is not None or budget == "auto"
    if adaptive and budget in (None, "auto"):
        if config.effort == "minimal":
            raise ConfigurationError("Anthropic does not support effort minimal")
        thinking = {"type": "adaptive"}
        if config.include_reasoning:
            thinking["display"] = "summarized"  # Models from 4.7 omit the text by default.
        options: dict[str, Any] = {"thinking": thinking}
        if config.effort is not None:
            options["output_config"] = {"effort": config.effort}
        return options
    if version is not None and version >= _ADAPTIVE_ONLY_FROM:
        raise ConfigurationError(f"{model} does not accept budget_tokens. Set effort instead")
    if config.effort is not None:
        raise ConfigurationError("Anthropic thinking takes effort (from Claude 4.6) or budget_tokens, not both")
    if isinstance(budget, bool) or not isinstance(budget, int) or not 1024 <= budget < max_tokens:
        raise ConfigurationError("budget_tokens must be an integer >= 1024 and < max_tokens")
    return {"thinking": {"type": "enabled", "budget_tokens": budget}}


class AnthropicBackend(DetailedLLMBackend):
    _lifecycle_drains_deferred: ClassVar[bool] = True
    supports_images = True
    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        supports_images=True, supports_thinking=True, supports_streaming=True,
    )

    def __init__(
        self, *, api_key: str, model: str, base_url: str | None = None,
        timeout_seconds: float | None = 120.0, request_retries: int | None = 1,
        request_retry_backoff: float | None = 0.5, max_concurrency: int = 4,
        proxies: Mapping[str, str] | str | None = None, ca_file: str | os.PathLike[str] | None = None,
        system_prompt: str | None = None, verbose: bool = True, **unknown_kwargs: Any,
    ) -> None:
        self._sync_clients: list[Any] = []
        self._async_clients: list[tuple[Any, asyncio.AbstractEventLoop | None]] = []
        self._async_loop: asyncio.AbstractEventLoop | None = None
        self._async_closed = False
        if not HAS_ANTHROPIC:
            raise ConfigurationError("Install modelrouter[anthropic] to use Anthropic")
        key = validate_api_key(api_key)
        if key is None:
            raise ConfigurationError("api_key must not be empty")
        register_secret(self, key)
        if os.environ.get("ANTHROPIC_CUSTOM_HEADERS", "").strip():
            raise ConfigurationError("ANTHROPIC_CUSTOM_HEADERS must not be set")
        if unknown_kwargs:
            logger.warning("unrecognised constructor kwargs: %s", sorted(unknown_kwargs))
        if not isinstance(model, str) or not model.strip():
            raise ConfigurationError("model must not be empty")
        model = model.strip()
        base_url = base_url.strip() if base_url is not None else None
        retries = 1 if request_retries is None else int(request_retries)
        backoff = 0.5 if request_retry_backoff is None else float(request_retry_backoff)
        timeout = None if timeout_seconds is None else float(timeout_seconds)
        if retries < 0:
            raise ConfigurationError("request_retries must be non-negative")
        if not math.isfinite(backoff) or backoff < 0:
            raise ConfigurationError("request_retry_backoff must be finite and non-negative")
        if timeout is not None and (not math.isfinite(timeout) or timeout <= 0):
            raise ConfigurationError("timeout_seconds must be finite and positive")
        concurrency = int(max_concurrency)
        if concurrency < 1:
            raise ConfigurationError("max_concurrency must be positive")
        self.model, self.timeout = model, timeout
        self.system_prompt = system_prompt
        self.retries, self.backoff = retries, backoff
        self._max_concurrency = min(concurrency, 4)
        self._semaphore: asyncio.Semaphore | None = None
        self._transport_options: dict[str, Any] = {"timeout": timeout, "proxies": proxies, "ca_file": ca_file}
        self._client_options: dict[str, Any] = {
            "api_key": key, "base_url": base_url or "https://api.anthropic.com",
            "max_retries": 0, "timeout": timeout,
        }
        try:
            self.client = self._new_client(async_=False)
            self._sync_clients.append(self.client)
            self.async_client = self._new_client(async_=True)
            self._async_clients.append((self.async_client, None))
        except ConfigurationError:
            self.close()
            raise
        except Exception as exc:
            self.close()
            mapped = ConfigurationError(f"Failed to initialise Anthropic client: {type(exc).__name__}")
            mapped.__cause__ = exc
            scrub_exception_chain(mapped, key)
            raise mapped from exc
        if verbose:
            logger.info("Anthropic backend ready for %s", model)

    def _new_client(self, *, async_: bool) -> Any:
        if os.environ.get("ANTHROPIC_CUSTOM_HEADERS", "").strip():
            raise ConfigurationError("ANTHROPIC_CUSTOM_HEADERS must not be set")
        transport = build_http_client(async_=async_, **self._transport_options)
        factory = AsyncAnthropic if async_ else Anthropic
        try:
            client = factory(**self._client_options, http_client=transport)
        except Exception:
            close_http_client(transport, async_=async_)
            raise
        attach_log_filters()
        return client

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
                mapped = ConfigurationError(f"Failed to initialise Anthropic client: {type(exc).__name__}")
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

    def _requests(
        self, prompts: list[str], temperature: float | None, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, thinking: bool | None,
        thinking_config: ThinkingConfig | None, output_schema: dict[str, Any] | None,
        attachments: list[list[Attachment]] | None,
    ) -> tuple[list[dict[str, Any]], bool]:
        self._check_open()
        for name, value, default in (("temperature", temperature, 0.7), ("top_p", top_p, 0.95), ("top_k", top_k, 40)):
            if value is not None and value != default:
                raise ConfigurationError(f"Anthropic does not support {name}")
        if json_mode:
            raise ConfigurationError("Anthropic does not support json_mode")
        if output_schema is not None:
            raise ConfigurationError("Anthropic does not support output_schema")
        config, _ = resolve_thinking_config(thinking_config, thinking)
        options: dict[str, Any] = {"model": self.model, "max_tokens": max_new_tokens}
        if self.system_prompt:
            options["system"] = self.system_prompt
        disclose = bool(config and config.include_reasoning)
        if config is not None:
            unsupported = unsupported_thinking_fields(
                config, allowed=frozenset({"enabled", "effort", "budget_tokens", "include_reasoning"}),
            )
            if unsupported:
                raise ConfigurationError(f"Unsupported thinking fields: {', '.join(unsupported)}")
            disabled = config.enabled is False or config.budget_tokens == 0 or config.effort == "none"
            if config.requested and not disabled:
                options.update(thinking_options(self.model, config, max_new_tokens))
        if stop:
            options["stop_sequences"] = list(stop)
        _validate_attachments(attachments, len(prompts))
        _reject_unsupported_kinds(attachments, supported=frozenset({"image"}), backend_label="anthropic")
        requests = []
        for index, prompt in enumerate(prompts):
            content: list[dict[str, Any]] = []
            for item in attachments[index] if attachments is not None else []:
                prefix, data = as_data_url(item).split(",", 1)
                media_type = prefix[5:].split(";", 1)[0]
                if media_type not in {"image/jpeg", "image/png", "image/gif", "image/webp"}:
                    raise ConfigurationError("Unsupported Anthropic image media_type")
                content.append({"type": "image", "source": {
                    "type": "base64", "media_type": media_type, "data": data,
                }})
            content.append({"type": "text", "text": prompt})
            requests.append({**options, "messages": [{"role": "user", "content": content}]})
        return requests, disclose

    def _result(self, response: Any, *, disclose: bool) -> GenerationResult:
        text = "".join(block.text for block in response.content if block.type == "text")
        thoughts = [
            block.thinking for block in response.content if block.type == "thinking" and block.thinking != ""
        ] if disclose else []
        reasoning = "\n\n".join(thoughts) if thoughts else None
        reported_usage = getattr(response, "usage", None)
        counts = (getattr(reported_usage, "input_tokens", None), getattr(reported_usage, "output_tokens", None))
        input_tokens, output_tokens = counts
        usage: Usage | None
        if reported_usage is None:
            usage = None
        elif (isinstance(input_tokens, int) and not isinstance(input_tokens, bool)
                and isinstance(output_tokens, int) and not isinstance(output_tokens, bool)):
            usage = Usage(input_tokens, output_tokens, input_tokens + output_tokens)
        else:
            usage = Usage()
        finish: FinishReason = "unknown"
        if response.stop_reason == "max_tokens":
            finish = "length"
        elif response.stop_reason in ("end_turn", "stop_sequence"):
            finish = "stop"
        elif response.stop_reason == "refusal":
            if not text:
                raise BackendError("Anthropic refused the request")
            finish = "refusal"
        return GenerationResult(
            text=text, finish_reason=finish, reasoning=reasoning,
            reasoning_kind="trace" if reasoning is not None else None, usage=usage,
        )

    def retrieve_model(self) -> str:
        """Retrieve the configured model once, without retrying identity probes."""
        self._check_open()
        try:
            response = self.client.models.retrieve(self.model)
        except Exception as exc:
            raise map_sdk_error(exc, api_key=self._client_options["api_key"]) from exc
        return str(response.id)

    async def aretrieve_model(self) -> str:
        """Retrieve once through the generation client's per-loop resources."""
        client, semaphore = self._async_resources()
        try:
            async with semaphore:
                response = await client.models.retrieve(self.model)
        except Exception as exc:
            raise map_sdk_error(exc, api_key=self._client_options["api_key"]) from exc
        return str(response.id)

    def _delay(self, exc: Exception, attempt: int) -> float | None:
        status = getattr(exc, "status_code", None)
        if attempt >= self.retries or not isinstance(status, int) or not (status == 429 or 500 <= status <= 599):
            return None
        delay = random.uniform(0, self.backoff * 2**attempt)
        if status == 429:
            headers = getattr(getattr(exc, "response", None), "headers", {})
            try:
                retry_after = float(headers.get("retry-after", "0"))
            except (TypeError, ValueError):
                retry_after = 0.0
            if not math.isnan(retry_after):
                delay = max(delay, min(_MAX_RETRY_AFTER, max(0.0, retry_after)))
        return delay

    def stream_generate_detailed(
        self, prompts: list[str], temperature: float | None, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> Iterator[StreamDelta]:
        if len(prompts) != 1:
            raise ConfigurationError("Anthropic streaming takes exactly one prompt")
        requests, disclose = self._requests(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            thinking, thinking_config, output_schema, attachments,
        )
        for attempt in range(self.retries + 1):
            state = _StreamState()
            terminal: StreamDelta | None = None
            yielded = False
            stream = None
            try:
                try:
                    stream = self.client.messages.create(**requests[0], stream=True)
                    for event in stream:
                        for delta in state.consume(event, self, disclose):
                            if delta.kind == "finish":
                                terminal = delta
                                break
                            yielded = True
                            yield delta
                        if state.finished:
                            break
                    if not state.finished:
                        raise BackendError("Anthropic stream ended before message_stop")
                finally:
                    if stream is not None:
                        stream.close()
            except (BackendError, ConfigurationError):
                raise
            except json.JSONDecodeError as exc:
                error = MalformedResponse(
                    "Anthropic stream returned a malformed event",
                    raw_text=redact_secret(exc.doc, self._client_options["api_key"])[:1000],
                )
                error.__cause__ = exc
                scrub_exception_chain(error, self._client_options["api_key"])
                raise error from exc
            except Exception as exc:
                failure = _stream_read_cause(exc) if stream is not None else exc
                delay = None if yielded else self._delay(failure, attempt)
                if delay is None:
                    raise map_sdk_error(failure, api_key=self._client_options["api_key"]) from failure
                time.sleep(delay)
            else:
                assert terminal is not None
                yield terminal
                return

    async def astream_generate_detailed(
        self, prompts: list[str], temperature: float | None, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> AsyncIterator[StreamDelta]:
        if len(prompts) != 1:
            raise ConfigurationError("Anthropic streaming takes exactly one prompt")
        requests, disclose = self._requests(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            thinking, thinking_config, output_schema, attachments,
        )
        client, semaphore = self._async_resources()
        for attempt in range(self.retries + 1):
            state = _StreamState()
            terminal: StreamDelta | None = None
            yielded = False
            stream = None
            try:
                async with semaphore:
                    try:
                        stream = await client.messages.create(**requests[0], stream=True)
                        async for event in stream:
                            for delta in state.consume(event, self, disclose):
                                if delta.kind == "finish":
                                    terminal = delta
                                    break
                                yielded = True
                                yield delta
                            if state.finished:
                                break
                        if not state.finished:
                            raise BackendError("Anthropic stream ended before message_stop")
                    finally:
                        if stream is not None:
                            await stream.close()
            except (BackendError, ConfigurationError):
                raise
            except json.JSONDecodeError as exc:
                error = MalformedResponse(
                    "Anthropic stream returned a malformed event",
                    raw_text=redact_secret(exc.doc, self._client_options["api_key"])[:1000],
                )
                error.__cause__ = exc
                scrub_exception_chain(error, self._client_options["api_key"])
                raise error from exc
            except Exception as exc:
                failure = _stream_read_cause(exc) if stream is not None else exc
                delay = None if yielded else self._delay(failure, attempt)
                if delay is None:
                    raise map_sdk_error(failure, api_key=self._client_options["api_key"]) from failure
                await asyncio.sleep(delay)
            else:
                assert terminal is not None
                yield terminal
                return

    def batch_generate_detailed(
        self, prompts: list[str], temperature: float | None, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResult]:
        requests, disclose = self._requests(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            thinking, thinking_config, output_schema, attachments,
        )
        results = []
        for request in requests:
            for attempt in range(self.retries + 1):
                try:
                    response = self.client.messages.create(**request)
                except Exception as exc:
                    delay = self._delay(exc, attempt)
                    if delay is None:
                        raise map_sdk_error(exc, api_key=self._client_options["api_key"]) from exc
                    time.sleep(delay)
                else:
                    results.append(self._result(response, disclose=disclose))
                    break
        return results

    async def abatch_generate_detailed(
        self, prompts: list[str], temperature: float | None, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResult]:
        requests, disclose = self._requests(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            thinking, thinking_config, output_schema, attachments,
        )
        client, semaphore = self._async_resources()

        async def generate(request: dict[str, Any]) -> GenerationResult:
            for attempt in range(self.retries + 1):
                try:
                    async with semaphore:
                        response = await client.messages.create(**request)
                except Exception as exc:
                    delay = self._delay(exc, attempt)
                    if delay is None:
                        raise map_sdk_error(exc, api_key=self._client_options["api_key"]) from exc
                    await asyncio.sleep(delay)
                else:
                    return self._result(response, disclose=disclose)
            raise AssertionError("Retry loop exhausted")

        return await bounded_map(requests, generate, max_workers=self._max_concurrency)

    def batch_generate(
        self, prompts: list[str], temperature: float | None, top_p: float | None, top_k: int | None,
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
        self, prompts: list[str], temperature: float | None, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[str]:
        self._check_open()
        return [result.text for result in await self.abatch_generate_detailed(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            keep_alive, thinking, thinking_config, output_schema, attachments,
        )]

    def generate(
        self, prompt: str, temperature: float | None, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[Attachment] | None = None,
    ) -> str:
        return (self.batch_generate(
            [prompt], temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            keep_alive, thinking, thinking_config, output_schema,
            [attachments] if attachments is not None else None,
        ))[0]

    async def agenerate(
        self, prompt: str, temperature: float | None, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[Attachment] | None = None,
    ) -> str:
        return (await self.abatch_generate(
            [prompt], temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            keep_alive, thinking, thinking_config, output_schema,
            [attachments] if attachments is not None else None,
        ))[0]


def _stream_read_cause(exc: Exception) -> Exception:
    """Return the failure that reading a streamed body raised, before the SDK wrapped it.

    From anthropic 2.17.0 the SDK re-raises any failure to read a streamed body as
    `APIConnectionError` (or its subclass `APITimeoutError`), chained from the original.
    Earlier versions let the original through. Retry and error mapping use the original,
    so a mid-stream failure is handled the same way under either version. Call this only
    for failures raised after the request returned its stream.
    """
    cause = exc.__cause__
    if APIConnectionError is not None and isinstance(exc, APIConnectionError) and isinstance(cause, Exception):
        return cause
    return exc


def _malformed_event(event: Any, api_key: str) -> MalformedResponse:
    try:
        to_json = getattr(event, "to_json", None)
        text = to_json(warnings=False) if callable(to_json) else json.dumps(event, sort_keys=True)
    except Exception:
        try:
            text = repr(event)
        except Exception:
            text = "<unrenderable event>"
    error = MalformedResponse(
        "Anthropic stream returned a malformed event", raw_text=redact_secret(text, api_key)[:1000],
    )
    scrub_exception_chain(error, api_key)
    return error


class _StreamState:
    """One attempt's raw event accumulation, shared by both streaming paths."""

    def __init__(self) -> None:
        self.blocks: dict[int, SimpleNamespace] = {}
        self.input_tokens: int | None = None
        self.output_tokens: int | None = None
        self.reported_usage = False
        self.stop_reason: str | None = None
        self.sequence = 0
        self.finished = False

    def consume(self, event: Any, backend: AnthropicBackend, disclose: bool) -> Iterator[StreamDelta]:
        kind = getattr(event, "type", None)
        if not isinstance(kind, str):
            raise _malformed_event(event, backend._client_options["api_key"])
        if kind in ("message_start", "message_delta"):
            message = getattr(event, "message", None)
            delta = getattr(event, "delta", None)
            if (kind == "message_start" and message is None) or (kind == "message_delta" and delta is None):
                raise _malformed_event(event, backend._client_options["api_key"])
            source = message if kind == "message_start" else event
            usage = getattr(source, "usage", None)
            self.reported_usage |= usage is not None
            field = "input_tokens" if kind == "message_start" else "output_tokens"
            count = getattr(usage, field, None)
            count = count if isinstance(count, int) and not isinstance(count, bool) else None
            if kind == "message_start":
                self.input_tokens = count
            else:
                self.output_tokens = count
                self.stop_reason = getattr(delta, "stop_reason", None)
        elif kind in ("content_block_start", "content_block_delta"):
            index = getattr(event, "index", None)
            payload = getattr(event, "content_block" if kind == "content_block_start" else "delta", None)
            payload_type = getattr(payload, "type", None)
            if not isinstance(index, int) or isinstance(index, bool) or not isinstance(payload_type, str):
                raise _malformed_event(event, backend._client_options["api_key"])
            if kind == "content_block_start":
                if payload_type not in ("text", "thinking"):
                    return
                block = SimpleNamespace(type=payload_type, text="", thinking="")
                self.blocks[index] = block
                piece = getattr(payload, payload_type, None)
            else:
                existing = self.blocks.get(index)
                if existing is None or payload_type != existing.type + "_delta":
                    return
                block = existing
                piece = getattr(payload, block.type, None)
            if not isinstance(piece, str):
                raise _malformed_event(event, backend._client_options["api_key"])
            if not piece:
                return
            setattr(block, block.type, getattr(block, block.type) + piece)
            if block.type == "text":
                yield StreamDelta("text", self.sequence, text=piece)
                self.sequence += 1
            elif disclose:
                yield StreamDelta("reasoning", self.sequence, text=piece, reasoning_kind="trace")
                self.sequence += 1
        elif kind == "message_stop":
            response = SimpleNamespace(
                content=[self.blocks[index] for index in sorted(self.blocks)],
                stop_reason=self.stop_reason,
                usage=SimpleNamespace(input_tokens=self.input_tokens, output_tokens=self.output_tokens)
                if self.reported_usage else None,
            )
            result = backend._result(response, disclose=disclose)
            self.finished = True
            if result.usage is not None:
                yield StreamDelta("usage", self.sequence, usage=result.usage)
                self.sequence += 1
            yield StreamDelta("finish", self.sequence, result=result)
            self.sequence += 1
