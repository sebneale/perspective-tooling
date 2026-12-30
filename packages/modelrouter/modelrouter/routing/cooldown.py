"""Per-destination cooldowns. Only writers acquire the cache lock."""

import json
import math
import re
import time
from dataclasses import asdict, dataclass
from importlib.resources import files
from typing import Literal, TypedDict

from ._ids import secret_shaped
from .state import ReadError, StateDir, StateRefused
from .tiers import TierPolicy, parse_tier_policy

_FILE = 'cooldown.json'
_PART = r'[a-z0-9][a-z0-9_.-]{0,63}'
_KEY = re.compile(rf'{_PART}/{_PART}|(?:codex|claude|gemini)/\*')
_REASONS = ('manual', 'rate-limit', 'usage-limit')


@dataclass(frozen=True)
class Entry:
    since: float
    until: float
    reason: str
    source: str
    hits: int
    route_id: str | None


@dataclass
class Cache:
    entries: dict[str, Entry]
    unreadable: bool = False

    @property
    def report(self) -> str | None:
        return 'cooldown: cache unreadable' if self.unreadable else None

    def match(self, destination: str, now: float) -> tuple[str, Entry] | None:
        runner = destination.partition('/')[0]
        best = None
        for key in (destination, f'{runner}/*'):
            entry = self.entries.get(key)
            if entry and entry.until > now and (best is None or entry.until > best[1].until):
                best = (key, entry)
        return best

    def lookup(self, destination: str, now: float) -> float | None:
        match = self.match(destination, now)
        return None if match is None else match[1].until


class _EntryEvent(TypedDict):
    destination: str
    action: Literal['set', 'extended', 'refused', 'hit']
    reason: str
    source: str
    until: float


class _UnreadableEvent(TypedDict):
    destination: None
    action: Literal['unreadable']
    reason: None
    source: None
    until: None


type EventRow = _EntryEvent | _UnreadableEvent


def hit_row(match: tuple[str, Entry]) -> EventRow:
    key, entry = match
    return {'destination': key, 'action': 'hit', 'reason': entry.reason, 'source': entry.source, 'until': entry.until}


def unreadable_row() -> EventRow:
    return {'destination': None, 'action': 'unreadable', 'reason': None, 'source': None, 'until': None}


def _key(value: object) -> None:
    if not isinstance(value, str) or not _KEY.fullmatch(value) or secret_shaped(value):
        raise ValueError('invalid cooldown destination')


def _metadata(reason: object, source: object, route_id: str | None) -> None:
    if reason not in _REASONS or not isinstance(source, str):
        raise ValueError('invalid cooldown reason or source')
    if source not in ('manual', 'http-429', 'caller'):
        prefix, _, pattern = source.partition(':')
        grammar = r'(?![A-Za-z]:)[A-Za-z0-9][A-Za-z0-9._:-]*(/[A-Za-z0-9][A-Za-z0-9._:-]*)*'
        if prefix != 'pattern' or len(pattern) > 128 or not re.fullmatch(grammar, pattern) or secret_shaped(pattern):
            raise ValueError('invalid cooldown reason or source')
    if route_id is not None and (not isinstance(route_id, str) or not re.fullmatch('[a-f0-9]{32}', route_id)):
        raise ValueError('invalid route id')


def _time(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('invalid timestamp')
    return value


def read_cache(store: StateDir) -> Cache:
    raw = store.read(_FILE)
    if raw is None:
        return Cache({})
    if isinstance(raw, ReadError):
        return Cache({}, True)
    try:
        doc = json.loads(raw)
        if not isinstance(doc, dict) or doc.keys() != {'schema_version', 'entries'}:
            raise ValueError
        if type(doc['schema_version']) is not int or doc['schema_version'] != 1 or not isinstance(doc['entries'], dict):
            raise ValueError
        entries = {}
        for dest, item in doc['entries'].items():
            _key(dest)
            if not isinstance(item, dict) or item.keys() != {'since', 'until', 'hits', 'reason', 'source', 'route_id'}:
                raise ValueError
            entry = Entry(**item)
            if type(entry.hits) is not int or entry.hits < 1 or _time(entry.since) > _time(entry.until):
                raise ValueError
            _metadata(entry.reason, entry.source, entry.route_id)
            entries[dest] = entry
        return Cache(entries)
    except (ValueError, TypeError, OverflowError, RecursionError):
        return Cache({}, True)


def compute_until(now: float, previous: Entry | None = None, *, reset: float | None = None,
                  policy: TierPolicy | None = None) -> float:
    if reset is not None:
        return _time(reset)
    if policy is None:
        policy = parse_tier_policy(files(__package__).joinpath('tiers.toml').read_bytes())
    limits = policy.cooldown
    hits = previous.hits if previous is not None and previous.until > now else 0
    # Larger exponents cannot change the capped result.
    ttl = limits.default_s << min(hits, limits.max_s.bit_length())
    return now + min(ttl, limits.max_s)


def list_cooldowns(store: StateDir, *, now: float | None = None) -> Cache:
    current = time.time() if now is None else now
    cache = read_cache(store)
    return Cache({k: v for k, v in cache.entries.items() if v.until > current}, cache.unreadable)


def _live(store: StateDir, now: float) -> dict[str, Entry]:
    """Return the live entries for a writer. Rewriting an unreadable cache would lose every cooldown in it."""
    cache = list_cooldowns(store, now=now)
    if cache.unreadable:
        raise StateRefused('cooldown', 'cache unreadable, run cooldown clear --all to reset it')
    return cache.entries


def _save(store: StateDir, entries: dict[str, Entry]) -> None:
    doc = {'schema_version': 1, 'entries': {k: asdict(v) for k, v in entries.items()}}
    store.replace(_FILE, json.dumps(doc, allow_nan=False).encode())


def record_event(store: StateDir, destination: str, until: float, reason: str, source: str,
                 route_id: str | None, *, now: float | None = None) -> EventRow:
    """Return the line 626 event row whether or not the line 632 rule updates the cache.

    The action is 'set' when the destination has no live entry and 'extended'
    otherwise. With no live entry, a past until returns 'set' without a cache write.
    """
    _key(destination)
    _metadata(reason, source, route_id)
    _time(until)
    with store.lock('cooldown.lock', target=_FILE):
        current = time.time() if now is None else _time(now)
        entries = _live(store, current)
        previous = entries.get(destination)
        row: EventRow = {'destination': destination, 'until': until, 'reason': reason,
                         'source': source, 'action': 'extended' if previous else 'set'}
        if until > current and (previous is None or previous.until < until):
            since = previous.since if previous else current
            entries[destination] = Entry(since, until, reason, source, previous.hits + 1 if previous else 1, route_id)
            _save(store, entries)
        return row


def try_record_event(store: StateDir, destination: str, until: float, reason: str, source: str,
                     route_id: str | None, *, now: float | None = None) -> EventRow:
    try:
        return record_event(store, destination, until, reason, source, route_id, now=now)
    except StateRefused:
        return {'destination': destination, 'action': 'refused', 'until': until, 'reason': reason, 'source': source}


def clear(store: StateDir, destination: str, *, now: float | None = None) -> None:
    _key(destination)
    with store.lock('cooldown.lock', target=_FILE):
        entries = _live(store, time.time() if now is None else now)
        entries.pop(destination, None)
        _save(store, entries)


def clear_all(store: StateDir) -> None:
    with store.lock('cooldown.lock', target=_FILE):
        read_cache(store)
        _save(store, {})


def set_cooldown(store: StateDir, destination: str, seconds: int, *, now: float | None = None) -> EventRow:
    _key(destination)
    if type(seconds) is not int or seconds <= 0:
        raise ValueError('seconds must be positive')
    with store.lock('cooldown.lock', target=_FILE):
        current = time.time() if now is None else _time(now)
        until = current + seconds
        entries = _live(store, current)
        previous = entries.get(destination)
        entries[destination] = Entry(current, until, 'manual', 'manual', 1, None)
        _save(store, entries)
        return {'destination': destination, 'action': 'extended' if previous else 'set',
                'until': until, 'reason': 'manual', 'source': 'manual'}
