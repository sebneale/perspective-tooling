"""Immutable eval contracts. Seed 0 is the reproducible sampling default.

JSON payloads are frozen recursively; serialization returns fresh, sorted dicts.
Limits use seconds, bytes and descriptor counts, as named by their fields.
"""
from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from modelrouter.exceptions import ConfigurationError

type JSON = None | bool | int | float | str | tuple[JSON, ...] | Mapping[str, JSON]
DEFAULT_SEED = 0


class EvalConfigError(ConfigurationError):
    """An eval configuration or precondition failed, before execution."""

    exit_code = 2


def freeze(value: object) -> JSON:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    if isinstance(value, (tuple, list)):
        return tuple(freeze(v) for v in value)
    if isinstance(value, Mapping) and all(isinstance(k, str) for k in value):
        return MappingProxyType({k: freeze(v) for k, v in sorted(value.items())})
    raise EvalConfigError('invalid JSON value')


def json_safe(value: object) -> object:
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: json_safe(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {k: json_safe(v) for k, v in sorted(value.items())}
    if isinstance(value, tuple):
        return [json_safe(v) for v in value]
    if isinstance(value, Path):
        return str(value)
    return value


def positive(value: object, name: str, *, integer: bool = False) -> None:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or (integer and not isinstance(value, int))
            or (isinstance(value, float) and not math.isfinite(value)) or value <= 0):
        raise EvalConfigError(f'{name} must be positive and finite')


def regex(value: str | None) -> None:
    if value is not None:
        try:
            re.compile(value)
        except (re.error, TypeError):
            raise EvalConfigError('invalid regex') from None


@dataclass(frozen=True, slots=True)
class Sampling:
    temperature: float = 0.0
    seed: int = DEFAULT_SEED

    def __post_init__(self) -> None:
        if (isinstance(self.temperature, bool) or not isinstance(self.temperature, (int, float))
                or (isinstance(self.temperature, float) and not math.isfinite(self.temperature))
                or self.temperature < 0):
            raise EvalConfigError('invalid temperature')
        if type(self.seed) is not int:
            raise EvalConfigError('seed must be an integer')


@dataclass(frozen=True, slots=True)
class Limits:
    cpu_soft_s: int = 30
    cpu_hard_s: int = 35
    as_bytes: int = 2 * 1024**3
    nofile: int = 64
    fsize_bytes: int = 16 * 1024**2
    wall_s: int = 60
    stdout_bytes: int = 1024**2
    stderr_bytes: int = 256 * 1024

    def __post_init__(self) -> None:
        for name, ceiling in LIMIT_CEILINGS.items():
            value = getattr(self, name)
            positive(value, name, integer=True)
            if value > ceiling:
                raise EvalConfigError(f'{name} exceeds ceiling')
        if self.cpu_soft_s > self.cpu_hard_s:
            raise EvalConfigError('CPU soft limit exceeds hard limit')


LIMIT_CEILINGS: Mapping[str, int] = MappingProxyType({
    'cpu_soft_s': 120, 'cpu_hard_s': 120, 'as_bytes': 4 * 1024**3, 'nofile': 256,
    'fsize_bytes': 64 * 1024**2, 'wall_s': 300, 'stdout_bytes': 8 * 1024**2, 'stderr_bytes': 2 * 1024**2,
})


@dataclass(frozen=True, slots=True)
class RetentionPolicy:
    responses: bool = False
    stdout: bool = False
    stderr: bool = False


@dataclass(frozen=True, slots=True)
class JudgeSpec:
    model: str
    prompt_template: str
    profile: str | None = None


ScorerKind = Literal['exact', 'normalised', 'json_schema', 'regex', 'contains', 'not_contains',
                     'unit_tests', 'wer', 'recall_at_k', 'judge']
ReplayClass = Literal['pure', 'executed-code', 'judge']


@dataclass(frozen=True, slots=True)
class ScorerSpec:
    kind: ScorerKind
    replay_class: ReplayClass | None = None

    def __post_init__(self) -> None:
        if self.kind not in ('exact', 'normalised', 'json_schema', 'regex', 'contains', 'not_contains',
                             'unit_tests', 'wer', 'recall_at_k', 'judge'):
            raise EvalConfigError('invalid scorer kind')
        derived = 'executed-code' if self.kind == 'unit_tests' else 'judge' if self.kind == 'judge' else 'pure'
        if self.replay_class is not None and self.replay_class != derived:
            raise EvalConfigError('scorer replay_class mismatch')
        object.__setattr__(self, 'replay_class', derived)


@dataclass(frozen=True, slots=True)
class Expected:
    text: str | None = None
    regex: str | None = None
    json_schema: Mapping[str, JSON] | None = None
    items: tuple[str, ...] | None = None
    k: int | None = None
    unit_tests: tuple[str, ...] | None = None
    rubric: str | None = None

    def __post_init__(self) -> None:
        regex(self.regex)
        if self.json_schema is not None:
            try:
                object.__setattr__(self, 'json_schema', freeze(self.json_schema))
            except RecursionError:
                raise EvalConfigError('invalid JSON schema') from None
        for name in ('items', 'unit_tests'):
            value = getattr(self, name)
            if value is not None:
                if not isinstance(value, (list, tuple)):
                    raise EvalConfigError(f'{name} must be a sequence of strings')
                values = tuple(value)
                if any(not isinstance(item, str) for item in values):
                    raise EvalConfigError(f'{name} must be a sequence of strings')
                object.__setattr__(self, name, values)
        if self.k is not None:
            positive(self.k, 'k', integer=True)


@dataclass(frozen=True, slots=True)
class SubprocessExpect:
    exit_code: int
    stdout_regex: str | None = None
    stdout_json_schema: Mapping[str, JSON] | None = None
    stderr_regex: str | None = None

    def __post_init__(self) -> None:
        if type(self.exit_code) is not int:
            raise EvalConfigError('exit_code must be an integer')
        regex(self.stdout_regex)
        regex(self.stderr_regex)
        if self.stdout_json_schema is not None:
            try:
                object.__setattr__(self, 'stdout_json_schema', freeze(self.stdout_json_schema))
            except RecursionError:
                raise EvalConfigError('invalid JSON schema') from None


@dataclass(frozen=True, slots=True)
class SubprocessSpec:
    argv: tuple[str, ...]
    expect: SubprocessExpect
    env: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if not self.argv or any(not isinstance(v, str) or '\0' in v for v in self.argv) or not self.argv[0]:
            raise EvalConfigError('invalid subprocess argv')
        if any(not isinstance(k, str) or not k or '=' in k or '\0' in k
               or not isinstance(v, str) or '\0' in v for k, v in self.env.items()):
            raise EvalConfigError('invalid subprocess env')
        object.__setattr__(self, 'argv', tuple(self.argv))
        object.__setattr__(self, 'env', MappingProxyType(dict(self.env)))


@dataclass(frozen=True, slots=True)
class Task:
    id: str
    description: str
    timeout_s: float
    kind: Literal['prompt', 'subprocess'] = 'prompt'
    prompt_template: str | None = None
    fixture: str | None = None
    scorer: ScorerSpec | None = None
    expected: Expected | None = None
    max_new_tokens: int | None = None
    sampling: Sampling | None = None
    repeats: int = 3
    tags: tuple[str, ...] = ()
    subprocess: SubprocessSpec | None = None
    stream: bool | None = None

    def __post_init__(self) -> None:
        if self.stream is not None and type(self.stream) is not bool:
            raise EvalConfigError('stream must be a boolean or None')
        positive(self.timeout_s, 'timeout_s')
        positive(self.repeats, 'repeats', integer=True)
        object.__setattr__(self, 'tags', tuple(self.tags))
        if self.kind == 'prompt':
            positive(self.max_new_tokens, 'max_new_tokens', integer=True)
            if (self.prompt_template is None or self.scorer is None
                    or self.expected is None or self.subprocess is not None):
                raise EvalConfigError('prompt task requires prompt_template, scorer and expected')
            if self.sampling is None:
                object.__setattr__(self, 'sampling', Sampling())
            required = {'exact': ('text',), 'normalised': ('text',), 'contains': ('text',),
                        'not_contains': ('text',), 'wer': ('text',), 'regex': ('regex',),
                        'json_schema': ('json_schema',), 'recall_at_k': ('items', 'k'),
                        'unit_tests': ('unit_tests',), 'judge': ('rubric',)}
            if any(getattr(self.expected, name) is None for name in required[self.scorer.kind]):
                raise EvalConfigError('scorer missing expected fields')
        elif self.kind == 'subprocess':
            if self.subprocess is None or any(v is not None for v in (
                    self.prompt_template, self.scorer, self.expected, self.max_new_tokens, self.sampling)):
                raise EvalConfigError('invalid subprocess task fields')
        else:
            raise EvalConfigError('invalid task kind')


@dataclass(frozen=True, slots=True)
class Fixture:
    id: str
    path: Path
    sha256: str
    kind: str
    unprotected: bool
    synthetic: bool
    source_note: str

    def __post_init__(self) -> None:
        if self.unprotected is not True or self.synthetic is not True:
            raise EvalConfigError('fixture must be unprotected and synthetic')
        if re.fullmatch('[0-9a-f]{64}', self.sha256) is None:
            raise EvalConfigError('invalid fixture SHA-256')


@dataclass(frozen=True, slots=True)
class Suite:
    id: str
    owner: str
    version: str
    category: str
    task_class: str
    tasks: tuple[Task, ...]
    fixtures: tuple[Fixture, ...] = ()
    judge: JudgeSpec | None = None
    judge_gates: bool = False
    retention: RetentionPolicy = RetentionPolicy()
    requires_model: bool = True
    limits: Limits = Limits()
    subprocess_env_allowlist: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ('tasks', 'fixtures', 'subprocess_env_allowlist'):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not self.tasks:
            raise EvalConfigError('suite requires tasks')
        if self.judge_gates and self.judge is None:
            raise EvalConfigError('judge_gates requires judge')
        if self.requires_model != any(t.kind == 'prompt' for t in self.tasks):
            raise EvalConfigError('requires_model inconsistent with tasks')
        for entries in (self.tasks, self.fixtures):
            if len({entry.id for entry in entries}) != len(entries):
                raise EvalConfigError('duplicate declared id')
        for task in self.tasks:
            if task.fixture is not None and task.fixture not in {f.id for f in self.fixtures}:
                raise EvalConfigError('task names undeclared fixture')
            if task.subprocess is not None:
                if set(task.subprocess.env) - set(self.subprocess_env_allowlist):
                    raise EvalConfigError('subprocess env outside allowlist')
                if task.timeout_s > self.limits.wall_s:
                    raise EvalConfigError('subprocess timeout exceeds wall limit')


@dataclass(frozen=True, slots=True)
class Case:
    suite_id: str
    task_id: str
    repeat: int
    id: str
    fixture_id: str | None = None


def case_identity(suite_id: str, task_id: str, repeat: int, fixture_id: str | None) -> Case:
    """Build the shared runner/scenario identity for a task repeat."""
    return Case(suite_id, task_id, repeat, f'{task_id}.{repeat}', fixture_id)


@dataclass(frozen=True, slots=True)
class Score:
    value: float
    label: str
    details: Mapping[str, JSON] = field(default_factory=lambda: MappingProxyType({}))
    deterministic: bool = True
    status: Literal['scored', 'skipped', 'error'] = 'scored'
    reason: str = ''

    def __post_init__(self) -> None:
        if (isinstance(self.value, bool) or not isinstance(self.value, (int, float))
                or not 0 <= self.value <= 1):
            raise EvalConfigError('score value outside [0, 1]')
        if not isinstance(self.label, str) or type(self.deterministic) is not bool or not isinstance(self.reason, str):
            raise EvalConfigError('invalid score metadata')
        if self.status not in ('scored', 'skipped', 'error') or (self.status != 'scored' and not self.reason.strip()):
            raise EvalConfigError('invalid score status/reason')
        if not isinstance(self.details, Mapping):
            raise EvalConfigError('score details must be a mapping')
        object.__setattr__(self, 'details', freeze(self.details))

    def to_dict(self) -> dict[str, object]:
        return {f.name: json_safe(getattr(self, f.name)) for f in fields(self)}


@dataclass(frozen=True, slots=True)
class CaseResult:
    case: Case
    verdict: Literal['pass', 'fail', 'skipped', 'error']
    reason: str
    output: JSON = None
    score: Score | None = None
    latency_ms: int | None = None
    usage: Mapping[str, JSON] | None = None
    error: str | None = None
    attempts: int = 0
    judge_attempts: int = 0
    retry_delays_ms: tuple[int, ...] = ()
    model: str | None = None
    profile: str | None = None
    exit_code: int | None = None
    duration_ms: int | None = None
    stdout_sha256: str | None = None
    stderr_sha256: str | None = None
    truncated: bool = False
    streamed: bool = False
    ttft_ms: int | None = None
    ttft_reason: str | None = None
    ttfr_ms: int | None = None
    n_text_deltas: int = 0
    n_reasoning_deltas: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, 'output', freeze(self.output))
        if self.usage is not None:
            object.__setattr__(self, 'usage', freeze(self.usage))
        object.__setattr__(self, 'retry_delays_ms', tuple(self.retry_delays_ms))

    def to_dict(self) -> dict[str, object]:
        return {f.name: json_safe(getattr(self, f.name)) for f in fields(self)}


def timing_summary(results: Iterable[CaseResult]) -> dict[str, int | None]:
    """Nearest-rank runner timings for attempts with a TTFT value or null reason."""
    generation = [r for r in results if r.ttft_ms is not None or r.ttft_reason is not None]
    text = sorted(r.ttft_ms for r in generation if r.ttft_ms is not None)
    reasoning = sorted(r.ttfr_ms for r in generation if r.ttfr_ms is not None)
    def percentile(values: list[int], q: float) -> int | None:
        return values[math.ceil(q * len(values)) - 1] if values else None
    return dict(ttft_p50_ms=percentile(text, .5), ttft_p95_ms=percentile(text, .95),
                ttft_n=len(text), ttft_null_n=len(generation) - len(text),
                ttfr_p50_ms=percentile(reasoning, .5), ttfr_p95_ms=percentile(reasoning, .95),
                ttfr_n=len(reasoning))
