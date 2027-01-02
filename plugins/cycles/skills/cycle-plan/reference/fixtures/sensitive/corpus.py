"""Offline screening, launcher, verifier and read-surface regression cases."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

sys.dont_write_bytecode = True
HERE, T = map(Path, sys.argv[1:])
sys.path.insert(0, str(HERE))
CANARY = b'S-CANARY-4e2b'
FORM = r'SCREEN [A-Za-z0-9][A-Za-z0-9_-]{0,39} (clear|blocked|failed) files=\d{1,6} hits=\d{1,6} unscreened=\d{1,6} calls=\d{1,4} ms=(\d{1,9}|\?)\n'



def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_text())


class Case:
    def __init__(self, name):
        self.name = name
        self.base = T / name
        self.base.mkdir()
        self.s = self.base / 'plan-cycle' / 'set'
        self.root = self.base / 'repo'
        self.s.mkdir(parents=True)
        self.root.mkdir()
        (self.s / 'sensitive').mkdir(mode=0o700)
        self.source = self.root / 'source.txt'
        self.source.write_bytes(b'Pat Example; invented sample. ' + CANARY + b'\n')
        self.input = self.s / 'fixture_prompt.md'
        self.input.write_text('Read only the frozen files list.\n')
        self.files = self.s / 'fixture_files.txt'
        self.files.write_text('')
        self.policy = self.root / 'policy.txt'
        self.policy.write_text('hub -\n')
        self.rp = self.base / 'read-policy.md'
        self.rp.write_text(f'| Path | Rule |\n| --- | --- |\n| `{self.root}/denied/**` | denied |\n')
        self.map = self.s / 'repos.tsv'
        self.map.write_text(f'hub\t{self.root}\n')
        self.log = self.base / 'stub_argv.log'
        self.env = dict(os.environ, READ_POLICY=str(self.rp), CYCLE_REPO_MAP=str(self.map),
                        CYCLE_SCRATCH_ROOT=str(self.base), SENSITIVE_POLICY=str(self.policy),
                        STUB_LOG=str(self.log), STUB_CASE='screen-clear', STUB_SCREEN_EXITS='[0]',
                        STUB_SCREEN_VERDICTS='clear', SCREEN_MAX_CALLS='200')
        self.outputs = []

    def run(self, mode, *args, ident='fixture', want=0):
        p = subprocess.run(['bash', str(HERE / 'local_lane.sh'), mode, str(self.s), ident, *map(str, args)],
                           capture_output=True, env=self.env, timeout=30)
        self.outputs.extend([p.stdout, p.stderr])
        assert p.returncode == want, (mode, want, p.returncode, p.stdout, (self.s / f'{ident}_local_error.json').read_text() if (self.s / f'{ident}_local_error.json').exists() else '')
        assert p.stdout.count(b'\n') == 1 and len(p.stdout.rstrip()) <= 160
        if mode == 'screen':
            assert re.fullmatch(FORM, p.stdout.decode()), p.stdout
            calls = self.s / f'{ident}_screen_calls.jsonl'
            if calls.exists():
                records = [json.loads(x) for x in calls.read_text().splitlines()]
                assert all(1 <= row['attempt'] <= 2 for row in records)
                assert len(records) <= int(self.env['SCREEN_MAX_CALLS'])
                for row in self.logs():
                    argv = row['argv']
                    if '--schema' in argv:
                        assert argv[:11] == ['chat', '--timeout', '540', '--model', os.environ['SCREEN_MODEL'], '--temperature', '0.2', '--max-tokens', '2048', '--schema', str(HERE / 'schemas/local-screen.schema.json')]
                        assert argv[11] == '-f' and argv[-3:] == ['--usage', '--', '-']
                assert read(self.s / f'{ident}_meta.json')['prompt_sha256'] == sha(HERE / 'local-screen-prompt.md')
        self.containment()
        return p.stdout.decode().strip()

    def logs(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []

    def preflight(self, want=0, ident='preflight_local'):
        self.run('status', ident=ident, want=want)
        self.log.unlink(missing_ok=True)

    def screen(self, want=0, ident='fixture', source=None, files=None):
        return self.run('screen', '--input', source or self.input, '--files', files or self.files,
                        '--root', self.root, ident=ident, want=want)

    def cert(self, source=None):
        p = source or self.input
        return Path(str(p)[:-3] + '.screen') if str(p).endswith('.md') else Path(str(p) + '.screen')

    def fields(self):
        return self.cert().read_text().split()

    def mutate(self, field, value):
        fields = self.fields()
        fields[field] = str(value)
        self.cert().write_text(' '.join(fields) + '\n')

    def verify(self, token=None, source=None):
        p = subprocess.run(['bash', str(HERE / 'screen_verify.sh'), 'verify', str(source or self.input)], capture_output=True, env=self.env)
        self.outputs.extend([p.stdout, p.stderr])
        assert p.stdout == b''
        assert (p.returncode == 0) == (token is None), (token, p.stderr)
        assert p.stderr == (b'' if token is None else (token+'\n').encode()), (token, p.stderr)
        self.containment()

    def containment(self):
        assert all(CANARY not in x for x in self.outputs)
        for p in self.s.rglob('*'):
            if p.is_file() and self.s / 'sensitive' not in p.parents:
                assert CANARY not in p.read_bytes(), p.name

    def handoff(self, trigger, classes='pii'):
        # The fixture acts as supervisor; production wrapper never writes GATE.
        label = self.env.get('CYCLE_GATE_NAME', 'APPROVER-GATE')
        line = f'GATE {label}-SENSITIVE fixture trigger={trigger} paths=1 classes={classes}'
        assert len(line.encode()) <= 160
        (self.s / 'ledger.txt').write_text(line+'\n')
        (self.s / 'NEXT.md').write_text(f'trigger={trigger} path={self.source} classes={classes}\nNothing was sent. Options: numbered non-sensitive addendum; redacted copy; wait; stop.\n')
        self.containment()
        return line

    def launch(self, token=None):
        stub = HERE / 'fixtures/explicit/stub_router.py'
        shim = self.base / 'router'
        shim.write_text('#!/bin/sh\nexec ' + shlex.join([sys.executable, '-B', str(stub), str(self.base)]) + ' "$@"\n')
        shim.chmod(0o700)
        (self.base / 'script').write_text('{}')
        bindings = dict(CYCLE_RUN_PYTHON=shim, CYCLE_RUN_CLASS='internal', CYCLE_RUN_LAUNCH='run',
                        CYCLE_HUB_ROOT=self.root, CYCLE_SCRATCH_ROOT=self.base)
        (self.s / 'hub_context.md').write_text('## Bindings\n' + ''.join(f'{k}={v}\n' for k,v in bindings.items()))
        (self.s / 'run_status.json').write_text(json.dumps(dict(modelrouter_version='0.26.0', interpreter=str(shim))))
        p = subprocess.run([HERE / 'explicit_run.sh', 'launch', self.s, 'fixture', '--role', 'primary',
                            '--tier', 'medium', '--sandbox', 'read-only', '--workdir', self.root,
                            '--out', 'fixture_report.md'], capture_output=True, env=self.env, timeout=10)
        self.outputs.extend([p.stdout, p.stderr])
        log = self.base / 'calls'
        if token:
            assert p.returncode == 99 and p.stdout == b'RUN fixture refused/wrapper cmd=launch why=screen\n', p.stdout
            assert not log.exists()
            assert (self.s / 'fixture_screen_verify.txt').read_text() == token+'\n'
        else:
            assert p.returncode == 0 and b'RUN fixture done/completed ' in p.stdout, p.stdout
            call, = log.read_text().splitlines()
            argv = json.loads(call)['argv']
            assert argv[0] == 'run'
            opts = dict(zip(argv[1::2], argv[2::2]))
            assert (opts['--model'], opts['--effort'], opts['--sandbox'], opts['--workdir']) == (
                'gpt-6.3-astra', 'medium', 'read-only', str(self.root))
        self.containment()


def screen_case(c, n):
    if n == 8:
        c.env['SENSITIVE_POLICY'] = ''
        c.preflight()
        assert read(c.s / 'preflight_local_meta.json')['sensitive'] == 'off'
        assert not list(c.s.glob('*.screen'))
        return
    if n == 9:
        c.env['CYCLE_LOCALAI'] = ''
        c.preflight(99)
        assert read(c.s / 'preflight_local_meta.json')['reason'] == 'lane off'
        assert not c.logs()
        return
    if n == 12:
        c.env['CYCLE_GATE_NAME'] = 'CUSTOM-GATE'
        c.preflight()
        assert read(c.s / 'preflight_local_meta.json')['gate'] == 'CUSTOM-GATE-SENSITIVE'
        assert c.handoff('e').startswith('GATE CUSTOM-GATE-SENSITIVE ')
        for i, label in enumerate(['lower', 'A'*41, 'A B']):
            other = Case('S-12-invalid'+str(i))
            other.env['CYCLE_GATE_NAME'] = label
            other.preflight(99)
            assert read(other.s / 'preflight_local_meta.json')['reason'] == 'invalid gate label'
        return
    if n in {1, 31}:
        c.policy.write_text('hub pii source.txt\n')
    c.preflight()
    if n in {13, 16}:
        if n == 16:
            c.env['SENSITIVE_POLICY'] = ''
        c.launch('cert-missing' if n == 13 else None)
        return
    if n in {14, 15, 26, 27, 28, 29, 30}:
        c.files.write_text(str(c.source)+'\n')
        c.screen(ident='check')
        token = None
        if n == 14:
            c.mutate(1, '0'*64); token = 'input-hash'
        elif n == 27:
            c.source.write_text('changed '+CANARY.decode()); token = 'inventory-hash'
        elif n == 28:
            c.files.write_text(''); token = 'files-list-hash'
        elif n == 29:
            (c.s / 'sensitive_register.tsv').write_text(str(c.source)+'\tpii\tsource=detected\n'); token = 'register-member'
        elif n == 30:
            c.cert().write_text('clear '+'0'*64+' '+'0'*64+'\n'); token = 'cert-grammar'
        c.launch(token)
        return
    if n == 31:
        c.run('summarise', '--file', c.source, ident='fixture')
        source = c.s / 'sensitive/fixture_local_stdout.txt'
        assert source.exists() and read(c.s / 'fixture_local_meta.json')['sensitive'] is True
        files = source.parent / 'summary_files.txt'
        files.write_text('')
        line = c.screen(source=source, files=files, ident='summary')
        assert ' clear ' in line and c.cert(source).exists()
        c.verify(source=source)
        return
    if n == 4:
        (c.s / 'sensitive_register.tsv').write_text(str(c.source)+'\tpii\tsource=detected\n')
        meta = read(c.s / 'preflight_local_meta.json')
        meta['roles']['screen']['available'] = False
        (c.s / 'preflight_local_meta.json').write_text(json.dumps(meta))
        line = c.screen(3)
        assert 'calls=0' in line and not c.logs()
        assert read(c.s / 'fixture_meta.json')['trigger'] == 'a'
        c.handoff('a')
        assert not (c.base / 'codex-argv').exists()
        return
    if n == 7:
        c.files.write_text(str(c.root / 'denied/file.txt')+'\n')
        c.screen(99)
        assert not c.logs() and read(c.s / 'fixture_meta.json')['reason'] == 'denied path'
        return
    if n == 1:
        # Deduplicate input and list member: the declared source never reaches stub.
        files = c.root / 'source_files.txt'; files.write_text(str(c.source)+'\n')
        line = c.screen(1, source=c.source, files=files)
        assert 'files=1 hits=1 unscreened=0 calls=0' in line
        assert 'source=declared' in (c.s / 'sensitive_register.tsv').read_text()
        assert not c.logs()
        return
    if n in {2, 6}:
        c.env['STUB_SCREEN_VERDICTS'] = 'sensitive'
        if n == 6:
            c.input = c.s / 'sensitive/summary.md'
            c.input.write_bytes(b'Invented derived summary '+CANARY)
            c.files = c.input.parent / 'summary_files.txt'; c.files.write_text('')
        line = c.screen(1)
        assert 'hits=1' in line and 'source=detected' in (c.s / 'sensitive_register.tsv').read_text()
        return
    if n == 5:
        c.files.write_text(str(c.source)+'\n')
        (c.s / 'sensitive_register.tsv').write_text(str(c.source)+'\tpii\tsource=detected\n')
        line = c.screen(1)
        assert 'hits=1' in line
        assert len(c.logs()) == 1  # only the ordinary prompt
        return
    if n == 10:
        for suffix, data in [('big', b'x'*5_000_001+CANARY), ('binary', b'\0'+CANARY), ('unreadable', CANARY)]:
            other = Case('S-10-'+suffix); other.preflight()
            other.input = other.s / 'sensitive/input.md'; other.input.write_bytes(data)
            if suffix == 'unreadable':
                other.input.chmod(0)
            other.files = other.input.parent / 'files.txt'; other.files.write_text('')
            line = other.screen(1)
            assert 'unscreened=1 calls=0' in line and not other.logs()
            other.input.chmod(0o600)
        other = Case('S-10-listed-unreadable'); other.preflight()
        other.source.chmod(0)
        other.files.write_text(str(other.source)+'\n')
        line = other.screen(1)
        assert 'files=2 hits=0 unscreened=1 calls=1' in line
        assert other.cert().read_text() == 'failed\n'
        other.source.chmod(0o600)
        return
    sequences = {11: [5,5], 17: [5,0], 18: [4], 19: [2], 20: [1], 21: [3,3], 22: [3,0], 23: [0,5,5]}
    if n in sequences:
        c.env['STUB_SCREEN_EXITS'] = json.dumps(sequences[n])
    if n in {23, 24}:
        c.input.write_text('x'*200_001)
    if n == 24:
        c.env['STUB_SCREEN_VERDICTS'] = 'sensitive'
    if n == 25:
        extra = c.root / 'extra.txt'; extra.write_bytes(CANARY)
        c.files.write_text(str(c.source)+'\n'+str(extra)+'\n')
        c.env['SCREEN_MAX_CALLS'] = '2'
    want = 3 if n == 21 else 0 if n in {3,17,22} else 1
    line = c.screen(want)
    if n in sequences:
        records = [json.loads(x) for x in (c.s / 'fixture_screen_calls.jsonl').read_text().splitlines()]
        assert [r['exit'] for r in records] == sequences[n]
    if n in {3,17,22}:
        assert ' clear ' in line
        c.verify()
    if n == 11:
        assert 'files=1 hits=0 unscreened=1 calls=2' in line
    if n in {11,18,19,20}:
        assert read(c.s / 'fixture_meta.json')['trigger'] == 'c'
    if n == 18:
        assert len(c.logs()) == 1
    if n == 22:
        assert read(c.s / 'preflight_local_meta.json')['roles']['screen']['available'] is True
    if n in {11,18,19,20,23,25}:
        assert 'unscreened=1' in line and c.fields()[0] == 'blocked'
        c.handoff('d' if n == 25 else 'c')
    if n == 24:
        assert 'hits=1 unscreened=0 calls=1' in line
        assert read_json_lines(c.s / 'fixture_screen_findings.jsonl')[0]['partial'] is True
    if n == 25:
        assert 'calls=2' in line
    if n == 21:
        assert read(c.s / 'preflight_local_meta.json')['roles']['screen']['available'] is False
        c.handoff('a')
        disabled = (c.s / 'preflight_local_meta.json').read_bytes()
        c.preflight(ident='routine')
        assert (c.s / 'preflight_local_meta.json').read_bytes() == disabled
        before = len(c.logs())
        c.input = c.s / 'later.md'; c.input.write_text('Later prompt')
        line = c.screen(3, ident='later')
        assert 'calls=0' in line and len(c.logs()) == before
        c.env['STUB_SCREEN_EXITS'] = '[0]'
        c.preflight(ident='preflight_local2')
        c.input = c.s / 'recovered.md'; c.input.write_text('Recovered prompt')
        assert ' clear ' in c.screen(ident='recovered')


def read_json_lines(p):
    return [json.loads(x) for x in p.read_text().splitlines()]


def policy_case(c, n):
    rows = {1: 'hub pii data/people/** docs/clients/*.md\nhub corporate docs/board/**\nmember2 -\n',
            2: 'hub pii data/**\nhub pii other/**\n', 3: 'hub -\nhub pii data/**\n',
            4: 'hub secretive data/**\n', 5: 'hub -\n', 6: 'hub pii -\n',
            7: 'hub pii docs/**\nhub client docs/clients/*.md\n', 8: 'hub pii denied/**\n',
            9: 'hub pii /absolute\n', 10: '# comment\n\nhub -   \n'}
    if n in {1,5}:
        member = c.base / 'member'; member.mkdir()
        c.map.write_text(c.map.read_text()+f'member2\t{member}\n')
    if n == 1:
        c.rp.write_text(''.join(f'| `**/.claude/{p}` | denied |\n' for p in
                               ['settings.local.json', 'scheduled_tasks.json', 'worktrees/', 'checkpoints/']))
    c.policy.write_text(rows[n])
    c.preflight(0 if n in {1,7,10} else 99)
    meta = read(c.s / 'preflight_local_meta.json')
    if n not in {1,7,10}:
        assert 'policy row' in meta['reason'] and not c.logs()
        if n in {2,3}:
            assert 'row 2 row 1' in meta['reason']
        if n == 5:
            assert 'member2' in meta['reason']
    else:
        assert meta['policy_sha256'] == sha(c.policy)
    if n in {1,7}:
        spec = importlib.util.spec_from_file_location('local_lane', HERE / 'local_lane.py')
        lane = importlib.util.module_from_spec(spec); spec.loader.exec_module(lane)
        mapped = {'hub': c.root}
        if n == 1:
            mapped['member2'] = c.base / 'member'
        parsed = lane.policy_tokens(c.policy, mapped)
        examples = [('data/people/a.csv', ['pii']), ('docs/board/x.md', ['corporate'])] if n == 1 else [('docs/clients/x.md', ['client','pii'])]
        for path, classes in examples:
            assert lane.classes_for(c.root / path, parsed, mapped) == classes
        if n == 7:
            path = c.root / 'docs/clients/x.md'; path.parent.mkdir(parents=True); path.write_bytes(CANARY)
            files = path.parent / 'files.txt'; files.write_text(str(path)+'\n')
            c.screen(1, source=path, files=files)
            assert '\tclient,pii\t' in (c.s / 'sensitive_register.tsv').read_text()
            assert c.handoff('b', 'client,pii').endswith('classes=client,pii')
    if n in {4,9}:
        variants = ['nope pii data/**\n'] if n == 4 else ['hub pii ../data\n', 'hub pii "two words"\n']
        for i, row in enumerate(variants):
            other = Case(f'SP-{n:02}-variant{i}'); other.policy.write_text(row); other.preflight(99)
            assert 'policy row 1' in read(other.s / 'preflight_local_meta.json')['reason']


def verifier_case(c, token):
    c.preflight()
    c.files.write_text(str(c.source)+'\n')
    if token == 'inventory-count':
        c.files.write_text(str(c.root / '*.txt')+'\n')
    c.screen(ident='check')
    if token == 'cert-missing': c.cert().unlink()
    elif token == 'cert-not-clear': c.mutate(0, 'blocked')
    elif token == 'cert-grammar': c.cert().write_text('clear '+'0'*64+' '+'0'*64+'\n')
    elif token == 'input-hash': c.input.write_text('changed')
    elif token == 'files-list-missing': c.files.unlink()
    elif token == 'files-list-hash': c.files.write_text('')
    elif token == 'policy-hash':
        p = c.s / 'preflight_local_meta.json'; data = read(p); data['policy_sha256'] = '0'*64; p.write_text(json.dumps(data))
    elif token == 'inventory-count': (c.root / 'new.txt').write_bytes(CANARY)
    elif token == 'inventory-hash': c.source.write_bytes(CANARY+b' changed')
    elif token == 'inventory-cap':
        for i in range(2001): (c.root / f'entry{i}.txt').write_bytes(CANARY)
        c.files.write_text(str(c.root / 'entry*.txt')+'\n'); c.mutate(3, sha(c.files))
    elif token == 'register-member': (c.s / 'sensitive_register.tsv').write_text(str(c.source)+'\tpii\n')
    elif token == 'unrelated-register': (c.s / 'sensitive_register.tsv').write_text(str(c.root / 'unrelated')+'\tpii\n')
    c.verify(None if token == 'unrelated-register' else token)


def read_surface_case(c, variant):
    c.preflight()
    path = str(c.source)
    reason = None
    if variant == 'parent': path = str(c.root)+'/../repo/source.txt'; reason = 'outside read roots'
    elif variant == 'dot': path = str(c.root)+'/./source.txt'; reason = 'outside read roots'
    elif variant == 'empty': path = str(c.root)+'//source.txt'; reason = 'outside read roots'
    elif variant == 'relative': path = 'source.txt'; reason = 'outside read roots'
    elif variant == 'outside': path = str(T / 'outside.txt'); reason = 'outside read roots'
    elif variant == 'symlink':
        link = c.root / 'link'; link.symlink_to(c.root, target_is_directory=True)
        path = str(link / 'source.txt'); reason = 'symlink component'
    elif variant == 'component': path = str(c.root / '.ssh/never.txt'); reason = 'denied component'
    elif variant == 'absolute-row': c.rp.write_text(f'| `{c.source}` | denied |\n'); reason = 'denied path'
    elif variant == 'unanchored': c.rp.write_text('| `source.txt` | denied |\n'); reason = 'denied path'
    elif variant == 'trailing': c.rp.write_text('| `private/` | denied |\n'); path = str(c.root / 'private/never.txt'); reason = 'denied path'
    elif variant == 'except': c.rp.write_text(f'| `{c.source}` except `allowed` | boundary |\n')
    elif variant == 'except-component':
        c.rp.write_text('| `docs/except/**` | denied |\n')
        path = str(c.root / 'docs/except/source.txt'); reason = 'denied path'
    elif variant == 'unparseable': c.rp.write_text('| `broken | denied |\n'); reason = 'read policy unavailable'
    elif variant == 'whitespace': c.rp.write_text('| `two words` | denied |\n'); reason = 'read policy unavailable'
    elif variant == 'unset': c.env.pop('READ_POLICY'); reason = 'read policy unavailable'
    elif variant == 'relative-policy': c.env['READ_POLICY']='policy.md'; reason = 'read policy unavailable'
    elif variant == 'missing-policy': c.env['READ_POLICY']=str(c.base / 'absent'); reason = 'read policy unavailable'
    c.run('summarise', '--file', path, ident='fixture', want=99 if reason else 0)
    if reason:
        assert not c.logs() and read(c.s / 'fixture_meta.json')['reason'] == reason
    else:
        assert len(c.logs()) == 1
    c.log.unlink(missing_ok=True)
    c.files.write_text(path+'\n')
    c.screen(1 if variant == 'symlink' else 99 if reason else 0, ident='check')
    if variant == 'symlink':
        assert c.cert().read_text() == 'failed\n'
        assert read(c.s / 'check_meta.json')['trigger'] == 'd'
    elif reason:
        assert not c.logs() and read(c.s / 'check_meta.json')['reason'] == reason
    else:
        c.verify()


def bounds_case(c):
    c.preflight()
    for i in range(2003):
        (c.root / f'entry{i}.txt').write_bytes(CANARY)
    c.files.write_text(str(c.root / 'entry*.txt')+'\n')
    c.env['SCREEN_MAX_CALLS'] = '1'
    line = c.screen(1)
    assert 'files=2004 hits=0 unscreened=2003 calls=1' in line, line
    assert len((c.s / 'fixture_prompt.screen_inventory').read_text().splitlines()) == 2000
    assert read(c.s / 'fixture_meta.json')['trigger'] == 'd'


def resolver_safety(c):
    c.env['SENSITIVE_POLICY'] = ''
    (c.root / 'linked').symlink_to(c.root, target_is_directory=True)
    cases = [('parent', '../never.txt', str(c.root)+'/../never.txt', 'parent-component'),
             ('dot', './source.txt', str(c.source), 'parent-component'),
             ('empty', 'nested//never.txt', str(c.root)+'/nested//never.txt', 'parent-component'),
             ('link', 'linked/source.txt', str(c.root / 'linked/source.txt'), 'symlink'),
             ('denied', 'denied/never.txt', str(c.root / 'denied/never.txt'), 'allow-list'),
             ('component', '.ssh/never.txt', str(c.root / '.ssh/never.txt'), 'allow-list'),
             ('outside', str(T / 'outside.txt'), str(T / 'outside.txt'), 'allow-list')]
    for ident, anchor, entry, reason in cases:
        allow = c.s / (ident+'_files.txt'); allow.write_text(entry+'\n')
        data = {'answers': [{'question': 'Invented question', 'status': 'found', 'claim': 'Invented claim',
                             'anchors': [{'path': anchor, 'line': 1, 'quote': 'Invented quote'}]}]}
        (c.s / (ident+'_local_stdout.json')).write_text(json.dumps(data))
        c.run('anchors', '--root', c.root, '--allow', allow, ident=ident, want=1)
        assert 'bad:'+reason in (c.s / (ident+'_local_anchors.txt')).read_text()
    assert not c.logs()


def arguments_case(c):
    c.preflight()
    denied = c.root / '.ssh/never.txt'
    options = [('summarise', ['--file', denied]), ('chat', ['--schema', denied]),
               ('embed', ['--stdin', denied]), ('rank', ['--query', denied, '--stdin', c.source]),
               ('anchors', ['--allow', denied, '--root', c.root]),
               ('anchors', ['--allow', c.files, '--root', denied]),
               ('screen', ['--input', denied, '--files', c.files, '--root', c.root]),
               ('screen', ['--input', c.input, '--files', denied, '--root', c.root]),
               ('screen', ['--input', c.input, '--files', c.files, '--root', c.root, '--policy', denied])]
    for i, (mode, args) in enumerate(options):
        c.run(mode, *args, ident='arg'+str(i), want=99)
        assert read(c.s / f'arg{i}_meta.json')['reason'] == 'denied component'
        assert not c.logs()


def glob_case(c):
    c.preflight()
    nested = c.root / 'docs/deeper'; nested.mkdir(parents=True)
    for p in [c.root / 'docs/a.md', nested / 'b.md']:
        p.write_bytes(CANARY)
    c.files.write_text(str(c.root / 'docs/**/*.md')+'\n')
    line = c.screen()
    assert 'files=3' in line
    c.verify()
    (nested / 'new.md').write_bytes(CANARY)
    c.verify('inventory-count')


def protocol_case(c):
    # Trace the authorization function without any filesystem access on denied
    # paths. islink is the only allowed operation before a verdict.
    from unittest.mock import patch
    spec = importlib.util.spec_from_file_location('lane', HERE / 'local_lane.py')
    lane = importlib.util.module_from_spec(spec); spec.loader.exec_module(lane)
    with patch.dict(os.environ, c.env, clear=True):
        surface = lane.ReadSurface(c.s)
    for value in [str(T / 'outside'), str(c.root / '.ssh/no'), str(c.root / 'denied/no'), str(c.root)+'/../no']:
        with patch.object(lane.Path, 'is_symlink', side_effect=AssertionError('unauthorised filesystem test')):
            try:
                surface.check(value)
            except lane.Refusal:
                pass
            else:
                raise AssertionError('unsafe path accepted')
    link = c.root / 'link'; link.symlink_to(c.root, target_is_directory=True)
    touched = []
    def islink(p):
        touched.append(p)
        return p == link
    with patch.object(lane.Path, 'is_symlink', islink):
        try:
            surface.check(str(link / 'beneath/file'))
        except lane.Refusal as e:
            assert str(e) == 'symlink component'
        else:
            raise AssertionError('symlink accepted')
    assert touched == [c.root, link]


def reference_case(c):
    schema = read(HERE / 'schemas/local-screen.schema.json')
    assert set(schema['properties']) == {'verdict','classes','findings'}
    assert schema['additionalProperties'] is False
    assert set(schema['properties']['findings']['items']['properties']) == {'kind','line','count'}
    assert 'excerpt' not in json.dumps(schema)
    doc = (HERE / 'local-lane.md').read_text()
    for phrase in ('The supervisor is a Claude session.', 'The pre-screen detects; it does not prevent.',
                   'Implementer, reviewer and assessor lanes that must read sensitive files have no local equivalent.',
                   'Output derived from a declared or detected sensitive source is unverified:',
                   'It does not detect hard links.', 'hooks/screen_guard.sh', 'session with no registered set',
                   'cert-grammar', 'register-member', 'trigger=<a-e>'):
        assert phrase in ' '.join(doc.split()), phrase
    assert 'sensitive routing not implemented' not in doc
    clause = "and, when `SENSITIVE_POLICY` is set, the sensitive policy's rows cover the inventory and the local lane with `screen` is available; otherwise stop"
    assert clause in (HERE.parent.parent / 'cycle-implement/reference/preflight.md').read_text()
    assert 'requires. When ' + clause[len('and, when '):] + '.' in (HERE / 'preflight.md').read_text()
    # Sourceability and no dispatch on sourcing.
    p = subprocess.run(['bash', '-c', 'source "$1"; declare -F sv_verify >/dev/null', 'check', str(HERE / 'screen_verify.sh')], capture_output=True)
    assert p.returncode == 0 and not p.stdout and not p.stderr


def schema_case(c):
    c.preflight()
    assert not HERE.is_relative_to(c.base)
    response = c.base / 'response.json'; response.write_text('{"answers": []}')
    c.env['STUB_RESPONSE'] = str(response)
    c.run('chat', '--schema', HERE / 'schemas/local-extract.schema.json')
    assert len(c.logs()) == 1
    c.log.unlink()
    for ident, mode, option, path in [
            ('other', 'chat', '--schema', HERE / 'local-lane.md'),
            ('file', 'summarise', '--file', HERE / 'schemas/local-extract.schema.json')]:
        c.run(mode, option, path, ident=ident, want=99)
        assert read(c.s / f'{ident}_meta.json')['reason'] == 'outside read roots'
        assert not c.logs()


def overlap_case(c, variant):
    if variant == 'bare':
        token, denied = 'docs', str(c.root / 'docs/private/**')
    elif variant == 'relative':
        token, denied = 'denied/x.txt', 'denied/'
    elif variant == 'ancestor':
        token, denied = 'private/nested/*.txt', str(c.root / 'private')
    else:
        token, denied = 'docs/public/*.md', str(c.root / 'docs/private/**')
    c.policy.write_text(f'hub pii {token}\n')
    c.rp.write_text(f'| `{denied}` | denied |\n')
    c.preflight(0 if variant == 'disjoint' else 99)
    if variant != 'disjoint':
        assert read(c.s / 'preflight_local_meta.json')['reason'] == f'policy row 1 token {token}'
        assert not c.logs()


def root_denial_case(c, where):
    scratch = c.base / 'scratch'; scratch.mkdir()
    c.env['CYCLE_SCRATCH_ROOT'] = str(scratch)
    c.preflight()
    c.rp.write_text('| `**/.claude/settings.local.json` | denied |\n')
    path = (scratch / 'worktree' if where == 'scratch' else c.s) / '.claude/settings.local.json'
    for mode, ident, args in [
            ('summarise', 'fixture', ['--file', path]),
            ('screen', 'check', ['--input', c.input, '--files', c.files, '--root', c.root])]:
        c.files.write_text(str(path)+'\n')
        c.run(mode, *args, ident=ident, want=99)
        assert read(c.s / f'{ident}_meta.json')['reason'] == 'denied path'
        assert not c.logs()


def inventory_error_case(c, variant):
    c.preflight()
    target = c.root / 'member'
    if variant == 'directory':
        target.mkdir()
    elif variant in {'symlink-prefix', 'symlink-literal'}:
        target.symlink_to(c.root, target_is_directory=True)
        target = target / ('*.txt' if variant == 'symlink-prefix' else 'source.txt')
    elif variant == 'symlink-candidate':
        (c.root / 'link.txt').symlink_to(c.source)
        target = c.root / '*.txt'
    elif variant == 'empty-glob':
        target = c.root / 'absent*.txt'
    c.files.write_text(str(target)+'\n')
    out = c.base / 'inventory'
    p = subprocess.run(['bash', str(HERE / 'screen_verify.sh'), 'inventory', str(c.files), str(out)], capture_output=True)
    assert p.returncode == (0 if variant == 'empty-glob' else 1)
    c.outputs.extend([p.stdout, p.stderr])
    line = c.screen(0 if variant == 'empty-glob' else 1, ident='fixture_screen1')
    if variant == 'empty-glob':
        assert ' clear ' in line
        c.verify()
        return
    assert ' blocked ' in line and 'unscreened=1' in line
    assert c.cert().read_text() == 'failed\n'
    assert read(c.s / 'fixture_screen1_meta.json')['trigger'] == 'd'
    # A syntactically clear cert cannot make the same invalid list verifiable.
    c.cert().write_text(' '.join(['clear', sha(c.input), c.files.name, sha(c.files),
                                sha(out), sha(c.policy), '-', '0'])+'\n')
    c.verify('inventory-hash')


def status_read_policy_case(c, policy):
    if not policy:
        c.env['SENSITIVE_POLICY'] = ''
    for i, value in enumerate([None, '', 'relative.md', str(c.base / 'absent'), str(c.rp)]):
        c.rp.write_text('| `broken | denied |\n')
        if value is None:
            c.env.pop('READ_POLICY', None)
        else:
            c.env['READ_POLICY'] = value
        ident = 'status'+str(i)
        c.run('status', ident=ident, want=99)
        assert read(c.s / f'{ident}_meta.json')['reason'] == 'read policy unavailable'
        assert not c.logs()


def rescreen_case(c, invalid):
    c.preflight()
    c.files.write_text(str(c.source)+'\n')
    c.screen(ident='fixture_screen1')
    assert not (c.s / 'fixture_exit').exists()
    c.source.write_bytes(CANARY+b' changed')
    c.verify('inventory-hash')
    if invalid:
        target = c.cert() if invalid.startswith('cert') else c.input.with_suffix('.screen_inventory')
        target.unlink()
        if invalid.endswith('link'):
            target.symlink_to(c.input)
        else:
            target.mkdir()
        c.log.unlink()
        c.screen(99, ident='fixture_screen2')
        assert not c.logs()
    else:
        c.screen(ident='fixture_screen2')
        c.verify()
        assert not (c.s / 'fixture_exit').exists()
        assert (c.s / 'fixture_screen1_exit').read_text() == '0\n'
        assert (c.s / 'fixture_screen2_exit').read_text() == '0\n'
        c.launch()


def checkout_case(c, variant):
    scratch = c.base / 'scratch'
    checkout = scratch / 'item/wt/hub'
    checkout.mkdir(parents=True)
    c.env['CYCLE_SCRATCH_ROOT'] = str(scratch)
    rel = 'data/people/x.csv'
    copy = checkout / rel
    canonical = c.root / rel
    for path in (copy, canonical):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(CANARY)
    root, source, repo = checkout, copy, ['--repo', 'hub']
    reason = None
    if variant in {'declared', 'multiple', 'outside-checkout'}:
        c.policy.write_text('hub pii data/people/**\n')
    if variant == 'canonical-register':
        (c.s / 'sensitive_register.tsv').write_text(f'{canonical}\tpii\tsource=detected\n')
    elif variant == 'checkout-register':
        (c.s / 'sensitive_register.tsv').write_text(f'{copy}\tpii\tsource=detected\n')
        source = canonical
    elif variant == 'no-repo':
        repo, reason = [], 'invalid repository'
    elif variant == 'unknown-repo':
        repo, reason = ['--repo', 'unknown'], 'invalid repository'
    elif variant == 'outside':
        root, reason = c.s, 'outside read roots'
    elif variant == 'scratch-itself':
        root, reason = scratch, 'outside read roots'
    elif variant == 'symlink':
        root = scratch / 'linked'
        root.symlink_to(checkout, target_is_directory=True)
        reason = 'symlink component'
    elif variant == 'missing':
        root, reason = scratch / 'missing', 'invalid repository'
    elif variant == 'file-root':
        root, reason = copy, 'invalid repository'
    elif variant == 'outside-checkout':
        source = scratch / rel
        source.parent.mkdir(parents=True)
        source.write_bytes(CANARY)
    roots = ['--root', root]
    if variant == 'multiple':
        second = scratch / 'other/wt/hub'
        source = second / rel
        source.parent.mkdir(parents=True)
        source.write_bytes(CANARY)
        roots += ['--root', second, '--root', c.root]
    files = source.parent / 'files.txt'
    files.write_text(str(source)+'\n')
    c.preflight()
    clear = variant == 'outside-checkout'
    line = c.run('screen', '--input', source, '--files', files, *roots, *repo,
                 want=99 if reason else 0 if clear else 1)
    if reason:
        assert read(c.s / 'fixture_meta.json')['reason'] == reason
        assert 'failed files=0 hits=0 unscreened=0 calls=0' in line
        assert not c.logs()
    elif clear:
        assert 'clear files=1 hits=0 unscreened=0 calls=1' in line
    else:
        assert 'blocked files=1 hits=1 unscreened=0 calls=0' in line
        assert not c.logs()
        row = (c.s / 'sensitive_register.tsv').read_text().splitlines()[-1].split('\t')
        assert row == [str(source), 'pii', 'source=declared', sha(source), 'screened_by=fixture']


failures = 0
cases = [(f'S-{n:02}', lambda c, n=n: screen_case(c,n)) for n in range(1,32)]
def launch_case(c):
    c.preflight()
    c.launch('cert-missing')
    c.screen(ident='fixture_screen1')
    c.launch()


cases += [('S-LAUNCH-RUN', launch_case)]
cases += [(f'SP-{n:02}', lambda c, n=n: policy_case(c,n)) for n in range(1,11)]
tokens = ['cert-missing','cert-not-clear','cert-grammar','input-hash','files-list-missing','files-list-hash','policy-hash','inventory-count','inventory-hash','inventory-cap','register-member','unrelated-register']
cases += [('SV-'+token, lambda c, token=token: verifier_case(c,token)) for token in tokens]
variants = ['parent','dot','empty','relative','outside','symlink','component','absolute-row','unanchored','trailing','except','unparseable','whitespace','unset','relative-policy','missing-policy','allowed','except-component']
cases += [(f'RS-{i:02}-{v}', lambda c,v=v: read_surface_case(c,v)) for i,v in enumerate(variants,1)]
cases += [('RS-resolver', resolver_safety), ('RS-arguments', arguments_case), ('RS-trace', protocol_case),
          ('S-entry-cap', bounds_case), ('SV-globstar', glob_case), ('REF-contract', reference_case)]
cases += [('RS-bundle-schema', schema_case)]
cases += [('SP-overlap-'+v, lambda c,v=v: overlap_case(c,v)) for v in ['bare','relative','ancestor','disjoint']]
cases += [('RS-root-'+v, lambda c,v=v: root_denial_case(c,v)) for v in ['scratch','set']]
cases += [('SV-entry-'+v, lambda c,v=v: inventory_error_case(c,v)) for v in
          ['directory','missing','symlink-candidate','symlink-prefix','symlink-literal','empty-glob']]
cases += [('S-status-read-policy-'+str(v), lambda c,v=v: status_read_policy_case(c,v)) for v in [False,True]]
cases += [('S-rescreen-'+str(v), lambda c,v=v: rescreen_case(c,v)) for v in
          ['', 'cert-link', 'inventory-link', 'cert-directory', 'inventory-directory']]
cases += [('S-checkout-'+v, lambda c,v=v: checkout_case(c,v)) for v in
          ['declared', 'canonical-register', 'checkout-register', 'no-repo', 'unknown-repo',
           'outside', 'scratch-itself', 'symlink', 'missing', 'file-root', 'multiple', 'outside-checkout']]
for name, test in cases:
    try:
        c = Case(name)
        test(c)
        c.containment()
        print('PASS '+name)
    except Exception as e:
        failures += 1
        print('FAIL '+name+': '+type(e).__name__+' '+str(e))
spec = importlib.util.spec_from_file_location('guard_corpus', HERE / 'fixtures/sensitive/guard_corpus.py')
guard_corpus = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard_corpus)
guard_total, guard_failures = guard_corpus.run(HERE, T)
failures += guard_failures
print(f'{len(cases) + guard_total} cases; {failures} failures; ' + ('CORPUS RED' if failures else 'ALL GREEN'))
sys.exit(bool(failures))
