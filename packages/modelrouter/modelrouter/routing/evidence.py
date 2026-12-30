"""Read-only qualification and pooled aggregation of offline run evidence."""

import hashlib
import json
import math
import os
import pwd
import stat
import tomllib
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any, cast

from modelrouter.evals.model import Case, EvalConfigError, Score, Suite
from modelrouter.evals.security import (
    DEFAULT_ALLOWED_ROOTS,
    protected_rule,
    read_validated,
    suite_path,
    validate_path,
    validate_results_root,
)
from modelrouter.evals.suite import load_suite
from modelrouter.profiles import ModelProfile

from .policy import RoutingPolicy

_MAX_RUN_FILE_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class SuiteEvidence:
    suite_id: str
    key: str | None
    runs: tuple[str, ...]
    excluded: Mapping[str, int]
    attempts: int
    judged_attempts: int
    pass_rate: float | None
    agreement: float | None
    latency_p50_ms: int | None
    latency_p95_ms: int | None
    latencies_ms: tuple[int, ...]
    status: str
    eligible: bool
    ttft_p50_ms: int | None = None
    ttft_p95_ms: int | None = None
    ttft_n: int = 0
    ttfts_ms: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, 'excluded', MappingProxyType(dict(self.excluded)))


def _percentile(values: tuple[int, ...], q: float) -> int | None:
    return values[math.ceil(q * len(values)) - 1] if values else None


def _read_run_file(path: Path, root: Path) -> bytes:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError('file-type')
    return read_validated(validate_path(path, allowed_roots=(root,)), max_bytes=_MAX_RUN_FILE_BYTES)


def _object(data: bytes) -> dict[str, Any]:
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError('record')
    json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')
    return cast(dict[str, Any], value)


def _records(data: bytes) -> list[dict[str, Any]]:
    records = [_object(line) for line in data.splitlines()]
    for record in records:
        case = Case(**record['case'])
        if (any(not isinstance(v, str) or not v for v in (case.id, case.task_id, case.suite_id))
                or type(case.repeat) is not int or case.repeat < 1
                or case.fixture_id is not None and not isinstance(case.fixture_id, str)
                or record['verdict'] not in ('pass', 'fail', 'skipped', 'error')
                or not isinstance(record['reason'], str)):
            raise ValueError('record')
        latency = record.get('latency_ms')
        if latency is not None and (type(latency) is not int or latency < 0):
            raise ValueError('latency_ms')
        record['case'] = asdict(case)
        if record.get('score') is not None:
            record['score'] = Score(**record['score']).to_dict()
    return records


def _root(path: Path, allowed_roots: tuple[str | os.PathLike[str], ...]) -> Path | None:
    try:
        if os.path.lexists(path):
            return validate_results_root(path, allowed_roots=allowed_roots)
        if not path.is_absolute() or '~' in str(path):
            raise ValueError('results-root')
        normalised = PurePosixPath(os.path.normpath(path))
        roots = [PurePosixPath(os.path.normpath(r)) for r in allowed_roots]
        containing = [r for r in roots if normalised.is_relative_to(r)]
        home = PurePosixPath(pwd.getpwuid(os.getuid()).pw_dir)
        if not containing or any(protected_rule(p, home=home) for p in (PurePosixPath(path), normalised)):
            raise ValueError('results-root')
        ancestor = Path(normalised)
        while not os.path.lexists(ancestor):
            ancestor = ancestor.parent
        for allowed in containing:
            if not os.path.lexists(allowed) and allowed.is_relative_to(ancestor):
                if any(os.path.lexists(p / '.git') for p in (ancestor, *ancestor.parents)):
                    raise ValueError('results-root')
                return None
        validate_results_root(ancestor, allowed_roots=allowed_roots)
        return None
    except (EvalConfigError, ValueError, OSError, KeyError):
        raise ValueError('results-root') from None


def _consistent_records(records: list[dict[str, Any]], manifest: Mapping[str, Any], suite: Suite) -> bool:
    expected = {f'{task.id}.{i}': (task.id, i, task.fixture)
                for task in suite.tasks for i in range(1, task.repeats + 1)}
    seen: set[str] = set()
    for record in records:
        case = record['case']
        identifier = case['id']
        if (identifier in seen or identifier not in expected
                or expected[identifier] != (case['task_id'], case['repeat'], case['fixture_id'])
                or case['suite_id'] != suite.id or case['task_id'] not in manifest['repeats']):
            return False
        seen.add(identifier)
    return manifest['status'] != 'completed' or seen == set(expected)


def collect_evidence(
    profile: ModelProfile, suite_id: str, *, results_root: str | os.PathLike[str],
    suites_root: str | os.PathLike[str], policy: RoutingPolicy, now: datetime | None = None,
    allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS,
) -> SuiteEvidence:
    from modelrouter.evals.manifest import (
        RUNNER_SCHEMA_VERSION,
        compatibility_key,
        effective_sampling,
        profile_content_sha256,
        validate_manifest,
    )
    from modelrouter.evals.scorers import scorer_versions_for

    current = now if now is not None else datetime.now(UTC)
    if current.utcoffset() is None:
        raise ValueError('now')
    root = _root(Path(results_root), allowed_roots)
    parts = suite_id.split('/')
    if len(parts) != 2 or any(not p or p in ('.', '..') for p in parts):
        raise ValueError('suite-id')
    directory = Path(suites_root).joinpath(*parts)
    suite = load_suite(directory, allowed_roots=allowed_roots)

    def read(path: Path) -> bytes:
        return read_validated(validate_path(path, allowed_roots=(), suite_dir=directory))

    def sha(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    suite_bytes = read(directory / 'suite.toml')
    declared = tomllib.loads(suite_bytes.decode())
    suite_hash = sha(suite_bytes)
    task_hashes = sorted(sha(read(suite_path(directory, name))) for name in declared['tasks'])
    fixture_index = sha(read(directory / 'fixtures.toml'))
    fixtures_match = all(sha(read_validated(validate_path(f.path, suite_dir=directory,
                                                        allowed_roots=allowed_roots))) == f.sha256
                         for f in suite.fixtures)
    content_hash = profile_content_sha256(profile)
    sampling = effective_sampling(suite)
    versions = scorer_versions_for(suite)
    tasks = {task.id: task for task in suite.tasks}
    excluded: Counter[str] = Counter()
    qualified: list[tuple[datetime, str, str, list[dict[str, Any]]]] = []
    if root is not None:
        root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            for name in os.listdir(root_fd):
                if not stat.S_ISDIR(os.stat(name, dir_fd=root_fd, follow_symlinks=False).st_mode):
                    continue
                try:
                    manifest = _object(_read_run_file(root / name / 'manifest.json', root))
                    validate_manifest(manifest)
                    records = _records(_read_run_file(root / name / 'cases.jsonl', root))
                    started = datetime.fromisoformat(manifest['started_at'])
                    if started > current:
                        raise ValueError('future')
                except (EvalConfigError, ValueError, TypeError, KeyError, OSError, UnicodeError, RecursionError):
                    excluded['invalid'] += 1
                    continue
                reason = None
                if manifest['kind'] != 'live':
                    reason = 'kind'
                elif manifest['status'] != 'completed':
                    reason = 'status'
                elif manifest['profile'] is None or manifest['profile']['name'] != profile.name:
                    reason = 'profile'
                elif manifest['suite'] is None or manifest['suite']['id'] != suite.id:
                    reason = 'suite'
                elif started < current - timedelta(days=policy.max_evidence_age_days):
                    reason = 'stale'
                else:
                    expected = compatibility_key(
                        profile_content_sha256=content_hash, served_model=profile.served_name,
                        served_revision=manifest['identity'].get('reported_checkpoint'),
                        suite_toml_sha256=suite_hash, task_file_sha256=task_hashes,
                        fixture_index_sha256=fixture_index, fixture_sha256=[f.sha256 for f in suite.fixtures],
                        sampling=sampling, scorer_versions=versions, runner_schema_version=RUNNER_SCHEMA_VERSION)
                    if not fixtures_match or manifest['evidence_key'] != expected:
                        reason = 'key'
                if reason is None and not _consistent_records(records, manifest, suite):
                    reason = 'invalid'
                if reason is not None:
                    excluded[reason] += 1
                else:
                    qualified.append((started, name, manifest['evidence_key'], records))
        finally:
            os.close(root_fd)
    qualified.sort(key=lambda r: (r[0], r[1]), reverse=True)
    key = qualified[0][2] if qualified else None
    counted: list[tuple[datetime, str, str, list[dict[str, Any]]]] = []
    for run in qualified:
        if run[2] != key:
            excluded['key-group'] += 1
        elif len(counted) >= policy.max_runs:
            excluded['cutoff'] += 1
        else:
            counted.append(run)
    attempts = passed = judged = 0
    verdicts: dict[str, Counter[str]] = defaultdict(Counter)
    latencies = []
    ttfts = []
    for _, _, _, records in counted:
        for record in records:
            task = tasks[record['case']['task_id']]
            if task.scorer is not None and task.scorer.kind == 'judge':
                judged += 1
                continue
            attempts += 1
            score = record.get('score')
            passed += score is not None and score['status'] == 'scored' and score['value'] >= policy.pass_threshold
            verdicts[task.id][record['verdict']] += 1
            if record.get('latency_ms') is not None:
                latencies.append(record['latency_ms'])
            ttft = record.get('ttft_ms')
            if type(ttft) is int and ttft >= 0:
                ttfts.append(ttft)
    ttft_times = tuple(sorted(ttfts))
    times = tuple(sorted(latencies))
    rate = passed / attempts if attempts else None
    agreement = sum(max(v.values()) for v in verdicts.values()) / attempts if attempts else None
    sufficient = len(counted) >= policy.min_runs
    eligible = (sufficient and rate is not None and agreement is not None
                and rate >= policy.pass_threshold and agreement >= policy.min_agreement)
    return SuiteEvidence(suite_id, key, tuple(r[1] for r in counted), excluded, attempts, judged, rate, agreement,
                         _percentile(times, .5), _percentile(times, .95), times,
                         'ok' if eligible else 'below-threshold' if sufficient else 'insufficient', eligible,
                         _percentile(ttft_times, .5), _percentile(ttft_times, .95), len(ttft_times), ttft_times)
