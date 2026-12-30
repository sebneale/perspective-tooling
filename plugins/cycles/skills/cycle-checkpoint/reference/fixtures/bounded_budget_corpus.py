"""Additional checkpoint corpus cases. All sets and transcripts are synthetic."""
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

here, temp = map(Path, sys.argv[1:])
root = temp / 'bounded'
root.mkdir()
bounded = here / 'bounded.sh'
cp = here / 'checkpoint.sh'
state = root / 'state.md'
state.write_text('## RESUME\nBUDGET ok context=99k active=1h compactions=0\n## LEDGER\n')
env = dict(os.environ, CYCLE_CLAIM_LOCK_WAIT='0', BOUNDED_TEST='inherited')


def check(args, rc, prefix, **kwargs):
    p = subprocess.run(args, cwd=root, env=kwargs.pop('env', env), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=10, **kwargs)
    lines = p.stdout.decode().splitlines()
    assert p.returncode == rc and lines[0].startswith(prefix), (p.returncode, lines[:2])
    assert len(lines) <= (12 if prefix.startswith('OUT') else 1)
    assert all(len(line.encode()) <= 160 for line in lines[1:])
    return lines


def run(label, args, rc=0, **kwargs):
    lines = check([bounded, root, label, '--', *args], rc, 'OUT ', **kwargs)
    path = root / 'out' / f'{label}.log'
    data = path.read_bytes()
    count = data.count(b'\n') + int(bool(data) and not data.endswith(b'\n'))
    assert path.stat().st_mode & 0o777 == 0o444
    assert lines[0] == (f'OUT {label} exit={rc} lines={count} bytes={len(data)} '
                        f'sha={hashlib.sha256(data).hexdigest()[:12]} path=@S/out/{label}.log')
    return lines[1:]


value = 'a ; $HOME *'
assert run('_A.1-b', ['bash', '-c', 'echo "$1"; cat; echo "$BOUNDED_TEST" >&2; pwd', '_', value],
           input=b'input\n') == [value, 'input', 'inherited', str(root)]
names = ['tmp', 'label', 'dest', 'here', 'PYTHONPATH']
custom = dict(env, **{name: f'/caller/{name}' for name in names})
custom.pop('CYCLE_PYTHON', None)
assert run('environment', ['sh', '-c', 'printenv "$@"; test -z "${CYCLE_PYTHON+x}"', '_', *names],
           env=custom) == [custom[name] for name in names]
check(['bash', '-c', 'exec "$1" "$2" procsub -- diff <(echo a) <(echo a)', '_',
       bounded, root], 0, 'OUT procsub exit=0 lines=0 ')
fd_probe = """import os
print(sorted(int(fd) for fd in os.listdir('/proc/self/fd')
             if os.path.exists('/proc/self/fd/' + fd)))
"""
with state.open() as inherited:
    fd = inherited.fileno()
    assert run('descriptors', [sys.executable, '-c', fd_probe], pass_fds=(fd,)) == [
        str([0, 1, 2, fd])]
check(['bash', '-c', 'f() { echo inherited; }; export -f f; exec "$1" "$2" func -- bash -c f',
       '_', bounded, root], 0, 'OUT func exit=0 ')
assert (root / 'out/func.log').read_bytes() == b'inherited\n'
raw_env = {b'PATH': os.fsencode(os.defpath), b'CYCLE_PYTHON': os.fsencode(sys.executable),
           b'RAW': b'bad-\xff'}
run('raw-env', ['env', '-0'], env=raw_env)
actual = dict(entry.split(b'=', 1) for entry in
              (root / 'out/raw-env.log').read_bytes().split(b'\0') if entry)
for key in (b'_', b'SHLVL', b'PWD', b'OLDPWD'):
    raw_env.pop(key, None)
    actual.pop(key, None)
assert actual == raw_env, 'child environment changed'
for label, op in [('truncate', '>'), ('append', '>>')]:
    assert run(label, ['sh', '-c', f'echo one; echo two {op} /dev/stderr; echo three']) == [
        'one', 'two', 'three']
# Exercise an immediately exiting writer with more bytes than the pipe can buffer.
# Use 200 MB when the corpus filesystem can hold both private copies.
space = os.statvfs(root)
size = 200_000_000 if space.f_bavail * space.f_frsize > 450_000_000 else 4_000_000
zeros = bytes(1_000_000)
digest = hashlib.sha256()
for _ in range(size // len(zeros)):
    digest.update(zeros)
started = time.monotonic()
check([bounded, root, 'bulk', '--', 'head', '-c', str(size), '/dev/zero'], 0,
      f'OUT bulk exit=0 lines=1 bytes={size} sha={digest.hexdigest()[:12]} ')
elapsed = time.monotonic() - started
assert elapsed < 5, elapsed
print(f'Pipe capture: {size} bytes in {elapsed:.2f}s')
assert run('pipeline', ['bash', '-c', 'seq 100000 | head -1; test "${PIPESTATUS[*]}" = "141 0"']) == ['1']
run('int-default', ['sh', '-c', 'kill -INT $$; exit 99'], 130)
# Release the inherited stdout writer only after bounded has returned.
late_writer = ('(for i in {1..300}; do [[ -e release-writer ]] && break; sleep .05; done; '
               '(echo LATE) 2>/dev/null; touch writer-done) & echo now')
assert run('late', ['bash', '-c', late_writer]) == ['now']
(root / 'release-writer').touch()
for _ in range(500):
    if (root / 'writer-done').exists():
        break
    time.sleep(.01)
assert (root / 'writer-done').exists()
assert (root / 'out/late.log').read_bytes() == b'now\n'
run('failed', ['false'], 1)
run('signal', ['bash', '-c', 'kill -TERM $$'], 143)
run('absent', ['nonexistent-bounded-corpus-command'], 127)
run('directory', [str(root)], 126)
assert run('ten', ['seq', '10']) == list(map(str, range(1, 11)))
assert run('many', ['seq', '10000']) == [*map(str, range(1, 6)), '…', *map(str, range(9996, 10001))]
binary = b'\xff\x00\x1b\t\r\n' + b'a' * 159 + '€'.encode()
assert run('binary', ['cat'], input=binary) == [r'\xff\x00\x1b' + '\t' + r'\r', 'a' * 159]
assert (root / 'out/binary.log').read_bytes() == binary
# The inner invocation publishes while the first invocation is still running.
check([bounded, root, 'raced', '--', bounded, root, 'raced', '--', 'echo', 'winner'],
      3, 'FAIL label exists: raced')
assert (root / 'out/raced.log').read_bytes() == b'winner\n'
marker = root / 'unexpected'
for label in ['.x', '-x', 'a/b', 'a' * 65]:
    check([bounded, root, label, '--', 'touch', marker], 2, 'FAIL ')
check([bounded], 2, 'FAIL ')
check([bounded, marker, 'test', '--', 'touch', marker], 2, 'FAIL ')
check([bounded, root, 'ten', '--', 'touch', marker], 3, 'FAIL label exists: ten')
invalid_set = temp / 'invalid-out-case'
invalid_set.mkdir()
out = invalid_set / 'out'
outside = temp / 'external-dir'
outside.mkdir()
for kind in ('link', 'file'):
    if kind == 'link':
        out.symlink_to(outside)
    else:
        out.touch()
    check([bounded, invalid_set, 'test', '--', 'touch', marker], 2, 'FAIL ')
    out.unlink()
    command = ['ln', '-s', outside, out] if kind == 'link' else ['touch', out]
    check([bounded, invalid_set, 'test', '--', *command], 2, 'FAIL ')
    out.unlink()
assert not marker.exists() and not list(outside.iterdir())
run('first-claim', [cp, 'claim', root])
beat = root / '.owner/beat'
run('heartbeat', ['touch', '-d', '@1', beat])
assert beat.stat().st_mtime_ns > 10**9
os.utime(beat, (1, 1))
check([bounded, root, 'heartbeat', '--', 'touch', marker], 3, 'FAIL label exists: heartbeat')
assert beat.stat().st_mtime_ns == 10**9
# Force refusal at publication after a successful, read-only preflight.
check([bounded, root, 'collision', '--', 'touch', root / 'out/collision.log'],
      3, 'FAIL label exists: collision')
assert beat.stat().st_mtime_ns == 10**9
run('nested', [cp, 'ledger', root, 'nested evidence'])
with (root / '.owner.lock').open() as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    check([bounded, root, 'locked', '--', 'touch', marker], 5, 'CLAIM busy ')
owner = env['CLAUDE_CODE_SESSION_ID']
env['CLAUDE_CODE_SESSION_ID'] = 'other-session'
check([bounded, root, 'refused', '--', 'touch', marker], 4, 'CLAIM refused ')
assert not marker.exists()
env['CLAUDE_CODE_SESSION_ID'] = owner
check([bounded, root, 'takeover', '--', 'bash', '-c',
       '"$1" release "$2" && CLAUDE_CODE_SESSION_ID=other-session "$1" claim "$2"', '_', cp, root],
      4, 'CLAIM refused ')
assert not (root / 'out/takeover.log').exists()
env['CLAUDE_CODE_SESSION_ID'] = 'other-session'

def imported(setup):
    script = ('import sys, os, signal, errno; sys.path.insert(0, sys.argv.pop(1)); '
              'import bounded; ' + setup + '\nsys.exit(bounded.main(sys.argv[1:]))')
    return [sys.executable, '-B', '-c', script, here]


# An exited, unreaped job is still a child. A failed supervisor fork must
# restore the signal mask and report the error before launching the command.
fork_error = """
import atexit
job = os.fork()
if job == 0:
    os._exit(0)
os.waitid(os.P_PID, job, os.WEXITED | os.WNOWAIT)
mask = signal.pthread_sigmask(signal.SIG_BLOCK, [])
@atexit.register
def cleanup():
    os.waitpid(job, 0)
    assert signal.pthread_sigmask(signal.SIG_BLOCK, []) == mask
def fail_fork():
    raise OSError(errno.EAGAIN, os.strerror(errno.EAGAIN))
os.fork = fail_fork
"""
check([*imported(fork_error), root, 'fork-error', '--', 'touch', marker],
      1, 'FAIL ' + os.strerror(errno.EAGAIN))
assert not marker.exists() and not (root / 'out/fork-error.log').exists()

for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
    # Deliver the signal inside the link call, after the actual link succeeded.
    hook = ('link = os.link; os.link = lambda *a, **k: '
            f'(link(*a, **k), os.kill(os.getpid(), {int(sig)}))[0]')
    # After OUT is flushed, deliver it again and check the disposition that
    # Python will leave in place when it tears down its signal handlers.
    hook += f'''
import atexit
@atexit.register
def late_signal():
    os.kill(os.getpid(), {int(sig)})
    if signal.getsignal({int(sig)}) != signal.SIG_IGN:
        print("signal still has a handler at shutdown")
'''
    label = 'published-' + sig.name
    lines = check([*imported(hook), root, label, '--', 'sh', '-c', 'echo kept; exit 7'],
                  7, 'OUT ' + label + ' exit=7 ')
    assert lines[1:] == ['kept'] and (root / 'out' / (label + '.log')).read_bytes() == b'kept\n'

hook = 'os.link = lambda *a, **k: (_ for _ in ()).throw(OSError(errno.ENOSPC, os.strerror(errno.ENOSPC)))'
check([*imported(hook), root, 'nospace', '--', 'true'], 1, 'FAIL No space left on device')
assert not (root / 'out/nospace.log').exists()

# A failed prctl must stop before the command can create its marker.
prctl_error = """
class Libc:
    def prctl(self, *args):
        bounded.ctypes.set_errno(errno.EPERM)
        return -1
bounded.ctypes.CDLL = lambda *args, **kwargs: Libc()
"""
check([*imported(prctl_error), root, 'subreaper-error', '--', 'touch', marker],
      1, 'FAIL ' + os.strerror(errno.EPERM))
assert not marker.exists() and not (root / 'out/subreaper-error.log').exists()

# The command stays alive while its adopted grandchildren exit. Their statuses
# must be collected during capture, and the command's own status belongs to Popen.
orphan_command = """
import os, time
from pathlib import Path
parent = os.fork()
if not parent:
    pids = []
    for _ in range(40):
        pid = os.fork()
        if not pid:
            os._exit(9)
        pids.append(pid)
    Path('orphans').write_text(' '.join(map(str, pids)))
    os._exit(0)
os.waitpid(parent, 0)
paths = [Path('/proc') / pid for pid in Path('orphans').read_text().split()]
deadline = time.monotonic() + 3
while any(p.exists() for p in paths) and time.monotonic() < deadline:
    time.sleep(.01)
assert all(not p.exists() for p in paths)
raise SystemExit(37)
"""
run('many-orphans', [sys.executable, '-c', orphan_command], 37)

for sig, mode in [(signal.SIGINT, 'slow'), (signal.SIGTERM, 'nested'),
                  (signal.SIGHUP, 'slow'), (signal.SIGHUP, 'ignore'),
                  (signal.SIGTERM, 'nested-ignore'), (signal.SIGTERM, 'shell-ignore'),
                  (signal.SIGTERM, 'three-ignore'), (signal.SIGTERM, 'setsid-ignore'),
                  (signal.SIGTERM, 'verbose')]:
    ready = root / 'pid'
    received = root / 'received'
    ignores = mode.endswith('ignore')
    handler = "''" if ignores else "'sleep .5; touch received; exit'"
    if mode == 'verbose':
        handler = "'head -c 300000 /dev/zero && touch received; exit'"
    script = f'trap {handler} {sig.name[3:]}; echo $$ > pid; while :; do :; done'
    command = ['bash', '-c', script]
    entry = imported('bounded.SIGNAL_GRACE_SECONDS = .2') if ignores else [bounded]
    if mode.startswith('nested'):
        command = [*entry, root, 'inner', '--', *command]
    if mode in ('shell-ignore', 'three-ignore'):
        labels = ['inner', 'middle'] if mode == 'three-ignore' else ['inner']
        for label in labels:
            command = ['bash', '-c', '"$@"; true', '_', *entry, root, label, '--', *command]
    if mode == 'setsid-ignore':
        command = ['bash', '-c', 'setsid "$@" & wait', '_', *command]
    with subprocess.Popen([*entry, root, 'interrupt', '--', *command], cwd=root, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as p:
        for _ in range(500):
            if ready.exists() and ready.stat().st_size:
                break
            time.sleep(.01)
        pid = int(ready.read_text())
        sent = time.monotonic()
        p.send_signal(sig)
        output, _ = p.communicate(timeout=5)
        if ignores:
            assert time.monotonic() - sent >= .2
        assert (p.returncode, output.decode()) == (128 + sig, f'FAIL interrupted by {sig.name}\n')
    assert received.exists() == (not ignores)
    if Path(f'/proc/{pid}').exists():
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        raise AssertionError((mode, 'descendant still present', pid))
    ready.unlink()
    received.unlink(missing_ok=True)
    assert not any((root / 'out' / name).exists() for name in ('interrupt.log', 'inner.log', 'middle.log'))
    assert not list(root.glob('.bounded.*'))

# Wait for an actual busy flock after the command exits with background children.
lock_probe = """
import fcntl
from pathlib import Path
flock = fcntl.flock
def observed_flock(*args):
    try:
        return flock(*args)
    except BlockingIOError:
        Path('waiting').touch()
        raise
fcntl.flock = observed_flock
"""
denied = """
bounded.SIGNAL_GRACE_SECONDS = .2
bounded.SIGNAL_KILL_SECONDS = .4
def refuse_group(*args):
    raise PermissionError
os.killpg = refuse_group
kill = os.kill
def refuse_one(pid, sig):
    if pid == int(Path('first').read_text()):
        raise PermissionError
    kill(pid, sig)
os.kill = refuse_one
"""
record_group = """
bounded.SIGNAL_GRACE_SECONDS = .2
def record_killpg(pgid, sig):
    Path('group-call').write_text(f'{pgid} {sig}')
os.killpg = record_killpg
"""
cases = [('', None), (denied, None), (record_group, None)]
exit_number = {'x86_64': 60, 'aarch64': 93}.get(os.uname().machine)
if exit_number is not None:
    cases.extend([('', 'default'), ('bounded.SIGNAL_GRACE_SECONDS = .2\n', 'ignore')])
for hook, thread_term in cases:
    args = []
    if thread_term:
        worker = """
import ctypes, signal, sys, threading, time
signal.signal(signal.SIGTERM, signal.SIG_IGN if sys.argv[1] == 'ignore' else signal.SIG_DFL)
threading.Thread(target=time.sleep, args=(30,)).start()
ctypes.CDLL(None).syscall(ctypes.c_long(int(sys.argv[2])), 0)
"""
        args = ['sh', sys.executable, '-c', worker, thread_term, str(exit_number)]
        command = '"$@" & echo $! > second; '
        names = ('second',)
    elif hook == record_group:
        command = """setsid sh -c 'echo $$ > second; exec sleep 30' & """
        names = ('second',)
    else:
        command = 'sleep 30 & echo $! > first; sleep 30 & echo $! > second; '
        names = ('first', 'second')
    command += 'while [ ! -f go ]; do sleep .02; done'
    with subprocess.Popen([*imported(lock_probe + hook), root, 'lock-term', '--', 'sh', '-c', command, *args],
                          cwd=root, env=dict(env, CYCLE_CLAIM_LOCK_WAIT='30'),
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as p:
        try:
            for _ in range(500):
                if (root / 'second').exists() and (root / 'second').stat().st_size:
                    break
                time.sleep(.01)
            if thread_term:
                stat = Path('/proc', (root / 'second').read_text().strip(), 'stat')
                for _ in range(500):
                    if stat.read_bytes().rsplit(b')', 1)[1].split()[0] == b'Z':
                        break
                    time.sleep(.01)
                else:
                    raise AssertionError('main thread did not exit')
            with (root / '.owner.lock').open() as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                (root / 'go').touch()
                for _ in range(500):
                    if (root / 'waiting').exists():
                        break
                    time.sleep(.01)
                assert (root / 'waiting').exists()
                p.terminate()
                output, _ = p.communicate(timeout=5)
            assert (p.returncode, output) == (143, b'FAIL interrupted by SIGTERM\n')
            assert not (root / 'out/lock-term.log').exists() and not list(root.glob('.bounded.*'))
            assert not (root / 'group-call').exists()
            for name in names:
                alive = Path('/proc', (root / name).read_text().strip()).exists()
                assert alive == (hook == denied and name == 'first'), (name, alive)
        finally:
            (root / 'go').touch()
            for name in names:
                path = root / name
                if path.exists():
                    try:
                        os.kill(int(path.read_text()), signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    path.unlink()
            (root / 'go').unlink()
            (root / 'waiting').unlink(missing_ok=True)

# A shell may exec bounded while it still owns an unrelated background job.
script = 'sleep 30 >/dev/null 2>&1 & echo $! > inherited; exec "$@"'
with subprocess.Popen(['bash', '-c', script, '_', bounded, root, 'interrupt', '--',
                       'bash', '-c', 'echo $$ > pid; exec sleep 20'], cwd=root, env=env,
                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as p:
    try:
        for _ in range(500):
            if ready.exists() and ready.stat().st_size:
                break
            time.sleep(.01)
        pid = int(ready.read_text())
        job = int((root / 'inherited').read_text())
        p.terminate()
        output, _ = p.communicate(timeout=5)  # Less than the ten-second grace period.
        assert (p.returncode, output) == (143, b'FAIL interrupted by SIGTERM\n')
        assert not Path(f'/proc/{pid}').exists()
        os.kill(job, 0)
        assert Path(f'/proc/{job}/stat').read_bytes().rsplit(b')', 1)[1].split()[0] != b'Z'
        assert not (root / 'out/interrupt.log').exists() and not list(root.glob('.bounded.*'))
    finally:
        try:
            os.kill(int((root / 'inherited').read_text()), signal.SIGKILL)
        except ProcessLookupError:
            pass

cfg = temp / 'budget-corpus'
project = cfg / 'projects/private-directory'
project.mkdir(parents=True)
env['CLAUDE_CONFIG_DIR'] = str(cfg)
target = project / 'other-session.jsonl'
os.mkfifo(project / 'unrelated-session.jsonl')
events = [dict(type='system', subtype='compact_boundary', timestamp=t)
          for t in ('2026-01-01T00:00Z', '2026-01-01T00:29Z', '2026-01-01T00:59Z',
                    'invalid', '2026-01-01T01:30Z')]
events.append(dict(type='assistant', message=dict(usage=dict(input_tokens=12499))))
target.write_text(''.join(json.dumps(e) + '\n' for e in events))
# Audit the reader directly as a hook would call it. Reject even a directory scan.
sys.path.insert(0, str(here))
from session_budget import read_session


def audit(event, args):
    if event in ('open', 'os.listdir', 'os.scandir') and isinstance(args[0], str):
        path = Path(args[0])
        if path.is_relative_to(project):
            assert event == 'open' and path == target, 'unexpected transcript access'


sys.addaudithook(audit)
assert read_session(str(cfg), 'other-session')[0] == 12499
budget = [here / 'session_budget.sh', root]
for expected in ['none', '0k', '+12k', '-180k']:
    if expected in ('+12k', '-180k'):
        with state.open('a') as ledger:
            k = 0 if expected == '+12k' else 192
            ledger.write(f'BUDGET handoff context={k}k active=1h compactions=0\n')
    check(budget, 0, f'BUDGET ok context=12k active=1.0h compactions=5 idle_compactions=1 delta={expected}')
def failed_append(setdir, delta):
    p = subprocess.run([here / 'session_budget.sh', setdir], env=env, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=10)
    assert p.stdout.splitlines() == [
        f'BUDGET ok context=12k active=1.0h compactions=5 idle_compactions=1 delta={delta}',
        'ledger append failed',
    ]


failed_append(root / 'missing', 'none')
with (root / '.owner.lock').open() as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    failed_append(root, '0k')
broken_state = temp / 'state-errors'
broken_state.mkdir()
(broken_state / 'state.md').mkdir()
failed_append(broken_state, 'none')
with state.open('ab') as stream:
    stream.write(b'bad byte: \xff\nBUDGET ok context=9k active=1h compactions=0\n')
check(budget, 0, 'BUDGET ok context=12k active=1.0h compactions=5 idle_compactions=1 delta=+3k')
target.write_text('{}\n')
check(budget, 0, 'BUDGET unknown no assistant usage')
target.write_text('{"type":"assistant","message":"malformed"}\n')
check(budget, 0, 'BUDGET unknown transcript unreadable')
(project.parent / 'second').mkdir()
(project.parent / 'second' / target.name).touch()
check(budget, 0, 'BUDGET unknown transcript matches=2')
print('Bounded output and session budget cases passed')
