"""Incremental reader and end record for explicit Claude event streams."""

import hashlib
import json
from collections.abc import Collection
from itertools import islice

from .. import checks
from .._ids import public_id
from ..tier_receipt import Row
from .events import LINE_LIMIT, _unique_fields
from .switches import _KNOWN

# Receipt name and the name in the `usage` object of a Claude result record.
_TOKENS = dict(input='input_tokens', cache_creation='cache_creation_input_tokens',
               cache_read='cache_read_input_tokens', output='output_tokens')


class ClaudeEvents:
    file_prompt = False
    event_answer = True

    def __init__(self, enabled: Collection[str], *, permission_mode: str, cwd: str, model: str,
                 version: str, web: bool) -> None:
        self.keep_archive = web
        self.events_incomplete = False
        self.mismatch: str | None = None
        self.model_matches: bool | None = None
        self.hermeticity_problem: str | None = None
        self.plugin_names: list[str] = []
        self._expected = dict(permissionMode=permission_mode, cwd=cwd, model=model, claude_code_version=version)
        self._enabled = frozenset(enabled)
        self.digest = hashlib.sha256()
        self.size = self.event_count = 0
        self.sealed = self.finished = self.archive_matches = self.overlong = False
        self.answer: bytes | None = None
        self.tokens: dict[str, int | None] | None = None

        self._pending = bytearray()
        self._pending_parsed = self._seal_attempted = False
        self._skipping = self._invalid = self._init = False
        self._result_line = self._last_known_line = 0
        self._result_bytes: bytes | None = None
        self._denials: int | None = None
        self._exit_problem: str | None = 'incomplete'
        self._block_problem: str | None = None
        # Keep answered ids (mapped to None) to detect reuse anywhere in the stream.
        self._calls: dict[str, str | None] = {}
        self._at_limit = False
        self._seen: set[str] = set()
        self._blocked: set[str] = set()
        self._unknown = 0
        self._subagent = False
        self._web = {name: dict(calls=0, ok=0, errors=0) for name in ('WebSearch', 'WebFetch')}

    def feed(self, chunk: bytes) -> None:
        self.digest.update(chunk)
        self.size += len(chunk)
        start = 0
        while start < len(chunk):
            end = chunk.find(b'\n', start)
            stop = len(chunk) if end == -1 else end
            if len(self._pending) + stop - start > LINE_LIMIT:
                self._skipping = True
                if not self.event_count:
                    self.mismatch = 'type'
                if self.keep_archive:
                    self.overlong = True
                else:
                    self.events_incomplete = True
                self._pending.clear()
            if not self._skipping:
                self._pending.extend(chunk[start:stop])
            if end == -1:
                break
            self.event_count += 1
            if not self._skipping:
                self._line(self.event_count)
            self._pending.clear()
            self._skipping = False
            start = end + 1

    def _line(self, line_number: int, *, check_init: bool = True) -> None:
        try:
            row = json.loads(self._pending.decode('utf-8'), object_pairs_hook=_unique_fields,
                             parse_constant=checks._invalid_constant)
        except (ValueError, RecursionError):
            self._invalid = True
            if line_number == 1 and check_init:
                self.mismatch = 'type'
            return
        kind = row.get('type') if isinstance(row, dict) else None
        if line_number == 1 and check_init:
            self._check_init(row if isinstance(row, dict) else {})
        if kind in ('system', 'assistant', 'user', 'result', 'rate_limit_event'):
            self._last_known_line = line_number
        if kind in ('assistant', 'user'):
            self._subagent |= row.get('parent_tool_use_id') is not None
            self._message(kind, row.get('message'))
        elif kind == 'result':
            if not self._result_line:
                self._result_line = line_number
                self._result(row)
        elif kind not in ('system', 'rate_limit_event'):
            if self.keep_archive or not isinstance(kind, str) or kind == 'modelrouter_end':
                self._invalid = True
            else:
                self.events_incomplete = True

    def _check_init(self, row: Row) -> None:
        tools = row.get('tools')
        plugins = row.get('plugins')
        valid_plugins = isinstance(plugins, list) and all(
            isinstance(p, dict) and p.get('path') == 'builtin' for p in plugins)
        if isinstance(plugins, list) and valid_plugins:
            names = (p['name'] for p in plugins if isinstance(p.get('name'), str))
            self.plugin_names = [public_id(name) for name in islice(names, 64)]
        fields = dict(type=row.get('type') == 'system', subtype=row.get('subtype') == 'init',
                      tools=isinstance(tools, list) and all(isinstance(t, str) for t in tools)
                      and set(tools) == self._enabled, plugins=valid_plugins)
        fields.update((key, row.get(key) == []) for key in ('mcp_servers', 'slash_commands', 'skills',
                                                             'additional_directories'))
        fields.update((key, row.get(key) == value) for key, value in self._expected.items())
        self._init = fields['type'] and fields['subtype']
        self.model_matches = fields['model'] if self._init else None
        self.hermeticity_problem = next((k for k, ok in fields.items() if k != 'model' and not ok), None)
        self.mismatch = self.hermeticity_problem or (None if self.model_matches else 'model')

    def _result(self, row: Row) -> None:
        denials = row.get('permission_denials')
        if isinstance(denials, list):
            self._denials = len(denials)
        usage = row.get('usage')
        if isinstance(usage, dict):
            # A count that the tool did not report stays None. It is not zero.
            counts = {name: usage.get(key) for name, key in _TOKENS.items()}
            self.tokens = {name: count if type(count) is int and count >= 0 else None
                           for name, count in counts.items()}
        answer = row.get('result')
        if (self._denials is not None and row.get('subtype') == 'success' and row.get('is_error') is False
                and isinstance(answer, str) and answer):
            try:
                self._result_bytes = answer.encode('utf-8')
            except UnicodeEncodeError:
                pass

    def _message(self, kind: str, message: object) -> None:
        blocks = message.get('content') if isinstance(message, dict) else None
        if not isinstance(blocks, list):
            self._block_problem = self._block_problem or 'tool-block'
            return
        for block in blocks:
            block_type = block.get('type') if isinstance(block, dict) else None
            if kind == 'assistant' and block_type == 'tool_use':
                self._use(block.get('name'), block.get('id'))
            elif kind == 'user' and block_type == 'tool_result':
                self._reply(block.get('tool_use_id'), block.get('is_error'))
            elif kind != 'assistant' or block_type not in ('text', 'thinking'):
                self._block_problem = self._block_problem or 'tool-block'

    def _use(self, name: object, call_id: object) -> None:
        if not isinstance(name, str) or not name:
            self._block_problem = self._block_problem or 'tool-block'
            return
        if name in _KNOWN:
            if len(self._seen) < 64:
                self._seen.add(name)
            if name not in self._enabled:
                self._blocked.add(name)
        else:
            self._unknown += 1
        if name in self._web:
            self._web[name]['calls'] += 1
        if self._at_limit:
            return
        if not isinstance(call_id, str) or call_id in self._calls:
            self._block_problem = self._block_problem or 'tool-block'
        elif len(self._calls) == 1024:
            self._at_limit = True
            self._block_problem = self._block_problem or 'too-many-tools'
        else:
            self._calls[call_id] = name

    def _reply(self, call_id: object, error: object) -> None:
        if self._at_limit:
            return
        name = self._calls.get(call_id) if isinstance(call_id, str) else None
        if not isinstance(call_id, str) or name is None or (error is not None and type(error) is not bool):
            self._block_problem = self._block_problem or 'tool-block'
            return
        self._calls[call_id] = None
        if name in self._web:
            self._web[name]['errors' if error else 'ok'] += 1

    @property
    def reason(self) -> str | None:
        if self._subagent or self._blocked or self._unknown:
            return None
        return self._stream_reason() or (None if self.finished else 'incomplete')

    def _stream_reason(self) -> str | None:
        if self._exit_problem:
            return self._exit_problem
        if not self.size or self._pending or self._skipping:
            return 'partial-line'
        if self.overlong:
            return 'overlong'
        if self._invalid:
            return 'invalid-line'
        if not self._init:
            return 'no-init'
        if self.mismatch:
            return self.mismatch
        if not self._result_line:
            return 'no-result'
        if self._result_line != self._last_known_line:
            return 'after-result'
        if self._result_bytes is None:
            return 'result-error'
        if self._block_problem:
            return self._block_problem
        if any(name is not None for name in self._calls.values()):
            return 'open-tool-call'
        return None

    @property
    def verdict(self) -> str:
        if self._subagent or self._blocked or self._unknown:
            return 'violation'
        return 'clean' if (self.sealed or not self.keep_archive) and self.reason is None else 'unusable'

    def _parse_final_line(self, *, check_init: bool) -> None:
        # An unterminated object can still contain evidence of a prohibited call.
        if self._pending and not self._pending_parsed:
            self._line(self.event_count + 1, check_init=check_init)
            self._pending_parsed = True

    def seal(self, *, exited: bool, code: int, complete: bool) -> bytes:
        if self._seal_attempted:
            return b''
        self._seal_attempted = True
        self._parse_final_line(check_init=exited)
        if not exited or code != 0:
            self._exit_problem = 'child-exit'
        elif complete:
            self._exit_problem = None
        if not self.keep_archive or self.verdict == 'violation' or self._stream_reason() is not None:
            return b''
        record = dict(child_bytes=self.size, child_sha256=self.digest.hexdigest(), event_count=self.event_count + 1,
                      format='claude-web-events/1', type='modelrouter_end')
        end = (json.dumps(record, sort_keys=True, separators=(',', ':'), ensure_ascii=True) + '\n').encode('ascii')
        self.digest.update(end)
        self.size += len(end)
        self.event_count += 1
        self.sealed = True
        return end

    def finish(self, archive: tuple[str, int] | None, *, complete: bool = True) -> bytes | None:
        self._parse_final_line(check_init=False)
        self.finished = True
        if not complete and self._exit_problem is None:
            self._exit_problem = 'incomplete'
        self.archive_matches = not self.keep_archive or archive == (self.digest.hexdigest(), self.size)
        self.answer = self._result_bytes if self.archive_matches and self.verdict == 'clean' else None
        return self.answer

    def evidence(self) -> Row:
        verdict = 'not_observed' if self.events_incomplete and self.verdict == 'clean' else self.verdict
        child = {} if self.keep_archive else dict(child_bytes=self.size, child_sha256=self.digest.hexdigest())
        return dict(method='events', verdict=verdict, reason=self.reason, tools_seen=sorted(self._seen),
                    blocked_seen=sorted(self._blocked), unknown_seen=self._unknown, subagent_seen=self._subagent,
                    permission_denials=self._denials, web={k: v.copy() for k, v in self._web.items()}, **child)
