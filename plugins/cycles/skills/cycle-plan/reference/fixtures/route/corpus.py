"""Exercise the wrapper's public entry points in separate disposable sets."""
from copy import deepcopy
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
sys.dont_write_bytecode = True
from unittest.mock import patch
from profile_row import bindings as profile_bindings


HERE, TEMP = map(Path, sys.argv[1:])
sys.path.insert(0, str(HERE))
from local_lane import ReadSurface, Refusal
from tier_route import ROWS as wrapper_rows
from summary_cases import launch, sample, run as summary_cases
from review_cases import run as review_cases

sys.path.insert(0, str(HERE.parents[1]/'cycle-checkpoint/reference/fixtures/claims'))
from launch_case import blocked_takeover, claim_fixture
FIX = HERE / 'fixtures/route'
REAL = FIX / 'real'
TABLE = json.loads((FIX / 'cases.json').read_bytes())
HUB = TEMP / 'hub'
SCRATCH = TEMP / 'scratch'
HUB.mkdir()
SCRATCH.mkdir()
LEDGER_SET = TEMP / 'ledger-set'
LEDGER_SET.mkdir()
LEDGER = LEDGER_SET / 'state.md'
LEDGER.touch()
CHECKPOINT = HERE / '../../cycle-checkpoint/reference/checkpoint.sh'
ROWS = """extract source-reader evidence synth plan-helper plan-worker plan-excluded
docs-restricted docs-eligible docs-excluded impl-worker impl-primary plan-drafter
plan-review review-fable review-opus review-sonnet pr-review plan-review-d""".split()
PIN = 'codex/gpt-6.2-sol/medium'
GOOD = {'stdout': '0.22.2\n'}
passed = []
ID = r'(?!(?:[A-Za-z0-9_-]*_(?:route|renv|rerr)_))[A-Za-z0-9][A-Za-z0-9_-]{0,39}'
TIMING = r' exit=(?:[0-9]+|-) ms=(?:[0-9]+|\?)'
HASH = r'(?:[0-9a-f]{12}|-)'
STATUS = r'status/(?:ok|unavailable)' + TIMING + r' ver=(?:[0-9]+\.[0-9]+\.[0-9]+(?:(?:a|b|rc)[0-9]+)?|-) pol=' + HASH
TRIPLE = r'(?=[^ ]{1,40} sha=)[^/\s]+/[^/\s]+/[^/\s]+'
ROW = '(?:' + '|'.join(ROWS) + r')/(?:agree|differ|none|drift|refused|error|timeout|nofamily)'
ROUTE = re.compile(rf'ROUTE {ID} (?:{STATUS}|{ROW}{TIMING} would=(?:long|-|{TRIPLE}) sha={HASH})\n')



class Case:
    def __init__(self, name, version=GOOD, *, parent=SCRATCH):
        self.name = name
        self.folder = parent / name
        self.folder.mkdir()
        self.state = self.folder / 'state.md'
        self.state.touch()
        (self.folder / 'repos.tsv').write_text(f'hub\t{HUB}\n')
        self.log = TEMP / (name + '.calls')
        self.reply = {'version': version, 'explain': deepcopy(TABLE['explain'])}
        self.env = dict(os.environ, CYCLE_ROUTER='shadow', CYCLE_PYTHON=os.environ['CYCLE_PYTHON'],
                        CYCLE_HUB_ROOT=str(HUB), CYCLE_SCRATCH_ROOT=str(SCRATCH),
                        CYCLE_ROUTER_PYTHON=str(FIX / 'stub_router.py'), CYCLE_ROUTER_CLASS='synthetic',
                        CYCLE_ROUTER_STATE=str(SCRATCH / 'router-state'), CYCLE_ROUTER_TIMEOUT='1',
                        CYCLE_ROUTER_POLICY='', ROUTE_STUB_LOG=str(self.log),
                        MODELROUTER_TIER_POLICY='stale', MODELROUTER_STATE_DIR='stale',
                        PBAWRAPPER_TIER_POLICY='stale', PBAWRAPPER_STATE_DIR='stale')

    def invoke(self, *argv):
        result = subprocess.run([HERE / 'tier_route.sh', *argv], text=True, capture_output=True,
                                env=dict(self.env, ROUTE_STUB_CASE=json.dumps(self.reply)))

        if result.returncode == 0 and argv[0] != 'rows':
            assert ROUTE.fullmatch(result.stdout) and len(result.stdout.encode()) < 160, result
            before = LEDGER.read_bytes()
            appended = subprocess.run(['bash', CHECKPOINT, 'ledger', LEDGER_SET,
                                       result.stdout.removesuffix('\n')], capture_output=True)
            assert appended.returncode == 0, (result.stdout, appended.stderr)
            assert LEDGER.read_bytes() == before + result.stdout.encode()
            assert 'Traceback' not in result.stderr, result
        return result

    def run(self, command, *args, rc=0):
        argv = [command]
        if command != 'rows':
            argv.append(self.folder)
        result = self.invoke(*argv, *args)
        assert result.returncode == rc, (self.name, result)
        return result.stdout

    def calls(self):
        if not self.log.exists():
            return []
        calls = list(map(json.loads, self.log.read_text().splitlines()))
        for call in calls:
            env = dict(call['env'])
            policy = env.pop('MODELROUTER_TIER_POLICY')
            if self.env['CYCLE_ROUTER_POLICY']:
                assert re.fullmatch(r'/proc/self/fd/[0-9]+', policy)
            else:
                assert policy is None
            assert env == {'MODELROUTER_STATE_DIR': self.env['CYCLE_ROUTER_STATE'],
                           'PBAWRAPPER_STATE_DIR': None, 'PBAWRAPPER_TIER_POLICY': None,
                           'CYCLE_ROUTER_POLICY': None}
            assert not any(arg in {'--probe', '--probe-run', '--wake', '--local', 'run', 'complete'}
                           or 'cooldown' in arg for arg in call['argv'])
        return calls

    def status(self, verdict, version):
        line = self.run('status', 'preflight')
        pattern = rf'ROUTE preflight status/{verdict} exit=(?:-|\d+) ms=\d+ ver={re.escape(version)} pol=(?:-|[0-9a-f]{{12}})\n'
        assert re.fullmatch(pattern, line), (self.name, line)

    def agree(self):
        line = self.run('explain', 'attempt1', '--row', 'extract', '--pin', PIN)
        data = (self.folder / 'attempt1_route_extract.json').read_bytes()
        digest = sha256(data).hexdigest()
        assert json.loads((self.folder / 'attempt1_renv_extract.json').read_bytes())['receipt_sha256'] == digest
        assert re.fullmatch(rf'ROUTE attempt1 extract/agree exit=0 ms=\d+ would={re.escape(PIN)} sha={digest[:12]}\n', line)

    def done(self):
        self.calls()
        passed.append(self.name)
        print('PASS', self.name)


def snapshot(folder):
    return {p.relative_to(folder): (p.lstat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
            for p in folder.rglob('*')}


def no_call_cases():
    spec = SCRATCH / 'spec-cycle'
    spec.mkdir()
    for command, args in (('status', ('preflight',)),
                          ('explain', ('attempt1', '--row', 'extract', '--pin', PIN))):
        c = Case('R-SPEC-' + command.upper(), parent=spec)
        before = snapshot(c.folder)
        result = c.invoke(command, c.folder, *args)
        assert result.returncode == 99 and result.stdout == result.stderr == '', result
        assert not c.calls() and snapshot(c.folder) == before
        c.done()

    for name in ('R-ROWS', 'R-OFF', 'R-NOSET', 'R-NOMAP', 'R-GATED-REFUSED'):
        c = Case(name)
        if name == 'R-NOSET':
            c.state.unlink()
        if name == 'R-NOMAP':
            (c.folder / 'repos.tsv').unlink()
        before = snapshot(c.folder)
        if name == 'R-ROWS':
            assert c.run('rows') == '\n'.join(ROWS) + ' (shadow-only)\n'
        elif name == 'R-OFF':
            c.env['CYCLE_ROUTER'] = ''
            assert not c.run('explain', 'attempt1', '--row', 'extract', '--pin', PIN, rc=99)
        elif name == 'R-GATED-REFUSED':
            assert not c.run('explain', 'attempt1', '--row', 'plan-review', '--pin', PIN, rc=2)
        else:
            assert not c.run('status', 'preflight', rc=2)
        assert not c.calls() and snapshot(c.folder) == before
        c.done()


def real_preflight(name, version):
    c = Case(name, {'stdout_file': str(REAL / f'version_{version}.txt')})
    capture = REAL / f'explain_{version}.json'
    c.reply['explain'] = {'stdout_file': str(capture)}
    result = c.invoke('status', c.folder, 'preflight')
    receipt = json.loads(capture.read_bytes())['receipt']
    policy = receipt['policy']
    assert result.returncode == 0 and re.fullmatch(
        rf'ROUTE preflight status/ok exit=0 ms=\d+ ver={re.escape(version)} pol={policy["sha256"][:12]}\n',
        result.stdout), (c.name, result.stdout, result.stderr)
    assert json.loads((c.folder / 'route_status.json').read_bytes()) == {
        'modelrouter_version': receipt['modelrouter_version'], 'policy': policy}
    c.done()
    return c


def real_unlisted(name, version):
    c = Case(name, {'stdout_file': str(REAL / f'version_{version}.txt')})
    c.reply['explain'] = {'stdout_file': str(REAL / f'explain_{version}.json')}
    result = c.invoke('status', c.folder, 'preflight')
    assert result.returncode == 0 and re.fullmatch(
        rf'ROUTE preflight status/unavailable exit=0 ms=\d+ ver={re.escape(version)} pol=-\n', result.stdout), result
    assert result.stderr.splitlines() == ['unvalidated version']
    assert not (c.folder / 'route_status.json').exists()
    assert [call['argv'] for call in c.calls()] == [['-P', '-m', 'modelrouter', '--version']]
    c.done()


def real_approvals_0230():
    approvals = json.loads((REAL / 'explain_0.23.0.json').read_bytes())['receipt']['approvals']
    digest = sha256((REAL / 'remote-approvals_throwaway_0.23.0.toml').read_bytes()).hexdigest()
    assert ((approvals['present'] is True and approvals['sha256'] == digest) or
            (approvals['present'] is False and approvals['sha256'] is None)), approvals
    summary_done('R-REAL-APPROVALS-0230')


def real_attempt(c):
    stdout = REAL / 'explain_receipt_0.22.2.json'
    receipt = REAL / 'capture_route_extract_0.22.2.json'
    c.reply['explain'] = {'stdout_file': str(stdout), 'receipt_file': str(receipt)}
    result = c.invoke('explain', c.folder, 'attempt', '--row', 'extract', '--pin', 'codex/gpt-6-luna/low')
    output = (c.folder / 'attempt_renv_extract.json').read_bytes()
    data = (c.folder / 'attempt_route_extract.json').read_bytes()
    assert output == stdout.read_bytes() and data == receipt.read_bytes()
    digest = sha256(data).hexdigest()
    assert digest == json.loads(output)['receipt_sha256']
    assert result.returncode == 0 and re.fullmatch(
        rf'ROUTE attempt extract/differ exit=0 ms=\d+ would=claude/claude-haiku-5-5/low sha={digest[:12]}\n',
        result.stdout), (result.stdout, result.stderr)
    assert len(c.calls()) == 3
    summary_done('R-REAL-RECEIPT')


def producer_attempt(c, row, pin, *, skips, selected, differs, verdict, would):
    stdout = REAL / (row.replace('-', '_') + '_0.22.2.json')
    receipt = REAL / f'capture_route_{row}_0.22.2.json'
    c.reply['explain'] = {'stdout_file': str(stdout), 'receipt_file': str(receipt)}
    expected = [word.format(S=c.folder, id='attempt') for word in TABLE['row_argv'][row]]
    expected[expected.index('--pinned-model') + 1] = pin.split('/')[1]
    before = len(c.calls())
    line = c.run('explain', 'attempt', '--row', row, '--pin', pin)
    assert [call['argv'] for call in c.calls()[before:]] == [expected], row
    output = (c.folder / f'attempt_renv_{row}.json').read_bytes()
    data = (c.folder / f'attempt_route_{row}.json').read_bytes()
    assert output == stdout.read_bytes() and data == receipt.read_bytes(), row
    digest = sha256(data).hexdigest()
    assert digest == json.loads(output)['receipt_sha256'], row
    assert re.fullmatch(rf'ROUTE attempt {row}/{verdict} exit=0 ms=\d+ '
                        rf'would={re.escape(would)} sha={digest[:12]}\n', line), line

    obj = json.loads(data)
    assert [(s['destination'], s['reason']) for s in obj['skips']] == skips, row
    assert obj['selected'] == selected, row
    assert obj['shadow'] == {
        'pinned': dict(zip(('runner', 'model', 'effort'), pin.split('/'), strict=True)),
        'would_select': selected, 'agrees': not differs, 'differs': differs,
    }, row
    for entry in (obj['selected'], obj['shadow']['would_select']):
        assert entry is None or entry['launch'] != 'cli', row


def real_refused(preflight):
    c = Case('R-REAL-REFUSED')
    (c.folder / 'route_status.json').write_bytes((preflight.folder / 'route_status.json').read_bytes())
    stdout = REAL / 'refusal_extract_0.22.2.json'
    code = int((REAL / 'refusal_extract_0.22.2.exit').read_text())
    assert code == 2, code
    c.reply['explain'] = {'stdout_file': str(stdout), 'exit': code}
    line = c.run('explain', 'attempt', '--row', 'extract', '--pin', PIN)
    assert re.fullmatch(r'ROUTE attempt extract/refused exit=2 ms=\d+ would=- sha=-\n', line), line
    output = (c.folder / 'attempt_renv_extract.json').read_bytes()
    assert output == stdout.read_bytes()
    version = json.loads(output)['schema_version']
    assert type(version) is int and version == 1, version
    assert not (c.folder / 'attempt_route_extract.json').exists()
    c.done()


def versions():
    for name, version, verdict, expected in TABLE['version_cases']:
        c = Case(name, version)
        if verdict == 'ok':
            c.reply['explain']['receipt']['modelrouter_version'] = expected
        c.status(verdict, expected)
        calls = c.calls()
        assert calls[0]['argv'] == ['-P', '-m', 'modelrouter', '--version']
        assert len(calls) == (2 if verdict == 'ok' else 1)
        if verdict == 'ok':
            assert calls[1]['argv'][3:] == ['tier', 'explain', '--tier', 'extract-cheap',
                                            '--data-class', 'synthetic']
            policy = c.reply['explain']['receipt']['policy']['sha256'][:12]
            line = c.run('status', 'resume')
            assert re.fullmatch(rf'ROUTE resume status/ok exit=0 ms=\d+ ver={re.escape(expected)} pol={policy}\n', line)
            assert c.calls() == calls
            c.agree()
        assert (c.folder / 'preflight_rerr_status.log').read_text() == version.get('stderr', '')
        c.done()


def policy_case():
    c = Case('R-COPY')
    source = HUB / 'policy.toml'
    source.write_bytes(b'# synthetic policy\n')
    digest = sha256(source.read_bytes()).hexdigest()
    c.env['CYCLE_ROUTER_POLICY'] = str(source)
    c.state.write_text(f'route policy source: permitted {source}\n')
    c.reply['explain']['receipt']['policy']['source'] = 'override'
    c.status('ok', '0.22.2')
    saved = json.loads((c.folder / 'route_status.json').read_bytes())
    assert saved['copy_sha256'] == digest
    copy = c.folder / 'route_policy/tiers.toml'
    assert copy.read_bytes() == source.read_bytes()
    assert all(p.stat().st_mode & 0o222 == 0 for p in (copy, copy.parent))
    source.unlink()
    before = snapshot(c.folder)
    c.status('ok', '0.22.2')
    assert snapshot(c.folder) == before and len(c.calls()) == 2
    c.agree()
    assert len(c.calls()) == 3
    for call in c.calls():
        assert re.fullmatch(r'/proc/self/fd/\d+', call['env']['MODELROUTER_TIER_POLICY'])
        assert call['policy_sha256'] == digest
    copy.chmod(0o600)
    copy.write_bytes(b'# changed\n')
    before = snapshot(c.folder)
    c.status('unavailable', '0.22.2')
    line = c.run('explain', 'attempt2', '--row', 'extract', '--pin', PIN)
    assert 'extract/error exit=-' in line and len(c.calls()) == 3 and snapshot(c.folder) == before
    c.done()


def saved_0220():
    c = Case('R-SAVED-0220')
    receipt = c.reply['explain']['receipt']
    receipt['modelrouter_version'] = '0.22.0'
    saved = {key: receipt[key] for key in ('modelrouter_version', 'policy')}
    (c.folder / 'route_status.json').write_text(json.dumps(saved))

    result = c.invoke('status', c.folder, 'preflight')
    assert result.returncode == 0 and result.stderr == 'unlisted version\n', result
    assert re.fullmatch(r'ROUTE preflight status/unavailable exit=- ms=\d+ ver=0\.22\.0 pol=-\n',
                        result.stdout), result.stdout
    assert not c.calls()
    line = c.run('explain', 'attempt', '--row', 'extract', '--pin', PIN)
    digest = sha256((c.folder / 'attempt_route_extract.json').read_bytes()).hexdigest()[:12]
    assert re.fullmatch(rf'ROUTE attempt extract/drift exit=0 ms=\d+ would=- sha={digest}\n', line), line
    print(result.stdout + line, end='')
    c.done()


def validated_override():
    c = Case('R-VALIDATED-OVERRIDE', {'stdout': '0.22.0'})
    before = snapshot(c.folder)
    for flag in ('--validated', '--val'):
        for prefix in ((flag, '0.22.0', 'status'), ('status', flag, '0.22.0')):
            result = c.invoke(*prefix, c.folder, 'preflight')
            assert result.returncode == 2 and not result.stdout
            assert not c.calls() and snapshot(c.folder) == before
    c.status('unavailable', '0.22.0')
    assert len(c.calls()) == 1
    c.done()


def signal_case():
    c = Case('R-SIGNAL', {'sigkill': True})
    line = c.run('status', 'killed')
    assert re.fullmatch(r'ROUTE killed status/unavailable exit=99 ms=\d+ ver=- pol=-\n', line)
    assert len(c.calls()) == 1
    assert not Path(f"/proc/{c.calls()[0]['pid']}").exists()
    c.reply['version'] = GOOD
    c.status('ok', '0.22.2')
    c.reply['explain']['sigkill'] = True
    line = c.run('explain', 'attempt', '--row', 'extract', '--pin', PIN)
    assert re.fullmatch(r'ROUTE attempt extract/error exit=99 ms=\d+ would=- sha=-\n', line)
    assert len(c.calls()) == 4
    assert not Path(f"/proc/{c.calls()[-1]['pid']}").exists()
    c.done()


def binding_cases():
    mapped = TEMP / 'mapped'
    mapped.mkdir()
    nonexec = TEMP / 'nonexec'
    nonexec.touch(mode=0o600)
    for name, binding, values in (
        ('R-BIND-INTERP', 'PYTHON', (os.path.relpath(FIX / 'stub_router.py'), nonexec)),
        ('R-BIND-STATE', 'STATE', (SCRATCH / 'R-BIND-STATE' / 'state', mapped)),
        ('R-BIND-CLASS', 'CLASS', ('bad/class',)),
        ('R-BIND-TIMEOUT', 'TIMEOUT', ('0', '61')),
    ):
        c = Case(name)
        if binding == 'STATE':
            with (c.folder / 'repos.tsv').open('a') as stream:
                print(f'mapped\t{mapped}', file=stream)
            # Exercise the hub independently of the mapped repository roots.
            c.env['CYCLE_HUB_ROOT'] = str(TEMP / 'separate-hub')
            values += (Path(c.env['CYCLE_HUB_ROOT']) / 'state',
                       SCRATCH / 'implementation-cycle/wt/mapped/state',
                       SCRATCH / 'review-cycle/wt/mapped/state', SCRATCH)
        before = snapshot(c.folder)
        for value in values:
            c.env['CYCLE_ROUTER_' + binding] = str(value)
            result = c.invoke('status', c.folder, 'preflight')
            assert result.returncode == 0
            if binding == 'STATE':
                assert result.stderr.splitlines() == ['overlapping state']
            line = result.stdout
            assert re.fullmatch(r'ROUTE preflight status/unavailable exit=- ms=\d+ ver=- pol=-\n', line)
            assert not c.calls() and snapshot(c.folder) == before
        c.done()


def named_refusals():
    c = Case('R-REFUSE-NAMED')
    outside = str(TEMP / 'outside.toml')
    source = str(HUB / '..' / 'policy.toml')
    for policy, scratch, reason in (
        (source, SCRATCH, "invalid path component '..'"),
        (outside, SCRATCH, f'policy outside roots: {outside!r}'),
        (outside, HUB, f'outside root: {str(c.folder)!r}'),
    ):
        c.env.update(CYCLE_ROUTER_POLICY=policy, CYCLE_SCRATCH_ROOT=str(scratch))
        c.state.write_text(f'route policy source: permitted {policy}\n')
        before = snapshot(c.folder)
        result = c.invoke('status', c.folder, 'preflight')
        assert result.returncode == 0 and result.stderr.splitlines() == [reason]
        assert re.fullmatch(r'ROUTE preflight status/unavailable exit=- ms=\d+ ver=- pol=-\n', result.stdout)
        assert not c.calls() and snapshot(c.folder) == before
    c.done()


def ready(name):
    c = Case(name)
    c.status('ok', '0.22.2')
    return c


def request_case(c, row, *, effort=None, exclude=False, model=None, second_family=None, patch=None,
                 verdict='agree', would=None):
    # Only the set and ID placeholders depend on the temporary directory.
    expected = [word.format(S=c.folder, id='attempt') for word in TABLE['row_argv'][row]]
    if effort:
        if '--effort' in expected:
            expected[expected.index('--effort') + 1] = effort
        else:
            pos = expected.index('--sandbox') + 2
            expected[pos:pos] = ['--effort', effort]
        expected[expected.index('--pinned-effort') + 1] = effort
    if exclude:
        pos = expected.index('--pinned-runner')
        expected[pos:pos] = ['--exclude-runner', 'codex']
    if model is not None:
        expected[expected.index('--pinned-model') + 1] = model
    runner, model, pin_effort = (expected[expected.index('--pinned-' + key) + 1]
                                 for key in ('runner', 'model', 'effort'))
    pin = f'{runner}/{model}/{pin_effort}'
    selection = dict(index=0, destination=f'{runner}/{model}', model=model, effort=pin_effort,
                     launch='harness' if runner == 'claude' and '--harness' in expected else 'cli')
    receipt = c.reply['explain']['receipt']
    receipt.update(role=row, shadow={'agrees': True, 'would_select': selection})
    receipt.update(patch or {})
    args = ['--row', row, '--pin', pin]
    if '--author-family' in expected:
        args += ['--author-family', 'openai']
        if second_family:
            args += ['--author-family', second_family]
            pos = expected.index('--author-family') + 2
            expected[pos:pos] = ['--author-family', second_family]
    before = len(c.calls())
    line = c.run('explain', 'attempt', *args)
    assert [call['argv'] for call in c.calls()[before:]] == [expected], (row, expected)
    data = (c.folder / f'attempt_route_{row}.json').read_bytes()
    assert json.loads(data) == receipt
    digest = sha256(data).hexdigest()[:12]
    assert re.fullmatch(rf'ROUTE attempt {row}/{verdict} exit=0 ms=[0-9]+ '
                        rf'would={re.escape(would or pin)} sha={digest}\n', line), line
    return json.loads(data)


def requests(preflight):
    assert list(TABLE['row_argv']) == ROWS
    for row in ROWS:
        c = ready('R-ROW-' + row.upper())
        request_case(c, row)
        c.done()
    c = ready('R-METACHAR')
    marker = TEMP / 'executed'
    assert os.path.samefile(Path.cwd(), TEMP) and not marker.exists()
    model = "m$(touch${IFS}executed);*'`"
    request_case(c, 'plan-review', model=model)
    assert not marker.exists()
    c.done()
    for name, model in [('R-METACHAR-SUBST', 'm$(touch${IFS}executed)'),
                        ('R-METACHAR-SEMICOLON', 'm;touch${IFS}executed')]:
        c = ready(name)
        request_case(c, 'plan-review', model=model)
        assert not marker.exists()
        c.done()

    c = ready('R-DRAFTER-XHIGH')
    request_case(c, 'plan-drafter', effort='xhigh')
    c.done()
    c = ready('R-GATE-TWO-FAMILIES')
    request_case(c, 'plan-review', second_family='anthropic')
    c.done()
    c = ready('R-REVIEW-MAX')
    request_case(c, 'review-opus', effort='max', exclude=True)
    c.done()

    empty = {'shadow': {'agrees': False, 'would_select': None}}
    c = ready('R-EFFORT-XHIGH')
    request_case(c, 'impl-primary', effort='xhigh')
    request_case(c, 'review-fable', effort='xhigh', exclude=True, patch=empty,
                 verdict='none', would='-')
    c.done()
    c = ready('R-XHIGH-SONNET')
    request_case(c, 'plan-helper')
    request_case(c, 'plan-worker', effort='xhigh', exclude=True, patch=empty,
                 verdict='none', would='-')
    c.done()
    status = (preflight.folder / 'route_status.json').read_bytes()
    c = Case('R-HELPER-OFF')
    (c.folder / 'route_status.json').write_bytes(status)
    producer_attempt(c, 'plan-excluded', 'claude/claude-sonnet-5-5/high',
                     skips=[('codex/gpt-6.2-sol', 'availability: runner excluded'),
                            ('localai/gemma', 'constraint: shape')],
                     selected=dict(index=1, destination='claude/claude-sonnet-5-5',
                                   model='claude-sonnet-5-5', effort='high', launch='harness'),
                     differs=[], verdict='agree', would='claude/claude-sonnet-5-5/high')
    c.done()
    c = Case('R-PRODUCER')
    (c.folder / 'route_status.json').write_bytes(status)
    producer_attempt(c, 'plan-helper', 'codex/gpt-6.2-sol/high',
                     skips=[('codex/gpt-6.2-sol', 'availability: not installed'),
                            ('claude/claude-sonnet-5-5', 'availability: runner excluded'),
                            ('localai/gemma', 'constraint: shape')],
                     selected=None, differs=['runner', 'model', 'effort'], verdict='none', would='-')
    producer_attempt(c, 'plan-drafter', 'claude/claude-fable-5-2/high',
                     skips=[('claude/claude-fable-5-2', 'cooldown: active'),
                            ('codex/gpt-6.2-astra', 'availability: runner excluded')],
                     selected=dict(index=2, destination='claude/claude-opus-5-5',
                                   model='claude-opus-5-5', effort='high', launch='harness'),
                     differs=['model'], verdict='differ', would='claude/claude-opus-5-5/high')
    c.done()

    c = ready('R-EXPLAIN-T6')
    request_case(c, 'source-reader', would='claude/claude-haiku-5-5/low')
    c.done()

    c = ready('R-EXPLAIN-NODEST')
    choice = c.reply['explain']['receipt']['shadow']['would_select']
    del choice['destination']
    for attempt in ('missing', 'malformed'):
        if attempt == 'malformed':
            choice['destination'] = 'codex'
        line = c.run('explain', attempt, '--row', 'extract', '--pin', PIN)
        assert re.fullmatch(rf'ROUTE {attempt} extract/error exit=0 ms=\d+ would=- sha=[0-9a-f]{{12}}\n', line)
    c.done()

    c = ready('R-LONG')
    long_model = 'fixture-' + 'a' * 40
    selection = dict(index=0, destination='codex/' + long_model, model=long_model, effort='low', launch='cli')
    request_case(c, 'extract', patch={'shadow': {'agrees': False, 'would_select': selection}},
                 verdict='differ', would='long')
    c.done()


def faults():
    c = Case('R-ENVELOPE-STATUS-LEGACY')
    body = c.reply['explain']['envelope']
    body['schema'] = body.pop('schema_version')
    result = c.invoke('status', c.folder, 'preflight')
    assert result.returncode == 0 and re.fullmatch(
        r'ROUTE preflight status/unavailable exit=0 ms=\d+ ver=0\.22\.2 pol=-\n',
        result.stdout), (c.name, result.stdout, result.stderr)
    assert result.stderr.splitlines() == ['invalid envelope'], (c.name, result.stderr)
    assert not os.path.lexists(c.folder / 'route_status.json')
    c.done()

    for name, body in [('LEGACY', {'schema': 1}), ('STRING', {'schema_version': '1'}),
                       ('BOOL', {'schema_version': True}), ('TWO', {'schema_version': 2}),
                       ('MISSING', {})]:
        c = ready('R-ENVELOPE-' + name)
        c.reply['explain'] = {'stdout': json.dumps(body)}
        result = c.invoke('explain', c.folder, 'attempt', '--row', 'extract', '--pin', PIN)
        assert result.returncode == 0 and ' extract/error exit=0 ' in result.stdout
        assert result.stderr.splitlines() == ['invalid envelope'], (c.name, result.stderr)
        c.done()

    for name, record in [('R-STATUS-ARRAY', []), ('R-STATUS-NULL', None)]:
        c = Case(name)
        (c.folder / 'route_status.json').write_text(json.dumps(record))
        line = c.run('status', 'preflight')
        assert re.fullmatch(r'ROUTE preflight status/unavailable exit=- ms=\d+ ver=- pol=-\n', line)
        result = c.invoke('explain', c.folder, 'attempt', '--row', 'extract', '--pin', PIN)
        assert result.returncode == 0
        assert result.stderr.splitlines() == ['invalid status record']
        assert re.fullmatch(r'ROUTE attempt extract/error exit=- ms=\d+ would=- sha=-\n', result.stdout)
        assert not c.calls()
        c.done()

    for name, field in [('R-DEEP-ENVELOPE', 'deep_envelope'), ('R-DEEP-RECEIPT', 'deep_receipt')]:
        c = ready(name)
        c.reply['explain'][field] = True
        line = c.run('explain', 'attempt', '--row', 'extract', '--pin', PIN)
        assert re.fullmatch(r'ROUTE attempt extract/error exit=0 ms=\d+ would=- sha=-\n', line)
        assert len(c.calls()) == 3
        c.done()

    for name, replay, verdict, code in (
        ('R-REFUSED', {'exit': 2}, 'refused', '2'),
        ('R-NONJSON', {'stdout': 'unreadable\n'}, 'error', '0'),
        ('R-MISSING-RECEIPT', {'missing_receipt': True}, 'error', '0'),
        ('R-HASH', {'receipt_sha256': '0' * 64}, 'error', '0'),
        ('R-POLICY-DRIFT', {}, 'drift', '0'),
        ('R-TIMEOUT', {'delay': 3}, 'timeout', '-'),
        ('R-STDERR', {'stderr': '0123456789', 'stderr_repeat': 7000}, 'agree', '0'),
    ):
        c = ready(name)
        reply = c.reply['explain']
        reply.update(replay)
        if name == 'R-TIMEOUT':
            reply['descendant'] = str(c.folder / 'descendant.pid')
        if verdict == 'drift':
            reply['receipt']['policy']['source'] = 'override'
        line = c.run('explain', 'attempt', '--row', 'extract', '--pin', PIN)
        assert line.startswith(f'ROUTE attempt extract/{verdict} exit={code} ')
        assert len(c.calls()) == 3
        output = (c.folder / 'attempt_renv_extract.json').read_bytes()
        path = c.folder / 'attempt_route_extract.json'
        if name == 'R-NONJSON':
            assert output == b'unreadable\n'
        elif name == 'R-TIMEOUT':
            assert output == b'' and not Path(f"/proc/{c.calls()[-1]['pid']}").exists()
            stat = Path('/proc', (c.folder / 'descendant.pid').read_text(), 'stat')
            deadline = time.monotonic() + 5
            while stat.exists() and stat.read_text().rpartition(')')[2].split()[0] != 'Z':
                assert time.monotonic() < deadline, 'a process of the router outlived the timeout'
                time.sleep(.02)
        else:
            body = json.loads(output)
            assert body['receipt'] == reply['receipt']
            if name == 'R-MISSING-RECEIPT':
                assert not path.exists()
            if name == 'R-HASH':
                assert sha256(path.read_bytes()).hexdigest() != body['receipt_sha256']
        log = (c.folder / 'attempt_rerr_extract.log').read_bytes()
        if name == 'R-STDERR':
            marker = b'\n[truncated]\n'
            assert log == (b'0123456789' * 7000)[:65536-len(marker)] + marker
        else:
            assert not log
        c.done()

    for name, number in (('R-SIGTERM', signal.SIGTERM), ('R-SIGHUP', signal.SIGHUP), ('R-SIGINT', signal.SIGINT)):
        c = ready(name)
        pid = c.folder / 'descendant.pid'
        c.reply['explain'].update(delay=30, descendant=str(pid))
        with subprocess.Popen([HERE / 'tier_route.sh', 'explain', c.folder, 'attempt', '--row', 'extract', '--pin', PIN],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                              env=dict(c.env, CYCLE_ROUTER_TIMEOUT='30', ROUTE_STUB_CASE=json.dumps(c.reply))) as child:
            deadline = time.monotonic() + 10
            while not (pid.exists() and pid.read_text()):
                assert time.monotonic() < deadline and child.poll() is None
                time.sleep(.02)
            os.killpg(child.pid, number)
            child.communicate(timeout=10)
        assert child.returncode == (-number if number == signal.SIGINT else 128 + number)
        stat = Path('/proc', pid.read_text(), 'stat')
        deadline = time.monotonic() + 5
        while stat.exists() and stat.read_text().rpartition(')')[2].split()[0] != 'Z':
            assert time.monotonic() < deadline, 'a process of the router outlived the signal'
            time.sleep(.02)
        c.done()

    # A signal before the wrapper holds the child, a second one during the stop, and one after a timeout.
    start = ("init = subprocess.Popen.__init__\ndef started(self, *a, **k):\n    init(self, *a, **k)\n"
             "    if k.get('process_group') == 0:\n        open('child.pid', 'w').write(str(self.pid))\n"
             "        {}\nsubprocess.Popen.__init__ = started\n")
    twice = ("kill = os.killpg\ndef killpg(*a):\n    os.kill(os.getpid(), signal.SIGHUP)\n    kill(*a)\n"
             "os.killpg = killpg\n")
    early = start.format('os.kill(os.getpid(), signal.SIGTERM)')
    for name, hook, seconds, code in (('R-SIGNAL-EARLY', early, '30', 143), ('R-SIGNAL-TWICE', early + twice, '30', 143),
                                      ('R-SIGNAL-TIMEOUT', start.format('pass') + twice, '1', 129)):
        c = ready(name)
        c.reply['explain'].update(delay=20)
        program = ('import os, runpy, signal, subprocess, sys\n' + hook + 'sys.argv = sys.argv[1:]\n'
                   "sys.path.insert(0, os.path.dirname(sys.argv[0]))\nrunpy.run_path(sys.argv[0], run_name='__main__')\n")
        begun = time.monotonic()
        result = subprocess.run([sys.executable, '-B', '-c', program, HERE / 'tier_route.py', '0.26.0', '0.22.1 0.22.2',
                                 'explain', c.folder, 'attempt', '--row', 'extract', '--pin', PIN],
                                capture_output=True, timeout=30, cwd=c.folder,
                                env=dict(c.env, CYCLE_ROUTER_TIMEOUT=seconds, ROUTE_STUB_CASE=json.dumps(c.reply)))
        assert time.monotonic() - begun < 10, (name, 'the router ended by itself')
        pid = c.folder / 'child.pid'
        assert result.returncode == code and not Path('/proc', pid.read_text()).exists(), (name, result)
        pid.unlink()
        c.done()

    for name in ('R-INTERP-MISSING', 'R-INTERP-NONEXEC', 'R-INTERP-RESUME'):
        c = ready(name)
        assert (c.folder / 'route_status.json').is_file()
        calls = c.calls()
        assert len(calls) == 2
        interpreter = c.folder / 'interpreter'
        if name == 'R-INTERP-NONEXEC':
            interpreter.touch(mode=0o600)
            assert interpreter.is_file() and interpreter.stat().st_mode & 0o111 == 0
        else:
            assert not interpreter.exists()
        c.env['CYCLE_ROUTER_PYTHON'] = str(interpreter)
        if name == 'R-INTERP-RESUME':
            before = snapshot(c.folder)
            line = c.run('status', 'resume')
            policy = c.reply['explain']['receipt']['policy']['sha256'][:12]
            assert line.startswith('ROUTE resume status/ok ') and line.endswith(f' ver=0.22.2 pol={policy}\n')
            assert c.calls() == calls and snapshot(c.folder) == before
        else:
            cold = Case(name + '-COLD')
            cold.env['CYCLE_ROUTER_PYTHON'] = str(interpreter)
            cold.status('unavailable', '-')
            assert not cold.calls()
            cold.done()
        result = c.invoke('explain', c.folder, 'attempt', '--row', 'extract', '--pin', PIN)
        assert result.returncode == 0 and result.stdout.startswith('ROUTE attempt extract/error exit=- ')
        assert 'invalid interpreter' in result.stderr and c.calls() == calls
        c.done()


def names():
    c = Case('R-NOFAMILY')
    before = snapshot(c.folder)
    for row in ('plan-review', 'review-fable', 'review-opus', 'review-sonnet', 'pr-review', 'plan-review-d'):
        line = c.run('explain', 'attempt', '--row', row, '--pin', PIN, '--no-family')
        assert line == f'ROUTE attempt {row}/nofamily exit=- ms=? would=- sha=-\n'
        assert not c.calls() and snapshot(c.folder) == before
    c.done()

    c = ready('R-NAMES')
    before = set(c.folder.iterdir())
    c.agree()
    targets = ['attempt1_route_extract.json', 'attempt1_renv_extract.json', 'attempt1_rerr_extract.log']
    assert {p.name for p in set(c.folder.iterdir()) - before} == set(targets)

    def refused(id_, row='extract', *args):
        before = snapshot(c.folder)
        calls = c.calls()
        assert not c.run('explain', id_, '--row', row, '--pin', PIN, *args, rc=2)
        assert c.calls() == calls and snapshot(c.folder) == before

    for id_ in ('a_route_b', 'a_renv_b', 'a_rerr_b', '_first', 'bad.id', 'x' * 41):
        refused(id_)
    refused('attempt', 'unknown')
    refused('attempt', 'plan-review', '--author-family', 'openai;*')
    for target in targets:
        existing = c.folder / target.replace('attempt1', 'collision')
        existing.touch()
        refused('collision')
        existing.unlink()
        missing = c.folder / 'missing-target'
        existing.symlink_to(missing)
        refused('collision')
        assert existing.is_symlink() and os.readlink(existing) == str(missing)
        assert not os.path.lexists(missing)
        existing.unlink()
    c.done()


def doc_table():
    c = Case('R-DOC-TABLE')
    doc = (HERE / 'tier-routing.md').read_bytes()
    anchor = b'`tier_route.sh rows` prints the row IDs in this order:\n\n```text\n'
    assert doc.count(anchor) == 1
    rows, table = doc.split(anchor)[1].split(b'```\n\n', 1)
    output = subprocess.check_output([HERE / 'tier_route.sh', 'rows'], env=c.env)
    assert rows == output
    header, rule, *body = table.split(b'\n\n', 1)[0].splitlines()
    assert header.startswith(b'| Row |') and rule.startswith(b'|---|')
    for line, (name, row) in zip(body, wrapper_rows.items(), strict=True):
        # Empty fields render as a dash. Offers abbreviate harness flags and
        # separate exclusions with a comma. Caller argv supplies runner/model.
        argv = TABLE['row_argv'][name]
        runner = argv[argv.index('--pinned-runner') + 1]
        model = argv[argv.index('--pinned-model') + 1]
        offer = (row.offer.replace('--harness --harness-only', 'HO')
                 .replace('--harness', 'H').replace('--exclude-runner', 'exclude')
                 .replace(' exclude ', ', exclude '))
        label = 'plan-review-d (shadow-only)' if name == 'plan-review-d' else name
        expected = [label, row.tier, row.sandbox, row.effort or '—', row.gate or '—',
                    offer or '—', f'{runner}/{model}/{row.default_pin_effort}']
        assert [cell.strip() for cell in line.decode().split('|')] == ['', *expected, ''], name
    c.done()


# R-PROFILE pins profile_row.py's reference reading of the hub-context.md
# grammar, not the supervisor's resolution.
def profiles():
    python = str(FIX / 'stub_router.py')
    policy = HUB / 'profile.toml'
    policy.touch()
    directory = HUB / 'profile-policies'
    directory.mkdir()
    (directory / policy.name).touch()
    link = HUB / 'profile-link'
    link.symlink_to(directory)
    dotdot = directory / '..' / policy.name
    symlink = link / policy.name
    required = f'shadow python={python} class=fixture'
    store = str(TEMP / 'profile-state')
    keys = ('CYCLE_ROUTER', 'CYCLE_ROUTER_PYTHON', 'CYCLE_ROUTER_CLASS',
            'CYCLE_ROUTER_STATE', 'CYCLE_ROUTER_POLICY', 'CYCLE_ROUTER_TIMEOUT')
    def parse(c, row, permitted=(str(policy), str(dotdot), str(symlink))):
        roots = (HUB, c.folder, SCRATCH / 'implementation-cycle/wt/hub', SCRATCH / 'review-cycle/wt/hub')
        return profile_bindings(row, HUB, SCRATCH, roots, permitted)

    c = Case('R-PROFILE-READ-SURFACE')
    read_policy = c.folder / 'read-policy.md'
    read_policy.write_text(f'| Path | Note |\n|---|---|\n| `{directory}/**` | Denied |\n')
    with patch.dict(os.environ, {'READ_POLICY': str(read_policy),
                                 'CYCLE_REPO_MAP': str(c.folder / 'repos.tsv'),
                                 'CYCLE_SCRATCH_ROOT': str(SCRATCH)}, clear=True):
        surface = ReadSurface(c.folder)
        denied = directory / policy.name
        permitted = set()
        for path in (denied, policy):
            try:
                permitted.add(str(surface.check(path)))
            except Refusal as exc:
                assert path == denied and str(exc) == 'denied path'
    env, error = parse(c, required + f' policy={denied}', permitted)
    assert error == f'policy={denied}' and env == dict.fromkeys(keys, '')
    env, error = parse(c, required + f' policy={policy}', permitted)
    assert error is None and env['CYCLE_ROUTER_POLICY'] == str(policy)
    c.done()

    defaults = ('shadow', python, 'fixture', str(SCRATCH / 'router-state'), '', '10')
    for name, suffix, state, source, timeout in (
        ('REQUIRED', '', defaults[3], '', '10'),
        ('STATE', f' state={store}', store, '', '10'),
        ('POLICY', f' policy={policy}', defaults[3], str(policy), '10'),
        ('TIMEOUT', ' timeout=60', defaults[3], '', '60'),
        ('ALL', f' timeout=1 policy={policy} state={store}', store, str(policy), '1'),
    ):
        c = Case('R-PROFILE-' + name)
        env, error = parse(c, required + suffix)
        assert error is None and env == dict(zip(keys, (*defaults[:3], state, source, timeout)))
        c.env.update(env)
        if source:
            c.state.write_text(f'route policy source: permitted {source}\n')
            c.reply['explain']['receipt']['policy']['source'] = 'override'
        c.status('ok', '0.22.2')
        assert len(c.calls()) == 2
        c.done()

    for name, row, token in (
        ('MISSING', None, None), ('OFF', 'off', None),
        ('MODE', 'other', 'other'), ('LATER', 'live', 'live'),
        ('KEY', required + ' other=1', 'other=1'),
        ('NO-PYTHON', 'shadow class=fixture', 'python='),
        ('NO-CLASS', f'shadow python={python}', 'class='),
        ('DUPLICATE', required + ' class=two', 'class=two'),
        ('BAD-PYTHON', f'shadow class=fixture python={policy}', f'python={policy}'),
        ('BAD-CLASS', f'shadow python={python} class=X', 'class=X'),
        ('BAD-STATE', required + f' state={HUB}', f'state={HUB}'),
        ('BAD-POLICY', required + f' policy={TEMP}/outside', f'policy={TEMP}/outside'),
        ('BAD-POLICY-DOTDOT', required + f' policy={dotdot}', f'policy={dotdot}'),
        ('BAD-POLICY-SYMLINK', required + f' policy={symlink}', f'policy={symlink}'),
        ('BAD-TIMEOUT', required + ' timeout=61', 'timeout=61'),
        ('TILDE', required + f' state={TEMP}/~store', f'state={TEMP}/~store'),
        ('RELATIVE', required + ' state=store', 'state=store'),
        ('WHITESPACE', required + f' state={store} with-space', 'with-space'),
    ):
        c = Case('R-PROFILE-' + name)
        env, error = parse(c, row)
        assert error == token and env == dict.fromkeys(keys, '')
        c.env.update(env)
        c.run('status', 'preflight', rc=99)
        c.run('explain', 'attempt', '--row', 'extract', '--pin', PIN, rc=99)
        assert not c.calls()
        c.done()


@contextmanager
def watched_fifo(c, root=TEMP):
    outside = root / (c.name + '-outside')
    outside.mkdir()
    fifo = outside / 'tiers.toml'
    os.mkfifo(fifo)
    log = outside / 'access.log'
    log.touch()
    writer = """import sys
from pathlib import Path
print('ready', flush=True)
with open(sys.argv[1], 'wb', buffering=0) as stream:
    Path(sys.argv[2]).write_text('opened\\n')
    stream.write(b'outside')
"""
    with subprocess.Popen([sys.executable, '-B', '-c', writer, fifo, log],
                          stdout=subprocess.PIPE) as watcher:
        try:
            assert watcher.stdout.readline() == b'ready\n'
            yield fifo
            try:
                watcher.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                pass
            assert log.read_bytes() == b'' and watcher.poll() is None
        finally:
            watcher.kill()


def permit(c, source):
    c.env['CYCLE_ROUTER_POLICY'] = str(source)
    c.state.write_text(f'route policy source: permitted {source}\n')
    c.reply['explain']['receipt']['policy']['source'] = 'override'


def policy_records():
    for record in ('denied', 'missing'):
        c = Case('R-POLICY-RECORD-' + record.upper())
        c.log.touch()
        with watched_fifo(c, HUB) as source:
            c.env['CYCLE_ROUTER_POLICY'] = str(source)
            if record == 'denied':
                c.state.write_text(f'route policy source: denied {source}\n')
            result = c.invoke('status', c.folder, 'preflight')
            assert result.returncode == 0 and ' status/unavailable ' in result.stdout
            assert 'missing policy permission' in result.stderr
            assert not os.path.lexists(c.folder / 'route_policy') and not c.calls()
        c.done()


def set_spellings():
    for name in ('STATUS', 'EXPLAIN', 'DOT'):
        c = Case('R-POLICY-SET-SLASH-' + name)
        source = HUB / (c.name + '.toml')
        source.write_text('# override\n')
        permit(c, source)
        spelling = str(c.folder) + ('/./' if name == 'DOT' else '/')
        result = c.invoke('status', spelling, 'preflight')
        assert result.returncode == 0
        copy = c.folder / 'route_policy'
        if name == 'DOT':
            assert ' status/unavailable ' in result.stdout and not os.path.lexists(copy)
        else:
            assert ' status/ok ' in result.stdout and (copy / 'tiers.toml').read_bytes() == source.read_bytes()
            if name == 'EXPLAIN':
                result = c.invoke('explain', spelling, 'attempt', '--row', 'extract', '--pin', PIN)
                assert result.returncode == 0 and ' extract/agree ' in result.stdout
        c.done()


def refused_component(c, component):
    result = c.invoke('status', c.folder, 'resume')
    assert result.returncode == 0 and ' status/unavailable exit=- ' in result.stdout
    assert repr(component) in result.stderr, result.stderr


def source_swaps():
    for suffix in ('SWAP-PRE', 'SWAP-PRE-DIRECTORY', 'DOTDOT', 'DOTDOT-DOT'):
        c = Case('X-POLICY-' + suffix)
        with watched_fifo(c) as fifo:
            directory = HUB / c.name
            source = directory / fifo.name
            if suffix.startswith('SWAP'):
                directory.mkdir()
                source.touch()
                permit(c, source)
                source.unlink()
                if suffix == 'SWAP-PRE':
                    source.symlink_to(fifo)
                    component = source.name
                else:
                    directory.rmdir()
                    directory.symlink_to(fifo.parent)
                    component = directory.name
            else:
                component = '..' if suffix == 'DOTDOT' else '.'
                relative = os.path.relpath(fifo, HUB)
                spelling = str(HUB) + '/' + ('' if component == '..' else './') + relative
                permit(c, spelling)
            before = snapshot(c.folder)
            refused_component(c, component)
            assert not os.path.lexists(c.folder / 'route_policy')
            assert not c.calls() and snapshot(c.folder) == before
        c.done()


def entry_stats(folder):
    # Never follow the replacements when checking for writes.
    paths = [folder, *folder.rglob('*')]
    return {p: (s.st_mode, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
            for p in paths for s in [p.lstat()]}


def copy_swaps():
    for link_dir in (False, True):
        c = Case('X-POLICY-COPYSWAP' + ('-DIRECTORY' if link_dir else ''))
        source = HUB / (c.name + '.toml')
        source.touch()
        permit(c, source)
        original_line = c.run('status', 'preflight')
        assert ' status/ok ' in original_line
        calls = c.calls()
        assert len(calls) == 2
        copy = c.folder / 'route_policy'
        original = copy.with_suffix('.original')
        mode = copy.stat().st_mode & 0o777
        copy.rename(original)
        with watched_fifo(c) as fifo:
            if link_dir:
                copy.symlink_to(fifo.parent)
            else:
                copy.mkdir()
                (copy / 'tiers.toml').symlink_to(fifo)
                copy.chmod(mode)
            before = entry_stats(c.folder)
            refused_component(c, copy.name if link_dir else 'tiers.toml')
            assert entry_stats(c.folder) == before and c.calls() == calls
            if link_dir:
                copy.unlink()
            else:
                copy.chmod(0o700)
                (copy / 'tiers.toml').unlink()
                copy.rmdir()
            original.rename(copy)
            before = entry_stats(c.folder)
            resumed = c.run('status', 'preflight')
            assert re.sub(r'ms=\d+', 'ms=?', resumed) == re.sub(r'ms=\d+', 'ms=?', original_line)
            assert entry_stats(c.folder) == before and c.calls() == calls
        c.done()


def router_swaps():
    for later in (False, True):
        c = Case('X-POLICY-ROUTERSWAP' + ('-EXPLAIN' if later else ''))
        source = HUB / (c.name + '.toml')
        data = b'# permitted policy\n'
        digest = sha256(data).hexdigest()
        source.write_bytes(data)
        permit(c, source)
        copy = c.folder / 'route_policy'
        with watched_fifo(c) as fifo:
            swap = [str(copy), str(fifo)]
            if not later:
                c.reply['explain']['swap_copy'] = swap
            c.status('ok', '0.22.2')
            assert json.loads((c.folder / 'route_status.json').read_bytes())['copy_sha256'] == digest
            if later:
                source.write_bytes(b'# overwritten source\n')
                c.reply['explain']['swap_copy'] = swap
                c.agree()
            calls = c.calls()
            assert len(calls) == (3 if later else 2)
            for call in calls[1:]:
                assert call['argv'][3:5] == ['tier', 'explain']
                assert re.fullmatch(r'/proc/self/fd/\d+', call['env']['MODELROUTER_TIER_POLICY'])
                assert call['policy_sha256'] == digest
            assert (copy / 'tiers.toml').readlink() == fifo
        c.done()


def fresh_review():
    c = Case('R-REVIEW-FRESHSET')
    review = SCRATCH / 'review-cycle' / c.name
    review.parent.mkdir(exist_ok=True)
    c.folder.rename(review)
    c.folder = review
    c.state = review / 'state.md'
    c.state.unlink()
    (review / 'repos.tsv').unlink()
    c.run('status', 'preflight', rc=2)
    assert not list(review.iterdir()) and not c.calls()
    c.state.write_text('route session worktree: none\n')
    (review / 'repos.tsv').write_text(f'hub\t{HUB}\n')
    before = c.state.read_bytes()
    line = c.run('status', 'preflight')
    assert ' status/ok exit=0 ' in line and (review / 'route_status.json').is_file()
    subprocess.run(['bash', CHECKPOINT, 'ledger', review, line.rstrip('\n')], check=True)
    assert c.state.read_bytes() == before + line.encode()
    c.done()


def summary_probe_ids():
    folder = sample(TEMP, 'S-CLICHECK-SUFFIXES')
    attempts = ('preflight1', 'clicheck1a', 'clicheck1b')
    for attempt in attempts:
        launch(folder, attempt, ledger=False)
    result = subprocess.run([HERE / 'tier_route.sh', 'summary', folder], check=True,
                            capture_output=True, text=True)
    for attempt in attempts:
        assert f'  - {attempt}/codex excluded' in result.stdout.splitlines()
    summary_done(folder.name)


def summary_done(name):
    passed.append(name)
    print('PASS', name)


preflight = real_preflight('R-REAL-PREFLIGHT', '0.22.2')
real_unlisted('R-REAL-UNLISTED-0230', '0.23.0')
real_approvals_0230()
real_attempt(preflight)
real_refused(preflight)
summary_cases(HERE, TEMP, summary_done)
summary_probe_ids()
review_cases(HERE, TEMP, summary_done)
doc_table()
profiles()
policy_records()
set_spellings()
source_swaps()
copy_swaps()
router_swaps()
fresh_review()

validated_override()
signal_case()
binding_cases()
named_refusals()
no_call_cases()
versions()
saved_0220()
c = Case('R-EXPLAIN-AGREE')
c.status('ok', '0.22.2')
c.agree()
c.done()
c = Case('R-RECEIPT-VERSION')
c.reply['explain']['receipt']['modelrouter_version'] = '0.22.1'
c.status('unavailable', '0.22.2')
c.done()
c = Case('R-EXPLAIN-VERSION')
c.status('ok', '0.22.2')
c.reply['explain']['receipt']['modelrouter_version'] = '0.22.1'
assert 'extract/drift exit=0' in c.run('explain', 'attempt', '--row', 'extract', '--pin', PIN)
c.done()
policy_case()
requests(preflight)
faults()
names()
c = ready('R-PLACEHOLDER')
request_case(c, 'extract', model='m{{x', would='long')
c.done()
c = Case('R-STATUS-LOG-COLLISION')
record = c.folder / 'route_status.json'
c.reply['explain']['collide_log'] = str(c.folder / 'preflight_rerr_status.log')
c.status('unavailable', '0.22.2')
assert not record.exists() and len(c.calls()) == 2
del c.reply['explain']['collide_log']
line = c.run('status', 'retry')
assert 'status/ok exit=0' in line and record.is_file()
assert [call['argv'] for call in c.calls()[2:]] == [call['argv'] for call in c.calls()[:2]]
c.done()
c = Case('R-MAP-BLANK-COMMENT')
with (c.folder / 'repos.tsv').open('a') as stream:
    stream.write('\n# comment\tignored\textra\n\t\n\t# note\n')
c.status('ok', '0.22.2')
c.done()
c = Case('R-MAP-MALFORMED')
with (c.folder / 'repos.tsv').open('a') as stream:
    stream.write('key\n')
result = c.invoke('status', c.folder, 'preflight')
assert result.returncode == 0
assert re.fullmatch(r'ROUTE preflight status/unavailable exit=- ms=\d+ ver=- pol=-\n', result.stdout)
assert result.stderr.splitlines() == ['not enough values to unpack (expected 2, got 1)']
assert not c.calls()
c.done()
c = Case('R-CLAIMED')
claim_fixture(c.folder, c.env)
c.status('ok', '0.22.2')
c.agree()
assert (c.folder/'attempt1_route_extract.json').stat().st_mode & 0o777 == 0o600
c.env['CYCLE_ROUTER_TIMEOUT'] = '20'
blocked_takeover(c.folder, dict(c.env, ROUTE_STUB_CASE=json.dumps(c.reply)),
                 [HERE/'tier_route.sh', 'explain', c.folder, 'blocked', '--row', 'extract', '--pin', PIN],
                 TEMP/'route-ready')
assert not any((c.folder/'.stage').iterdir())
argv = c.calls()[-1]['argv']
assert argv[argv.index('--artifact-root')+1] == str(c.folder)
assert Path(argv[argv.index('--receipt')+1]).parent.parent == c.folder/'.stage'
c.done()
print(f'Ledger checked {len(LEDGER.read_bytes().splitlines())} producer lines')
if os.getenv('CYCLE_CORPUS_TMP'):
    print(f'Route corpus directory: {TEMP}')
print(f'ROUTE GREEN {len(passed)} cases')
