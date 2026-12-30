"""Explain eligibility and rank local profiles without selecting a backend."""

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields, replace
from datetime import datetime
from types import MappingProxyType
from typing import Final

from modelrouter._protected import DEFAULT_ALLOWED_ROOTS
from modelrouter.profiles import ModelProfile, load_profiles
from modelrouter.profiles._registry import check_legacy_profiles

from .evidence import SuiteEvidence, _percentile, collect_evidence
from .policy import TASK_CLASSES, RoutingPolicy, load_policy

SOFT_REASONS: Final = ('policy: no evidence suites', 'insufficient evidence')
BELOW_THRESHOLD_PREFIX: Final = 'below threshold: '

# Mirrors modelrouter.evals.report.TIMING_LABEL; kept local so routing never imports the eval runner.
TIMING_LABEL = 'end-to-end TTFT, runner clock; includes rendering, connection, prefill and queueing'


@dataclass(frozen=True, slots=True)
class Candidate:
    profile: str
    eligible: bool
    reasons: tuple[str, ...]
    rank: int | None
    evidence: tuple[SuiteEvidence, ...]
    pooled_latency_p50_ms: int | None
    pooled_ttft_p50_ms: int | None = None
    pooled_ttft_p95_ms: int | None = None
    pooled_ttft_n: int = 0


@dataclass(frozen=True, slots=True)
class RoutingAdvice:
    task_class: str
    data_class: str
    context_needed: int
    policy: Mapping[str, object]
    candidates: tuple[Candidate, ...]
    information_only: tuple[Candidate, ...]
    recommended: str | None
    # Keep this advisory output stable for existing consumers.
    note: str = 'advisory only; pinned cycle roles change only by recorded decision'
    timing_label: str = TIMING_LABEL

    def __post_init__(self) -> None:
        object.__setattr__(self, 'policy', MappingProxyType(dict(self.policy)))

    def to_json(self) -> dict[str, object]:
        def candidate(value: Candidate) -> dict[str, object]:
            evidence = []
            for entry in value.evidence:
                row = {f.name: getattr(entry, f.name) for f in fields(entry)
                       if f.name not in ('latencies_ms', 'ttfts_ms')}
                row['runs'] = list(entry.runs)
                row['excluded'] = dict(entry.excluded)
                evidence.append(row)
            return dict(profile=value.profile, eligible=value.eligible, reasons=list(value.reasons), rank=value.rank,
                        evidence=evidence, pooled_latency_p50_ms=value.pooled_latency_p50_ms,
                        pooled_ttft_p50_ms=value.pooled_ttft_p50_ms, pooled_ttft_p95_ms=value.pooled_ttft_p95_ms,
                        pooled_ttft_n=value.pooled_ttft_n)

        policy = dict(self.policy)
        suites = policy['suites']
        assert isinstance(suites, tuple)
        policy['suites'] = list(suites)
        return dict(task_class=self.task_class, data_class=self.data_class, context_needed=self.context_needed,
                    policy=policy, candidates=[candidate(c) for c in sorted(self.candidates, key=_display_order)],
                    information_only=[candidate(c) for c in sorted(self.information_only, key=_display_order)],
                    recommended=self.recommended, note=self.note, timing_label=self.timing_label)


def _display_order(candidate: Candidate) -> tuple[float, str]:
    return (candidate.rank if candidate.rank is not None else float('inf'), candidate.profile)


def _rank_key(candidate: Candidate) -> tuple[tuple[float, ...], str]:
    values: list[float] = []
    for evidence in candidate.evidence:
        assert evidence.pass_rate is not None and evidence.agreement is not None
        values.extend((-round(evidence.pass_rate, 3), -round(evidence.agreement, 2),
                       int(evidence.latency_p50_ms) if evidence.latency_p50_ms is not None else float('inf')))
    values.append(candidate.pooled_latency_p50_ms if candidate.pooled_latency_p50_ms is not None else float('inf'))
    return tuple(values), candidate.profile


def advise(
    task_class: str, *, data_class: str, results_root: str | os.PathLike[str],
    suites_root: str | os.PathLike[str] | None = None, policy: RoutingPolicy | None = None,
    profiles: Iterable[ModelProfile] | None = None, context_needed: int | None = None, now: datetime | None = None,
    allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS,
) -> RoutingAdvice:
    if task_class not in TASK_CLASSES:
        raise ValueError('task-class')
    if context_needed is not None and (type(context_needed) is not int or context_needed < 0):
        raise ValueError('context-needed')
    effective = policy if policy is not None else load_policy()
    task = effective.tasks[task_class]
    if task.suites and suites_root is None:
        raise ValueError('suites-root')
    needed = max(task.max_context_needed, context_needed or 0)
    candidates: list[Candidate] = []
    information: list[Candidate] = []
    models = list(profiles if profiles is not None else load_profiles().values())
    check_legacy_profiles(models)
    for profile in models:
        reasons = []
        eligibility = profile.eligibility
        if eligibility.remote_authorised:
            reasons.append('remote: information only (CB-7)')
        if eligibility.freeze_status != 'served':
            reasons.append('freeze')
        if not eligibility.served_on_host and not eligibility.remote_authorised:
            reasons.append('not served on host')
        if data_class not in task.data_classes or data_class not in eligibility.data_classes_allowed:
            reasons.append('data class')
        if task.modality not in profile.modalities:
            reasons.append('modality')
        for capability in task.capabilities:
            if not getattr(profile.capabilities, capability):
                reasons.append('capability: ' + capability)
        if profile.verified is None:
            reasons.append('unverified')
        window = profile.context_window
        if needed > 0 and (window is None or min(window, profile.max_request_tokens or window) < needed):
            reasons.append('context')
        evidence: tuple[SuiteEvidence, ...] = ()
        if not reasons or eligibility.remote_authorised:
            if suites_root is not None:
                evidence = tuple(collect_evidence(profile, suite_id, results_root=results_root,
                                                  suites_root=suites_root, policy=effective, now=now,
                                                  allowed_roots=allowed_roots) for suite_id in task.suites)
        if not task.suites:
            reasons.append(SOFT_REASONS[0])
        for entry in evidence:
            if entry.status == 'insufficient':
                reasons.append(SOFT_REASONS[1])
            elif not entry.eligible:
                reasons.append(BELOW_THRESHOLD_PREFIX + entry.suite_id)
        pooled = tuple(sorted(t for entry in evidence for t in entry.latencies_ms))
        ttfts = tuple(sorted(t for entry in evidence for t in entry.ttfts_ms))
        candidate = Candidate(profile.name, not reasons, tuple(reasons), None, evidence, _percentile(pooled, .5),
                              _percentile(ttfts, .5), _percentile(ttfts, .95), len(ttfts))
        (information if eligibility.remote_authorised else candidates).append(candidate)
    ranked = sorted((c for c in candidates if c.eligible), key=_rank_key)
    ranks = {c.profile: i for i, c in enumerate(ranked, 1)}
    candidates = [replace(c, rank=ranks.get(c.profile)) for c in candidates]
    summary = {key: getattr(effective, key) for key in (
        'min_runs', 'min_agreement', 'max_evidence_age_days', 'pass_threshold', 'max_runs',
    )}
    # The advice does not show the path of an override.
    summary['source'] = 'packaged' if effective.source == 'packaged' else 'override'
    summary['suites'] = task.suites
    return RoutingAdvice(task_class, data_class, needed, summary,
                         tuple(sorted(candidates, key=_display_order)), tuple(sorted(information, key=_display_order)),
                         ranked[0].profile if ranked else None)
