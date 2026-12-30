"""Offline-composable, bounded asynchronous evaluation orchestration.

The core accepts injected targets; the optional profile adapter owns transport.
The output-token ceiling assumes providers honour the requested maximum.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import math
import os
import re
import shutil
import stat
import threading
import time
import tomllib
import wave
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast, runtime_checkable

from modelrouter.embeddings.prefixes import resolve_prefix
from modelrouter.endpoint import embedder_for, llm_for, transcriber_for
from modelrouter.evals import scorers
from modelrouter.evals.budget import EvalAbort, RequestBudget, TokenLedger
from modelrouter.evals.budget import predict_requests as predict_requests
from modelrouter.evals.manifest import (
    RUNNER_SCHEMA_VERSION,
    ManifestWriter,
    build_manifest,
    canonical_json,
    new_run_id,
    profile_content_sha256,
    remote_block,
    requests_block,
    utc_timestamp,
    validate_manifest,
)
from modelrouter.evals.model import (
    Case,
    CaseResult,
    EvalConfigError,
    Expected,
    Sampling,
    Score,
    Suite,
    Task,
    case_identity,
    freeze,
)
from modelrouter.evals.retention import ResultWriter, resolve_retention
from modelrouter.evals.scorers.judge import check_judge_config, judge_skipped, parse_judge_reply, render_judge_prompt
from modelrouter.evals.scorers.schema import check_schema_config, json_schema
from modelrouter.evals.scorers.subprocess_tests import UnitTestResult, score_unit_tests
from modelrouter.evals.security import (
    CHILD_ENV_BASE,
    DEFAULT_ALLOWED_ROOTS,
    ContainedResult,
    copy_fixture,
    create_run_directory,
    fixture_permissions,
    prepare_work_tree,
    read_validated,
    remove_work_tree,
    run_contained,
    suite_path,
    validate_path,
    validate_results_root,
    validate_suite_directory,
)
from modelrouter.evals.suite import load_suite, read_fixture
from modelrouter.exceptions import (
    BackendError,
    BackendNotAvailable,
    BackendTimeout,
    ModelWrappersError,
    OutputTruncatedError,
)
from modelrouter.generation.base import BackendCapabilities
from modelrouter.generation.streaming import StreamDelta
from modelrouter.profiles._schema import DEFAULT_CHUNK_SECONDS, DEFAULT_MAX_UPLOAD_BYTES
from modelrouter.profiles.resolve import DEFAULT_REQUEST_BATCH_SIZE, backend_params, call_params
from modelrouter.utils.health import probe_health

if TYPE_CHECKING:
    from modelrouter.generation.base import GenerationResult
    from modelrouter.profiles._schema import ModelProfile

MAX_PARALLEL = 4
RETRY_DELAYS_S = (2.0, 8.0)
JUDGE_MAX_NEW_TOKENS = 256
DEFAULT_CASE_TIMEOUT_S = 120.0


@dataclass(frozen=True)
class IdentityResult:
    ok: bool
    identity: Mapping[str, str]
    completion_tokens: int | None = None


class Target(Protocol):
    identity_max_new_tokens: int | None
    request_batch_size: int | None
    chunk_seconds: float | None
    max_upload_bytes: int | None

    async def identity(self, *, timeout_s: float) -> IdentityResult: ...
    async def generate(self, prompt: str, *, max_new_tokens: int, sampling: Sampling,
                       timeout_s: float) -> GenerationResult: ...
    async def embed_retrieval(self, query: str, documents: Sequence[str], *, timeout_s: float
                             ) -> tuple[Sequence[float], Sequence[Sequence[float]]]: ...
    async def transcribe(self, audio: bytes, *, filename: str, timeout_s: float) -> str: ...


@runtime_checkable
class StreamingTarget(Protocol):
    @property
    def supports_streaming(self) -> bool: ...

    def stream_generate(self, prompt: str, *, max_new_tokens: int, sampling: Sampling,
                        timeout_s: float) -> AsyncGenerator[StreamDelta]: ...


def _streaming(task: Task, category: str, supported: bool) -> tuple[bool, str | None]:
    if task.kind != 'prompt' or task.scorer is None or task.scorer.kind in ('wer', 'recall_at_k'):
        return False, None
    if task.stream is False or task.stream is None and category != 'performance':
        return False, 'not-streamed'
    if supported:
        return True, None
    if task.stream is True:
        raise EvalConfigError('streaming-unsupported')
    return False, 'streaming-unsupported'


def _generation_backend_class(backend: str) -> type[Any]:
    # Resolve declarations without constructing a facade or reading credentials.
    if backend == 'vllm':
        from modelrouter.generation._vllm import VLLMBackend
        return VLLMBackend
    if backend == 'openai':
        from modelrouter.generation._openai import OpenAIBackend
        return OpenAIBackend
    if backend == 'anthropic':
        from modelrouter.generation._anthropic import AnthropicBackend
        return AnthropicBackend
    raise ValueError(f'Unknown generation backend: {backend}')


class _ProfileTarget:
    identity_max_new_tokens: int | None = None

    def __init__(self, profile: ModelProfile, timeout_s: float, parallel: int) -> None:
        self.profile = profile
        if profile.endpoint.backend == 'anthropic':
            self.identity_max_new_tokens = 0
        self.endpoint = replace(profile.endpoint, request_retries=0,
                                timeout_seconds=min(profile.endpoint.timeout_seconds, timeout_s))
        self.params = backend_params(profile)
        self.request_batch_size = (self.params['embedding'].get('request_batch_size', DEFAULT_REQUEST_BATCH_SIZE)
                                   if 'embedding' in profile.modalities else None)
        self.chunk_seconds = (self.params['audio'].get('chunk_seconds', DEFAULT_CHUNK_SECONDS)
                              if 'audio' in profile.modalities else None)
        self.max_upload_bytes = (self.params['audio'].get('max_upload_bytes', DEFAULT_MAX_UPLOAD_BYTES)
                                 if 'audio' in profile.modalities else None)
        self._capacity = min(parallel, MAX_PARALLEL)
        self._slots = threading.BoundedSemaphore(self._capacity)
        self._lock = threading.Condition()
        self._backends: dict[str, list[Any]] = {}
        self._counts: dict[str, int] = {}
        self._closed = False
        self._close_tasks: set[asyncio.Task[None]] = set()

    async def _thread[T](self, call: Callable[[], T]) -> T:
        def bounded() -> T:
            # The worker owns the slot even after its async waiter times out.
            with self._slots:
                return call()
        return await asyncio.to_thread(bounded)

    def _backend(self, modality: str) -> Any:
        with self._lock:
            available = self._backends.setdefault(modality, [])
            while not self._closed and not available and self._counts.get(modality, 0) == self._capacity:
                self._lock.wait()
            if self._closed:
                raise RuntimeError('target closed')
            if available:
                return available.pop()
            self._counts[modality] = self._counts.get(modality, 0) + 1
        try:
            backend: Any
            params = dict(self.params[modality])
            if modality == 'generation':
                params['max_concurrency'] = 1
                backend = llm_for(self.endpoint, **params)
            elif modality == 'embedding':
                if self.endpoint.backend == 'vllm':
                    params['max_concurrency'] = 1
                backend = embedder_for(self.endpoint, **params)
            else:
                backend = transcriber_for(self.endpoint, **params)
            return backend
        except BaseException:
            with self._lock:
                self._counts[modality] -= 1
                self._lock.notify_all()
            raise

    def _release(self, modality: str, backend: Any) -> None:
        with self._lock:
            closed = self._closed
            if not closed:
                self._backends[modality].append(backend)
            self._lock.notify_all()
        if closed:
            backend.close()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            backends = [backend for available in self._backends.values() for backend in available]
            for available in self._backends.values():
                available.clear()
            self._lock.notify_all()
        failure = None
        for backend in backends:
            try:
                backend.close()
            except Exception as exc:
                if failure is None:
                    failure = exc
        if failure is not None:
            raise failure

    async def aclose(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            backends = [backend for available in self._backends.values() for backend in available]
            for available in self._backends.values():
                available.clear()
            self._lock.notify_all()
        async def close_all() -> None:
            failure = None
            for backend in backends:
                try:
                    await self._close_async_backend(backend)
                except Exception as exc:
                    if failure is None:
                        failure = exc
            if failure is not None:
                raise failure
        task = asyncio.create_task(close_all())
        self._retain_close_task(task)
        await asyncio.shield(task)

    def _retain_close_task(self, task: asyncio.Task[None]) -> None:
        self._close_tasks.add(task)
        def finished(done: asyncio.Task[None]) -> None:
            self._close_tasks.discard(done)
            if not done.cancelled():
                done.exception()
        task.add_done_callback(finished)

    def _schedule_async_close(self, backend: Any) -> None:
        self._retain_close_task(asyncio.create_task(self._close_async_backend(backend)))

    def _release_cancelled_worker(self, modality: str, backend: Any,
                                  loop: asyncio.AbstractEventLoop) -> None:
        with self._lock:
            closed = self._closed
            if not closed:
                self._backends[modality].append(backend)
            self._lock.notify_all()
        if closed:
            try:
                loop.call_soon_threadsafe(self._schedule_async_close, backend)
            except RuntimeError:
                backend.close()

    async def _close_async_backend(self, backend: Any) -> None:
        close = getattr(backend, 'aclose', None)
        if callable(close):
            await close()
        else:
            backend.close()

    async def _call(self, modality: str, asynchronous: str, synchronous: str,
                    *args: object, **kwargs: object) -> Any:
        loop = asyncio.get_running_loop()
        handoff = threading.Lock()
        cancelled = False
        lease: Any = None

        def dispatch() -> tuple[bool, Any]:
            nonlocal lease
            backend = self._backend(modality)
            if callable(getattr(backend, asynchronous, None)):
                with handoff:
                    if cancelled:
                        self._release_cancelled_worker(modality, backend, loop)
                        return False, None
                    lease = backend
                return True, backend
            try:
                return False, getattr(backend, synchronous)(*args, **kwargs)
            finally:
                self._release(modality, backend)

        pending = asyncio.create_task(self._thread(dispatch))
        try:
            is_async, value = await asyncio.shield(pending)
        except asyncio.CancelledError:
            # The worker may still be constructing a facade, even during loop
            # shutdown. Either side of the handoff returns an abandoned lease.
            with handoff:
                cancelled = True
                abandoned_lease = lease
                lease = None
            if abandoned_lease is not None:
                with self._lock:
                    closed = self._closed
                    if not closed:
                        self._backends[modality].append(abandoned_lease)
                    self._lock.notify_all()
                if closed:
                    self._schedule_async_close(abandoned_lease)
            def abandoned(done: asyncio.Task[tuple[bool, Any]]) -> None:
                if not done.cancelled():
                    done.exception()
            pending.add_done_callback(abandoned)
            raise
        if not is_async:
            return value
        try:
            return await getattr(value, asynchronous)(*args, **kwargs)
        finally:
            with self._lock:
                closed = self._closed
                if not closed:
                    self._backends[modality].append(value)
                self._lock.notify_all()
            if closed:
                await self._close_async_backend(value)

    async def identity(self, *, timeout_s: float) -> IdentityResult:
        if self.endpoint.backend == 'anthropic':
            from modelrouter.generation._anthropic import AnthropicBackend

            ep = replace(self.endpoint, timeout_seconds=min(self.endpoint.timeout_seconds, timeout_s))
            backend = AnthropicBackend(**ep.generation_kwargs(), max_concurrency=1)
            try:
                model = await backend.aretrieve_model()
                if model != self.profile.served_name:
                    return IdentityResult(False, {}, completion_tokens=0)
                return IdentityResult(True, {'model_reply_sha256': _sha(
                    json.dumps(sorted([model]), separators=(',', ':')).encode())}, completion_tokens=0)
            finally:
                await backend.aclose()

        def observe() -> IdentityResult:
            ep = replace(self.endpoint, timeout_seconds=min(self.endpoint.timeout_seconds, timeout_s))
            health = probe_health(**ep.health_kwargs())
            if not health.healthy or self.profile.served_name not in health.models:
                return IdentityResult(False, {})
            identity = {'model_reply_sha256': _sha(json.dumps(sorted(health.models),
                                                             separators=(',', ':')).encode())}
            for key in ('reported_server', 'reported_checkpoint'):
                value = getattr(health, key, None)
                if isinstance(value, str) and value:
                    identity[key] = value
            return IdentityResult(True, identity)
        return await self._thread(observe)

    async def generate(self, prompt: str, *, max_new_tokens: int, sampling: Sampling,
                       timeout_s: float) -> GenerationResult:
        # The committed LLM facade has no seed parameter. Do not pass an
        # unsupported keyword through its public boundary.
        params = call_params(self.profile, dict(max_new_tokens=max_new_tokens, temperature=sampling.temperature,
                                               top_p=None, top_k=None))
        return cast('GenerationResult', await self._call('generation', 'agenerate_detailed',
                                                         'generate_detailed', prompt, **params))

    @property
    def supports_streaming(self) -> bool:
        try:
            capabilities = _generation_backend_class(self.endpoint.backend).capabilities
            return isinstance(capabilities, BackendCapabilities) and capabilities.supports_streaming
        except Exception:
            return False

    async def stream_generate(self, prompt: str, *, max_new_tokens: int, sampling: Sampling,
                              timeout_s: float) -> AsyncGenerator[StreamDelta]:
        # Acquisition happens on iteration, and the slot outlives the iterator.
        while not self._slots.acquire(blocking=False):
            await asyncio.sleep(.001)
        pending = asyncio.create_task(asyncio.to_thread(self._backend, 'generation'))
        try:
            backend = await asyncio.shield(pending)
        except asyncio.CancelledError:
            loop = asyncio.get_running_loop()
            def abandoned(done: asyncio.Task[Any]) -> None:
                try:
                    if not done.cancelled() and done.exception() is None:
                        self._release_cancelled_worker('generation', done.result(), loop)
                finally:
                    self._slots.release()
            pending.add_done_callback(abandoned)
            raise
        except BaseException:
            self._slots.release()
            raise
        try:
            params = call_params(self.profile, dict(max_new_tokens=max_new_tokens,
                temperature=sampling.temperature, top_p=None, top_k=None))
            async with aclosing(backend.astream_detailed(prompt, **params)) as stream:
                async for delta in stream:
                    yield delta
        finally:
            try:
                with self._lock:
                    closed = self._closed
                    if not closed:
                        self._backends['generation'].append(backend)
                    self._lock.notify_all()
                if closed:
                    await self._close_async_backend(backend)
            finally:
                self._slots.release()

    async def embed_retrieval(self, query: str, documents: Sequence[str], *, timeout_s: float
                             ) -> tuple[Sequence[float], Sequence[Sequence[float]]]:
        embedding = self.profile.behaviour.embedding
        query_prefix = resolve_prefix('query', family=embedding.family, prefixes=embedding.prefixes)
        document_prefix = resolve_prefix('document', family=embedding.family, prefixes=embedding.prefixes)
        inputs = [query_prefix + query, *(document_prefix + document for document in documents)]
        vectors = await self._call('embedding', 'abatch_embed', 'batch_embed', inputs, task='raw')
        return (vectors[0], vectors[1:]) if vectors else ([], [])

    async def transcribe(self, audio: bytes, *, filename: str, timeout_s: float) -> str:
        result = await self._call('audio', 'atranscribe', 'transcribe', audio, filename=filename)
        return cast(str, result.text)


def _check_backend_call_params(profile: ModelProfile, suite: Suite) -> None:
    if profile.endpoint.backend != 'anthropic':
        return
    from modelrouter.exceptions import ConfigurationError
    from modelrouter.generation._anthropic import thinking_options
    from modelrouter.generation.base import resolve_thinking_config, unsupported_thinking_fields

    for task in suite.tasks:
        if task.kind != 'prompt':
            continue
        assert task.sampling is not None
        params = call_params(profile, dict(max_new_tokens=task.max_new_tokens,
                                          temperature=task.sampling.temperature, top_p=None, top_k=None))
        rule = 'backend-call-params'
        for name, default in (('temperature', 0.7), ('top_p', 0.95), ('top_k', 40)):
            value = params.get(name)
            if value is not None and value != default:
                raise EvalConfigError(rule)
        if params.get('json_mode'):
            raise EvalConfigError(rule)
        if params.get('output_schema') is not None:
            raise EvalConfigError(rule)
        config, _ = resolve_thinking_config(params.get('thinking_config'), params.get('thinking'))
        if config is not None:
            if unsupported_thinking_fields(
                config, allowed=frozenset({'enabled', 'effort', 'budget_tokens', 'include_reasoning'}),
            ):
                raise EvalConfigError(rule)
            disabled = config.enabled is False or config.budget_tokens == 0 or config.effort == 'none'
            if config.requested and not disabled:
                try:
                    thinking_options(profile.served_name, config, params['max_new_tokens'])
                except ConfigurationError:
                    raise EvalConfigError(rule) from None


def profile_target(profile: ModelProfile, *, timeout_s: float, parallel: int) -> _ProfileTarget:
    """Construct lazy, retry-free transports without reading credentials here."""
    if profile.endpoint.backend not in ('vllm', 'openai') and not (
        profile.endpoint.backend == 'anthropic' and profile.eligibility.remote_authorised
    ):
        raise EvalConfigError(f'backend-{profile.endpoint.backend}')
    if (type(parallel) is not int or parallel < 1 or isinstance(timeout_s, bool)
            or not isinstance(timeout_s, (int, float)) or not math.isfinite(timeout_s) or timeout_s <= 0):
        raise EvalConfigError('target-arguments')
    return _ProfileTarget(profile, timeout_s, parallel)


@dataclass(frozen=True)
class RunConfig:
    suite_dir: Path
    results_root: Path
    run_name: str
    allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS
    retries: int = 1
    parallel: int = 1
    threshold: float = 1.0
    case_timeout_s: float = DEFAULT_CASE_TIMEOUT_S
    audits_dir: Path | None = None
    recorded_decision: Path | None = None
    remote_decision: Path | None = None
    max_remote_requests: int | None = None
    max_remote_output_tokens: int | None = None
    commit: str | None = None


@dataclass(frozen=True)
class TaskOutcome:
    gated: bool
    passes: int
    total: int
    rate: float
    agreement: float | None
    skipped: int
    errors: int


@dataclass(frozen=True)
class RunOutcome:
    exit_code: int
    verdict: Literal['PASS', 'FAIL'] | None = None
    run_dir: Path | None = None
    aborted_reason: str | None = None
    message: str = ''
    tasks: Mapping[str, TaskOutcome] = field(default_factory=dict)


class GuardRefused(EvalConfigError):
    exit_code = 3

    def __init__(self, guard: Literal['CB-2', 'CB-3']) -> None:
        self.guard = guard
        super().__init__(guard)


def _now() -> datetime:
    return datetime.now(UTC)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(path: Path, directory: Path) -> bytes:
    return read_validated(validate_path(path, suite_dir=directory, allowed_roots=()))


def _decision(path: Path | None, directory: Path | None, *, remote: bool = False) -> str:
    if path is None or directory is None:
        raise ValueError('decision')
    validate_path(directory, allowed_roots=(directory,), directory=True)
    data = read_validated(validate_path(path, allowed_roots=(directory,)))
    if remote and re.search(r'\bMAINTAINER-GATE-REMOTE-RUN-[1-9][0-9]*\b', data.decode('utf-8')) is None:
        raise ValueError('decision')
    return _sha(data)


def _valid_sha(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


def _valid_identity(identity: Mapping[str, str]) -> bool:
    # Keep these rules aligned with validate_manifest's identity block.
    return (isinstance(identity, Mapping)
            and set(identity) <= {'model_reply_sha256', 'reported_checkpoint', 'reported_server'}
            and all(isinstance(v, str) and v for v in identity.values())
            and ('model_reply_sha256' not in identity or _valid_sha(identity['model_reply_sha256'])))


def _guards(config: RunConfig, profile: ModelProfile, judge: ModelProfile | None,
            declared: Mapping[str, object], fixtures: Sequence[Mapping[str, object]]) -> str | None:
    remote = profile.eligibility.remote_authorised
    guard: Literal['CB-2', 'CB-3'] = 'CB-3' if remote else 'CB-2'
    try:
        if judge is not None and (not judge.eligibility.served_on_host
                                  or judge.eligibility.freeze_status != 'served'
                                  or judge.eligibility.remote_authorised):
            raise ValueError
        if any(f.get('synthetic') is not True for f in fixtures):
            raise ValueError
        if remote:
            digest = _decision(config.remote_decision, config.audits_dir, remote=True)
            if (profile.endpoint.key_file is None or config.recorded_decision is not None
                    or declared.get('task_class') != 'agentic'
                    or any(f.get('unprotected') is not True for f in fixtures)):
                raise ValueError
            for cap in (config.max_remote_requests, config.max_remote_output_tokens):
                if type(cap) is not int or cap <= 0:
                    raise ValueError
            return digest
        if not profile.eligibility.served_on_host or profile.eligibility.freeze_status != 'served':
            raise ValueError
        if config.recorded_decision is not None:
            _decision(config.recorded_decision, config.audits_dir)
        elif declared.get('task_class') != 'agentic':
            raise ValueError
    except (ValueError, OSError, EvalConfigError):
        raise GuardRefused(guard) from None
    return None


@dataclass(frozen=True)
class _Input:
    prompt: str
    audio: bytes = b''
    filename: str = ''
    query: str = ''
    documents: tuple[str, ...] = ()
    ids: tuple[str, ...] = ()


def _inputs(suite: Suite, config: RunConfig, target: Target | _ReplayLimits) -> dict[str, _Input]:
    fixtures = {f.id: read_fixture(f, suite_dir=config.suite_dir, allowed_roots=config.allowed_roots)
                for f in suite.fixtures}
    result = {}
    for task in suite.tasks:
        if task.kind == 'subprocess':
            continue
        assert task.scorer is not None and task.prompt_template is not None
        data = fixtures.get(task.fixture or '')
        prompt = task.prompt_template
        kind = task.scorer.kind
        try:
            if kind == 'wer':
                if data is None:
                    raise ValueError
                with wave.open(io.BytesIO(data), 'rb') as audio:
                    duration = audio.getnframes() / audio.getframerate()
                if (target.chunk_seconds is not None and duration > target.chunk_seconds
                        or target.max_upload_bytes is not None and len(data) > target.max_upload_bytes):
                    raise ValueError
                filename = next(f.path.name for f in suite.fixtures if f.id == task.fixture)
                result[task.id] = _Input(prompt, audio=data, filename=filename)
            elif kind == 'recall_at_k':
                payload = json.loads(data or b'')
                if not isinstance(payload, dict) or not isinstance(payload.get('query'), str):
                    raise ValueError
                docs = payload.get('documents')
                if not isinstance(docs, list) or not docs:
                    raise ValueError
                if any(not isinstance(d, dict) or not isinstance(d.get('id'), str)
                       or not isinstance(d.get('text'), str) for d in docs):
                    raise ValueError
                ids = tuple(d['id'] for d in docs)
                if any(not identifier for identifier in ids) or len(set(ids)) != len(ids):
                    raise ValueError
                if target.request_batch_size is not None and len(docs) + 1 > target.request_batch_size:
                    raise ValueError
                result[task.id] = _Input(prompt, query=payload['query'], ids=ids,
                                         documents=tuple(d['text'] for d in docs))
            else:
                if '{fixture}' in prompt:
                    if data is None:
                        raise ValueError
                    prompt = prompt.replace('{fixture}', data.decode('utf-8'))
                result[task.id] = _Input(prompt)
        except (ValueError, wave.Error, EOFError, ZeroDivisionError):
            raise EvalConfigError('operation-fixture') from None
    return result


def _rank(vectors: tuple[Sequence[float], Sequence[Sequence[float]]], ids: tuple[str, ...]) -> list[str]:
    query, documents = vectors
    if not query or len(documents) != len(ids) or any(len(d) != len(query) for d in documents):
        raise ValueError('embedding-shape')
    norms = [math.sqrt(sum(v * v for v in vector)) for vector in (query, *documents)]
    if any(n == 0 or not math.isfinite(n) for n in norms):
        raise ValueError('embedding-norm')
    similarities = [sum(a * b for a, b in zip(query, d, strict=True)) / (norms[0] * norms[i + 1])
                    for i, d in enumerate(documents)]
    return [ids[i] for i in sorted(range(len(ids)), key=lambda i: -similarities[i])]


class _Stopped(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason


class _WorkTrees:
    def __init__(self, config: RunConfig, suite: Suite, run_dir: Path) -> None:
        self.config, self.suite, self.run_dir = config, suite, run_dir
        self.tree_modes: dict[Path, tuple[int, int]] = {}
        self.remember(run_dir.parent)
        self.remember(run_dir)

    def remember(self, path: Path) -> None:
        info = path.lstat()
        self.tree_modes.setdefault(path, (info.st_mode, info.st_uid))

    def subprocess(self, task: Task, case_id: str) -> tuple[Score, ContainedResult | None]:
        assert task.subprocess is not None
        spec = task.subprocess
        case_dir = self.run_dir / 'cases' / case_id
        evidence = None
        try:
            work = prepare_work_tree(self.run_dir, case_id)
            try:
                self.remember(case_dir.parent)
                self.remember(case_dir)
                if task.fixture:
                    fixture = next(f for f in self.suite.fixtures if f.id == task.fixture)
                    copy_fixture(fixture, work_dir=work, suite_dir=self.config.suite_dir,
                                 allowed_roots=self.config.allowed_roots)
                with fixture_permissions(work):
                    evidence = run_contained(spec.argv, cwd=work, limits=self.suite.limits,
                                             timeout_s=min(task.timeout_s, self.config.case_timeout_s),
                                             env={**CHILD_ENV_BASE, **spec.env})
            finally:
                self.cleanup(case_dir)
        except OSError:
            return Score(0.0, 'error', status='error', reason='cleanup-failure',
                         details={'leftover': str(case_dir.relative_to(self.run_dir))}), evidence
        if not evidence.reaped:
            return Score(0.0, 'error', status='error', reason='reap_failed'), evidence
        expect = spec.expect
        stdout = evidence.stdout.decode('utf-8', errors='replace')
        stderr = evidence.stderr.decode('utf-8', errors='replace')
        reason = evidence.termination or (
            'nonzero-exit' if evidence.exit_code != expect.exit_code else
            'stdout-regex' if expect.stdout_regex is not None and re.search(expect.stdout_regex, stdout) is None else
            'stderr-regex' if expect.stderr_regex is not None and re.search(expect.stderr_regex, stderr) is None else
            '')
        if not reason and expect.stdout_json_schema is not None:
            try:
                schema_score = json_schema(Expected(json_schema=expect.stdout_json_schema),
                                           evidence.stdout.decode('utf-8'))
                if schema_score.value != 1.0:
                    reason = 'stdout-schema'
            except UnicodeError:
                reason = 'stdout-schema'
            except EvalConfigError:
                return Score(0.0, 'error', status='error', reason='scorer-config'), evidence
        return Score(0.0 if reason else 1.0, 'fail' if reason else 'pass', reason=reason), evidence

    def executed(self, task: Task, case_id: str, output: object) -> tuple[Score, UnitTestResult | None]:
        case_dir = self.run_dir / 'cases' / case_id
        evidence = None
        try:
            self.remember(self.run_dir.parent)
            self.remember(self.run_dir)
            work = prepare_work_tree(self.run_dir, case_id)
            try:
                self.remember(case_dir.parent)
                self.remember(case_dir)
                if task.fixture:
                    fixture = next(f for f in self.suite.fixtures if f.id == task.fixture)
                    copy_fixture(fixture, work_dir=work, suite_dir=self.config.suite_dir,
                                 allowed_roots=self.config.allowed_roots)
                assert task.expected is not None
                evidence = score_unit_tests(task.expected, output, work_dir=work, audit_path=case_dir / 'audit.jsonl',
                                            limits=self.suite.limits, category=self.suite.category,
                                            timeout_s=min(task.timeout_s, self.config.case_timeout_s))
            finally:
                self.cleanup(case_dir)
            return evidence.score, evidence
        except OSError:
            return Score(0.0, 'error', status='error', reason='cleanup-failure',
                         details={'leftover': str(case_dir.relative_to(self.run_dir))}), evidence

    def cleanup(self, case_dir: Path) -> None:
        for path in (self.run_dir.parent, self.run_dir, case_dir.parent, case_dir):
            info = path.lstat()
            if (info.st_mode, info.st_uid) != self.tree_modes[path]:
                raise OSError('tree-changed')
        # Refuse suspicious leftovers without repairing modes or unlinking
        # foreign-owned/multi-linked files. Never follow solution symlinks.
        def walk_error(error: OSError) -> None:
            raise error
        for directory, directories, files in os.walk(case_dir, onerror=walk_error, followlinks=False):
            for name in (*directories, *files):
                info = (Path(directory) / name).lstat()
                if info.st_uid != os.geteuid() or stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
                    raise OSError('unsafe-leftover')
        shutil.rmtree(case_dir)


@dataclass
class _StreamTiming:
    streamed: bool = False
    ttft_ms: int | None = None
    ttft_reason: str | None = 'error-before-first-token'
    ttfr_ms: int | None = None
    n_text_deltas: int = 0
    n_reasoning_deltas: int = 0
    latency_ms: int | None = None
    completion_tokens: int | None = None
    offsets: list[int] = field(default_factory=list)


class _Run(_WorkTrees):
    def __init__(self, config: RunConfig, suite: Suite, profile: ModelProfile | None, target: Target | None,
                 judge_target: Target | None, run_dir: Path, inputs: dict[str, _Input], budget: RequestBudget,
                 ledger: TokenLedger | None, sleep: Callable[[float], Awaitable[object]],
                 perf: Callable[[], int], streaming: dict[str, tuple[bool, str | None]]) -> None:
        self.config, self.suite, self.profile = config, suite, profile
        self.target, self.judge_target, self.run_dir = target, judge_target, run_dir
        self.inputs, self.budget, self.ledger = inputs, budget, ledger
        self.sleep, self.perf = sleep, perf
        self.streaming = streaming
        self.slots = asyncio.Semaphore(min(config.parallel, MAX_PARALLEL))
        self.code_slots = asyncio.Semaphore(min(config.parallel, MAX_PARALLEL))
        self.aborted: str | None = None
        self.scorer_config_error = False
        self.judge_available = True
        self.tree_modes: dict[Path, tuple[int, int]] = {}
        self.remember(run_dir.parent)
        self.remember(run_dir)

    def abort(self, reason: str) -> None:
        if self.aborted is None:
            self.aborted = reason

    async def send[T](self, kind: str, call: Callable[[], Awaitable[T]], *, timeout: float,
                      tokens: int | None, request_id: str, retry: bool = False,
                      stream_timing: _StreamTiming | None = None) -> T:
        async with self.slots:
            if self.aborted:
                raise _Stopped(self.aborted)
            reservation = None
            sent = False
            completion = None
            try:
                if self.ledger is not None and tokens is not None:
                    reservation = self.ledger.reserve(tokens)
                self.budget.reserve(kind, retry=retry)
                if reservation is not None:
                    reservation.mark_sent()
                sent = True
                async with asyncio.timeout(timeout):
                    response = await call()
                if isinstance(response, IdentityResult):
                    completion = response.completion_tokens
                else:
                    usage = getattr(response, 'usage', None)
                    completion = getattr(usage, 'completion_tokens', None)
                return response
            except EvalAbort as exc:
                self.abort(exc.reason)
                raise _Stopped(exc.reason) from None
            except OutputTruncatedError as exc:
                completion = exc.usage.completion_tokens if exc.usage is not None else None
                raise
            finally:
                if reservation is not None:
                    try:
                        if sent:
                            reservation.settle(completion if stream_timing is None else stream_timing.completion_tokens,
                                               request_id=request_id)
                    finally:
                        reservation.close()
                    assert self.ledger is not None
                    if self.ledger.snapshot()['cap_breached']:
                        self.abort('cap-breached')

    async def stream_operation(self, task: Task, timing: _StreamTiming) -> GenerationResult:
        assert isinstance(self.target, StreamingTarget)
        assert task.max_new_tokens is not None and task.sampling is not None
        iterator = self.target.stream_generate(self.inputs[task.id].prompt,
            max_new_tokens=task.max_new_tokens, sampling=task.sampling,
            timeout_s=min(task.timeout_s, self.config.case_timeout_s))
        async with aclosing(iterator):
            timing.streamed = True
            started = self.perf()
            try:
                while True:
                    delta = await anext(iterator)
                    if delta.kind == 'text':
                        offset = (self.perf() - started) // 1_000_000
                        timing.offsets.append(offset)
                        timing.n_text_deltas += 1
                        if timing.ttft_ms is None:
                            timing.ttft_ms, timing.ttft_reason = offset, None
                    elif delta.kind == 'reasoning':
                        timing.n_reasoning_deltas += 1
                        if timing.ttfr_ms is None:
                            timing.ttfr_ms = (self.perf() - started) // 1_000_000
                    elif delta.kind == 'usage':
                        assert delta.usage is not None
                        timing.completion_tokens = delta.usage.completion_tokens
                    elif delta.kind == 'finish':
                        assert delta.result is not None
                        if timing.ttft_ms is None:
                            timing.ttft_reason = 'no-text-delta'
                        return delta.result
            except StopAsyncIteration:
                raise BackendError('Stream ended without finish') from None
            except OutputTruncatedError:
                if timing.ttft_ms is None:
                    timing.ttft_reason = 'no-text-delta'
                raise
            except asyncio.CancelledError:
                if timing.ttft_ms is None:
                    timing.ttft_reason = 'case-timeout'
                raise
            finally:
                timing.latency_ms = (self.perf() - started) // 1_000_000

    async def operation(self, task: Task) -> object:
        assert self.target is not None
        source = self.inputs[task.id]
        timeout = min(task.timeout_s, self.config.case_timeout_s)
        assert task.scorer is not None and task.max_new_tokens is not None and task.sampling is not None
        if task.scorer.kind == 'wer':
            return await self.target.transcribe(source.audio, filename=source.filename, timeout_s=timeout)
        if task.scorer.kind == 'recall_at_k':
            return await self.target.embed_retrieval(source.query, source.documents, timeout_s=timeout)
        return await self.target.generate(source.prompt, max_new_tokens=task.max_new_tokens,
                                          sampling=task.sampling, timeout_s=timeout)

    async def case(self, task: Task, repeat: int, writer: ResultWriter) -> CaseResult:
        case = case_identity(self.suite.id, task.id, repeat, task.fixture)
        if task.kind == 'subprocess':
            return await self.subprocess_case(task, case, writer)
        assert self.profile is not None
        started = self.perf()
        attempts = judge_attempts = 0
        delays: list[int] = []
        output: object = None
        reply: str | None = None
        error = None
        truncated = False
        usage = None
        evidence = None
        score: Score | None = None
        assert task.scorer is not None and task.expected is not None
        timeout = min(task.timeout_s, self.config.case_timeout_s)
        generation = task.scorer.kind not in ('wer', 'recall_at_k')
        stream, null_reason = self.streaming[task.id]
        timing = _StreamTiming(ttft_reason=null_reason or ('error-before-first-token' if generation else None))
        try:
            for attempt in range(self.config.retries + 1):
                try:
                    attempt_timing = _StreamTiming()
                    async def call(current: _StreamTiming = attempt_timing) -> object:
                        nonlocal attempts, timing
                        attempts += 1
                        if stream:
                            timing = current
                            return await self.stream_operation(task, timing)
                        return await self.operation(task)
                    response = await self.send('target', call, timeout=timeout,
                                               tokens=task.max_new_tokens if generation else None,
                                               request_id=f'{case.id}:{attempt + 1}', retry=attempt > 0,
                                               stream_timing=attempt_timing if stream else None)
                    if generation:
                        generated = cast('GenerationResult', response)
                        output = generated.text
                        usage = generated.usage
                    elif task.scorer.kind == 'recall_at_k':
                        output = _rank(cast(tuple[Sequence[float], Sequence[Sequence[float]]], response),
                                       self.inputs[task.id].ids)
                    else:
                        output = response
                    break
                except OutputTruncatedError as exc:
                    truncated = True
                    output, usage, error = exc.result.text, exc.usage, 'OutputTruncatedError'
                    break
                except (BackendNotAvailable, BackendTimeout, TimeoutError) as exc:
                    if attempt == self.config.retries:
                        if isinstance(exc, BackendNotAvailable):
                            self.abort('endpoint-unavailable')
                        raise
                    delays.append(int(RETRY_DELAYS_S[attempt] * 1000))
                    await self.sleep(RETRY_DELAYS_S[attempt])
            if task.scorer.kind == 'judge':
                if not isinstance(output, str):
                    score = Score(0.0, 'fail', deterministic=False, reason='output_type')
                elif not self.judge_available:
                    score = judge_skipped('judge_unavailable')
                else:
                    assert self.suite.judge is not None and self.judge_target is not None
                    judge_prompt = render_judge_prompt(self.suite.judge, output=output,
                                                       rubric=task.expected.rubric or '',
                                                       prompt=self.inputs[task.id].prompt)
                    for attempt in range(self.config.retries + 1):
                        try:
                            async def judge_call() -> GenerationResult:
                                nonlocal judge_attempts
                                judge_attempts += 1
                                assert self.judge_target is not None
                                return await self.judge_target.generate(judge_prompt,
                                    max_new_tokens=JUDGE_MAX_NEW_TOKENS, sampling=Sampling(), timeout_s=timeout)
                            judged = await self.send('judge', judge_call, timeout=timeout, tokens=None,
                                                      request_id=f'{case.id}:judge:{attempt + 1}', retry=attempt > 0)
                            reply = judged.text
                            score = parse_judge_reply(reply)
                            break
                        except _Stopped as exc:
                            if exc.reason != 'budget':
                                raise
                            score = judge_skipped('budget')
                            break
                        except (BackendNotAvailable, BackendTimeout, TimeoutError):
                            if attempt < self.config.retries:
                                delays.append(int(RETRY_DELAYS_S[attempt] * 1000))
                                await self.sleep(RETRY_DELAYS_S[attempt])
                                continue
                            score = parse_judge_reply('')
                        except Exception:
                            score = parse_judge_reply('')
                            break
            elif task.scorer.kind == 'unit_tests':
                try:
                    async with self.code_slots:
                        score, evidence = await asyncio.to_thread(self.executed, task, case.id, output)
                except Exception as exc:
                    error = type(exc).__name__
                    score = Score(0.0, 'error', status='error', reason=error)
                assert score is not None
                if score.reason == 'cleanup-failure':
                    self.abort('cleanup-failure')
            else:
                try:
                    score = scorers.score(task.scorer, task.expected, output)
                except EvalConfigError:
                    self.scorer_config_error = True
                    error = 'scorer-config'
                    score = Score(0.0, 'error', status='error', reason=error)
                    self.abort(error)
        except _Stopped as exc:
            score = Score(0.0, 'skipped', status='skipped', reason=exc.reason)
        except (ModelWrappersError, TimeoutError, ValueError) as exc:
            reason = ('endpoint-unavailable' if isinstance(exc, BackendNotAvailable) else
                      'timeout' if isinstance(exc, (BackendTimeout, TimeoutError)) else type(exc).__name__)
            error = reason
            score = Score(0.0, 'error', status='error', reason=reason)
        assert score is not None
        result = CaseResult(case, scorers.case_verdict(score), score.reason, output=freeze(output), score=score,
                            truncated=truncated,
                            streamed=timing.streamed, ttft_ms=timing.ttft_ms, ttft_reason=timing.ttft_reason,
                            ttfr_ms=timing.ttfr_ms, n_text_deltas=timing.n_text_deltas,
                            n_reasoning_deltas=timing.n_reasoning_deltas,
                            latency_ms=(timing.latency_ms if timing.streamed else
                                        max(0, (self.perf() - started) // 1_000_000)),
                            usage=None if usage is None else {'prompt_tokens': usage.prompt_tokens,
                                'completion_tokens': usage.completion_tokens, 'total_tokens': usage.total_tokens},
                            error=error, attempts=attempts, judge_attempts=judge_attempts,
                            retry_delays_ms=tuple(delays), model=self.profile.served_name, profile=self.profile.name,
                            exit_code=evidence.exit_code if evidence else None,
                            duration_ms=evidence.duration_ms if evidence else None,
                            stdout_sha256=evidence.stdout_sha256 if evidence else None,
                            stderr_sha256=evidence.stderr_sha256 if evidence else None)
        writer.write_case(result)
        retained = {'output': output}
        if task.scorer.kind == 'judge':
            retained['judge_reply'] = reply
        writer.write_output(case.id, response=retained, stdout=evidence.stdout if evidence else None,
                            stderr=evidence.stderr if evidence else None,
                            delta_offsets_ms=timing.offsets if timing.streamed else None)
        return result

    async def subprocess_case(self, task: Task, case: Case, writer: ResultWriter) -> CaseResult:
        evidence = None
        async with self.code_slots:
            if self.aborted:
                score = Score(0.0, 'skipped', status='skipped', reason=self.aborted)
            else:
                try:
                    score, evidence = await asyncio.to_thread(self.subprocess, task, case.id)
                except Exception as exc:
                    score = Score(0.0, 'error', status='error', reason=type(exc).__name__)
                if score.reason == 'scorer-config':
                    self.scorer_config_error = True
                    self.abort(score.reason)
                if score.reason in ('cleanup-failure', 'reap_failed'):
                    self.abort(score.reason)
        result = CaseResult(case, scorers.case_verdict(score), score.reason, score=score,
                            error=score.reason if score.status == 'error' else None,
                            exit_code=evidence.exit_code if evidence else None,
                            duration_ms=evidence.duration_ms if evidence else None,
                            stdout_sha256=_sha(evidence.stdout) if evidence else None,
                            stderr_sha256=_sha(evidence.stderr) if evidence else None,
                            truncated=bool(evidence and (evidence.stdout_truncated or evidence.stderr_truncated)))
        writer.write_case(result)
        writer.write_output(case.id, stdout=evidence.stdout if evidence else None,
                            stderr=evidence.stderr if evidence else None)
        return result


def _table(suite: Suite, results: Sequence[CaseResult]) -> dict[str, TaskOutcome]:
    table = {}
    for task in suite.tasks:
        cases = [c for c in results if c.case.task_id == task.id]
        passes = sum(c.verdict == 'pass' for c in cases)
        gated = task.kind == 'subprocess' or (
            task.scorer is not None and scorers.gates(task.scorer, judge_gates=suite.judge_gates))
        table[task.id] = TaskOutcome(gated, passes,
            len(cases), passes / len(cases) if cases else 0.0,
            scorers.agreement(c.score for c in cases if c.score is not None),
            sum(c.verdict == 'skipped' for c in cases), sum(c.verdict == 'error' for c in cases))
    return table


@dataclass(frozen=True)
class _SuitePreflight:
    directory: Path
    suite_bytes: bytes
    fixture_bytes: bytes
    task_bytes: list[bytes]
    declared: dict[str, Any]
    fixture_data: Any
    tasks: list[dict[str, Any]]

    @property
    def requires_model(self) -> bool:
        return any(t.get('kind', 'prompt') == 'prompt' for t in self.tasks)


def read_suite_preflight(suite_dir: Path) -> _SuitePreflight:
    """Read the runner's suite declarations without creating or cleaning any files."""
    directory = validate_suite_directory(suite_dir)
    suite_bytes = _read(directory / 'suite.toml', directory)
    declared = tomllib.loads(suite_bytes.decode('utf-8'))
    fixture_bytes = _read(directory / 'fixtures.toml', directory)
    fixture_data = tomllib.loads(fixture_bytes.decode('utf-8')).get('fixture', [])
    names = declared.get('tasks')
    if not isinstance(names, list) or not names or any(not isinstance(n, str) for n in names):
        raise EvalConfigError('suite')
    task_bytes = []
    for name in names:
        if Path(name).is_absolute():
            raise EvalConfigError('suite')
        task_bytes.append(_read(suite_path(directory, name), directory))
    tasks = [tomllib.loads(data.decode('utf-8')) for data in task_bytes]
    return _SuitePreflight(directory, suite_bytes, fixture_bytes, task_bytes, declared, fixture_data, tasks)


async def run_suite(config: RunConfig, *, profile: ModelProfile | None = None, target: Target | None = None,
                    judge_profile: ModelProfile | None = None, judge_target: Target | None = None,
                    sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
                    clock: Callable[[], datetime] = _now,
                    perf_counter_ns: Callable[[], int] = time.perf_counter_ns) -> RunOutcome:
    run_dir = None
    rule = 'run-arguments'
    try:
        if (type(config.retries) is not int or not 0 <= config.retries <= 2
                or type(config.parallel) is not int or config.parallel < 1
                or isinstance(config.threshold, bool) or not isinstance(config.threshold, (int, float))
                or not 0 <= config.threshold <= 1
                or not isinstance(config.run_name, str) or not config.run_name
                or isinstance(config.case_timeout_s, bool) or not isinstance(config.case_timeout_s, (int, float))
                or not math.isfinite(config.case_timeout_s) or config.case_timeout_s <= 0):
            raise EvalConfigError(rule)
        rule = 'suite'
        preflight = read_suite_preflight(config.suite_dir)
        directory, declared, fixture_data = preflight.directory, preflight.declared, preflight.fixture_data
        suite_bytes, fixture_bytes, task_bytes = preflight.suite_bytes, preflight.fixture_bytes, preflight.task_bytes
        tasks, requires_model = preflight.tasks, preflight.requires_model
        if requires_model and (profile is None or target is None):
            rule = 'profile'
            raise EvalConfigError(rule)
        judged = any(t.get('scorer', {}).get('kind') == 'judge' for t in tasks)
        if judged and not declared.get('judge'):
            raise EvalConfigError(rule)
        if not declared.get('judge_gates', False) and all(t.get('scorer', {}).get('kind') == 'judge' for t in tasks):
            raise EvalConfigError(rule)
        judge_spec = declared.get('judge')
        if judged and (judge_profile is None or judge_target is None):
            raise EvalConfigError(rule)
        if (judge_spec and judge_spec.get('profile') is not None
                and (judge_profile is None or judge_spec['profile'] != judge_profile.name)):
            raise EvalConfigError(rule)
        decision_hash = None
        if requires_model:
            assert profile is not None
            decision_hash = _guards(config, profile, judge_profile, declared, fixture_data)
        else:
            profile, target = None, None
        rule = 'results-root'
        validate_results_root(config.results_root, allowed_roots=config.allowed_roots)
        rule = 'fixture-paths'
        suite = load_suite(directory, allowed_roots=config.allowed_roots)
        rule = 'scorer-config'
        _check_scorer_config(suite)
        rule = 'backend-call-params'
        if suite.requires_model:
            assert profile is not None
            _check_backend_call_params(profile, suite)
        rule = 'streaming-unsupported'
        supported = isinstance(target, StreamingTarget) and target.supports_streaming
        streaming = {task.id: _streaming(task, suite.category, supported) for task in suite.tasks}
        rule = 'retention'
        retention = resolve_retention(suite.retention, config.results_root, allowed_roots=config.allowed_roots)
        rule = 'run-directory'
        run_dir = create_run_directory(config.results_root, config.run_name, allowed_roots=config.allowed_roots)
        rule = 'operation-fixture'
        inputs = _inputs(suite, config, target if target is not None else _ReplayLimits())
    except GuardRefused as exc:
        return RunOutcome(3, run_dir=run_dir, message=exc.guard)
    except (EvalConfigError, OSError, ValueError, TypeError, AttributeError):
        if rule == 'profile':
            raise EvalConfigError('profile') from None
        return RunOutcome(2, run_dir=run_dir, message=rule)

    remote = profile is not None and profile.eligibility.remote_authorised
    limit = predict_requests(suite, retries=config.retries).total
    budget = RequestBudget(min(limit, cast(int, config.max_remote_requests)) if remote else limit)
    ledger = TokenLedger(cast(int, config.max_remote_output_tokens)) if remote else None
    state = _Run(config, suite, profile, target, judge_target, run_dir, inputs, budget, ledger, sleep,
                 perf_counter_ns, streaming)

    def remote_snapshot() -> dict[str, object] | None:
        if ledger is None:
            return None
        return remote_block(ledger.snapshot(), budget.snapshot(), decision_path=cast(Path, config.remote_decision),
                            decision_sha256=cast(str, decision_hash),
                            max_requests=cast(int, config.max_remote_requests),
                            max_output_tokens=cast(int, config.max_remote_output_tokens))

    versions = scorers.scorer_versions_for(suite)
    manifest = build_manifest(profile=profile, suite=suite, retention=retention,
        backend_supports_streaming=supported,
        freeze=dict(cb2_profile_eligible=suite.requires_model and not remote, cb3_remote_authorised=remote,
                    task_class=suite.task_class, agentic=suite.task_class == 'agentic', synthetic_fixtures=True),
        requests=requests_block(budget.snapshot()), remote=remote_snapshot(),
        suite_toml_sha256=_sha(suite_bytes), task_file_sha256=[_sha(b) for b in task_bytes],
        fixture_index_sha256=_sha(fixture_bytes), prompt_sha256={k: _sha(v.prompt.encode()) for k, v in inputs.items()},
        scorer_versions=versions, commit=config.commit, concurrency=min(config.parallel, MAX_PARALLEL), clock=clock)
    identity: Mapping[str, str] = {}
    judge_block = None
    results: list[CaseResult] = []
    with (ManifestWriter(run_dir, clock=clock, scorer_versions=versions) as manifests,
          ResultWriter(run_dir, retention) as writer):
        manifests.begin(manifest)
        try:
            identity_failed = False
            try:
                if target is not None:
                    observed = await state.send('target-identity',
                        lambda: target.identity(timeout_s=config.case_timeout_s),
                        timeout=config.case_timeout_s, tokens=target.identity_max_new_tokens,
                        request_id='target-identity')
                    identity_failed = not observed.ok or not _valid_identity(observed.identity)
                    if not identity_failed:
                        identity = dict(observed.identity)
            except _Stopped:
                pass
            except Exception:
                identity_failed = True
            if identity_failed:
                state.abort('endpoint-unavailable')
                for task in suite.tasks:
                    for repeat in range(1, task.repeats + 1):
                        result = CaseResult(case_identity(suite.id, task.id, repeat, task.fixture),
                                            'error', 'endpoint-unavailable',
                                            ttft_reason=(state.streaming[task.id][1] or 'error-before-first-token'
                                                if task.kind == 'prompt' and task.scorer is not None
                                                and task.scorer.kind not in ('wer', 'recall_at_k') else None),
                                            score=Score(0.0, 'error', status='error', reason='endpoint-unavailable'))
                        writer.write_case(result)
                        results.append(result)
            else:
                if judged and not state.aborted:
                    assert judge_target is not None and judge_profile is not None
                    try:
                        observed = await state.send('judge-identity',
                            lambda: judge_target.identity(timeout_s=config.case_timeout_s),
                            timeout=config.case_timeout_s, tokens=None, request_id='judge-identity')
                        state.judge_available = observed.ok and _valid_sha(observed.identity.get('model_reply_sha256'))
                        if state.judge_available:
                            judge_block = dict(profile_name=judge_profile.name, served_name=judge_profile.served_name,
                                               reply_sha256=observed.identity['model_reply_sha256'])
                    except _Stopped:
                        state.judge_available = False
                    except Exception:
                        state.judge_available = False
                    if not state.judge_available and suite.judge_gates and not state.aborted:
                        manifests.finalise(status='error', requests=requests_block(budget.snapshot()),
                                           remote=remote_snapshot(), identity=identity,
                                           streamed_cases=sum(r.streamed is True for r in results))
                        return RunOutcome(2, run_dir=run_dir, message='judge-unavailable')
                jobs = [asyncio.create_task(state.case(task, repeat, writer))
                        for task in suite.tasks for repeat in range(1, task.repeats + 1)]
                # Drain all started requests even if an unexpected exception occurs.
                settled = await asyncio.gather(*jobs, return_exceptions=True)
                for item in settled:
                    if isinstance(item, BaseException):
                        raise item
                    results.append(item)
            cases_dir = run_dir / 'cases'
            if cases_dir.exists() and not state.aborted:
                try:
                    cases_dir.rmdir()
                except OSError:
                    state.abort('cleanup-failure')
            manifests.finalise(status='aborted' if state.aborted else 'completed', aborted_reason=state.aborted,
                requests=requests_block(budget.snapshot()), remote=remote_snapshot(), identity=identity,
                judge=judge_block, streamed_cases=sum(r.streamed is True for r in results))
        except BaseException:
            try:
                counted = (settled if 'settled' in locals() else
                           [task.result() for task in jobs
                            if task.done() and not task.cancelled() and task.exception() is None]
                           if 'jobs' in locals() else results)
                manifests.finalise(status='error', requests=requests_block(budget.snapshot()),
                                    remote=remote_snapshot(), streamed_cases=sum(
                                        r.streamed is True for r in counted
                                        if isinstance(r, CaseResult)))
            except Exception:
                pass
            raise
    table = _table(suite, results)
    passed = not state.aborted and all(t.rate >= config.threshold and not t.skipped and not t.errors
                                       for t in table.values() if t.gated)
    exit_code = 2 if state.scorer_config_error else 0 if passed else 1
    return RunOutcome(exit_code, 'PASS' if passed else 'FAIL', run_dir, state.aborted,
                      message='scorer-config' if exit_code == 2 else '', tasks=table)


def _check_scorer_config(suite: Suite) -> None:
    for task in suite.tasks:
        if task.subprocess is not None and task.subprocess.expect.stdout_json_schema is not None:
            check_schema_config(Expected(json_schema=task.subprocess.expect.stdout_json_schema))
        if task.scorer is not None and task.scorer.kind == 'json_schema':
            assert task.expected is not None
            check_schema_config(task.expected)
    if suite.judge is not None:
        check_judge_config(suite.judge)


def run(config: RunConfig, *, profile: ModelProfile | None = None, target: Target | None = None,
        judge_profile: ModelProfile | None = None, judge_target: Target | None = None,
        sleep: Callable[[float], Awaitable[object]] = asyncio.sleep, clock: Callable[[], datetime] = _now,
        perf_counter_ns: Callable[[], int] = time.perf_counter_ns) -> RunOutcome:
    return asyncio.run(run_suite(config, profile=profile, target=target, judge_profile=judge_profile,
                                judge_target=judge_target, sleep=sleep, clock=clock, perf_counter_ns=perf_counter_ns))


@dataclass(frozen=True)
class _ReplayLimits:
    request_batch_size: int | None = None
    chunk_seconds: float | None = None
    max_upload_bytes: int | None = None


def _source_read(path: Path, root: Path) -> bytes:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError('source-file')
    return read_validated(validate_path(path, allowed_roots=(root,)), max_bytes=64 * 1024 * 1024)


def _object(value: object) -> dict[str, Any]:
    if not isinstance(value, dict) or any(not isinstance(k, str) for k in value):
        raise ValueError('record')
    return value


def _source_json(data: bytes) -> dict[str, Any]:
    try:
        return _object(json.loads(data))
    except Exception:
        # Parser failures, including deep nesting, carry only the file's rule.
        raise ValueError('source-json') from None


def _offline_run(source_dir: Path, *, suite_dir: Path, profile: ModelProfile, results_root: Path,
                 run_name: str, allowed_roots: tuple[str | os.PathLike[str], ...], threshold: float,
                 clock: Callable[[], datetime], execute: bool) -> RunOutcome:
    rule = 'source-manifest'
    try:
        root = validate_results_root(results_root, allowed_roots=allowed_roots)
        if not stat.S_ISDIR(source_dir.lstat().st_mode):
            raise ValueError
        source_path = validate_path(source_dir, allowed_roots=(root,), directory=True).path
        if source_path == root or source_dir != source_path:
            raise ValueError
        source_bytes = _source_read(source_path / 'manifest.json', root)
        source = _source_json(source_bytes)
        validate_manifest(source)
        rule = 'subprocess-replay'
        if any(all(v is None for v in entry.values()) for entry in source['sampling'].values()):
            raise EvalConfigError(rule)
        rule = 'source-kind'
        if source['kind'] != 'live':
            raise ValueError
        rule = 'source-status'
        if source['status'] not in ('completed', 'aborted'):
            raise ValueError
        rule = 'profile-mismatch'
        if _object(source['profile'])['content_sha256'] != profile_content_sha256(profile):
            raise ValueError
        rule = 'suite-mismatch'
        directory = validate_suite_directory(suite_dir)
        suite = load_suite(directory, allowed_roots=allowed_roots)
        rule = 'scorer-config'
        _check_scorer_config(suite)
        rule = 'suite-mismatch'
        config = RunConfig(directory, root, run_name, allowed_roots=allowed_roots, threshold=threshold)
        suite_bytes = _read(directory / 'suite.toml', directory)
        declared = tomllib.loads(suite_bytes.decode())
        inputs = _inputs(suite, config, _ReplayLimits())
        actual = dict(suite_toml_sha256=_sha(suite_bytes),
                      task_file_sha256=sorted(_sha(_read(suite_path(directory, n), directory))
                                              for n in declared['tasks']),
                      fixture_index_sha256=_sha(_read(directory / 'fixtures.toml', directory)),
                      fixture_sha256={f.id: f.sha256 for f in suite.fixtures},
                      prompt_sha256={k: _sha(v.prompt.encode()) for k, v in inputs.items()})
        recorded_suite = _object(source['suite'])
        if any(recorded_suite[k] != v for k, v in actual.items()):
            raise ValueError
        rule = 'retained-responses-missing'
        if not source['retention']['responses']:
            raise ValueError
        records = [_source_json(line) for line in _source_read(source_path / 'cases.jsonl', root).splitlines()]
        responses: dict[str, list[dict[str, Any]]] = {}
        if (source_path / 'outputs.jsonl').exists():
            for line in _source_read(source_path / 'outputs.jsonl', root).splitlines():
                record = _source_json(line)
                if 'response' in record:
                    responses.setdefault(record['case_id'], []).append(_object(record['response']))
        tasks = {t.id: t for t in suite.tasks}
        expected_cases = {f'{t.id}.{i}' for t in suite.tasks for i in range(1, t.repeats + 1)}
        results: list[CaseResult] = []
        retained: dict[str, dict[str, Any]] = {}
        seen: set[str] = set()
        for record in records:
            rule = 'retained-output-mismatch'
            values = dict(record)
            values.setdefault('truncated', values.get('error') == 'OutputTruncatedError')
            if not isinstance(values['truncated'], bool):
                raise ValueError
            digest = values.pop('output_sha256')
            case = Case(**_object(values.pop('case')))
            task = tasks[case.task_id]
            if (case.id not in expected_cases or case.id in seen or case.suite_id != suite.id
                    or case.id != f'{task.id}.{case.repeat}' or case.fixture_id != task.fixture):
                raise ValueError
            seen.add(case.id)
            score_data = values.pop('score')
            score = Score(**_object(score_data)) if score_data is not None else None
            if task.scorer is not None and task.scorer.replay_class == 'executed-code':
                rule = 'recorded-verdict-mismatch'
                if values.get('verdict') != scorers.case_verdict(score):
                    raise ValueError
            rule = 'retained-output-mismatch'
            output = None
            if digest is not None:
                rule = 'retained-responses-missing'
                matches = responses.get(case.id, [])
                if not matches:
                    raise ValueError
                rule = 'retained-output-mismatch'
                if (len(matches) != 1 or 'output' not in matches[0]
                        or _sha(canonical_json(matches[0]['output'])) != digest):
                    raise ValueError
                retained[case.id] = matches[0]
                output = freeze(matches[0]['output'])
                assert task.scorer is not None and task.expected is not None
                try:
                    score = scorers.replay_score(task.scorer, task.expected,
                        scorers.Recorded(score, output, True, matches[0].get('judge_reply')))
                except Exception:
                    return RunOutcome(2, message='replay-score')
                if task.scorer.replay_class != 'executed-code':
                    values.update(verdict=scorers.case_verdict(score), reason=score.reason)
            elif values.get('verdict') not in ('error', 'skipped'):
                raise ValueError
            values.update(attempts=0, judge_attempts=0, retry_delays_ms=())
            results.append(CaseResult(case=case, output=output, score=score, **values))
        rule = 'retained-output-mismatch'
        if seen != expected_cases:
            raise ValueError
        rule = 'run-arguments'
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 <= threshold <= 1:
            raise ValueError
        retention = resolve_retention(suite.retention, root, allowed_roots=allowed_roots)
        requests = requests_block(RequestBudget(0).snapshot())
        manifest = dict(source, run_id=new_run_id(clock()), kind='rescore' if execute else 'replay',
                        runner_schema_version=RUNNER_SCHEMA_VERSION,
                        status='running', aborted_reason=None, started_at=utc_timestamp(clock()), finished_at=None,
                        source={'run_id': source['run_id'], 'manifest_sha256': _sha(source_bytes),
                                'status': source['status'], 'aborted_reason': source['aborted_reason']},
                        requests=requests, retention=retention.to_dict())
        remote: dict[str, object] | None = None
        if 'remote' in source:
            remote = dict(source['remote'], requests_used=0, output_tokens_used=0, consumed=0, reserved=0,
                          cap_breached=False, breaches=[], aborted_reason=None)
            manifest['remote'] = remote
        validate_manifest(manifest)
        run_dir = create_run_directory(root, run_name, allowed_roots=allowed_roots)
    except (EvalConfigError, OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return RunOutcome(2, message=rule)

    aborted = None
    final_results = []
    with ManifestWriter(run_dir, clock=clock) as manifests, ResultWriter(run_dir, retention) as writer:
        manifests.begin(manifest)
        try:
            work = _WorkTrees(config, suite, run_dir) if execute else None
            for result in results:
                task = tasks[result.case.task_id]
                evidence = None
                if aborted:
                    score = Score(0.0, 'skipped', status='skipped', reason=aborted)
                    result = replace(result, score=score, verdict='skipped', reason=aborted)
                elif work is not None and task.scorer is not None and task.scorer.kind == 'unit_tests' and (
                        result.output is not None):
                    error = 'OutputTruncatedError' if result.truncated else None
                    try:
                        score, evidence = work.executed(task, result.case.id, result.output)
                    except Exception as exc:
                        error = type(exc).__name__
                        score = Score(0.0, 'error', status='error', reason=error)
                    result = replace(result, score=score, verdict=scorers.case_verdict(score), reason=score.reason,
                        error=error,
                        exit_code=evidence.exit_code if evidence else None,
                        duration_ms=evidence.duration_ms if evidence else None,
                        stdout_sha256=evidence.stdout_sha256 if evidence else None,
                        stderr_sha256=evidence.stderr_sha256 if evidence else None)
                    if score.reason == 'cleanup-failure':
                        aborted = score.reason
                writer.write_case(result)
                writer.write_output(result.case.id, response=retained.get(result.case.id),
                                    stdout=evidence.stdout if evidence else None,
                                    stderr=evidence.stderr if evidence else None)
                final_results.append(result)
            if execute and not aborted and (run_dir / 'cases').exists():
                try:
                    (run_dir / 'cases').rmdir()
                except OSError:
                    aborted = 'cleanup-failure'
            manifests.finalise(status='aborted' if aborted else 'completed', aborted_reason=aborted,
                               requests=requests, remote=remote)
        except BaseException:
            manifests.finalise(status='error', requests=requests, remote=remote)
            raise
    table = _table(suite, final_results)
    passed = not aborted and cast(dict[str, object], manifest['source'])['status'] != 'aborted' and all(
        t.rate >= threshold and not t.skipped and not t.errors for t in table.values() if t.gated)
    return RunOutcome(0 if passed else 1, 'PASS' if passed else 'FAIL', run_dir, aborted, tasks=table)


def replay_run(source_dir: Path, *, suite_dir: Path, profile: ModelProfile, results_root: Path, run_name: str,
               allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS,
               threshold: float = 1.0, clock: Callable[[], datetime] = _now) -> RunOutcome:
    """Re-score retained evidence without constructing a target, socket or process."""
    return _offline_run(source_dir, suite_dir=suite_dir, profile=profile, results_root=results_root,
                        run_name=run_name, allowed_roots=allowed_roots, threshold=threshold, clock=clock, execute=False)


def rescore_run(source_dir: Path, *, suite_dir: Path, profile: ModelProfile, results_root: Path, run_name: str,
                allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS,
                threshold: float = 1.0, clock: Callable[[], datetime] = _now) -> RunOutcome:
    """Re-run retained executed-code cases under the live runner's containment."""
    return _offline_run(source_dir, suite_dir=suite_dir, profile=profile, results_root=results_root,
                        run_name=run_name, allowed_roots=allowed_roots, threshold=threshold, clock=clock, execute=True)


def cleanup_aborted_work_trees(results_root: Path, *,
                               allowed_roots: tuple[str | os.PathLike[str], ...]) -> dict[str, str]:
    """Best-effort next-run cleanup; return relative paths and rule-only diagnostics.

    Removal inside a case tree is delegated to security.remove_work_tree,
    including chmod repair on PermissionError (P2c-D49). The live run's
    inner-entry owner and hard-link refusals do not apply; symlinks are never
    followed.
    """
    problems: dict[str, str] = {}
    try:
        root = validate_results_root(results_root, allowed_roots=allowed_roots)
    except (EvalConfigError, OSError, ValueError):
        return {'.': 'results-root'}

    def owned_directory(path: Path) -> bool:
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
            problems[str(path.relative_to(root))] = 'directory-owner-or-type'
            return False
        return True

    try:
        for run_dir in root.iterdir():
            try:
                if not owned_directory(run_dir):
                    continue
                try:
                    manifest = _object(json.loads(_source_read(run_dir / 'manifest.json', root)))
                    validate_manifest(manifest)
                except Exception:
                    problems[str((run_dir / 'manifest.json').relative_to(root))] = 'source-manifest'
                    continue
                if manifest['status'] not in ('aborted', 'error'):
                    continue
                cases = run_dir / 'cases'
                if not os.path.lexists(cases) or not owned_directory(cases):
                    continue
                for case in cases.iterdir():
                    try:
                        if owned_directory(case):
                            remove_work_tree(case)
                    except (OSError, EvalConfigError):
                        problems[str(case.relative_to(root))] = 'cleanup-failure'
                if not any(cases.iterdir()):
                    cases.rmdir()
            except (OSError, EvalConfigError):
                problems[str(run_dir.relative_to(root))] = 'cleanup-failure'
    except OSError:
        problems['.'] = 'cleanup-failure'
    return problems
