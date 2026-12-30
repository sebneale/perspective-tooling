"""vLLM embeddings through an optional OpenAI SDK and strict raw replies."""

from __future__ import annotations

import asyncio
import math
import os
import random
import time
import weakref
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from modelrouter.embeddings.base import EmbeddingBackend, FloatVec
from modelrouter.exceptions import AuthenticationError as AuthenticationError
from modelrouter.exceptions import (
    BackendError,
    BackendNotAvailable,
    ConfigurationError,
    MalformedResponse,
    ModelWrappersError,
    _NonRetriableBackendError,
)
from modelrouter.exceptions import BackendTimeout as BackendTimeout
from modelrouter.exceptions import RequestRejected as RequestRejected
from modelrouter.utils._async import bounded_map
from modelrouter.utils._secrets import (
    attach_log_filters,
    module_logger,
    redact_secret,
    register_secret,
    validate_api_key,
)
from modelrouter.utils._transport import build_http_client, build_ssl_context, loads_strict_json, map_sdk_error

OpenAI: Any
AsyncOpenAI: Any
APIConnectionError: Any
APIStatusError: Any
APITimeoutError: Any
HAS_OPENAI: bool
try:
    import openai as _sdk
except ImportError:
    OpenAI = AsyncOpenAI = APIConnectionError = APIStatusError = APITimeoutError = None
    HAS_OPENAI = False
else:
    OpenAI = _sdk.OpenAI
    AsyncOpenAI = _sdk.AsyncOpenAI
    APIConnectionError = _sdk.APIConnectionError
    APIStatusError = _sdk.APIStatusError
    APITimeoutError = _sdk.APITimeoutError
    HAS_OPENAI = True

logger = module_logger(__name__)
__all__ = ("VLLMEmbeddingBackend",)


def _is_instance(exc: BaseException, klass: Any) -> bool:
    try:
        return isinstance(klass, type) and isinstance(exc, klass)
    except BaseException:
        return False


def _map_sdk_exception(
    exc: BaseException, *, api_key: str | None = None, async_path: bool = False,
) -> ModelWrappersError:
    return map_sdk_error(exc, api_key=api_key)


def _normalise_base_url(base_url: str) -> str:
    value = base_url.strip().rstrip("/")
    return value if value.endswith("/v1") else value + "/v1"


class VLLMEmbeddingBackend(EmbeddingBackend):
    _lifecycle_drains_deferred: ClassVar[bool] = True

    def __init__(
        self, *, base_url: str, model: str, api_key: str | None = None,
        timeout_seconds: float | None = 60.0, request_retries: int | None = 1,
        request_retry_backoff: float | None = 0.5, request_batch_size: int = 64,
        max_concurrency: int = 4, verbose: bool = True,
        embedding_dim: int | None = None, truncate_prompt_tokens: int | None = None,
        proxies: Mapping[str, str] | str | None = None,
        ca_file: str | os.PathLike[str] | None = None,
        **unknown_kwargs: Any,
    ) -> None:
        self._sync_clients: list[Any] = []
        self._async_clients: list[tuple[Any, asyncio.AbstractEventLoop | None]] = []
        if not HAS_OPENAI:
            raise ConfigurationError("Install modelrouter[vllm] to use vLLM embeddings")
        if ca_file is not None:
            build_ssl_context(ca_file)
        if unknown_kwargs:
            logger.warning("vLLM unrecognised constructor kwargs: %s", ", ".join(sorted(unknown_kwargs)))
        base_url = str(base_url).strip()
        model = str(model).strip()
        retries = 1 if request_retries is None else int(request_retries)
        backoff = 0.5 if request_retry_backoff is None else float(request_retry_backoff)
        timeout = None if timeout_seconds is None else float(timeout_seconds)
        if not base_url:
            raise ConfigurationError("base_url must not be empty")
        if not base_url.startswith(("http://", "https://")):
            raise ConfigurationError("base_url must use http or https")
        if not model:
            raise ConfigurationError("model must not be empty")
        if retries < 0:
            raise ConfigurationError("request_retries must be nonnegative")
        if backoff < 0:
            raise ConfigurationError("request_retry_backoff must be nonnegative")
        if timeout is not None and timeout <= 0:
            raise ConfigurationError("timeout_seconds must be positive")
        batch_size = int(request_batch_size)
        if batch_size < 1:
            raise ConfigurationError("request_batch_size must be positive")
        concurrency = int(max_concurrency)
        if concurrency < 1:
            raise ConfigurationError("max_concurrency must be positive")
        if proxies is not None and not isinstance(proxies, (str, Mapping)):
            raise ConfigurationError("proxies must be a string, mapping or None")
        for name, value in (("embedding_dim", embedding_dim), ("truncate_prompt_tokens", truncate_prompt_tokens)):
            if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 1):
                raise ConfigurationError(f"{name} must be a positive integer")
        self._api_key = validate_api_key(api_key)
        if self._api_key is not None:
            register_secret(self, self._api_key)
        self.model = model
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.embedding_dim = embedding_dim
        self.truncate_prompt_tokens = truncate_prompt_tokens
        self.proxies = proxies
        self.ca_file = ca_file
        self._batch_size = batch_size
        self._max_concurrency = concurrency
        self._client_kwargs: dict[str, Any] = {
            "api_key": self._api_key if self._api_key is not None else "EMPTY",
            "base_url": _normalise_base_url(base_url), "max_retries": 0,
        }
        if timeout is not None:
            self._client_kwargs["timeout"] = timeout
        self._loop: asyncio.AbstractEventLoop | None = None
        self._client_closed = False
        self._semaphores: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
            weakref.WeakKeyDictionary()
        )
        try:
            if self.ca_file is None:
                sync_http = build_http_client(timeout=self.timeout, proxies=self.proxies, async_=False)
                async_http = build_http_client(timeout=self.timeout, proxies=self.proxies, async_=True)
            else:
                sync_http = build_http_client(
                    timeout=self.timeout, proxies=self.proxies, async_=False, ca_file=self.ca_file,
                )
                async_http = build_http_client(
                    timeout=self.timeout, proxies=self.proxies, async_=True, ca_file=self.ca_file,
                )
            self.client: Any = OpenAI(**self._client_kwargs, http_client=sync_http)
            if not any(client is self.client for client in self._sync_clients):
                self._sync_clients.append(self.client)
            attach_log_filters()
            self.async_client: Any = AsyncOpenAI(**self._client_kwargs, http_client=async_http)
            if not any(client is self.async_client for client, _ in self._async_clients):
                self._async_clients.append((self.async_client, None))
            attach_log_filters()
        except Exception as exc:
            raise ConfigurationError("Cannot construct vLLM embedding clients") from exc

    def _async_client_for_loop(self) -> Any:
        self._check_open()
        loop = asyncio.get_running_loop()
        if self._loop is not None and self._loop is not loop:
            try:
                if self.ca_file is None:
                    http_client = build_http_client(timeout=self.timeout, proxies=self.proxies, async_=True)
                else:
                    http_client = build_http_client(
                        timeout=self.timeout, proxies=self.proxies, async_=True, ca_file=self.ca_file,
                    )
                self.async_client = AsyncOpenAI(**self._client_kwargs, http_client=http_client)
                if not any(client is self.async_client for client, _ in self._async_clients):
                    self._async_clients.append((self.async_client, None))
                attach_log_filters()
            except Exception as exc:
                raise ConfigurationError("Cannot construct vLLM async embedding client") from exc
        self._loop = loop
        self._async_clients = [
            (client, loop if client is self.async_client else owner)
            for client, owner in self._async_clients
        ]
        return self.async_client

    def _check_open(self) -> None:
        if getattr(self, "_client_closed", False):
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
        self._client_closed = True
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
        self._client_closed = True
        try:
            await self._drain_async()
        finally:
            self.close()

    def _semaphore(self) -> asyncio.Semaphore:
        self._check_open()
        for loop in list(self._semaphores):
            if loop.is_closed():
                self._semaphores.pop(loop, None)
        loop = asyncio.get_running_loop()
        if loop not in self._semaphores:
            self._semaphores[loop] = asyncio.Semaphore(self._max_concurrency)
        return self._semaphores[loop]

    def _request(self, texts: list[str]) -> dict[str, Any]:
        request: dict[str, Any] = {"model": self.model, "input": texts, "encoding_format": "float"}
        if self.truncate_prompt_tokens is not None:
            request["extra_body"] = {"truncate_prompt_tokens": self.truncate_prompt_tokens}
        return request

    def _decode(self, raw: Any, count: int) -> list[FloatVec]:
        text: str = raw.text
        status: int = raw.status_code

        def malformed(message: str) -> MalformedResponse:
            return MalformedResponse(
                message, status_code=status, raw_text=redact_secret(text, self._api_key)[:1000],
            )

        try:
            payload = loads_strict_json(text)
        except ValueError:
            raise malformed("vLLM non-strict JSON body") from None
        if not isinstance(payload, Mapping):
            raise malformed("vLLM invalid response envelope")
        data = payload.get("data")
        if not isinstance(data, list) or not data:
            raise malformed("vLLM response has no embeddings")
        if len(data) != count:
            raise malformed("vLLM embedding length mismatch")
        indices: set[int] = set()
        for item in data:
            if not isinstance(item, Mapping):
                raise malformed("vLLM invalid embedding index")
            index = item.get("index")
            if (not isinstance(index, int) or isinstance(index, bool)
                    or index < 0 or index >= count or index in indices):
                raise malformed("vLLM invalid embedding index")
            indices.add(index)
        vectors: list[FloatVec] = []
        for item in data:
            values = item.get("embedding")
            if not isinstance(values, list):
                raise malformed("vLLM invalid embedding vector")
            vector = []
            for value in values:
                if not isinstance(value, (int, float)) or isinstance(value, bool):
                    raise malformed("vLLM invalid embedding element")
                try:
                    number = float(value)
                except OverflowError:
                    raise malformed("vLLM invalid embedding element") from None
                if not math.isfinite(number):
                    raise malformed("vLLM invalid embedding element")
                vector.append(number)
            vectors.append(vector)
        dimension = len(vectors[0])
        if (any(len(vector) != dimension for vector in vectors)
                or self.embedding_dim is not None and dimension != self.embedding_dim):
            raise malformed("vLLM embedding dimension mismatch")
        ordered: list[FloatVec] = [[] for _ in range(count)]
        for item, vector in zip(data, vectors, strict=True):
            ordered[item["index"]] = vector
        return ordered

    def _sync_attempt(self, texts: list[str]) -> list[FloatVec]:
        try:
            raw = self.client.embeddings.with_raw_response.create(**self._request(texts))
            return self._decode(raw, len(texts))
        except ModelWrappersError:
            raise
        except Exception as exc:
            raise _map_sdk_exception(exc, api_key=self._api_key) from exc

    async def _async_attempt(self, client: Any, texts: list[str]) -> list[FloatVec]:
        try:
            raw = await client.embeddings.with_raw_response.create(**self._request(texts))
            return self._decode(raw, len(texts))
        except ModelWrappersError:
            raise
        except Exception as exc:
            raise _map_sdk_exception(exc, api_key=self._api_key, async_path=True) from exc

    def embed_chunk(self, texts: Sequence[str]) -> list[FloatVec]:
        self._check_open()
        chunk = list(texts)
        if not chunk:
            return []
        attempt = 0
        while True:
            try:
                return self._sync_attempt(chunk)
            except (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError):
                raise
            except BackendError:
                if attempt >= self.retries:
                    raise
                time.sleep(random.uniform(0, self.backoff * 2**attempt))
                attempt += 1

    async def aembed_chunk(self, texts: Sequence[str]) -> list[FloatVec]:
        self._check_open()
        chunk = list(texts)
        if not chunk:
            return []
        async with self._semaphore():
            attempt = 0
            while True:
                try:
                    client = self._async_client_for_loop()
                    return await self._async_attempt(client, chunk)
                except (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError):
                    raise
                except BackendError:
                    if attempt >= self.retries:
                        raise
                    await asyncio.sleep(random.uniform(0, self.backoff * 2**attempt))
                    attempt += 1

    def batch_embed(self, texts: Sequence[str]) -> list[FloatVec]:
        self._check_open()
        items = list(texts)
        result: list[FloatVec] = []
        for start in range(0, len(items), self._batch_size):
            result.extend(self.embed_chunk(items[start:start + self._batch_size]))
        return result

    async def abatch_embed(self, texts: Sequence[str]) -> list[FloatVec]:
        self._check_open()
        items = list(texts)
        chunks = [items[start:start + self._batch_size] for start in range(0, len(items), self._batch_size)]
        results = await bounded_map(chunks, self.aembed_chunk, max_workers=self._max_concurrency)
        return [vector for chunk in results for vector in chunk]
