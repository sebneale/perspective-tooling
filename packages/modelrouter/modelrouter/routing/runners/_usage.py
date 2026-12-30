"""Only an adapter's declared diagnostics may identify a CLI usage limit."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FinishedAttempt:
    exit_code: int
    log: Path


type DiagnosticSource = Callable[[FinishedAttempt], bytes]


@dataclass(frozen=True)
class UsageLimits:
    """Register the adapter's source and byte regex table at module load."""

    source: DiagnosticSource | None
    rules: tuple[bytes, ...]

    def __post_init__(self) -> None:
        if self.source is None and self.rules:
            raise ValueError('usage-limit rules require diagnostics')

    def classify(self, attempt: FinishedAttempt) -> str:
        if attempt.exit_code == 0:
            return 'exited'
        if self.source and self.rules:
            for line in self.source(attempt).splitlines():
                if any(re.fullmatch(rule, line) for rule in self.rules):
                    return 'usage_limit'
        return 'runner_failed'
