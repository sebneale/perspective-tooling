"""vLLM generation over strict OpenAI-compatible HTTP envelopes."""

from __future__ import annotations

import asyncio
import logging
import os
import random
import time
import uuid
from collections.abc import AsyncIterator, Iterator, Mapping
from typing import Any, ClassVar, Literal

from modelrouter.exceptions import (
    AuthenticationError as AuthenticationError,
)
from modelrouter.exceptions import (
    BackendError,
    BackendNotAvailable,
    ConfigurationError,
    MalformedResponse,
    ModelWrappersError,
    OutputTruncatedError,
    _NonRetriableBackendError,
)
from modelrouter.exceptions import (
    BackendTimeout as BackendTimeout,
)
from modelrouter.exceptions import (
    RequestRejected as RequestRejected,
)
from modelrouter.utils._async import bounded_map
from modelrouter.utils._secrets import (
    attach_log_filters,
    module_logger,
    redact_secret,
    register_secret,
    validate_api_key,
)
from modelrouter.utils._secrets import scrub_exception_chain as scrub_exception_chain
from modelrouter.utils._transport import build_http_client, build_ssl_context, loads_strict_json, map_sdk_error
from modelrouter.utils.chat import ChatTemplate, ChatTemplateName
from modelrouter.utils.media import Attachment, as_data_url

from ._templating import (
    TemplateSpec,
    is_gemma4_model,
    raise_if_auto_unresolved,
    render_for_backend,
    resolve_template,
    thinking_template_for_model,
    warn_if_auto_unresolved,
)
from .base import (
    BackendCapabilities,
    FinishReason,
    GenerationResponse,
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
from .base import RawLLMBackend as RawLLMBackend
from .streaming import StreamDelta

__all__ = ("VLLMBackend",)

logger: logging.Logger = module_logger(__name__)
_SUPPORTED_KINDS: frozenset[str] = frozenset({"image", "video"})
_FACADE_DEFAULT_TOP_K = 40

OpenAI: Any
AsyncOpenAI: Any
APIConnectionError: Any
APIStatusError: Any
APITimeoutError: Any
try:
    from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI, OpenAI

    HAS_OPENAI = True
except ImportError:
    OpenAI = AsyncOpenAI = APIConnectionError = APIStatusError = APITimeoutError = None
    HAS_OPENAI = False

httpx2: Any
try:
    import httpx2
except ImportError:
    httpx2 = None


def _is_instance(exc: BaseException, klass: Any) -> bool:
    return isinstance(klass, type) and isinstance(exc, klass)


def _iter_exception_chain(exc: BaseException) -> Iterator[BaseException]:
    stack = [exc]
    visited: set[int] = set()
    while stack:
        item = stack.pop()
        if id(item) in visited:
            continue
        visited.add(id(item))
        yield item
        if item.__context__ is not None:
            stack.append(item.__context__)
        if item.__cause__ is not None:
            stack.append(item.__cause__)


def _retriable_response_read_failure(exc: BaseException) -> str | None:
    for item in _iter_exception_chain(exc):
        cls = type(item)
        if httpx2 is not None and isinstance(item, (httpx2.ReadError, httpx2.RemoteProtocolError)):
            return cls.__name__
        if cls.__module__.split(".")[0] in ("httpcore", "httpcore2") and cls.__name__ in (
            "ReadError", "RemoteProtocolError",
        ):
            return cls.__name__
    return None


def _map_sdk_exception(
    exc: BaseException, *, api_key: str | None = None, async_path: bool = False,
) -> ModelWrappersError:
    return map_sdk_error(exc, api_key=api_key)


def _normalise_base_url(base_url: str) -> str:
    value = base_url.strip().rstrip("/")
    return value if value.endswith("/v1") else value + "/v1"


def _map_finish_reason(finish_reason: Any) -> FinishReason:
    if finish_reason == "stop":
        return "stop"
    if finish_reason == "length":
        return "length"
    return "unknown"


def _result_or_raise_truncated(
    text: str, finish_reason: Any, *, structured: bool, max_new_tokens: int | None,
    reasoning: str | None = None, usage: Usage | None = None,
) -> GenerationResult:
    if structured and finish_reason == "length":
        raise OutputTruncatedError(
            f"vLLM reached max_new_tokens ({max_new_tokens}); partial output ({len(text)} chars). "
            "Raise max_new_tokens or shorten the schema.",
            partial_text=text, max_new_tokens=max_new_tokens, backend="vllm",
            partial_reasoning=reasoning, reasoning_kind="trace" if reasoning is not None else None,
            usage=usage,
        )
    return GenerationResult(
        text=text, finish_reason=_map_finish_reason(finish_reason),
        reasoning=reasoning, reasoning_kind="trace" if reasoning is not None else None,
    )


def _field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, Mapping) else getattr(value, name, None)


def _first_choice(response: Any) -> Any:
    choices = _field(response, "choices")
    if not isinstance(choices, list) or not choices:
        raise MalformedResponse("vLLM returned no choices")
    choice = choices[0]
    reason = _field(choice, "finish_reason")
    if reason is not None and not isinstance(reason, str):
        raise MalformedResponse("vLLM returned invalid finish_reason")
    return choice


def _extract_text_or_raise(
    response: Any, *, structured: bool = False, max_new_tokens: int | None = None,
    usage: Usage | None = None,
) -> GenerationResult:
    choice = _first_choice(response)
    text = _field(choice, "text")
    if not isinstance(text, str):
        raise MalformedResponse("vLLM completion text must be a string")
    return _result_or_raise_truncated(
        text.strip(), _field(choice, "finish_reason"), structured=structured, max_new_tokens=max_new_tokens,
        usage=usage,
    )


def _extract_chat_text_or_raise(
    response: Any, *, structured: bool = False, max_new_tokens: int | None = None,
    include_reasoning: bool | None = None, usage: Usage | None = None,
) -> GenerationResult:
    choice = _first_choice(response)
    message = _field(choice, "message")
    if not isinstance(message, Mapping) and not hasattr(message, "__dict__"):
        raise MalformedResponse("vLLM chat message must be an object")
    content = _field(message, "content")
    if content is None:
        content = ""
    if not isinstance(content, str):
        raise MalformedResponse("vLLM chat content must be a string")
    reasoning = None
    if include_reasoning is not False:
        trace = _field(message, "reasoning")
        if trace is None:
            trace = _field(message, "reasoning_content")
        if isinstance(trace, str):
            reasoning = trace.strip() or None
    return _result_or_raise_truncated(
        content.strip(), _field(choice, "finish_reason"), structured=structured,
        max_new_tokens=max_new_tokens, reasoning=reasoning, usage=usage,
    )


def _include_reasoning_from_request(request: dict[str, Any]) -> bool | None:
    extra = request.get("extra_body")
    value = extra.get("include_reasoning") if isinstance(extra, dict) else None
    return value if isinstance(value, bool) else None


class _SSEDecoder:
    """Per-attempt framing, validation and cumulative terminal state."""

    def __init__(self, request: dict[str, Any], key: str | None) -> None:
        self.request, self.key = request, key
        self.pending: list[str] = []
        self.text: list[str] = []
        self.reasoning: list[str] = []
        self.finish_reason: str | None = None
        self.usage_chunk: Mapping[str, Any] = {}
        self.usage: Usage | None = None
        self.sequence = 0
        self.done = False

    def malformed(self, payload: str) -> MalformedResponse:
        return MalformedResponse(
            "vLLM returned a malformed SSE stream", raw_text=redact_secret(payload, self.key)[:1000],
        )

    def feed(self, line: str) -> list[StreamDelta]:
        if line:
            field, colon, value = line.partition(":")
            if field == "data":
                self.pending.append(value[1:] if colon and value.startswith(" ") else value)
            return []
        payload = "\n".join(self.pending)
        self.pending.clear()
        if not payload:
            return []
        if payload == "[DONE]":
            self.done = True
            return []
        try:
            chunk = loads_strict_json(payload)
        except ValueError:
            raise self.malformed(payload) from None
        if not isinstance(chunk, Mapping) or not isinstance(chunk.get("choices"), list):
            raise self.malformed(payload)
        choices = chunk["choices"]
        if not choices:
            self.usage_chunk = chunk
            return []
        choice = choices[0]
        if not isinstance(choice, Mapping):
            raise self.malformed(payload)
        reason = choice.get("finish_reason")
        if reason is not None:
            if not isinstance(reason, str):
                raise self.malformed(payload)
            self.finish_reason = reason
        trace = None
        if "messages" in self.request:
            delta = choice.get("delta")
            if delta is None and reason is not None:
                delta = {}
            if not isinstance(delta, Mapping):
                raise self.malformed(payload)
            content = delta.get("content")
            for name in ("reasoning", "reasoning_content"):
                if delta.get(name) is not None and not isinstance(delta[name], str):
                    raise self.malformed(payload)
            trace = delta.get("reasoning")
            if trace is None:
                trace = delta.get("reasoning_content")
            if _include_reasoning_from_request(self.request) is not True:
                trace = None
        else:
            content = choice.get("text")
        if content is not None and not isinstance(content, str):
            raise self.malformed(payload)
        deltas = []
        if trace:
            self.reasoning.append(trace)
            deltas.append(StreamDelta("reasoning", self.sequence, text=trace, reasoning_kind="trace"))
            self.sequence += 1
        if content:
            self.text.append(content)
            deltas.append(StreamDelta("text", self.sequence, text=content))
            self.sequence += 1
        return deltas

    def terminal(self) -> GenerationResult:
        if not self.done:
            raise self.malformed("\n".join(self.pending))
        if "usage" in self.usage_chunk:
            value = self.usage_chunk["usage"]
            names = ("prompt_tokens", "completion_tokens", "total_tokens")
            if isinstance(value, Mapping) and all(
                value.get(name) is None or (isinstance(value[name], int) and not isinstance(value[name], bool))
                for name in names
            ):
                self.usage = Usage(*(value.get(name) for name in names))
            else:
                if isinstance(value, Mapping):
                    self.usage = Usage()
                logger.warning("vLLM returned malformed usage")
        extracted = _result_or_raise_truncated(
            "".join(self.text).strip(), self.finish_reason,
            structured="response_format" in self.request or "response_format" in self.request.get("extra_body", {}),
            max_new_tokens=self.request["max_tokens"], reasoning="".join(self.reasoning).strip() or None,
            usage=self.usage,
        )
        return GenerationResult(
            extracted.text, extracted.finish_reason, extracted.reasoning, extracted.reasoning_kind, self.usage,
        )


class VLLMBackend(LLMBackend):
    """Build requests once, decode raw bodies, and retry only transient failures."""

    _lifecycle_drains_deferred: ClassVar[bool] = True

    supports_images = True
    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        supports_images=True, supports_video=True, supports_thinking=True,
        supports_json_mode=True, supports_json_schema=True, supports_streaming=True,
    )

    def __init__(
        self, *, base_url: str, model: str, api_key: str | None = None,
        timeout_seconds: float | None = 120.0, request_retries: int | None = 1,
        request_retry_backoff: float | None = 0.5, system_prompt: str | None = None,
        chat_template: TemplateSpec = "auto", frequency_penalty: float | None = None,
        presence_penalty: float | None = None, repeat_penalty: float | None = None,
        min_p: float | None = None, top_k: int | None = None, seed: int | None = None,
        logit_bias: Mapping[int | str, float] | None = None, add_special_tokens: bool = False,
        num_ctx: int | None = None, max_concurrency: int = 16, disable_multimodal_cache: bool = False,
        route: Literal["auto", "chat"] = "auto", proxies: Mapping[str, str] | str | None = None,
        include_reasoning: bool | None = None, verbose: bool = True,
        ca_file: str | os.PathLike[str] | None = None, **unknown_kwargs: Any,
    ) -> None:
        self._sync_clients: list[Any] = []
        self._async_clients: list[tuple[Any, asyncio.AbstractEventLoop | None]] = []
        if not HAS_OPENAI:
            raise ConfigurationError("Install modelrouter[vllm] to use vLLM")
        if ca_file is not None:
            build_ssl_context(ca_file)
        self.ca_file = ca_file
        if unknown_kwargs:
            logger.warning("Unknown vLLM keywords: %s", ", ".join(sorted(unknown_kwargs)))
        url = str(base_url).strip()
        if not url or not url.startswith(("http://", "https://")):
            raise ConfigurationError("base_url must use http:// or https://")
        self.model = str(model).strip()
        if not self.model:
            raise ConfigurationError("model must not be empty")
        if num_ctx is not None:
            raise ConfigurationError("num_ctx is not supported by vLLM")
        self.retries = 1 if request_retries is None else int(request_retries)
        if self.retries < 0:
            raise ConfigurationError("request_retries must be nonnegative")
        self.backoff = 0.5 if request_retry_backoff is None else float(request_retry_backoff)
        if self.backoff < 0:
            raise ConfigurationError("request_retry_backoff must be nonnegative")
        self.timeout = None if timeout_seconds is None else float(timeout_seconds)
        if self.timeout is not None and self.timeout <= 0:
            raise ConfigurationError("timeout_seconds must be positive")
        self.max_concurrency = int(max_concurrency)
        if self.max_concurrency < 1:
            raise ConfigurationError("max_concurrency must be positive")
        if not isinstance(disable_multimodal_cache, bool):
            raise ConfigurationError("disable_multimodal_cache must be a bool")
        self.logit_bias: dict[str, float] | None = None
        if logit_bias is not None:
            if not isinstance(logit_bias, Mapping):
                raise ConfigurationError("logit_bias must be a mapping")
            self.logit_bias = {}
            for token, bias in logit_bias.items():
                try:
                    token_id, number = int(token), float(bias)
                except (TypeError, ValueError) as exc:
                    raise ConfigurationError("Invalid logit_bias entry") from exc
                if token_id < 0 or not -100.0 <= number <= 100.0:
                    raise ConfigurationError("logit_bias entry outside range")
                self.logit_bias[str(token_id)] = number
        if route not in ("auto", "chat"):
            raise ConfigurationError("route must be auto or chat")
        if include_reasoning is not None and not isinstance(include_reasoning, bool):
            raise ConfigurationError("include_reasoning must be a bool")
        if proxies is not None and not isinstance(proxies, (str, Mapping)):
            raise ConfigurationError("proxies must be a string or mapping")
        self._api_key = validate_api_key(api_key)
        if self._api_key is not None:
            register_secret(self, self._api_key)
        self.route, self.proxies, self.include_reasoning = route, proxies, include_reasoning
        self.system_prompt, self.chat_template = system_prompt, chat_template
        self.frequency_penalty = None if frequency_penalty is None else float(frequency_penalty)
        self.presence_penalty = None if presence_penalty is None else float(presence_penalty)
        self.repeat_penalty = None if repeat_penalty is None else float(repeat_penalty)
        self.min_p = None if min_p is None else float(min_p)
        self.top_k = None if top_k is None else int(top_k)
        self.seed = None if seed is None else int(seed)
        self.add_special_tokens = bool(add_special_tokens)
        self.disable_multimodal_cache = disable_multimodal_cache
        self._client_kwargs: dict[str, Any] = {
            "api_key": self._api_key or "EMPTY", "base_url": _normalise_base_url(url), "max_retries": 0,
        }
        if self.timeout is not None:
            self._client_kwargs["timeout"] = self.timeout
        self.client = self._new_client(async_=False)
        if not any(client is self.client for client in self._sync_clients):
            self._sync_clients.append(self.client)
        self.async_client = self._new_client(async_=True)
        if not any(client is self.async_client for client, _ in self._async_clients):
            self._async_clients.append((self.async_client, None))
        self._loop: asyncio.AbstractEventLoop | None = None
        self._semaphore: asyncio.Semaphore | None = None
        self._closed = False
        warn_if_auto_unresolved(chat_template, self.model, "VLLMBackend")
        if self.resolved_chat_template in ("gemma", "mistral") and not self.add_special_tokens:
            logger.warning("BOS-less vLLM prompt: consider add_special_tokens=True")
        if verbose:
            logger.info("vLLM generation client ready")

    def _new_client(self, *, async_: bool) -> Any:
        try:
            if self.ca_file is None:
                http_client = build_http_client(timeout=self.timeout, proxies=self.proxies, async_=async_)
            else:
                http_client = build_http_client(
                    timeout=self.timeout, proxies=self.proxies, async_=async_, ca_file=self.ca_file,
                )
            client = (AsyncOpenAI if async_ else OpenAI)(**self._client_kwargs, http_client=http_client)
            attach_log_filters()
            return client
        except Exception as exc:
            raise ConfigurationError("Could not construct vLLM client") from exc

    @property
    def resolved_chat_template(self) -> ChatTemplateName | ChatTemplate | None:
        return resolve_template(self.chat_template, self.model)

    def _template(self, flag: bool | None) -> TemplateSpec:
        if flag is not None:
            selected = thinking_template_for_model(self.model, enabled=flag)
            if selected is not None and (
                self.chat_template in (None, "auto") or self.resolved_chat_template in (
                    "gemma4", "gemma4-think", "gemma4-think-suppress",
                    "qwen3", "qwen3-think", "qwen3-think-prefill",
                )
            ):
                return selected
        return self.chat_template

    def _validate_thinking(self, config: ThinkingConfig) -> None:
        if self.chat_template not in (None, "auto"):
            raise ConfigurationError("Reasoning requires the server's chat template")
        if unsupported_thinking_fields(
            config, allowed=frozenset({"enabled", "effort", "budget_tokens", "include_reasoning"}),
        ):
            raise ConfigurationError("vLLM does not support reasoning summaries")
        if is_gemma4_model(self.model) and (config.effort is not None or config.budget_tokens is not None):
            raise ConfigurationError("Gemma 4 supports ON/OFF only")
        if config.budget_tokens == "auto":
            raise ConfigurationError("Automatic thinking budget has no equivalent")
        if config.effort not in (None, "none", "low", "medium", "high"):
            raise ConfigurationError("Unsupported thinking effort")

    def resolved_chat_template_for_call(
        self, thinking_config: ThinkingConfig | None, thinking: bool | None,
    ) -> ChatTemplateName | ChatTemplate | None:
        config, legacy = resolve_thinking_config(thinking_config, thinking)
        if config is None or not config.requested:
            return self.resolved_chat_template
        if not legacy and not config.disable_only:
            self._validate_thinking(config)
            return "chatml"
        return resolve_template(self._template(bool(config.enabled)), self.model)

    def _thinking_fields(
        self, config: ThinkingConfig | None, legacy: bool,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        fields: dict[str, Any] = {}
        extra: dict[str, Any] = {}
        typed = config is not None and not legacy
        include = config.include_reasoning if typed and config is not None else self.include_reasoning is True
        flag = None
        if config is not None:
            flag = config.enabled
            if typed and (config.requested or self.route == "chat"):
                self._validate_thinking(config)
                if config.effort is not None:
                    fields["reasoning_effort"] = config.effort
                    if flag is None:
                        flag = config.effort != "none"
                if isinstance(config.budget_tokens, int):
                    extra["thinking_token_budget"] = config.budget_tokens
                    if flag is None:
                        flag = config.budget_tokens != 0
                extra["include_reasoning"] = include
            if legacy and config.requested:
                extra["chat_template_kwargs"] = {"enable_thinking": bool(flag)}
            elif typed and config.requested:
                if flag is None and include:
                    flag = True
                if flag is not None:
                    extra["chat_template_kwargs"] = {"enable_thinking": flag}
        if not typed and include:
            extra["include_reasoning"] = True
        if self.route == "chat":
            if flag is None and include:
                flag = True
            extra["chat_template_kwargs"] = {"enable_thinking": bool(flag)}
            extra["include_reasoning"] = include
        return fields, extra

    def _requests(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, thinking: bool | None,
        thinking_config: ThinkingConfig | None, output_schema: dict[str, Any] | None,
        attachments: list[list[Attachment]] | None,
    ) -> list[dict[str, Any]]:
        config, legacy = resolve_thinking_config(thinking_config, thinking)
        typed_reasoning = config is not None and config.requested and not legacy and not config.disable_only
        if typed_reasoning:
            assert config is not None
            self._validate_thinking(config)
        _validate_attachments(attachments, len(prompts))
        _reject_unsupported_kinds(attachments, supported=_SUPPORTED_KINDS, backend_label="vllm")
        requests = []
        for index, prompt in enumerate(prompts):
            media = attachments[index] if attachments is not None else []
            chat = self.route == "chat" or typed_reasoning or bool(media)
            request: dict[str, Any] = {
                "model": self.model, "max_tokens": max_new_tokens, "temperature": float(temperature),
            }
            if top_p is not None:
                request["top_p"] = float(top_p)
            stops = [value for value in stop if value]
            if stops:
                request["stop"] = stops
            for name in ("frequency_penalty", "presence_penalty", "seed", "logit_bias"):
                value = getattr(self, name)
                if value is not None:
                    request[name] = value
            extra: dict[str, Any] = {}
            effective_k = top_k if top_k is not None and (
                top_k != _FACADE_DEFAULT_TOP_K or self.top_k is None
            ) else self.top_k
            for name, value in (
                ("top_k", effective_k), ("repetition_penalty", self.repeat_penalty), ("min_p", self.min_p),
            ):
                if value is not None:
                    extra[name] = value
            directive = None
            if output_schema is not None:
                directive = {"type": "json_schema", "json_schema": {"name": "schema", "schema": output_schema}}
            elif json_mode:
                directive = {"type": "json_object"}
            if chat:
                fields, thinking_extra = self._thinking_fields(config, legacy)
                request.update(fields)
                extra.update(thinking_extra)
                parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
                for attachment in media:
                    kind = "video_url" if attachment.kind == "video" else "image_url"
                    part: dict[str, Any] = {"type": kind, kind: {"url": as_data_url(attachment)}}
                    if self.disable_multimodal_cache:
                        part["uuid"] = uuid.uuid4().hex
                    parts.append(part)
                messages: list[dict[str, Any]] = []
                if self.system_prompt is not None:
                    messages.append({"role": "system", "content": self.system_prompt})
                messages.append({"role": "user", "content": parts})
                request["messages"] = messages
                if directive is not None:
                    request["response_format"] = directive
            else:
                flag = False if config is not None and config.disable_only else thinking
                template = self._template(flag)
                raise_if_auto_unresolved(template, self.model)
                request["prompt"] = render_for_backend(
                    prompt, chat_template=template, model=self.model, system_prompt=self.system_prompt,
                )
                extra["add_special_tokens"] = self.add_special_tokens
                if directive is not None:
                    extra["response_format"] = directive
            if extra:
                request["extra_body"] = extra
            requests.append(request)
        return requests

    def _decode(self, response: Any, request: dict[str, Any], *, raw: bool) -> GenerationResponse:
        body = response.text
        excerpt = redact_secret(body, self._api_key)[:1000]
        try:
            envelope = loads_strict_json(body)
        except ValueError as exc:
            raise MalformedResponse(
                "vLLM returned a non-strict JSON body", status_code=response.status_code, raw_text=excerpt,
            ) from exc
        if not isinstance(envelope, Mapping):
            raise MalformedResponse(
                "vLLM envelope must be an object", status_code=response.status_code, raw_text=excerpt,
            )
        usage = None
        if "usage" in envelope:
            value = envelope["usage"]
            names = ("prompt_tokens", "completion_tokens", "total_tokens")
            if isinstance(value, Mapping) and all(
                value.get(name) is None or (isinstance(value[name], int) and not isinstance(value[name], bool))
                for name in names
            ):
                usage = Usage(*(value.get(name) for name in names))
            else:
                if isinstance(value, Mapping):
                    usage = Usage()
                logger.warning("vLLM returned malformed usage")
        extra = request.get("extra_body", {})
        structured = "response_format" in request or "response_format" in extra
        extracted = None
        try:
            if "messages" in request:
                extracted = _extract_chat_text_or_raise(
                    envelope, structured=structured, max_new_tokens=request["max_tokens"],
                    include_reasoning=_include_reasoning_from_request(request) is True,
                    usage=usage,
                )
            else:
                extracted = _extract_text_or_raise(
                    envelope, structured=structured, max_new_tokens=request["max_tokens"],
                    usage=usage,
                )
        except (MalformedResponse, OutputTruncatedError) as exc:
            if not raw:
                if isinstance(exc, MalformedResponse):
                    exc.status_code, exc.raw_text = response.status_code, excerpt
                raise
        result = None if extracted is None else GenerationResult(
            extracted.text, extracted.finish_reason, extracted.reasoning, extracted.reasoning_kind, usage,
        )
        choices = envelope.get("choices")
        reason = _field(choices[0], "finish_reason") if isinstance(choices, list) and choices else None
        return GenerationResponse(envelope, usage, reason if isinstance(reason, str) else None, result)

    def stream_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> Iterator[StreamDelta]:
        self._check_open()
        if len(prompts) != 1:
            raise ConfigurationError("Streaming requires exactly one prompt")
        request = self._requests(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            thinking, thinking_config, output_schema, attachments,
        )[0].copy()
        request.update(stream=True, stream_options={"include_usage": True})
        endpoint = self.client.chat.completions if "messages" in request else self.client.completions
        emitted = False
        for attempt in range(self.retries + 1):
            state = _SSEDecoder(request, self._api_key)
            truncated = None
            try:
                try:
                    with endpoint.with_streaming_response.create(**request) as response:
                        for line in response.iter_lines():
                            for delta in state.feed(line):
                                emitted = True
                                yield delta
                            if state.done:
                                break
                        if not state.done:
                            for delta in state.feed(""):
                                emitted = True
                                yield delta
                        try:
                            result = state.terminal()
                        except OutputTruncatedError as exc:
                            truncated = exc
                except ModelWrappersError:
                    raise
                except Exception as exc:
                    scrub_exception_chain(exc, self._api_key)
                    raise _map_sdk_exception(exc, api_key=self._api_key) from exc
            except (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError):
                raise
            except BackendError:
                if emitted or attempt == self.retries:
                    raise
                time.sleep(random.uniform(0, self.backoff * 2**attempt))
                continue
            if state.usage is not None:
                yield StreamDelta("usage", state.sequence, usage=state.usage)
                state.sequence += 1
            if truncated is not None:
                raise truncated
            yield StreamDelta("finish", state.sequence, result=result)
            return

    async def astream_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> AsyncIterator[StreamDelta]:
        self._check_open()
        if len(prompts) != 1:
            raise ConfigurationError("Streaming requires exactly one prompt")
        request = self._requests(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            thinking, thinking_config, output_schema, attachments,
        )[0].copy()
        request.update(stream=True, stream_options={"include_usage": True})
        client, semaphore = self._async_state()
        endpoint = client.chat.completions if "messages" in request else client.completions
        emitted = False
        for attempt in range(self.retries + 1):
            state = _SSEDecoder(request, self._api_key)
            truncated = None
            try:
                try:
                    async with semaphore:
                        async with endpoint.with_streaming_response.create(**request) as response:
                            async for line in response.iter_lines():
                                for delta in state.feed(line):
                                    emitted = True
                                    yield delta
                                if state.done:
                                    break
                            if not state.done:
                                for delta in state.feed(""):
                                    emitted = True
                                    yield delta
                            try:
                                result = state.terminal()
                            except OutputTruncatedError as exc:
                                truncated = exc
                except ModelWrappersError:
                    raise
                except Exception as exc:
                    scrub_exception_chain(exc, self._api_key)
                    raise _map_sdk_exception(exc, api_key=self._api_key, async_path=True) from exc
            except (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError):
                raise
            except BackendError:
                if emitted or attempt == self.retries:
                    raise
                await asyncio.sleep(random.uniform(0, self.backoff * 2**attempt))
                continue
            if state.usage is not None:
                yield StreamDelta("usage", state.sequence, usage=state.usage)
                state.sequence += 1
            if truncated is not None:
                raise truncated
            yield StreamDelta("finish", state.sequence, result=result)
            return

    def _send(self, request: dict[str, Any], *, raw: bool) -> GenerationResponse:
        endpoint = self.client.chat.completions if "messages" in request else self.client.completions
        for attempt in range(self.retries + 1):
            try:
                try:
                    response = endpoint.with_raw_response.create(**request)
                except ModelWrappersError:
                    raise
                except Exception as exc:
                    raise _map_sdk_exception(exc, api_key=self._api_key) from exc
                return self._decode(response, request, raw=raw)
            except (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError):
                raise
            except BackendError:
                if attempt == self.retries:
                    raise
                time.sleep(random.uniform(0, self.backoff * 2**attempt))
        raise AssertionError("unreachable")

    def _async_state(self) -> tuple[Any, asyncio.Semaphore]:
        self._check_open()
        loop = asyncio.get_running_loop()
        if self._loop is not None and self._loop is not loop:
            self.async_client = self._new_client(async_=True)
            if not any(client is self.async_client for client, _ in self._async_clients):
                self._async_clients.append((self.async_client, None))
            self._semaphore = None
        self._loop = loop
        self._async_clients = [
            (client, loop if client is self.async_client else owner)
            for client, owner in self._async_clients
        ]
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self.max_concurrency)
        return self.async_client, self._semaphore

    def _check_open(self) -> None:
        if getattr(self, "_closed", False):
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
        self._closed = True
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
        self._closed = True
        try:
            await self._drain_async()
        finally:
            self.close()

    async def _asend(
        self, request: dict[str, Any], *, raw: bool, client: Any, semaphore: asyncio.Semaphore,
    ) -> GenerationResponse:
        endpoint = client.chat.completions if "messages" in request else client.completions
        for attempt in range(self.retries + 1):
            try:
                try:
                    async with semaphore:
                        response = await endpoint.with_raw_response.create(**request)
                except ModelWrappersError:
                    raise
                except Exception as exc:
                    raise _map_sdk_exception(exc, api_key=self._api_key, async_path=True) from exc
                return self._decode(response, request, raw=raw)
            except (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError):
                raise
            except BackendError:
                if attempt == self.retries:
                    raise
                await asyncio.sleep(random.uniform(0, self.backoff * 2**attempt))
        raise AssertionError("unreachable")


    def batch_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResult]:
        self._check_open()
        requests = self._requests(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            thinking, thinking_config, output_schema, attachments,
        )
        responses = [self._send(request, raw=False) for request in requests]
        results = []
        for response in responses:
            assert response.result is not None
            results.append(response.result)
        return results


    def batch_generate_raw(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResponse]:
        self._check_open()
        requests = self._requests(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            thinking, thinking_config, output_schema, attachments,
        )
        responses = [self._send(request, raw=True) for request in requests]
        return responses


    def batch_generate(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[str]:
        self._check_open()
        results = self.batch_generate_detailed(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode, keep_alive,
            thinking, thinking_config, output_schema, attachments,
        )
        return [result.text for result in results]


    async def abatch_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResult]:
        self._check_open()
        requests = self._requests(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            thinking, thinking_config, output_schema, attachments,
        )
        client, semaphore = self._async_state()

        async def worker(request: dict[str, Any]) -> GenerationResponse:
            return await self._asend(request, raw=False, client=client, semaphore=semaphore)

        responses = await bounded_map(requests, worker, max_workers=self.max_concurrency)
        results = []
        for response in responses:
            assert response.result is not None
            results.append(response.result)
        return results


    async def abatch_generate_raw(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResponse]:
        self._check_open()
        requests = self._requests(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            thinking, thinking_config, output_schema, attachments,
        )
        client, semaphore = self._async_state()

        async def worker(request: dict[str, Any]) -> GenerationResponse:
            return await self._asend(request, raw=True, client=client, semaphore=semaphore)

        responses = await bounded_map(requests, worker, max_workers=self.max_concurrency)
        return responses


    async def abatch_generate(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[str]:
        self._check_open()
        results = await self.abatch_generate_detailed(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode, keep_alive,
            thinking, thinking_config, output_schema, attachments,
        )
        return [result.text for result in results]
