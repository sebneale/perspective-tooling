"""Exercise hook entry points against a disposable registered set."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import subprocess
import sys
import time

ref, root = map(Path, sys.argv[1:])
sid = os.environ['CLAUDE_CODE_SESSION_ID']
registry = Path(os.environ['CYCLE_CHECKPOINT_REGISTRY'])
registry_state = registry / (sid + '.budget')
post = dict(session_id=sid, hook_event_name='PostToolUse', transcript_path=str(root / 'other-session'))
auto = dict(session_id=sid, hook_event_name='PreCompact', trigger='auto')


def hook(name, event):
    data = event if isinstance(event, bytes) else json.dumps(event).encode()
    p = subprocess.run([ref / 'hooks' / (name + '.sh')], input=data, capture_output=True,
                       timeout=10, check=True)
    assert not p.stderr
    return p.stdout.decode()


def children_ms():
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (used.ru_utime + used.ru_stime) * 1000


def warn(event=post):
    return hook('budget_warn', event)


def steer(event=auto):
    return hook('precompact_steer', event)


def checkpoint(op, *args):
    subprocess.run([ref / 'checkpoint.sh', op, root, *args], capture_output=True, check=True)


for call, event in [(warn, post), (steer, auto)]:
    for invalid in [b'', b'{}xxx', b'x' * 40000, event]:
        assert not call(invalid)
# The budget hook starts Python only while a set is registered.
real_python = os.environ.get('CYCLE_PYTHON')
started, stand_in = root.parent / 'started', root.parent / 'stand-in-python'
stand_in.write_text(f'#!/bin/sh\n: > "{started}"\n')
stand_in.chmod(0o755)
os.environ['CYCLE_PYTHON'] = str(stand_in)
assert not warn() and not started.exists()
registry.mkdir(parents=True, exist_ok=True)
(registry / 'other-session.path').write_text('')
assert not warn() and started.exists()
for path in (registry / 'other-session.path', started, stand_in):
    path.unlink()
if real_python is None:
    del os.environ['CYCLE_PYTHON']
else:
    os.environ['CYCLE_PYTHON'] = real_python
checkpoint('write')
transcript = Path(os.environ['CLAUDE_CONFIG_DIR'], 'projects', 'fixture', sid + '.jsonl')
transcript.parent.mkdir(parents=True)
def record(ctx, pad=0):
    transcript.write_text(json.dumps(dict(type='assistant', message=dict(
        content='private message' + 'x' * pad, usage=dict(input_tokens=ctx)))) + '\n')


os.mkfifo(post['transcript_path'])  # Opening the supplied path would block the hook.
record(249999)
os.utime(transcript, ns=(0, transcript.stat().st_mtime_ns))
os.environ['CYCLE_BUDGET_SOFT'] = '1.5'
assert not warn() and transcript.stat().st_atime_ns == 0
assert not registry_state.exists()
del os.environ['CYCLE_BUDGET_SOFT']
assert not warn()
record(250000, 100000)
assert not warn()
record(250001, 100001)
assert not warn()
record(250001, 5000000)
assert not warn(dict(post, agent_id='worker'))
start = time.monotonic()
assert json.loads(warn())['hookSpecificOutput']['additionalContext'] == (
    'CYCLE BUDGET soft context=250k — bring RESUME current and checkpoint now')
print(f'5 MB transcript parse {(time.monotonic()-start)*1000:.1f} ms', flush=True)
for event in [post, dict(post, tool_response='private result' + 'x' * 5000000)]:
    data = json.dumps(event).encode()
    samples = []
    for _ in range(5):
        start, before = time.monotonic(), children_ms()
        assert not warn(data)
        samples.append((children_ms() - before, (time.monotonic() - start) * 1000))
    # A busy host stretches elapsed time far more than processor time, so the 150 ms limit counts the latter.
    # The elapsed limit fails only if all five calls take 1 s or more. A shorter wait without computing goes unseen.
    processor, elapsed = map(min, zip(*samples))
    print(f'cached input {len(data)} bytes {processor:.1f} ms processor, {elapsed:.1f} ms elapsed', flush=True)
    assert processor < 150 and elapsed < 1000, (processor, elapsed)
for events in [
    [dict(type='assistant', timestamp='2026-01-01T00:00:00Z',
          message=dict(usage=dict(input_tokens=0))), dict(timestamp='2026-01-01T00:00:01')],
    [dict(type='assistant', message='private message')],
]:
    transcript.write_text(''.join(json.dumps(event) + '\n' for event in events))
    assert not warn() and registry_state.read_text() == f'{transcript.stat().st_size} 1\n'
    os.utime(transcript, ns=(0, transcript.stat().st_mtime_ns))
    assert not warn() and transcript.stat().st_atime_ns == 0
transcript.write_text('{}\n')
assert not warn() and registry_state.read_text() == '3 1\n'
record(0)
assert not warn() and registry_state.read_text() == '3 1\n'
record(250001, 100000)
registry_state.write_bytes(b'\xffbroken')
assert warn()
record(250000)
assert not warn()
record(260000, 100000)
with ThreadPoolExecutor(20) as pool:
    assert sum(bool(x) for x in pool.map(warn, [post]*20)) == 1
assert registry_state.read_text() == f'{transcript.stat().st_size} 1\n'
assert registry_state.stat().st_mode & 0o777 == 0o600

state = root / 'state.md'
def check_steer(n, status):
    result = steer()
    snapshot = root / f'checkpoint{n}.md'
    assert str(snapshot) in result and hashlib.sha256(snapshot.read_bytes()).hexdigest() in result
    assert len(result) <= 2000 and '/cycle-plan' in result
    assert re.fullmatch(r'auto-compaction [0-9T:Z-]+ checkpoint '+str(n)+' '+status,
                        state.read_text().splitlines()[-1])
    assert ('STALE' in result) == (status == 'STALE')
    return result


assert not steer(dict(auto, trigger='manual'))
assert not steer(dict(auto, padding='x'*33000))
check_steer(1, 'CURRENT')
resume_root = Path(re.search(r'^Root: (.+)$', state.read_text(), re.M)[1])
for path in [root / 'commission.md', resume_root / 'wt']:
    saved = path.rename(path.with_suffix('.saved'))
    try:
        result = check_steer(1, 'CURRENT')
        assert 'resume will ask for a repair.' in result
        assert '"Next: check monitor1 then exit then gate"' in result
        assert '"Monitors: monitor1=@S/round1a1_exit:codex"' in result
        assert not (root / 'checkpoint2.md').exists()
    finally:
        saved.rename(path)
state.write_text(state.read_text().replace('Next: check monitor1 then exit then gate', 'Next: ' + 'x'*154)
                 .replace('Monitors: monitor1=', 'Monitors: monitor2='))
assert 'Next: ' + 'x'*154 in check_steer(2, 'CURRENT')
state.write_text(state.read_text().replace('Next: ', 'Missing: '))
check_steer(2, 'STALE')
checkpoint('claim')
checkpoint('resume-set', '--from-checkpoint', '2')
state.write_text(state.read_text().replace('Next: xxx', 'Next: yyy'))
check_steer(2, 'STALE')
state.write_text(state.read_text().replace('Next: ', 'Missing: '))
check_steer(2, 'STALE')
with (root / '.owner.lock').open() as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    before = state.read_bytes()
    assert 'ledger append skipped: lock busy' in steer()
    assert state.read_bytes() == before
    assert 'repair RESUME first' in steer()
checkpoint('resume-set', '--from-checkpoint', '1')
alias = registry / 'alias-session.path'
pointer = registry / (sid + '.path')
alias.write_bytes(pointer.read_bytes())


def unchanged_on_failure(call):
    paths = [state, *registry.iterdir()]
    before = {p: p.read_bytes() for p in paths}
    names = set(root.iterdir()), set(registry.iterdir())
    result = call()
    assert names == (set(root.iterdir()), set(registry.iterdir()))
    assert before == {p: p.read_bytes() for p in paths}
    return result


def expect_newer(result):
    assert '"Next: check monitor1 then exit then gate"' in result
    assert '"Monitors: monitor1=@S/round1a1_exit:codex"' in result
    snapshot = root / 'checkpoint2.md'
    assert str(snapshot) in result and hashlib.sha256(snapshot.read_bytes()).hexdigest() in result
    assert 'state.md is newer' in result and 'checkpoint first' in result
    assert 'repair' not in result


with (root / '.owner.lock').open() as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    result = unchanged_on_failure(steer)
    assert 'ledger append skipped: lock busy' in result
    expect_newer(result)
names = set(root.iterdir()), set(registry.iterdir())
root_mode, state_mode = root.stat().st_mode, state.stat().st_mode
root.chmod(0o555)
try:
    result = steer()
    expect_newer(result)
    assert 'No checkpoint was registered.' in result and 'ledger line not written' not in result
    assert re.fullmatch(r'auto-compaction [0-9T:Z-]+ checkpoint 2 STALE', state.read_text().splitlines()[-1])
    state.chmod(0o444)
    result = steer()
    expect_newer(result)
    assert 'No checkpoint was registered.' in result and 'ledger line not written' in result
    assert names == (set(root.iterdir()), set(registry.iterdir()))
finally:
    root.chmod(root_mode)
    state.chmod(state_mode)
state.chmod(0o444)
try:
    before = state.read_bytes()
    result = steer()
    assert state.read_bytes() == before
    assert str(root / 'checkpoint3.md') in result and 'ledger line not written' in result
    assert '"Next: check monitor1 then exit then gate"' in result and 'repair' not in result
    assert 'is newer' not in result and 'No checkpoint was registered.' not in result
finally:
    state.chmod(state_mode)
check_steer(3, 'CURRENT')
assert pointer.read_text().strip() == str(root / 'checkpoint3.md')
assert alias.read_bytes() == pointer.read_bytes()
injected = hook('sessionstart_reinject', dict(auto, hook_event_name='SessionStart', source='compact'))
assert ', CURRENT)' in injected
checkpoint('release')
assert steer().strip() == 'set owned by another session — stop; do not resume this cycle'
os.environ['CLAUDE_CODE_SESSION_ID'] = 'next-session'
checkpoint('claim')
def contents():
    return {p: p.read_bytes() for d in [root, registry] for p in d.rglob('*') if p.is_file()}
Path(post['transcript_path']).unlink()
registry_state.write_text('0 0\n')
before = contents()
assert steer().strip() == 'set owned by another session — stop; do not resume this cycle'
assert not warn() and before == contents()
checkpoint('clear')
assert not registry_state.exists()
