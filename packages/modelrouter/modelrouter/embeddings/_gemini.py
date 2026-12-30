"""Gemini SDK embeddings with explicit credentials and per-loop clients."""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Sequence
from typing import Any, ClassVar

from modelrouter.exceptions import (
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

from .base import EmbeddingBackend, FloatVec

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

logger = module_logger(__name__)
__all__ = ("GeminiEmbeddingBackend",)


def _map_sdk_exception(exc: BaseException, *, async_path: bool = False) -> ModelWrappersError:
    label = "Gemini async SDK" if async_path else "Gemini SDK"
    message = f"{label} request failed: {type(exc).__name__}"
    if isinstance(exc, TimeoutError):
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
    if any(part in type(exc).__name__ for part in ("Connection", "Network", "Transport", "Resolve", "DNS")):
        return BackendNotAvailable(message)
    return BackendError(message)


class GeminiEmbeddingBackend(EmbeddingBackend):
    _lifecycle_drains_deferred: ClassVar[bool] = True

    def __init__(
        self, *, api_key: str, model: str, api_version: str | None = None,
        timeout_seconds: float | None = 60.0, request_retries: int | None = 1,
        request_retry_backoff: float | None = 0.5, verbose: bool = True,
        **unknown_kwargs: Any,
    ) -> None:
        self._sync_clients: list[Any] = []
        self._async_clients: list[tuple[Any, asyncio.AbstractEventLoop | None]] = []
        if not HAS_GOOGLE_GENAI:
            raise ConfigurationError("Install modelrouter[gemini] to use Gemini embeddings")
        if unknown_kwargs:
            logger.warning("unrecognised constructor kwargs: %s", ", ".join(unknown_kwargs))

        model = str(model).strip()
        api_version = None if api_version is None else str(api_version).strip()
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

        self.model = model
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self._verbose = verbose
        self._client_loop: asyncio.AbstractEventLoop | None = None
        self._client_closed = False
        options: dict[str, Any] = {}
        if api_version:
            options["api_version"] = api_version
        if timeout is not None:
            options["timeout"] = int(timeout * 1000)
        self._client_kwargs: dict[str, Any] = {
            "api_key": key,
            "http_options": types.HttpOptions(**options) if options else None,
        }
        try:
            self.client: Any = genai.Client(**self._client_kwargs)
            if not any(client is self.client for client in self._sync_clients):
                self._sync_clients.append(self.client)
            if not any(client is self.client for client, _ in self._async_clients):
                self._async_clients.append((self.client, None))
            attach_log_filters()
        except Exception as exc:
            mapped = ConfigurationError(f"Failed to initialise Gemini client: {type(exc).__name__}")
            mapped.__cause__ = exc
            scrub_exception_chain(mapped, self._client_kwargs["api_key"])
            raise mapped from exc

    def _client_for_loop(self) -> Any:
        self._check_open()
        loop = asyncio.get_running_loop()
        if self._client_loop is not None and self._client_loop is not loop:
            try:
                self.client = genai.Client(**self._client_kwargs)
                if not any(client is self.client for client in self._sync_clients):
                    self._sync_clients.append(self.client)
                if not any(client is self.client for client, _ in self._async_clients):
                    self._async_clients.append((self.client, None))
                attach_log_filters()
            except Exception as exc:
                mapped = ConfigurationError(f"Failed to initialise Gemini client: {type(exc).__name__}")
                mapped.__cause__ = exc
                scrub_exception_chain(mapped, self._client_kwargs["api_key"])
                raise mapped from exc
        self._client_loop = loop
        self._async_clients = [
            (client, loop if client is self.client else owner)
            for client, owner in self._async_clients
        ]
        return self.client

    def _check_open(self) -> None:
        if getattr(self, "_client_closed", False):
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
    def _to_float_list(v: Sequence[Any]) -> FloatVec:
        result: FloatVec = []
        bad_index: int | None = None
        invalid_vector = False
        try:
            for index, value in enumerate(v):
                try:
                    result.append(float(value))
                except (TypeError, ValueError):
                    bad_index = index
                    break
        except TypeError:
            invalid_vector = True
        if invalid_vector:
            raise BackendError("Gemini embedding vector is not a numeric sequence")
        if bad_index is not None:
            raise BackendError(f"Gemini embedding contains a non-numeric value at index {bad_index}")
        return result

    @staticmethod
    def _validate_batch_response_length(embeddings: Sequence[Any], expected: int) -> None:
        if len(embeddings) != expected:
            raise BackendError("Gemini embedding response length mismatch")

    def _vectors(self, response: Any, expected: int) -> list[FloatVec]:
        embeddings = getattr(response, "embeddings", None)
        if not embeddings:
            raise BackendError("Gemini returned no embeddings")
        self._validate_batch_response_length(embeddings, expected)
        return [self._to_float_list(item.values) for item in embeddings]

    def _retry_delay(self, attempt: int) -> float:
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
                    response = self.client.models.embed_content(model=self.model, contents=texts)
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
                    client = self._client_for_loop()
                    response = await client.aio.models.embed_content(model=self.model, contents=texts)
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
