"""OpenAI SDK embeddings with explicit credentials and per-loop async clients."""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from modelrouter.exceptions import (
    AuthenticationError,
    BackendError,
    BackendNotAvailable,
    BackendTimeout,
    ConfigurationError,
    ModelWrappersError,
    _NonRetriableBackendError,
)
from modelrouter.utils._secrets import (
    attach_log_filters,
    module_logger,
    register_secret,
    scrub_exception_chain,
    validate_api_key,
)
from modelrouter.utils._transport import build_http_client, close_http_client

from .base import EmbeddingBackend, FloatVec

OpenAI: Any
AsyncOpenAI: Any
APIConnectionError: Any
APIStatusError: Any
APITimeoutError: Any
try:
    from openai import (
        APIConnectionError,
        APIStatusError,
        APITimeoutError,
        AsyncOpenAI,
        OpenAI,
    )
except ImportError:
    OpenAI = AsyncOpenAI = APIConnectionError = APIStatusError = APITimeoutError = None
    HAS_OPENAI = False
else:
    HAS_OPENAI = True

logger = module_logger(__name__)
__all__ = ("OpenAIEmbeddingBackend",)


def _is_instance(exc: BaseException, klass: Any) -> bool:
    return isinstance(klass, type) and isinstance(exc, klass)


def _map_sdk_exception(exc: BaseException, *, async_path: bool = False) -> ModelWrappersError:
    label = "OpenAI async SDK" if async_path else "OpenAI SDK"
    message = f"{label} request failed: {type(exc).__name__}"
    if isinstance(exc, TimeoutError):
        return BackendTimeout(message)
    if _is_instance(exc, APITimeoutError):
        return BackendTimeout(message)
    if _is_instance(exc, APIConnectionError):
        return BackendNotAvailable(message)
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        if status in (401, 403):
            return AuthenticationError(message, status_code=status)
        if 300 <= status < 400:
            return BackendNotAvailable("Redirect refused", status_code=status)
        if status in (408, 504):
            return BackendTimeout(message)
        if status == 429 or 500 <= status <= 599:
            return BackendError(message)
        return _NonRetriableBackendError(message)
    if _is_instance(exc, APIStatusError):
        return BackendError(message)
    if any(part in type(exc).__name__ for part in ("Connection", "Network", "Transport", "Resolve", "DNS")):
        return BackendNotAvailable(message)
    return BackendError(message)


class OpenAIEmbeddingBackend(EmbeddingBackend):
    _lifecycle_drains_deferred: ClassVar[bool] = True

    def __init__(
        self, *, api_key: str, model: str, base_url: str | None = None,
        timeout_seconds: float | None = 60.0, request_retries: int | None = 1,
        request_retry_backoff: float | None = 0.5, dimensions: int | None = None,
        verbose: bool = True, proxies: Mapping[str, str] | str | None = None, **unknown_kwargs: Any,
    ) -> None:
        self._sync_clients: list[Any] = []
        self._async_clients: list[tuple[Any, asyncio.AbstractEventLoop | None]] = []
        if not HAS_OPENAI:
            raise ConfigurationError("Install modelrouter[openai] to use OpenAI embeddings")
        if unknown_kwargs:
            logger.warning("unrecognised constructor kwargs: %s", ", ".join(unknown_kwargs))

        model = str(model).strip()
        base_url = None if base_url is None else str(base_url).strip()
        retries = 1 if request_retries is None else int(request_retries)
        backoff = 0.5 if request_retry_backoff is None else float(request_retry_backoff)
        timeout = None if timeout_seconds is None else float(timeout_seconds)
        dimensions = None if dimensions is None else int(dimensions)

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
        if dimensions is not None and dimensions <= 0:
            raise ConfigurationError("dimensions must be positive")

        self.model = model
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self._dimensions = dimensions
        self._verbose = verbose
        self._proxies = proxies
        self._client_loop: asyncio.AbstractEventLoop | None = None
        self._client_closed = False
        self._client_kwargs: dict[str, Any] = {"api_key": key, "max_retries": 0}
        if base_url:
            self._client_kwargs["base_url"] = base_url
        if timeout is not None:
            self._client_kwargs["timeout"] = timeout
        try:
            self.client: Any = self._new_client(async_=False)
            if not any(client is self.client for client in self._sync_clients):
                self._sync_clients.append(self.client)
            attach_log_filters()
            self.async_client: Any = self._new_client(async_=True)
            if not any(client is self.async_client for client, _ in self._async_clients):
                self._async_clients.append((self.async_client, None))
            attach_log_filters()
        except ConfigurationError:
            raise
        except Exception as exc:
            mapped = ConfigurationError(f"Failed to initialise OpenAI client: {type(exc).__name__}")
            mapped.__cause__ = exc
            scrub_exception_chain(mapped, self._client_kwargs["api_key"])
            raise mapped from exc

    def _new_client(self, *, async_: bool) -> Any:
        transport = build_http_client(timeout=self.timeout, proxies=self._proxies, async_=async_)
        try:
            return (AsyncOpenAI if async_ else OpenAI)(**self._client_kwargs, http_client=transport)
        except Exception:
            close_http_client(transport, async_=async_)
            raise

    def _async_client_for_loop(self) -> Any:
        self._check_open()
        loop = asyncio.get_running_loop()
        if self._client_loop is not None and self._client_loop is not loop:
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
                scrub_exception_chain(mapped, self._client_kwargs["api_key"])
                raise mapped from exc
        self._client_loop = loop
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

    @staticmethod
    def _to_float_list(values: Sequence[Any]) -> FloatVec:
        result: FloatVec = []
        bad_index: int | None = None
        invalid_vector = False
        try:
            for index, value in enumerate(values):
                try:
                    result.append(float(value))
                except (TypeError, ValueError):
                    bad_index = index
                    break
        except TypeError:
            invalid_vector = True
        if invalid_vector:
            raise BackendError("OpenAI embedding vector is not a numeric sequence")
        if bad_index is not None:
            raise BackendError(f"OpenAI embedding contains a non-numeric value at index {bad_index}")
        return result

    def _vectors(self, response: Any, expected: int) -> list[FloatVec]:
        data = getattr(response, "data", None)
        if not data:
            raise BackendError("OpenAI returned no embeddings")
        if len(data) != expected:
            raise BackendError("OpenAI embedding response length mismatch")
        return [self._to_float_list(item.embedding) for item in data]

    def _request(self, texts: Sequence[str]) -> dict[str, Any]:
        request: dict[str, Any] = {"model": self.model, "input": list(texts), "encoding_format": "float"}
        if self._dimensions is not None:
            request["dimensions"] = self._dimensions
        return request

    def _retry_delay(self, attempt: int) -> float:
        if self._verbose:
            logger.info("Retrying OpenAI embedding request")
        return random.uniform(0, self.backoff * 2**attempt)

    def batch_embed(self, texts: Sequence[str]) -> list[FloatVec]:
        self._check_open()
        texts = list(texts)
        if not texts:
            return []
        attempt = 0
        while True:
            try:
                try:
                    response = self.client.embeddings.create(**self._request(texts))
                    return self._vectors(response, len(texts))
                except ModelWrappersError:
                    raise
                except Exception as exc:
                    mapped = _map_sdk_exception(exc)
                    mapped.__cause__ = exc
                    scrub_exception_chain(mapped, self._client_kwargs["api_key"])
                    raise mapped from exc
            except (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError):
                raise
            except BackendError:
                if attempt >= self.retries:
                    raise
                time.sleep(self._retry_delay(attempt))
                attempt += 1

    async def abatch_embed(self, texts: Sequence[str]) -> list[FloatVec]:
        self._check_open()
        texts = list(texts)
        if not texts:
            return []
        attempt = 0
        while True:
            try:
                try:
                    client = self._async_client_for_loop()
                    response = await client.embeddings.create(**self._request(texts))
                    return self._vectors(response, len(texts))
                except ModelWrappersError:
                    raise
                except Exception as exc:
                    mapped = _map_sdk_exception(exc, async_path=True)
                    mapped.__cause__ = exc
                    scrub_exception_chain(mapped, self._client_kwargs["api_key"])
                    raise mapped from exc
            except (ConfigurationError, BackendNotAvailable, _NonRetriableBackendError):
                raise
            except BackendError:
                if attempt >= self.retries:
                    raise
                await asyncio.sleep(self._retry_delay(attempt))
                attempt += 1
