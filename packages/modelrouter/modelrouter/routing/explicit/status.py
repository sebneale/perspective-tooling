"""Read-only run observation.

The stable keys are schema, schema_version, kind, state, evidence (booleans
record, exit_file, receipt), exit_file_code, started_at, run_id, outcome,
exit_code, child_exit, refusal, tool, tool_version, model, effort,
config_sha256, output, receipt, checks, allowance and warnings.

Every line supplies schema (1), schema_version (1), kind (run-status),
exit_code and evidence. Finished (observer exit 0) supplies state, run_id,
started_at, outcome and receipt. Its exit_code is the original run's code,
and the remaining result fields reflect the receipt where available. A rebuilt
finished line over 2,048 bytes including the newline is refused as invalid-input.
Running (20) and lost (21) additionally supply state, run_id and started_at.
In all three states exit_file_code is supplied when a readable code exists.
A record holding '[redacted]' for a secret-shaped exit path makes that file
unreadable to status: evidence.exit_file is false and exit_file_code is null.
Not-found (22) additionally supplies only state. An observer refusal (2)
additionally supplies only refusal, with all evidence flags false. Unspecified
fields are null. A keyboard interrupt before output exits 130 with no line.
A broken stdout pipe exits 141.
"""

import hashlib
import json
import os
import re
import stat
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from modelrouter._args import _utf8_args

from .. import tier_paths, tier_run
from ..tier_receipt import ReceiptError, Row
from . import result

type ProcReader = Callable[[Path], bytes]

_RUN_CODES = dict(result.CODES, call_unavailable=3, call_failed=3, busy=3, call_rejected=4,
                  call_output_invalid=5, tool_violation=5)


def _text(value: object, limit: int) -> str:
    if not isinstance(value, str) or len(json.dumps(value)[1:-1]) > limit:
        raise ValueError
    return value


def _path(value: object) -> Path:
    if not isinstance(value, str):
        raise ValueError
    if len(json.dumps(value)[1:-1]) > 256:
        raise ReceiptError('path-too-long')
    return Path(value)


def _parse(mode: str, args: Sequence[str]) -> tuple[Path, tuple[Path, ...], float]:
    required = {'--receipt', '--for'} if mode == 'wait' else {'--receipt'}
    single: dict[str, str] = {}
    roots = []
    tokens = iter(args)
    for token in tokens:
        name, equals, value = token.partition('=')
        if name not in required | {'--artifact-root'} or name in single:
            raise ReceiptError('usage')
        if not equals:
            value = next(tokens, '')
        if not value or value.startswith('--') or '\0' in value:
            raise ReceiptError('usage')
        if name == '--artifact-root':
            roots.append(value)
        else:
            single[name] = value
    if single.keys() != required or not roots or not _utf8_args(args):
        raise ReceiptError('usage')
    try:
        seconds = float(single.get('--for', '0'))
    except ValueError:
        raise ReceiptError('usage') from None
    if mode == 'wait' and not 0 < seconds <= 3600:
        raise ReceiptError('usage')
    path = _path(single['--receipt'])
    _path(str(path) + '.run')
    return path, tuple(map(_path, roots)), seconds


def _read(path: Path, roots: tuple[Path, ...]) -> bytes | None:
    try:
        return tier_paths.completion_input(path, roots=roots)[1]
    except FileNotFoundError:
        return None
    except ReceiptError as exc:
        if exc.code == 'invalid-input':
            try:
                info = os.lstat(path)
            except OSError:
                raise exc from None
            # Publication links the final name before unlinking the temporary.
            if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
                return None
        raise


def _live(supervisor: Row, read: ProcReader) -> bool:
    pid = supervisor['pid']
    if type(pid) is not int or pid <= 0 or type(supervisor['start_ticks']) is not int:
        return False
    try:
        stat = read(Path('/proc', str(pid), 'stat')).rsplit(b')', 1)[1].split()
        return (stat[0] not in (b'Z', b'X') and int(stat[19]) == supervisor['start_ticks']
                and read(Path('/proc/sys/kernel/random/boot_id')).decode().strip() == supervisor['boot_id'])
    except (IndexError, OSError, ValueError):
        return False


def _row(value: object) -> Row:
    if not isinstance(value, dict):
        raise ValueError
    return value


def _digest(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError
    return value


def _number(value: object) -> int:
    if type(value) is not int or value.bit_length() > 64:
        raise ValueError
    return value


def _allowance(value: object) -> Row:
    compact: Row = {}
    for name in ('before', 'after'):
        reading = _row(value)[name]
        readings = {} if reading is None else _row(_row(reading)['windows'])
        if len(readings) > 4:
            raise ValueError
        amounts: dict[str, str] = {}
        for window, amount in readings.items():
            if not re.fullmatch('[a-z][a-z0-9_-]{0,31}', window):
                raise ValueError
            if not isinstance(amount, str) or not re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,4})?', amount):
                raise ValueError
            amounts[window] = amount
        compact[name] = amounts
    return compact


def _finished(line: Row, body: Row, path: Path, raw: bytes) -> int:
    outcome = _text(body['outcome'], 32)
    code = _RUN_CODES[outcome]
    line.update(state='finished', outcome=outcome, receipt=dict(path=tier_run._path(path),
                                                               sha256=hashlib.sha256(raw).hexdigest()))
    for key, limit in [('tool', 6), ('model', 64), ('effort', 16), ('tool_version', 32)]:
        if body.get(key) is not None:
            line[key] = _text(body[key], limit)
    if body.get('refusal') is not None:
        line['refusal'] = _text(_row(body['refusal'])['code'], 32)
    if body.get('config') is not None:
        line['config_sha256'] = _digest(_row(body['config'])['sha256'])
    if body.get('launch') is not None:
        child_exit = _row(body['launch'])['exit_code']
        line['child_exit'] = None if child_exit is None else _number(child_exit)
    if body.get('output') is not None:
        output = _row(body['output'])
        line['output'] = dict(path=tier_run._path(_path(output['path'])), sha256=_digest(output['sha256']),
                              bytes=_number(output['bytes']))
    if rows := body.get('checks'):
        if not isinstance(rows, list):
            raise ValueError
        failed = [_text(row['id'], 16) for row in rows if row['status'] == 'fail']
        bwrap = body.get('bwrap')
        line['checks'] = dict(verdict='FAIL' if failed else 'PASS', failed=failed,
                              bwrap=None if bwrap is None else _number(bwrap))
    if warnings := body.get('warnings'):
        if not isinstance(warnings, list):
            raise ValueError
        line['warnings'] = [_text(warning, 32) for warning in warnings]
    if body.get('allowance') is not None:
        line['allowance'] = _allowance(body['allowance'])
    if body.get('error') and _row(body['error']).get('code') == 'exit-file-unwritable' and outcome != 'interrupted':
        return 1
    return code


def _empty() -> Row:
    line = result.empty('')
    line.update(kind='run-status', run_id=None, outcome=None, state=None, started_at=None, exit_file_code=None,
                evidence=dict(record=False, receipt=False, exit_file=False))
    return line


def _observe(path: Path, roots: tuple[Path, ...], read_proc: ProcReader) -> tuple[int, str]:
    line = _empty()
    record = _read(Path(str(path) + '.run'), roots)
    data = _row(json.loads(record)) if record is not None else {}
    exit_bytes = None
    live = False
    if record is not None:
        run_id = _text(data['run_id'], 32)
        if data.get('kind') != 'run-record' or not re.fullmatch('[0-9a-f]{32}', run_id):
            raise ValueError
        line.update(run_id=run_id, started_at=_text(data['started_at'], 32))
    raw = _read(path, roots)
    if record is not None and raw is None:
        live = _live(_row(data['supervisor']), read_proc)
        if not live:
            # The supervisor may have published and exited since the first read.
            raw = _read(path, roots)
    if record is not None and data['exit_file'] not in (None, '[redacted]'):
        exit_bytes = _read(_path(data['exit_file']), roots)
        if exit_bytes is not None:
            try:
                line['exit_file_code'] = _number(int(exit_bytes))
            except ValueError:
                pass  # A displaced exit file exists but supplies no child code.
    line['evidence'] = dict(record=record is not None, receipt=raw is not None, exit_file=exit_bytes is not None)
    if record is None:
        line['state'] = 'not-found'
        code = 22
    elif raw is None and live:
        line['state'] = 'running'
        code = 20
    else:
        line['state'] = 'lost'
        code = 21
        if raw is not None:
            try:
                body = json.loads(raw)
            except (UnicodeError, ValueError):
                body = None
            if isinstance(body, dict) and body.get('kind') == 'run' and body.get('run_id') == line['run_id']:
                run_code = _finished(line, body, path, raw)
                _, rendered = result.render(line, run_code)
                if len(rendered.encode()) + 1 > 2048:
                    raise ValueError
                return 0, rendered
    return result.render(line, code)


def command(mode: str, args: Sequence[str], *, monotonic: Callable[[], float] = time.monotonic,
            sleep: Callable[[float], None] = time.sleep, read_proc: ProcReader = Path.read_bytes) -> tuple[int, str]:
    try:
        path, roots, seconds = _parse(mode, args)
        observed = monotonic()
        deadline = observed + seconds
        while True:
            observation = _observe(path, roots, read_proc)
            if observation[0] != 20 or mode != 'wait':
                return observation
            due = min(observed + 1, deadline)
            now = monotonic()
            while now < due:
                sleep(due - now)
                now = monotonic()
            if now >= deadline:
                return observation
            observed = now
    except ReceiptError as exc:
        refusal = exc.code
    except (OSError, TypeError, ValueError, KeyError, RuntimeError):
        refusal = 'invalid-input'
    line = _empty()
    line['refusal'] = refusal
    return result.render(line, 2)
