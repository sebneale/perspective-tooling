"""Executable case assertions. Temporary input/capture trees are runner-owned."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import time
import subprocess
import sys
sys.dont_write_bytecode = True
from unittest.mock import patch

HERE, T = map(Path, sys.argv[1:])
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]/'cycle-checkpoint/reference/fixtures/claims'))
from launch_case import blocked_takeover, claim_fixture
FIX = HERE / 'fixtures/local'
SCHEMA = HERE / 'schemas/local-extract.schema.json'
TABLE = json.loads((FIX / 'cases.json').read_text())
CANARY = 'P-CANARY-9c1d'
FORMS = {
    'LOCAL': r'LOCAL [A-Za-z0-9][A-Za-z0-9_-]{0,39} (status|chat|summarise|embed|rank|project)/(gemma|embed|-) exit=\d{1,3} ms=(\d{1,9}|\?) sha=([0-9a-f]{12}|-)',
    'ANCHORS': r'ANCHORS [A-Za-z0-9][A-Za-z0-9_-]{0,39} ok=\d{1,6} bad=\d{1,6} answers=\d{1,6} verdict=(pass|discard|error)',
    'SCREEN': r'SCREEN [A-Za-z0-9][A-Za-z0-9_-]{0,39} (clear|blocked|failed) files=\d{1,6} hits=\d{1,6} unscreened=\d{1,6} calls=\d{1,4} ms=(\d{1,9}|\?)',
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


class Case:
    def __init__(self, name, suffix=''):
        self.name = name
        self.base = T / (name + suffix)
        self.base.mkdir()
        self.s = self.base / 'set'
        self.s.mkdir()
        self.root = self.base / 'root'
        self.root.mkdir()
        self.log = self.base / 'stub_argv.log'
        self.source = self.root / 'source.txt'
        shutil.copyfile(FIX / 'source.txt', self.source)
        self.response = self.base / 'response.json'
        shutil.copyfile(FIX / 'extract.json', self.response)
        self.policy = self.base / 'policy.txt'
        self.policy.write_text('hub pii source.txt\n')
        self.repo_map = self.s / 'repos.tsv'
        self.repo_map.write_text(f'hub\t{self.root}\n')
        self.env = dict(os.environ, CYCLE_REPO_MAP=str(self.repo_map), STUB_CASE=name, STUB_TABLE=str(FIX / 'cases.json'),
                        STUB_LOG=str(self.log), STUB_RESPONSE=str(self.response))
        self.read_policy = self.base / 'read-policy.md'
        self.read_policy.write_text('| Path | Rule |\n| --- | --- |\n| `denied/**` | denied |\n')
        self.env.update(READ_POLICY=str(self.read_policy), CYCLE_SCRATCH_ROOT=str(T))
        self.env.pop('CYCLE_LOCALAI_WAKE', None)
        if name.startswith('W-') and name != 'W-18':
            self.env['CYCLE_LOCALAI_WAKE'] = 'on'
        self.lines = []
        self.prep('x')

    def prep(self, ident):
        (self.s / f'{ident}_prompt.md').write_text('Extract only fixture facts.\n')
        (self.s / f'{ident}_files.txt').write_text(str(self.source) + '\n')
        shutil.copyfile(FIX / 'questions.json', self.s / f'{ident}_questions.json')

    def logs(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []

    def run(self, mode, *args, ident='x', want=0, stale_tmp=None):
        if mode == 'anchors' and 'ancestor' in self.root.parts:
            self.env['CYCLE_SCRATCH_ROOT'] = str(self.root)
        result = subprocess.run(['bash', str(HERE / 'local_lane.sh'), mode, str(self.s), ident, *map(str, args)], env=self.env, capture_output=True)
        assert result.returncode == want, (mode, result.returncode, want)
        assert result.stderr == b'', (mode, 'wrapper stderr')
        text = result.stdout.decode()
        assert text.count('\n') == 1 and text.endswith('\n')
        line = text.rstrip('\n')
        form = 'ANCHORS' if mode == 'anchors' else 'SCREEN' if mode == 'screen' else 'LOCAL'
        assert re.fullmatch(FORMS[form], line), line
        assert len(line.encode()) <= 160 and CANARY not in line
        if form == 'LOCAL':
            assert f'exit={want} ' in line
        self.lines.append(line)
        assert set(self.s.rglob('*.tmp')) == ({stale_tmp} if stale_tmp else set()), 'atomic temporary remains'
        return line

    def chat(self, ident='x', want=0, extra=()):
        return self.run('chat', '--schema', SCHEMA, '--file', self.source, *extra, ident=ident, want=want)

    def anchors(self, ident='x', want=0):
        return self.run('anchors', '--root', self.root, '--allow', self.s / f'{ident}_files.txt', ident=ident, want=want)

    def project(self, level='status', ident='x', want=0):
        return self.run('project', '--level', level, '--questions', self.s / f'{ident}_questions.json', ident=ident, want=want)

    def meta(self, ident='x'):
        return read(self.s / f'{ident}_local_meta.json')

    def containment(self, ident='x', ext='json'):
        assert self.meta(ident)['sensitive'] is True
        folder = self.s / 'sensitive'
        assert folder.stat().st_mode & 0o777 == 0o700
        assert (folder / f'{ident}_local_stdout.{ext}').exists()
        assert not (self.s / f'{ident}_local_stdout.{ext}').exists()
        for p in self.s.rglob('*'):
            if p.is_file() and folder not in p.parents:
                assert CANARY.encode() not in p.read_bytes(), p.name
        assert all(CANARY not in line for line in self.lines)


def wake_cases(c):
    status_argv = ['status', '--json', '--timeout', '10']

    def check(case, aliases=(), exits=None, rc=0, first=3, reason=None,
              reprobe=False, ident='preflight_local', eligible=True, overrides=None,
              driver=None, roles=None, meta_reason='status unavailable'):
        config = dict(TABLE[case.name], **(overrides or {}))
        table = case.base / 'wake-table.json'
        table.write_text(json.dumps({case.name: config}))
        case.env['STUB_TABLE'] = str(table)
        if roles:
            case.env['CYCLE_LOCALAI_ROLES'] = roles
        if driver:
            if driver == 'missing':
                cli = case.base / 'vanishing-localai'
                shutil.copyfile(FIX / 'stub_localai.py', cli)
                cli.chmod(0o755)
                case.env['CYCLE_LOCALAI'] = str(cli)
            spec = importlib.util.spec_from_file_location('wake_lane', HERE / 'local_lane.py')
            lane = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(lane)
            if driver == 'floor':
                lane.WAKE_BUDGET = 30
                assert 0 < lane.WAKE_BUDGET < lane.WAKE_MIN_TIMEOUT
            real_run = lane.subprocess.run
            def run(argv, **kwargs):
                if argv[1] == 'wake':
                    assert kwargs['stdin'] == subprocess.DEVNULL
                    assert kwargs['stderr'] == subprocess.DEVNULL
                    remaining = kwargs['timeout'] - lane.WAKE_GRACE
                    assert argv == [case.env['CYCLE_LOCALAI'], 'wake', '--service', 'gemma',
                                    '--quiet', '--timeout', str(max(1, int(remaining)))]
                    assert kwargs['stdout'].name == str(case.s / f'{ident}_wake.txt')
                    assert kwargs['stdout'].mode == 'ab'
                    if driver == 'missing':
                        cli.unlink()
                return real_run(argv, **kwargs)
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ, case.env, clear=True))
                stack.enter_context(patch.object(lane.subprocess, 'run', side_effect=run))
                if driver in {'kill', 'exhaust'}:
                    stack.enter_context(patch.object(lane, 'WAKE_BUDGET', 1.5))
                    stack.enter_context(patch.object(lane, 'WAKE_GRACE', 0 if driver == 'kill' else 3))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                assert lane.run(['--floor', '1.4.2', 'status', str(case.s), ident]) == rc
        else:
            case.run('status', ident=ident, want=rc)
        meta = read(case.s / f'{ident}_meta.json')
        assert meta['exit'] == rc
        calls = [r for r in case.logs() if r['argv'][0] == 'wake']
        expected = [['--version'], status_argv]
        for alias, row in zip(aliases, calls):
            timeout = row['argv'][-1]
            assert 1 <= int(timeout) <= 480
            expected.append(['wake', '--service', alias, '--quiet', '--timeout', timeout])
            assert not row['stdin_read']
            assert row['stdin_character_device'] or row['stdin_closed']
        assert len(calls) == len(aliases) - (driver == 'missing')
        if reprobe:
            expected.append(status_argv)
        assert [r['argv'] for r in case.logs()] == expected
        if eligible:
            assert meta['wake'] == {'attempted': bool(aliases), 'first_status': first,
                                    'calls': [dict(service=a, exit=e) for a, e in zip(aliases, exits or [0]*len(aliases))],
                                    'reason': reason}, meta
        else:
            assert 'wake' not in meta
        assert (case.s / f'{ident}_wake.txt').exists() == bool(aliases)
        before = case.s / f'{ident}_status_before_wake.json'
        assert before.exists() == (reprobe and first != 'timeout')
        if before.exists():
            first_rows = config.get('status_seq', [config])[0]
            down = first_rows.get('down', config.get('down', []))
            assert before.read_bytes() == (json.dumps([{'endpoint': a, 'model': 'fixture-'+a, 'healthy': a not in down}
                                                       for a in ['gemma', 'embed', 'whisper', 'qwen']]) + '\n').encode()
        if rc == 99:
            assert meta['reason'] == meta_reason
            assert all(not r['available'] for r in meta['roles'].values())
        else:
            rows = read(case.s / f'{ident}_status.json')
            health = {r['endpoint']: r['healthy'] is True for r in rows}
            assert all(r['available'] == health.get('embed' if role == 'rank' else 'gemma', False)
                       for role, r in meta['roles'].items())
        return meta, calls

    name = c.name
    both = ['gemma', 'embed']
    if name in {'W-01', 'W-04', 'W-10', 'W-13'}:
        if name == 'W-13':
            c.env.update(LOCALAI_URL_QWEN='synthetic', VLLM_X='synthetic', WAKE_FIXTURE_MARKER='fixture')
        meta, calls = check(c, both, reprobe=True, first='timeout' if name == 'W-04' else 3)
        assert all(r['available'] for r in meta['roles'].values())
        if name == 'W-10':
            assert int(calls[1]['argv'][-1]) < int(calls[0]['argv'][-1])
        if name == 'W-13':
            assert all(r['env'] == {'LOCALAI_KEY_FILE': '/dev/null', 'WAKE_FIXTURE_MARKER': 'fixture'} for r in calls)
    elif name in {'W-02', 'W-03', 'W-05'}:
        code = 3 if name == 'W-03' else 2
        check(c, ['gemma'], [code], rc=99 if name == 'W-05' else 3,
              first='timeout' if name == 'W-05' else 3, reason=f'wake exit {code}')
    elif name == 'W-06':
        check(c, rc=3, eligible=False)
        check(Case(name, 'timeout'), rc=99, eligible=False, overrides={'sleep':16})
    elif name == 'W-07':
        check(c, first=0)
        # No trigger on exit 0 even if a required row says unhealthy.
        check(Case(name, 'exit0'), first=0, overrides={'down':both, 'status_exit':0})
        # Missing required rows do not trigger, nor do duplicate roles duplicate calls.
        check(Case(name, 'missing'), rc=3, overrides={'status_rows':[], 'status_exit':3})
        check(Case(name, 'duplicates'), ['gemma'], reprobe=True,
              roles='extract,extract,summarise,screen', overrides={'status_seq':[{'down':['gemma']},{'down':[]}]})
        for suffix in ('wake.txt', 'status_before_wake.json'):
            stale = Case(name, suffix)
            target = stale.s / ('routine_' + suffix)
            target.write_text('keep')
            stale.run('status', ident='routine', want=99)
            assert target.read_text() == 'keep' and not stale.logs()
            assert read(stale.s / 'routine_local_error.json')['reason'] == 'capture already exists'
    elif name == 'W-08':
        check(c, rc=3)
    elif name == 'W-09':
        check(c, ['embed'], reprobe=True)
        check(Case(name, 'no-rank'), rc=3, roles='extract,summarise,screen')
    elif name == 'W-11':
        check(c, rc=3, ident='routine', eligible=False)
        numbered = Case(name, 'numbered')
        meta, _ = check(numbered, both, reprobe=True, ident='preflight_local2')
        assert read(numbered.s / 'preflight_local_meta.json')['wake'] == meta['wake']
        for ident in ('preflight_local1', 'preflight_local02', 'preflight_local2x'):
            check(Case(name, ident), rc=3, ident=ident, eligible=False)
    elif name == 'W-12':
        check(c, rc=99, first=1)
        check(Case(name, 'invalid'), rc=99, overrides={'raw':'{invalid', 'status_exit':3})
        check(Case(name, 'non-list'), rc=99, overrides={'status_rows':{}, 'status_exit':3})
    elif name == 'W-14':
        check(c, both, [0,2], rc=3, reprobe=True, reason='wake exit 2')
    elif name == 'W-15':
        check(c, ['gemma'], [None], rc=3, reason='wake killed at budget', driver='kill')
        check(Case(name, 'exhaust'), ['gemma'], rc=3, reprobe=True,
              reason='wake budget exhausted', driver='exhaust')
    elif name == 'W-16':
        check(c, both, rc=99, reprobe=True)
        assert (c.s / 'preflight_local_status.json').read_bytes() == b''
    elif name == 'W-17':
        check(c, ['gemma'], [None], rc=3, reason='wake failed to start', driver='missing')
    elif name == 'W-18':
        for i, value in enumerate((None, '', 'off', 'ON', '1')):
            disabled = c if i == 0 else Case(name, str(i))
            if value is not None:
                disabled.env['CYCLE_LOCALAI_WAKE'] = value
            before = set(disabled.s.iterdir())
            check(disabled, rc=3, eligible=False)
            assert set(disabled.s.iterdir()) - before == {
                disabled.s / ('preflight_local_' + suffix)
                for suffix in ('version.txt', 'status.json', 'meta.json', 'exit')}
        timed = Case(name, 'timeout')
        before = set(timed.s.iterdir())
        check(timed, rc=99, eligible=False, overrides={'sleep': 16})
        assert set(timed.s.iterdir()) - before == {
            timed.s / ('preflight_local_' + suffix)
            for suffix in ('version.txt', 'status.json', 'meta.json', 'exit')}
    elif name in {'W-19', 'W-20'}:
        c.env['SENSITIVE_POLICY'] = str(c.policy)
        refused = name == 'W-19'
        meta, _ = check(c, ['gemma'], [2 if refused else 0],
                        rc=99 if refused else 0, reprobe=not refused,
                        reason='wake exit 2' if refused else None,
                        meta_reason='screen role unavailable')
        assert meta['roles']['screen']['available'] is not refused
    elif name == 'W-21':
        ident = 'preflight_local'
        capture = c.s / f'{ident}_wake.txt'
        proc = subprocess.Popen(['bash', str(HERE / 'local_lane.sh'), 'status',
                                 str(c.s), ident], env=c.env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        def completed():
            return capture.exists() and capture.read_text() == 'gemma ready\n'
        try:
            deadline = time.monotonic() + 10
            while not any(r['argv'][0] == 'wake' for r in c.logs()):
                assert proc.poll() is None and time.monotonic() < deadline
                time.sleep(0.02)
            os.kill(proc.pid, signal.SIGKILL)
            assert proc.wait(timeout=5) == -signal.SIGKILL
            assert not (c.s / f'{ident}_meta.json').exists()
            assert capture.exists() and not completed()
            before = c.logs()
            c.run('status', ident=ident, want=99)
            assert c.logs() == before
            assert read(c.s / f'{ident}_local_error.json')['reason'] == 'capture already exists'
            calls = [r['argv'] for r in before]
            timeout = calls[-1][-1]
            assert 1 <= int(timeout) <= 480
            assert calls == [['--version'], status_argv,
                             ['wake', '--service', 'gemma', '--quiet', '--timeout', timeout]]
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)
            # The orphaned stub writes its ready line after its real sleep;
            # wait for completion even if an assertion above fails.
            deadline = time.monotonic() + 10
            while not completed() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert completed(), 'wake stub did not complete'

    elif name == 'W-22':
        # Fix the clock so both wake-loop remainders are exactly 30 seconds.
        with patch.object(time, 'monotonic', return_value=100):
            meta, calls = check(c, ['gemma'], [0], reprobe=True,
                                reason='wake budget exhausted', driver='floor')
        assert calls[0]['argv'][-1] == '30'
        assert all(r['available'] for r in meta['roles'].values())


def status_cases(c):
    name = c.name
    if name == 'L-04':
        c.env['CYCLE_LOCALAI'] = str(c.base / 'absent')
    rc = 3 if name in {'L-02', 'L-03'} else 99 if name in {'L-04', 'L-05'} else 0
    c.run('status', ident='preflight_local', want=rc)
    meta = read(c.s / 'preflight_local_meta.json')
    assert set(meta['roles']) == {'extract', 'rank', 'summarise', 'screen'}
    for role, entry in meta['roles'].items():
        assert entry['available'] == (rc != 99 and (name != 'L-03' or role == 'rank'))
    if name == 'L-02':
        assert 'whisper' in meta['roles']['extract']['reason']
    if name == 'L-04':
        assert c.logs() == []
    if name == 'L-05':
        assert 'below floor 1.4.2' in meta['reason']
    for ext in ('version.txt', 'status.json', 'meta.json'):
        assert (c.s / f'preflight_local_{ext}').exists()

    if name == 'L-01':
        for value in (None, ''):
            standalone = Case(name, 'standalone-' + str(value))
            bin_dir = standalone.base / 'bin'
            bin_dir.mkdir()
            cli = bin_dir / 'localai'
            shutil.copyfile(FIX / 'stub_localai.py', cli)
            cli.chmod(0o755)
            standalone.env['CYCLE_LOCALAI'] = str(cli)
            if value is None:
                standalone.env.pop('STUB_TABLE', None)
            else:
                standalone.env['STUB_TABLE'] = value
            line = standalone.run('status', ident='preflight_local')
            assert re.fullmatch(r'LOCAL preflight_local status/- exit=0 ms=[0-9]{1,9} sha=[0-9a-f]{12}', line)
            assert [r['argv'] for r in standalone.logs()] == [['--version'], ['status', '--json', '--timeout', '10']]
            assert all(r['env'] == {'LOCALAI_KEY_FILE': '/dev/null'} for r in standalone.logs())
            assert (standalone.s / 'preflight_local_version.txt').read_text() == 'localai 1.4.2\n'
            assert all(r['healthy'] for r in read(standalone.s / 'preflight_local_status.json'))

    if name == 'L-04':
        for key in ('CYCLE_LOCALAI', 'CYCLE_LOCALAI_ROLES'):
            for value in (None, ''):
                off = Case(name, key + str(value))
                if value is None:
                    off.env.pop(key, None)
                else:
                    off.env[key] = value
                assert off.run('status', ident='preflight_local', want=99) == 'LOCAL preflight_local status/- exit=99 ms=0 sha=-'
                assert read(off.s / 'preflight_local_meta.json')['reason'] == 'lane off'
                assert not off.logs()
        invalid = Case(name, 'invalid-role')
        invalid.env['CYCLE_LOCALAI_ROLES'] = 'extract,invalid'
        invalid.run('status', ident='preflight_local', want=99)
        assert read(invalid.s / 'preflight_local_meta.json')['reason'] == 'invalid role'
        assert not invalid.logs()
    if name == 'L-04':
        for mode, role in [('chat', 'extract'), ('summarise', 'summarise'), ('embed', 'rank'), ('rank', 'rank')]:
            for enabled in ('', ','.join(sorted({'extract', 'summarise', 'rank', 'screen'} - {role}))):
                off = Case(name, mode + enabled)
                off.env['CYCLE_LOCALAI_ROLES'] = enabled
                query = off.base / 'query.txt'
                query.write_text('fixture')
                options = {'chat': ['--schema', SCHEMA, '--file', off.source],
                           'summarise': ['--file', off.source], 'embed': ['--stdin', off.source],
                           'rank': ['--query', query, '--stdin', off.source]}
                off.run(mode, *options[mode], want=99)
                assert read(off.s / 'x_local_error.json') == {'reason': 'role not enabled'}
                assert not off.logs()
    if name == 'L-06':
        for i, rows in enumerate(([1], [None], {'gemma': 1})):
            malformed = Case(name, str(i))
            table = malformed.base / 'malformed.json'
            table.write_text(json.dumps({name: {'status_rows': rows}}))
            malformed.env['STUB_TABLE'] = str(table)
            malformed.run('status', ident='preflight_local', want=99)
            assert read(malformed.s / 'preflight_local_meta.json')['reason'] == 'status unavailable'
            assert (malformed.s / 'preflight_local_exit').read_text() == '99\n'


def chat_cases(c):
    rc = {'L-09': 5, 'L-10': 3, 'L-11': 4}.get(c.name, 0)
    if c.name == 'L-10':
        c.run('status', ident='preflight_local')
    if c.name == 'L-12':
        c.env.update({k: 'synthetic' for k in ['LOCALAI_API_KEY', 'LOCALAI_USER_KEY_FILE', 'LOCALAI_CA_FILE', 'VLLM_API_KEY', 'SSL_CERT_FILE', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE']})
        c.env['LOCALAI_KEY_FILE'] = '/x'
    c.chat(want=rc)
    meta = c.meta()
    attempts = 2 if c.name in {'L-08', 'L-09', 'L-10'} else 1
    calls = [r for r in c.logs() if r['argv'][0] == 'chat']
    assert len(calls) == len(meta['attempts']) == attempts
    assert meta['exit'] == rc and meta['output_sha256'] == sha(c.s / 'x_local_stdout.json')
    assert (c.s / 'x_exit').read_text() == str(rc) + '\n'
    assert (c.s / 'x_local_stderr.log').is_file()
    if attempts == 2:
        assert (c.s / 'x_local_stdout_attempt1.json').is_file()
    if c.name == 'L-10':
        assert read(c.s / 'preflight_local_meta.json')['roles']['extract']['available'] is False
    if c.name == 'L-11':
        for code in (1, 2):
            table = c.base / f'exit{code}.json'
            table.write_text(json.dumps({c.name: {'exits': [code]}}))
            c.env['STUB_TABLE'] = str(table)
            ident = f'exit{code}'
            c.prep(ident)
            before = len(c.logs())
            c.chat(ident=ident, want=code)
            assert len(c.logs()) == before + 1
    if c.name == 'L-12':
        call = calls[0]
        assert call['env'] == {'LOCALAI_KEY_FILE': '/dev/null'}
        argv = call['argv']
        assert argv[argv.index('--')+1:] == ['-']
        assert Path(argv[argv.index('-f')+1]).is_absolute()
        assert call['stdin'] == (c.s / 'x_prompt.md').read_text() and call['stdin_read']
        assert (c.s / 'x_local_cmd.txt').read_text().splitlines()[1:] == argv


def retry_recovery_case(c):
    c.run('status', ident='preflight_local')
    before = (c.s / 'preflight_local_meta.json').read_bytes()
    c.chat()
    assert (c.s / 'x_exit').read_text() == '0\n'
    meta = c.meta()
    assert meta['exit'] == 0
    assert [a['exit'] for a in meta['attempts']] == [3, 0]
    assert [a['attempt'] for a in meta['attempts']] == [1, 2]
    assert len([r for r in c.logs() if r['argv'][0] == 'chat']) == 2
    assert (c.s / 'x_local_stdout_attempt1.json').is_file()
    assert read(c.s / 'preflight_local_meta.json')['roles']['extract']['available'] is not False
    assert (c.s / 'preflight_local_meta.json').read_bytes() == before
    c.prep('next')
    c.chat(ident='next')
    assert len([r for r in c.logs() if r['argv'][0] == 'chat']) == 3


def resolver_cap_case(c):
    spec = importlib.util.spec_from_file_location('lane', HERE / 'local_lane.py')
    lane = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(lane)
    assert lane.MAX_ANCHORS == 10_000
    assert lane.MAX_ANSWERS_AND_ANCHORS == 999_999
    max_answers_with_max_anchors = lane.MAX_ANSWERS_AND_ANCHORS - lane.MAX_ANCHORS
    assert max_answers_with_max_anchors + lane.MAX_ANCHORS <= 999_999
    answer = {'question': 'fixture', 'status': 'found', 'claim': '', 'anchors': []}
    anchor = {'path': 'source.txt', 'line': 1, 'quote': 'absent fixture quote'}
    # Both the status mismatch and failing anchor contribute to bad.
    anchored = dict(answer, status='not_present', anchors=[anchor, anchor])
    args = lane.argparse.Namespace(root=str(c.root), allow=str(c.s / 'x_files.txt'))
    meta = {'mode': 'chat', 'sensitive': False}
    with patch.object(lane, 'MAX_ANCHORS', 2), patch.object(lane, 'MAX_ANSWERS_AND_ANCHORS', 5):
        for ident, answers, refused in [
            ('boundary', [anchored, answer, answer], False),
            ('over', [anchored, answer, answer, answer], True),
            ('anchors', [dict(anchored, anchors=[anchor] * 3)], True),
        ]:
            (c.s / f'{ident}_local_stdout.json').write_text(json.dumps({'answers': answers}))
            try:
                rc, line = lane.resolve(c.s, ident, args, dict(meta))
            except lane.Refusal as e:
                assert refused and str(e) == 'resolver cap'
                assert not (c.s / f'{ident}_local_anchors.txt').exists()
            else:
                assert not refused and rc == 1
                assert line == 'ANCHORS boundary ok=0 bad=5 answers=3 verdict=discard'
                assert re.fullmatch(FORMS['ANCHORS'], line)
    # Exercise the shipped combined cap in memory, without a large fixture file.
    data = {'answers': [anchored] + [answer] * (lane.MAX_ANSWERS_AND_ANCHORS - 2)}
    with patch.object(lane, 'read_json', return_value=data):
        try:
            lane.resolve(c.s, 'shipped', args, dict(meta))
        except lane.Refusal as e:
            assert str(e) == 'resolver cap'
        else:
            raise AssertionError('shipped combined cap accepted overflow')
    assert not (c.s / 'shipped_local_anchors.txt').exists()


def anchor_case(c, number):
    data = read(c.response)
    a = data['answers'][0]
    if number == 2:
        a['anchors'][0]['line'] = 50
    elif number == 3:
        c.source.unlink()
    elif number == 4:
        (c.s / 'x_files.txt').write_text('other.txt\n')
    elif number == 5:
        a['anchors'][0]['quote'] = 'This text was never written.'
    elif number == 6:
        a.update(status='not_present', anchors=[])
    elif number == 7:
        a['anchors'] = []
    # Resolver fixtures do not need a client call (including a missing source).
    (c.s / 'x_local_stdout.json').write_text(json.dumps(data))
    (c.s / 'x_local_meta.json').write_text(json.dumps({'mode': 'chat', 'sensitive': False}))
    line = c.anchors(want=0 if number in (1, 6) else 1)
    assert ('verdict=pass' if number in (1, 6) else 'verdict=discard') in line
    assert CANARY not in (c.s / 'x_local_anchors.txt').read_text()
    if number == 1:
        # Reach the checkout through a symlink strictly above --root.
        link = c.base / 'ancestor'
        link.symlink_to(c.base, target_is_directory=True)
        c.root = link / 'root'
        for ident, path, want in [('ancestor', 'source.txt', 0), ('child', 'linked.txt', 1)]:
            if ident == 'child':
                (c.root / path).symlink_to(c.source)
            data = read(c.response)
            data['answers'][0]['anchors'][0]['path'] = path
            (c.s / f'{ident}_files.txt').write_text(str(c.root / path) + '\n')
            (c.s / f'{ident}_local_stdout.json').write_text(json.dumps(data))
            line = c.anchors(ident=ident, want=want)
            assert ('verdict=pass' if want == 0 else 'verdict=discard') in line
            if want:
                assert 'bad:symlink' in (c.s / f'{ident}_local_anchors.txt').read_text()
    if number == 2:
        c.source.write_text('one\ntwo\nthree\nUnique middle quote\nfive\nsix\nseven\n')
        for line in (2, 3, 4, 5, 6):
            ident = f'window{line}'
            data = read(c.response)
            data['answers'][0]['anchors'][0].update(line=line, quote='Unique middle quote')
            c.prep(ident)
            (c.s / f'{ident}_local_stdout.json').write_text(json.dumps(data))
            want = 1 if line in (2, 6) else 0
            c.anchors(ident=ident, want=want)
            report = (c.s / f'{ident}_local_anchors.txt').read_text()
            assert ('bad:quote-mismatch' in report) == bool(want)
        for ident, path, reason in [('parent', '../source.txt', 'parent-component'), ('link', 'linked.txt', 'symlink')]:
            if ident == 'link':
                (c.root / path).symlink_to(c.source)
            data = read(c.response)
            data['answers'][0]['anchors'][0]['path'] = path
            (c.s / f'{ident}_files.txt').write_text(str(c.root / path) + '\n')
            (c.s / f'{ident}_local_stdout.json').write_text(json.dumps(data))
            assert 'verdict=discard' in c.anchors(ident=ident, want=1)
            assert reason in (c.s / f'{ident}_local_anchors.txt').read_text()



def projections(c):
    name = c.name
    if name in {'P-03', 'P-05', 'P-06', 'P-08', 'P-09'}:
        c.env['SENSITIVE_POLICY'] = str(c.policy)
    if name == 'P-04':
        (c.s / 'sensitive_register.tsv').write_text(f'{c.source}\tpii\tsource=detected\t{sha(c.source)}\tscreened_by=prior\n')
    if name == 'P-03':
        # Nested roots use the longest match, independent of cwd and the hub id.
        member = c.root / 'member'
        member.mkdir()
        source = member / 'source.txt'
        shutil.copyfile(c.source, source)
        c.repo_map.write_text(f'hub\t{c.root}\nmember.2\t{member}\n')
        c.policy.write_text('hub -\nmember.2 pii source.txt\n')
        c.source = source
        c.prep('x')
        # The allow list alone must also classify an otherwise ordinary input.
        c.prep('listed')
        c.run('chat', '--schema', SCHEMA, ident='listed')
        c.containment(ident='listed')
        for invalid in ('missing', 'relative', 'absent', 'directory', 'malformed', 'duplicate-id', 'duplicate-root', 'noncanonical', 'unknown-repo', 'relative-entry'):
            bad = Case(name, invalid)
            bad.env['SENSITIVE_POLICY'] = str(bad.policy)
            if invalid == 'missing':
                bad.env.pop('CYCLE_REPO_MAP')
            elif invalid == 'relative':
                bad.env['CYCLE_REPO_MAP'] = 'repos.tsv'
            elif invalid == 'absent':
                bad.env['CYCLE_REPO_MAP'] = str(bad.base / 'absent')
            elif invalid == 'directory':
                bad.env['CYCLE_REPO_MAP'] = str(bad.root)
            elif invalid == 'malformed':
                bad.repo_map.write_text('hub root extra\n')
            elif invalid == 'duplicate-id':
                bad.repo_map.write_text(f'hub\t{bad.root}\nhub\t{bad.s}\n')
            elif invalid == 'duplicate-root':
                bad.repo_map.write_text(f'hub\t{bad.root}\nother\t{bad.root}\n')
            elif invalid == 'noncanonical':
                bad.repo_map.write_text(f'hub\t{bad.root}/.\n')
            elif invalid == 'unknown-repo':
                bad.policy.write_text('unknown -\n')
            else:
                (bad.s / 'x_files.txt').write_text('source.txt\n')
            bad.chat(want=99)
            assert not bad.logs()
            reason = 'invalid policy row' if invalid == 'unknown-repo' else 'invalid files list path' if invalid == 'relative-entry' else 'invalid repository map'
            assert read(bad.s / 'x_local_error.json') == {'reason': reason}
        bad = Case(name, 'option')
        bad.chat(want=99, extra=['--root', bad.root])
        assert not bad.logs()
        assert read(bad.s / 'x_local_error.json') == {'reason': 'invalid arguments'}
    if name == 'P-04':
        relative = Case(name, 'relative-register')
        (relative.s / 'sensitive_register.tsv').write_text('source.txt\tpii\tsource=detected\n')
        relative.chat()
        relative.containment()
    if name == 'P-06':
        c.run('summarise', '--file', c.source)
        c.containment(ext='txt')
        assert all(r['argv'][0] == 'chat' for r in c.logs())
        return
    if name == 'P-08':
        c.source.write_text(json.dumps({'text': CANARY}) + '\n')
        q = c.base / 'query.txt'
        q.write_text('Find similar')
        for mode in ('embed', 'rank'):
            c.prep(mode)
            extra = ['--query', q] if mode == 'rank' else []
            c.run(mode, '--stdin', c.source, *extra, ident=mode)
            c.project('index', ident=mode)
            c.containment(ident=mode, ext='json' if mode == 'rank' else 'jsonl')
            result = read(c.s / f'{mode}_local_projection_index.json')
            assert set(result[0]) == ({'input_index', 'score'} if mode == 'rank' else {'index', 'embedding'})
            assert CANARY not in json.dumps(result)
        return
    if name == 'P-09':
        data = read(c.response)
        data['answers'][0]['question'] = CANARY + ' unknown'
        c.response.write_text(json.dumps(data))
    if name == 'P-01':
        (c.s / 'x_questions.json').write_text(json.dumps(['A different question', 'WHAT IS THE REFERENCE CODE!']))
    c.chat()
    if name in {'P-03', 'P-04'}:
        c.containment()
        return
    if name == 'P-07':
        c.project(want=99)
        assert not (c.s / 'x_local_projection_status.json').exists()
        c.source.write_text('No matching quote\n')
        c.anchors(want=1)
        c.project('claims', want=99)
        assert not (c.s / 'x_local_projection_claims.json').exists()
        c.prep('changed')
        shutil.copyfile(FIX / 'source.txt', c.source)
        c.chat(ident='changed')
        c.anchors(ident='changed')
        (c.s / 'changed_local_stdout.json').write_text('{"answers":[]}')
        c.project(ident='changed', want=99)
        assert not (c.s / 'changed_local_projection_status.json').exists()
        return
    c.anchors()
    levels = ['status', 'claims'] if name in {'P-05', 'P-09'} else ['claims' if name == 'P-02' else 'status']
    for level in levels:
        line = c.project(level)
        folder = c.s / 'sensitive' if level == 'claims' and c.meta()['sensitive'] else c.s
        path = folder / f'x_local_projection_{level}.json'
        result = read(path)
        assert set(result[0]) == {'qid', 'status', 'anchors', 'questions_sha256'} | ({'claim'} if level == 'claims' else set())
        assert set(result[0]['anchors'][0]) == {'path', 'line', 'verdict'}
        assert result[0]['qid'] == (None if name == 'P-09' else 2 if name == 'P-01' else 1)
        assert result[0]['questions_sha256'] == sha(c.s / 'x_questions.json')
        assert CANARY not in json.dumps(result) and f'sha={sha(path)[:12]}' in line
    if name in {'P-05', 'P-09'}:
        c.containment()
        hits = [p.name for p in (c.s / 'sensitive').iterdir() if CANARY.encode() in p.read_bytes()]
        assert hits == ['x_local_stdout.json']
    if name == 'P-05':
        for index, path in enumerate((CANARY, '../' + CANARY, CANARY + '\nrow')):
            bad = Case(name, f'bad-path{index}')
            bad.env['SENSITIVE_POLICY'] = str(bad.policy)
            data = read(bad.response)
            data['answers'][0]['anchors'][0]['path'] = path
            bad.response.write_text(json.dumps(data))
            bad.chat()
            bad.anchors(want=1)
            report = (bad.s / 'x_local_anchors.txt').read_text()
            assert report.startswith('-\t') and 'bad:' in report and CANARY not in report
            bad.containment()



def normal_local_commands(c):
    c.run('status', ident='preflight_local')
    c.chat()
    c.anchors()
    c.project()
    c.prep('summary')
    c.run('summarise', '--file', c.source, ident='summary')
    c.run('embed', '--stdin', c.source, ident='embed')
    q = c.base / 'query.txt'
    q.write_text('sample')
    c.run('rank', '--query', q, '--stdin', c.source, ident='rank')
    c.env['SENSITIVE_POLICY'] = str(c.policy)
    c.run('status', ident='preflight_local2')
    assert read(c.s / 'preflight_local2_meta.json')['policy_sha256'] == sha(c.policy)
    files = c.root / 'screen_files.txt'
    files.write_text(str(c.source) + '\n')
    c.run('screen', '--input', c.source, '--files', files, '--root', c.root, ident='screen', want=1)
    assert 'source=declared' in (c.s / 'sensitive_register.tsv').read_text()


def remaining(c):
    name = c.name
    if name == 'L-13':
        c.chat(want=99, extra=['--model', 'qwen'])
        assert not c.logs()
        for mode in ('chat', 'summarise', 'embed', 'rank'):
            for option in ('--root', '--repo', '--floor', '--model', '--max-t'):
                bad = Case(name, mode + option)
                bad.run(mode, option, 'fixture', want=99)
                assert read(bad.s / 'x_local_error.json') == {'reason': 'invalid arguments'}
                assert not bad.logs()
    elif name == 'L-14':
        (c.s / 'x_prompt.md').write_bytes(b'x' * 400001)
        c.chat(want=99)
        assert not c.logs()
        assert 'input too large' in (c.s / 'x_local_error.json').read_text()
        c.prep('edge')
        (c.s / 'edge_prompt.md').write_bytes(b'x' * (400000-c.source.stat().st_size))
        c.chat(ident='edge')
    elif name == 'L-15':
        (c.s / 'x_prompt.md').unlink()
        c.chat(want=99)
        c.run('summarise', '--file', c.source, want=99)
        assert not c.logs()
    elif name == 'L-16':
        for filename, substitutions in {
            'local-extract-prompt.md': {'QUESTIONS_JSON': json.dumps(read(c.s / 'x_questions.json')), 'SUPPLIED_FILES': 'source.txt'},
            'local-summarise-prompt.md': {'SOURCE_RELATIVE_PATH': 'source.txt'},
        }.items():
            template = (HERE / filename).read_text()
            body = template.split('```text\n')[1].split('```')[0]
            for key, value in substitutions.items():
                token = '{{' + key + '}}'
                assert token in body
                template = template.replace(token, value)
            assert '{{' not in template
        c.run('summarise', '--file', c.source)
        call = c.logs()[0]
        assert call['argv'].count(str(c.source)) == 1
        assert call['argv'][call['argv'].index(str(c.source))-1] == '-f'
        assert call['stdin'] == (c.s / 'x_prompt.md').read_text()
        assert call['stdin'] not in '\n'.join(call['argv'])
    elif name in {'L-17', 'L-21'}:
        q = c.base / 'query.txt'
        (c.s / 'x_prompt.md').unlink()
        if name == 'L-21':
            c.run('embed', '--stdin', c.source)
            c.run('rank', '--stdin', c.source, ident='missing', want=99)
        for i, data in enumerate([b'x'*2001, b'', b'-bad', b'two\nlines', b'\n', b'x\r\n']):
            q.write_bytes(data)
            before = len(c.logs())
            c.run('rank', '--query', q, '--stdin', c.source, ident=f'bad{i}', want=99)
            assert len(c.logs()) == before
        for i, data in enumerate([b'x', b'x'*2000, b'line\n']):
            q.write_bytes(data)
            c.run('rank', '--query', q, '--stdin', c.source, ident=f'good{i}')
    elif name == 'L-18':
        normal_local_commands(c)
        malformed = Case(name, 'bad-meta')
        (malformed.s / 'preflight_local_meta.json').write_text('[1]')
        assert malformed.chat(want=99) == 'LOCAL x chat/- exit=99 ms=0 sha=-'
        assert (malformed.s / 'x_exit').read_text() == '99\n'
        assert read(malformed.s / 'x_local_error.json') == {'reason': 'invalid or missing input'}
        assert not malformed.logs()
        stale = Case(name, 'stale-exit')
        tmp = stale.s / 'x_exit.tmp'
        tmp.write_text('stale fixture')
        assert stale.run('chat', '--schema', SCHEMA, '--file', stale.source,
                         want=99, stale_tmp=tmp) == 'LOCAL x chat/- exit=99 ms=0 sha=-'
        assert tmp.read_text() == 'stale fixture'
        assert read(stale.s / 'x_local_error.json') == {'reason': 'exit capture unavailable'}
        # A diagnostic failure must not hide the fixed ledger line either.
        denied = Case(name, 'bad-diagnostic')
        (denied.s / 'preflight_local_meta.json').write_text('[1]')
        (denied.s / 'x_local_error.json').mkdir()
        denied.chat(want=99)
    elif name == 'L-19':
        ident = 'a'*40
        c.prep(ident)
        # Inject a deterministic clock into the helper, never a production override.
        spec = importlib.util.spec_from_file_location('lane', HERE / 'local_lane.py')
        lane = importlib.util.module_from_spec(spec)
        sys.dont_write_bytecode = True
        spec.loader.exec_module(lane)
        ticks = iter([0, 0, 0, 0, 0, 999999.999])
        out = io.StringIO()
        with patch.dict(os.environ, c.env, clear=True), patch.object(lane.time, 'monotonic', side_effect=lambda: next(ticks)), contextlib.redirect_stdout(out):
            rc = lane.run(['--floor', '1.4.2', 'summarise', str(c.s), ident, '--file', str(c.source)])
        line = out.getvalue().rstrip('\n')
        assert rc == 255 and 'ms=999999999' in line and len(line.encode()) == 101, (rc, line, len(line))
        fresh = Case(name, 'overlong')
        assert not (fresh.s / ('a'*40 + '_exit')).exists()
        assert fresh.run('summarise', '--file', fresh.source, ident='a'*41, want=99) == 'LOCAL ' + 'a'*40 + ' summarise/- exit=99 ms=0 sha=-'
        assert (fresh.s / ('a'*40 + '_exit')).read_text() == '99\n'
        assert not fresh.logs()
    elif name == 'L-20':
        c.run('status', ident='preflight_local')
        assert not (c.s / 'preflight_local_prompt.md').exists()
        c.run('status', ident='preflight_local2')
        assert (c.s / 'preflight_local2_status.json').exists()
    elif name == 'L-23':
        c.env['SENSITIVE_POLICY'] = str(c.policy)
        c.run('status', ident='preflight_local')
        assert read(c.s / 'preflight_local_meta.json')['policy_sha256'] == sha(c.policy)
        assert all(row['argv'][0] in {'--version', 'status'} for row in c.logs())
    elif name == 'L-22':
        c.chat()
        assert 'verdict=pass' in c.anchors()
        c.prep('bad')
        c.chat(ident='bad')
        c.source.write_text('Different text\n')
        assert 'verdict=discard' in c.anchors(ident='bad', want=1)
        c.prep('broken')
        (c.s / 'broken_local_meta.json').write_text(json.dumps({'mode': 'chat', 'sensitive': False}))
        (c.s / 'broken_local_stdout.json').write_text('{invalid')
        assert 'verdict=error' in c.anchors(ident='broken', want=99)
        c.prep('bad2')
        c.chat(ident='bad2')
        c.anchors(ident='bad2', want=1)
        assert read(c.s / 'preflight_local_meta.json')['roles']['extract']['available'] is False
        c.prep('disabled')
        before = len(c.logs())
        c.chat(ident='disabled', want=99)
        assert len(c.logs()) == before


failures = 0
for name in TABLE:
    try:
        c = Case(name)
        if name.startswith('W-'):
            wake_cases(c)
        elif name == 'PF1-01':
            retry_recovery_case(c)
        elif name == 'PF1-02':
            resolver_cap_case(c)
        elif name.startswith('A-'):
            anchor_case(c, int(name[2:]))
        elif name.startswith('P-'):
            projections(c)
        elif name in {f'L-{n:02}' for n in range(1, 7)}:
            status_cases(c)
        elif name in {f'L-{n:02}' for n in range(7, 13)}:
            chat_cases(c)
        else:
            remaining(c)
        if name == 'L-18':
            owned = Case(name, 'claimed')
            claim_fixture(owned.s, owned.env)
            owned.env.pop('PYTHONDONTWRITEBYTECODE', None)
            normal_local_commands(owned)
            assert not list(HERE.parents[2].rglob('__pycache__'))
            owned.policy.write_text('hub pii different.txt\n')
            owned.run('status', ident='preflight_local3')
            clean = owned.root/'clean.txt'
            clean.write_text('fixture prose')
            files = owned.root/'clean_files.txt'
            files.write_text(str(clean) + '\n')
            assert ' clear ' in owned.run('screen', '--input', clean, '--files', files,
                                          '--root', owned.root, ident='clear')
            fresh = Case(name, 'takeover')
            (fresh.s/'.stage').mkdir(mode=0o700)
            claim_fixture(fresh.s, fresh.env)
            fresh.run('status', ident='preflight_local')
            blocked_takeover(fresh.s, fresh.env, [HERE/'local_lane.sh', 'chat', fresh.s, 'x',
                             '--schema', SCHEMA, '--file', fresh.source], fresh.base/'ready')
            assert not any((owned.s/'.stage').iterdir())
        if not name.startswith('W-'):
            for log in c.base.parent.glob(name + '*/stub_argv.log'):
                assert all(json.loads(row)['argv'][0] != 'wake' for row in log.read_text().splitlines())
        print('PASS ' + name)
    except Exception as e:
        failures += 1
        print('FAIL ' + name + ': ' + type(e).__name__ + ' ' + str(e))
assert not list(HERE.parents[2].rglob('__pycache__'))
print('CORPUS RED' if failures else 'ALL GREEN')
sys.exit(failures)
