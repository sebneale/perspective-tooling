"""Backend-independent embedding, explicit task prefixes and incremental output."""

from __future__ import annotations

import asyncio
import math
from collections.abc import AsyncIterator, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from types import MappingProxyType, TracebackType
from typing import Any, Literal, Protocol, runtime_checkable

from modelrouter.exceptions import BackendError, ConfigurationError
from modelrouter.utils._errors import redact_params

from .prefixes import EmbeddingTask, resolve_prefix

FloatVec = list[float]
BackendName = Literal["llama_cpp", "vllm", "gemini", "openai"]

__all__ = [
    "FloatVec", "BackendName", "EmbeddingBackend", "ChunkedEmbeddingBackend",
    "Embedder", "load_embedding_backend", "norm",
]


def norm(vec: FloatVec) -> FloatVec:
    """Return a unit-length copy, or float zeros when the length is zero."""
    length = math.sqrt(sum(value * value for value in vec))
    if length == 0:
        return [0.0 for _ in vec]
    return [float(value / length) for value in vec]


@runtime_checkable
class EmbeddingBackend(Protocol):
    def batch_embed(self, texts: Sequence[str]) -> list[FloatVec]: ...

    async def abatch_embed(self, texts: Sequence[str]) -> list[FloatVec]: ...


@runtime_checkable
class ChunkedEmbeddingBackend(EmbeddingBackend, Protocol):
    """Send each already-prefixed chunk as one request, preserving input order."""

    def embed_chunk(self, texts: Sequence[str]) -> list[FloatVec]: ...

    async def aembed_chunk(self, texts: Sequence[str]) -> list[FloatVec]: ...


def load_embedding_backend(backend: BackendName, **params: Any) -> EmbeddingBackend:
    """Construct only the selected backend, forwarding its parameters unchanged."""
    if backend == "llama_cpp":
        from ._llama_cpp import LlamaCppEmbeddingBackend

        return LlamaCppEmbeddingBackend(**params)
    if backend == "vllm":
        from ._vllm import VLLMEmbeddingBackend

        return VLLMEmbeddingBackend(**params)
    if backend == "gemini":
        from ._gemini import GeminiEmbeddingBackend

        return GeminiEmbeddingBackend(**params)
    if backend == "openai":
        from ._openai import OpenAIEmbeddingBackend

        return OpenAIEmbeddingBackend(**params)
    raise ConfigurationError(f"Unknown embedding backend: {backend!r}")


def _resolve(task: EmbeddingTask, family: str | None, prefixes: Mapping[str, str] | None) -> str:
    try:
        return resolve_prefix(task, family=family, prefixes=prefixes)
    except ConfigurationError:
        raise
    except Exception as exc:
        raise ConfigurationError("Cannot resolve embedding task prefix") from exc


def _check_texts(texts: Iterable[str]) -> None:
    if isinstance(texts, str):
        raise ConfigurationError("texts must be an iterable of strings, not a bare string")


def _chunks(texts: Iterable[str], batch_size: int, prefix: str) -> Iterator[list[str]]:
    source = iter(texts)
    while True:
        chunk = []
        for _ in range(batch_size):
            try:
                text = next(source)
            except StopIteration:
                break
            chunk.append(prefix + text)
        if not chunk:
            return
        yield chunk


@dataclass(slots=True)
class Embedder:
    backend_name: BackendName = field(init=False)
    backend_params: Mapping[str, Any] = field(init=False, repr=False)
    backend: EmbeddingBackend = field(init=False, repr=False)
    task: EmbeddingTask = field(init=False)
    family: str | None = field(init=False, repr=False)
    prefixes: Mapping[str, str] | None = field(init=False, repr=False)
    _closed: bool = field(default=False, init=False, repr=False)

    def __init__(
        self, *, backend: BackendName, task: EmbeddingTask = "raw", family: str | None = None,
        prefixes: Mapping[str, str] | None = None, **params: Any,
    ) -> None:
        _resolve(task, family, prefixes)
        self._closed = False
        self.backend_name = backend
        self.backend_params = MappingProxyType(dict(params))
        self.backend = load_embedding_backend(backend, **params)
        self.task = task
        self.family = family
        self.prefixes = None if prefixes is None else MappingProxyType(dict(prefixes))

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

    def __enter__(self) -> Embedder:
        self._check_open()
        return self

    async def __aenter__(self) -> Embedder:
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
        return (
            f"{type(self).__name__}(backend={self.backend_name!r}, "
            f"params={self.redacted_params!r}, task={getattr(self, 'task', 'raw')!r})"
        )

    @property
    def redacted_params(self) -> dict[str, Any]:
        return redact_params(self.backend_params)

    def _prefix(self, task: EmbeddingTask | None) -> str:
        effective: EmbeddingTask = getattr(self, "task", "raw") if task is None else task
        return _resolve(effective, getattr(self, "family", None), getattr(self, "prefixes", None))

    @staticmethod
    def _checked(vectors: list[FloatVec], expected: int, normalise: bool, method: str) -> list[FloatVec]:
        if len(vectors) != expected:
            raise BackendError(f"{method} returned {len(vectors)} vectors for {expected} inputs")
        if normalise:
            return [norm(vector) if vector else vector for vector in vectors]
        return vectors

    def embed(self, text: str, *, normalise: bool = False, task: EmbeddingTask | None = None) -> FloatVec:
        self._check_open()
        items = [self._prefix(task) + text]
        return self._checked(self.backend.batch_embed(items), 1, normalise, "embed")[0]

    def batch_embed(
        self, texts: Sequence[str], *, normalise: bool = False, task: EmbeddingTask | None = None,
    ) -> list[FloatVec]:
        self._check_open()
        _check_texts(texts)
        prefix = self._prefix(task)
        items = [prefix + text for text in texts]
        return self._checked(self.backend.batch_embed(items), len(items), normalise, "batch_embed")

    async def aembed(self, text: str, *, normalise: bool = False, task: EmbeddingTask | None = None) -> FloatVec:
        self._check_open()
        items = [self._prefix(task) + text]
        return self._checked(await self.backend.abatch_embed(items), 1, normalise, "aembed")[0]

    async def abatch_embed(
        self, texts: Sequence[str], *, normalise: bool = False, task: EmbeddingTask | None = None,
    ) -> list[FloatVec]:
        self._check_open()
        _check_texts(texts)
        prefix = self._prefix(task)
        items = [prefix + text for text in texts]
        return self._checked(await self.backend.abatch_embed(items), len(items), normalise, "abatch_embed")

    def _iterator_prefix(
        self, texts: Iterable[str], batch_size: int, concurrency: int, task: EmbeddingTask | None,
    ) -> str:
        _check_texts(texts)
        for name, value in (("batch_size", batch_size), ("concurrency", concurrency)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ConfigurationError(f"{name} must be a positive integer")
        return self._prefix(task)

    def iter_embed(
        self, texts: Iterable[str], *, batch_size: int = 128, concurrency: int = 1,
        normalise: bool = False, task: EmbeddingTask | None = None,
    ) -> Iterator[list[FloatVec]]:
        self._check_open()
        prefix = self._iterator_prefix(texts, batch_size, concurrency, task)

        def iterate() -> Iterator[list[FloatVec]]:
            self._check_open()
            chunks = _chunks(texts, batch_size, prefix)
            if isinstance(self.backend, ChunkedEmbeddingBackend):
                call = self.backend.embed_chunk
                limit = concurrency
            else:
                call = self.backend.batch_embed
                limit = 1

            def run(chunk: list[str]) -> list[FloatVec]:
                return self._checked(call(chunk), len(chunk), normalise, "iter_embed")

            if limit == 1:
                for sequential_chunk in chunks:
                    yield run(sequential_chunk)
                return

            with ThreadPoolExecutor(max_workers=limit) as executor:
                pending = []
                try:
                    for _ in range(limit):
                        chunk = next(chunks, None)
                        if chunk is None:
                            break
                        pending.append(executor.submit(run, chunk))
                    while pending:
                        result = pending[0].result()
                        pending.pop(0)
                        yield result
                        chunk = next(chunks, None)
                        if chunk is not None:
                            pending.append(executor.submit(run, chunk))
                finally:
                    for future in pending:
                        future.cancel()

        return iterate()

    def aiter_embed(
        self, texts: Iterable[str], *, batch_size: int = 128, concurrency: int = 1,
        normalise: bool = False, task: EmbeddingTask | None = None,
    ) -> AsyncIterator[list[FloatVec]]:
        self._check_open()
        prefix = self._iterator_prefix(texts, batch_size, concurrency, task)

        async def iterate() -> AsyncIterator[list[FloatVec]]:
            self._check_open()
            chunks = _chunks(texts, batch_size, prefix)
            if isinstance(self.backend, ChunkedEmbeddingBackend):
                call = self.backend.aembed_chunk
                limit = concurrency
            else:
                call = self.backend.abatch_embed
                limit = 1

            async def run(chunk: list[str]) -> list[FloatVec]:
                return self._checked(await call(chunk), len(chunk), normalise, "aiter_embed")

            if limit == 1:
                for sequential_chunk in chunks:
                    yield await run(sequential_chunk)
                return

            pending = []
            try:
                for _ in range(limit):
                    chunk = next(chunks, None)
                    if chunk is None:
                        break
                    pending.append(asyncio.create_task(run(chunk)))
                while pending:
                    result = await pending[0]
                    pending.pop(0)
                    yield result
                    chunk = next(chunks, None)
                    if chunk is not None:
                        pending.append(asyncio.create_task(run(chunk)))
            finally:
                for future in pending:
                    future.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

        return iterate()
