"""Incremental reader for the offline synthetic agy binding."""

import hashlib
import json

from .. import checks
from .._ids import public_id
from ..tier_receipt import Row
from .binding import Binding

LINE_LIMIT = 1024 * 1024


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('duplicate event field')
    return fields


class Events:
    mismatch: str | None = None
    keep_archive = True

    def __init__(self, binding: Binding, blocked: tuple[str, ...]) -> None:
        fields = binding['events']
        assert isinstance(fields, dict) and fields['reader'] == 'synthetic'
        self.fields = fields
        self.known = binding['tools'].keys()
        self.blocked = frozenset(blocked)
        self.file_prompt = binding['prompt_delivery'] == 'file'
        self.event_answer = binding['answer'] == 'event'
        self.digest = hashlib.sha256()
        self.size = 0
        self.pending = bytearray()
        self.overlong = self.skipping = self.invalid = self.terminal = False
        self.archive_matches = False
        self.finished = False
        self.unknown_tool = False
        self.answer: bytes | None = None
        self.seen: set[str] = set()
        self.invoked_blocked: set[str] = set()
        self.denied: set[str] = set()

    def feed(self, chunk: bytes) -> None:
        self.digest.update(chunk)
        self.size += len(chunk)
        parts = chunk.split(b'\n')
        for i, part in enumerate(parts):
            if len(self.pending) + len(part) > LINE_LIMIT:
                self.overlong = self.skipping = True
                self.pending.clear()
            if not self.skipping:
                self.pending.extend(part)
            if i < len(parts) - 1:
                if not self.skipping:
                    self._line()
                self.pending.clear()
                self.skipping = False

    def _line(self) -> None:
        fields = self.fields
        try:
            row = json.loads(self.pending.decode('utf-8'), object_pairs_hook=_unique_fields,
                             parse_constant=checks._invalid_constant)
            if not isinstance(row, dict):
                raise ValueError
            if self.terminal:
                self.invalid = True
            name = row.get(fields['tool_name'])
            if fields['tool_name'] in row:
                if not isinstance(name, str) or not name:
                    raise ValueError
                self.unknown_tool |= name not in self.known
                if len(self.seen) < 64:
                    self.seen.add(name)
                denied = row.get(fields.get('denial'))
                if denied is True:
                    if name in self.blocked:
                        self.denied.add(name)
                elif name in self.blocked:
                    self.invoked_blocked.add(name)
                if (row.get(fields['invocation']) is not True or fields['terminal'] in row
                        or fields['final_answer'] in row or (denied is not None and type(denied) is not bool)):
                    raise ValueError
            elif row.keys() == {fields['final_answer']}:
                answer = row[fields['final_answer']]
                if self.answer is not None or not isinstance(answer, str) or not answer:
                    raise ValueError
                self.answer = answer.encode()
            elif row.keys() == {fields['terminal']} and row[fields['terminal']] is True:
                self.terminal = True
            else:
                raise ValueError
        except (ValueError, RecursionError):
            self.invalid = True

    @property
    def verdict(self) -> str:
        if self.invoked_blocked or self.unknown_tool:
            return 'violation'
        if (not self.finished or self.invalid or self.overlong or not self.terminal
                or (self.answer is None and (self.event_answer or not self.seen))):
            return 'unusable'
        return 'clean'

    def seal(self, *, exited: bool, code: int, complete: bool) -> bytes:
        return b''

    def finish(self, archive: tuple[str, int] | None, *, complete: bool = True) -> bytes | None:
        self.invalid |= not complete
        if self.pending:
            self._line()
            self.pending.clear()
        self.archive_matches = archive == (self.digest.hexdigest(), self.size)
        self.finished = True
        return self.answer if self.archive_matches and self.verdict == 'clean' else None

    def evidence(self) -> Row:
        return dict(method='events', verdict=self.verdict, tools_seen=sorted({public_id(name) for name in self.seen}),
                    blocked_seen=sorted(self.invoked_blocked), denied_seen=sorted(self.denied),
                    stream_sha256=self.digest.hexdigest(), stream_bytes=self.size)
