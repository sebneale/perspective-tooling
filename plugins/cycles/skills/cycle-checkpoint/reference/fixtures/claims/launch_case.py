"""Run a blocking stub through the public launcher across a checkpoint takeover."""
import fcntl
import hashlib
import json
import re
from pathlib import Path
import subprocess
import time


def claim_fixture(folder, env):
    env.update(CLAUDE_CODE_SESSION_ID='fixture-owner', CYCLE_CLAIM_LOCK_WAIT='2')
    state = folder/'state.md'
    if not state.exists() or '## LEDGER' not in state.read_text():
        with state.open('a') as stream:
            stream.write('\n## RESUME\n## LEDGER\n')
    checkpoint = Path(__file__).resolve().parents[2] / 'checkpoint.sh'
    subprocess.run([checkpoint, 'claim', folder], env=env, check=True, capture_output=True)


def takeover(folder, env, launch, wait, status, ready, release, verdict, expected, calls):
    checkpoint = Path(__file__).resolve().parents[2] / 'checkpoint.sh'
    owner = dict(env, CYCLE_CLAIM_LOCK_WAIT='2', CLAUDE_CODE_SESSION_ID='launcher')
    pickup = dict(env, CYCLE_CLAIM_LOCK_WAIT='2', CLAUDE_CODE_SESSION_ID='pickup')
    def invoke(args, session, code):
        result = subprocess.run(args, env=session, capture_output=True, text=True, timeout=12)
        assert result.returncode == code and not result.stderr, (args, result)
        return result.stdout.strip()

    next_file = folder/'NEXT.md'
    next_file.write_text('fixture offer\n')
    digest = hashlib.sha256(next_file.read_bytes()).hexdigest()
    (folder/'state.md').write_text(f'## RESUME\n## LEDGER\nNEXT {digest} own\n')
    claim = [checkpoint, 'claim', folder]
    invoke(claim, owner, 0)
    initial_calls = calls()
    with (folder/'.owner.lock').open() as held:
        fcntl.flock(held,fcntl.LOCK_EX)
        assert invoke(launch,dict(owner,CYCLE_CLAIM_LOCK_WAIT='0'),5) == 'CLAIM busy lock=0'
    assert invoke(launch,pickup,4).startswith('CLAIM refused ')
    assert calls() == initial_calls
    with subprocess.Popen(launch, env=owner, stdout=subprocess.PIPE, text=True) as wrapper:
        try:
            deadline = time.monotonic() + 10
            while not ready.exists():
                assert wrapper.poll() is None and time.monotonic() < deadline
                time.sleep(.02)
            launch_record = json.loads(verdict.with_name(verdict.name.replace('verdict','launch')).read_bytes())
            assert launch_record['pid'] == wrapper.pid and launch_record['generation'] == 1
            counter = dict(pickup,CYCLE_PYTHON=env.get('RESEARCH_FIXTURE_PYTHON',env['CYCLE_PYTHON']))
            identifier = str(launch[3])
            if launch[1] == 'run':
                identifier = 'research/' + identifier
            probe = Path(launch[0]).with_name('explicit_run.sh')
            assert ' peek/live ' in invoke([probe,'peek',folder,identifier],counter,0)
            denied = invoke([*claim,'--takeover','--reason','fixture'], counter, 4)
            assert ' runs=1 ' in denied, denied
            invoke([*claim,'--next',next_file], pickup, 0)
        finally:
            release.touch()
        output = wrapper.communicate(timeout=10)[0].splitlines()
        prefix = 'RESEARCH' if launch[1] == 'run' else 'RUN'
        assert wrapper.returncode == 4 and len(output) == 2, output
        assert re.fullmatch(rf'{prefix} {launch[3]} started run=[0-9a-f]{{12}} pid=[1-9][0-9]*', output[0]), output
        assert output[1].startswith('CLAIM refused '), output
    request = json.loads(verdict.with_name(verdict.name.replace('verdict','request')).read_bytes())
    assert all(Path(request['paths'][key]).is_file() for key in ('receipt','exit_file','log'))
    assert verdict.with_name(verdict.name.replace('verdict','procexit')).is_file()
    assert not verdict.exists()
    final = invoke(wait, pickup, 0)
    assert final.startswith(expected) and verdict.is_file(), final
    assert invoke(wait, pickup, 0) == invoke(status, pickup, 0) == final
    if launch[1] == 'run':
        assert invoke(launch, pickup, 99) == f'RESEARCH {launch[3]} refused/wrapper why=path'
    else:
        assert invoke(launch, pickup, 0) == final
        assert 'check/ok' in invoke([launch[0], 'check', folder, 'newcheck'], pickup, 0)
    def snapshot():
        return {p:p.read_bytes() for p in folder.rglob('*') if p.is_file()}
    before = snapshot()
    assert invoke(status, owner, 4).startswith('CLAIM refused ') and snapshot() == before
    assert sum(c['argv'][:2] == ['run','--tool'] for c in calls()) == 1
    assert not list(verdict.parent.glob('tmp*'))


def blocked_takeover(folder, env, command, control):
    checkpoint = Path(__file__).resolve().parents[2] / 'checkpoint.sh'
    offer = folder/'NEXT.md'
    offer.write_text('fixture offer\n')
    with (folder/'state.md').open('a') as state:
        state.write(f'NEXT {hashlib.sha256(offer.read_bytes()).hexdigest()} own\n')

    def published():
        return {p:p.read_bytes() for p in folder.rglob('*')
                if p.is_file() and folder/'.stage' not in p.parents}

    with subprocess.Popen(command, env=dict(env, STUB_BLOCK=str(control)), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as wrapper:
        try:
            deadline = time.monotonic() + 10
            while not control.exists():
                assert wrapper.poll() is None and time.monotonic() < deadline, command
                time.sleep(.02)
            subprocess.run([checkpoint, 'claim', folder, '--next', offer], check=True,
                           env=dict(env, CLAUDE_CODE_SESSION_ID='pickup'), capture_output=True, timeout=5)
            before = published()
        finally:
            control.with_suffix('.release').touch()
        stdout, stderr = wrapper.communicate(timeout=10)
        assert wrapper.returncode == 4 and re.fullmatch(r'CLAIM refused [^\n]+\n', stdout), stdout
        assert not stderr and published() == before and not any((folder/'.stage').iterdir())
