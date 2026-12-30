"""Canonical run evidence and atomic, directory-relative manifest persistence.

Callers validate/create the run directory before constructing a writer. A suite
without a model binds K to the hash of JSON null and a null served model.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import socket
import stat
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from types import TracebackType
from typing import TYPE_CHECKING, cast
from uuid import UUID

from modelrouter._version import __version__
from modelrouter.evals.model import Sampling, Suite, json_safe

if TYPE_CHECKING:
    from modelrouter.evals.retention import RetentionDecision
    from modelrouter.profiles._schema import ModelProfile

RUNNER_SCHEMA_VERSION = '1.2'
type Clock = Callable[[], datetime]
_SAMPLING = {'temperature', 'top_p', 'top_k', 'seed', 'max_new_tokens'}


def _now() -> datetime:
    return datetime.now(UTC)


def _plain(value: object) -> object:
    if isinstance(value, Mapping):
        if any(not isinstance(k, str) for k in value):
            raise ValueError('keys')
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def canonical_json(value: object) -> bytes:
    return json.dumps(_plain(value), sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False).encode('utf-8')


def schema_major(version: str) -> int:
    if not isinstance(version, str) or re.fullmatch(r'[0-9]+\.[0-9]+', version) is None:
        raise ValueError('runner_schema_version')
    return int(version.split('.')[0])


def _utc(now: datetime) -> datetime:
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError('now')
    return now.astimezone(UTC)


def utc_timestamp(now: datetime) -> str:
    return _utc(now).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def new_run_id(now: datetime, *, random_bytes: Callable[[int], bytes] = os.urandom) -> str:
    delta = _utc(now) - datetime(1970, 1, 1, tzinfo=UTC)
    milliseconds = (delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000
    if not 0 <= milliseconds < 1 << 48:
        raise ValueError('now')
    raw = random_bytes(10)
    if len(raw) != 10:
        raise ValueError('random_bytes')
    randomness = int.from_bytes(raw, 'big')
    value = (milliseconds << 80) | (7 << 76) | (((randomness >> 62) & 0xfff) << 64)
    value |= (2 << 62) | (randomness & ((1 << 62) - 1))
    return str(UUID(int=value))


def _hash(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def profile_content_sha256(profile: ModelProfile) -> str:
    content = {key: json_safe(getattr(profile, key)) for key in (
        'served_name', 'capabilities', 'context_window', 'max_request_tokens', 'thinking',
        'stop_markers', 'embedding_prefix_family', 'embedding_dim', 'behaviour')}
    content['endpoint'] = {'backend': profile.endpoint.backend}
    content['modalities'] = sorted(profile.modalities)
    content['provenance'] = {key: getattr(profile.provenance, key) for key in (
        'checkpoint', 'server_kind', 'quantisation', 'server_version')}
    return _hash(content)


def effective_sampling(suite: Suite) -> dict[str, dict[str, object]]:
    return _normalise_sampling({task.id: dict.fromkeys(_SAMPLING) if task.kind == 'subprocess' else dict(
                          temperature=(task.sampling or Sampling()).temperature,
                          top_p=None, top_k=None, seed=(task.sampling or Sampling()).seed,
                          max_new_tokens=task.max_new_tokens) for task in suite.tasks})


def _normalise_sampling(value: Mapping[str, Mapping[str, object]]) -> dict[str, dict[str, object]]:
    result = {key: dict(entry) for key, entry in value.items()}
    for entry in result.values():
        temperature = entry.get('temperature')
        if isinstance(temperature, (int, float)) and not isinstance(temperature, bool):
            entry['temperature'] = float(temperature) + 0.0
    return result


def _sha(value: object, key: str) -> None:
    if not isinstance(value, str) or re.fullmatch('[0-9a-f]{64}', value) is None:
        raise ValueError(key)


def _mapping(value: object, key: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or any(not isinstance(k, str) for k in value):
        raise ValueError(key)
    return cast(Mapping[str, object], value)


def _sampling(value: object) -> None:
    for entry in _mapping(value, 'sampling').values():
        if set(_mapping(entry, 'sampling')) != _SAMPLING:
            raise ValueError('sampling')
        for key, item in _mapping(entry, 'sampling').items():
            types = (int, float) if key in ('temperature', 'top_p') else (int,)
            if item is not None and (isinstance(item, bool) or not isinstance(item, types)):
                raise ValueError('sampling')
    try:
        canonical_json(value)
    except (ValueError, TypeError):
        raise ValueError('sampling') from None


def compatibility_key(
    *, profile_content_sha256: str, served_model: str | None, served_revision: str | None,
    suite_toml_sha256: str, task_file_sha256: Sequence[str], fixture_index_sha256: str,
    fixture_sha256: Sequence[str], sampling: Mapping[str, Mapping[str, object]],
    scorer_versions: Mapping[str, str], runner_schema_version: str,
) -> str:
    for key, values in (('profile_content_sha256', [profile_content_sha256]),
                        ('suite_toml_sha256', [suite_toml_sha256]), ('task_file_sha256', task_file_sha256),
                        ('fixture_index_sha256', [fixture_index_sha256]), ('fixture_sha256', fixture_sha256)):
        for value in values:
            _sha(value, key)
    _sampling(sampling)
    return _hash(dict(profile_content_sha256=profile_content_sha256, served_model=served_model,
                      served_revision=served_revision, suite_toml_sha256=suite_toml_sha256,
                      task_file_sha256=sorted(task_file_sha256), fixture_index_sha256=fixture_index_sha256,
                      fixture_sha256=sorted(fixture_sha256), sampling=_normalise_sampling(sampling),
                      scorer_versions=scorer_versions, runner_schema_major=schema_major(runner_schema_version)))


def _integer(value: object, key: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(key)
    return value


def requests_block(budget_snapshot: Mapping[str, object], *, probes: int = 0) -> dict[str, object]:
    _integer(probes, 'probes')
    counts = {key: _integer(budget_snapshot.get(key), key) for key in (
        'target-identity', 'judge-identity', 'target', 'judge')}
    total = sum(counts.values())
    if _integer(budget_snapshot.get('total'), 'total') != total:
        raise ValueError('total')
    return dict(budget=_integer(budget_snapshot.get('budget'), 'budget'), requests_total=total + probes,
                requests_by_kind=dict(identity=counts['target-identity'] + counts['judge-identity'],
                                      case=counts['target'], judge=counts['judge'], probe=probes),
                retries=_integer(budget_snapshot.get('retries'), 'retries'), backend_retries=0,
                aborted_reason=budget_snapshot.get('aborted_reason'))


def remote_block(
    ledger_snapshot: Mapping[str, object], budget_snapshot: Mapping[str, object], *,
    decision_path: str | os.PathLike[str], decision_sha256: str, max_requests: int, max_output_tokens: int,
) -> dict[str, object]:
    _integer(max_requests, 'max_requests', 1)
    _integer(max_output_tokens, 'max_output_tokens', 1)
    _sha(decision_sha256, 'decision_sha256')
    if max_output_tokens != ledger_snapshot['cap']:
        raise ValueError('max_output_tokens')
    requests_block(budget_snapshot)
    return dict(decision_path=str(decision_path), decision_sha256=decision_sha256,
                max_requests=max_requests, max_output_tokens=max_output_tokens,
                requests_used=budget_snapshot['total'], output_tokens_used=ledger_snapshot['consumed'],
                **{key: _plain(ledger_snapshot[key]) for key in (
                    'consumed', 'reserved', 'cap_breached', 'breaches', 'aborted_reason')})


_REQUIRED = frozenset(('runner_schema_version', 'run_id', 'kind', 'status', 'aborted_reason',
                       'started_at', 'finished_at', 'environment', 'profile', 'identity', 'sampling',
                       'suite', 'repeats', 'concurrency', 'retention', 'freeze', 'judge', 'evidence_key', 'requests'))


def _keys(value: object, key: str, required: set[str], optional: set[str] | None = None) -> Mapping[str, object]:
    block = _mapping(value, key)
    if not required <= block.keys() or block.keys() - required - (optional or set()):
        raise ValueError(key)
    return block


def _timestamp(value: object, key: str) -> None:
    try:
        if not isinstance(value, str) or utc_timestamp(datetime.fromisoformat(value)) != value:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError(key) from None


def validate_manifest(manifest: Mapping[str, object]) -> None:
    """Reject invalid evidence with key-only diagnostics (never payload values)."""
    for key in sorted(_REQUIRED - manifest.keys()):
        raise ValueError(key)
    for key in sorted(manifest.keys() - _REQUIRED - {'remote', 'source', 'seed_sent', 'streaming'}):
        raise ValueError(key)
    if 'seed_sent' in manifest and not isinstance(manifest['seed_sent'], bool):
        raise ValueError('seed_sent')
    if 'streaming' in manifest:
        streaming = _keys(manifest['streaming'], 'streaming',
                          {'requested', 'backend_supports', 'streamed_cases'})
        if (streaming['requested'] not in ('auto', 'on', 'off')
                or not isinstance(streaming['backend_supports'], bool)):
            raise ValueError('streaming')
        _integer(streaming['streamed_cases'], 'streaming')
    version = manifest['runner_schema_version']
    if not isinstance(version, str):
        raise ValueError('runner_schema_version')
    schema_major(version)
    try:
        run_id = manifest['run_id']
        if not isinstance(run_id, str):
            raise ValueError
        parsed = UUID(run_id)
        if parsed.version != 7 or str(parsed) != run_id:
            raise ValueError
    except (ValueError, AttributeError):
        raise ValueError('run_id') from None
    if manifest['kind'] not in ('live', 'replay', 'rescore'):
        raise ValueError('kind')
    if manifest['kind'] == 'live':
        if 'source' in manifest:
            raise ValueError('source')
    else:
        source = _keys(manifest.get('source'), 'source', {'run_id', 'manifest_sha256', 'status', 'aborted_reason'})
        try:
            identifier = source['run_id']
            if not isinstance(identifier, str) or str(UUID(identifier)) != identifier:
                raise ValueError
            _sha(source['manifest_sha256'], 'source')
            if source['status'] not in ('completed', 'aborted'):
                raise ValueError
            if source['status'] == 'aborted':
                if not isinstance(source['aborted_reason'], str) or not source['aborted_reason'].strip():
                    raise ValueError
            elif source['aborted_reason'] is not None:
                raise ValueError
        except (ValueError, AttributeError):
            raise ValueError('source') from None
    status = manifest['status']
    if status not in ('running', 'completed', 'aborted', 'error'):
        raise ValueError('status')
    _timestamp(manifest['started_at'], 'started_at')
    if status == 'running':
        if manifest['finished_at'] is not None:
            raise ValueError('finished_at')
    else:
        _timestamp(manifest['finished_at'], 'finished_at')
        if cast(str, manifest['finished_at']) < cast(str, manifest['started_at']):
            raise ValueError('finished_at')
    reason = manifest['aborted_reason']
    if (status == 'aborted' and (not isinstance(reason, str) or not reason.strip())
            or status != 'aborted' and reason is not None):
        raise ValueError('aborted_reason')
    env = _keys(manifest['environment'], 'environment', {'wrapper_version', 'python_version', 'hostname'})
    if any(not isinstance(v, str) for v in env.values()):
        raise ValueError('environment')
    if manifest['profile'] is not None:
        profile = _keys(manifest['profile'], 'profile', {
            'name', 'served_name', 'endpoint_label', 'backend', 'provenance', 'verification', 'content_sha256'})
        _sha(profile['content_sha256'], 'profile')
        if any(not isinstance(profile[k], str) for k in ('name', 'served_name', 'endpoint_label', 'backend')):
            raise ValueError('profile')
        provenance = _keys(profile['provenance'], 'profile', {
            'checkpoint', 'server_kind', 'declared_at', 'source', 'quantisation', 'server_version'})
        if any(not isinstance(v, str) and not (k in ('quantisation', 'server_version') and v is None)
               for k, v in provenance.items()):
            raise ValueError('profile')
        if profile['verification'] is not None:
            verification = _keys(profile['verification'], 'profile', {
                'at', 'wrapper_version', 'models_reply_sha256', 'report_sha256', 'server_version'})
            for key in ('models_reply_sha256', 'report_sha256'):
                _sha(verification[key], 'profile')
    identity = _keys(manifest['identity'], 'identity', set(), {
        'model_reply_sha256', 'reported_checkpoint', 'reported_server'})
    if any(not isinstance(v, str) or not v for v in identity.values()):
        raise ValueError('identity')
    if 'model_reply_sha256' in identity:
        _sha(identity['model_reply_sha256'], 'identity')
    _sampling(manifest['sampling'])
    if manifest['suite'] is None:
        if manifest['evidence_key'] is not None:
            raise ValueError('evidence_key')
    else:
        suite = _keys(manifest['suite'], 'suite', {
            'id', 'owner', 'version', 'suite_toml_sha256', 'task_file_sha256',
            'fixture_index_sha256', 'fixture_sha256', 'prompt_sha256'}, {'commit'})
        if any(not isinstance(suite[key], str) for key in ('id', 'owner', 'version', 'commit') if key in suite):
            raise ValueError('suite')
        sampling_keys = set(_mapping(manifest['sampling'], 'sampling'))
        repeat_keys = set(_mapping(manifest['repeats'], 'repeats'))
        if sampling_keys - repeat_keys:
            raise ValueError('repeats')
        if repeat_keys - sampling_keys:
            raise ValueError('sampling')
        if not _mapping(suite['prompt_sha256'], 'suite').keys() <= sampling_keys:
            raise ValueError('suite')
        for key in ('suite_toml_sha256', 'fixture_index_sha256'):
            _sha(suite[key], 'suite')
        hashes = suite['task_file_sha256']
        if not isinstance(hashes, (list, tuple)):
            raise ValueError('suite')
        for value in hashes:
            _sha(value, 'suite')
        for key in ('fixture_sha256', 'prompt_sha256'):
            for value in _mapping(suite[key], 'suite').values():
                _sha(value, 'suite')
        _sha(manifest['evidence_key'], 'evidence_key')
    for value in _mapping(manifest['repeats'], 'repeats').values():
        _integer(value, 'repeats', 1)
    _integer(manifest['concurrency'], 'concurrency', 1)
    retention = _keys(manifest['retention'], 'retention', {'enabled', 'root', 'responses', 'stdout', 'stderr'})
    if any(type(retention[k]) is not bool for k in ('enabled', 'responses', 'stdout', 'stderr')):
        raise ValueError('retention')
    if retention['enabled'] != any(retention[k] for k in ('responses', 'stdout', 'stderr')):
        raise ValueError('retention')
    if retention['root'] is not None and not isinstance(retention['root'], str):
        raise ValueError('retention')
    if retention['enabled'] and not retention['root']:
        raise ValueError('retention')
    freeze = _keys(manifest['freeze'], 'freeze', {
        'cb2_profile_eligible', 'cb3_remote_authorised', 'task_class', 'agentic', 'synthetic_fixtures'})
    if (any(type(freeze[k]) is not bool for k in freeze if k != 'task_class')
            or not isinstance(freeze['task_class'], str)):
        raise ValueError('freeze')
    if ('remote' in manifest) != freeze['cb3_remote_authorised']:
        raise ValueError('remote')
    if 'remote' in manifest:
        if freeze['cb2_profile_eligible']:
            raise ValueError('freeze')
        remote = _keys(manifest['remote'], 'remote', {
            'decision_path', 'decision_sha256', 'max_requests', 'max_output_tokens', 'requests_used',
            'output_tokens_used', 'consumed', 'reserved', 'cap_breached', 'breaches', 'aborted_reason'})
        _sha(remote['decision_sha256'], 'remote')
        for key in ('max_requests', 'max_output_tokens'):
            _integer(remote[key], 'remote', 1)
        for key in ('requests_used', 'output_tokens_used', 'consumed', 'reserved'):
            _integer(remote[key], 'remote')
        if (remote['output_tokens_used'] != remote['consumed'] or type(remote['cap_breached']) is not bool
                or not isinstance(remote['decision_path'], str) or not remote['decision_path']):
            raise ValueError('remote')
        breaches = remote['breaches']
        if not isinstance(breaches, (list, tuple)):
            raise ValueError('remote')
        for value in breaches:
            breach = _keys(value, 'remote', {'request_id', 'reserved', 'reported'})
            for key in ('reserved', 'reported'):
                _integer(breach[key], 'remote')
            if breach['request_id'] is not None and not isinstance(breach['request_id'], str):
                raise ValueError('remote')
        if remote['aborted_reason'] is not None and not isinstance(remote['aborted_reason'], str):
            raise ValueError('remote')
    if manifest['judge'] is not None:
        judge = _keys(manifest['judge'], 'judge', {'profile_name', 'served_name', 'reply_sha256'})
        _sha(judge['reply_sha256'], 'judge')
        if any(not isinstance(v, str) for v in judge.values()):
            raise ValueError('judge')
    requests = _keys(manifest['requests'], 'requests', {
        'budget', 'requests_total', 'requests_by_kind', 'retries', 'backend_retries', 'aborted_reason'})
    counts = _keys(requests['requests_by_kind'], 'requests', {'identity', 'case', 'judge', 'probe'})
    total = sum(_integer(v, 'requests') for v in counts.values())
    for key in ('budget', 'requests_total', 'retries', 'backend_retries'):
        _integer(requests[key], 'requests')
    if requests['requests_total'] != total or requests['backend_retries'] != 0:
        raise ValueError('requests')
    if requests['aborted_reason'] is not None and not isinstance(requests['aborted_reason'], str):
        raise ValueError('requests')
    if 'remote' in manifest and _mapping(manifest['remote'], 'remote')['requests_used'] != (
            total - cast(int, counts['probe'])):
        raise ValueError('remote')
    for key, value in manifest.items():
        try:
            canonical_json(value)
        except (TypeError, ValueError):
            raise ValueError(key) from None


def build_manifest(
    *, profile: ModelProfile | None, suite: Suite | None, retention: RetentionDecision,
    freeze: Mapping[str, object], requests: Mapping[str, object],
    suite_toml_sha256: str | None = None, task_file_sha256: Sequence[str] = (),
    fixture_index_sha256: str | None = None, prompt_sha256: Mapping[str, str] | None = None,
    scorer_versions: Mapping[str, str] | None = None, commit: str | None = None,
    identity: Mapping[str, str] | None = None, judge: Mapping[str, str] | None = None,
    remote: Mapping[str, object] | None = None, kind: str = 'live', concurrency: int = 1,
    sampling: Mapping[str, Mapping[str, object]] | None = None,
    environment: Mapping[str, str] | None = None, clock: Clock = _now,
    random_bytes: Callable[[int], bytes] = os.urandom,
    source: Mapping[str, str] | None = None,
    backend_supports_streaming: bool | None = None,
) -> dict[str, object]:
    now = clock()
    observed = dict(identity or {})
    content_hash = profile_content_sha256(profile) if profile else _hash(None)
    effective = _normalise_sampling(sampling) if sampling is not None else effective_sampling(suite) if suite else {}
    suite_block: dict[str, object] | None = None
    evidence = None
    if suite is not None:
        kinds = {task.scorer.kind for task in suite.tasks if task.kind == 'prompt' and task.scorer is not None}
        if (scorer_versions is None or set(scorer_versions) != kinds
                or any(not isinstance(v, str) or not v for v in scorer_versions.values())):
            raise ValueError('scorer_versions')
        _sha(suite_toml_sha256, 'suite_toml_sha256')
        _sha(fixture_index_sha256, 'fixture_index_sha256')
        assert isinstance(suite_toml_sha256, str) and isinstance(fixture_index_sha256, str)
        fixtures = {f.id: f.sha256 for f in suite.fixtures}
        suite_block = dict(id=suite.id, owner=suite.owner, version=suite.version,
                           suite_toml_sha256=suite_toml_sha256, task_file_sha256=sorted(task_file_sha256),
                           fixture_index_sha256=fixture_index_sha256, fixture_sha256=fixtures,
                           prompt_sha256=dict(prompt_sha256 or {}))
        if commit is not None:
            suite_block['commit'] = commit
        evidence = compatibility_key(
            profile_content_sha256=content_hash, served_model=profile.served_name if profile else None,
            served_revision=observed.get('reported_checkpoint'), suite_toml_sha256=suite_toml_sha256,
            task_file_sha256=task_file_sha256, fixture_index_sha256=fixture_index_sha256,
            fixture_sha256=list(fixtures.values()), sampling=effective, scorer_versions=scorer_versions or {},
            runner_schema_version=RUNNER_SCHEMA_VERSION)
    manifest: dict[str, object] = dict(
        runner_schema_version=RUNNER_SCHEMA_VERSION, run_id=new_run_id(now, random_bytes=random_bytes),
        kind=kind, status='running', aborted_reason=None, started_at=utc_timestamp(now), finished_at=None,
        environment=dict(environment) if environment is not None else dict(
            wrapper_version=__version__, python_version=platform.python_version(), hostname=socket.gethostname()),
        profile=None if profile is None else dict(
            name=profile.name, served_name=profile.served_name, endpoint_label=profile.endpoint.label,
            backend=profile.endpoint.backend, provenance=json_safe(profile.provenance),
            verification=json_safe(profile.verified), content_sha256=content_hash),
        identity=observed, sampling=effective, suite=suite_block,
        repeats={t.id: t.repeats for t in suite.tasks} if suite else {}, concurrency=concurrency,
        retention=retention.to_dict(), freeze=freeze, judge=judge, evidence_key=evidence, requests=requests)
    if kind == 'live':
        manifest['seed_sent'] = False
    if kind == 'live' and backend_supports_streaming is not None:
        modes = {task.stream for task in suite.tasks if task.kind == 'prompt'} if suite else set()
        manifest['streaming'] = dict(requested='on' if modes == {True} else 'off' if modes == {False}
                                     else 'auto', backend_supports=backend_supports_streaming, streamed_cases=0)
    if remote is not None:
        manifest['remote'] = remote
    if source is not None:
        manifest['source'] = dict(source)
    validate_manifest(manifest)
    return cast(dict[str, object], json.loads(canonical_json(manifest)))


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise OSError('short write')
        view = view[written:]


class ManifestWriter:
    """Single-owner lifecycle; validation failures leave the previous file intact."""

    def __init__(
        self, run_dir: str | os.PathLike[str], *, clock: Clock = _now,
        scorer_versions: Mapping[str, str] | None = None,
    ) -> None:
        self._fd = os.open(run_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        self._clock = clock
        # Supply the same scorer versions as build_manifest when identity is
        # first observed during the run. They are needed to rebind K at finish.
        self._scorer_versions = dict(scorer_versions) if scorer_versions is not None else None
        self._manifest: dict[str, object] | None = None
        self._finished = False

    def _write(self, manifest: Mapping[str, object]) -> None:
        if self._fd < 0:
            raise RuntimeError('writer closed')
        data = canonical_json(manifest)
        name = '.manifest-' + os.urandom(16).hex()
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=self._fd)
        failed = False
        try:
            os.fchmod(fd, 0o600)
            _write_all(fd, data)
            os.fsync(fd)
            os.replace(name, 'manifest.json', src_dir_fd=self._fd, dst_dir_fd=self._fd)
            os.fsync(self._fd)
        except BaseException:
            failed = True
            raise
        finally:
            os.close(fd)
            try:
                os.unlink(name, dir_fd=self._fd)
            except FileNotFoundError:
                pass
            except OSError:
                if not failed:
                    raise

    def begin(self, manifest: Mapping[str, object]) -> None:
        if self._manifest is not None:
            raise RuntimeError('manifest already begun')
        validate_manifest(manifest)
        if manifest['status'] != 'running':
            raise ValueError('status')
        if (self._scorer_versions is not None and manifest['suite'] is not None
                and self._evidence_key(manifest) != manifest['evidence_key']):
            raise ValueError('scorer_versions')
        try:
            existing = os.stat('manifest.json', dir_fd=self._fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(existing.st_mode):
                raise ValueError('manifest.json')
        detached = cast(dict[str, object], json.loads(canonical_json(manifest)))
        self._write(detached)
        self._manifest = detached

    def finalise(
        self, *, status: str, finished_at: str | None = None, aborted_reason: str | None = None,
        requests: Mapping[str, object], remote: Mapping[str, object] | None = None,
        identity: Mapping[str, str] | None = None,
        judge: Mapping[str, str] | None = None,
        streamed_cases: int | None = None,
    ) -> None:
        if self._manifest is None or self._finished:
            raise RuntimeError('manifest lifecycle')
        if status == 'running':
            raise ValueError('status')
        if _mapping(self._manifest['freeze'], 'freeze')['cb3_remote_authorised'] and remote is None:
            raise ValueError('remote')
        manifest = dict(self._manifest, status=status, finished_at=(
            utc_timestamp(self._clock()) if finished_at is None else finished_at),
            aborted_reason=aborted_reason, requests=requests)
        if streamed_cases is not None:
            _integer(streamed_cases, 'streaming')
            manifest['streaming'] = dict(_mapping(manifest.get('streaming'), 'streaming'),
                                         streamed_cases=streamed_cases)
        if remote is not None:
            manifest['remote'] = remote
        if judge is not None:
            if manifest['judge'] is not None:
                raise ValueError('judge')
            manifest['judge'] = dict(judge)
        if identity is not None:
            manifest['identity'] = {**_mapping(manifest['identity'], 'identity'), **identity}
        old_identity = _mapping(self._manifest['identity'], 'identity')
        observed = _mapping(manifest['identity'], 'identity')
        if manifest['suite'] is not None and old_identity.get('reported_checkpoint') != observed.get(
                'reported_checkpoint'):
            if self._scorer_versions is None:
                raise ValueError('scorer_versions')
            manifest['evidence_key'] = self._evidence_key(manifest)
        validate_manifest(manifest)
        self._write(manifest)
        self._finished = True

    def _evidence_key(self, manifest: Mapping[str, object]) -> str:
        assert self._scorer_versions is not None
        suite = _mapping(manifest['suite'], 'suite')
        profile = _mapping(manifest['profile'], 'profile') if manifest['profile'] is not None else None
        observed = _mapping(manifest['identity'], 'identity')
        return compatibility_key(
                profile_content_sha256=cast(str, profile['content_sha256']) if profile else _hash(None),
                served_model=cast(str, profile['served_name']) if profile else None,
                served_revision=cast(str | None, observed.get('reported_checkpoint')),
                suite_toml_sha256=cast(str, suite['suite_toml_sha256']),
                task_file_sha256=cast(list[str], suite['task_file_sha256']),
                fixture_index_sha256=cast(str, suite['fixture_index_sha256']),
                fixture_sha256=list(cast(Mapping[str, str], suite['fixture_sha256']).values()),
                sampling=cast(Mapping[str, Mapping[str, object]], manifest['sampling']),
                scorer_versions=self._scorer_versions,
                runner_schema_version=cast(str, manifest['runner_schema_version']))

    def close(self) -> None:
        if self._fd >= 0:
            os.close(self._fd)
            self._fd = -1

    def __enter__(self) -> ManifestWriter:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 tb: TracebackType | None) -> None:
        self.close()
