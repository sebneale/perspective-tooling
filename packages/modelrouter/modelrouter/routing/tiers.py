"""Schema-1 tier policy and request constraints evaluated before execution."""

import hashlib
import math
import os
import re
import tomllib
from collections.abc import Mapping, Set
from dataclasses import dataclass, replace
from importlib.resources import files
from pathlib import Path
from types import MappingProxyType
from typing import ClassVar, Literal

from modelrouter.utils._env import getenv

from ._ids import secret_shaped
from .policy import TASK_CLASSES, _integer, _read_override, _strings, _table

POLICY_SCHEMA_VERSION = 1

_EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
_LAUNCH = ('harness', 'cli')
_SLUG = re.compile('[a-z][a-z0-9-]*')


@dataclass(frozen=True, slots=True)
class AgentEntry:
    runner: str
    model: str
    family: str
    enabled: bool
    effort: str
    efforts: tuple[str, ...]
    launch: tuple[str, ...]
    service_tier: str | None
    budget_usd: int | float | None
    kind: ClassVar[Literal['agent']] = 'agent'

    @property
    def destination(self) -> str:
        return f'{self.runner}/{self.model}'


@dataclass(frozen=True, slots=True)
class CallEntry:
    profile: str
    task_class: str
    family: str
    enabled: bool
    kind: ClassVar[Literal['call']] = 'call'

    @property
    def destination(self) -> str:
        return self.profile


type Entry = AgentEntry | CallEntry


@dataclass(frozen=True, slots=True)
class Tier:
    rank: int
    chain: tuple[Entry, ...]


@dataclass(frozen=True, slots=True)
class Gate:
    min_tier: str
    independent: bool


@dataclass(frozen=True, slots=True)
class Cooldown:
    default_s: int
    max_s: int


@dataclass(frozen=True, slots=True)
class TierPolicy:
    tiers: Mapping[str, Tier]
    gates: Mapping[str, Gate]
    data_classes: Mapping[str, str]
    cooldown: Cooldown
    source: Literal['packaged', 'override']
    sha256: str


def _members(value: object, key: str) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise ValueError(key)
    return value


def _string(value: object, key: str) -> str:
    if not isinstance(value, str):
        raise ValueError(key)
    return value


def _bool(value: object, key: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(key)
    return value


def _choices(value: object, key: str, allowed: tuple[str, ...]) -> tuple[str, ...]:
    items = _strings(value, key)
    if not items or len(set(items)) != len(items) or set(items).difference(allowed):
        raise ValueError(key)
    return items


def _parse_entry(value: object, profiles: set[str] | None) -> Entry:
    entry = _members(value, 'chain entry')
    family = _string(entry.get('family'), 'family')
    if not _SLUG.fullmatch(family):
        raise ValueError('family')
    enabled = _bool(entry.get('enabled', True), 'enabled')
    common = {'kind', 'family'}
    if entry.get('kind') == 'call':
        _table(entry, common | {'profile', 'task_class'}, optional=('enabled',))
        profile = _string(entry['profile'], 'profile')
        task = _string(entry['task_class'], 'task_class')
        if (profiles is not None and profile not in profiles) or task not in TASK_CLASSES:
            raise ValueError('unknown profile or task_class')
        return CallEntry(profile, task, family, enabled)
    if entry.get('kind') != 'agent':
        raise ValueError('kind')
    runner = _string(entry.get('runner'), 'runner')
    keys = common | {'runner', 'model', 'effort', 'efforts'}
    optional = ['enabled']
    if runner == 'claude':
        keys.add('launch')
        optional.append('budget_usd')
    elif runner == 'codex':
        optional.append('service_tier')
    elif runner != 'gemini':
        raise ValueError('runner')
    _table(entry, keys, optional=tuple(optional))
    model = _string(entry['model'], 'model')
    if not re.fullmatch('[a-z0-9][a-z0-9_.-]{0,63}', model) or secret_shaped(model):
        raise ValueError('model')
    efforts = _choices(entry['efforts'], 'efforts', _EFFORTS)
    effort = _string(entry['effort'], 'effort')
    if effort not in efforts:
        raise ValueError('effort')
    launch = _choices(entry['launch'], 'launch', _LAUNCH) if 'launch' in entry else ()
    service = _string(entry['service_tier'], 'service_tier') if 'service_tier' in entry else None
    if service is not None and not _SLUG.fullmatch(service):
        raise ValueError('service_tier')
    budget = entry.get('budget_usd')
    if budget is not None and (
        isinstance(budget, bool) or not isinstance(budget, (int, float)) or budget <= 0
        or (isinstance(budget, float) and not math.isfinite(budget))
    ):
        raise ValueError('budget_usd')
    return AgentEntry(runner, model, family, enabled, effort, efforts, launch, service, budget)


def packaged_served_names() -> dict[str, str]:
    registry = files('modelrouter.profiles').joinpath('registry.toml').read_bytes()
    return {item['name']: item['served_name'] for item in tomllib.loads(registry.decode())['profiles']}


def parse_tier_policy(data: bytes) -> TierPolicy:
    """Check fixture or caller-supplied base bytes against the packaged profile vocabulary."""
    return _parse_policy(data, set(packaged_served_names()))


def _parse_policy(data: bytes, profiles: set[str] | None) -> TierPolicy:
    """Parse trusted base bytes using schema rules alone."""
    if not isinstance(data, bytes):
        raise ValueError('tier policy bytes required')
    document = _table(tomllib.loads(data.decode()), {'schema_version', 'tiers', 'gates', 'data_classes', 'cooldown'})
    if _integer(document['schema_version'], 'schema_version', 1) != POLICY_SCHEMA_VERSION:
        raise ValueError('schema_version')
    tiers = {}
    families: dict[str, str] = {}
    for name, raw in _members(document['tiers'], 'tiers').items():
        tier = _table(raw, {'rank', 'chain'})
        rank = _integer(tier['rank'], 'rank', 1)
        if not isinstance(tier['chain'], list):
            raise ValueError('chain')
        chain = tuple(_parse_entry(value, profiles) for value in tier['chain'])
        for entry in chain:
            if families.setdefault(entry.destination, entry.family) != entry.family:
                raise ValueError('inconsistent destination family')
        tiers[name] = Tier(rank, chain)
    gates = {}
    for name, raw in _members(document['gates'], 'gates').items():
        gate = _table(raw, {'min_tier', 'independent'})
        minimum = _string(gate['min_tier'], 'min_tier')
        if minimum not in tiers:
            raise ValueError('min_tier')
        gates[name] = Gate(minimum, _bool(gate['independent'], 'independent'))
    classes = {}
    for name, raw in _members(document['data_classes'], 'data_classes').items():
        locality = _string(_table(raw, {'locality'})['locality'], 'locality')
        if locality not in ('any', 'local-only'):
            raise ValueError('locality')
        classes[name] = locality
    cooldown = _table(document['cooldown'], {'default_s', 'max_s'})
    default_s = _integer(cooldown['default_s'], 'default_s', 0)
    max_s = _integer(cooldown['max_s'], 'max_s', 0)
    if default_s > max_s:
        raise ValueError('cooldown default_s exceeds max_s')
    return TierPolicy(MappingProxyType(tiers), MappingProxyType(gates), MappingProxyType(classes),
                      Cooldown(default_s, max_s), 'packaged', hashlib.sha256(data).hexdigest())


def _identity(entry: Entry) -> tuple[str, str, str]:
    if isinstance(entry, CallEntry):
        return entry.kind, entry.profile, entry.task_class
    return entry.kind, entry.runner, entry.model


def _validate_override(policy: TierPolicy, base: TierPolicy) -> None:
    if policy.tiers.keys() != base.tiers.keys() or policy.gates != base.gates:
        raise ValueError('tier or gate mismatch')
    for name, tier in policy.tiers.items():
        original = base.tiers[name]
        if tier.rank != original.rank:
            raise ValueError('rank')
        remaining = {_identity(entry): entry for entry in original.chain}
        for entry in tier.chain:
            trusted = remaining.pop(_identity(entry), None)
            if trusted is None or entry.family != trusted.family:
                raise ValueError('chain membership or family')
            if isinstance(entry, AgentEntry) and isinstance(trusted, AgentEntry):
                if set(entry.efforts).difference(trusted.efforts) or set(entry.launch).difference(trusted.launch):
                    raise ValueError('efforts or launch widened')
                if entry.launch != tuple(mode for mode in trusted.launch if mode in entry.launch):
                    raise ValueError('launch reordered')
    if base.data_classes.keys() - policy.data_classes.keys():
        raise ValueError('missing data class')
    for name, locality in policy.data_classes.items():
        if locality == 'any' and base.data_classes.get(name) != 'any':
            raise ValueError('data class locality widened')


def packaged_tier_policy() -> TierPolicy:
    # Override membership is checked against the installed tier resource.
    return _parse_policy(files(__package__).joinpath('tiers.toml').read_bytes(), None)


def load_tier_policy(path: str | os.PathLike[str] | None = None, *, base: TierPolicy | None = None) -> TierPolicy:
    """Load the packaged policy or a complete, authority-checked override."""
    selected = path if path is not None else getenv('TIER_POLICY') or None
    if selected is None or base is None:
        packaged = parse_tier_policy(files(__package__).joinpath('tiers.toml').read_bytes())
        if selected is None:
            return packaged
        base = packaged
    policy = _parse_policy(_read_override(Path(selected)), None)
    _validate_override(policy, base)
    return replace(policy, source='override')


@dataclass(frozen=True, slots=True)
class Constraint:
    name: str
    entry_index: int | None
    inputs: Mapping[str, object]


class ConstraintRefused(ValueError):
    def __init__(self, message: str, constraint: Constraint) -> None:
        super().__init__(message)
        self.constraint = constraint


@dataclass(frozen=True, slots=True)
class EvaluatedEntry:
    entry: Entry
    effort: str | None
    skip_reason: str | None


@dataclass(frozen=True, slots=True)
class Evaluation:
    chain: tuple[EvaluatedEntry, ...]
    constraints: tuple[Constraint, ...]


def _evaluate_entry(entry: Entry, index: int, constraints: list[Constraint], *,
                    shape: str, effort: str | None, authors: tuple[str, ...],
                    data_class: str, locality: str, sandbox: str | None = None) -> EvaluatedEntry:
    def record(name: str, **inputs: object) -> None:
        constraints.append(Constraint(name, index, MappingProxyType(inputs)))

    default = entry.effort if isinstance(entry, AgentEntry) else None
    if not entry.enabled:
        return EvaluatedEntry(entry, default, 'disabled: entry')

    record('shape', shape=shape, kind=entry.kind)
    if shape == 'agent' and isinstance(entry, CallEntry):
        return EvaluatedEntry(entry, default, 'constraint: shape')

    allowed = entry.efforts if isinstance(entry, AgentEntry) else ()
    record('effort', effort=effort, default=default, efforts=allowed)
    if effort is not None and effort not in allowed:
        return EvaluatedEntry(entry, default, 'constraint: effort unsupported')
    effective = default if effort is None else effort

    if sandbox is not None:
        record('sandbox', sandbox=sandbox, kind=entry.kind)
        if sandbox not in ('read-only', 'workspace-write'):
            return EvaluatedEntry(entry, effective, 'constraint: sandbox unsupported')

    record('family', family=entry.family, author_family=authors)
    if entry.family in authors:
        return EvaluatedEntry(entry, effective, 'constraint: family equals author')

    record('data class', data_class=data_class, locality=locality, kind=entry.kind)
    if locality == 'local-only' and isinstance(entry, AgentEntry):
        return EvaluatedEntry(entry, effective, 'constraint: data class not local')
    return EvaluatedEntry(entry, effective, None)


def evaluate_constraints(policy: TierPolicy, tier: str, *, gate: str | None = None, effort: str | None = None,
                         shape: Literal['agent', 'text'] = 'agent', data_class: str = 'synthetic',
                         author_family: Set[str] = frozenset(), request_only: bool = False) -> Evaluation:
    """Evaluate the policy-only constraints. A null skip reason means eligible so far.

    author_family accepts collections.abc.Set instances of family strings matching [a-z][a-z0-9-]*.
    request_only validates request constraints before a walker starts evaluating individual entries.
    The walker applies remote approval, availability, cooldown and served-model binding.
    """
    if tier not in policy.tiers or data_class not in policy.data_classes or shape not in ('agent', 'text'):
        raise ValueError('unknown tier, data_class or shape')
    selected = policy.tiers[tier]
    constraints: list[Constraint] = []
    if not isinstance(author_family, Set):
        raise ValueError('author_family must be a set')
    families = tuple(author_family)
    if any(not isinstance(family, str) or not _SLUG.fullmatch(family) for family in families):
        raise ValueError('invalid author_family member')
    authors = tuple(sorted(families))
    if gate is not None:
        if gate not in policy.gates:
            raise ValueError('unknown gate')
        rule = policy.gates[gate]
        minimum = policy.tiers[rule.min_tier].rank
        constraint = Constraint('gate minimum', None, MappingProxyType({
            'gate': gate, 'tier': tier, 'rank': selected.rank, 'min_tier': rule.min_tier, 'min_rank': minimum,
            'independent': rule.independent, 'author_family': authors,
        }))
        if selected.rank < minimum:
            raise ConstraintRefused('tier below gate minimum', constraint)
        if rule.independent and not authors:
            raise ConstraintRefused('independent gate requires author_family', constraint)
        constraints.append(constraint)
    if request_only:
        return Evaluation((), tuple(constraints))
    chain = tuple(
        _evaluate_entry(entry, index, constraints, shape=shape, effort=effort, authors=authors,
                        data_class=data_class, locality=policy.data_classes[data_class])
        for index, entry in enumerate(selected.chain)
    )
    return Evaluation(chain, tuple(constraints))
