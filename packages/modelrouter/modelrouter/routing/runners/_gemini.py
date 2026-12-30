"""UNVERIFIED Gemini argv table.

the maintainer must install the CLI before verification. A read-only `gemini --help` capture
must be filed and the table rewritten from it with a line anchor per flag.
The tier_walk explain branch (adapters is None) treats every Gemini entry as unverified
without reading ARGV_VERIFIED, so flipping the flag requires changing that branch too.
"""

from collections.abc import Callable, Sequence

from ..tier_paths import RunnerRefused
from ._request import RunRequest

ARGV_VERIFIED = False
EXECUTABLE = 'gemini'
USAGE_LIMIT_SOURCE = None
USAGE_LIMIT_RULES: tuple[bytes, ...] = ()


def argv(req: RunRequest, *, table: Sequence[str | Callable[[RunRequest], str]] | None = None) -> list[str]:
    if table is None:
        raise RunnerRefused('invalid-runner-path')
    return [EXECUTABLE, *(arg(req) if callable(arg) else arg for arg in table)]
