"""Profile-backed explicit HTTP requests."""

import hashlib
import json
import math
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, replace
from functools import partial
from threading import Lock
from typing import Any, Literal
from urllib.parse import urlsplit

from modelrouter import exceptions as errors
from modelrouter.profiles import ModelProfile, backend_params, call_params, load_declarations
from modelrouter.utils._transport import build_ssl_context, loads_strict_json
from modelrouter.utils._wake_transport import disable_replay, with_current_context

from .. import keys, runners, tier_paths, tier_receipt, tier_run
from .._workers import Expired, Workers
from ..connector import Connector, EndpointConnector, Target, load_client
from ..estimate import estimate_embeddings
from ..inference_admission import Admission
from ..origins import parse_origin
from ..receipt import FINISH_REASONS
from ..state import Slot, StateDir, StateRefused, resolve_inference_state
from ..tier_paths import RunnerRefused
from ..tier_receipt import Row
from ..trust import TrustResolver, build_resolver
from . import result
from .receipt import Launch
from .switches import ExplicitRequest
from .transport import Artifacts, Plan, Preparation, PreparationRefused, Request, Submission

type Credentials = Callable[[ModelProfile, Target], str | None]


class _Attempt:
    """Hold the slot until submission and all overlapping workers finish."""

    def __init__(self, deadline: float, slot: Slot) -> None:
        self.deadline = deadline
        self.slot = slot
        self.lock = Lock()
        self.active = 0
        self.finished = self.sent = False
        self.workers = Workers(deadline, time.monotonic)

    def run[T](self, operation: Callable[[], T], *, send: bool = False) -> T:
        workers = self.workers

        def guarded() -> T:
            with self.lock:
                if self.finished:
                    raise Expired
                workers.remaining()
                self.active += 1
                self.sent = send
            try:
                return operation()
            finally:
                with self.lock:
                    self.active -= 1
                    if self.finished and not self.active:
                        self.slot.release()

        return workers.run(with_current_context(guarded), 0)

    def finish(self) -> None:
        with self.lock:
            self.finished = True
            if not self.active:
                self.slot.release()

    def bound(self, seconds: float | None = None) -> float:
        deadline = self.deadline if seconds is None else min(self.deadline, time.monotonic() + seconds)
        self.workers = Workers(deadline, time.monotonic)
        return self.workers.remaining()


def _endpoint(profile: ModelProfile, target: Target, call: dict[str, Any], *, embedding: bool = False) -> Row:
    from modelrouter.generation._vllm import VLLMBackend, _normalise_base_url

    class OfflineBackend(VLLMBackend):
        """Exercise the backend's configuration validation without constructing SDK clients."""

        def _new_client(self, *, async_: bool) -> None:
            return None

    group = 'embedding' if embedding else 'generation'
    generation: dict[str, Any] = dict(backend_params(profile)[group], request_retries=0)
    thinking = call.get('thinking_config')
    path = urlsplit(target.base_url).path
    kind = profile.endpoint.backend
    if embedding:
        path = urlsplit(_normalise_base_url(target.base_url)).path
    elif kind == 'vllm':
        generation['route'] = 'chat'
        backend = OfflineBackend(base_url=target.base_url, model=profile.served_name, verbose=False, **generation)
        backend._requests([''], call.get('temperature', 0.7), 0.95, 40, call.get('max_new_tokens', 256),
                          call.get('stop', ()), False, None, thinking, call.get('output_schema'), None)
        path = urlsplit(_normalise_base_url(target.base_url)).path
    elif kind == 'openai':
        from modelrouter.generation._openai import OpenAIBackend

        if 'stop' in call:
            raise errors.ConfigurationError('stop unsupported')
        generation['redirect_guard'] = True
        if thinking is not None or 'temperature' in call or 'output_schema' in call:
            class Options(OpenAIBackend):
                def __init__(self) -> None:
                    self.model = profile.served_name
                    self.system_prompt = None
                    self._schema = None

            request = Options()._build_request(
                '', call.get('temperature', .7), .95, call.get('max_new_tokens', 256),
                False, None, thinking, call.get('output_schema'), [])
            if 'temperature' in call and request.get('temperature') != call['temperature']:
                raise errors.ConfigurationError('temperature unsupported')
    elif 'temperature' in call or 'output_schema' in call:
        raise errors.ConfigurationError('unsupported option')
    elif thinking is not None:
        from modelrouter.generation._anthropic import AnthropicBackend

        class AnthropicOptions(AnthropicBackend):
            def __init__(self) -> None:
                self.model = profile.served_name
                self.system_prompt = None

            def _check_open(self) -> None:
                pass

        AnthropicOptions()._requests([''], None, None, None, call.get('max_new_tokens', 256), call.get('stop', ()),
                                     False, None, thinking, None, None)
    origin = parse_origin(target.base_url)
    endpoint: Row = dict(profile=profile.name, served_name=profile.served_name, origin=origin.text if origin else None,
                         backend=profile.endpoint.backend, base_path_sha256=hashlib.sha256(path.encode()).hexdigest())
    projected = dict(call)
    if thinking is not None:
        projected['thinking_config'] = asdict(thinking)
    digest = hashlib.sha256(tier_receipt._canonical(dict(endpoint, generation=generation, call=projected)))
    return dict(endpoint, profile_sha256=digest.hexdigest())


def _failure(exc: Exception, status: int | None) -> str:
    if status in (408, 504) or isinstance(exc, (errors.BackendTimeout, Expired, TimeoutError)):
        return 'timeout'
    if status in (429, 503):
        return 'busy'
    from modelrouter.generation._vllm import _retriable_response_read_failure

    if (isinstance(exc, (errors.MalformedResponse, errors.OutputTruncatedError, errors.StructuredOutputError,
                         UnicodeError))
            or _retriable_response_read_failure(exc) is not None):
        return 'call_output_invalid'
    if status is not None and 400 <= status < 500 and status not in (401, 403):
        return 'call_rejected'
    if status is not None and 300 <= status < 400:
        return 'call_failed'
    if isinstance(exc, (errors.BackendNotAvailable, ConnectionError)):
        return 'call_unavailable'
    return 'call_failed'


def _capture(artifacts: Artifacts, data: bytes) -> Row | None:
    req = artifacts.req
    try:
        with runners._capture_output(req, artifacts.members) as (stream, publish):
            stream.write(data)
            stream.flush()
            if not publish():
                return None
        digest = tier_paths.output_digest(req.output, req.artifact_roots)
    except (OSError, RunnerRefused, tier_receipt.ReceiptError):
        return None
    if digest != (hashlib.sha256(data).hexdigest(), len(data)):
        return None
    return dict(path=tier_run._path(req.output), sha256=digest[0], bytes=digest[1])


def _ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


@dataclass
class HTTP:
    profiles: Iterable[ModelProfile] | None = None
    connection: Connector | None = None
    credentials: Credentials | None = None
    admission: Admission | None = None
    state: StateDir | None = None
    shape: str = 'chat'
    task: Literal['query', 'document'] = 'document'
    top: int | None = None
    temperature: float | None = None
    schema: dict[str, Any] | None = None
    validator: Any = None
    texts: tuple[str, ...] = ()
    query: str | None = None
    name = 'http'
    paths = staticmethod(tier_paths.runner_paths)

    @property
    def template(self) -> str:
        return f'http-{self.shape}/1'

    def read_input(self, text: str, schema: str | None) -> None:
        if schema is not None:
            try:
                from jsonschema.validators import validator_for
                from referencing import Registry, Resource
                from referencing.jsonschema import specification_with

                parsed = loads_strict_json(schema)
                if not isinstance(parsed, dict):
                    raise ValueError
                tier_receipt._canonical(parsed)
                cls = validator_for(parsed)
                cls.check_schema(parsed)
                # Never fetch a caller's schema references over the network.
                spec = specification_with(cls.META_SCHEMA['$id'] if '$id' in cls.META_SCHEMA
                                          else cls.META_SCHEMA['id'])
                root = Resource.from_contents(parsed, default_specification=spec)
                registry: Registry[Any] = Registry()
                pending = [(root, registry.resolver_with_root(root))]
                while pending:
                    resource, resolver = pending.pop()
                    if isinstance(resource.contents, dict) and '$ref' in resource.contents:
                        resolver.lookup(resource.contents['$ref'])
                    pending.extend((child, resolver.in_subresource(child)) for child in resource.subresources())
                self.validator = cls(parsed, registry=registry)
                self.schema = parsed
            except Exception:
                raise RunnerRefused('usage') from None
        if self.shape == 'chat':
            return
        try:
            obj = loads_strict_json(text)
            rank = self.shape == 'rank'
            if not isinstance(obj, dict) or obj.keys() != ({'query', 'items'} if rank else {'texts'}):
                raise ValueError
            items = obj['items' if rank else 'texts']
            if not isinstance(items, list) or not items or not all(isinstance(x, str) for x in items):
                raise ValueError
            if rank and not isinstance(obj['query'], str):
                raise ValueError
            self.query = obj.get('query')
            self.texts = tuple(items)
            for value in (self.query or '', *self.texts):
                value.encode()
        except ValueError:
            raise RunnerRefused('usage') from None

    def _estimate(self, profile: ModelProfile) -> int:
        from modelrouter.embeddings.prefixes import resolve_prefix

        emb = profile.behaviour.embedding

        def prefix(task: str) -> str:
            return resolve_prefix(task, family=emb.family, prefixes=emb.prefixes)

        start = prefix(self.task)
        total = estimate_embeddings(start + text for text in self.texts)
        if self.query is not None:
            total += estimate_embeddings([prefix('query') + self.query])
        return total

    def _valid_reply(self, text: str) -> bool:
        if not text.strip():
            return False
        if self.validator is None:
            return True
        try:
            return bool(self.validator.is_valid(loads_strict_json(text)))
        except Exception:
            return False

    def _embed(self, connection: Connector, profile: ModelProfile, target: Target, key: str | None,
               timeout: float, attempt: _Attempt, artifacts: Artifacts, admission: Admission,
               rows: list[Row]) -> bytes:
        from modelrouter.embeddings._vllm import VLLMEmbeddingBackend

        origin = parse_origin(target.base_url)
        assert origin is not None
        tick = time.monotonic()

        def sending(request: Any) -> None:
            nonlocal tick
            estimate = estimate_embeddings(loads_strict_json(request.content)['input'])
            with attempt.lock:
                if attempt.finished:
                    raise Expired
                attempt.workers.remaining()
                tick = time.monotonic()
                attempt.sent = True
                rows.append(dict(seq=len(rows) + 1, request='embed', destination='http/' + profile.name,
                                 origin=origin.text, served_name=profile.served_name, backend=profile.endpoint.backend,
                                 data_classes=list(admission.classes), started_at=tier_receipt._utc(artifacts.clock()),
                                 input_tokens_estimate=estimate, call_ms=None, status_code=None, outcome='failed',
                                 tokens=dict(prompt=None, completion=None, total=None), finish_reason=None))

        def received(response: Any) -> None:
            with attempt.lock:
                if attempt.finished:
                    return
                rows[-1]['status_code'] = response.status_code
            try:
                payload = loads_strict_json(response.read())
            except ValueError:
                payload = None
            usage = payload.get('usage') if isinstance(payload, dict) else None
            with attempt.lock:
                if attempt.finished:
                    return
                row = rows[-1]
                row.update(call_ms=_ms(tick), outcome='ok' if response.is_success else 'failed')
                if isinstance(usage, dict):
                    counts = row['tokens']
                    assert isinstance(counts, dict)
                    for name in counts:
                        count = usage.get(name + '_tokens')
                        if type(count) is int and count >= 0:
                            counts[name] = count

        def run() -> list[list[float]]:
            with connection.embedder(profile, target, key=key, timeout=timeout, task=self.task) as client:
                backend = client.backend
                assert isinstance(backend, VLLMEmbeddingBackend)
                # The SDK client belongs only to this run. Observe actual prefixed batches,
                # leaving batching, error mapping and vector decoding to the backend.
                hooks = backend.client._client.event_hooks
                hooks['request'].append(sending)
                hooks['response'].append(received)
                vectors = [] if self.query is None else [client.embed(self.query, task='query')]
                vectors.extend(client.batch_embed(self.texts))
                return vectors

        try:
            vectors = attempt.run(run)
        except KeyboardInterrupt:
            attempt.workers.expired = True
            raise
        finally:
            with attempt.lock:
                if rows and rows[-1]['call_ms'] is None:
                    rows[-1]['call_ms'] = _ms(tick)
        dim = profile.embedding_dim or len(vectors[0])
        if not dim or any(len(v) != dim for v in vectors):
            raise errors.MalformedResponse('embedding shape')
        if self.query is None:
            return ''.join(json.dumps(dict(index=i, embedding=v)) + '\n' for i, v in enumerate(vectors)).encode()

        def unit(vector: list[float]) -> list[float]:
            length = math.hypot(*vector)
            if not length or not math.isfinite(length):
                raise errors.MalformedResponse('invalid cosine operand')
            return [value / length for value in vector]

        query = unit(vectors[0])
        scores = [math.sumprod(query, unit(v)) for v in vectors[1:]]
        order = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)
        return json.dumps([dict(input_index=i, score=scores[i]) for i in order[:self.top]]).encode()

    def prepare(self, request: Request) -> Preparation:
        plan = request.switch_plan()
        val = request.values
        role = val.get('--request', 'chat')
        self.shape = 'chat' if role == 'screen' else role
        self.task = 'query' if val.get('--embed-kind') == 'query' else 'document'
        self.top = int(val['--top']) if '--top' in val else None
        self.temperature = float(val['--temperature']) if '--temperature' in val else None
        plan = replace(plan, argv_template=self.template)
        if '--effort' in val:
            raise RunnerRefused('effort-unsupported')
        if val['--lifecycle'] == 'background' and request.timeout is None:
            raise RunnerRefused('timeout-required')

        validate = partial(self.validate, wake='--wake' in val)
        return Preparation(plan, False, self.paths, validate)

    def validate(self, req: ExplicitRequest, wake: bool) -> Plan:
        admission = self.admission
        assert admission is not None
        effort = None
        try:
            profiles = tuple(load_declarations().values() if self.profiles is None else self.profiles)
            profile = next((p for p in profiles if p.name == req.model), None)
            if profile is None:
                raise RunnerRefused('unknown-profile')
            embedding = self.shape != 'chat'
            if embedding:
                if profile.endpoint.backend != 'vllm':
                    raise PreparationRefused('backend-unsupported', effort)
                if 'embedding' not in profile.modalities:
                    raise PreparationRefused('modality-unsupported', effort)
                admission = replace(admission, input_estimate=self._estimate(profile))
            budget = admission.budget(profile, embedding=embedding)
            params = {} if embedding else call_params(profile, {} if budget is None else {'max_new_tokens': budget})
            if self.temperature is not None:
                params['temperature'] = self.temperature
            if self.schema is not None:
                if not profile.capabilities.structured_output:
                    raise PreparationRefused('profile-config-unsupported', effort)
                params['output_schema'] = self.schema
            if thinking := params.get('thinking_config'):
                effort = thinking.effort
            if profile.endpoint.backend not in ('vllm', 'openai', 'anthropic'):
                raise PreparationRefused('backend-unsupported', effort)
            if not embedding and 'text' not in profile.modalities:
                raise PreparationRefused('modality-unsupported', effort)
            connection = self.connection or EndpointConnector()
            target = connection.target(profile)
            projection = params
            if embedding:
                projection = {'embed_kind': self.task} if self.shape == 'embed' else {'top': self.top}
            endpoint = _endpoint(profile, target, projection, embedding=embedding)
            if refusal := admission.admit(profile, target, budget, injected=self.credentials is not None):
                raise PreparationRefused(refusal, effort)
            service = connection.wake_service(profile, target=target) if wake else None
            if wake and service is None:
                raise PreparationRefused('wake-not-applicable', effort)
            if service and not admission.wake_allowed(service):
                raise PreparationRefused('wake-not-approved', effort)
            trust = build_resolver(profiles)
        except RunnerRefused:
            raise
        except errors.ConfigurationError:
            raise PreparationRefused('profile-config-unsupported', effort) from None
        submit = partial(self.submit, connection, profile, target, params, service, trust, admission)
        return Plan(None, effort, endpoint, submit)

    @disable_replay()
    def submit(self, connection: Connector, profile: ModelProfile, target: Target, params: dict[str, Any],
               service: str | None, trust: TrustResolver | None, admission: Admission,
               artifacts: Artifacts, deadline: float | None) -> Submission:
        assert deadline is not None
        started = artifacts.clock()
        tick = time.monotonic()
        wake: Row = dict(requested=service is not None, result='not_requested', latency_ms=None)
        call: Row = dict(served_name=profile.served_name, status_code=None, call_ms=None, tokens=None,
                         finish_reason=None, abandoned=False, wake=wake, sends=0)
        output = None
        limit = profile.behaviour.generation.max_concurrency
        try:
            slot = Slot() if limit is None else (self.state or resolve_inference_state()).slot(
                profile.name, profile.served_name, limit)
        except StateRefused:
            slot = None
        if slot is None:
            raise RunnerRefused('limit-concurrency')
        attempt = _Attempt(deadline, slot)
        send_start = started
        transmissions: list[Row] = []
        try:
            attempt.workers.remaining()
            build_ssl_context(target.ca_file)
            attempt.workers.remaining()
            key = keys.read(profile, target, self.credentials)
            readiness = profile.endpoint.readiness_check
            if service or (profile.endpoint.backend == 'vllm' if readiness is None else readiness):
                self._wake(connection, profile, target, key, service, trust, attempt, wake)
            timeout = attempt.bound(profile.endpoint.timeout_seconds)
            if self.shape != 'chat':
                data = self._embed(connection, profile, target, key, timeout, attempt, artifacts, admission,
                                   transmissions)
                output = _capture(artifacts, data)
                outcome = 'completed' if output else 'check_failed'
            else:
                client = connection.llm(profile, target, key=key, system_prompt=None, timeout=timeout)
                call_start = time.monotonic()
                send_start = artifacts.clock()
                try:
                    generate = partial(client.generate_detailed, artifacts.prompt.decode(), **params)
                    reply = attempt.run(generate, send=True)
                except errors.OutputTruncatedError as exc:
                    reply = exc.result
                except Expired:
                    call['abandoned'] = attempt.sent
                    raise
                except KeyboardInterrupt:
                    attempt.workers.expired = True
                    raise
                finally:
                    call['call_ms'] = _ms(call_start)
                    attempt.workers.close(with_current_context(client.close), 0)
                call['status_code'] = 200
                call['finish_reason'] = reply.finish_reason if reply.finish_reason in FINISH_REASONS else 'unknown'
                tokens: dict[str, int | None] = {}
                for name in ('prompt', 'completion', 'total'):
                    count = getattr(reply.usage, name + '_tokens', None)
                    tokens[name] = count if type(count) is int and count >= 0 else None
                call['tokens'] = tokens
                if reply.truncated or not self._valid_reply(reply.text):
                    outcome = 'call_output_invalid'
                else:
                    output = _capture(artifacts, reply.text.encode())
                    outcome = 'completed' if output else 'check_failed'
        except KeyboardInterrupt:
            outcome = 'interrupted'
        except (errors.ModelWrappersError, Expired, OSError, UnicodeError) as exc:
            if service is None and attempt.workers.expired:
                call['abandoned'] = attempt.sent or attempt.workers.abandoned
            status = getattr(exc, 'status_code', None)
            call['status_code'] = status
            outcome = _failure(exc, status)
        except Exception:
            outcome = 'call_failed'
        finally:
            attempt.finish()
        send_ok = outcome in ('completed', 'check_failed')
        if transmissions:
            last = transmissions[-1]
            if not send_ok:
                last['outcome'] = 'failed'
            call.update(sends=len(transmissions), status_code=last['status_code'], call_ms=last['call_ms'],
                        tokens=last['tokens'], abandoned=attempt.workers.abandoned)
        elif self.shape == 'chat' and attempt.sent:
            call['sends'] = 1
            admission.limits['output_budget_sent'] = params.get('max_new_tokens')
            origin = parse_origin(target.base_url)
            assert origin is not None
            transmissions.append(dict(seq=1, request='chat', destination='http/' + profile.name, origin=origin.text,
                                      served_name=profile.served_name, backend=profile.endpoint.backend,
                                      data_classes=list(admission.classes), started_at=tier_receipt._utc(send_start),
                                      call_ms=call['call_ms'], status_code=call['status_code'], tokens=call['tokens'],
                                      finish_reason=call['finish_reason'], outcome='ok' if send_ok else 'failed'))
        success = output is not None
        launch = Launch(transport=self.name, argv=None, argv_sha256=None, argv_template=self.template, pid=None,
                      exit_code=None, signal=None, started_at=tier_receipt._utc(started),
                      elapsed_ms=_ms(tick), call=call, transmissions=transmissions)
        row, summary = result.output_check(success)
        return Submission(outcome, launch, output, dict(checks=[row]), summary)

    @staticmethod
    def _wake(connection: Connector, profile: ModelProfile, target: Target, key: str | None,
              service: str | None, trust: TrustResolver | None, attempt: _Attempt, wake: Row) -> None:
        def load() -> None:
            attempt.bound()
            attempt.run(partial(load_client, profile))

        def healthy(*, can_wake: bool = False) -> bool:
            try:
                timeout = attempt.bound(profile.endpoint.readiness_timeout_seconds)
                probe = attempt.run(partial(connection.probe, profile, target, key=key, timeout=timeout))
            except Expired:
                if time.monotonic() >= attempt.deadline:
                    raise
                status = None
            else:
                if probe.healthy and profile.served_name in probe.models:
                    return True
                status = getattr(probe, 'status_code', None)
            if can_wake and status != 429:
                return False
            if status is not None and status >= 300:
                raise errors.BackendError('unhealthy', status_code=status)
            raise errors.BackendNotAvailable('unhealthy', status_code=status)

        if service is None:
            load()
            healthy()
            return
        start = time.monotonic()
        wake['result'] = 'failed'
        try:
            load()
            if healthy(can_wake=True):
                wake['result'] = 'not_needed'
                return
            timeout = attempt.bound()
            attempt.run(partial(connection.ensure_up, service, timeout=timeout, trust=trust))
            healthy()
            wake['result'] = 'ok'
        except Expired:
            wake['result'] = 'abandoned'
            raise
        finally:
            wake['latency_ms'] = _ms(start)
