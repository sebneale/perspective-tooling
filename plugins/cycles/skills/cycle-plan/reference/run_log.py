"""Model runs across sets: one line per outcome of a run, without prompt or output text."""
from contextlib import contextmanager
import collections
import datetime
import fcntl
import json
import os
import re
import socket
import stat
import time

LOCK_SECONDS = 2
REASONS = ('gate', 'invalid-review', 'no-work', 'made-up', 'write-scope', 'unusable')
RUN = ('host', 'set', 'id', 'prompt')
CELL = ('model', 'effort', 'role')
FIELDS = ('utc', 'month', *RUN, *CELL, 'class', 'why', 'evidence')


def now():
    return datetime.datetime.now(datetime.UTC)


def private(info, kind):
    return kind(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022


@contextmanager
def locked(state):
    if not private(state.lstat(), stat.S_ISDIR):
        raise OSError('run-state folder')
    folder = state/'cycle-log'
    folder.mkdir(mode=0o700, exist_ok=True)
    if not private(folder.lstat(), stat.S_ISDIR):
        raise OSError('cycle-log folder')
    fd = os.open(folder/'lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        deadline = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.02)
        yield folder/'runs'
    finally:
        os.close(fd)


def load(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return b''
    with os.fdopen(fd, 'rb') as f:
        if not private(os.fstat(fd), stat.S_ISREG):
            raise OSError('cycle-log file')
        return f.read()


def parse(data):
    """Return the readable lines by run, oldest first, and the number of unreadable lines."""
    runs, bad = collections.defaultdict(list), 0
    for line in data.splitlines():
        try:
            entry = json.loads(line)
            if not all(isinstance(entry[k], str) for k in FIELDS):
                raise ValueError
            runs[tuple(entry[k] for k in RUN)].append(entry)
        except (ValueError, KeyError, TypeError, RecursionError):
            bad += 1
    return runs, bad


def record(state, run, outcome, why='-', evidence='-', finished=None):
    """Add one outcome of a run. The last line of a run is its result. A repeat adds nothing."""
    moment = now()
    entry = {k: str(run.get(k) or '-') for k in RUN + CELL}
    entry.update({'utc': moment.strftime('%Y-%m-%dT%H:%M:%SZ'), 'month': (finished or moment).strftime('%Y-%m'),
                  'host': socket.gethostname(), 'class': outcome, 'why': why, 'evidence': str(evidence)})
    with locked(state) as path:
        data = load(path)
        earlier = parse(data)[0].get(tuple(entry[k] for k in RUN), [])
        if earlier:
            # All lines of a run belong to the month of its first one.
            entry['month'] = earlier[0]['month']
        if outcome == 'held' and any(e['class'] != 'held' for e in earlier):
            # Another observer was faster: the run has its result.
            return
        # A verdict is read again at every status. Only a judgment may return to an earlier reason.
        known = earlier[-1:] if outcome == 'rejected' else earlier
        if any((e['class'], e['why']) == (outcome, why) for e in known):
            return
        line = json.dumps(entry, sort_keys=True).encode() + b'\n'
        # A writer that was killed may leave half a line. Never join the next one to it.
        if data and not data.endswith(b'\n'):
            line = b'\n' + line
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, 'wb') as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())


def report(state, since=None, listing=False):
    """Print one line for the total and one per model, effort and role."""
    runs, bad = {}, 0
    if os.path.lexists(state/'cycle-log'):
        with locked(state) as path:
            runs, bad = parse(load(path))
    last = [lines[-1] for lines in runs.values() if lines[0]['month'] >= (since or '')]
    failed = [e for e in last if e['class'] != 'completed']
    print(f"FAILURES since={since or 'start'} runs={len(last)} failed={len(failed)} unreadable={bad}")
    cells = collections.defaultdict(list)
    for e in last:
        cells['/'.join(e[k] for k in CELL)].append(e)
    for cell, members in sorted(cells.items()):
        kinds = collections.Counter(e['class'] if e['why'] == '-' else e['class'] + ':' + e['why']
                                    for e in members if e['class'] != 'completed')
        total = sum(kinds.values())
        print(f'MODEL {cell} runs={len(members)} failed={total} rate={100 * total / len(members):.0f}%'
              + ''.join(f' {kind}={n}' for kind, n in sorted(kinds.items())))
    if listing:
        for e in sorted(failed, key=lambda e: e['utc']):
            print('FAILED', e['utc'], e['model'], e['role'], e['class'], e['why'], e['set'] + '/' + e['id'], e['evidence'])
    return 0


def valid_month(text):
    return bool(re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])', text))
