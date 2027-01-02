"""Offline checks for the explicit-run interface."""
from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
import ctypes
import io
import inspect
import itertools
import json
import shlex
import shutil
import signal
import time
from pathlib import Path
from unittest.mock import patch
import os
import re
import subprocess
import sys
sys.dont_write_bytecode = True


MIRRORS = {
    'cycle-plan/reference/explicit-run.md',
    'cycle-plan/reference/preflight.md',
    'cycle-implement/reference/preflight.md',
    'cycle-plan/reference/tier-routing.md',
}
FLOOR_MARK = '<!-- router:floor -->'
LEGACY_MARK = '<!-- router:tier-legacy -->'


def wrapper_values(source, module, names):
    lines = source.splitlines()
    arguments = ' '.join(f'"${name}"' for name in names)
    if not lines or lines[-1] != f'exec "$CYCLE_PYTHON" -B "$(dirname "$0")/{module}.py" {arguments} "$@"':
        return None
    values = []
    for name in names:
        assignments = [line for line in lines[:-1] if re.search(rf'\b{name}\b', line)]
        if len(assignments) != 1:
            return None
        match = re.fullmatch(rf'{name}="([^"]+)"', assignments[0])
        if not match:
            return None
        values.append(match[1])
    return values


def prose_matches(documents, expected, floor, legacy):
    phrase = f'{FLOOR_MARK}{floor} or later. Tier routing also accepts exactly {LEGACY_MARK}{legacy}.'
    for path, body in documents.items():
        count = int(path in expected)
        if ('<!-- list:RUN_VALIDATED -->' in body or '<!-- list:ROUTER_VALIDATED -->' in body
                or any(body.count(text) != count for text in (phrase, FLOOR_MARK, LEGACY_MARK))):
            return False
    return expected <= documents.keys()


def check(case, passed):
    if not passed:
        raise AssertionError(case)
    print('ok', case)


def versions_group(here):
    explicit = (here / 'explicit_run.sh').read_text()
    run = wrapper_values(explicit, 'explicit_run', ['ROUTER_FLOOR'])
    tier_source = (here / 'tier_route.sh').read_text()
    tier_names = ['ROUTER_FLOOR', 'TIER_LEGACY']
    tier = wrapper_values(tier_source, 'tier_route', tier_names)
    check('X-VERSIONS-FLOOR', run == ['0.26.0'])
    check('X-VERSIONS-TIER', tier == [run[0], '0.22.1 0.22.2'])
    duplicate = 'ROUTER_FLOOR="1.0.0"\n' + explicit
    check('X-VERSIONS-DUPLICATE', wrapper_values(duplicate, 'explicit_run', ['ROUTER_FLOOR']) is None)

    for case, source in [
        ('EMPTY', ''),
        ('FINAL', explicit + 'true\n'),
        ('DEFAULT', ': "${ROUTER_FLOOR:=1.0.0}"\n' + explicit),
    ]:
        check('X-VERSIONS-NEG-' + case, wrapper_values(source, 'explicit_run', ['ROUTER_FLOOR']) is None)
    for name, value in zip(tier_names, tier):
        duplicate = f'{name}="{value}"\n' + tier_source
        check('X-VERSIONS-NEG-DUP-' + name, wrapper_values(duplicate, 'tier_route', tier_names) is None)

    skills = here.parents[1]
    docs = {path.relative_to(skills).as_posix(): path.read_text() for path in skills.rglob('*.md')}
    expected = MIRRORS
    if skills.parent.parent.name == 'plugins':
        docs['README.md'] = (skills.parent.parent.parent / 'README.md').read_text()
        expected = MIRRORS | {'README.md'}
    floor, legacy = tier[0], ' and '.join(tier[1].split())
    check('X-VERSIONS-MIRRORS', prose_matches(docs, expected, floor, legacy))
    extra = docs | {'unrelated.md': FLOOR_MARK}
    check('X-VERSIONS-MIRRORS-EXTRA', not prose_matches(extra, expected, floor, legacy))
    path = 'cycle-plan/reference/preflight.md'
    for case, old, new in [('STALE', floor, '0.24.1'), ('MARKER', FLOOR_MARK, '<!-- list:RUN_VALIDATED -->')]:
        changed = docs | {path: docs[path].replace(old, new)}
        check('X-VERSIONS-MIRRORS-' + case, not prose_matches(changed, expected, floor, legacy))


def wrapper_group(here, temp):
    stub = temp / 'stub'
    log = temp / 'argv'
    stub.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > argv\n')
    stub.chmod(0o700)
    scratch = temp / 'scratch'
    state = scratch / 'implementation-cycle' / 'set'
    context = state / 'hub_context.md'
    binding = f'CYCLE_PYTHON={stub}\n'
    heading = '## Bindings\n'

    def invoke(command='check', identifier='id1', **environment):
        return subprocess.run(
            [here / 'explicit_run.sh', command, state, identifier], cwd=temp,
            env={'PATH': os.defpath, 'CYCLE_SCRATCH_ROOT':str(scratch), **environment}, capture_output=True)

    def success(case, **environment):
        result = invoke(**environment)
        expected = ['-B', str(here / 'explicit_run.py'), '0.26.0', 'check', str(state), 'id1']
        check(case, result.returncode == 0 and log.read_text().splitlines() == expected)
        log.unlink()

    def refusal(case, why, command='check', identifier='id1', printed_id='id1'):
        before = set(temp.rglob('*'))
        result = invoke(command, identifier)
        status = ('check/unavailable ver=- exit=- ms=?' if command == 'check'
                  else 'reject/unavailable' if command == 'reject' else
                  'refused/wrapper cmd=launch' if command == 'launch' else 'refused/wrapper cmd=-')
        expected = f'RUN {printed_id} {status} why={why}\n'.encode()
        check(case, result.returncode == 99 and result.stdout == expected
              and not result.stderr and set(temp.rglob('*')) == before and not log.exists())

    success('X-WRAP-ENV', CYCLE_PYTHON=str(stub))
    refusal('X-WRAP-NOSET', 'set')
    refusal('X-WRAP-NOSET-LAUNCH', 'set', command='launch')
    refusal('X-WRAP-NOSET-UNKNOWN', 'set', command='unknown')
    refusal('X-WRAP-NOSET-REJECT', 'set', command='reject')
    refusal('X-WRAP-LONGID', 'set', identifier='a' * 33, printed_id='long')

    state.mkdir(parents=True)
    context.write_text('CYCLE_PYTHON=/nonexistent\n' + heading + binding)
    success('X-WRAP-BINDINGS')
    spec = scratch / 'spec-cycle'
    spec.mkdir()
    state = state.rename(spec / state.name)
    context = state / 'hub_context.md'
    success('X-WRAP-SPEC-BINDINGS')
    state = state.rename(scratch / 'implementation-cycle' / state.name)
    context = state / 'hub_context.md'
    noexec = temp / 'noexec'
    noexec.touch(mode=0o600)
    for case, content, why in [
        ('NOBLOCK', binding, 'set'),
        ('TWOBLOCKS', heading + binding + heading, 'set'),
        ('MISSING', heading + '## Next\n' + binding, 'bindings'),
        ('EMPTY', heading + 'CYCLE_PYTHON=\n', 'bindings'),
        ('DUP', heading + binding * 2, 'bindings'),
        ('RELATIVE', heading + 'CYCLE_PYTHON=./stub\n', 'bindings'),
        ('NOEXEC', heading + f'CYCLE_PYTHON={noexec}\n', 'bindings'),
    ]:
        context.write_text(content)
        refusal('X-WRAP-' + case, why)



HERE = Path(__file__).resolve().parents[2]
REAL = Path(__file__).resolve().parent/'real'
CASES = json.loads((REAL.parent/'cases.json').read_bytes())
MAP = json.loads((REAL/'pathmap.json').read_bytes())
sys.path.insert(0,str(HERE))
import explicit_run as run


def ok(name):
    print('ok',name,flush=True)


def script(home, **settings):
    (home/'script').write_text(json.dumps(settings))


class Set:
    def __init__(self, temp, name, kind='implementation-cycle'):
        self.home = temp/name
        self.scratch = self.home/'scratch'
        self.folder = self.scratch/kind/'example'
        self.folder.mkdir(parents=True)
        self.context = self.folder/'hub_context.md'
        self.hub = self.home/'hub'
        self.hub.mkdir()
        self.wt = self.scratch/'implementation-cycle/wt/project'
        self.wt.mkdir(parents=True)
        (self.folder/'repos.tsv').write_text(f'project\t{self.hub}\n')
        (self.folder/'state.md').write_text('# State\n')
        self.shim = self.home/'python'
        self.shim.write_text('#!/bin/sh\nexec '+shlex.join([sys.executable,'-B',str(REAL.parent/'stub_router.py'),str(self.home)])+' "$@"\n')
        self.shim.chmod(0o700)
        self.bind = dict(CYCLE_RUN_PYTHON=str(self.shim),CYCLE_RUN_CLASS='internal',CYCLE_RUN_LAUNCH='run',
                         CYCLE_HUB_ROOT=str(self.hub),CYCLE_SCRATCH_ROOT=str(self.scratch),
                         CYCLE_PYTHON=sys.executable,SENSITIVE_POLICY='')
        self.freeze()
        script(self.home)
        self.env = {'PATH':os.defpath,'CYCLE_PYTHON':sys.executable,'CYCLE_SCRATCH_ROOT':str(self.scratch)}

    def freeze(self):
        self.context.write_text('## Bindings\n'+''.join(f'{k}={v}\n' for k,v in self.bind.items()))

    def invoke(self, cmd, identifier='test', *opts, expect=None, wrapper=HERE/'explicit_run.sh'):
        result = subprocess.run([wrapper,cmd,self.folder,identifier,*opts],env=self.env,capture_output=True)
        value = result.stdout.decode().strip()
        if cmd == 'check' and ' why=contract ' not in value:
            assert 'tool=' not in value, value
        if expect is not None:
            assert result.returncode == expect,(cmd,value,result.stderr,expect)
        return value

    def calls(self):
        log = self.home/'calls'
        return [json.loads(l) for l in log.read_bytes().splitlines()] if log.exists() else []

    def assert_pre_call_refusal(self, cmd, opts, why):
        before, calls = tree(self.home), self.calls()
        assert self.invoke(cmd,'test',*opts,expect=99) == f'RUN test refused/wrapper cmd={cmd} why={why}'
        assert tree(self.home) == before and self.calls() == calls

    def client(self,id_,**kw):
        return run.Client(self.folder,id_,self.bind,run.RouterVersions('0.26.0'),**kw)

    def args(self,id_,role='primary',tier='medium',sandbox='read-only',wait='background'):
        where = self.wt if sandbox=='workspace-write' else self.hub
        (self.folder/(id_+'_prompt.md')).write_text('offline\n')
        return ['--role',role,'--tier',tier,'--sandbox',sandbox,'--wait',wait,'--workdir',str(where),'--out',id_+'.md']

    def checked(self):
        assert 'check/ok' in self.invoke('check','preflight',expect=0)
        return self


def local_result(fn,*args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = fn(*args)
    return code,out.getvalue().strip()


class Mapped(run.Accessor):
    def __init__(self, root, mapping, historical):
        self.historical = historical
        if historical:
            super().__init__(run.RouterVersions('0.23.0'), run.read_json(REAL/'run_configs_0.23.0.json'),
                             variants=(('0.23.0','codex-run/1'),))
        else:
            super().__init__()
        self.root = root
        self.mapping = mapping
        self.log = []

    def admission(self, req, receipt):
        if self.historical:
            if receipt['modelrouter_version'] == '0.23.0' and receipt['tool_version'] == '0.174.0':
                return dict(status='proved',source='fixture-0.23.0')
            return None
        return super().admission(req, receipt)

    def path(self, logical):
        p = self.mapping.get(str(logical),Path(logical))
        assert p.is_relative_to(self.root),p
        self.log.append(p)
        return p


def replay(temp,row,foreign=False,historical=True):
    info = MAP[row]
    temp.mkdir(parents=True,exist_ok=True)
    s = temp/'scratch/implementation-cycle'/row
    s.mkdir(parents=True)
    logical = info['artifact_root']
    argv = (REAL/row/'router.argv').read_bytes().decode().rstrip('\0').split('\0')
    assert argv[1:5] == ['-B','-P','-m','modelrouter']
    prompt = (REAL/'prompt49.md').read_bytes()
    req = run.build_request(argv[5:],prompt,dict(python=argv[0],state_dir=info['state_dir'],version='0.23.0'),'primary',row)
    line = (REAL/row/'router.stdout').read_bytes()
    mapping = {}
    for path,item in info['files'].items():
        data = (REAL/item['fixture']).read_bytes()
        assert run.digest(data) == item['sha256']
        copied = s/Path(path).name
        copied.write_bytes(data)
        mapping[path] = copied
    req['paths']['artifact_root'] = logical
    paths = req['paths']
    for key in ('receipt','output','exit_file','log'):
        if paths[key]:
            mapping.setdefault(paths[key],s/Path(paths[key]).name)
    if paths['log']:
        mapping[paths['log']+'.events'] = s/'events'
    if foreign:
        copied_argv=list(req['argv'])
        updates={k:str(s/Path(path).name) for k,path in paths.items() if path}
        updates.update(artifact_root=str(s),workdir=str(temp/'workdir'),prompt=str(s/'prompt49.md'))
        for key,value in updates.items():
            option='--'+key.replace('_','-')
            copied_argv[copied_argv.index(option)+1]=value
        req=run.build_request(copied_argv,prompt,dict(python=sys.executable,version='0.23.0',
                              state_dir=str(temp/'scratch/run-state')),'primary')
        logical = str(s)
        mapping = {}
    proc = s/(row+'_run_procexit.json')
    if not foreign:
        mapping[str(Path(logical)/proc.name)] = proc
    proc.write_bytes(run.canonical(dict(schema='run-procexit-1',source='capture-kit',
                                        exit=int((REAL/row/'router.exit').read_bytes()),signal=None)))
    return req,line,Mapped(temp,mapping,historical),s


def gate(row, s):
    model,tier = ('gpt-6-luna','low') if row=='k1' else ('gpt-6.2-astra','medium')
    cmd = ['bash',HERE/'gate.sh',s/(row+'_stdout.log'),'--sandbox','read-only','--workdir',MAP[row]['workdir'],
           '--model',model,'--tier',tier,'--exit',s/(row+'_exit'),'--output',s/(row+'_report.md')]
    if row=='k1':
        cmd.append('--probe')
    result = subprocess.run(cmd,capture_output=True)
    return result.returncode,result.stdout.decode().strip()


def real_group(temp):
    provenance = (REAL/'PROVENANCE.md').read_text()
    assert run.digest((REAL/'pathmap.json').read_bytes()) in provenance
    expected = {}
    for depth,name in [('a','X-REAL-ROOT-A'),('b/nested','X-REAL-ROOT-B')]:
        for row in ['c01','c04','k1']:
            req,line,acc,s = replay(temp/depth/row,row)
            v = run.verify_capture(req,line,acc)
            assert v['source']=='capture-kit' and v['step']==10 and v['verdict']==('failed' if row=='k1' else 'completed'),v
            assert v['admission'] == dict(status='proved',source='fixture-0.23.0')
            assert v['line']==expected.setdefault(row,v['line'])
            run.publish(s/(row+'_run_verdict.json'),v)
            if depth=='a' and row=='c01':
                assert gate(row,s)==(0,'PASS bwrap=0')
                ok('X-REAL-ROLE')
            if depth=='a' and row=='k1':
                saved = run.read_json(s/'k1_run_verdict.json')
                assert saved['process_exit'] == 5
                assert 'done/failed exit=5' in saved['line'] and 'cfg=77559055490b chk=FAIL bw=0' in saved['line']
                assert (saved['exit'],saved['outcome'],saved['child_exit'],saved['checks_failed'])==(3,'check_failed',0,['C10'])
                assert gate(row,s)==(1,'FAIL service tier dropped: 1')
                ok('X-REAL-CLICHECK')
                argv=list(req['argv'])
                argv[argv.index('--service-tier')+1]='priority'
                priority=run.build_request(argv,(REAL/'prompt49.md').read_bytes(),req['router'],req['role'])
                v=run.verify_capture(priority,line,acc)
                assert (v['verdict'],v['step'])==('invalid',5)
                ok('X-REAL-CLICHECK-TIER')
        ok(name)
    req,line,acc,s = replay(temp/'foreign','c01',True)
    v = run.verify_capture(req,line,acc)
    assert v['step']==6 and v['verdict']=='invalid' and all(p.is_relative_to(temp/'foreign') for p in acc.log)
    ok('X-REAL-FOREIGN')
    req,line,acc,s = replay(temp/'dropped','c01',historical=False)
    v = run.verify_capture(req,line,acc)
    assert (v['verdict'],v['step'])==('drift',5),v
    ok('X-REAL-DROPPED-0230')
    req,line,acc,s = replay(temp/'negative','c01')
    with patch.object(acc, 'admission', run.Accessor.admission.__get__(acc)):
        v = run.verify_capture(req,line,acc)
        assert (v['verdict'],v['exit']) == ('untrusted',5)
    ok('X-REAL-NO-FIXTURE-ADMISSION')
    v=run.verify_capture(req | {'data_class':'internal'},line,acc)
    assert (v['verdict'],v['step'])==('invalid',5)
    ok('X-REAL-CLASS')
    proc=s/'c01_run_procexit.json'
    proc.write_bytes(run.canonical(run.read_json(proc)|{'exit':1}))
    assert run.verify_capture(req,line,acc)['verdict']=='held' and not (s/'c01_run_verdict.json').exists()
    ok('X-REAL-PROCEXIT')
    for row,code in CASES['refusals'].items():
        req,line,acc,s = replay(temp/'refused'/row,row)
        v=run.verify_capture(req,line,acc)
        assert v['verdict']=='refused' and v['process_exit']==v['exit']==2 and f'ref={code} ' in v['line'],v
        if code == 'usage':
            assert v['admission'] is None and v['warnings'] == [] and v['line'].endswith(' adm=- warn=-')
        ok('X-REAL-'+row.upper())
    approval=run.digest((REAL/'run-approvals_throwaway_0.23.0.toml').read_bytes())
    assert approval=='5f047427cd94c18682559685384cf0c9e72441fcfcf80775c3e669cf4a7512cf'
    receipts=list(REAL.glob('*/*_receipt.json'))
    assert len(receipts)==4 and all(run.read_json(p)['approvals']['sha256']==approval for p in receipts)
    ok('X-APPROVALS-DIGEST')


def check_pinned_argv(receipt):
    argv=receipt['launch']['argv']
    f=receipt['config']['fields']
    chunks=[['exec'],['-a','never'],['--strict-config'],['-s',f['sandbox']],['-c','approval_policy="never"'],
            ['-c','tools.web_search=false'],['-c','mcp_servers={}'],['--color','never'],
            ['-c','service_tier="'+f['service_tier']+'"']]
    banned=['on-request','danger-full-access','--ignore-user-config','--skip-git-repo-check']
    def pinned(a):
        return all(any(a[i:i+len(c)]==c for i in range(len(a))) for c in chunks) and not set(banned).intersection(a)
    assert pinned(argv)
    for c in chunks:
        i=next(i for i in range(len(argv)) if argv[i:i+len(c)]==c)
        assert not pinned(argv[:i]+argv[i+len(c):])
    assert all(not pinned([*argv,b]) for b in banned)


def pins():
    for path, variant, tiers in [
            (HERE/'run_configs.json','codex-run/2',{'priority':12}),
            (REAL/'run_configs_0.23.0.json','codex-run/1',{'priority':12,'cli-check-unsupported':1})]:
        cfg = run.read_json(path)
        cells = cfg['cells']
        assert set(cfg) == {'schema','cells'} and cfg['schema'] == 'run-configs-2'
        assert len({entry['cell'] for entry in cells}) == sum(tiers.values())
        assert Counter(entry['cell'].split('/')[-1] for entry in cells) == tiers
        for entry in cells:
            assert entry['pins'] == 'codex-strict-1' and set(entry['variants']) == {variant}
            pin = entry['variants'][variant]
            f = pin['fields']
            assert pin['sha256'] == run.digest(run.canonical(f)) and pin['source']
            assert f['tool'] == 'codex' and f['web'] == 'none' and f['workdir_policy'] == 'caller'
            assert f['argv_template'] == variant and f['blocked_tools'] == []
            if variant == 'codex-run/2':
                assert f['tool_version'] == '0.178.0'
            assert entry['cell'] == '/'.join(f[k] for k in
                ('tool','model','effort','sandbox','workdir_policy','web','service_tier'))
    for row in ('c01','c04','k1'):
        receipt=run.read_json(REAL/row/(row+'_receipt.json'))
        check_pinned_argv(receipt)
    ok('X-PINS-ALL')


def series_cases(temp):
    req,line,access,folder = replay(temp/'series','c01',historical=False)
    result = json.loads(line)
    path = folder/'c01_receipt.json'
    captured = run.read_json(path)
    access.mapping[str(Path(req['paths']['log']).with_name('codex_cli_validated'))] = folder/'proof'
    proc = folder/'c01_run_procexit.json'
    current = '0.26.0'

    def check(router,template,version='0.178.0',status=None,extra=False,fields=None,
              result_changes=None,receipt_changes=None,refusal=None,model='gpt-6.3-astra'):
        argv = list(req['argv'])
        argv[argv.index('--model')+1] = model
        request = run.build_request(argv,(REAL/'prompt49.md').read_bytes(),req['router'] | {'version':router},req['role'])
        receipt = deepcopy(captured)
        receipt.update(modelrouter_version=router,tool_version=version,model=model,destination='codex/'+model)
        config = receipt['config']
        config['fields'].update(argv_template=template,tool_version=version,model=model)
        config['fields'].update(fields or {})
        config['sha256'] = run.digest(run.canonical(config['fields']))
        payload = result | dict(model=model,config_sha256=config['sha256'],tool_version=version)
        if status is not None:
            receipt['tool_admission'] = dict(status=status)
        if extra:
            receipt.update(future=True,plugins=['future'],warnings=['future-warning'])
            for key in ('switches','prompt','paths'):
                receipt[key]['future'] = True
            receipt['launch']['env_names'] = ['FUTURE']
            payload['future'] = True
        if refusal:
            receipt.update(outcome='refused',refusal=dict(code=refusal))
            payload.update(outcome='refused',refusal=refusal,exit_code=2)
            if refusal != 'codex-mcp-configured':
                payload.update(output=None,config_sha256=None)
        receipt.update(receipt_changes or {})
        path.write_bytes(run.canonical(receipt))
        payload['receipt'] = result['receipt'] | {'sha256':run.digest(path.read_bytes())}
        payload.update(result_changes or {})
        proc.write_bytes(run.canonical(run.read_json(proc) | {'exit':payload['exit_code']}))
        return run.verify_capture(request,run.canonical(payload),access)

    first,second = 'codex-run/1','codex-run/2'
    for router,template,version in (('0.24.1',first,'0.174.0'), ('0.24.1',first,'9.9.9'),
                                    ('0.24.1',first,'9.9.9-beta'), ('0.24.2',first,'0.174.0'),
                                    ('0.26.0rc1',second,'0.174.0')):
        verdict = check(router,template,version,status='proved')
        assert (verdict['verdict'],verdict['step']) == ('drift',5)
    assert check(current,first,status='proved')['verdict'] == 'untrusted'
    for status in (None,'unknown'):
        verdict = check(current,second,status=status)
        assert (verdict['verdict'],verdict['exit']) == ('untrusted',5)
    stray_version = '9.9.9'
    (folder/'proof').write_text(stray_version+'\n')
    assert check(current,second,stray_version)['verdict'] == 'untrusted'
    verdict = check(current,second,stray_version,status='untested')
    assert verdict['verdict'] == 'completed'
    assert verdict['admission'] == dict(status='untested',source='receipt')
    ok('X-SERIES-STRAY-PROOF')
    assert check(current,second,status='proved',model='gpt-6.2-astra')['verdict'] == 'untrusted'
    ok('X-SERIES-PREVIOUS-ASTRA')
    cell = access.cells[run.cell_name(req | {'model':'gpt-6.3-astra'})]['variants'][second]
    with patch.dict(cell,sha256='0'*64):
        assert check(current,second,status='proved')['verdict'] == 'untrusted'
        assert check(current,second,stray_version,status='proved')['verdict'] == 'completed'
    for key in cell['fields']:
        if key != 'tool_version':
            assert check(current,second,status='proved',fields={key: 'different'})['verdict'] == 'untrusted',key
    ok('X-SERIES-CELL-TRUST')
    for status in run.ADMISSION_STATES:
        verdict = check(current,second,status=status)
        assert verdict['verdict'] == 'completed' and verdict['admission'] == dict(status=status,source='receipt')
        ok('X-SERIES-'+status.upper())
    for value in (True,1.0):
        assert check(current,second,status='proved',fields={'v':value})['verdict'] == 'untrusted'
    for changes in (dict(result_changes=dict(config_sha256='0'*64)),
                    dict(result_changes=dict(tool_version='other')),
                    dict(fields=dict(tool_version='other')),
                    dict(receipt_changes=dict(prompt=dict(bytes=0,sha256='bad')))):
        assert check(current,second,status='proved',**changes)['verdict'] == 'invalid'
    verdict = check(current,second,'9.9.9-beta','admitted',extra=True)
    assert verdict['exit'] == 0 and verdict['warnings'] == ['future-warning']
    for refusal in ('codex-mcp-configured','contract-changed','version-not-validated'):
        verdict = check(current,second,status='untested',extra=True,refusal=refusal)
        assert verdict['admission'] == dict(status='untested',source='receipt')
        assert (verdict['verdict'],verdict['exit'],verdict['warnings']) == ('refused',2,['future-warning'])
        line = verdict['line']
        assert f'ref={refusal} ' in line and len(line.encode()) < 159
        if refusal == 'codex-mcp-configured':
            assert re.search(r' rcpt=(?:[0-9a-f]{12}|long) cfg=[0-9a-f]{12} ',line)
            assert re.search(r' adm=untested warn=(?:future-warning|\+1)$',line)
        else:
            assert line.endswith(' adm=untested warn=future-warning')
    for warnings in (None,'future-warning',['future-warning',1],['']):
        for refusal in (None,'contract-changed'):
            verdict = check(current,second,status='proved',receipt_changes={'warnings':warnings},refusal=refusal)
            assert (verdict['verdict'],verdict['step'],verdict['warnings']) == ('invalid',5,[])
            assert ' adm=- ' in verdict['line'] and len(verdict['line'].encode()) < 159
    warnings = ['future-warning'] * 20
    verdict = check(current,second,status='admitted',receipt_changes={'warnings':warnings})
    assert verdict['warnings'] == warnings and verdict['line'].endswith(' adm=admitted warn=+20')
    cfg = verdict['line'].split(' cfg=')[1].split()[0]
    base = verdict['line'].split(' adm=')[0].replace('RUN c01 ', 'RUN '+'x'*32+' ')
    line = run.admission_line(base.replace('ref=-','ref=contract-changed'),'completed',verdict['admission'],warnings)
    assert len(line.encode()) < 159 and 'RUN long ' in line and f' cfg={cfg} ' in line
    assert line.endswith(' adm=admitted warn=+20')
    line = run.admission_line(base.replace('ref=-','ref='+'x'*32),'completed',verdict['admission'],[])
    assert len(line.encode()) < 159 and line.endswith(' adm=admitted warn=-')
    ok('X-SERIES-TRUST-AND-COMPATIBILITY')


def tree(path):
    return {str(p.relative_to(path)):(p.lstat().st_mode,p.lstat().st_mtime_ns,
            run.digest(p.read_bytes()) if p.is_file() and not p.is_symlink() else None)
            for p in path.rglob('*')}


def confine(temp):
    for fallback in (False,True):
        s=Set(temp,'confinement'+str(fallback))
        original=s.folder
        if fallback:
            del s.env['CYCLE_PYTHON']
        for label,d in [('outside',s.home/'outside/implementation-cycle/name'),('deep',s.folder/'deep'),
                        ('kind',s.scratch/'other/name'),('link',s.scratch/'implementation-cycle/link'),
                        ('disagree',original),('mode',original)]:
            s.folder=d
            if label=='link':
                d.symlink_to(s.home/'outside/implementation-cycle/name')
            elif label=='disagree':
                s.bind['CYCLE_SCRATCH_ROOT']=str(s.home)
                s.freeze()
            elif label=='mode':
                s.bind['CYCLE_SCRATCH_ROOT']=str(s.scratch)
                s.freeze()
                d.parent.chmod(0o777)
            else:
                d.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(s.context,d/'hub_context.md')
            before=tree(s.home)
            for cmd,opts in [('check',[]),('launch',['--role','primary','--tier','medium','--sandbox','read-only',
                                        '--workdir',str(s.hub),'--out','result']),('wait',['--for','0']),('status',[]),('peek',[])]:
                line=s.invoke(cmd,'trial',*opts,expect=99)
                assert line==('RUN trial check/unavailable ver=- exit=- ms=? why=set' if cmd=='check'
                              else f'RUN trial refused/wrapper cmd={cmd} why=set'),(label,cmd,line)
            assert tree(s.home)==before and not s.calls()
        original.parent.chmod(0o755)
        del s.env['CYCLE_SCRATCH_ROOT']
        s.checked()
    ok('X-SET-CONFINE')


def set_spelling(temp):
    def check_ok(line):
        return re.fullmatch(r'RUN test[0-9]* check/ok ver=0\.26\.0 exit=0 ms=[0-9]+\nADMIT claude=1.2.3:proved:release codex=1.2.3:proved:release codexweb=yes ref=[0-9a-f]{12}', line) is not None

    def make_set(name, fallback):
        s = Set(temp, name + str(fallback))
        script(s.home,version='0.26.0')
        log = s.home / 'interpreter.log'
        if fallback:
            del s.env['CYCLE_PYTHON']
            shim = s.home / 'interpreter'
            log.touch()
            shim.write_text('#!/bin/sh\necho invoked >> ' + shlex.quote(str(log)) +
                            '\nexec ' + shlex.quote(sys.executable) + ' "$@"\n')
            shim.chmod(0o700)
            s.bind['CYCLE_PYTHON'] = str(shim)
            s.freeze()
        return s, log

    def assert_shim_unused(log):
        assert log.read_bytes() == b'', 'fallback interpreter ran'

    def refused(s, cmd, opts, wrapper):
        expected = ('check/unavailable ver=- exit=- ms=?' if cmd == 'check' else f'refused/wrapper cmd={cmd}')
        assert s.invoke(cmd, 'test', *opts, expect=99, wrapper=wrapper) == f'RUN test {expected} why=set'

    for fallback in (False, True):
        s, log = make_set('spelling', fallback)
        folder = s.folder
        canonical = str(folder)
        alias = s.home / 'alias'
        alias.symlink_to(folder)
        commands = [('check', []), ('launch', s.args('test')), ('wait', ['--for', '0']),
                    ('status', []), ('peek', [])]
        before = tree(s.home)
        for spelling in (canonical + '//', str(alias), os.path.relpath(folder), canonical + '/./',
                         f'{folder.parent}/./{folder.name}', f'{folder.parent}//{folder.name}'):
            s.folder = spelling
            for cmd, opts in commands:
                refused(s, cmd, opts, HERE / 'explicit_run.sh')
                if fallback:
                    assert_shim_unused(log)
                assert not s.calls() and tree(s.home) == before

        s, log = make_set('positive-spelling', fallback)
        folder = s.folder
        canonical = str(folder)
        slash_id, canonical_id = 'slash_trial', 'canonical_trial'
        slash_args = s.args(slash_id)
        canonical_args = s.args(canonical_id)
        s.folder = canonical + '/'
        assert check_ok(s.invoke('check', 'test0', expect=0))
        if fallback:
            assert log.read_text().splitlines() == ['invoked']
        s.folder = canonical
        assert check_ok(s.invoke('check', 'test1', expect=0))
        status = s.invoke('status', expect=23)
        peek = s.invoke('peek', expect=0)
        s.folder = canonical + '/'
        assert check_ok(s.invoke('check', 'test2', expect=0))
        assert s.invoke('status', expect=23) == status
        assert s.invoke('peek', expect=0) == peek
        assert 'done/completed' in s.invoke('launch', slash_id, *slash_args, expect=0)
        assert 'done/completed' in s.invoke('wait', slash_id, '--for', '0', expect=0)
        s.folder = canonical
        assert 'done/completed' in s.invoke('launch', canonical_id, *canonical_args, expect=0)

        expected = json.loads((folder / f'{canonical_id}_run_request.json').read_text())
        actual = json.loads((folder / f'{slash_id}_run_request.json').read_text())
        for request in (expected, actual):
            serialized = json.dumps(request)
            assert '//' not in serialized and '/"' not in serialized
        assert expected['id'] == canonical_id
        expected['id'] = slash_id
        replacements = {f'{folder.parent.name}/{canonical_id}': f'{folder.parent.name}/{slash_id}'}
        for fields, key, suffix in [(expected['prompt'], 'path', '_prompt.md'),
                                    (expected['paths'], 'output', '.md'),
                                    (expected['paths'], 'receipt', '_receipt.json'),
                                    (expected['paths'], 'exit_file', '_exit'),
                                    (expected['paths'], 'log', '_stdout.log')]:
            old = str(folder / (canonical_id + suffix))
            assert fields[key] == old
            replacements[old] = fields[key] = str(folder / (slash_id + suffix))
        expected['argv'] = [replacements.get(arg, arg) for arg in expected['argv']]
        assert actual == expected
    ok('X-SET-SPELLING')

    # Restore the strict fallback comparison in a temporary wrapper.
    wrapper = s.home / 'explicit_run.sh'
    source = (HERE / wrapper.name).read_text()
    wrapper.write_text(source.replace(' || $2 == "$set_path/"', ''))
    wrapper.chmod(0o700)
    client = s.home / 'explicit_run.py'
    client.symlink_to(HERE / client.name)
    s.folder = canonical
    assert check_ok(s.invoke('check', 'test3', expect=0, wrapper=wrapper))
    s.folder = canonical + '/'
    line = s.invoke('check', expect=99, wrapper=wrapper)
    assert line == 'RUN test check/unavailable ver=- exit=- ms=? why=set' and not check_ok(line)

    # Without the wrapper guard, the client still refuses but the shim records the handoff.
    guard = ' && [[ $2 == "$set_path" || $2 == "$set_path/" ]]'
    assert source.count(guard) == 1
    wrapper.write_text(source.replace(guard, ''))
    s.folder = canonical + '//'
    log.write_bytes(b'')
    refused(s, 'check', [], wrapper)
    try:
        assert_shim_unused(log)
    except AssertionError:
        assert log.read_text().splitlines() == ['invoked']
    else:
        raise AssertionError('missing wrapper guard went undetected')

    wrapper.write_text(source)
    client_source = client.read_text()
    client.unlink()
    comparison = "spelling in (resolved, resolved + '/')"
    assert client_source.count(comparison) == 1
    client.write_text(client_source.replace(comparison, 'resolved == spelling'))
    for dependency in ('run_configs.json', 'gate.sh', 'set_guard.py', 'run_log.py'):
        (client.parent / dependency).symlink_to(HERE / dependency)
    s.folder = canonical
    assert check_ok(s.invoke('check', 'test4', expect=0, wrapper=wrapper))
    s.folder = canonical + '/'
    log.write_bytes(b'')
    refused(s, 'check', [], wrapper)
    assert log.read_text().splitlines() == ['invoked']
    ok('X-SET-SPELLING-NEG')


def check_group(temp):
    s=Set(temp,'check')
    orig=s.folder
    def assert_check_refusal(why):
        before, calls = tree(s.home), s.calls()
        assert s.invoke('check',expect=99).endswith('why='+why)
        assert tree(s.home) == before and s.calls() == calls
    s.folder=s.folder/'missing'
    assert_check_refusal('set')
    s.folder=orig
    repo=s.folder/'repos.tsv'
    repo.rename(repo.with_suffix('.save'))
    assert_check_refusal('set')
    repo.with_suffix('.save').rename(repo)
    s.context.write_text('## Other\n')
    assert_check_refusal('set')
    s.freeze()
    for k in ('CYCLE_RUN_PYTHON','CYCLE_RUN_CLASS','CYCLE_RUN_LAUNCH'):
        value=s.bind.pop(k)
        s.freeze()
        assert_check_refusal('bindings')
        s.bind[k]=value
    s.bind['CYCLE_RUN_LAUNCH']='other'
    s.freeze()
    assert_check_refusal('bindings')
    assert not s.calls() and not (s.scratch/'run-state').exists()
    ok('X-CHECK-BINDINGS')
    s.bind['CYCLE_RUN_LAUNCH']='run'
    s.freeze()
    script(s.home,version='0.22.2')
    assert s.invoke('check',expect=99).endswith('why=version')
    ok('X-CHECK-UNLISTED')
    for version, displayed in [('0.23.0', '0.23.0'), ('0.24.0', '0.24.0'), ('0.24.1rc1', '0.24.1rc1'),
                               ('0.24.1', '0.24.1'), ('0.24.2', '0.24.2'), ('0.25.0rc1', '0.25.0rc1'),
                               ('0.25.0', '0.25.0'), ('0.26.0rc1', '0.26.0rc1'),
                               ('0.26.0.dev1', '-'), ('0.26.0+local', '-'), ('0.26.0.post1', '-'),
                               ('1!0.26.0', '-'), ('junk', '-')]:
        script(s.home, version=version)
        count = len(s.calls())
        line = s.invoke('check', expect=99)
        assert re.fullmatch(rf'RUN test check/unavailable ver={re.escape(displayed)} exit=0 ms=[0-9]+ why=version', line), line
        assert [c['argv'] for c in s.calls()[count:]] == [['--version']] and not (s.folder/'run_status.json').exists()
        ok('X-CHECK-REFUSED-' + version)
    for version in ('0.26.0', '0.27.0rc1', '1.0.0'):
        script(s.home, version=version)
        assert f'check/ok ver={version} exit=0 ' in s.invoke('check', version.replace('.', '_'), expect=0)
        (s.folder/'run_status.json').unlink()
        ok('X-CHECK-ACCEPTED-' + version)
    script(s.home,usage='{}\n')
    count = len(s.calls())
    assert s.invoke('check',expect=99).endswith('why=usage')
    assert [c['argv'] for c in s.calls()[count:]] == [['--version'], ['run']]
    ok('X-CHECK-USAGE')
    script(s.home,version='0.26.0')
    report_call = ['admissions','--json','--proof-dir',str(s.folder)]
    count = len(s.calls())
    def check_report(identifier):
        lines = s.invoke('check',identifier,expect=0).splitlines()
        path = s.client(identifier).file('admissions.json')
        assert path.stat().st_mode & 0o777 == 0o600
        assert len(lines) == 2 and 'check/ok ver=0.26.0 exit=0 ' in lines[0]
        assert lines[1] == ('ADMIT claude=1.2.3:proved:release codex=1.2.3:proved:release codexweb=yes ref='
                            + run.digest(path.read_bytes())[:12])
    check_report('fresh')
    assert [c['argv'] for c in s.calls()[count:]] == [['--version'], ['run'], report_call]
    assert (s.folder/'run_status.json').is_file()
    ok('X-CHECK-FRESH')
    count=len(s.calls())
    check_report('resume')
    assert [c['argv'] for c in s.calls()[count:]]==[['--version'], report_call]
    ok('X-CHECK-RESUME')
    saved = s.folder/'run_status.json'
    saved.write_bytes(run.canonical(run.read_json(saved) | {'modelrouter_version':'0.24.1'}))
    count = len(s.calls())
    assert s.invoke('check',expect=99).endswith('why=drift')
    assert [c['argv'] for c in s.calls()[count:]] == [['--version']]
    ok('X-CHECK-DRIFT')
    saved.write_bytes(run.canonical(run.read_json(saved) | {'modelrouter_version':'0.25.0'}))
    line = s.invoke('check',expect=99)
    assert line.startswith('RUN test check/unavailable ver=0.26.0 ') and line.endswith(' why=drift')
    s.assert_pre_call_refusal('launch',s.args('test'),'version')
    ok('X-CHECK-DRIFT-0250')


def admission_checks(temp):
    from synthetic_report import report
    for tools, mode, dest, holds in [
            ('codex',None,None,'codex'), ('claude',None,None,''),
            ('claude','off','claude-fetch',''), ('claude','on','codex-search',''),
            ('claude','on','claude-search','claude'), ('claude','on','claude-fetch','claude'),
            ('codex,claude','on','codex-search','codex'),
            ('codex,claude','on','claude-search','claude,codex')]:
        for contract in ('changed','unreadable'):
            for resume in (False,True):
                s = Set(temp,f'contract-{tools}-{mode}-{dest}-{contract}-{resume}')
                if mode:
                    s.bind.update(CYCLE_RESEARCH_MODE=mode,CYCLE_RESEARCH_DEST=dest)
                    s.freeze()
                if resume:
                    s.checked()
                r = report('0.26.0')
                for tool in tools.split(','):
                    data = r['tools'][tool]
                    data['contract_full']['status'] = contract
                    if contract == 'unreadable':
                        data['version'] = None
                raw = json.dumps(r, indent=2) + '\n'
                script(s.home, report_text=raw[:-1])
                first, second = s.invoke('check',expect=99 if holds else 0).splitlines()
                status = 'unavailable' if holds else 'ok'
                suffix = f' why=contract tool={holds}' if holds else ''
                assert re.fullmatch(rf'RUN test check/{status} ver=0\.26\.0 exit=0 ms=[0-9]+{suffix}', first), first
                assert s.client('test').file('admissions.json').read_bytes() == raw.encode()
                claude = r['tools']['claude']['version'] or '-'
                codex = r['tools']['codex']['version'] or '-'
                assert second == (f'ADMIT claude={claude}:proved:release codex={codex}:proved:release '
                                  f'codexweb=yes ref={run.digest(raw.encode())[:12]}')
                assert (s.folder/'run_status.json').exists() == (resume or not holds)
                if holds and not resume:
                    s.assert_pre_call_refusal('launch',s.args('test'),'version')
    s = Set(temp,'report-invalid')
    r = report('0.26.0')
    codex = r['tools']['codex']
    codex['contract_full']['status'] = 'changed'
    codex['entry_points']['run']['web-search']['fresh_dir']['decision'] = 'invalid'
    for i, settings in enumerate([dict(report_text=''),dict(report_text='{'),dict(report={}),
                                  dict(report=report('0.25.0')),dict(report_exit=1),
                                  dict(report=report('0.26.0') | {'schema':'bad'}),dict(report=r)]):
        script(s.home, **settings)
        output = s.invoke('check',str(i),expect=99)
        assert output.endswith('why=admissions') and '\n' not in output
    count = len(s.calls())
    assert s.invoke('check','0',expect=99).endswith('why=path') and len(s.calls()) == count
    s.bind.update(CYCLE_RESEARCH_MODE='on',CYCLE_RESEARCH_DEST='claude-search')
    s.freeze()
    r = report('0.26.0')
    r['tools']['claude']['entry_points']['run']['ro']['fresh_dir'].update(decision='refuse',status='untested',level=None)
    codex = r['tools']['codex']['entry_points']['run']
    codex['caller-ro']['proof_dir']['level'] = 'legacy-file'
    codex['web-search']['fresh_dir']['decision'] = 'refuse'
    script(s.home,report=r)
    assert 'ADMIT claude=1.2.3:untested codex=1.2.3:proved:legacy-file codexweb=no ' in s.invoke('check',expect=0)
    codex['caller-ro']['proof_dir'].update(status='admitted',level='offline')
    script(s.home,report=r)
    assert 'codex=1.2.3:admitted:offline' in s.invoke('check','skipped',expect=0)
    r = report('0.26.0')
    for tool, shape, directory in [('claude','ro','fresh_dir'), ('codex','caller-ro','proof_dir')]:
        data = r['tools'][tool]
        data['version'] = 'v' * 32
        data['entry_points']['run'][shape][directory].update(status='s' * 32, level='l' * 32)
    script(s.home,report=r)
    first, admit = s.invoke('check','long',expect=0).splitlines()
    assert first.startswith('RUN long check/ok ') and len(admit.encode()) < 160
    ref = run.digest(s.client('long').file('admissions.json').read_bytes())[:12]
    assert admit == f'ADMIT claude=long:long:long codex=long:long:long codexweb=yes ref={ref}'
    ok('X-ADMISSIONS')


def state_group(temp):
    s=Set(temp,'state')
    state=s.scratch/'run-state'
    assert s.invoke('peek',expect=0).startswith('RUN test peek/gone') and not state.exists()
    for k in ('MODELROUTER_STATE_DIR','PBAWRAPPER_STATE_DIR','MODELROUTER_TIER_POLICY','PBAWRAPPER_TIER_POLICY','CYCLE_ROUTER_POLICY'):
        s.env[k]='stale'
    s.checked()
    assert state.stat().st_mode & 0o777==0o700
    args=s.args('test')
    assert 'done/completed' in s.invoke('launch','test',*args,expect=0)
    c=s.client('test')
    c.file('verdict.json').unlink()
    c.file('procexit.json').unlink()
    for cmd,opts in [('status',[]),('wait',['--for','0'])]:
        assert 'held obs=22' in s.invoke(cmd,'test',*opts,expect=23)
    for call in s.calls():
        assert call['env']==dict(MODELROUTER_STATE_DIR=str(state),PBAWRAPPER_STATE_DIR='stale',
                                MODELROUTER_TIER_POLICY=None,PBAWRAPPER_TIER_POLICY='stale',CYCLE_ROUTER_POLICY='stale')
    ok('X-ENV-POPS')
    count=len(s.calls())
    req=c.load_request()
    req['router']['state_dir']+='-other'
    run.publish(c.file('request.json'),req,True)
    for cmd,opts in [('status',[]),('wait',['--for','0'])]:
        assert s.invoke(cmd,'test',*opts,expect=99).endswith('why=state')
    ok('X-STATE-RESUME')
    req['router']['state_dir']=str(state)
    run.publish(c.file('request.json'),req,True)
    newargs=s.args('fresh')
    shutil.rmtree(state/'cycle-log')
    state.rmdir()
    other=s.home/'other'
    other.mkdir(mode=0o700)
    state.symlink_to(other)
    for mode in ('link','wide'):
        if mode=='wide':
            state.unlink()
            state.mkdir()
            state.chmod(0o770)
        for cmd,id_,opts in [('status','test',[]),('wait','test',['--for','0']),('check','test',[]),('launch','fresh',newargs)]:
            assert s.invoke(cmd,id_,*opts,expect=99) == f'RUN {id_} refused/wrapper cmd={cmd} why=state'
        assert not list(other.iterdir()) and not list(state.iterdir())
    assert len(s.calls())==count
    state.chmod(0o700)
    if os.geteuid()==0:
        os.chown(state,65534,-1)
        try:
            assert s.invoke('check',expect=99) == 'RUN test refused/wrapper cmd=check why=state' and len(s.calls())==count
        finally:
            os.chown(state,0,-1)
    alias=s.home/'alias'
    alias.symlink_to(s.scratch)
    s.env['CYCLE_SCRATCH_ROOT']=str(alias)
    assert 'check/ok' in s.invoke('check','statecheck',expect=0)
    ok('X-STATE-LOCATION')
    count=len(s.calls())
    for target in (state,state/'nested',s.scratch):
        s.bind['CYCLE_HUB_ROOT']=str(target)
        s.freeze()
        assert s.invoke('check',expect=99) == 'RUN test refused/wrapper cmd=check why=state'
    s.bind['CYCLE_HUB_ROOT']=str(s.hub)
    s.freeze()
    (s.folder/'repos.tsv').write_text(f'project\t{state}\n')
    assert s.invoke('check',expect=99) == 'RUN test refused/wrapper cmd=check why=state'
    (s.folder/'repos.tsv').write_text(f'project\t{s.hub}\n')
    s.wt.rmdir()
    s.wt.symlink_to(state)
    assert s.invoke('check',expect=99) == 'RUN test refused/wrapper cmd=check why=state'
    assert len(s.calls())==count
    s.wt.unlink()
    s.wt.mkdir()
    for overlap in (s.folder,s.folder.parent):
        state.rmdir()
        state.symlink_to(overlap)
        assert s.invoke('check',expect=99) == 'RUN test refused/wrapper cmd=check why=state'
        state.unlink()
        state.mkdir(mode=0o700)
    req['workdir']=str(state/'inside')
    run.publish(c.file('request.json'),req,True)
    assert s.invoke('status',expect=99) == 'RUN test refused/wrapper cmd=status why=state'
    assert len(s.calls())==count
    ok('X-STATE-OVERLAP')


def dispatch(temp):
    saved = Set(temp,'saved-helper-low').checked()
    client = saved.client('old')
    args = saved.args('old','helper-read','low')
    parsed = run.parser().parse_args(['0.26.0','launch',str(saved.folder),'old',*args])
    # Restore only the pre-2.5.0 model choice while producing the saved request.
    with patch.object(run, 'role_model', return_value='gpt-6-luna'):
        assert local_result(client.launch,parsed)[0] == 0
    request = client.load_request()
    assert request['role'] == 'helper-read'
    assert request['cell'] == 'codex/gpt-6-luna/low/read-only/caller/none/priority'
    for cmd, opts in [('status', []), ('wait', ['--for','0'])]:
        client.file('verdict.json').unlink()  # Force verification from the saved capture.
        line = saved.invoke(cmd,'old',*opts,expect=0)
        assert 'done/completed' in line and 'cfg=65a9912ad663' in line
    saved.assert_pre_call_refusal('launch',saved.args('test','helper-read','low'),'role')
    ok('X-DISPATCH-SAVED-HELPER-LOW')

    s=Set(temp,'dispatch').checked()
    sys.path.insert(0, str(HERE.parents[1]/'cycle-checkpoint/reference/fixtures/claims'))
    from launch_case import claim_fixture
    for identifier in ('overlap', 'leftover'):
        args = s.args(identifier)
        record = s.client(identifier).file('launch.json')
        if identifier == 'overlap':
            args[-1] = record.name
        else:
            record.write_text('leftover record')
        assert 'done/completed' in s.invoke('launch', identifier, *args, expect=0)
        if identifier == 'leftover':
            assert record.read_text() == 'leftover record'
    claimed = Set(temp,'reserved').checked()
    claim_fixture(claimed.folder, claimed.env)
    args = claimed.args('test')
    record = claimed.client('test').file('launch.json')
    calls = claimed.calls()
    for output in (record.name, args[-1]):
        if output != record.name:
            record.write_text('leftover record')
        assert claimed.invoke('launch', 'test', *args[:-1], output, expect=99) == 'RUN test refused/wrapper cmd=launch why=path'
        assert claimed.calls() == calls and not claimed.client('test').file('request.json').exists()
    for n,(role,tier,sandbox,wait) in enumerate(CASES['dispatch']):
        id_=f'row{n}'
        args=s.args(id_,role,tier,sandbox,wait)
        assert 'done/completed' in s.invoke('launch',id_,*args,expect=0)
        req=s.client(id_).load_request()
        argv=s.calls()[-1]['argv']
        model=('gpt-6.3-astra' if role=='primary' else 'gpt-6.2-sol')
        assert argv==['run','--tool','codex','--model',model,'--effort',tier,'--sandbox',sandbox,'--workdir',
                      str(s.wt if sandbox=='workspace-write' else s.hub),'--service-tier',
                      'priority','--data-class','internal',
                      '--lifecycle','blocking' if wait=='foreground' else 'background','--id','implementation-cycle/'+id_,
                      '--prompt',str(s.folder/(id_+'_prompt.md')),'--output',str(s.folder/(id_+'.md')),
                      '--receipt',str(s.folder/(id_+'_receipt.json')),'--exit-file',str(s.folder/(id_+'_exit')),
                      '--log',str(s.folder/(id_+'_stdout.log')),'--artifact-root',str(s.folder)]==req['argv']
    new = Set(temp,'dispatch-admission')
    script(new.home,version='0.26.0')
    new.checked()
    for n,(role,tier,sandbox,wait) in enumerate(CASES['dispatch']):
        status = ('proved','untested','admitted')[n % 3]
        script(new.home,version='0.26.0',admission=status,warnings=['future-code'])
        id_ = f'row{n}'
        new.invoke('launch',id_,*new.args(id_,role,tier,sandbox,wait),expect=0)
        verdict = run.read_json(new.client(id_).file('verdict.json'))
        assert verdict['line'].split()[-2] == f'adm={status}'
        assert verdict['admission']['status'] == status and verdict['admission']['source'] == 'receipt'
        if status == 'admitted':
            assert verdict['admission']['admitted'] == ['fixture-flag']
        codes = {'proved':[], 'untested':['tool-version-untested'], 'admitted':['contract-admitted-locally']}
        assert verdict['warnings'] == [*codes[status],'future-code']
        if status == 'admitted':
            assert verdict['line'].endswith(' adm=admitted warn=+2')
            assert new.invoke('status',id_,expect=0) == verdict['line']
        receipt = run.read_json(Path(new.client(id_).load_request()['paths']['receipt']))
        argv = receipt['launch']['argv']
        if n == 0:
            check_pinned_argv(receipt)
        i = argv.index('tools.web_search=false')
        assert argv[i-1:i+3] == ['-c','tools.web_search=false','-c','web_search="disabled"']
    ok('X-ADMISSION-ROLES-AND-ARGV')
    count=len(s.calls())
    for n,(role,tier,box,wait,why) in enumerate(CASES['invalid_dispatch']):
        id_=f'bad{n}'
        args=s.args(id_,role,tier,box,wait)
        assert s.invoke('launch',id_,*args,expect=99)==f'RUN {id_} refused/wrapper cmd=launch why={why}'
        assert len(s.calls())==count and not s.client(id_).file('request.json').exists()
    args=s.args('duplicate')
    with s.context.open('a') as f:
        f.write(f'CYCLE_HUB_ROOT={s.hub}\n')
    before=tree(s.home)
    assert s.invoke('launch','duplicate',*args,expect=99)=='RUN duplicate refused/wrapper cmd=launch why=bindings'
    assert tree(s.home)==before and len(s.calls())==count
    s.freeze()
    ok('X-DISPATCH-DUPLICATE-BINDING')
    for val in ('public','synthetic'):
        s.bind['CYCLE_RUN_CLASS']=val
        s.freeze()
        assert s.invoke('launch','bad',*s.args('bad'),expect=99).endswith('why=class')
    s.bind['CYCLE_RUN_CLASS']='internal'
    s.freeze()
    s.env['SENSITIVE_POLICY']='required'
    assert s.invoke('launch','bad',*s.args('bad'),expect=99).endswith('why=screen')
    assert len(s.calls())==count and not s.client('bad').file('request.json').exists()
    empty=run.digest(b'')
    (s.folder/'files').write_bytes(b'')
    (s.folder/'preflight_local_meta.json').write_bytes(run.canonical(dict(policy_sha256=empty)))
    prompt=s.folder/'bad_prompt.md'
    prompt.with_suffix('.screen').write_text(f'clear {run.digest(prompt.read_bytes())} files {empty} {empty} {empty} - 0\n')
    assert 'done/completed' in s.invoke('launch','bad',*s.args('bad'),expect=0)
    ok('X-DISPATCH-TABLE')
    opts={action.dest for sub in next(a.choices for a in run.parser()._actions if a.dest=='command').values() for action in sub._actions}
    assert opts=={'help','id','folder','role','tier','sandbox','workdir','out','wait','seconds','why','since','list'}
    commands=next(a.choices for a in run.parser()._actions if a.dest=='command')
    assert {a.dest for a in commands['reject']._actions}=={'help','folder','id','why'}
    assert {a.dest for a in commands['failures']._actions}=={'help','folder','since','list'}
    assert set(commands)=={'admissions','check','launch','status','peek','wait','reject','failures'}
    help_=s.invoke('launch','id','--help',expect=0)
    assert all(x not in help_ for x in ('--data-class','--accessor','--pause','--configurations','verify_capture'))
    envkeys=set(re.findall(r"os\.getenv\('([^']+)'",(HERE/'explicit_run.py').read_text()))
    assert envkeys=={'SENSITIVE_POLICY','CYCLE_SCRATCH_ROOT'}
    ok('X-VERIFY-NO-ENTRY')


def research_config(dest):
    req=run.build_request(run.research_argv(dest,60,[]),b'',{},'research')
    fields=run.read_json(REAL/'c01/c01_receipt.json')['config']['fields']
    fields.update({k:req[k] for k in ('tool','model','effort','sandbox','web','service_tier')})
    fields['workdir_policy']='throwaway'
    if req['tool'] == 'codex':
        fields['tool_version']='0.178.0'
    variant = 'codex-run/2' if req['tool'] == 'codex' else 'claude'
    fields['argv_template'] = 'claude-run-events/1' if variant == 'claude' else variant
    return {'cells':[dict(cell=req['cell'],variants={variant:dict(fields=fields,sha256=run.digest(run.canonical(fields)))})]}


def research(temp):
    s=Set(temp,'research').checked()
    base=s.folder/'research'
    base.mkdir(mode=0o700)
    (base/'rq1a1_prompt.md').write_text('offline\n')
    client=s.client('rq1a1')
    for dest in ('codex-search','claude-search','claude-fetch'):
        argv=run.research_argv(dest,60,[])
        expected = ('gpt-6.2-sol', 'medium') if dest == 'codex-search' else ('claude-haiku-5-5', 'low')
        assert (run.options(argv)['model'], run.options(argv)['effort']) == expected
        assert run.options(argv)['data_class']=='public' and argv.count('--data-class')==1
        try:
            client.launch_research(dest,60)
        except run.Refusal as e:
            assert str(e)=='trust'
        else:
            raise AssertionError(dest)
        assert not (base/'rq1a1').exists() and len(s.calls())==3
    ok('X-DISPATCH-RESEARCH-CLASS')
    ok('X-ADM-NOCELL')
    cfg=research_config('codex-search')
    client=s.client('rq1a1',configurations=cfg)
    add=s.folder/'commission_addendum_1.md'
    add.write_text('approved\n')
    proof=base/'codex_risk.ok'
    for stale in (False,True):
        if stale:
            proof.write_bytes(run.canonical(dict(file=add.name,sha256=run.digest(add.read_bytes()))))
            add.write_text('amended\n')
        try:
            client.launch_research('codex-search',60)
        except run.Refusal as e:
            assert str(e)=='risk'
        else:
            raise AssertionError('risk')
        assert len(s.calls())==3 and not (base/'rq1a1').exists()
    ok('X-ADM-CODEX-RISK')
    proof.write_bytes(run.canonical(dict(file=add.name,sha256=run.digest(add.read_bytes()))))
    code,line=local_result(client.launch_research,'codex-search',60)
    assert code==0 and 'done/completed' in line and len(s.calls())==4
    assert 'done/completed' in s.invoke('launch','test',*s.args('test'),expect=0)
    ok('X-ADM-OK')


def completed(s):
    s.checked()
    line=s.invoke('launch','test',*s.args('test'),expect=0)
    assert 'done/completed' in line,line
    return s.client('test'),line.splitlines()


def replay_cases(temp):
    for case in ('FINAL','RC1','REQUEST-MISMATCH','LEGACY','210-COMPLETED','210-REFUSED','UNKNOWN'):
        s = Set(temp,'replay-'+case)
        args = s.args('test')
        client = s.client('test')
        if case in ('RC1','REQUEST-MISMATCH'):
            # Produce a consistent saved completion through the stub and the older floor.
            script(s.home,version='0.26.0rc1')
            client = run.Client(s.folder,'test',s.bind,run.RouterVersions('0.26.0rc1'))
        if case == '210-REFUSED':
            script(s.home,refusal='usage',exit=2)
        parsed = run.parser().parse_args(['0.26.0','launch',str(s.folder),'test',*args])
        assert local_result(client.check)[0] == 0
        assert local_result(client.launch,parsed)[0] == (2 if case == '210-REFUSED' else 0)
        path = client.file('verdict.json')
        verdict = run.read_json(path)
        if case == '210-REFUSED':
            assert verdict['verdict'] == 'refused' and verdict['exit'] == 2
        else:
            assert verdict['verdict'] == 'completed' and verdict['admission']['source'] == 'receipt'
        if case == 'REQUEST-MISMATCH':
            request = client.load_request()
            request['router']['version'] = '0.26.0'
            client.file('request.json').write_bytes(run.canonical(request))
        elif case in ('210-COMPLETED','210-REFUSED'):
            del verdict['admission'], verdict['warnings']
            verdict['line'] = verdict['line'].partition(' adm=')[0]
            path.write_bytes(run.canonical(verdict))
        elif case in ('LEGACY','UNKNOWN'):
            if case == 'LEGACY':
                verdict['admission'] = dict(status='proved',source='derived-0.24')
            else:
                verdict['admission']['status'] = 'unknown'
            path.write_bytes(run.canonical(verdict))
        # A result that changed adds its line to the log. Nothing else may change.
        unlogged = lambda: {k:v for k,v in tree(s.home).items() if not k.endswith('/cycle-log/runs')}
        before = unlogged()
        if case != '210-REFUSED':
            report = subprocess.check_output([HERE/'explicit_run.sh','admissions',s.folder],env=s.env,text=True)
            if case == 'FINAL':
                assert report.splitlines() == ['ADMISSIONS runs=1 proved=1 untested=0 admitted=0 other=0']
            else:
                assert report.splitlines() == ['ADMISSIONS runs=1 proved=0 untested=0 admitted=0 other=1',
                                               'NOT-PROVED test unreadable -']
        replay_exit = verdict['exit'] if case in ('FINAL','210-REFUSED') else 5
        for cmd,opts in [('status',[]),('wait',['--for','0']),('launch',args)]:
            line = s.invoke(cmd,'test',*opts,expect=replay_exit)
            if case == 'FINAL':
                assert line == verdict['line']
            elif case == '210-REFUSED':
                assert line == verdict['line'] + ' adm=- warn=-'
            else:
                assert line.startswith('RUN test done/untrusted ') and ' adm=unreadable ' in line
            assert before == unlogged() and not client.file('quarantine.json').exists()
            if case in ('LEGACY','RC1'):
                ok('X-REPLAY-'+case+'-'+cmd.upper())
        if case not in ('LEGACY','RC1'):
            ok('X-REPLAY-'+case)


def tamper(temp):
    req,line,acc,s=replay(temp/'tamper','c01')
    data=json.loads(line)
    rp=s/'c01_receipt.json'
    receipt=run.read_json(rp)
    original=rp.read_bytes()
    def verify(payload,changed=None,request=None):
        rp.write_bytes(original if changed is None else run.canonical(changed))
        if changed is not None:
            payload=deepcopy(payload)
            payload['receipt']['sha256']=run.digest(rp.read_bytes())
        return run.verify_capture(request or req,run.canonical(payload) if isinstance(payload,dict) else payload,acc)
    request = req | {'router': req['router'] | {'version': '0.26.0rc1'}}
    verdict = verify(data, receipt | {'modelrouter_version': '0.26.0rc01'}, request)
    assert (verdict['verdict'], verdict['step']) == ('drift', 5)
    ok('X-TAMPER-ROUTER-VERSION-DRIFT')
    for suffix,payload in [('KIND',data|{'kind':'wrong'}),('STRING',data|{'schema':'1'}),
                   ('BOOL',data|{'schema':True}),('MISSING',{k:v for k,v in data.items() if k!='schema'}),
                   ('SECOND',line+line),('2049',line[:-1].ljust(2048)+b'\n')]:
        assert verify(payload)['verdict']=='invalid'
        ok('X-TAMPER-'+suffix)
    assert verify(data,receipt|{'run_id':'different'})['step']==4
    ok('X-TAMPER-RUNID')
    for key,path,content in [('OUTPUT',s/'c01_report.md',b'bad'),('RECEIPT',rp,original+b' '),
                             ('EXIT',s/'c01_exit',b'5\n')]:
        rp.write_bytes(original)
        orig=path.read_bytes()
        path.write_bytes(content)
        v=run.verify_capture(req,line,acc)
        assert v['verdict']=='invalid' and v['step']==(4 if key=='RECEIPT' else 7)
        path.write_bytes(orig)
        ok('X-TAMPER-'+key)
    r=deepcopy(receipt)
    r['config']['fields']['tool_version']='1.0.0'
    assert verify(data,r)['step']==8
    ok('X-TAMPER-CONFIG')
    def resign(r):
        d=run.digest(run.canonical(r['config']['fields']))
        r['config']['sha256']=d
        return verify(data|{'config_sha256':d,'tool_version':r['tool_version']},r)
    r['tool_version']='1.0.0'
    assert resign(r)['verdict']=='untrusted'
    ok('X-TRUST-FIXTURE-VERSION')
    r['tool_version'] = r['config']['fields']['tool_version'] = receipt['tool_version']
    r['config']['fields']['endpoint']='foreign'
    assert resign(r)['verdict']=='untrusted'
    ok('X-TRUST-UNKNOWN')
    assert verify(data,receipt|{'tool_version_after':'0.199.0'})['verdict']=='invalid'
    ok('X-TRUST-CHANGED-VERSION')

    req,line,acc,folder=replay(temp/'tamper-k1','k1')
    payload=json.loads(line)
    assert (payload['exit_code'],payload['child_exit'])==(5,0)
    for case,child,exit_file,step,verdict in [
            ('EXIT-CODE',0,5,7,'invalid'), ('CHILD-NULL',None,0,7,'invalid'),
            ('CHILD-NULL-OK',None,5,10,'failed')]:
        (folder/'k1_exit').write_text(f'{exit_file}\n')
        v=run.verify_capture(req,run.canonical(payload|{'child_exit':child}),acc)
        assert (v['step'],v['verdict'])==(step,verdict)
        ok('X-TAMPER-'+case)


def republish(temp):
    for case,key in [('UNCHANGED',None),('CHANGED-OUTPUT','output'),('CHANGED-RECEIPT','receipt'),
                     ('CHANGED-EXIT','exit'),('MISSING-OUTPUT','output'),('CHANGED-LOG','log'),
                     ('CHANGED-EVENTS','events'),('LATE-EVENTS','events')]:
        s=Set(temp,'res'+case)
        script(s.home,events=case=='CHANGED-EVENTS')
        c,lines=completed(s)
        p=c.file('verdict.json')
        saved=p.read_bytes()
        ev=json.loads(saved)['evidence']
        assert set(ev)=={'output','exit','receipt','log','events'} and all(v['state'] in ('present','absent') for v in ev.values())
        if case=='LATE-EVENTS':
            assert ev['events']['state']=='absent'
        count=len(s.calls())
        if key is None:
            for cmd,opts in [('status',[]),('wait',['--for','1']),('launch',s.args('test'))]:
                assert s.invoke(cmd,'test',*opts,expect=0)==lines[-1]
            ok('X-RESUME')
        else:
            paths=c.load_request()['paths']
            dest=Path(paths['log']+'.events' if key=='events' else paths['exit_file' if key=='exit' else key])
            if case=='CHANGED-LOG':
                original=dest.read_bytes()
                dest.write_bytes(bytes([original[0]^1])+original[1:])
            elif case=='MISSING-OUTPUT':
                dest.unlink()
            else:
                dest.write_bytes(b'{"changed":true}\n')
            if case=='CHANGED-OUTPUT':
                cmd=['bash',HERE/'gate.sh',paths['log'],'--sandbox','read-only','--model','gpt-6.3-astra',
                    '--workdir',MAP['c01']['workdir'],'--tier','medium','--exit',paths['exit_file'],'--output',paths['output']]
                assert subprocess.check_output(cmd)==b'PASS bwrap=0\n'
            expect=f'RUN test quarantined why={key} was=completed'
            if case=='CHANGED-LOG':
                replay=[('launch',s.args('test')),('status',[]),('wait',['--for','1'])]
                for restored in (False,True):
                    if restored:
                        dest.write_bytes(original)
                    for cmd,opts in replay:
                        assert s.invoke(cmd,'test',*opts,expect=4)==expect
                assert sum(call['argv'][:2]==['run','--tool'] for call in s.calls())==1
            assert local_result(c.reconcile)==(4,expect)
            before=c.file('quarantine.json').stat().st_mtime_ns
            assert local_result(c.reconcile)==(4,expect) and c.file('quarantine.json').stat().st_mtime_ns==before
        assert p.read_bytes()==saved and len(s.calls())==count
        ok('X-RES-'+case)


def observers(temp):
    for i in range(1,6):
        row=f'o{i}'
        s=Set(temp,'obs'+row)
        c,_=completed(s)
        c.file('verdict.json').unlink()
        c.file('procexit.json').unlink()
        c.file('result.json').unlink()
        req=c.load_request()
        rec=Path(req['paths']['receipt'])
        for p in (rec,Path(str(rec)+'.run'),Path(req['paths']['exit_file'])):
            if i<3:
                p.unlink()
            else:
                src='c04_exit' if p.name.endswith('_exit') else 'c04_receipt.json'+('.run' if p.suffix=='.run' else '')
                shutil.copyfile(REAL/'c04'/src,p)
        raw=(REAL/row/'router.stdout').read_bytes()
        status=int((REAL/row/'router.exit').read_bytes())
        assert json.loads(raw)['state']==('not-found' if i==1 else 'lost' if i==2 else 'finished')
        script(s.home,observer=raw.decode(),obs=status)
        assert f'held obs={status}' in s.invoke('status',expect=23)
        assert run.read_json(c.file('observed.json'))['observer'].encode()==raw and not c.file('verdict.json').exists()
    ok('X-REAL-OBS')


def all_states(temp):
    from concurrent.futures import ThreadPoolExecutor
    baseline=Set(temp,'baseline')
    client,_=completed(baseline)
    req=client.load_request()
    def exercise(params):
        n,la,su,bits,pid=params
        s=Set(temp,'matrix'+str(n))
        c=s.client('test')
        r=deepcopy(req)
        r['router']['state_dir']=str(c.state)
        r['paths']={k:str(s.folder if k=='artifact_root' else s.folder/Path(p).name) for k,p in r['paths'].items()}
        run.publish(c.file('request.json'),r)
        receipt=Path(r['paths']['receipt'])
        paths=[c.file('procexit.json'),c.file('result.json'),Path(str(receipt)+'.run'),receipt,Path(r['paths']['exit_file'])]
        for enabled,path in zip(bits,paths):
            if enabled:
                shutil.copyfile(baseline.folder/path.name,path)
        for key in ('output','log'):
            shutil.copyfile(req['paths'][key],r['paths'][key])
        if la:
            run.publish(c.file('spawn.json'),pid)
        if su:
            rr=run.read_json(paths[2])
            run.publish(paths[2],rr|{'supervisor':pid},True)
        state='running' if la or su else 'done/completed' if all(bits) else 'held'
        pre=tree(s.home)
        peek=s.invoke('peek',expect=0)
        exp='live' if la or su else 'settled' if bits[1] or bits[3] else 'gone'
        task='alive' if la or su else 'gone' if bits[2] else '-'
        flags=' '.join(f"{key}={'y' if present else 'n'}" for key,present in
                      zip(('line','rec','rcpt','exit','pub'),(*bits[1:],False)))
        assert peek==f'RUN test peek/{exp} task={task} '+flags and tree(s.home)==pre and not s.calls()
        code={'running':20,'held':23,'done/completed':0}[state]
        answer=s.invoke('status',expect=code)
        assert answer.startswith('RUN test '+state+' ') and len(answer.splitlines())==1 and c.file('verdict.json').exists()==(code==0),answer
        prefix=run.read_json(paths[2]).get('run_id','-')[:12]
        if code:
            suffix=' ref=- adm=- warn=-' if state=='held' else ''
            assert answer==f'RUN test {state} obs=22 run={prefix}'+suffix
        else:
            assert answer==run.read_json(c.file('verdict.json'))['line']
        return state
    with subprocess.Popen(['sleep','120']) as child:
        try:
            pid=run.identity(child.pid)
            params=[(la,su,bits,pid) for la,su in itertools.product([False,True],repeat=2)
                    for bits in itertools.product([False,True],repeat=5) if not su or bits[2]]
            with ThreadPoolExecutor(max_workers=8) as pool:
                counts=Counter(pool.map(exercise,[(n,*row) for n,row in enumerate(params)]))
            assert counts=={'running':64,'held':31,'done/completed':1},counts
        finally:
            child.terminate()
    ok('X-REC-ALL-STATES')
    ok('X-PEEK-READONLY')


def evidence_cases(temp):
    s=Set(temp,'conditions')
    c,_=completed(s)
    c.file('verdict.json').unlink()
    req=c.load_request()
    def held(obs):
        line=s.invoke('status',expect=23)
        assert f'held obs={obs} ' in line and not c.file('verdict.json').exists(),line
        return line
    proc=run.read_json(c.file('procexit.json'))
    for bad in [dict(exit=3),dict(exit=None,signal=15)]:
        run.publish(c.file('procexit.json'),proc|bad,True)
        held(22)
    ok('X-REC-EXIT-MISMATCH')
    raw=c.file('result.json').read_bytes()
    c.file('result.json').write_bytes(raw.rstrip(b'\n'))
    script(s.home,obs=0)
    held(0)
    ok('X-REC-INCOMPLETE-LINE')
    c.file('result.json').write_bytes(raw)
    run.publish(c.file('procexit.json'),proc,True)
    count=len(s.calls())
    for content in (None,b'{unreadable'):
        f=c.file('request.json')
        f.unlink(missing_ok=True)
        if content:
            f.write_bytes(content)
        held('-')
        with subprocess.Popen(['sleep','10']) as child:
            try:
                run.publish(c.file('spawn.json'),run.identity(child.pid),True)
                assert 'running obs=-' in s.invoke('status',expect=20)
            finally:
                child.terminate()
    assert len(s.calls())==count
    ok('X-REC-MISSING-REQUEST')
    run.publish(c.file('request.json'),req,True)
    ex=Path(req['paths']['exit_file'])
    ex.unlink()
    held(0)
    rec=Path(req['paths']['receipt'])
    orig=rec.read_bytes()
    run.publish(rec,run.read_json(rec)|dict(error={'code':'exit-file-unwritable'}),True)
    held(0)
    ok('X-REC-EXIT-NEVER')
    rec.write_bytes(orig)
    script(s.home,obs=20,observer='{"state":"running"}\n')
    held(20)
    ok('X-REC-HOLD-CONFLICT')
    ex.write_text('0\n')
    assert 'done/completed' in s.invoke('status',expect=0)
    ok('X-REC-HOLD-CLEARS')
    c.file('verdict.json').unlink()
    c.file('result.json').unlink()
    rec.unlink()
    script(s.home,obs=21)
    held(21)
    ok('X-REC-BOTH-GONE')
    record=Path(str(rec)+'.run')
    rr=run.read_json(record)
    with subprocess.Popen(['sleep','10']) as child:
        try:
            run.publish(record,rr|dict(supervisor=run.identity(child.pid)),True)
            for _ in range(2):
                assert 'running obs=21' in s.invoke('status',expect=20)
        finally:
            child.terminate()
    ok('X-REC-SUPERVISOR-ONLY')
    record.unlink()
    script(s.home,obs=22)
    c.file('spawn.json').write_text('{broken')
    for _ in range(2):
        held(22)
    s.assert_pre_call_refusal('launch',s.args('test'),'path')
    ok('X-REC-HOLD-IDENTITY')
    s.assert_pre_call_refusal('wait',['--for','-1'],'wait')
    ok('X-WAIT-NEGATIVE')
    c.file('spawn.json').unlink()
    assert 'run=-' in held(22)
    c.file('request.json').unlink()
    count=len(s.calls())
    held('-')
    assert len(s.calls())==count
    ok('X-REC-GONE')
    for failure in (False,True):
        s=Set(temp,'ref'+str(failure)).checked()
        args=s.args('test')
        script(s.home,refusal='usage',exit=1 if failure else 2)
        if failure:
            assert 'held obs=22 run=- ref=usage' in s.invoke('launch','test',*args,expect=23)
            assert not s.client('test').file('verdict.json').exists()
            assert len([c for c in s.calls() if c['argv'][:2]==['run','--tool']])==1
            ok('X-REC-REFUSED-PUBLICATION-FAILURE')
        else:
            line=s.invoke('launch','test',*args,expect=2)
            assert 'done/refused exit=2 ref=usage' in line
            count=len(s.calls())
            assert s.invoke('status',expect=2)==line and len(s.calls())==count
            ok('X-REC-REFUSED-NORECORD')


def until(predicate):
    deadline=time.monotonic()+12
    while not predicate():
        if time.monotonic()>deadline:
            raise AssertionError('timed out waiting for controlled process')
        time.sleep(.02)


def post_dispatch(temp):
    for case in ('PROCEXIT-FAIL','OBSERVED-FAIL','REPOS-CHANGE'):
        s=Set(temp,'post'+case).checked()
        c=s.client('test')
        args=s.args('test')
        script(s.home,before_record=True,refusal='usage',exit=1)
        with subprocess.Popen([HERE/'explicit_run.sh','launch',s.folder,'test',*args],
                              env=s.env,stdout=subprocess.PIPE) as wrapper:
            try:
                until((s.home/'before_record.ready').exists)
                if case=='REPOS-CHANGE':
                    (s.folder/'repos.tsv').write_text(f'project\t{s.scratch}\n')
                else:
                    # An existing directory rejects both link and replace publication.
                    target='procexit.json' if case=='PROCEXIT-FAIL' else 'observed.json'
                    c.file(target).mkdir()
            finally:
                (s.home/'before_record.release').touch()
            out=wrapper.communicate(timeout=10)[0].decode().splitlines()
        obs='22' if case=='OBSERVED-FAIL' else '-'
        ref='-' if case=='PROCEXIT-FAIL' else 'usage'
        assert wrapper.returncode==23 and out==[f'RUN test held obs={obs} run=- ref={ref} adm=- warn=-'],out
        assert sum(x['argv'][:2]==['run','status'] for x in s.calls())==int(obs=='22')
        assert not c.file('verdict.json').exists()
        if case=='REPOS-CHANGE':
            assert run.read_json(c.file('observed.json'))['observer'] is None
        else:
            assert not c.file('observed.json').is_file()
        ok('X-POST-'+case)

    for case in ('BINDINGS','REPOS'):
        s=Set(temp,'live-observer-'+case)
        c,_=completed(s)
        c.file('verdict.json').unlink()
        c.file('procexit.json').unlink()
        receipt=Path(c.load_request()['paths']['receipt'])
        prefix=run.read_json(Path(str(receipt)+'.run'))['run_id'][:12]
        if case=='BINDINGS':
            s.shim.chmod(0o600)
        else:
            (s.folder/'repos.tsv').write_text('malformed row\n')
        with subprocess.Popen(['sleep','30']) as child:
            try:
                run.publish(c.file('spawn.json'),run.identity(child.pid),replace=True)
                calls=s.calls()
                for live in (True,False):
                    if not live:
                        child.terminate()
                        child.wait()
                    code=20 if live else 23
                    expected=(f'RUN test running obs=- run={prefix}' if live else
                              f'RUN test held obs=- run={prefix} ref=- adm=- warn=-')
                    for cmd,opts in [('status',[]),('wait',['--for','0'])]:
                        args=[cmd,str(s.folder),'test',*opts]
                        before=tree(s.home)
                        start=time.monotonic()
                        assert s.invoke(cmd,'test',*opts,expect=code)==expected
                        assert s.calls()==calls and not c.file('verdict.json').exists()
                        if live:
                            assert tree(s.home)==before
                        else:
                            assert time.monotonic()-start>=2
                            assert run.read_json(c.file('observed.json'))['observer'] is None
                            c.file('observed.json').unlink()
                        if case=='BINDINGS':
                            before=tree(s.home)
                            start=time.monotonic()
                            with (patch.object(sys,'argv',['explicit_run.py','0.26.0',*args]),
                                  patch.dict(os.environ,s.env,clear=True),
                                  patch.object(run,'Accessor',side_effect=OSError('config unreadable'))):
                                assert local_result(run.main)==(code,expected)
                            assert live or time.monotonic()-start>=2
                            assert s.calls()==calls and tree(s.home)==before
            finally:
                if child.poll() is None:
                    child.terminate()
        ok('X-LIVE-OBSERVER-'+case)

    s=Set(temp,'observer-timing')
    c,_=completed(s)
    s.shim.chmod(0o600)
    args=s.args('test')
    req=c.load_request()
    req['router']['state_dir']+='-different'
    run.publish(c.file('request.json'),req,replace=True)
    before,calls=tree(s.home),s.calls()
    prefix=run.read_json(Path(req['paths']['receipt']+'.run'))['run_id'][:12]
    held=f'RUN test held obs=- run={prefix} ref=- adm=- warn=-'
    running=f'RUN test running obs=- run={prefix}'
    start=time.monotonic()
    assert s.invoke('launch','test',*args,expect=23)==held and time.monotonic()-start>=2
    assert s.calls()==calls and tree(s.home)==before
    ok('X-LIVE-OBSERVER-LAUNCHSTATE')

    req['router']['state_dir']=str(c.state)
    run.publish(c.file('request.json'),req,replace=True)
    c.file('verdict.json').unlink()
    c.file('procexit.json').unlink()
    start=time.monotonic()
    assert s.invoke('status',expect=23)==held and time.monotonic()-start>=2
    assert run.read_json(c.file('observed.json'))['observer'] is None
    c.file('observed.json').unlink()
    sleep=time.sleep
    with subprocess.Popen(['sleep','30']) as child:
        try:
            def publish_during_sleep(seconds):
                run.publish(c.file('spawn.json'),run.identity(child.pid),replace=True)
                sleep(seconds)
            for presnap in (False,True):
                c.file('spawn.json').unlink(missing_ok=True)
                start=time.monotonic()
                with (patch.object(run.time,'sleep',side_effect=publish_during_sleep),
                      patch.dict(os.environ,s.env,clear=True),
                      patch.object(sys,'argv',['explicit_run.py','0.26.0','status',str(s.folder),'test'])):
                    if presnap:
                        with patch.object(run,'Accessor',side_effect=OSError('config unreadable')):
                            assert local_result(run.main)==(20,running)
                    else:
                        assert local_result(run.main)==(20,running)
                assert time.monotonic()-start>=2 and s.calls()==calls
                assert not c.file('observed.json').exists() and not c.file('verdict.json').exists()
                ok('X-LIVE-OBSERVER-'+('PRESNAP' if presnap else 'CONFIRM'))

            before=tree(s.home)
            start=time.monotonic()
            with (patch.object(run,'read_identities',wraps=run.read_identities) as readings,
                  patch.dict(os.environ,s.env,clear=True),
                  patch.object(sys,'argv',['explicit_run.py','0.26.0','wait',str(s.folder),'test','--for','2'])):
                assert local_result(run.main)==(20,running)
            assert readings.call_count>=3 and time.monotonic()-start>=2
            assert s.calls()==calls and tree(s.home)==before
            ok('X-LIVE-OBSERVER-WAIT')

            def end_child_during_wait(seconds):
                if child.poll() is None:
                    child.terminate()
                    child.wait()
                sleep(seconds)

            read_identities=run.read_identities
            dead_readings=[]
            def record_reading(*args):
                result=read_identities(*args)
                if not result[0]:
                    dead_readings.append(time.monotonic())
                return result

            argv=['explicit_run.py','0.26.0','wait',str(s.folder),'test','--for','2']
            with (patch.dict(os.environ,s.env,clear=True), patch.object(sys,'argv',argv),
                  patch.object(run,'Accessor',side_effect=OSError('config unreadable')),
                  patch.object(run,'read_identities',side_effect=record_reading) as readings):
                start=time.monotonic()
                assert local_result(run.main)==(20,running)
                assert time.monotonic()-start>=2 and readings.call_count>=3
                assert s.calls()==calls and tree(s.home)==before

                with patch.object(run.time,'sleep',side_effect=end_child_during_wait):
                    assert local_result(run.main)==(23,held)
                assert len(dead_readings)==2 and dead_readings[1]-dead_readings[0]>=2
                assert s.calls()==calls and tree(s.home)==before
            ok('X-LIVE-OBSERVER-PRESNAP-WAIT')
        finally:
            child.terminate()

    s=Set(temp,'no-output').checked()
    script(s.home,no_output=True)
    line=s.invoke('launch','test',*s.args('test'),expect=3)
    v=run.read_json(s.client('test').file('verdict.json'))
    assert 'done/failed exit=3 ' in line and v['step']==10 and v['child_exit']==3
    assert v['evidence']['output']==dict(path=str(s.folder/'test.md'),state='absent')
    c=s.client('test')
    req=c.load_request()
    receipt=Path(req['paths']['receipt'])
    raw=run.read_json(receipt)
    run.publish(receipt,raw|{'output':{}},True)
    data=run.read_json(c.file('result.json'))
    data['receipt']['sha256']=run.digest(receipt.read_bytes())
    mismatch=run.verify_capture(req,run.canonical(data),c.access)
    assert (mismatch['verdict'],mismatch['step'])==('invalid',6)
    ok('X-REC-NO-OUTPUT')

    s=Set(temp,'stderr-descendant').checked()
    script(s.home,malformed_record=True,hold_stderr=True)
    try:
        with subprocess.Popen([HERE/'explicit_run.sh','launch',s.folder,'test',*s.args('test')],
                              env=s.env,stdout=subprocess.PIPE) as wrapper:
            until((s.home/'hold_stderr.ready').exists)
            try:
                out=wrapper.communicate(timeout=5)[0]
            finally:
                (s.home/'hold_stderr.release').touch()
        assert wrapper.returncode==0 and b'done/completed' in out
        assert run.read_json(s.client('test').file('procexit.json'))['exit']==0
    finally:
        (s.home/'hold_stderr.release').touch()
    ok('X-REC-MALFORMED-RECORD')
    ok('X-REC-DRAIN-DETACHED')


def supervisor(temp):
    # Adopt and reap only the orphaned launch children of this corpus process.
    assert ctypes.CDLL(None).prctl(36,1,0,0,0)==0
    for case,phase,lost,refusal in [('WRAPPER-PRE-V3','before_record',True,False),
             ('WRAPPER-POST-V3','after_record',True,False),('WRAPPER-LOST-REFUSED','before_record',True,True),
             ('WRAPPER-LOST-FINISHED','after_record',True,False),('PRE-V3','before_record',False,False),
             ('RECEIPT-FIRST','before_exit',False,False)]:
        s=Set(temp,'sup'+case).checked()
        c=s.client('test')
        args=s.args('test')
        obs={'before_record':22,'after_record':20,'before_exit':0}[phase]
        script(s.home,**{phase:True},obs=obs,stderr_bytes=70000,refusal='usage' if refusal else None)
        wrapper=subprocess.Popen([HERE/'explicit_run.sh','launch',s.folder,'test',*args],env=s.env,stdout=subprocess.PIPE)
        child=None
        try:
            until(lambda:(s.home/(phase+'.ready')).exists())
            child=run.read_json(c.file('spawn.json'))['pid']
            if lost:
                wrapper.kill()
                wrapper.wait()
            assert f'running obs={obs}' in s.invoke('status',expect=20)
            if case=='PRE-V3':
                assert 'running obs=22 run=-' in s.invoke('wait','test','--for','2',expect=20)
            (s.home/(phase+'.release')).touch()
            if lost:
                os.waitpid(child,0)
                child=None
                script(s.home,obs=0)
                for _ in range(2):
                    line=s.invoke('status',expect=23)
                    assert 'held obs=0' in line and not c.file('verdict.json').exists()
                    if refusal:
                        assert 'ref=usage' in line and run.read_json(c.file('observed.json'))['refusal']=='usage'
                s.assert_pre_call_refusal('launch',args,'path')
                assert not c.file('procexit.json').exists()
            else:
                out=wrapper.communicate(timeout=10)[0].decode().splitlines()
                assert wrapper.returncode==0 and 'started run=' in out[0] and s.invoke('status',expect=0)==out[-1]
            if not refusal:
                until(lambda:c.file('err.log').stat().st_size==65536)
            assert sum(call['argv'][:2]==['run','--tool'] for call in s.calls())==1
            ok('X-REC-'+case)
        finally:
            (s.home/(phase+'.release')).touch(exist_ok=True)
            if wrapper.poll() is None:
                wrapper.wait(timeout=10)
            if lost and child:
                os.waitpid(child,0)
            wrapper.stdout.close()
    for case in ['PRE-SPAWN-HOLD','CONFIRM','NO-EXEC']:
        s=Set(temp,'pause'+case).checked()
        args=s.args('test')
        c=s.client('test')
        release=s.home/'release'
        def pause():
            (s.home/'paused').write_text(str(os.getpid()))
            until(release.exists)
            if case=='NO-EXEC':
                raise RuntimeError('stop before exec')
        script(s.home,after_record=True,obs=20)
        read,write=os.pipe()
        helper=os.fork()
        if helper==0:
            os.close(read)
            os.dup2(write,1)
            os.close(write)
            try:
                parsed=run.parser().parse_args(['0.26.0','launch',str(s.folder),'test',*args])
                rc=s.client('test',pause=pause).launch(parsed)
            finally:
                os._exit(locals().get('rc',98))
        os.close(write)
        until(lambda:(s.home/'paused').exists() and (s.home/'paused').stat().st_size)
        child=int((s.home/'paused').read_text())
        if case=='NO-EXEC':
            release.touch()
            _,status=os.waitpid(helper,0)
            assert os.waitstatus_to_exitcode(status)==23 and run.read_json(c.file('procexit.json'))['exit']==126
            assert not c.file('spawn.json').exists() and len([x for x in s.calls() if x['argv'][:2]==['run','--tool']])==0
        else:
            os.kill(helper,signal.SIGKILL)
            os.waitpid(helper,0)
            if case=='PRE-SPAWN-HOLD':
                for _ in range(2):
                    begin=time.monotonic()
                    assert 'held' in s.invoke('status',expect=23) and time.monotonic()-begin>=2
                s.assert_pre_call_refusal('launch',args,'path')
                assert not c.file('spawn.json').exists() and not c.file('verdict.json').exists()
                assert sum(x['argv'][:2]==['run','--tool'] for x in s.calls())==0
                release.touch()
            else:
                count=len(s.calls())
                reading=subprocess.Popen([HERE/'explicit_run.sh','status',s.folder,'test'],env=s.env,stdout=subprocess.PIPE)
                until(lambda:len(s.calls())>count)
                release.touch()
                assert b'running' in reading.communicate(timeout=8)[0] and reading.returncode==20
            until(lambda:(s.home/'after_record.ready').exists())
            assert 'running' in s.invoke('status',expect=20)
            (s.home/'after_record.release').touch()
            os.waitpid(child,0)
            assert 'held' in s.invoke('status',expect=23) and not c.file('verdict.json').exists()
            assert sum(x['argv'][:2]==['run','--tool'] for x in s.calls())==1
        os.close(read)
        ok('X-REC-'+case)


def ledger(temp):
    s=Set(temp,'ledger')
    status=s.invoke('check','preflight_check',expect=0).splitlines()
    c,done=completed(s)
    peek=s.invoke('peek',expect=0)
    refuse=s.invoke('launch','other',*s.args('other','no-role'),expect=99)
    Path(c.load_request()['paths']['output']).unlink()
    quarantine=s.invoke('status',expect=4)
    lines=[*status,*done,peek,refuse,quarantine,s.invoke('status','missing',expect=23)]
    with subprocess.Popen(['sleep','10']) as child:
        try:
            run.publish(s.client('live').file('spawn.json'),run.identity(child.pid))
            lines.append(s.invoke('status','live',expect=20))
        finally:
            child.terminate()
    (s.folder/'state.md').write_text('## RESUME\n\n## LEDGER\n')
    for row in ('c01','k1','n2'):
        req,raw,access,_=replay(temp/'line-fixtures'/row,row)
        v=run.verify_capture(req,raw,access)
        lines.append(v['line'])
        if row=='c01':
            lines.append(run.verify_capture(req | {'data_class':'different'},raw,access)['line'])
            lines.append(run.verify_capture(req | {'router': req['router'] | {'version':'0.0.1'}},raw,access)['line'])
            access.cells.clear()
            lines.append(run.verify_capture(req,raw,access)['line'])
    script(s.home,version='0.23.1')
    lines.append(s.invoke('check',expect=99))
    for line in lines:
        assert len(line.encode())<160
        result=subprocess.run(['bash',HERE.parents[1]/'cycle-checkpoint/reference/checkpoint.sh','ledger',s.folder,line],
                              capture_output=True,env=s.env)
        assert result.returncode==0 and (s.folder/'state.md').read_text().splitlines()[-1]==line,(result.stderr,result.stdout)
    before = tree(s.folder),s.calls()
    def report():
        return subprocess.check_output([HERE/'explicit_run.sh','admissions',s.folder],env=s.env,text=True).splitlines()
    assert report() == ['ADMISSIONS runs=1 proved=0 untested=0 admitted=0 other=1',
                        'NOT-PROVED test quarantined -']
    assert before == (tree(s.folder),s.calls())
    research = s.folder/'research/rq1a1'
    research.mkdir(parents=True)
    cli = s.folder/'clicheck/clicheck1a'
    cli.mkdir(parents=True)
    def verdict(directory,id_,status,codes,name='completed'):
        run.publish(directory/(id_+'_run_verdict.json'),dict(verdict=name,admission=dict(status=status,source='receipt'),
                    warnings=codes))
    verdict(research,'rq1a1','untested',['a'*60,'b'*70,'c'*30],'refused')
    verdict(cli,'clicheck1a','proved',[])
    run.publish(s.folder/'legacy_run_verdict.json',dict(verdict='completed',
                admission=dict(status='proved',source='derived-0.24'),warnings=[]))
    script(s.home,admission='admitted',level='offline')
    assert 'done/completed' in s.invoke('launch','allowed',*s.args('allowed'),expect=0)
    (s.folder/'pending_run_request.json').touch()
    (s.folder/'corrupt_run_verdict.json').write_text('{')
    (s.folder/'unreadable_run_verdict.json').symlink_to(s.home/'missing')
    run.publish(s.folder/'usage_run_verdict.json', dict(verdict='refused', admission=None, warnings=[]))
    before = tree(s.folder),s.calls()
    lines = report()
    assert before == (tree(s.folder),s.calls())
    assert lines == ['ADMISSIONS runs=8 proved=0 untested=1 admitted=1 other=6',
                     'NOT-PROVED allowed admitted contract-admitted-locally level=offline',
                     'NOT-PROVED corrupt unreadable -', 'NOT-PROVED legacy unreadable -', 'NOT-PROVED pending pending -',
                     'NOT-PROVED test quarantined -', 'NOT-PROVED unreadable unreadable -',
                     'NOT-PROVED usage other - verdict=refused',
                     'NOT-PROVED rq1a1 untested '+'a'*60+',+2 verdict=refused']
    assert all(len(line.encode())<160 for line in lines)
    ok('X-ADMISSIONS-NO-CLICHECK')
    ok('X-ADMISSIONS-READ-ONLY')
    ok('X-LINES')


def profile_cases(temp):
    from profile_row import bindings

    python = 'python=' + sys.executable
    role = 'class=internal'
    row = python + ' ' + role
    empty = dict(CYCLE_RUN_PYTHON='', CYCLE_RUN_CLASS='', CYCLE_RUN_LAUNCH='')
    for name, text, token in [
        ('XP-DIRECT-ERROR', row + ' launch=direct', 'launch=direct'),
        ('XP-CLASS-REQUIRED', python, 'class='),
        ('XP-PYTHON-REQUIRED', role, 'python='),
        ('XP-PUBLIC', python + ' class=public', 'class=public'),
        ('XP-SYNTHETIC', python + ' class=synthetic', 'class=synthetic'),
    ]:
        check(name, bindings(text) == (empty, token))
    check('XP-ROW-REQUIRED', all(bindings(text) == (empty, 'Explicit run')
                                 for text in (None, 'off', 'off ' + row)))
    private = temp / 'non-executable'
    private.touch(mode=0o600)
    bad = ['bare', 'other=1', 'launch=', 'launch=other', 'python=relative',
           'python=/~/bin', 'python=' + str(temp), 'python=' + str(private),
           'python=' + str(temp / 'absent'), 'class=A', 'class=' + 'a' * 65]
    check('XP-INVALID', all(bindings(token) == (empty, token) for token in bad))
    check('XP-DUPLICATE', all(bindings(row + ' launch=run ' + token) == (empty, token)
                              for token in (python, role, 'launch=run')))
    longest = 'a' + '_.0' * 21
    expected = dict(CYCLE_RUN_PYTHON=sys.executable, CYCLE_RUN_CLASS=longest, CYCLE_RUN_LAUNCH='run')
    check('XP-RUN-ACCEPTED', all(bindings(text) == (expected, None) for text in
                                 (f'class={longest} {python}', f'{python} launch=run class={longest}')))


# Literal instruction anchors, in required order, including the pre-set CLI
# item where present, the creation/freeze, the check, baseline and first probe.
CHECK = '"$PLAN_REF/explicit_run.sh" check "$S" runcheck<k>'
REVIEW_MAP = 'on a fresh set write `$S/repos.tsv` and ledger its hash'
ORDER = {
    'cycle-plan/reference/preflight.md': ('2. `command -v codex', '4. Prepare fresh plan/NEXT branches (verify recorded branches on resume',
        'and repository map as hub-context.md requires.', 'At set creation,', CHECK,
        '5. Baseline', '6. Read probe:'),
    'cycle-implement/reference/preflight.md': ('4. `codex --version`', '6. `mkdir $S`',
        '7. Verify/reuse', '`hub_context.md` and `repos.tsv`', CHECK, '8. Baseline:', '9. Read probe:'),
    'cycle-review/SKILL.md': ('4. `<V> =', '`state.md` with the shared `## RESUME` schema',
        REVIEW_MAP, 'verify the ledgered `repos.tsv` hash instead',
        'ends with its frozen `## Bindings` block', CHECK, '## 2. Evidence pack', 'Launch one evidence batch'),
}
STATE = '$CYCLE_SCRATCH_ROOT/run-state/'
HOLD = ('For `Explicit run`, a profile error in the row or any `check` result other than `check/ok` '
        '(a `check/unavailable` line whatever its `why=`, a `refused/wrapper` line, '
        'a non-zero exit or no `RUN` line) holds the cycle at R-1 until repaired, with no fallback or '
        'addendum for this hold, and sessions publish the next-session hand-off before '
        'awaiting repair and use the frozen `CYCLE_RUN_PYTHON`, '
        '`CYCLE_RUN_CLASS` and `CYCLE_RUN_LAUNCH` bindings.')


def ordered(body, anchors):
    positions = [body.find(anchor) for anchor in anchors]
    return -1 not in positions and all(a < b for a, b in zip(positions, positions[1:]))


def grants(body):
    # Only list items in the allowed-tools field of the first YAML document.
    parts = body.split('---\n', 2)
    if len(parts) != 3 or parts[0]:
        return []
    field = re.search(r'^allowed-tools:\n((?:[ \t]+[^\n]*\n)+)', parts[1], re.M)
    return [line.strip() for line in field[1].splitlines() if 'explicit_run.sh' in line] if field else []


def grant(skill, tail='*'):
    ref = '' if skill == 'plan' else '../cycle-plan/'
    return f'- "Bash(${{CLAUDE_SKILL_DIR}}/{ref}reference/explicit_run.sh {tail})"'


def review_text_cases():
    review = HERE.parents[1] / 'cycle-review'
    path = review / 'reference/tier-procedures.md'
    procedures = ' '.join(path.read_text().split())
    skill = ' '.join((review / 'SKILL.md').read_text().split())
    pointer = '(Codex lane: see worker termination in tier-procedures.md)'
    obsolete = 'exit file present and `explicit_run.sh status`'

    def terminates(body):
        definition = body.partition('Worker termination:')[2].partition('A Claude-lane')[0]
        return ordered(definition, (
            'for a current-set Codex attempt, `explicit_run.sh status "$S" <id>` reports',
            '`RUN … done/…` or `RUN … quarantined`; a verified `done/refused` terminates without an exit file.',
            "For another set's attempt that has `<id>_run_spawn.json`, that set's ledger records",
            '`RUN <id> done/…` or `RUN <id> quarantined`',
            'its `<id>_run_verdict.json` or `<id>_run_quarantine.json` is present',
            # Require the settled, refused-launch and pre-explicit-run cases to touch.
            '`explicit_run.sh peek "<that set>" <id>` reports `peek/settled`. '
            "For another set's attempt, conclude that no worker ran only when all four observations agree. "
            "That set's ledger contains `RUN <id> refused/wrapper cmd=launch why=<reason>`. "
            "`<id>_run_request.json` is absent. `<id>_run_spawn.json` is absent. "
            "`explicit_run.sh peek \"<that set>\" <id>` reports `peek/gone`. "
            "A request or spawn record rules out this case. "
            "Beside such a refusal and with no request or spawn record, an `<id>_stdout.log`, an "
            "`<id>_exit` or a recorded pid number shows an earlier launch outside explicit run and stops "
            "for the approver. "
            "A refused second launch can share an ID with "
            "a live first worker. An old refusal without `cmd=` stops for the approver. "
            "For another set's attempt launched before explicit run (no `<id>_run_request.json`,",
            'no `<id>_run_spawn.json` and no ledgered `RUN <id>` line),',
            "that set's recorded exit file is present",
            'and its recorded pid is no longer alive.',
            '`peek` is the only client call made into another set;',
            'never call `explicit_run.sh status`, `wait` or `launch` there.',
            'Any other state stops for the approver.',
        ))

    parent = ('Worker termination: a Codex attempt has its exit file present and '
              '`explicit_run.sh status` reports `done/…` or `quarantined`; a Claude-lane '
              'attempt has returned (current set) or belongs to a set no longer live (other set).')
    item19a1 = ('Worker termination: for a current-set Codex attempt, `explicit_run.sh status "$S" <id>` must '
                "report `RUN … done/…` or `RUN … quarantined`. Require its exit file only when the run's own "
                'record shows the router started. A verified `done/refused` without an exit file terminates. '
                'For a set frozen before this release (no `<id>_run_spawn.json` for the attempt), require that '
                "set's own recorded exit file to be present and its recorded pid no longer alive. Never call "
                '`explicit_run.sh status`, `wait` or `launch` into another set.')
    item19a2 = ('Worker termination: for a current-set Codex attempt, `explicit_run.sh status "$S" <id>` reports '
                '`RUN … done/…` or `RUN … quarantined`; a verified `done/refused` terminates without an exit file. '
                "For another set's attempt that has `<id>_run_spawn.json`, that set's ledger records `RUN <id> "
                'done/…` or `RUN <id> quarantined`, its `<id>_run_verdict.json` or `<id>_run_quarantine.json` is '
                'present, and `explicit_run.sh peek "<that set>" <id>` reports `peek/settled`. For another set\'s '
                "attempt with no `<id>_run_spawn.json`, that set's recorded exit file is present and its recorded "
                'pid is no longer alive. `peek` is the only client call made into another set; never call '
                '`explicit_run.sh status`, `wait` or `launch` there. Any other state stops for the approver.')
    item19a3 = ('Worker termination: for a current-set Codex attempt, `explicit_run.sh status "$S" <id>` '
                'reports `RUN … done/…` or `RUN … quarantined`; a verified `done/refused` terminates without an '
                "exit file. For another set's attempt that has `<id>_run_spawn.json`, that set's ledger records "
                '`RUN <id> done/…` or `RUN <id> quarantined`, its `<id>_run_verdict.json` or '
                '`<id>_run_quarantine.json` is present, and `explicit_run.sh peek "<that set>" <id>` reports '
                "`peek/settled`. Another set's attempt refused before dispatch ran no worker and needs no "
                "termination: that set's ledger records `RUN <id> refused/wrapper`, it has no "
                "`<id>_run_request.json`, and `peek` reports `peek/gone task=-`. For another set's attempt "
                'launched before explicit run (no `<id>_run_request.json`, no `<id>_run_spawn.json` and no '
                "ledgered `RUN <id>` line), that set's recorded exit file is present and its recorded pid is no "
                'longer alive. `peek` is the only client call made into another set; never call '
                '`explicit_run.sh status`, `wait` or `launch` there. Any other state stops for the approver.')
    invalid = (
        (' cmd=launch', ''),
        ('cmd=launch', 'cmd=status'),
        ("That set's ledger contains `RUN <id> refused/wrapper cmd=launch why=<reason>`.", ''),
        ('`<id>_run_request.json` is absent.', ''),
        ('`<id>_run_spawn.json` is absent.', ''),
        ('`<id>_run_request.json` is absent.', '`<id>_run_request.json` is present.'),
        ('`<id>_run_spawn.json` is absent.', '`<id>_run_spawn.json` is present.'),
        ('`explicit_run.sh peek "<that set>" <id>` reports `peek/gone`.', ''),
        ('`peek/gone`', '`peek/settled`'),
        ('Beside such a refusal and with no request or spawn record, an `<id>_stdout.log`, an '
         '`<id>_exit` or a recorded pid number shows an earlier launch outside explicit run and stops '
         'for the approver. ', ''),
    )
    removed = ('Require its exit file only when', "the run's own record shows the router started", 'before this release')
    check('X-REVIEW-TERMINATION', terminates(procedures) and not terminates(parent) and not terminates(item19a1)
          and not terminates(item19a2) and not terminates(item19a3)
          and all(not terminates(procedures.replace(old, new)) for old, new in invalid)
          and "ran no worker" not in procedures and "refused before dispatch" not in procedures
          and "For another set's attempt with no `<id>_run_spawn.json`," not in procedures
          and all(phrase not in procedures for phrase in removed)
          and pointer in skill and '(Codex lane: see Worker termination below)' in procedures
          and all(obsolete not in body for body in (skill, procedures)))

    paragraph, = (p for p in path.read_text().split('\n\n') if 'For every cycle-review explicit run' in p)
    link = re.search(r'\[failure-mode rows\]\(([^)]+)\)', paragraph)
    check('X-REVIEW-OUTCOMES', link and (path.parent / link[1]).resolve(strict=True) == HERE / 'failure-modes.md'
          and all(word in paragraph for word in (
              'verified `version-not-validated` refusal, including a probe', 'report the RUN line and hold for the approver',
              'Other probe refusals or failures take precedence over the generic rows. Stop for the approver.', '`held`', '`quarantined`',
              '`done/untrusted`', '`done/drift`', 'verified `done/refused`',
              '`done/failed`', '`done/invalid`', 'non-probe wrapper refusal (`refused/wrapper`)',
              'Only `done/completed` proceeds to `gate.sh`')))

    failed = ('| Non-probe `done/failed` or `done/invalid` | Invalid attempt. Leave output unread, '
              'skip the gate and recommission under a new ID within the attempt cap. Never reuse the ID. |')
    wrapper = ('| Non-probe `refused/wrapper` (99) | No attempt consumed. Refused `status`, `wait` or `peek` with '
               '`why=path` or `why=wait` caused by a supervisor argument: correct the argument and repeat the '
               'same call on the same ID; never launch. Refused `launch` with `why=path` for an ID that already '
               'has a request: use `status`/`wait` on that ID. Refused `launch` with `why=path`, `wait` or '
               '`prompt` caused by a supervisor argument and no request for the ID: correct it and relaunch under '
               'a new ID. Refused `launch` with `why=holder`: the holder record of the fixed worktree '
               'does not name this set; follow the holder '
               'table in cycle-implement’s boundaries.md, then relaunch under a new ID. '
               'Any other refusal on any command (a `why=path` or `why=wait` not caused by a supervisor '
               'argument, a repeat of the same refusal, or set, bindings, role, class, version, trust, risk, '
               'state, screen): stop for the approver; never launch. |')
    retry_call = ('Refused `status`, `wait` or `peek` with `why=path` or `why=wait` caused by a supervisor argument: '
                  'correct the argument and repeat the same call on the same ID; never launch.')
    for skill_name in ('cycle-plan', 'cycle-implement'):
        rows = (HERE.parents[1] / skill_name / 'reference/failure-modes.md').read_text().splitlines()
        helper, = (row for row in rows if row.startswith('| Other verified refusal of a Sol helper |'))
        actual_wrapper, = (row for row in rows if row.startswith('| Non-probe `refused/wrapper`'))
        assert all('(99, no request)' not in row and '(any `why`)' not in row for row in rows), skill_name
        assert 'Any other refusal on any command' in actual_wrapper, skill_name
        assert actual_wrapper.endswith('stop for the approver; never launch. |'), skill_name
        assert actual_wrapper.index(retry_call) + len(retry_call) <= actual_wrapper.index('relaunch'), skill_name
        assert failed in rows and actual_wrapper == wrapper and 'implementation-worker' in helper, skill_name
    ok('X-FAILURE-ROWS')


def text_cases(temp):
    skills = HERE.parents[1]
    skill_paths = {path.relative_to(skills).as_posix() for path in skills.glob('*/SKILL.md')}
    files = set(ORDER) | skill_paths | {'cycle-implement/reference/boundaries.md'}
    docs = {name: (skills / name).read_text() for name in files}

    def exercise(name, predicate, *mutations):
        passed = predicate(docs)
        for path, mutate in mutations:
            copy = temp / name
            copy.write_text(mutate(docs[path]))
            if predicate(docs | {path: copy.read_text()}):
                passed = False
        check(name, passed)

    plan, impl, review = ORDER
    checkpoint = 'cycle-checkpoint/SKILL.md'

    def order(texts):
        return all(ordered(texts[path], anchors) and
                   len(re.findall(r'''\bexplicit_run\.sh["']?\s+check\s+\S''', texts[path])) == 1
                   for path, anchors in ORDER.items())

    def surface(texts):
        owners = {path for path in skill_paths if grants(texts[path]) and path != checkpoint}
        if owners != {f'cycle-{skill}/SKILL.md' for skill in ('spec', 'plan', 'implement', 'review')}:
            return False
        for skill in ('spec', 'plan', 'implement', 'review'):
            if grants(texts[f'cycle-{skill}/SKILL.md']) != [grant(skill)]:
                return False
        return (ordered(texts['cycle-plan/SKILL.md'], ('## Write surface', STATE, '## Context economy'))
                and ordered(texts['cycle-implement/reference/boundaries.md'],
                            ('4. `$S`', STATE, '5. Local commits', 'Named side effects: router files in', '**Protected surfaces.**'))
                and STATE in texts['cycle-implement/reference/boundaries.md'].split('Named side effects:')[-1].split('**Protected surfaces.**')[0]
                and ordered(texts[review], ('Boundaries:', STATE))
                and '## Authority and write surface' in texts[checkpoint] and 'run-state' not in texts[checkpoint])

    exercise('X-CHECK-ORDER', order,
             (plan, lambda s: CHECK + '\n' + s.replace(CHECK, '')),
             (impl, lambda s: 'explicit_run.sh check <set> early\n' + s),
             (review, lambda s: s.replace(REVIEW_MAP, '')))
    exercise('XP-HOLD-TEXT', lambda texts: all(ordered(texts[p], (CHECK, HOLD, anchors[-1]))
                                               for p, anchors in ORDER.items()),
             (impl, lambda s: s.replace(HOLD, '')))
    exercise('X-STATE-SURFACE', surface, (review, lambda s: s.replace(STATE, '')))
    exercise('X-PEEK-GRANT', lambda texts: grants(texts[checkpoint]) == [grant('checkpoint', 'peek *')],
             (checkpoint, lambda s: s.replace('explicit_run.sh peek *', 'explicit_run.sh *')))

def preflight_cases(temp):
    paths = list(ORDER)[:2]
    docs = [(HERE.parents[1] / path).read_text() for path in paths]
    freezes = ('freeze all four binding lines',
               'Freeze\n   `branches.md`, publication mode/authority, `hub_context.md` and `repos.tsv`\n'
               '   under hub-context.md, with profile and inventory hashes.')
    for path, body, freeze in zip(paths, docs, freezes):
        baseline, probe = ORDER[path][-2:]
        anchors = (freeze, CHECK, baseline, probe)
        assert ordered(body, anchors)
        assert 'cli_check.sh' not in body
        check_line, = (line for line in body.splitlines(keepends=True) if CHECK in line)
        moved = body.replace(check_line, '')
        before_freeze = moved.rfind('\n', 0, moved.index(freeze)) + 1
        assert not ordered(moved[:before_freeze] + check_line + moved[before_freeze:], anchors)
    s = Set(temp, 'tier-unavailable')
    assert not s.calls()
    ok('X-PREFLIGHT-ORDER')

    for body in [*docs, (HERE / 'tier-routing.md').read_text()]:
        wording = ' '.join(body.lower().split())
        assert ordered(wording, ('status/unavailable', 'skip further tier-routing calls (shadow `explain` or `status`)',
                                 'keep every role pinned', 'explicit-run calls follow the independent `check/ok` '
                                 'and launch contract in codex-invocation.md'))
        assert 'make no further router call' not in wording
    trace = s.home / 'tier-calls'
    s.env.update(CYCLE_ROUTER='shadow', CYCLE_HUB_ROOT=str(s.hub),
               CYCLE_ROUTER_PYTHON=str(HERE / 'fixtures/route/stub_router.py'),
               CYCLE_ROUTER_STATE=str(s.scratch / 'router-state'), CYCLE_ROUTER_CLASS='synthetic',
               ROUTE_STUB_CASE=json.dumps({'version': {'stdout': '0.22.0'}}), ROUTE_STUB_LOG=str(trace))
    def tier_status(identifier):
        return subprocess.run([HERE / 'tier_route.sh', 'status', s.folder, identifier],
                              env=s.env, text=True, capture_output=True, check=True)

    def assert_only_initial_status():
        assert [json.loads(line)['argv'][3:] for line in trace.read_text().splitlines()] == [['--version']]

    tier = tier_status('preflight_route')
    assert 'status/unavailable' in tier.stdout and 'ver=0.22.0' in tier.stdout, tier
    s.checked()
    assert [call['argv'] for call in s.calls()] == [['--version'], ['run'], ['admissions','--json','--proof-dir',str(s.folder)]]
    count = len(s.calls())
    assert 'done/completed' in s.invoke('launch', 'preflight1', *s.args('preflight1'), expect=0)
    calls = [c['argv'] for c in s.calls()[count:]]
    assert len(calls) == 1 and calls[0][:9] == [
        'run', '--tool', 'codex', '--model', 'gpt-6.3-astra', '--effort', 'medium', '--sandbox', 'read-only']
    assert_only_initial_status()
    assert 'status/unavailable' in tier_status('preflight_route2').stdout
    try:
        assert_only_initial_status()
    except AssertionError:
        assert len(trace.read_text().splitlines()) == 2
    else:
        raise AssertionError('extra tier-routing status call went undetected')
    ok('XP-TIER-UNAVAILABLE')

    for path in paths:
        table = (HERE.parents[1] / path).with_name('failure-modes.md').read_text()
        version_row, = (line for line in table.splitlines() if 'version-not-validated' in line)
        assert version_row == ('| Verified `done/refused`, `version-not-validated` for any role, including a probe '
                               '| Report the RUN line and hold for the approver. Do not relaunch. |')
        assert ordered(table, (version_row, '| Other read or write probe refusal or failure | '
                               'This row takes precedence over the generic rows. '
                               'Report the wrapper line and stop for the approver. Do not relaunch. |'))
    for sandbox in ('read-only', 'workspace-write'):
        s = Set(temp, 'probe-vnv-' + sandbox).checked()
        if sandbox == 'workspace-write':
            s.wt = s.scratch / 'writeprobe'
            s.wt.mkdir()
            (s.folder / 'probes.tsv').write_text(f'writeprobe\t{s.wt}\n')
        script(s.home, refusal='version-not-validated')
        count = len(s.calls())
        line = s.invoke('launch', 'preflight1', *s.args('preflight1', sandbox=sandbox), expect=2)
        assert line.startswith('RUN preflight1 done/refused exit=2 ref=version-not-validated '), line
        assert s.invoke('status', 'preflight1', expect=2) == line
        calls = s.calls()[count:]
        assert len(calls) == 1 and calls[0]['argv'][:2] == ['run', '--tool']
        assert not list(s.folder.rglob('clicheck*'))
        print(sandbox, line, flush=True)
    ok('X-PROBE-VNV')



def direct_codex(path):
    body = path.read_text()
    if path.name == 'codex-invocation.md' and re.search(r'^\s*#{1,6}\s+Fallback\b', body, re.M):
        return True
    if path.name == 'hub-profile-template.md' and re.search(r'^On-request fallback:', body, re.M | re.I):
        return True
    if path.name == 'tier-routing.md' and re.search(
            r'^\|\s*35\s*\|\s*On-request fallback|same-ID continuation|continued <id> wait=', body, re.M | re.I):
        return True
    blank = True
    indented = False
    list_indent = 0
    fence = None
    lines = []
    for line in body.splitlines():
        if path.suffix == '.md':
            line = line.expandtabs(4)
            marker = re.match(r'^\s*(`{3,}|~{3,})(.*)$', line)
            if fence:
                if marker and marker[1].startswith(fence) and not marker[2].strip():
                    fence = None
                    continue
            elif marker:
                fence = marker[1]
                continue
            else:
                if not line.strip():
                    blank = True
                    continue
                indent = len(line) - len(line.lstrip(' '))
                if indent < list_indent:
                    list_indent = 0
                if re.match(r'^ {0,3}#{1,6}\s', line):
                    blank = True
                    indented = False
                    continue
                item = re.match(r'^ {0,3}(?:[-+*]|\d+[.)]) +', line)
                if item:
                    list_indent = item.end()
                indented = indent >= list_indent + 4 and (blank or indented)
                blank = False
                if not indented:
                    continue
        if not line.lstrip().startswith('#'):
            lines.append(line)
    commands = '\n'.join(lines).replace('\\\n', ' ')
    return bool(re.search(r'(?<![\w-])codex["\x27]?\s+(?:[^;|&\n]*?\s)?exec(?=\s|$|[;|&])|(?<!\S)-a\s+on-request\b',
                          commands, re.M))


def direct_case(temp):
    bundle = HERE.parents[2]
    for ext in ('*.md', '*.sh'):
        for path in bundle.rglob(ext):
            if 'fixtures' not in path.relative_to(bundle).parts:
                assert not direct_codex(path), path
    negative = temp / 'negative.md'
    negative.write_text('```bash\ncodex -a never exec\n```\n')
    assert direct_codex(negative)
    negative.write_text('Paragraph.\n\n    codex -a never exec\n')
    assert direct_codex(negative)
    negative.write_text('Paragraph.\n\n\tcodex -a never exec\n')
    assert direct_codex(negative)
    negative.write_text('## Heading\n    codex -a never exec\n')
    assert direct_codex(negative)
    negative.write_text('1. List item.\n\n    codex -a never exec\n')
    assert not direct_codex(negative)
    for filename, marker in (
        ('hub-profile-template.md', 'On-request fallback: <disabled>'),
        ('tier-routing.md', '| 35 | On-request fallback |'),
        ('tier-routing.md', 'reuse the evidence for a same-ID continuation.'),
        ('tier-routing.md', 'Ledger `continued <id> wait=<mode>`.'),
    ):
        negative = temp / filename
        negative.write_text(marker)
        assert direct_codex(negative)
    ok('X-NO-DIRECT-CODEX')


def spec_paths(temp):
    shell = (HERE/'explicit_run.sh').read_text()
    kinds = re.search(r'case \$\{kind_dir##\*/\} in ([a-z|-]+)\)', shell)[1].split('|')
    check('X-SET-KINDS', set(kinds) == run.SET_KINDS ==
          {'plan-cycle', 'implementation-cycle', 'review-cycle', 'spec-cycle'})
    check('X-WORKTREE-KINDS', 'WORKTREE_KINDS' in inspect.getsource(run.Client.mapped_roots)
          and run.WORKTREE_KINDS == {'implementation-cycle', 'review-cycle'})

    for kind in ('spec-cycle', 'implementation-cycle'):
        s = Set(temp, 'write-' + kind, kind)
        del s.env['CYCLE_PYTHON']
        s.checked()
        if kind == 'spec-cycle':
            result = s.invoke('launch', 'read', *s.args('read'), expect=0)
            check('X-SPEC-FROZEN-READ', result.splitlines()[-1].startswith('RUN read done/completed '))
        for target in ('spec-cycle', 'implementation-cycle', 'review-cycle'):
            s.wt = s.scratch/target/'wt/project'
            s.wt.mkdir(parents=True, exist_ok=True)
            for role in ('primary', 'docs-helper'):
                identifier = target + '-' + role
                args = s.args(identifier, role=role, sandbox='workspace-write')
                case = f'X-WRITE-{kind}-{identifier}'
                if target == 'spec-cycle':
                    calls = s.calls()
                    result = s.invoke('launch', identifier, *args, expect=99)
                    check(case, result == f'RUN {identifier} refused/wrapper cmd=launch why=path'
                          and not s.client(identifier).file('request.json').exists() and calls == s.calls())
                else:
                    result = s.invoke('launch', identifier, *args, expect=0)
                    check(case, result.splitlines()[-1].startswith(f'RUN {identifier} done/completed ')
                          and s.calls()[-1]['argv'][0] == 'run')


def review_fix_path(temp):
    s = Set(temp, 'review-path')
    review = s.scratch/'review-cycle'
    review.mkdir()
    s.folder = s.folder.rename(review/s.folder.name)
    s.checked()
    count = len(s.calls())
    args = s.args('profile', sandbox='workspace-write')
    where = args.index('--workdir') + 1
    profile_path = s.home/'profile-worktree'
    profile_path.mkdir()
    args[where] = str(profile_path)
    assert s.invoke('launch','profile',*args,expect=99) == 'RUN profile refused/wrapper cmd=launch why=path'
    assert len(s.calls()) == count
    s.wt = review/'wt/project'
    s.wt.mkdir(parents=True)
    assert 'done/completed' in s.invoke('launch','fixed',*s.args('fixed', sandbox='workspace-write'),expect=0)
    assert len(s.calls()) == count + 1
    ok('X-REVIEW-FIXWT-PATH')
    # The folder belongs to the set that its holder record names.
    record = s.wt.parent/'.project.holder'
    count = len(s.calls())
    for number, text in enumerate((f'{s.folder}-other\n', '', f'{s.folder}\nx\n')):
        record.write_text(text)
        assert (s.invoke('launch', f'taken{number}', *s.args(f'taken{number}', sandbox='workspace-write'), expect=99)
                == f'RUN taken{number} refused/wrapper cmd=launch why=holder')
    record.unlink()
    record.symlink_to(s.folder/'absent')
    assert s.invoke('launch', 'linked', *s.args('linked', sandbox='workspace-write'), expect=99).endswith('why=holder')
    record.unlink()
    target = s.folder/'holder'
    target.write_text(f'{s.folder}\n')
    record.symlink_to(target)
    assert (s.invoke('launch', 'linkedown', *s.args('linkedown', sandbox='workspace-write'), expect=99)
            == 'RUN linkedown refused/wrapper cmd=launch why=holder')
    assert len(s.calls()) == count
    target.unlink()
    assert 'done/completed' in s.invoke('launch', 'reads', *s.args('reads'), expect=0)
    record.unlink()
    assert len(s.calls()) == count + 1
    record.write_text(f'{s.folder}\n')
    assert 'done/completed' in s.invoke('launch', 'holds', *s.args('holds', sandbox='workspace-write'), expect=0)
    ok('X-FIXWT-HOLDER')


def interrupted_publication(temp):
    assert ctypes.CDLL(None).prctl(36,1,0,0,0) == 0
    s = Set(temp,'crashed').checked()
    args = s.args('test')
    c = s.client('test')
    s.env.update(CLAUDE_CODE_SESSION_ID='launcher')
    checkpoint = HERE.parents[1]/'cycle-checkpoint/reference/checkpoint.sh'
    subprocess.run([checkpoint,'claim',s.folder],env=s.env,check=True,capture_output=True)
    original_link = os.link
    def interrupt(src, dst):
        if dst == c.file('procexit.json'):
            (s.home/'unfinished').write_text(str(src))
            os.kill(os.getpid(),signal.SIGKILL)
        return original_link(src,dst)
    pid = os.fork()
    if pid == 0:
        os.environ.update(s.env)
        with patch.object(os,'link',interrupt):
            parsed = run.parser().parse_args(['0.26.0','launch',str(s.folder),'test',*args])
            try:
                c.launch(parsed)
            finally:
                os._exit(99)
    assert os.waitstatus_to_exitcode(os.waitpid(pid,0)[1]) == -signal.SIGKILL
    os.waitpid(run.read_json(c.file('spawn.json'))['pid'],0)
    assert not c.file('procexit.json').exists()
    try:
        c.publish_procexit(0,None)
    except run.Refusal as exc:
        assert str(exc) == 'identity'
    else:
        raise AssertionError('different wrapper published procexit')
    s.env['CLAUDE_CODE_SESSION_ID'] = 'pickup'
    addendum = s.folder/'addendum1'
    addendum.write_text('fixture ruling')
    subprocess.run([checkpoint,'claim',s.folder,'--takeover','--reason','fixture','--addendum',addendum],
                   env=s.env,check=True,capture_output=True)
    unfinished = Path((s.home/'unfinished').read_text())
    original = unfinished.read_bytes()
    assert ' held ' in s.invoke('wait','test','--for','1',expect=23)
    assert unfinished.read_bytes() == original and not c.file('procexit.json').exists()
    ok('X-CLAIM-LOST-PUBLISHER')


def claimed_takeover(temp):
    sys.path.insert(0, str(HERE.parents[1]/'cycle-checkpoint/reference/fixtures/claims'))
    from launch_case import takeover
    s = Set(temp,'claimed').checked()
    script(s.home,after_record=True)
    command = HERE/'explicit_run.sh'
    takeover(s.folder,s.env,[command,'launch',s.folder,'test',*s.args('test')],
             [command,'wait',s.folder,'test','--for','1'],[command,'status',s.folder,'test'],
             s.home/'after_record.ready',s.home/'after_record.release',s.client('test').file('verdict.json'),
             'RUN test done/completed ',s.calls)


def failure_log(temp):
    import run_log

    def report(s, *opts, expect=0):
        r = subprocess.run([HERE/'explicit_run.sh','failures',s.folder,*opts],env=s.env,capture_output=True,text=True)
        assert r.returncode == expect,(r.stdout,r.stderr)
        return r.stdout.splitlines()

    cell = 'gpt-6.3-astra/medium/primary'
    s = Set(temp,'faillog')
    before = tree(s.home)
    assert report(s) == ['FAILURES since=start runs=0 failed=0 unreadable=0'] and tree(s.home) == before
    ok('X-FAILLOG-EMPTY')
    c, _ = completed(s)
    log = s.scratch/'run-state/cycle-log'
    assert report(s) == ['FAILURES since=start runs=1 failed=0 unreadable=0', f'MODEL {cell} runs=1 failed=0 rate=0%']
    path = log/'runs'

    def records():
        return [json.loads(line) for line in path.read_bytes().splitlines()]

    assert log.stat().st_mode & 0o777 == 0o700 and path.stat().st_mode & 0o777 == 0o600
    assert [(e['class'],e['prompt']) for e in records()] == [('completed',c.load_request()['prompt']['sha256'])]
    assert set(run.read_json(c.file('verdict.json'))) == {
        'verdict','step','line','exit','outcome','child_exit','checks_failed','checks_verdict','bwrap',
        'process_exit','source','admission','warnings','evidence'}
    for _ in range(3):
        s.invoke('status',expect=0)
    assert len(records()) == 1
    ok('X-FAILLOG-COMPLETED')

    assert s.invoke('reject','test','--why','tired',expect=99) == 'RUN test reject/unavailable why=reason'
    assert s.invoke('reject','other','--why','gate',expect=99) == 'RUN other reject/unavailable why=verdict'
    for _ in range(2):
        assert s.invoke('reject','test','--why','no-work',expect=0) == 'RUN test rejected why=no-work'
    s.invoke('status',expect=0)
    assert len(records()) == 2
    lines = report(s,'--list')
    assert lines[:2] == ['FAILURES since=start runs=1 failed=1 unreadable=0',
                         f'MODEL {cell} runs=1 failed=1 rate=100% rejected:no-work=1'] and len(lines) == 3
    words = lines[2].split()
    assert words[0] == 'FAILED' and words[2:7] == ['gpt-6.3-astra','primary','rejected','no-work','implementation-cycle/example/test']
    assert words[7] == str(c.file('verdict.json'))
    assert all(set(e) == set(run_log.FIELDS) for e in records())
    output = Path(c.load_request()['paths']['output'])
    # The output is only "49", which a hash or a time can hold by chance. So compare whole values.
    assert b'offline' not in path.read_bytes()
    assert output.read_text().strip() not in [str(value) for entry in records() for value in entry.values()]
    for why in ('gate','no-work'):
        s.invoke('reject','test','--why',why,expect=0)
        assert report(s)[1] == f'MODEL {cell} runs=1 failed=1 rate=100% rejected:{why}=1'
    assert len(records()) == 4
    ok('X-FAILLOG-REJECT')

    script(s.home,refusal='usage',exit=2)
    assert ' done/refused ' in s.invoke('launch','second',*s.args('second'),expect=2)
    assert s.invoke('reject','second','--why','gate',expect=99) == 'RUN second reject/unavailable why=verdict'
    for _ in range(2):
        assert report(s)[1] == f'MODEL {cell} runs=2 failed=2 rate=100% refused:usage=1 rejected:no-work=1'
        path.write_bytes(b''.join(path.read_bytes().splitlines(True)[:-1]))
        s.invoke('status','second',expect=2)
    assert records()[-1]['class'] == 'refused' and records()[-1]['why'] == 'usage'
    ok('X-FAILLOG-REFUSED')

    output.write_text('changed\n')
    for _ in range(2):
        assert ' quarantined ' in s.invoke('status',expect=4)
    assert len(records()) == 6
    assert report(s)[1] == f'MODEL {cell} runs=2 failed=2 rate=100% quarantined:output=1 refused:usage=1'
    assert s.invoke('reject','test','--why','gate',expect=99) == 'RUN test reject/unavailable why=verdict'
    script(s.home)
    s.invoke('launch','third',*s.args('third'),expect=0)
    run.publish(s.client('third').file('quarantine.json'),dict(why='receipt',was='completed'))
    s.invoke('status','third',expect=4)
    assert records()[-1]['class'] == 'quarantined' and records()[-1]['why'] == 'receipt'
    ok('X-FAILLOG-QUARANTINED')

    bad = dict(records()[0],model=1)
    with path.open('ab') as f:
        f.write(b'[]\n{}\n'+run.canonical(bad).rstrip()+b'\n{"half')
    s.invoke('launch','fourth',*s.args('fourth'),expect=0)
    assert report(s)[0] == 'FAILURES since=start runs=4 failed=3 unreadable=4'
    ok('X-FAILLOG-HALF-LINE')

    shutil.rmtree(log)
    log.touch()
    for name in ('lost','direct'):
        r = subprocess.run([HERE/'explicit_run.sh','launch',s.folder,name,*s.args(name)],env=s.env,capture_output=True)
        assert r.returncode == 0 and r.stderr == b'RUNLOG unavailable\n'
        *started, line = r.stdout.decode().splitlines()
        assert line == run.read_json(s.client(name).file('verdict.json'))['line']
        assert all(x.startswith(f'RUN {name} started ') for x in started) and len(started) <= 1
        assert s.invoke('reject',name,'--why','gate',expect=99) == f'RUN {name} reject/unavailable why=log'
    log.unlink()
    s.invoke('status','lost',expect=0)
    assert [e['class'] for e in records()] == ['completed']
    s.invoke('reject','direct','--why','gate',expect=0)
    assert [(e['id'],e['class']) for e in records()] == [
        ('lost','completed'),('direct','completed'),('direct','rejected')]
    ok('X-FAILLOG-LOST')

    import datetime
    dec = datetime.datetime(2026,12,31,tzinfo=datetime.UTC)
    jan = datetime.datetime(2027,1,1,tzinfo=datetime.UTC)
    assert report(s,'--since','yesterday',expect=99) == ['FAILURES unavailable why=since']
    path.unlink()
    lost = s.client('lost')
    os.utime(lost.file('verdict.json'),(dec.timestamp(),)*2)
    with patch.object(run_log,'now',return_value=jan):
        assert local_result(lost.replay,lost.load_request())[0] == 0
        assert records()[0]['month'] == '2026-12'
        assert local_result(lost.reject,'gate')[0] == 0
    with patch.object(run_log,'now',return_value=dec):
        run_log.record(c.state,dict(id='next'),'held')
    with patch.object(run_log,'now',return_value=jan):
        run_log.record(c.state,dict(id='next'),'completed')
    assert [e['month'] for e in records()] == ['2026-12']*4
    assert report(s,'--since','2027-01') == ['FAILURES since=2027-01 runs=0 failed=0 unreadable=0']
    assert report(s,'--since','2026-12')[0] == 'FAILURES since=2026-12 runs=2 failed=1 unreadable=0'
    ok('X-FAILLOG-SINCE')

    s = Set(temp,'faillog-held')
    c, _ = completed(s)
    state = s.scratch/'run-state'
    path = state/'cycle-log/runs'
    path.unlink()
    c.file('verdict.json').unlink()
    proc = c.file('procexit.json').read_bytes()
    c.file('procexit.json').unlink()
    script(s.home,observer='{}',obs=0)
    for _ in range(2):
        assert ' held ' in s.invoke('status',expect=23)
    assert [e['class'] for e in records()] == ['held']
    assert report(s)[1] == f'MODEL {cell} runs=1 failed=1 rate=100% held=1'
    c.file('procexit.json').write_bytes(proc)
    assert ' done/completed ' in s.invoke('status',expect=0)
    assert report(s)[1] == f'MODEL {cell} runs=1 failed=0 rate=0%'
    # A stored completion that is printed as untrusted is logged as untrusted.
    trusted = c.file('verdict.json').read_bytes()
    old = run.read_json(c.file('verdict.json'))
    del old['admission'], old['warnings']
    untrusted = run.canonical(old)
    c.file('verdict.json').write_bytes(untrusted)
    for _ in range(2):
        assert ' done/untrusted ' in s.invoke('status',expect=5)
    # It stays untrusted when a later status trusts it again.
    c.file('verdict.json').write_bytes(trusted)
    s.invoke('status',expect=0)
    assert [e['class'] for e in records()] == ['held','completed','untrusted']
    failed = ['FAILURES since=start runs=1 failed=1 unreadable=0',
              f'MODEL {cell} runs=1 failed=1 rate=100% untrusted=1']
    fine = ['FAILURES since=start runs=1 failed=0 unreadable=0', f'MODEL {cell} runs=1 failed=0 rate=0%']
    assert report(s) == failed
    # In a new log the first later completion counts, even if a later status does not trust the run.
    path.unlink()
    for stored, code, classes in ((untrusted,5,['untrusted']), (trusted,0,['untrusted','completed']),
                                  (untrusted,5,['untrusted','completed'])):
        c.file('verdict.json').write_bytes(stored)
        s.invoke('status',expect=code)
        assert [e['class'] for e in records()] == classes
        assert report(s) == (failed if classes == ['untrusted'] else fine)
    ok('X-FAILLOG-UNTRUSTED')
    path.unlink()
    argv = ['explicit_run.py','0.26.0','status',str(s.folder),'test']
    # A run with a verdict is never logged as held.
    for published in (True,False):
        if not published:
            c.file('verdict.json').unlink()
        with (patch.dict(os.environ,s.env,clear=True), patch.object(sys,'argv',argv),
              patch.object(run.Client,'snapshot',side_effect=OSError('injected'))):
            assert local_result(run.main)[0] == 23
        assert path.exists() != published
    assert [e['class'] for e in records()] == ['held']
    path.unlink()
    req = c.load_request()
    req['router']['state_dir'] += '-different'
    run.publish(c.file('request.json'),req,replace=True)
    assert local_result(lambda: c.reconcile(launch=True))[0] == 23
    assert [e['class'] for e in records()] == ['held']
    ok('X-FAILLOG-HELD')

    path.unlink()
    entry = dict(set='implementation-cycle/x',id='a',model='m',effort='e',role='r')
    for prompt in (b'one',b'two'):
        run_log.record(state,dict(entry,prompt=run.digest(prompt)),'completed')
    assert report(s)[1] == 'MODEL m/e/r runs=2 failed=0 rate=0%'
    ok('X-FAILLOG-SAME-NAME')
    run_log.record(state,dict(entry,prompt=run.digest(b'one')),'held')
    assert report(s)[1] == 'MODEL m/e/r runs=2 failed=0 rate=0%'
    ok('X-FAILLOG-HELD-LATE')
    run_log.record(state,dict(entry,model='vendor/m'),'failed')
    assert report(s)[2] == 'MODEL vendor/m/e/r runs=1 failed=1 rate=100% failed=1'
    ok('X-FAILLOG-SLASH')

    # Unsafe folders and a busy lock are errors, not silent zeros.
    for case in ('LINK','WRITABLE','FILE-LINK','FILE-WRITABLE','BUSY','STATE-LINK','STATE-WRITABLE'):
        state = temp/('faillog-'+case)
        if case == 'STATE-LINK':
            (temp/'faillog-behind').mkdir(mode=0o700)
            state.symlink_to(temp/'faillog-behind')
        else:
            state.mkdir(mode=0o700)
        if case == 'STATE-WRITABLE':
            state.chmod(0o770)
        folder = state/'cycle-log'
        if case == 'LINK':
            (temp/'faillog-elsewhere').mkdir()
            folder.symlink_to(temp/'faillog-elsewhere')
        else:
            folder.mkdir()
            folder.chmod(0o777 if case == 'WRITABLE' else 0o700)
        if case == 'FILE-LINK':
            (folder/'runs').symlink_to(temp/'faillog-target')
        if case == 'FILE-WRITABLE':
            (folder/'runs').touch()
            (folder/'runs').chmod(0o660)
        try:
            if case == 'BUSY':
                with run_log.locked(state), patch.object(run_log,'LOCK_SECONDS',0.1):
                    run_log.record(state,entry,'failed')
            else:
                run_log.record(state,entry,'failed')
        except OSError:
            pass
        else:
            raise AssertionError(case)
        assert not (folder/'runs').exists() or (case == 'FILE-WRITABLE' and not (folder/'runs').read_bytes())
        assert not (temp/'faillog-target').exists() and not list((temp/'faillog-elsewhere').iterdir())
        ok('X-FAILLOG-'+case)

    # Writers from several sets at once lose nothing.
    state = temp/'faillog-many'
    state.mkdir()
    children = []
    for n in range(8):
        pid = os.fork()
        if not pid:
            status = 1
            try:
                run_log.LOCK_SECONDS = 30
                for i in range(5):
                    run_log.record(state,dict(entry,id=f'{n}-{i}'),'failed' if i % 2 else 'completed')
                status = 0
            finally:
                os._exit(status)
        children.append(pid)
    assert all(os.waitpid(pid,0)[1] == 0 for pid in children)
    out = io.StringIO()
    with redirect_stdout(out):
        run_log.report(state)
    assert out.getvalue().splitlines() == ['FAILURES since=start runs=40 failed=16 unreadable=0',
                                           'MODEL m/e/r runs=40 failed=16 rate=40% failed=16']
    ok('X-FAILLOG-PARALLEL')


if __name__=='__main__':
    here,temp=map(Path,sys.argv[1:])
    from concurrent.futures import ProcessPoolExecutor
    import multiprocessing
    profile_cases(temp)
    text_cases(temp)
    review_text_cases()
    preflight_cases(temp)
    versions_group(here)
    wrapper_group(here,temp)
    spec_paths(temp)
    real_group(temp)
    pins()
    series_cases(temp)
    direct_case(temp)
    # Groups own separate temporary sets. Overlap the real two-second hold intervals.
    claimed_takeover(temp)
    interrupted_publication(temp)
    supervisor(temp)
    groups=(review_fix_path, replay_cases, post_dispatch, evidence_cases, all_states, confine, set_spelling, check_group, admission_checks, state_group,
            dispatch, research, tamper, republish, observers, ledger, failure_log)
    with ProcessPoolExecutor(max_workers=3,mp_context=multiprocessing.get_context('fork')) as pool:
        futures=[pool.submit(group,temp) for group in groups]
        for future in futures:
            future.result()
