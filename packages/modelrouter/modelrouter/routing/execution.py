"""Synchronous, deadline-bounded execution of a resolved routing policy."""

from __future__ import annotations

import math
import os
import re
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

from modelrouter import exceptions as errors
from modelrouter._protected import DEFAULT_ALLOWED_ROOTS
from modelrouter.profiles import ModelProfile, call_params, load_profiles
from modelrouter.profiles._registry import check_legacy_profiles
from modelrouter.utils._env import getenv
from modelrouter.utils._transport import build_ssl_context
from modelrouter.utils.health import HealthReport

from ._ids import public_id, secret_shaped
from ._workers import Expired, Workers
from .connector import Connector, EndpointConnector, Target, approved
from .policy import TASK_CLASSES, RoutingPolicy, load_policy
from .receipt import DESTINATION, OUTCOMES, Attempt, Recorder, ms
from .resolution import _REMOTE_REASON, RouteResolution, resolve_route
from .select import NoEligibleProfile
from .trust import build_resolver

if TYPE_CHECKING:
    from modelrouter.embeddings import Embedder
    from modelrouter.generation import LLM
    from modelrouter.wake import WakeReport


DEFAULT_DEADLINE_S = 600.0
CLOSE_GRACE_S = 2.0
RETRY_PAUSE_S = 2.0
MIN_ATTEMPT_S = 5.0
PROBE_TIMEOUT_S = 3.0
CALL_RESERVE_S = 30.0
WAKE_TIMEOUT_S = 480.0
MIN_WAKE_BUDGET_S = 40.0
EMBED_BATCH_SIZE = 64


@dataclass(frozen=True, slots=True)
class TextRequest:
    prompt: str
    system: str | None = None
    max_new_tokens: int | None = None
    top_p: float | None = None
    top_k: int | None = None
    thinking: bool | None = None
    output_schema: Mapping[str, Any] | None = None
    stop: tuple[str, ...] | None = None
    temperature: float = 0.2
    json_mode: bool = False


@dataclass(frozen=True, slots=True)
class EmbedRequest:
    texts: tuple[str, ...]
    task: Literal['query', 'document'] = 'document'
    normalise: bool = False


@dataclass(frozen=True, slots=True)
class RouteResult:
    output: str | object | list[list[float]]
    receipt: dict[str, object]
    profile: ModelProfile
    abandoned_workers: bool


class NoRouteCandidate(NoEligibleProfile):
    def __init__(self, resolution: RouteResolution, receipt: dict[str, object]) -> None:
        super().__init__('no eligible profile: ' + public_id(resolution.task_class))
        self.resolution = resolution
        self.advice = resolution.advice
        self.receipt = receipt


class RouteFailed(errors.ModelWrappersError):
    def __init__(self, receipt: dict[str, object], abandoned_workers: bool, partial_text: str | None = None) -> None:
        self.outcome = str(receipt['outcome'])
        super().__init__(self.outcome)
        self.receipt = receipt
        self.partial_text = partial_text
        self.abandoned_workers = abandoned_workers


def _classify(exc: errors.ModelWrappersError, embedding: bool) -> tuple[str, bool]:
    status = getattr(exc, 'status_code', None)
    if status in (401, 403):
        return 'auth', False
    if status is not None:
        if 300 <= status < 400:
            return 'redirect', False
        if 400 <= status < 500:
            return 'rejected', False
        if status == 504:
            return 'timeout', True
        if status >= 500:
            return 'server_error', True
    if isinstance(exc, errors.AuthenticationError):
        return 'auth', False
    if isinstance(exc, errors.ConfigurationError):
        return 'config', False
    if isinstance(exc, errors.OutputTruncatedError):
        return 'truncated', False
    if isinstance(exc, (errors.SchemaValidationError, errors.StructuredOutputError)):
        return 'invalid_output', False
    if isinstance(exc, errors.MalformedResponse) or (
        embedding and type(exc) is errors.BackendError and
        re.fullmatch(r'(?:iter_embed|batch_embed) returned \d+ vectors for \d+ inputs', str(exc))
    ):
        return 'malformed', False
    if isinstance(exc, errors.RequestRejected):
        return 'rejected', False
    if isinstance(exc, errors.BackendTimeout):
        return 'timeout', True
    if isinstance(exc, errors.BackendNotAvailable):
        return 'unavailable', True
    return 'server_error', isinstance(exc, errors.BackendError)


def _implicit_permission() -> bool:
    try:
        from modelrouter.utils import _wake_transport

        return _wake_transport.permitted()
    except Exception:
        return False


def _wake_error_result(exc: errors.ModelWrappersError) -> str:
    # Real wake errors already have their defining module loaded. A custom
    # connector can raise other errors without loading the wake subsystem.
    module = sys.modules.get('modelrouter.wake')
    if module is not None:
        if isinstance(exc, module.WakeRefused):
            return 'refused'
        if isinstance(exc, module.WakeTimeout):
            return 'timeout'
    return 'failed'


def _embed_batch(client: Embedder, texts: tuple[str, ...], normalise: bool) -> list[list[float]]:
    batches = client.iter_embed(texts, batch_size=EMBED_BATCH_SIZE, concurrency=1, normalise=normalise)
    return [vector for batch in batches for vector in batch]


class _AttemptFailure(Exception):
    def __init__(self, outcome: str, status: int | None) -> None:
        self.outcome = outcome
        self.status = status


def _missing_model(report: HealthReport) -> bool:
    return report.healthy or (report.step == 'models' and report.status_code == 200
                              and (report.error or '').startswith('model not served'))


def _probe_failure(report: HealthReport) -> _AttemptFailure:
    outcome = 'unhealthy'
    if report.status_code in (401, 403):
        outcome = 'auth'
    elif (report.error or '').partition(':')[0] == 'ConfigurationError':
        outcome = 'config'
    return _AttemptFailure(outcome, report.status_code)


@dataclass
class _Walk:
    connector: Connector
    workers: Workers
    recorder: Recorder
    timeout: float | None
    wake: bool
    profiles: Sequence[ModelProfile] = ()
    last_error: errors.ModelWrappersError | None = None
    wake_state: str | None = None

    def try_wake(self, model: ModelProfile, target: Target, row: Attempt) -> bool:
        wake = self.recorder.wake
        service = self.connector.wake_service(model, target=target)
        self.workers.remaining()
        if service is None:
            wake.update(result='not_applicable', service=None)
            return False
        receipt_service = public_id(service)
        if self.wake_state is None:
            try:
                state = self.connector.wake_state()
                self.wake_state = state if state in ('ready', 'disabled', 'not_configured') else 'config_error'
            except errors.ConfigurationError:
                self.wake_state = 'config_error'
        remaining = self.workers.remaining()
        if self.wake_state != 'ready':
            wake.update(result=self.wake_state, service=receipt_service)
            return False
        if min(WAKE_TIMEOUT_S, remaining - CALL_RESERVE_S) < MIN_WAKE_BUDGET_S:
            wake.update(result='budget', service=receipt_service)
            return False

        def operation() -> WakeReport:
            # The wake observes TLS with the same declared CA files as the route.
            return self.connector.ensure_up(service, timeout=min(WAKE_TIMEOUT_S, remaining),
                                            trust=build_resolver(self.profiles or (model,)))

        submitted = self.workers.submitted
        start = self.workers.clock()
        self.wake = False  # Only one ensure_up can run during this walk.
        try:
            report = self.workers.run(operation, 0.)
        except Expired:
            if self.workers.submitted != submitted:
                wake.update(result='abandoned', service=receipt_service)
            raise
        except errors.ModelWrappersError as exc:
            wake.update(result=_wake_error_result(exc), service=receipt_service,
                        latency_ms=ms(self.workers.clock() - start))
            row.error = public_id(type(exc).__name__)
            outcome = 'wake_failed'
            if isinstance(exc, errors.AuthenticationError):
                outcome = 'auth'
            elif isinstance(exc, errors.ConfigurationError):
                outcome = 'config'
            raise _AttemptFailure(outcome, getattr(exc, 'status_code', None)) from None
        wake.update(result='ok', service=receipt_service, signalled=report.signalled,
                    latency_ms=ms(self.workers.clock() - start))
        return True

    def probe_report(self, model: ModelProfile, target: Target, key: str | None, row: Attempt) -> HealthReport:
        remaining = self.workers.remaining(MIN_ATTEMPT_S)
        op = partial(self.connector.probe, model, target, key=key, timeout=min(PROBE_TIMEOUT_S, remaining / 2))
        start = self.workers.clock()
        submitted = self.workers.submitted
        try:
            return self.workers.run(op, MIN_ATTEMPT_S)
        finally:
            if self.workers.submitted != submitted:
                row.probes += 1
                row.probe_time += self.workers.clock() - start

    def probe(self, model: ModelProfile, target: Target, key: str | None, row: Attempt) -> None:
        report = self.probe_report(model, target, key, row)
        if report.healthy and model.served_name in report.models:
            return
        failure = _probe_failure(report)
        if (not self.wake or row.number != 1 or row.probes != 1 or failure.outcome != 'unhealthy'
                or _missing_model(report) or not self.try_wake(model, target, row)):
            raise failure

        report = self.probe_report(model, target, key, row)
        if not report.healthy or model.served_name not in report.models:
            failure = _probe_failure(report)
            if failure.outcome == 'unhealthy' and _missing_model(report):
                failure.outcome = 'unavailable'
            raise failure

    @contextmanager
    def use_client(self, row: Attempt, start: float, client: LLM | Embedder, permitted: bool) -> Iterator[None]:
        self.recorder.implicit |= permitted
        submitted = self.workers.submitted
        try:
            yield
        finally:
            if self.workers.submitted != submitted:
                row.call_time = (row.call_time or 0.) + (self.workers.clock() - start)
            self.workers.close(client.close, CLOSE_GRACE_S)

    def text(self, model: ModelProfile, target: Target, key: str | None, request: TextRequest, row: Attempt) -> object:
        from modelrouter.generation.strict_json import parse_strict_json

        self.probe(model, target, key, row)
        caller = dict(temperature=request.temperature, top_p=request.top_p, top_k=request.top_k,
                      json_mode=request.json_mode, output_schema=dict(request.output_schema)
                      if request.output_schema is not None else None)
        for name in ('thinking', 'max_new_tokens', 'stop'):
            value = getattr(request, name)
            if value is not None:
                caller[name] = value
        params = call_params(model, caller)
        start = self.workers.clock()
        timeout = min(self.timeout or model.endpoint.timeout_seconds, self.workers.remaining(MIN_ATTEMPT_S))
        permitted = _implicit_permission()
        client = self.connector.llm(model, target, key=key, timeout=timeout, system_prompt=request.system)
        with self.use_client(row, start, client, permitted):
            result = self.workers.run(partial(client.generate_detailed, request.prompt, **params), MIN_ATTEMPT_S)
            self.workers.remaining()
            output: object = result.text
            if request.json_mode or request.output_schema is not None:
                if result.truncated:
                    raise errors.OutputTruncatedError('truncated', partial_text=result.text, usage=result.usage)
                output = parse_strict_json(result.text)
        self.workers.remaining()
        self.recorder.response(row, result.finish_reason, result.usage)
        return output

    def embed(self, model: ModelProfile, target: Target, key: str | None, request: EmbedRequest,
              row: Attempt) -> list[list[float]]:
        output = []
        for i in range(0, len(request.texts), EMBED_BATCH_SIZE):
            self.probe(model, target, key, row)
            chunk = request.texts[i:i + EMBED_BATCH_SIZE]
            start = self.workers.clock()
            timeout = min(self.timeout or model.endpoint.timeout_seconds, self.workers.remaining(MIN_ATTEMPT_S))
            permitted = _implicit_permission()
            client = self.connector.embedder(model, target, key=key, timeout=timeout, task=request.task)

            with self.use_client(row, start, client, permitted):
                operation = partial(_embed_batch, client, chunk, request.normalise)
                vectors = self.workers.run(operation, MIN_ATTEMPT_S)
            self.workers.remaining()
            if len(vectors) != len(chunk) or any(
                model.embedding_dim is not None and len(v) != model.embedding_dim for v in vectors
            ):
                raise errors.MalformedResponse('embedding shape')
            output.extend(vectors)
        return output

    def execute(self, prepared: list[tuple[ModelProfile, Target, str | None]], request: TextRequest | EmbedRequest,
                retries: int, sleep: Callable[[float], None]) -> RouteResult:
        rec = self.recorder
        for model, target, key in prepared:
            for number in range(1, retries + 2):
                self.workers.remaining(MIN_ATTEMPT_S)
                start = self.workers.clock()
                row = Attempt(model.name, number)
                rec.attempts.append(row)
                retry = False
                partial_text = None
                try:
                    if isinstance(request, TextRequest):
                        output = self.text(model, target, key, request, row)
                    else:
                        output = self.embed(model, target, key, request, row)
                    row.outcome = 'ok'
                except _AttemptFailure as failure:
                    self.workers.remaining()
                    row.status = failure.status
                    row.outcome = failure.outcome
                except errors.ModelWrappersError as exc:
                    self.workers.remaining()
                    self.last_error = exc
                    row.outcome, retry = _classify(exc, isinstance(request, EmbedRequest))
                    row.error = public_id(type(exc).__name__)
                    row.status = getattr(exc, 'status_code', None)
                    if isinstance(exc, errors.OutputTruncatedError):
                        rec.response(row, exc.finish_reason, exc.usage)
                        partial_text = exc.partial_text
                    elif isinstance(exc, errors.StructuredOutputError):
                        partial_text = exc.raw_text
                finally:
                    row.elapsed = self.workers.clock() - start
                if row.outcome == 'ok':
                    return RouteResult(output, rec.finish('ok', model=model), model, self.workers.abandoned)
                if row.outcome not in ('unhealthy', 'unavailable', 'timeout', 'server_error', 'wake_failed'):
                    failure_receipt = rec.finish(row.outcome)
                    raise RouteFailed(failure_receipt, self.workers.abandoned, partial_text) from self.last_error
                if not retry or number > retries:
                    break
                sleep(min(RETRY_PAUSE_S, self.workers.remaining()))
        raise RouteFailed(rec.finish('unavailable'), self.workers.abandoned) from self.last_error


def _valid_timeout(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def _check_request(request: TextRequest | EmbedRequest, modality: str) -> None:
    if modality == 'text':
        if not isinstance(request, TextRequest) or not isinstance(request.prompt, str) or not request.prompt.strip():
            raise ValueError('request')
        if request.output_schema is not None and (request.json_mode or not isinstance(request.output_schema, Mapping)):
            raise ValueError('request')
    elif (not isinstance(request, EmbedRequest) or not isinstance(request.texts, tuple) or not request.texts
          or any(not isinstance(t, str) or not t.strip() for t in request.texts)
          or request.task not in ('query', 'document')):
        raise ValueError('request')


def _prepare(rec: Recorder, resolution: RouteResolution, models: dict[str, ModelProfile], connector: Connector,
             workers: Workers, credentials: Callable[[ModelProfile, Target], str | None] | None,
             ) -> list[tuple[ModelProfile, Target, str | None]]:
    candidates = resolution.candidates[:1] if rec.modality == 'embedding' else resolution.candidates
    destinations = 0
    targets = []
    advice = {c.profile: c.reasons for c in resolution.advice.candidates}
    for candidate in candidates:
        model = models[candidate.profile]
        if model.eligibility.remote_authorised or not model.eligibility.served_on_host:
            reason = _REMOTE_REASON if model.eligibility.remote_authorised else 'not served on host'
        elif model.endpoint.backend != 'vllm':
            reason = 'backend not executable: ' + public_id(model.endpoint.backend)
        else:
            target = connector.target(model)
            workers.remaining()
            if approved(target):
                targets.append((model, target))
            else:
                destinations += 1
                rec.excluded.append(dict(service=public_id(target.service), reasons=[DESTINATION]))
            continue
        rec.excluded.append(dict(profile=public_id(model.name), reasons=[*advice.get(model.name, ()), reason]))
    workers.remaining()
    if not targets:
        refusal = DESTINATION if destinations and destinations == len(candidates) else None
        raise NoRouteCandidate(resolution, rec.finish('no_candidate', refusal))
    for ca in dict.fromkeys(t.ca_file for _, t in targets):
        build_ssl_context(ca)
        workers.remaining()
    result = []
    for model, target in targets:
        key = credentials(model, target) if credentials is not None else model.endpoint.read_key()
        workers.remaining()
        result.append((model, target, key))
    return result


def route(
    task_class: str,
    request: TextRequest | EmbedRequest | Callable[[str], TextRequest | EmbedRequest],
    *, data_class: str,
    deadline_s: float = DEFAULT_DEADLINE_S, attempt_timeout_s: float | None = None,
    retries: int = 1, wake: bool = False,
    allow: Sequence[str] = ('localai/*',),
    policy: RoutingPolicy | None = None,
    profiles: Iterable[ModelProfile] | None = None,
    results_root: str | os.PathLike[str] | None = None,
    suites_root: str | os.PathLike[str] | None = None,
    context_needed: int | None = None, now: datetime | None = None,
    allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS,
    connector: Connector | None = None,
    credentials: Callable[[ModelProfile, Target], str | None] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> RouteResult:
    start = clock()
    if not isinstance(allow, (tuple, list)) or any(not isinstance(p, str) or not p for p in allow):
        raise ValueError('allow')
    supplied = None
    if profiles is not None:
        try:
            supplied = list(profiles)
        except TypeError:
            raise ValueError('profiles') from None
        if any(not isinstance(p, ModelProfile) for p in supplied) or len({p.name for p in supplied}) != len(supplied):
            raise ValueError('profiles')
        check_legacy_profiles(supplied)
    if task_class not in TASK_CLASSES:
        raise ValueError('task-class')
    if context_needed is not None and (type(context_needed) is not int or context_needed < 0):
        raise ValueError('context-needed')
    for path, field in ((results_root, 'results-root'), (suites_root, 'suites-root')):
        if path is not None and (not isinstance(path, (str, os.PathLike)) or not os.fspath(path)):
            raise ValueError(field)
    if not _valid_timeout(deadline_s) or (attempt_timeout_s is not None and not _valid_timeout(attempt_timeout_s)):
        raise ValueError('deadline')
    if type(retries) is not int or retries not in (0, 1):
        raise ValueError('retries')
    if not callable(request) and not isinstance(request, (TextRequest, EmbedRequest)):
        raise ValueError('request')

    override = (policy is not None and policy.source != 'packaged') or bool(getenv('ROUTING_POLICY'))
    rec = Recorder(task_class, 'override' if override else 'packaged', start, deadline_s, clock, wake)
    workers = Workers(start + deadline_s, clock)
    walk = None
    try:
        workers.remaining()
        valid_class = (isinstance(data_class, str) and re.fullmatch('[a-z][a-z0-9_.-]{0,63}', data_class)
                       and not secret_shaped(data_class))
        rec.data_class = data_class if valid_class else None
        workers.remaining()
        if not valid_class:
            raise RouteFailed(rec.finish('no_candidate', 'invalid data class'), False)
        effective = policy if policy is not None else load_policy()
        rec.source = 'packaged' if effective.source == 'packaged' else 'override'
        task = effective.tasks[task_class]
        if not isinstance(task.modality, str) or task.modality not in {'text', 'image', 'audio', 'embedding'}:
            raise ValueError(f'tasks.{task_class}.modality')
        rec.modality = task.modality
        workers.remaining()
        if task.modality in ('image', 'audio'):
            raise RouteFailed(rec.finish('no_candidate', 'modality not executable: ' + task.modality), False)
        value = request(task.modality) if callable(request) else request
        workers.remaining()
        _check_request(value, task.modality)
        workers.remaining()
        if task.suites and results_root is None:
            raise ValueError('results-root')
        if task.suites and suites_root is None:
            raise ValueError('suites-root')
        workers.remaining()
        try:
            models = supplied if supplied is not None else list(load_profiles().values())
        except errors.ConfigurationError as exc:
            workers.remaining()
            outcome, _ = _classify(exc, False)
            raise RouteFailed(rec.finish(outcome), False) from exc
        workers.remaining()
        resolution = resolve_route(task_class, data_class=data_class, allow=allow, policy=effective, profiles=models,
                                   results_root=results_root, suites_root=suites_root, context_needed=context_needed,
                                   now=now, allowed_roots=allowed_roots)
        rec.resolved(resolution)
        workers.remaining()
        if not resolution.candidates:
            raise NoRouteCandidate(resolution, rec.finish('no_candidate'))
        connection = connector if connector is not None else EndpointConnector()
        workers.remaining()
        try:
            prepared = _prepare(rec, resolution, {p.name: p for p in models}, connection, workers, credentials)
        except errors.ModelWrappersError as exc:
            workers.remaining()
            outcome, _ = _classify(exc, False)
            raise RouteFailed(rec.finish(outcome if outcome in OUTCOMES else 'unavailable'), False) from exc
        walk = _Walk(connection, workers, rec, attempt_timeout_s, wake, models)
        return walk.execute(prepared, value, retries, sleep)
    except Expired:
        abandoned = workers.abandoned or rec.wake['result'] == 'abandoned'
        raise RouteFailed(rec.finish('deadline'), abandoned) from (walk.last_error if walk else None)
