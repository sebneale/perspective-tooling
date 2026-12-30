"""Schema v1. A recorder belongs to one route on its calling thread."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from modelrouter import __version__
from modelrouter.profiles import ModelProfile

from ._ids import public_id
from .resolution import RouteResolution

if TYPE_CHECKING:
    from modelrouter.generation.base import Usage

OUTCOMES = frozenset(('ok', 'no_candidate', 'unavailable', 'deadline', 'rejected', 'redirect',
                      'malformed', 'truncated', 'invalid_output', 'auth', 'config'))
ATTEMPT_OUTCOMES = (OUTCOMES - {'no_candidate'}) | {'unhealthy', 'wake_failed', 'timeout', 'server_error'}
WAKE_RESULTS = frozenset(('not_requested', 'not_needed', 'not_applicable', 'disabled', 'not_configured', 'config_error',
                          'budget', 'ok', 'refused', 'timeout', 'failed', 'abandoned'))
FINISH_REASONS = frozenset(('stop', 'length', 'content_filter', 'refusal', 'unknown'))
DESTINATION = 'remote: destination not approved'


def _member(value: object, allowed: frozenset[str], name: str) -> None:
    # Not an assert: python -O would drop the check and write an invalid receipt.
    if value not in allowed:
        raise RuntimeError(f'unknown {name} in a receipt')


def ms(seconds: float) -> int:
    return max(0, round(seconds * 1000))


@dataclass
class Attempt:
    name: str
    number: int
    outcome: str = 'deadline'
    status: int | None = None
    error: str | None = None
    probes: int = 0
    probe_time: float = 0.
    call_time: float | None = None
    elapsed: float = 0.
    usage_invalid: bool = False

    def json(self) -> dict[str, object]:
        _member(self.outcome, ATTEMPT_OUTCOMES, 'attempt outcome')
        row: dict[str, object] = dict(profile=public_id(self.name), attempt=self.number, outcome=self.outcome,
                                      status_code=self.status, error_class=self.error, probe_count=self.probes,
                                      probe_ms=ms(self.probe_time) if self.probes else None,
                                      call_ms=ms(self.call_time) if self.call_time is not None else None,
                                      latency_ms=ms(self.elapsed))
        if self.usage_invalid:
            row['usage_invalid'] = True
        return row


class Recorder:
    def __init__(self, task: str, source: str, start: float, budget: float, clock: Callable[[], float],
                 wake: bool = False) -> None:
        self.task = task
        self.source = source
        self.start = start
        self.budget = budget
        self.clock = clock
        self.data_class: str | None = None
        self.modality: str | None = None
        self.resolution: RouteResolution | None = None
        self.excluded: list[dict[str, object]] = []
        self.attempts: list[Attempt] = []
        self.wake: dict[str, object] = dict(requested=wake, result='not_needed' if wake else 'not_requested',
                                            service=None, signalled=None, latency_ms=None)
        self.implicit = False
        self.finish_reason: str | None = None
        self.tokens: dict[str, int | None] = dict(prompt=None, completion=None, total=None)

    def resolved(self, resolution: RouteResolution) -> None:
        self.resolution = resolution
        for item in resolution.excluded:
            name = public_id(item.profile)
            if 'unknown profile' in item.reasons and not re.fullmatch(
                r'[a-z0-9][a-z0-9_.-]{0,63}/[a-z0-9][a-z0-9_.-]{0,63}', item.profile
            ):
                name = '[redacted]'
            self.excluded.append(dict(profile=name, reasons=list(item.reasons)))

    def response(self, row: Attempt, finish: str, usage: Usage | None) -> None:
        self.finish_reason = finish if finish in FINISH_REASONS else 'unknown'
        for key in self.tokens:
            value = getattr(usage, key + '_tokens', None)
            if value is not None and (type(value) is not int or value < 0):
                value = None
                row.usage_invalid = True
            self.tokens[key] = value

    def finish(self, outcome: str, reason: str | None = None, model: ModelProfile | None = None) -> dict[str, object]:
        _member(self.wake['result'], WAKE_RESULTS, 'wake result')
        _member(outcome, OUTCOMES, 'outcome')
        candidates = self.resolution.candidates if self.resolution else ()
        position = selection = None
        if model is not None:
            position, candidate = next((i, c) for i, c in enumerate(candidates, 1) if c.profile == model.name)
            selection = candidate.basis
            if selection == 'evidence':
                reason = 'evidence-ranked'
            elif self.resolution and self.resolution.suites:
                reason = 'declared-evidence-insufficient'
            else:
                reason = 'declared-no-suites'
        tried = dict.fromkeys(a.name for a in self.attempts if model is None or a.name != model.name)
        return dict(schema_version=1, pbawrapper_version=__version__, task_class=self.task, data_class=self.data_class,
                    modality=self.modality, policy_source=self.source, outcome=outcome, selection=selection,
                    reason=reason, profile=public_id(model.name) if model else None,
                    served_name=public_id(model.served_name) if model else None, position=position,
                    candidates=[dict(profile=public_id(c.profile), basis=c.basis, rank=c.rank) for c in candidates],
                    excluded=self.excluded, attempts=[a.json() for a in self.attempts],
                    fallbacks_tried=[public_id(name) for name in tried],
                    retries=sum(a.number == 2 for a in self.attempts),
                    finish_reason=self.finish_reason, tokens=self.tokens, latency_ms=ms(self.clock() - self.start),
                    deadline_ms=ms(self.budget), implicit_wake=self.implicit,
                    wake=self.wake)
