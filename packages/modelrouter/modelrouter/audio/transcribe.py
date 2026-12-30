"""Whisper transcription through the optional OpenAI SDK."""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextvars
import importlib
import logging as _logging
import math
import os
import re
import tempfile
import threading
from collections.abc import Callable, Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from types import TracebackType as _TracebackType
from typing import Any

from modelrouter.audio._split import split_available, split_pcm16, validate_chunk_seconds
from modelrouter.exceptions import ConfigurationError, MalformedResponse, ModelWrappersError
from modelrouter.utils._secrets import attach_log_filters, redact_secret, register_secret, validate_api_key
from modelrouter.utils._transport import build_http_client, build_ssl_context, loads_strict_json, map_sdk_error
from modelrouter.utils.media import Attachment

_logger = _logging.getLogger(__name__)


@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    text: str
    id: int | None = None
    seek: int | None = None


@dataclass(frozen=True)
class Transcription:
    text: str
    language: str | None
    duration: float | None
    segments: list[Segment]
    envelope: Mapping[str, Any] | None
    chunks: int


def _load_sdk() -> ModuleType:
    try:
        return importlib.import_module("openai")
    except ImportError as exc:
        raise ConfigurationError("Install modelrouter[vllm] to use audio transcription") from exc


def _finite(value: object) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _format(response_format: str) -> None:
    if response_format not in ("json", "verbose_json", "text"):
        raise ConfigurationError("response_format must be json, verbose_json or text")


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except (OSError, ValueError) as exc:
        raise ConfigurationError("Cannot read audio file") from exc


async def _finish_task(task: asyncio.Future[Any]) -> Any:
    """Drain a shielded worker even if the caller is cancelled repeatedly."""
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            if cancelled:
                raise asyncio.CancelledError from None
            raise
    if cancelled:
        # Retrieve any worker exception before preserving caller cancellation.
        if not task.cancelled():
            task.exception()
        raise asyncio.CancelledError
    return task.result()


class Transcriber:
    def __init__(
        self, base_url: str, model: str, *, api_key: str | None = None, timeout: float = 600.0,
        language: str | None = None, prompt: str | None = None, temperature: float = 0.0,
        max_upload_bytes: int = 24 * 1024 * 1024, chunk_seconds: int = 600,
        proxies: Mapping[str, str] | str | None = None,
        ca_file: str | os.PathLike[str] | None = None,
        connect_timeout: float | None = None,
    ) -> None:
        self._api_key = validate_api_key(api_key)
        if ca_file is not None:
            build_ssl_context(ca_file)
        self._ca_file = ca_file
        for name, value in (("base_url", base_url), ("model", model)):
            if not isinstance(value, str) or not value.strip():
                raise ConfigurationError(f"{name} must be a non-empty string")
        if not _finite(timeout) or timeout <= 0:
            raise ConfigurationError("timeout must be finite and positive")
        if connect_timeout is not None and (not _finite(connect_timeout) or connect_timeout <= 0):
            raise ConfigurationError("connect_timeout must be finite and positive")
        if not _finite(temperature):
            raise ConfigurationError("temperature must be finite")
        for name, optional in (("language", language), ("prompt", prompt)):
            if optional is not None and (not isinstance(optional, str) or any(c in optional for c in "\r\n\0")):
                raise ConfigurationError(f"{name} must be a string without CR, LF or NUL")
        if not isinstance(max_upload_bytes, int) or isinstance(max_upload_bytes, bool) or max_upload_bytes <= 0:
            raise ConfigurationError("max_upload_bytes must be a positive integer")
        validate_chunk_seconds(chunk_seconds)
        if proxies is not None and not isinstance(proxies, (str, Mapping)):
            raise ConfigurationError("proxies must be a string or mapping")
        if 44 + chunk_seconds * 32000 > max_upload_bytes:
            raise ConfigurationError("max_upload_bytes must fit one full chunk_seconds chunk")
        if self._api_key is not None:
            register_secret(self, self._api_key)
        base = base_url.strip().rstrip("/")
        self._base_url = base if base.endswith("/v1") else base + "/v1"
        self.model = model.strip()
        self.timeout = timeout
        self.connect_timeout = connect_timeout
        self.language = language
        self.prompt = prompt
        self.temperature = temperature
        self.max_upload_bytes = max_upload_bytes
        self.chunk_seconds = chunk_seconds
        self.proxies = proxies
        self._clients: dict[bool, Any] = {}
        self._async_clients: dict[asyncio.AbstractEventLoop, Any] = {}
        self._closed = False

    def _ensure_open(self) -> None:
        if self._closed:
            raise ConfigurationError("client is closed")

    async def _close_async_clients(self, loop: asyncio.AbstractEventLoop | None) -> None:
        for owner in list(self._async_clients):
            if owner is loop or owner.is_closed():
                client = self._async_clients.pop(owner)
                try:
                    await client.close()
                except Exception:
                    _logger.debug("client cleanup failed")
                except BaseException:
                    self._async_clients[owner] = client
                    raise

    def close(self) -> None:
        """Close terminally; defer async release unless its loop is closed and no loop runs.

        Sequential repeated calls drain deferred clients without repeating uninterrupted releases.
        Live-loop clients must be drained with aclose on their owning loop.
        An interrupted release (sync or async) keeps the client for a later
        close/aclose, which calls its public close again.
        Per-loop async clients accumulate until close/aclose releases them, so
        long-running callers should close the Transcriber.
        """
        self._closed = True
        client = self._clients.pop(False, None)
        if client is not None:
            try:
                client.close()
            except Exception:
                _logger.debug("client cleanup failed")
            except BaseException:
                self._clients[False] = client
                raise
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            if any(owner.is_closed() for owner in self._async_clients):
                asyncio.run(self._close_async_clients(None))

    async def aclose(self) -> None:
        """Await current/dead-loop release, then close sync resources even on cancellation.

        Other live loops retain ownership for later drainage. Prefer this method
        on each owning loop before destroying it; dead-loop sockets are best effort.
        An interrupted release (sync or async) keeps the client for a later
        close/aclose, which calls its public close again.
        Per-loop async clients accumulate until close/aclose releases them, so
        long-running callers should close the Transcriber.
        """
        self._closed = True
        try:
            await self._close_async_clients(asyncio.get_running_loop())
        finally:
            self.close()

    def __enter__(self) -> Transcriber:
        """Return this open instance; terminal instances cannot be re-entered."""
        self._ensure_open()
        return self

    async def __aenter__(self) -> Transcriber:
        """Return this open instance; terminal instances cannot be re-entered."""
        self._ensure_open()
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc_value: BaseException | None,
        traceback: _TracebackType | None,
    ) -> None:
        """Close on every exit without suppressing a body exception."""
        self.close()

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc_value: BaseException | None,
        traceback: _TracebackType | None,
    ) -> None:
        """Await closure on every exit without suppressing a body exception."""
        await self.aclose()

    def _client(self, async_: bool) -> Any:
        self._ensure_open()
        loop = asyncio.get_running_loop() if async_ else None
        if loop is not None and loop in self._async_clients:
            return self._async_clients[loop]
        if async_ or False not in self._clients:
            sdk = _load_sdk()
            try:
                ca_options: dict[str, Any] = {"ca_file": self._ca_file} if self._ca_file is not None else {}
                connect_options: dict[str, Any] = (
                    {"connect_timeout": min(self.connect_timeout, self.timeout)}
                    if self.connect_timeout is not None else {}
                )
                http = build_http_client(
                    timeout=self.timeout, proxies=self.proxies, async_=async_, **ca_options, **connect_options,
                )
                factory = sdk.AsyncOpenAI if async_ else sdk.OpenAI
                client = factory(
                    api_key=self._api_key if self._api_key is not None else "EMPTY",
                    base_url=self._base_url, max_retries=0,
                    timeout=self.timeout if self.connect_timeout is None else http.timeout, http_client=http,
                )
                attach_log_filters()
                if loop is not None:
                    self._async_clients[loop] = client
                else:
                    self._clients[False] = client
            except ModelWrappersError:
                raise
            except Exception as exc:
                raise ConfigurationError("Cannot construct audio transcription client") from exc
        return self._async_clients[loop] if loop is not None else self._clients[False]

    def _request(self, data: bytes, name: str, response_format: str) -> dict[str, Any]:
        request: dict[str, Any] = dict(
            model=self.model, file=(name, data), response_format=response_format, temperature=self.temperature,
        )
        if self.language is not None:
            request["language"] = self.language
        if self.prompt is not None:
            request["prompt"] = self.prompt
        return request

    def _decode(self, raw: Any, response_format: str) -> Transcription:
        text: str = raw.text
        status: int = raw.status_code
        if response_format == "text":
            return Transcription(text.strip(), None, None, [], None, 1)

        def malformed() -> MalformedResponse:
            return MalformedResponse(
                "Invalid audio transcription response", status_code=status,
                raw_text=redact_secret(text, self._api_key)[:1000],
            )

        try:
            payload = loads_strict_json(text)
        except ValueError:
            raise malformed() from None
        if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
            raise malformed()
        language = None
        duration = None
        segments: list[Segment] = []
        if response_format == "verbose_json":
            language = payload.get("language")
            if language is not None and not isinstance(language, str):
                raise malformed()
            value = payload.get("duration")
            if value is not None:
                if not _finite(value):
                    raise malformed()
                duration = float(value)
            items = payload.get("segments")
            if items is not None:
                if not isinstance(items, list):
                    raise malformed()
                for item in items:
                    if (not isinstance(item, dict) or not _finite(item.get("start"))
                            or not _finite(item.get("end")) or not isinstance(item.get("text"), str)):
                        raise malformed()
                    for field in ("id", "seek"):
                        number = item.get(field)
                        if number is not None and (not isinstance(number, int) or isinstance(number, bool)):
                            raise malformed()
                    segments.append(Segment(
                        float(item["start"]), float(item["end"]), item["text"], item.get("id"), item.get("seek"),
                    ))
        return Transcription(payload["text"].strip(), language, duration, segments, payload, 1)

    def _prepare(
        self, audio: bytes | str | os.PathLike[str] | Attachment, filename: str | None, temporary: ExitStack,
        cancelled: threading.Event | None = None,
    ) -> tuple[bytes, str, list[tuple[Path, int]]]:
        source: bytes | Path
        name = filename
        if isinstance(audio, Attachment):
            if audio.kind != "audio":
                raise ConfigurationError("Attachment kind must be audio")
            try:
                source = base64.b64decode(audio.data, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ConfigurationError("Invalid audio base64 data") from exc
        elif isinstance(audio, bytes):
            source = audio
        elif isinstance(audio, (str, os.PathLike)):
            source = Path(audio)
            if name is None:
                name = source.name
        else:
            raise ConfigurationError("Unsupported audio input")
        try:
            size = source.stat().st_size if isinstance(source, Path) else len(source)
        except (OSError, ValueError) as exc:
            raise ConfigurationError("Cannot read audio file") from exc
        if not size:
            raise ConfigurationError("Audio must not be empty")
        ext = os.path.splitext(name or "")[1].lower()
        upload_name = "audio" + ext if re.fullmatch(r"\.[a-z0-9]{1,8}", ext) else "audio"
        if size <= self.max_upload_bytes:
            data = _read(source) if isinstance(source, Path) else source
            if not data:
                raise ConfigurationError("Audio must not be empty")
            return data, upload_name, []
        directory = temporary.enter_context(tempfile.TemporaryDirectory())
        if not split_available():
            raise ConfigurationError("Audio exceeds upload limit; splitting requires modelrouter[audio]")
        chunks: list[tuple[Path, int]] = []
        try:
            iterator = split_pcm16(source, self.chunk_seconds)
            while cancelled is None or not cancelled.is_set():
                try:
                    data, samples = next(iterator)
                except StopIteration:
                    break
                path = Path(directory) / str(len(chunks))
                path.write_bytes(data)
                chunks.append((path, samples))
        except ConfigurationError:
            raise
        except Exception as exc:
            raise ConfigurationError("Cannot decode audio for splitting") from exc
        if not chunks:
            raise ConfigurationError("Audio splitting produced no chunks")
        return b"", upload_name, chunks

    @staticmethod
    def _merge(chunks: list[tuple[Transcription, int]], response_format: str) -> Transcription:
        from modelrouter.audio._merge import merge_transcriptions

        result = merge_transcriptions(chunks)
        if response_format == "verbose_json":
            return result
        return Transcription(result.text, None, None, [], None, result.chunks)

    def _send(self, data: bytes, name: str, response_format: str) -> Transcription:
        client = self._client(False)
        try:
            raw = client.audio.transcriptions.with_raw_response.create(**self._request(data, name, response_format))
            return self._decode(raw, response_format)
        except ModelWrappersError:
            raise
        except Exception as exc:
            raise map_sdk_error(exc, api_key=self._api_key) from exc

    async def _asend(self, data: bytes, name: str, response_format: str) -> Transcription:
        client = self._client(True)
        try:
            raw = await client.audio.transcriptions.with_raw_response.create(
                **self._request(data, name, response_format),
            )
            return self._decode(raw, response_format)
        except ModelWrappersError:
            raise
        except Exception as exc:
            raise map_sdk_error(exc, api_key=self._api_key) from exc

    def transcribe(
        self, audio: bytes | str | os.PathLike[str] | Attachment, *, filename: str | None = None,
        response_format: str = "json", on_chunk: Callable[[int, int], None] | None = None,
    ) -> Transcription:
        self._ensure_open()
        _format(response_format)
        self._client(False)
        with ExitStack() as temporary:
            data, name, chunks = self._prepare(audio, filename, temporary)
            if not chunks:
                return self._send(data, name, response_format)
            results = []
            for index, (path, samples) in enumerate(chunks, 1):
                data = _read(path)
                if on_chunk is not None:
                    on_chunk(index, len(chunks))
                results.append((self._send(data, "audio.wav", "verbose_json"), samples))
            return self._merge(results, response_format)

    async def atranscribe(
        self, audio: bytes | str | os.PathLike[str] | Attachment, *, filename: str | None = None,
        response_format: str = "json", on_chunk: Callable[[int, int], None] | None = None,
    ) -> Transcription:
        self._ensure_open()
        _format(response_format)
        self._client(True)
        temporary = ExitStack()
        cancelled = threading.Event()
        finished = threading.Event()

        def prepare() -> tuple[bytes, str, list[tuple[Path, int]]]:
            try:
                return self._prepare(audio, filename, temporary, cancelled)
            finally:
                finished.set()

        def cleanup() -> None:
            finished.wait()
            temporary.close()

        loop = asyncio.get_running_loop()
        # Submit before creating the cancellable waiter, so cancellation before
        # that task starts cannot prevent the worker's finally from running.
        worker = loop.run_in_executor(None, contextvars.copy_context().run, prepare)
        # A cancelled waiter must neither cancel queued executor work nor leave
        # an eventual decoder exception unobserved.
        worker.add_done_callback(lambda future: future.exception())

        async def wait_for_preparation() -> tuple[bytes, str, list[tuple[Path, int]]]:
            return await asyncio.shield(worker)

        preparation = asyncio.create_task(wait_for_preparation())
        try:
            try:
                data, name, chunks = await asyncio.shield(preparation)
            except asyncio.CancelledError:
                cancelled.set()
                try:
                    await _finish_task(preparation)
                except (Exception, asyncio.CancelledError):
                    pass
                raise
            if not chunks:
                return await self._asend(data, name, response_format)
            results = []
            for index, (path, samples) in enumerate(chunks, 1):
                data = await asyncio.to_thread(_read, path)
                if on_chunk is not None:
                    on_chunk(index, len(chunks))
                results.append((await self._asend(data, "audio.wav", "verbose_json"), samples))
            return self._merge(results, response_format)
        finally:
            # An executor future is not a task cancelled by asyncio.run teardown.
            # Shield it while draining; task cancellation says nothing about the
            # lifetime of the thread that may still be writing in this directory.
            await _finish_task(loop.run_in_executor(None, cleanup))
