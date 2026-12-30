"""Resolve ranked evidence and the policy's declared fallback chain offline."""

import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from fnmatch import fnmatchcase
from typing import Literal, cast

from modelrouter._protected import DEFAULT_ALLOWED_ROOTS
from modelrouter.profiles import ModelProfile, load_profiles
from modelrouter.profiles._registry import check_legacy_profiles

from ._ids import public_id
from .advise import BELOW_THRESHOLD_PREFIX, SOFT_REASONS, RoutingAdvice, advise
from .policy import TASK_CLASSES, RoutingPolicy, load_policy

_REMOTE_REASON = 'remote: information only (CB-7)'


def _soft(reason: str) -> bool:
    return reason in SOFT_REASONS or reason.startswith(BELOW_THRESHOLD_PREFIX)


@dataclass(frozen=True, slots=True)
class RouteCandidate:
    profile: str
    basis: Literal['declared', 'evidence']
    rank: int | None
    chain_index: int | None


@dataclass(frozen=True, slots=True)
class RouteExclusion:
    profile: str
    reasons: tuple[str, ...]
    in_chain: bool


@dataclass(frozen=True, slots=True)
class RouteResolution:
    task_class: str
    data_class: str
    modality: str
    mode: Literal['declared', 'evidence']
    suites: tuple[str, ...]
    chain: tuple[str, ...]
    allow: tuple[str, ...]
    policy_source: Literal['packaged', 'override']
    candidates: tuple[RouteCandidate, ...]
    excluded: tuple[RouteExclusion, ...]
    advice: RoutingAdvice

    def to_json(self) -> dict[str, object]:
        known = {c.profile for c in (*self.advice.candidates, *self.advice.information_only)}

        def render(name: str) -> str:
            if name not in known and not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{0,63}/[a-z0-9][a-z0-9_.-]{0,63}', name):
                return '[redacted]'
            return public_id(name)

        return dict(task_class=self.task_class, data_class=self.data_class, modality=self.modality,
                    mode=self.mode, suites=list(self.suites), chain=[render(name) for name in self.chain],
                    allow=list(self.allow), policy_source=self.policy_source,
                    candidates=[dict(profile=render(c.profile), basis=c.basis, rank=c.rank,
                                     chain_index=c.chain_index) for c in self.candidates],
                    excluded=[dict(profile=render(e.profile), reasons=list(e.reasons),
                                   in_chain=e.in_chain) for e in self.excluded])


def resolve_route(
    task_class: str, *, data_class: str, allow: Sequence[str] = ('localai/*',), policy: RoutingPolicy | None = None,
    profiles: Iterable[ModelProfile] | None = None, results_root: str | os.PathLike[str] | None = None,
    suites_root: str | os.PathLike[str] | None = None, context_needed: int | None = None, now: datetime | None = None,
    allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS,
) -> RouteResolution:
    if not isinstance(allow, (tuple, list)) or any(not isinstance(p, str) or not p for p in allow):
        raise ValueError('allow')
    models = list(profiles if profiles is not None else load_profiles().values())
    check_legacy_profiles(models)
    by_name = {model.name: model for model in models}
    if len(by_name) != len(models):
        raise ValueError('profiles')
    if task_class not in TASK_CLASSES:
        raise ValueError('task-class')
    effective = policy if policy is not None else load_policy()
    task = effective.tasks[task_class]
    if task.suites:
        if results_root is None:
            raise ValueError('results-root')
        if suites_root is None:
            raise ValueError('suites-root')

    # With no suites, advise never dereferences results_root.
    advice = advise(task_class, data_class=data_class, profiles=models, policy=effective,
                    results_root=cast(str | os.PathLike[str], results_root), suites_root=suites_root,
                    context_needed=context_needed, now=now, allowed_roots=allowed_roots)
    chain = tuple(dict.fromkeys(task.fallback))
    indices = {name: i for i, name in enumerate(chain)}
    evidence = []
    declared = {}
    excluded = []
    for row in (*advice.candidates, *advice.information_only):
        name = row.profile
        model = by_name[name]
        index = indices.get(name)
        anthropic = model.endpoint.backend == 'anthropic'
        guarded = model.eligibility.served_on_host and not model.eligibility.remote_authorised and not anthropic
        allowed = any(fnmatchcase(name, pattern) for pattern in allow)
        clean = all(_soft(reason) for reason in row.reasons)
        below = any(reason.startswith(BELOW_THRESHOLD_PREFIX) for reason in row.reasons)
        if clean and guarded and allowed and not below:
            if task.suites and row.eligible and row.rank is not None:
                evidence.append(RouteCandidate(name, 'evidence', row.rank, index))
                continue
            if index is not None and (not task.suites or SOFT_REASONS[1] in row.reasons):
                declared[name] = RouteCandidate(name, 'declared', None, index)
                continue

        reasons = list(row.reasons)
        if anthropic and _REMOTE_REASON not in reasons:
            reasons.append(_REMOTE_REASON)
        if clean and not below and guarded and allowed and index is None:
            reasons.append('not in fallback chain')
        if not allowed:
            reasons.append('allow')
        excluded.append(RouteExclusion(name, tuple(reasons), index is not None))

    excluded.extend(RouteExclusion(name, ('unknown profile',), True) for name in chain if name not in by_name)
    # advise supplies ranked candidates first, in rank order.
    candidates = (*evidence, *(declared[name] for name in chain if name in declared))
    return RouteResolution(
        task_class, data_class, task.modality, 'evidence' if task.suites else 'declared',
        task.suites, chain, tuple(allow), 'packaged' if effective.source == 'packaged' else 'override',
        candidates, tuple(excluded), advice,
    )
