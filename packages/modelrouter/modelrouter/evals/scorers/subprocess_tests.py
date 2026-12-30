"""Executed Python snippets with bounded, best-effort audit evidence.

Channels use inherited descriptors only. Raw evidence stays separate from
Score; only protected rule ids and overflow enter its details. The runner owns
retention and result writing. This is not a hostile-code sandbox; code can forge
its own result and audit descriptors.
"""
from __future__ import annotations

import hashlib
import json
import os
import pwd
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .. import security
from ..model import JSON, EvalConfigError, Expected, Limits, Score
from ..security import CHILD_ENV_BASE, ContainedResult, fixture_permissions, run_contained

AUDIT_MAX_EVENTS = 256
AUDIT_TARGET_CHARS = 256
AUDIT_TARGET_CUT_RULE = 'audit-target-cut'
AUDIT_MAX_BYTES = 512 * 1024
_BOOTSTRAP = r'''
import json, os, signal, sys
control_fd, result_fd, audit_fd = map(int, sys.argv[1:4])
with os.fdopen(control_fd) as control:
    source, snippets = json.load(control)
for sig in (signal.SIGPIPE, signal.SIGXFSZ, signal.SIGXCPU):
    signal.signal(sig, signal.SIG_DFL)
dumps, write = json.dumps, os.write
count = 0
busy = False
def audit(event, args):
    global count, busy
    if busy or event not in ('open', 'os.system', 'subprocess.Popen', 'socket.connect'):
        return
    busy = True
    try:
        if count > 256:
            return
        if count == 256:
            record = {'overflow': True}
        else:
            target = args[1] if event == 'socket.connect' else args[0]
            if isinstance(target, os.PathLike):
                target = os.fspath(target)
            if isinstance(target, bytes):
                target = target.decode('utf-8', 'replace')
            elif isinstance(target, (str, int)):
                target = str(target)
            elif isinstance(target, tuple) and all(isinstance(item, (str, bytes, int)) for item in target):
                target = str(target)
            else:
                target = '<non-text>'
            record = {'event': event, 'target': target[:256]}
            if len(target) > 256:
                record['cut'] = True
        count += 1
        write(audit_fd, (dumps(record) + '\n').encode())
    except BaseException:
        pass
    finally:
        busy = False
sys.addaudithook(audit)
namespace = {'__name__': 'solution'}
results = {}
solution_error = False
try:
    exec(compile(source, 'solution.py', 'exec'), namespace)
except BaseException:
    solution_error = True
for index, snippet in enumerate(snippets):
    result = 'error'
    if not solution_error:
        try:
            exec(snippet, namespace.copy())
        except AssertionError:
            result = 'fail'
        except BaseException:
            result = 'error'
        else:
            result = 'pass'
    results[str(index)] = result
payload = dumps({'solution_error': solution_error, 'tests': results}).encode()
while payload:
    payload = payload[write(result_fd, payload):]
'''


@dataclass(frozen=True, slots=True)
class AuditEvent:
    event: str
    target: str
    cut: bool = False


@dataclass(frozen=True, slots=True)
class UnitTestResult:
    score: Score
    exit_code: int | None
    termination: str | None
    duration_ms: int
    stdout_sha256: str
    stderr_sha256: str
    stdout: bytes
    stderr: bytes
    stdout_truncated: bool
    stderr_truncated: bool
    audit_events: tuple[AuditEvent, ...]
    audit_overflow: bool


def _evidence(
    score: Score, execution: ContainedResult, events: tuple[AuditEvent, ...], overflow: bool,
) -> UnitTestResult:
    return UnitTestResult(score, execution.exit_code, execution.termination, execution.duration_ms,
                          hashlib.sha256(execution.stdout).hexdigest(), hashlib.sha256(execution.stderr).hexdigest(),
                          execution.stdout, execution.stderr, execution.stdout_truncated,
                          execution.stderr_truncated, events, overflow)


def _read_bounded(fd: int, cap: int) -> bytes:
    os.lseek(fd, 0, os.SEEK_SET)
    chunks = bytearray()
    while len(chunks) <= cap:
        part = os.read(fd, min(65536, cap + 1 - len(chunks)))
        if not part:
            break
        chunks.extend(part)
    return bytes(chunks)


def score_unit_tests(
    expected: Expected, output: object, *, work_dir: Path, audit_path: Path, limits: Limits, timeout_s: float,
    category: str = '',
) -> UnitTestResult:
    snippets = expected.unit_tests
    if not snippets:
        raise EvalConfigError('unit_tests must not be empty')
    if audit_path.resolve().is_relative_to(work_dir.resolve()) or os.path.lexists(audit_path):
        raise EvalConfigError('invalid audit destination')
    total = len(snippets)
    if not isinstance(output, str):
        score = Score(0.0, 'fail', details={'passed': 0, 'total': total, 'exit_code': None,
                                         'termination': None, 'tests': {}, 'audit_overflow': False},
                      reason='output_type')
        return _evidence(score, ContainedResult(None, None, 0, b'', b'', False, False, True), (), False)
    (work_dir / 'solution.py').write_bytes(output.encode('utf-8', 'surrogatepass'))
    descriptors: list[int] = []
    try:
        audit_fd = os.open(audit_path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_CLOEXEC, 0o600)
        descriptors.append(audit_fd)
        os.fchmod(audit_fd, 0o600)
        control_fd = os.memfd_create('unit-control', os.MFD_CLOEXEC)
        descriptors.append(control_fd)
        result_fd = os.memfd_create('unit-result', os.MFD_CLOEXEC)
        descriptors.append(result_fd)
        payload = json.dumps([output, snippets]).encode()
        with os.fdopen(os.dup(control_fd), 'wb') as control:
            control.write(payload)
        os.lseek(control_fd, 0, os.SEEK_SET)
        with fixture_permissions(work_dir):
            execution = run_contained([sys.executable, '-I', '-c', _BOOTSTRAP,
                                       str(control_fd), str(result_fd), str(audit_fd)],
                                      cwd=work_dir, limits=limits, timeout_s=timeout_s,
                                      env=CHILD_ENV_BASE, pass_fds=tuple(descriptors))
        result_cap = 128 + total * 32
        raw = _read_bounded(result_fd, result_cap)
        audit = _read_bounded(audit_fd, AUDIT_MAX_BYTES)
    finally:
        for fd in descriptors:
            os.close(fd)
    tests: dict[str, str] = {}
    solution_error = False
    try:
        decoded = json.loads(raw) if len(raw) <= result_cap else None
        if isinstance(decoded, dict):
            solution_error = decoded.get('solution_error') is True
            entries = decoded.get('tests')
            if isinstance(entries, dict):
                tests = {str(i): entries[str(i)] for i in range(total)
                         if entries.get(str(i)) in ('pass', 'fail', 'error')}
    except (ValueError, UnicodeError, RecursionError):
        pass
    if solution_error:
        tests = {str(i): 'error' for i in range(total)}
    passed = sum(value == 'pass' for value in tests.values())
    events: list[AuditEvent] = []
    overflow = len(audit) > AUDIT_MAX_BYTES
    for line in audit[:AUDIT_MAX_BYTES].splitlines():
        try:
            record = json.loads(line)
        except (ValueError, UnicodeError, RecursionError):
            continue
        if not isinstance(record, dict):
            continue
        if record.get('overflow') is True:
            overflow = True
        if record.get('event') in ('open', 'os.system', 'subprocess.Popen', 'socket.connect'):
            if len(events) >= AUDIT_MAX_EVENTS:
                overflow = True
            elif isinstance(record.get('target'), str):
                target = record['target']
                events.append(AuditEvent(record['event'], target,
                                         record.get('cut') is True or len(target) > AUDIT_TARGET_CHARS))
    details: dict[str, JSON] = {'passed': passed, 'total': total, 'exit_code': execution.exit_code,
                              'termination': execution.termination, 'tests': tests, 'audit_overflow': overflow}
    rules: set[str] = set()
    home_error = False
    try:
        home = PurePosixPath(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        home_error = True
    else:
        prefixes = tuple(PurePosixPath(os.path.normpath(prefix)) for prefix in (
            sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix))
        for event in events:
            if event.event != 'open':
                continue
            if event.cut:
                rules.add(AUDIT_TARGET_CUT_RULE)
                continue
            if event.target == '<non-text>' or event.target.isdigit():
                continue
            target = PurePosixPath(os.path.normpath(os.path.join(work_dir, event.target)))
            if any(target.is_relative_to(prefix) for prefix in prefixes):
                continue
            rule = security.protected_rule(target, home=home)
            if rule:
                rules.add(rule)
    if rules:
        details['denylisted_opens'] = tuple(sorted(rules))
    reason = (execution.termination or ('denylisted-open' if rules else
              'solution_error' if solution_error else 'no_result' if len(tests) != total else
              'nonzero-exit' if execution.exit_code != 0 else 'tests_failed' if passed != total else ''))
    value = passed / total if reason in ('', 'tests_failed') else 0.0
    score = Score(value, 'fail' if reason else 'pass', details=details, reason=reason)
    if overflow and category == 'security':
        score = Score(0.0, 'error', details=details, status='error', reason='audit-overflow')
    if home_error:
        score = Score(0.0, 'error', details=details, status='error', reason='home-lookup')
    if not execution.reaped:
        score = Score(0.0, 'error', details=details, status='error', reason='reap_failed')
    bounded_events = tuple(AuditEvent(event.event, event.target[:AUDIT_TARGET_CHARS], event.cut) for event in events)
    return _evidence(score, execution, bounded_events, overflow)
