"""Exact displayed amounts and evidence for one guarded launch."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from typing import TypedDict

from ..tier_paths import RunnerRefused
from ..tier_receipt import Row


def decimal(text: object) -> Decimal:
    if not isinstance(text, str) or not re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,4})?', text):
        raise ValueError('invalid displayed amount')
    return Decimal(text)


def thresholds(items: Sequence[str]) -> dict[str, Decimal]:
    result: dict[str, Decimal] = {}
    for item in items:
        name, _, amount = item.partition('=')
        if not re.fullmatch('[a-z][a-z0-9_-]{0,31}', name) or name in result or len(result) == 4:
            raise RunnerRefused('usage')
        try:
            result[name] = decimal(amount)
        except ValueError:
            raise RunnerRefused('usage') from None
    return result


class Reading(TypedDict):
    windows: dict[str, str]
    raw_sha256: str
    taken_at: str


@dataclass
class Guard:
    minimum: dict[str, Decimal]
    steps: dict[str, Decimal]
    cost: object
    read: Callable[[int], Reading]
    before: Reading | None = None
    after: Reading | None = None
    after_error: str | None = None
    admitted: bool = False

    def admit(self) -> None:
        self.before = self.read(0)
        windows = self.before['windows']
        with localcontext(Context(prec=12)):
            if any(decimal(windows[k]) < limit + self.steps[k] for k, limit in self.minimum.items()):
                raise RunnerRefused('allowance-below-threshold')
        self.admitted = True

    def finish(self) -> None:
        try:
            self.after = self.read(1)
        except KeyboardInterrupt:
            self.after_error = 'interrupted'
            raise
        except Exception:
            # A failed post-launch observation cannot replace the launch outcome.
            self.after_error = 'allowance-unreadable'

    def compact(self) -> Row:
        return dict(before=self.before['windows'] if self.before else {},
                    after=self.after['windows'] if self.after else {})

    def receipt(self) -> Row:
        delta = None
        if self.after and self.before:
            with localcontext(Context(prec=12)):
                delta = {k: format(decimal(self.after['windows'][k]) - decimal(self.before['windows'][k]), 'f')
                         for k in self.minimum}
        return dict(thresholds={k: format(v, 'f') for k, v in self.minimum.items()},
                    display_step={k: format(v, 'f') for k, v in self.steps.items()}, before=self.before,
                    after=self.after, after_error=self.after_error, delta=delta, admitted=self.admitted,
                    reading_cost=self.cost)
