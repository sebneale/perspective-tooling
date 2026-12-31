"""Shared security review records."""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .hiding import Hider


type Row = dict[str, object]
type Prices = Mapping[str, tuple[Decimal, Decimal, Decimal, Decimal, int | None]]
type Reason = Literal["secret-name", "secret-folder", "denied", "ignored", "same-bytes", "key-in-path", "bad-path"]
type Unreadable = Literal["link", "submodule", "not-text"]
type ChangeFlag = Literal["yes", "no", "unknown"]

REASON_CODES = (
    "argument", "data-class", "output-place", "repository-path", "commit", "empty-change",
    "repository", "ignore-rules", "declaration", "nothing-eligible",
    "key", "no-output-maximum", "price", "approval", "call-limit", "cost-limit", "usage-missing",
    "call-failed", "timeout", "refusal", "cut-off", "unreadable-answer", "early-answer", "input-overcount",
    "interrupted", "internal",
)


@dataclass(frozen=True)
class Entry:
    path: str
    mode: str
    oid: str
    size: int | None


@dataclass(frozen=True)
class PathState:
    path: str
    base: Entry | None
    head: Entry | None
    changed: bool
    held: tuple[Reason, ...]
    unreadable: Unreadable | None


@dataclass(frozen=True)
class Uncommitted:
    staged: ChangeFlag
    unstaged: ChangeFlag
    untracked: ChangeFlag


@dataclass(frozen=True)
class Classification:
    paths: Mapping[str, PathState]
    eligible_changed: tuple[str, ...]
    context: frozenset[str]
    head_files: int


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    kind: str


@dataclass(frozen=True)
class Hidden:
    text: str
    places: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class HiddenPlace:
    path: str
    commit: str
    line: int
    kind: str


@dataclass(frozen=True)
class DiffLine:
    text: str
    places: tuple[HiddenPlace, ...]


@dataclass(frozen=True)
class FileDifference:
    path: str
    status: Literal["added", "edited", "deleted", "mode"]
    old_mode: str | None
    new_mode: str | None
    lines: tuple[DiffLine, ...]


@dataclass(frozen=True)
class Piece:
    path: str
    index: int
    total: int
    places: tuple[HiddenPlace, ...]


@dataclass(frozen=True)
class Part:
    number: int
    text: str
    pieces: tuple[Piece, ...]


@dataclass(frozen=True)
class Material:
    classification: Classification
    parts: tuple[Part, ...]
    hider: Hider
    head_text: Callable[[str], str]
    commits: tuple[str, str]


@dataclass(frozen=True)
class ToolResult:
    text: str
    is_error: bool
    files: tuple[str, ...]
    part: int | None
    places: tuple[HiddenPlace, ...]
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    area: str
    severity: str
    exploit: str
    evidence: str
    fix: str
    end_line: int | None
    cwe: str | None
    repeats: tuple[str, ...]


@dataclass(frozen=True)
class Answer:
    result: str
    findings: tuple[Finding, ...]
    areas: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Transmission:
    seq: int
    model: str
    destination: str
    origin: str
    data_classes: tuple[str, ...]
    started_at: datetime
    call_ms: int
    status_code: int | None
    outcome: Literal["ok", "failed"]
    stop_reason: str
    request_bytes: int
    max_tokens: int
    calculated_cost_usd: Decimal
    tokens: Mapping[Literal["input", "output", "cache_creation", "cache_read"], int | None]
    cost_usd: Decimal | None


@dataclass(frozen=True)
class Coverage:
    path: str
    model: str
    received: frozenset[int]
    unknown: frozenset[int]
    total: int


@dataclass(frozen=True)
class EarlierFinding:
    number: str
    model: str
    finding: Finding
    confirmed: bool


@dataclass(frozen=True)
class ContextDelivery:
    path: str
    model: str
    state: Literal["confirmed", "unknown"]


def _max_tokens() -> int:
    from .loop import MAX_TOKENS

    return MAX_TOKENS


def _part_bytes() -> int:
    from .material import PART_BYTES

    return PART_BYTES


def _prices() -> Prices:
    from .gate import PRICES

    return PRICES.copy()


@dataclass(frozen=True)
class ReviewConfig:
    run_id: str
    repo: Path
    base: str
    head: str
    head_defaulted: bool
    data_classes: tuple[str, ...]
    denied: tuple[str, ...]
    model: str
    takeover_model: str | None
    max_cost: Decimal
    max_calls: int
    cost_defaulted: bool
    calls_defaulted: bool
    max_tokens: int = field(default_factory=_max_tokens)
    part_bytes: int = field(default_factory=_part_bytes)
    prices: Prices = field(default_factory=_prices)
    monotonic: Callable[[], float] = time.monotonic
    now: Callable[[], datetime] = lambda: datetime.now(UTC)


@dataclass(frozen=True)
class Outcome:
    config: ReviewConfig | None
    result: Literal["reviewed", "not-reviewed"]
    reasons: tuple[str, ...]
    failure_text: str | None
    started_at: datetime
    finished_at: datetime
    answering_model: str | None
    takeover_after: int | None
    answer: Answer | None
    earlier: tuple[EarlierFinding, ...]
    coverage: tuple[Coverage, ...]
    context: tuple[ContextDelivery, ...]
    places: tuple[HiddenPlace, ...]
    classification: Classification | None
    uncommitted: Uncommitted | None
    transmissions: tuple[Transmission, ...]
    approvals: Row
    ordinary: Row
    input_overcount: bool
