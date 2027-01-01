"""Offline research corpus. Every dispatch goes through a per-set interpreter shim."""
import argparse
from copy import deepcopy
import ast
from contextlib import ExitStack, redirect_stdout
import io
import fcntl
import select
import json
import os
from pathlib import Path
import re
import shlex
import socket
import stat
import subprocess
import sys
sys.dont_write_bytecode = True
from unittest.mock import Mock, patch

HERE = Path(sys.argv[1])
TEMP = Path(sys.argv[2])
sys.path.insert(0,str(HERE))
# Settings of a calling cycle must not reach the lane or the processes it starts.
for key in list(os.environ):
    if key == 'SENSITIVE_POLICY' or key.startswith('CYCLE_') and key != 'CYCLE_PYTHON':
        del os.environ[key]
import research_lane as lane
import explicit_run as client

REAL_HOME_DIR = lane.home_dir
ANCHOR = str(Path(__file__).with_name('anchor_python'))
HEADER = '| ID | Question | Year range | Hint | Serves |\n| --- | --- | --- | --- | --- |\n'
DEFAULT_ROW = ['Q1','How durable are archival formats?', '2020-2024','standards','D-RR-P2']
ID = 'rq1a1'


def ok(name):
    print('ok '+name,flush=True)


def capture(fn,*args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = fn(*args)
    return code,out.getvalue().strip()


def equal(actual, expected):
    assert actual == expected,(actual,expected)


class Set:
    def __init__(self,name):
        self.home = TEMP/name
        scratch = self.home/'scratchvault'
        self.folder = scratch/'plan-cycle'/'setslug'
        self.base = self.folder/'research'
        self.base.mkdir(mode=0o700,parents=True)
        hub = self.home/'hubvault'
        hub.mkdir()
        self.shim = self.home/'python'
        self.shim.write_text('#!/bin/sh\nexec '+shlex.join([sys.executable,'-B',str(Path(__file__).with_name('stub_router.py')),str(self.home)])+' "$@"\n')
        self.shim.chmod(0o700)
        (self.folder/'state.md').touch()
        (self.folder/'repos.tsv').write_text(f'prj\t{self.home}/repovault\n')
        self.bind = dict(CYCLE_SCRATCH_ROOT=str(scratch),CYCLE_HUB_ROOT=str(hub),
                         CYCLE_PYTHON=ANCHOR,CYCLE_RUN_PYTHON=str(self.shim),
                         CYCLE_RUN_CLASS='internal',CYCLE_RUN_LAUNCH='run',SENSITIVE_POLICY='',
                         CYCLE_FORGE_SERVER='https://private.forge.test',CYCLE_FORGE_OWNER='forgeowner',
                         CYCLE_FORGE_USER='forgeuser',CYCLE_APPROVER='Ada',CYCLE_BRANCH='hidden-topic')
        self.bind.update(zip(lane.KEYS,('on','claude-fetch','5','900')))
        self.freeze()
        self.script()
        self.env = {'PATH':os.defpath,'CYCLE_PYTHON':sys.executable,'CYCLE_SCRATCH_ROOT':str(scratch)}
        self.wrapper_env = self.env | {'CYCLE_PYTHON':ANCHOR,'RESEARCH_FIXTURE_ROOT':str(TEMP),
                                       'RESEARCH_FIXTURE_PYTHON':sys.executable}
        equal(capture(client.Client(self.folder,'initial',self.bind,lane.versions()).check)[0],0)
        (self.base/'terms.txt').write_text('# synthetic names\nSecret Group\n')
        self.table()
        self.baseline = self.folder/'baseline_docs.txt'
        self.baseline.write_text('baseline\n')

    def script(self,**kw):
        if self.bind[lane.KEYS[1]].startswith('claude'):
            kw['fields'] = {'tool_version':'2.1.336'} | kw.get('fields',{})
        (self.home/'script').write_text(json.dumps(kw))

    def table(self,**kw):
        row = DEFAULT_ROW.copy()
        for key,value in kw.items():
            row[['qid','text','year','hint','serves'].index(key)] = value
        (self.base/'questions.md').write_text(HEADER+'| '+' | '.join(row)+' |\n')

    def freeze(self):
        (self.folder/'hub_context.md').write_text('## Bindings\n'+''.join(f'{k}={v}\n' for k,v in self.bind.items()))

    def call(self,cmd,*args):
        return capture(lane.main,[cmd,str(self.folder),*args])

    def shell(self,args,env=None):
        res = subprocess.run([HERE/'research_lane.sh',*args],env=self.wrapper_env if env is None else env,
                             capture_output=True,text=True)
        assert not res.stderr,res.stderr
        return res.returncode,res.stdout.strip()

    def outcomes(self):
        path = Path(self.bind['CYCLE_SCRATCH_ROOT'])/'run-state/cycle-log/runs'
        return [(e['id'],e['class']) for e in map(json.loads,path.read_bytes().splitlines())]

    def calls(self):
        return [json.loads(s) for s in (self.home/'calls').read_text().splitlines()]

    def ready(self,identifier=ID):
        equal(self.call('check-questions')[0],0)
        equal(self.call('build',identifier)[0],0)

    def risk(self):
        name = 'commission_addendum_1.md'
        add = self.folder/name
        add.write_text('accept synthetic risk\n')
        equal(self.call('accept-risk',name),(0,'RESEARCH risk/accepted dest=codex-search sha='+client.digest(add.read_bytes())[:12]))
        return add

    def cell_config(self):
        dest = self.bind[lane.KEYS[1]]
        req = client.build_request(client.research_argv(dest,60,[]),b'',{},'research')
        fields = client.read_json(HERE/'fixtures/explicit/real/c01/c01_receipt.json')['config']['fields']
        fields.update({k:req[k] for k in ('model','tool','effort','sandbox','web','service_tier')})
        fields['workdir_policy'] = 'throwaway'
        fields.update(json.loads((self.home/'script').read_text()).get('fields',{}))
        variant = 'codex-run/2' if req['tool'] == 'codex' else 'claude'
        fields.update(argv_template='claude-run-events/1' if variant == 'claude' else variant,
                      tool_version='2.1.336' if variant == 'claude' else '0.178.0')
        pinned = dict(fields=fields,sha256=client.digest(client.canonical(fields)))
        return {'cells':[dict(cell=req['cell'],variants={variant:pinned})]}

    def invoke(self,cmd='run',identifier=ID,seconds=1,live=False):
        args = [cmd,str(self.folder),identifier]
        if cmd == 'verify':
            args.extend(['--fetch-fixture',str(FIXTURE)])
        if cmd == 'wait':
            args.extend(['--for',str(seconds)])
        accessor = client.Accessor(lane.versions(),self.cell_config())
        if live:
            return lane.main(args,accessor)
        code, output = capture(lane.main,args,accessor)
        lines = output.splitlines()
        if cmd == 'run' and len(lines) == 2:
            assert re.fullmatch(r'RESEARCH '+identifier+r' started run=[a-f0-9]{12} pid=[0-9]+', lines[0])
            output = lines[1]
        return code, output


def modes():
    s = Set('modecases')
    profile = s.home/'profile'
    explicit = 'python='+sys.executable+' class=internal'
    def mode(case, row='dest=claude-fetch', args=(), result='mode=on source=argument ask=no',
             bindings=('on','claude-fetch','5','900'), runrow=explicit,sensitive='off',extra=''):
        profile.write_text((f'| Research | {row} |\n' if row is not None else '')+
                           f'| Explicit run | {runrow} |\n| Sensitive data | {sensitive} |\n'+extra)
        want = 'RESEARCH-MODE '+result
        code = 3 if result.startswith('stop ') else 0
        if not code:
            want += '\n'+'\n'.join(f'{k}={v}' for k,v in zip(lane.KEYS,bindings))
        equal(s.shell(['resolve','--profile',str(profile),*args]),(code,want))
        ok(case)
    off = ('off','','','')
    mode('RM-ROW-1',args=['--mode','maybe'],result='stop reason=bad-mode')
    resume = ['--resume',str(s.folder)]
    mode('RM-ROW-2',args=resume,result='mode=on source=frozen ask=no')
    mode('RM-ROW-2-MISMATCH',args=resume+['--mode','off'],result='stop reason=resume-mismatch')
    kept = dict(s.bind)
    for k in lane.KEYS:
        s.bind.clear()
        s.bind.update((name, value) for name, value in kept.items() if name != k)
        s.freeze()
        equal(s.shell(['resolve','--profile',str(profile),*resume]),(99,'RESEARCH - refused/wrapper why=bindings'))
        ok('RM-ROW-2-PARTIAL-'+k)
    s.bind.clear()
    s.bind.update((name, value) for name, value in kept.items() if name not in lane.KEYS)
    s.freeze()
    mode('RM-ROW-2-LEGACY',args=resume,result='mode=off source=legacy ask=no',bindings=off)
    on = ['--mode','on']
    mode('RM-ROW-3',args=on,sensitive='required',result='stop reason=sensitive')
    mode('RM-ROW-4',None,on,'stop reason=no-row')
    mode('RM-ROW-5','dest=unknown',on,'stop reason=bad-row token=dest=unknown')
    mode('RM-ROW-6',args=on,runrow='off',result='stop reason=no-run')
    mode('RM-ROW-7',args=on)
    mode('RM-ROW-8',args=['--mode','off'],result='mode=off source=argument ask=no',bindings=off)
    mode('RM-ROW-8-TOKEN','bad',['--mode','off'],'mode=off source=argument ask=no token=bad',off)
    mode('RM-ROW-9','off',result='mode=off source=default ask=no',bindings=off)
    mode('RM-ROW-10','bad',result='mode=off source=profile-error ask=no token=bad',bindings=off)
    mode('RM-ROW-11',sensitive='required',result='mode=off source=sensitive ask=no',bindings=off)
    for name,default,args,sel,source,ask in [
        ('','on',[],'on','profile','no'),('-OFF','off',[],'off','profile','no'),
        ('-ASK','ask',[],'off','profile','yes'),('-ANSWER','ask',['--answer','on'],'on','answer','no'),
        ('-DECLINE','ask',['--answer','off'],'off','answer','no')]:
        mode('RM-ROW-12'+name,'dest=codex-search max=4 timeout=60 default='+default,args,
             f'mode={sel} source={source} ask={ask}',('on','codex-search','4','60') if sel=='on' else off)
    mode('RM-ROW-13',runrow='python=relative class=internal',result='mode=off source=no-run ask=no',bindings=off)
    mode('RM-ANSWER-UNEXPECTED',args=['--answer','on'],result='stop reason=bad-mode')
    for label,token in [('UNKNOWN','x=1'),('DUPLICATE','dest=codex-search'),('DEST','dest=bogus'),
                        ('DEFAULT','default=none'),('MAX-0','max=0'),('MAX-6','max=6'),
                        ('TIMEOUT-59','timeout=59'),('TIMEOUT-3601','timeout=3601'),('MODEL','model=x'),
                        ('TOOL','tool=x'),('EFFORT','effort=x')]:
        row = token if label=='DEST' else 'dest=claude-search '+token
        mode('RM-TOKEN-'+label,row,on,'stop reason=bad-row token='+token)
    mode('RM-TOKEN-UNRELATED-DUP',args=on,extra='| Owner | first |\n| Owner | second |\n')
    mode('RM-TOKEN-MISSING','max=1',on,'stop reason=bad-row token=dest=')
    mode('RM-TOKEN-ROW',args=on,result='stop reason=bad-row token=Research',extra='| Research | off |\n')


def generic_terms():
    s = Set('genericcases')
    repos = s.folder/'repos.tsv'
    generic = set(("home root users data media local share shared volume volumes storage disk mount "
                   "temp work workspace workspaces project projects repo repos repositories scratch "
                   "code cache build").split())
    equal(lane.GENERIC_PARTS,generic)
    home = Path('/fixture-account')
    with patch.object(lane,'home_dir',return_value=home):
        for word in sorted(generic):
            roots = dict(CYCLE_HUB_ROOT=f'/{word}/hubvault/{word}',
                         CYCLE_SCRATCH_ROOT=f'/{word}/scratchvault/{word}')
            repos.write_text(f'prj\t/{word}/repovault/{word}\n')
            names = lane.terms(s.folder,s.bind | roots)['binding']
            assert word not in names and {'hubvault','scratchvault','repovault'} <= set(names)
        equal(list(lane.path_terms('/.ＣＡＣＨＥ/_DATA',home)),[])
        ok('RT-GENERIC-SKIP')

        parts = list(lane.path_terms('/data-lake/acme_data/.cache2',home))
        equal(parts,['data-lake','acme_data','.cache2'])
        for sample in ('DATA lake','ACME-data','cache2'):
            equal(lane.question_text_check(sample,{'binding':parts}),'binding')
        ok('RT-GENERIC-COMPOUND')

        repos.write_text('data\t/data/acme/repovault\n')
        bindings = s.bind | dict(CYCLE_HUB_ROOT='/data/hubvault',
                                 CYCLE_SCRATCH_ROOT='/data/scratchvault')
        question = 'How is data preserved?'
        equal(lane.question_text_check(question,lane.terms(s.folder,bindings)),'binding')
        repos.write_text('prj\t/data/acme/repovault\n')
        equal(lane.question_text_check(question,lane.terms(s.folder,bindings)),None)
        ok('RT-GENERIC-KEY')
        equal(list(lane.path_terms('/srv/mnt/tmp',home)),[])
        ok('RT-GENERIC-SHORT-PARTS')
        equal(list(lane.path_terms('/data/acme/hubvault',home)),['acme','hubvault'])
        ok('RT-GENERIC-OUTSIDE-HOME')
        equal(list(lane.path_terms(home/'projects/acme/hubvault',home)),['acme','hubvault'])
        ok('RT-GENERIC-HOME-RELATIVE')

        roots = dict(CYCLE_SCRATCH_ROOT='/data/private-scratch/subharness',
                     CYCLE_HUB_ROOT=str(home/'projects/cycle-skills'))
        groups = lane.terms(s.folder,s.bind | roots)
        names = set(groups['binding'])
        assert {'private-scratch','subharness'} <= names and 'data' not in names
        equal(lane.question_text_check(question,groups),None)
        ok('RT-GENERIC-SUBHARNESS')
        assert 'cycle-skills' in names and 'projects' not in names
        ok('RT-GENERIC-HUB-PROJECTS')

    repos.write_text(f'prj\t{s.home}/data/acme/repovault\n')
    equal(s.call('check-url','https://public.org/data/x'),(0,'URL OK'))
    equal(s.call('check-url','https://public.org/acme/x'),(1,'URL FAIL class=binding'))
    ok('RT-URL-GENERIC')

    account = Path(lane.pwd.getpwuid(os.getuid()).pw_dir)
    repos.write_text(f'prj\t{s.home}/repovault\n')
    bindings = s.bind | {'CYCLE_HUB_ROOT':str(account/'projects/acme')}
    with patch.object(lane,'home_dir',REAL_HOME_DIR):
        expected = lane.terms(s.folder,bindings)
        with patch.dict(os.environ,{'HOME':bindings['CYCLE_HUB_ROOT']}):
            equal(REAL_HOME_DIR(),account)
            collected = lane.terms(s.folder,bindings)
            assert 'acme' in collected['binding']
            equal(collected,expected)
    ok('RT-HOME-NO-ENV')


def questions():
    s = Set('questioncases')
    def check(name,kind=None,**kw):
        s.table(**kw)
        sha = client.digest((s.base/'questions.md').read_bytes())
        equal(s.call('check-questions'),(1,'QUESTIONS FAIL q=1 class='+kind) if kind else
              (0,'QUESTIONS OK n=1 sha='+sha[:12]))
        ok(name)
    for name,term in [('REPO','prj'),('REPO-PATH','repovault'),('HUB','hubvault'),('SCRATCH','scratchvault'),
                      ('HOST','private.forge.test'),('OWNER','forgeowner'),('USER','forgeuser'),('APPROVER','ada'),
                      ('BRANCH','hidden topic'),('SLUG','setslug')]:
        check('RQ-TERM-'+name,'binding',text='Discuss '+term)
    for name,term in [('PROFILE','Secret Group'),('NFKC','Ｓｅｃｒｅｔ Group'),('CASE','sECret gROUp'),
                      ('HYPHEN','secret-group'),('UNDERSCORE','secret_group')]:
        check('RQ-TERM-'+name,'profile',text=term)
    for name,sample in [('ABS','/var/lib'),('TILDE','~/foo'),('URL','https://public.org/path'),
                        ('HOSTNAME','public.org'),('EMAIL','u@public.org'),('HEX','123abcf'),
                        ('HEX-40','abcd1234'*5),('HEX-64','abcd1234'*8),
                        ('IP','192.168.1.10'),('DECISION','D-RR-P2'),('ISSUE','#42')]:
        check('RQ-TERM-'+name,'pattern',text='See '+sample)
    check('RQ-TERM-HINT','profile',hint='secret group')
    with (s.base/'terms.txt').open('a') as f:
        f.write('2021\n')
    check('RQ-TERM-YEAR','profile',year='2021-2024')
    # The approver's name is part of a longer word here. The case is empty without that.
    whole = 'How is Canada governed?'
    equal(s.bind['CYCLE_APPROVER'].lower() in whole.lower(),True)
    check('RQ-TERM-WHOLE',text=whole)
    check('RQ-SERVES-IN-TEXT','pattern',text='D-RR-P2')
    check('RQ-SERVES-IN-TEXT-HINT','pattern',hint='D-RR-P2')
    check('RQ-SERVES-FORM','serves',serves='')
    check('RQ-SERVES-FORM-SENTENCE','serves',serves='a whole sentence')
    check('RQ-SERVES-PASS')
    path = s.base/(ID+'_prompt.md')
    code,line = s.call('build',ID)
    prompt = path.read_bytes()
    sha = client.digest(prompt)
    equal((code,line),(0,'PROMPT OK '+ID+' sha='+sha[:12]))
    equal((s.base/'questions.ok').read_text().splitlines(),[client.digest((s.base/'questions.md').read_bytes())])
    proof_hash = client.digest((s.base/'questions.ok').read_bytes())
    equal((s.base/'prompts.ok').read_text().splitlines(),[f'{ID} {sha} {proof_hash}'])
    groups = lane.terms(s.folder,s.bind)
    scratch = Path(s.bind['CYCLE_SCRATCH_ROOT'])
    equal(scratch.relative_to(TEMP).parts,('questioncases','scratchvault'))
    equal(TEMP.parts[-5:],('data','tmp','archival','standards','durable'))
    equal(list(lane.path_terms(TEMP,TEMP.parents[4])),['archival','standards','durable'])
    equal(lane.question_text_check(prompt.decode(),groups),None)
    ok('RT-REPRO-118')
    assert all(v.encode() in prompt for v in DEFAULT_ROW[:4]) and b'{{' not in prompt
    block = prompt.decode().split('\n\n',1)[0]
    equal(block.splitlines(),['Question: '+DEFAULT_ROW[1],'Years: '+DEFAULT_ROW[2],'Source types: '+DEFAULT_ROW[3]])
    assert b'top-level schema field to "research-brief-1"' in prompt
    assert b'accessed_utc (YYYY-MM-DDThh:mm:ssZ' in prompt
    assert b'url uses the http or https scheme' in prompt
    minimal = Set('minimalfields')
    minimal.table(year='',hint='')
    minimal.ready()
    minimal_prompt = (minimal.base/(ID+'_prompt.md')).read_text()
    equal(minimal_prompt.split('\n\n',1)[0],'Question: '+DEFAULT_ROW[1])
    assert 'Years:' not in minimal_prompt and 'Source types:' not in minimal_prompt
    ok('RP-BUILD')
    t = Set('template-term')
    repos = t.folder/'repos.tsv'
    repos.write_text(f'data\t{t.home}/repovault\n')
    t.ready()
    code, line = t.invoke()
    equal(code,0)
    assert line.startswith(f'RESEARCH {ID} run/completed dest=claude-fetch ')
    t.table(text='How is data preserved?')
    equal(t.call('check-questions'),(1,'QUESTIONS FAIL q=1 class=binding'))
    repos.write_text(f'prj\t{t.home}/repovault\n')
    equal(t.call('check-questions')[0],0)
    repos.write_text(f'data\t{t.home}/repovault\n')
    equal(t.call('build','rq1a2'),(1,'PROMPT FAIL rq1a2 class=binding'))
    ok('RP-BUILD-TEMPLATE-TERM')
    t = Set('label-term')
    (t.folder/'repos.tsv').write_text(f'source\t{t.home}/repovault\n')
    t.ready()
    equal((t.base/(ID+'_prompt.md')).read_bytes(),prompt)
    code, line = t.invoke()
    equal(code,0)
    assert line.startswith(f'RESEARCH {ID} run/completed dest=claude-fetch ')
    t.table(text='Which source documents archival formats?')
    equal(t.call('check-questions'),(1,'QUESTIONS FAIL q=1 class=binding'))
    ok('RP-BUILD-LABEL-TERM')
    assert DEFAULT_ROW[-1].encode() not in prompt
    ok('RQ-SERVES-NOT-SENT')
    before = tree(s.base)
    equal(s.call('build',ID),(1,'PROMPT FAIL '+ID+' class=exists'))
    equal(tree(s.base),before)
    ok('RP-BUILD-EXISTS')
    s.table(serves='D-RR-P3')
    equal(s.call('build','rq1a2'),(1,'PROMPT FAIL rq1a2 class=questions'))
    ok('RQ-SERVES-HASH')
    equal(lane.query_check('site:public.org reviews',groups),None)
    ok('RQ-QUERY-SITE')
    equal(lane.query_check('site:public.org secret group',groups),'profile')
    ok('RQ-QUERY-TERM')
    equal(lane.query_check('abcd1234'*8,groups),'pattern')
    ok('RQ-QUERY-HEX-64')
    (s.base/'terms.txt').unlink()
    equal(s.call('check-questions'),(1,'QUESTIONS FAIL q=0 class=profile'))
    ok('RQ-TERM-MISSING')


def urls():
    s = Set('urlcases')
    base = 'https://example.org'
    cases = [('RFC','https://www.rfc-editor.org/rfc/rfc9110',None),
             ('DOI','https://doi.org/10.1234/1234567',None),('DOI-DOTTED','https://doi.org/10.1109/5.771073',None),
             ('VERSION',base+'/pkg@1.2.3',None),('TERM-SPLIT',base+'/secret/group',None),
             ('FORGE','https://sub.private.forge.test','binding'),
             ('FORGE-BOUNDARY','https://notprivate.forge.test',None),
             ('EMAIL-QUERY',base+'/?q=jane%40example.net','pattern'),('EMAIL-PATH',base+'/jane@example.net','pattern'),
             ('IP-QUERY',base+'/?q=192.168.1.10','pattern'),('IP-PATH',base+'/10.0.0.5','pattern'),
             ('IP-HOST','https://node-192.168.1.10-prod.example.org/','pattern'),
             ('IP-HOST-SUFFIX','https://192.168.1.10.example.org/','pattern'),
             ('VERSION4',base+'/releases/4.18.0.2/notes','pattern'),
             ('SCHEME','ftp://example.org','destination'),('PORT',base+':444','destination'),
             ('USERINFO','https://user@example.org','destination'),('IP-LITERAL','https://8.8.8.8','destination'),
             ('LONG',base+'/'+'x'*2000,'destination')]
    for kind,form in [('HOST','https://{}.example.org/'),('PATH',base+'/{}/more'),('QUERY',base+'/?q={}')]:
        for suffix,term in [('', 'secret-group'),('-ENCODED','%73ecret%2Dgroup')]:
            cases.append(('TERM-'+kind+suffix,form.format(term),'profile'))
    with ExitStack() as stack:
        guards = [stack.enter_context(patch.object(socket,name,side_effect=AssertionError('network call')))
                  for name in ('getaddrinfo','gethostbyname','create_connection')]
        for name,url,kind in [('RU-CHECK-'+n,u,k) for n,u,k in cases]+[
                ('RU-DECODED-TERM',base+'/%73ecret%20group','profile'),
                ('RU-DECODED-EMAIL',base+'/?v=person%40example.org','pattern')]:
            equal(s.call('check-url',url),(1,'URL FAIL class='+kind) if kind else (0,'URL OK'))
            assert all(g.call_count==0 for g in guards)
            ok(name)


def tree(base):
    return {p.relative_to(base):None if p.is_dir() else os.readlink(p) if p.is_symlink() else p.read_bytes()
            for p in base.rglob('*')}


def refusals():
    s = Set('admissioncases')
    def denied(case,reason,cmd='run',identifier=ID,synthetic=False):
        before = tree(s.folder)
        calls = s.calls()
        actual = s.invoke(cmd,identifier) if synthetic else s.call(cmd,identifier,*(['--for','0'] if cmd=='wait' else []))
        equal(actual,(99,'RESEARCH '+identifier+' '+reason))
        equal(tree(s.folder),before)
        equal(s.calls(),calls)
        ok(case)
    for source in ('ENV','BINDING'):
        with patch.dict(os.environ,{'SENSITIVE_POLICY':'on' if source=='ENV' else ''}):
            s.bind['SENSITIVE_POLICY']='on' if source=='BINDING' else ''
            s.freeze()
            for cmd in ('run','wait','status'):
                name = 'RA-SENSITIVE' if (source,cmd)==('ENV','run') else f'RA-SENSITIVE-{source}-{cmd.upper()}'
                denied(name,'refused reason=sensitive-profile',cmd)
    s.bind['SENSITIVE_POLICY']=''
    s.freeze()
    denied('RA-NO-QUESTIONS','refused reason=no-questions')
    s.ready()
    s.table(serves='changed')
    denied('RA-NO-QUESTIONS-STALE','refused reason=no-questions')
    s.table()
    manifest = s.base/'prompts.ok'
    original = manifest.read_bytes()
    manifest.unlink()
    denied('RA-PROMPT-UNLISTED','refused reason=prompt-unlisted')
    manifest.write_bytes(original)
    prompt = s.base/(ID+'_prompt.md')
    original = prompt.read_bytes()
    prompt.write_text('edited')
    denied('RA-PROMPT-UNLISTED-EDITED','refused reason=prompt-unlisted')
    prompt.write_bytes(original)
    s.table(text='Which archival formats preserve images?')
    equal(s.call('check-questions')[0],0)
    denied('RA-PROMPT-STALE','refused reason=prompt-unlisted')
    s.table()
    equal(s.call('check-questions')[0],0)
    term_file = s.base/'terms.txt'
    previous_terms = term_file.read_bytes()
    with term_file.open('a') as stream:
        stream.write('durable\n')
    denied('RA-PROMPT-TERMS','refused reason=prompt-unlisted')
    term_file.write_bytes(previous_terms)
    s.baseline.unlink()
    denied('RA-NO-BASELINE','refused reason=no-baseline')
    s.baseline.touch()
    denied('RA-NO-BASELINE-EMPTY','refused reason=no-baseline')
    s.baseline.unlink()
    s.baseline.symlink_to(prompt)
    denied('RA-NO-BASELINE-SYMLINK','refused reason=no-baseline')
    s.baseline.unlink()
    s.baseline.write_text('base')
    s.bind[lane.KEYS[0]] = 'off'
    s.freeze()
    denied('RA-MODE-OFF','refused/wrapper why=bindings')
    s.bind[lane.KEYS[0]] = 'on'
    for key,value in [('DEST','invalid'),('MAX','6'),('TIMEOUT','59')]:
        binding = 'CYCLE_RESEARCH_'+key
        previous = s.bind[binding]
        s.bind[binding] = value
        s.freeze()
        denied('RA-BINDINGS-'+key,'refused/wrapper why=bindings')
        s.bind[binding] = previous
    s.bind[lane.KEYS[2]] = '1'
    s.freeze()
    for k in ['rq2a1','rq3a1']:
        (s.base/k).mkdir()
    denied('RA-CAP-LAUNCH','refused reason=cap')
    for k in ['rq2a1','rq3a1']:
        (s.base/k).rmdir()
    consumed = s.base/'consumed.tsv'
    consumed.symlink_to(s.base/'absent')
    denied('RA-CAP-CONSUMED-SYMLINK','refused reason=cap')
    consumed.unlink()
    consumed.write_text('rq1a2\trun/failed\nrq1a3\trun/invalid\n')
    denied('RA-CAP','refused reason=cap')
    consumed.unlink()
    denied('RA-NO-CELL','refused reason=no-trusted-cell')
    s.bind[lane.KEYS[1]] = 'codex-search'
    s.script()
    s.freeze()
    denied('RA-CODEX-NO-RISK','refused reason=codex-risk',synthetic=True)
    add = s.risk()
    add.write_text('amendment')
    denied('RA-CODEX-STALE-RISK','refused reason=codex-risk',synthetic=True)
    (s.base/'codex_risk.ok').unlink()
    s.risk()
    before = len(s.calls())
    code,line = s.invoke()
    assert code == 0 and line.startswith('RESEARCH rq1a1 run/completed dest=codex-search exit=0 ')
    calls = s.calls()[before:]
    dispatch = [c for c in calls if c['argv'][:2]==['run','--tool']]
    observers = [c for c in calls if c['argv'][:2] in (['run','wait'],['run','status'])]
    equal(len(dispatch),1)
    equal(len(calls),len(dispatch)+len(observers))
    ok('RA-CODEX-ACCEPTED')
    def root(call,identifier):
        path = s.base/identifier
        equal(stat.S_IMODE(path.stat().st_mode),0o700)
        equal(path.stat().st_uid,os.getuid())
        equal(client.options(call['argv'])['artifact_root'],str(path))
        assert not consumed.exists()
    root(dispatch[0],ID)
    denied('RA-ATTEMPT-ROOT-EXISTS','refused/wrapper why=path',synthetic=True)
    s.ready('rq1a2')
    equal(s.invoke(identifier='rq1a2')[0],0)
    root(s.calls()[-1],'rq1a2')
    ok('RA-ATTEMPT-ROOT')

    s = Set('rowcap')
    with (s.base/'questions.md').open('a') as stream:
        stream.write('| Q2 | How durable is paper? | | | decision |\n')
    s.ready()
    data = (s.base/(ID+'_prompt.md')).read_bytes()
    (s.base/'rq3a1_prompt.md').write_bytes(data)
    proof_hash = client.digest((s.base/'questions.ok').read_bytes())
    with (s.base/'prompts.ok').open('a') as stream:
        stream.write(f'rq3a1 {client.digest(data)} {proof_hash}\n')
    denied('RA-CAP-ROWS','refused reason=prompt-unlisted',identifier='rq3a1')


def risk_cases():
    s = Set('riskcases')
    def bad(name,case):
        before = tree(s.folder)
        equal(s.call('accept-risk',name),(99,'RESEARCH - refused/wrapper why=risk'))
        equal(tree(s.folder),before)
        ok('RA-ACCEPT-RISK-'+case)
    bad('state.md','NAME')
    name = 'commission_addendum_2.md'
    (s.folder/name).symlink_to(s.baseline)
    bad(name,'SYMLINK')
    (s.base/name).touch()
    bad('research/'+name,'SUBDIR')
    add = s.risk()
    equal(client.read_json(s.base/'codex_risk.ok'),dict(file=add.name,sha256=client.digest(add.read_bytes())))
    ok('RA-ACCEPT-RISK')
    bad(add.name,'EXISTS')


def results():
    for name,cfg,code in [('completed',dict(events=[0,255,10]),0),('failed',dict(child_exit=124),3),
                          ('invalid',dict(invalid=True),4),('refused',dict(refusal='not-approved'),2),
                          ('held',dict(refusal='not-approved',exit=1),23)]:
        s = Set('outcome-'+name)
        s.ready()
        s.script(**cfg)
        rc,line = s.invoke()
        equal(rc,code)
        if name == 'held':
            equal(line,'RUN rq1a1 held obs=22 run=- ref=not-approved adm=- warn=-')
        else:
            verdict = client.read_json(s.base/ID/(ID+'_run_verdict.json'))
            fields = verdict['line'].split()
            assert fields[-2].startswith('adm=') and fields[-1].startswith('warn=')
            expected = ' '.join(fields[3:8] + fields[-2:])
            equal(line,f'RESEARCH {ID} run/{name} dest=claude-fetch '+expected)
            equal(s.invoke('status'),(code,line))
            equal(s.invoke('status'),(code,line))
        consumed = s.base/'consumed.tsv'
        if name in ('failed','invalid'):
            equal(consumed.read_text(),ID+'\trun/'+name+'\n')
        else:
            assert not consumed.exists()
        if name=='completed':
            equal(s.outcomes(),[('research/'+ID,'completed')])
            equal((s.base/ID/(ID+'_log.txt.events')).read_bytes(),bytes(cfg['events']))
        ok('RR-LINES-'+name.upper())
    s = Set('live-started')
    s.ready()
    rd, wr = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(rd)
        try:
            sys.stdout = os.fdopen(wr,'w')
            s.script(supervisor_pid=os.getpid(),hold_after_record=True)
            code = s.invoke(live=True)
            sys.stdout.flush()
        except BaseException:
            os._exit(1)
        os._exit(code)
    os.close(wr)
    try:
        with os.fdopen(rd) as stream:
            assert select.select([stream],[],[],8)[0], 'started line timed out'
            line = stream.readline().strip()
            record = client.read_json(s.base/ID/(ID+'_receipt.json.run'))
            prefix = record['run_id'][:12]
            equal(line,f'RESEARCH {ID} started run={prefix} pid={pid}')
            fd = os.open(s.base,os.O_DIRECTORY)
            try:
                fcntl.flock(fd,fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd)
            status = subprocess.run([HERE/'research_lane.sh','status',s.folder,ID],
                                    env=s.wrapper_env,capture_output=True,text=True,timeout=5)
            equal((status.returncode,status.stdout.strip()),(20,f'RUN {ID} running obs=22 run={prefix}'))
            equal(os.waitpid(pid,os.WNOHANG),(0,0))
    finally:
        (s.home/'release').touch()
        _, status = os.waitpid(pid,0)
    equal(os.waitstatus_to_exitcode(status),20)
    ok('RR-LIVE-STARTED')
    for invalid_pid in (False, True):
        s = Set('fallback-spawn' if invalid_pid else 'fallback-supervisor')
        s.ready()
        s.script(supervisor_pid=os.getpid())
        receipt = s.base/ID/(ID+'_receipt.json.run')

        def quiet_start(launch, status, code):
            if status.startswith('started '):
                return code
            if invalid_pid and status.startswith('running '):
                # Corrupt the fixture after liveness is established, before report reads it.
                record = client.read_json(receipt)
                record['supervisor']['pid'] = 0
                receipt.write_text(json.dumps(record))
            return client.Client.print(launch, status, code)

        with patch.object(lane.LaunchClient,'print',quiet_start):
            result = capture(lambda: s.invoke(live=True))
        record = client.read_json(receipt)
        spawn_pid = client.read_json(s.base/ID/(ID+'_run_spawn.json'))['pid']
        equal(record['supervisor']['pid'],0 if invalid_pid else os.getpid())
        assert spawn_pid != os.getpid()
        pid = spawn_pid if invalid_pid else record['supervisor']['pid']
        equal(result,(20,f"RESEARCH {ID} started run={record['run_id'][:12]} pid={pid}"))
    ok('RR-STARTED-FALLBACK')
    s = Set('livingcase')
    s.ready()
    # The stub record names this live fixture process as its background supervisor.
    with subprocess.Popen([sys.executable,'-B',Path(__file__).with_name('stub_router.py'),
                           '--fixture-supervisor'],stdin=subprocess.PIPE) as child:
        try:
            s.script(supervisor_pid=child.pid)
            code,line = s.invoke()
            rec = client.read_json(s.base/ID/(ID+'_receipt.json.run'))
            prefix = rec['run_id'][:12]
            equal((code,line),(20,f'RESEARCH {ID} started run={prefix} pid={child.pid}'))
            equal(s.invoke('status'),(20,f'RUN {ID} running obs=22 run={prefix}'))
            with patch.object(client.Client,'snapshot',side_effect=OSError('injected reading failure')):
                equal(s.invoke('wait',seconds=1),(20,f'RUN {ID} running obs=- run={prefix}'))
            ok('RR-LINES-LIVE-EXCEPTION')
        finally:
            child.stdin.close()
            child.wait()
    code,line = s.invoke('wait')
    assert code==0 and ' run/completed ' in line
    (s.base/ID/(ID+'_out.md')).write_text('changed')
    equal(s.invoke('status'),(4,'RUN rq1a1 quarantined why=output was=completed'))
    ok('RR-LINES-QUARANTINED')
    ok('RR-LINES')
    s = Set('dispatchfailure')
    s.ready()
    before = s.calls()
    with patch.object(client.Client,'spawn',side_effect=OSError('injected spawn failure')):
        equal(s.invoke(),(23,'RUN rq1a1 held obs=- run=- ref=- adm=- warn=-'))
    equal(s.calls(),before)
    assert (s.base/ID/(ID+'_run_request.json')).is_file() and not (s.base/'consumed.tsv').exists()
    equal(s.outcomes(),[('research/'+ID,'held')])
    ok('RR-LINES-DISPATCH-EXCEPTION')


def wrappers():
    s = Set('wrappercases')
    path = str(s.folder)
    alias = s.home/'alias'
    alias.symlink_to(s.folder)
    calls = s.calls()
    for env in [s.wrapper_env, {k:v for k,v in s.wrapper_env.items() if k!='CYCLE_PYTHON'}]:
        for value in [path,path+'/']:
            equal(s.shell(['run',value,ID],env),(99,'RESEARCH rq1a1 refused reason=no-questions'))
        for value in [os.path.relpath(path),str(alias),path+'//']:
            equal(s.shell(['run',value,ID],env),(99,'RESEARCH rq1a1 refused/wrapper why=set'))
    profile = s.home/'profile'
    profile.write_text('| Research | off |\n')
    frozen_env = dict(s.wrapper_env)
    del frozen_env['CYCLE_PYTHON']
    args = ['resolve','--profile',str(profile),'--mode','on']
    research_row = '| Research | dest=claude-fetch |\n'
    explicit = f'| Explicit run | class=internal python={ANCHOR} |\n'
    profile.write_text(research_row+explicit)
    equal(s.shell(args,frozen_env),(0,'RESEARCH-MODE mode=on source=argument ask=no\n' +
                                    '\n'.join(f'{k}={s.bind[k]}' for k in lane.KEYS)))
    equal(s.shell(args+['--resume='+path],frozen_env),(99,'RESEARCH - refused/wrapper why=bindings'))
    ok('RW-RESOLVE-PROFILE-PYTHON')
    for row in ('', explicit*2, '| Explicit run | class=internal |\n',
                *(f'| Explicit run | python={value} |\n' for value in
                  ('relative', str(profile), str(s.home/'missing'), str(s.home), '/~/bin/python'))):
        profile.write_text(research_row+row)
        equal(s.shell(args,frozen_env),(99,'RESEARCH - refused/wrapper why=bindings'))
    ok('RW-RESOLVE-NO-PYTHON')
    equal(s.shell(['resolve','--resume',path],frozen_env),
          s.shell(['resolve','--profile',str(profile),'--resume',path],s.wrapper_env))
    equal(s.shell(['resolve'],s.wrapper_env),(99,'RESEARCH - refused/wrapper why=usage'))
    ok('RM-RESUME-NO-PROFILE')
    for value in [path,path+'/']:
        code,line = s.shell(['resolve','--profile',str(profile),'--resume',value],frozen_env)
        equal(code,0)
        equal(line.splitlines()[0],'RESEARCH-MODE mode=on source=frozen ask=no')
    for value in [os.path.relpath(path),str(alias),path+'//']:
        equal(s.shell(['resolve','--profile',str(profile),'--resume',value],frozen_env),
              (99,'RESEARCH - refused/wrapper why=set'))
    equal(s.calls(),calls)
    plan = s.home/'plan'
    plan.write_text('')
    sealed = b'| ID | Label |\n| --- | --- |\n'
    (s.base/'sample.sealed.1').write_bytes(sealed)
    client.publish(s.base/'brief.json',dict(claims=[],sample_attempt=1,sample_sha256=client.digest(sealed)))
    for env in (s.wrapper_env,frozen_env):
        for brief in (str(s.base/'brief.json'),path+'/research/./brief.json',str(alias/'research/brief.json'),path+'/brief.json'):
            expected = (0,'CITES OK n=0') if brief==str(s.base/'brief.json') else (99,'RESEARCH - refused/wrapper why=set')
            equal(s.shell(['cite-check',str(plan),brief],env),expected)
    ok('RW-SET')
    params = {'resolve':{'profile','mode','resume','answer'},'build':{'folder','id'},
              'status':{'folder','id'},'wait':{'folder','id','seconds'},'run':{'folder','id'},
              'check-url':{'folder','url'},'check-questions':{'folder'},'accept-risk':{'folder','name'}}
    params.update(gate={'folder','id'},verify={'folder','id','fetch_fixture'},merge={'folder'},
                  freeze={'folder'},**{'sample-plan':{'folder'},'cite-check':{'plan','brief','post'}})
    equal(lane.RULES,{})
    subs = next(a.choices for a in lane.parser()._actions if isinstance(a,argparse._SubParsersAction))
    equal(set(subs),set(params))
    for cmd,p in subs.items():
        equal({a.dest for a in p._actions},params[cmd]|{'help'})
        code,helptext = s.shell([cmd,'--help'])
        equal(code,0)
        assert all(t not in helptext for t in ('verify_capture','--argv','--accessor','--configurations',
                                               '--rules','--transport','--data-class','--dest','--model','--effort','--timeout'))
    source = (HERE/'research_lane.py').read_text()
    def check_module(path):
        keys = set()
        for n in ast.walk(ast.parse(path.read_text())):
            if isinstance(n,ast.Attribute):
                assert n.attr not in ('home','expanduser'), n.attr
                assert n.attr not in ('verify_capture','build_request','environ','environb','getenvb')
            if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='getenv':
                keys.add(n.args[0].value)
        equal(keys,{'CYCLE_SCRATCH_ROOT','SENSITIVE_POLICY'})
    check_module(HERE/'research_lane.py')
    mutated = s.home/'mutated_lane.py'
    mutated.write_text(source+'\nPath.home()\n')
    try:
        check_module(mutated)
    except AssertionError as exc:
        equal(exc.args,('home',))
    else:
        raise AssertionError('Path.home() escaped the environment check')
    ok('RL-NO-ENTRY')


def baseline():
    modes()
    generic_terms()
    questions()
    urls()
    refusals()
    risk_cases()
    results()
    wrappers()


FIXTURE = HERE/'fixtures/research/fetch'
URL = 'https://example.org/paper'
QUOTE = 'The public archive preserves the original document for future readers.'
START = '2026-12-05T20:49:41.772369Z'
FINISH = '2026-12-05T20:49:46.271894Z'


def document(url=URL):
    source = dict(title='Paper',authors='Archivist',venue='Journal',published='2026',url=url,doi=None)
    c = dict(id='C1',claim='The archive preserves documents.',question='Q1',accessed_utc=START[:19]+'Z',
             quote=QUOTE,source=source,grade='A',provenance='fetched',labels=[])
    return dict(schema='research-brief-1',claims=[c],gaps=[dict(question='Q1',text='No later data')])


def content(brief,groups):
    return lane.content_check(b'heading { broken\n'+json.dumps(brief).encode()+b' trailing {}','Q1',groups,START,FINISH)


def schema_cases():
    groups = {'profile':['secret group']}
    good = document()
    equal(content(good,groups)[:2],('pass',None))
    ok('RC-FIRST-COMPLETE')
    equal(lane.content_check(b'{broken','Q1',groups,START,FINISH)[:2],('fail','schema'))
    equal(lane.content_check(b'{} '+json.dumps(good).encode(),'Q1',groups,START,FINISH)[:2],('fail','schema'))
    ok('RC-FIRST-OBJECT')
    good['claims'][0]['labels'] = ['contested','conflicts:C1']+['weak:'+reason for reason in
            ['single-study','small-sample','indirect','dated','vendor-interest','secondary-citation']]
    equal(content(good,groups)[0],'pass')
    ok('RC-LABELS-VALID')
    for field,val in [('schema','other'),('claims',{}),('gaps',{}),('gaps',[{'question':'Q2','text':''}]),
                      ('gaps',[{'question':'Q1','text':None}])]:
        bad = good | {field:val}
        equal(content(bad,groups)[:2],('fail','schema'))
        ok('RC-'+{'schema':'SCHEMA','claims':'CLAIMS','gaps':'GAPS' if field!='gaps' or val=={} else
                  'GAP-QUESTION' if val[0]['question']=='Q2' else 'GAP-TEXT'}[field])
    cases = [('QUESTION','question','Q2'),('ID','id','1'),('GRADE','grade','E'),
             ('PROVENANCE','provenance','unknown'),('LABEL','labels',['weak:other']),
             ('LABELS','labels','contested'),('CONFLICT','labels',['conflicts:C2']),
             ('QUOTE-39','quote','A'*39),('QUOTE-601','quote','B'*601),('CLAIM','claim',False),
             ('ACCESSED-FORM','accessed_utc',START),('BEFORE','accessed_utc',START[:17]+'40Z'),
             ('AFTER','accessed_utc',START[:17]+'47Z')]
    for name,key,value in cases:
        bad = document()
        bad['claims'][0][key] = value
        equal(content(bad,groups)[:2],('fail','schema'))
        ok('RC-'+name)
    for key in good['claims'][0]:
        bad = document()
        del bad['claims'][0][key]
        equal(content(bad,groups)[:2],('fail','schema'))
        ok('RC-MISSING-'+key.upper())
    for key in good['claims'][0]['source']:
        bad = document()
        bad['claims'][0]['source'][key] = 13
        equal(content(bad,groups)[:2],('fail','schema'))
        ok('RC-SOURCE-'+key.upper())
    for name,ids in [('13',range(1,14)),('DUPLICATE',[1,1])]:
        bad = good | dict(claims=[good['claims'][0]|dict(id=f'C{i}') for i in ids])
        equal(content(bad,groups)[:2],('fail','schema'))
        ok('RC-'+name)
    for key in ('url','doi'):
        bad = document()
        bad['claims'][0]['source'][key] = (URL+'/' if key=='url' else '10.1234/')+'secret-group'
        equal(content(bad,groups)[:2],('safety','url'))
        trans = lane.FixtureTransport(FIXTURE)
        equal(lane.verify_brief(bad,{},trans,groups,TEMP/'unused')['safety'],True)
        equal((trans.lookups,trans.dispatches),([],[]))
        ok('RC-PRIVATE-'+key.upper())
    for date in ('2026-13','2026-02-30','2026/01'):
        bad = document()
        bad['claims'][0]['source']['published'] = date
        equal(content(bad,groups)[:2],('fail','schema'))
    ok('RC-PUBLISHED')
    equal(content(document('ftp://example.org'),groups)[2]['destination_marks'],{'C1':'unverifiable:http'})
    ok('RC-DESTINATION')


def dispatch_cases():
    s = Set('fetches')
    groups = lane.terms(s.folder,s.bind)
    def check(name,url=URL,result='verified',addresses=None,responses=None,page=None,quote=QUOTE,
              route='unknown',sent=None,looked=None,doi=None):
        t = lane.FixtureTransport(FIXTURE)
        t.addresses.update(addresses or {})
        t.responses.update(responses or {})
        if page is not None:
            t.responses[url] = dict(status=200,body=page)
        brief = document(url)
        brief['claims'][0].update(quote=quote)
        brief['claims'][0]['source']['doi'] = doi
        checked = content(brief,groups)
        expected = 'safety' if result=='unverifiable:privacy' and not responses else 'pass'
        if 40<=len(quote)<=600:
            equal(checked[0],expected)
        got = lane.verify_brief(brief,{url:route},t,groups,s.base/'fetch')
        rec = got['claims'][0]
        equal((rec['verification'],rec['route'],rec['provenance_unsupported']),(result,route,route!='fetched'))
        equal(got['safety'],result=='unverifiable:privacy')
        if sent is not None:
            equal([d['url'] for d in t.dispatches],sent)
        if looked is not None:
            equal(t.lookups,looked)
        for d in t.dispatches:
            equal((d['method'],d['headers'],d['timeout']),('GET',{'User-Agent':'ResearchVerifier'},20))
            assert d['address'] in t.addresses[lane.urlsplit(d['url']).hostname]
        if result=='verified':
            assert rec['matched_chars']>=40 and 0<len(rec['window'])<=300
        if name.startswith('RV-FORM'):
            equal(rec['reason'],'quote-form')
        ok(name)
    robots = 'https://example.org/robots.txt'
    for name,url in [('RFC-PASS','https://www.rfc-editor.org/rfc/rfc9110'),
                     ('DOI-PASS','https://doi.org/10.1234/1234567'),('DOI-DOTTED-PASS','https://doi.org/10.1109/5.771073'),
                     ('VERSION-PASS','https://example.org/pkg@1.2.3'),('TERM-SPLIT','https://example.org/secret/group')]:
        host = lane.urlsplit(url).hostname
        robot = lane.urljoin(url,'/robots.txt')
        doi = url.split('doi.org/')[-1] if name.startswith('DOI') else None
        responses = {robot:dict(status=404),url:dict(status=200,body=QUOTE)}
        if doi:
            responses[URL] = dict(status=404)
        check('RU-'+name,URL if doi else url,addresses={host:['8.8.8.8']},responses=responses,
              sent=([robots,URL] if doi else [])+[robot,url],doi=doi)
    for name,form in [('HOST','https://{}.example.org'),('PATH',URL+'/{}'),('QUERY',URL+'?q={}')]:
        for suffix,term in [('', 'secret-group'),('-ENCODED','%73ecret%2Dgroup')]:
            check('RU-TERM-'+name+suffix,form.format(term),'unverifiable:privacy',sent=[],looked=[])
    for name,url in [('EMAIL-QUERY',URL+'?v=jane%40example.net'),('EMAIL-PATH',URL+'/jane@example.net'),
                     ('IP-QUERY',URL+'?v=192.168.1.10'),('IP-PATH',URL+'/10.0.0.5'),
                     ('IP-HOST','https://node-192.168.1.10-prod.example.org/'),
                     ('IP-HOST-SUFFIX','https://192.168.1.10.example.org/'),('VERSION4-SAFETY',URL+'/4.18.0.2')]:
        equal(s.call('check-url',url),(1,'URL FAIL class=pattern'))
        check('RU-'+name,url,'unverifiable:privacy',sent=[],looked=[])
        if name.startswith('IP-HOST'):
            check('RU-'+name+'-REDIRECT',result='unverifiable:privacy',responses={URL:dict(status=302,location=url)},
                  sent=[robots,URL],looked=['example.org']*2)
    for name,url in [('SCHEME','ftp://example.org'),('PORT','https://example.org:444'),('USERINFO','https://u@example.org'),
                     ('IP-LITERAL','https://8.8.8.8'),('LENGTH',URL+'x'*2000)]:
        check('RF-'+name,url,'unverifiable:http',sent=[],looked=[])
    check('RF-FRAGMENT',URL+'#fragment',sent=[robots,URL])
    for name,addr in [('LOOPBACK','127.0.0.1'),('PRIVATE','10.0.0.1'),('LINK-LOCAL','169.254.1.2'),
                      ('CARRIER-NAT','100.64.0.1'),('MULTICAST','224.0.0.1'),('UNSPECIFIED','::')]:
        check('RF-'+name,result='unverifiable:http',addresses={'example.org':[addr]},sent=[],looked=['example.org'])
    for name,status,body,allow in [('DISALLOW',200,'User-agent: *\nDisallow: /',False),('FAILURE',500,'',False),
                                  ('404',404,'',True),('410',410,'',True)]:
        check('RF-ROBOTS-'+name,result='verified' if allow else 'unverifiable:robots',
              responses={robots:dict(status=status,body=body)},sent=[robots,URL] if allow else [robots])
    policy = {robots:dict(status=200,body='User-agent: *\nDisallow: /private')}
    check('RF-ROBOTS-ALLOW',responses=policy,sent=[robots,URL])
    check('RF-ROBOTS-ALLOW-PRIVATE','https://example.org/private/paper','unverifiable:robots',
          responses=policy,sent=[robots])
    chain = [URL]+[URL+str(i) for i in range(1,7)]
    redirects = {u:dict(status=302,location=v) for u,v in zip(chain,chain[1:])}
    check('RF-FIVE-REDIRECTS',responses=redirects|{chain[5]:dict(status=200,body=QUOTE)},sent=[robots]+chain[:6])
    check('RF-SIX-REDIRECTS',result='unverifiable:http',responses=redirects,sent=[robots]+chain[:6])
    check('RF-ROBOTS-ONCE',responses={URL:redirects[URL],chain[1]:dict(status=200,body=QUOTE)},sent=[robots]+chain[:2])
    check('RF-REDIRECT-RECHECK',result='unverifiable:http',responses={URL:dict(status=301,location='ftp://example.org')},
          sent=[robots,URL],looked=['example.org']*2)
    for name,reason,response in [('TIMEOUT','timeout',dict(delay=21)),('SIZE','size',dict(body='x'*(5*1024*1024+1))),
                                 ('TYPE','type',dict(type='image/png')),('PDF','pdf',dict(type='application/pdf')),
                                 ('PAYWALL','paywall',dict(status=402))]:
        check('RF-'+name,result='unverifiable:'+reason,responses={URL:dict(status=200)|response},sent=[robots,URL])
    check('RF-ROBOTS-REDIRECT',responses={robots:dict(status=301,location='/policy'),
          'https://example.org/policy':dict(status=200,body='User-agent: *\nDisallow: /paper')},
          result='unverifiable:robots',sent=[robots,'https://example.org/policy'])
    check('RF-REDIRECT-MALFORMED',result='unverifiable:http',responses={URL:dict(status=302,location='http://[oops')},
          sent=[robots,URL],looked=['example.org']*2)
    check('RF-MIXED-ADDRESSES',result='unverifiable:http',addresses={'example.org':['8.8.8.8','127.0.0.1']},
          sent=[],looked=['example.org'])
    brief = document()
    brief['claims'].append(brief['claims'][0]|dict(id='C2'))
    transport = lane.FixtureTransport(FIXTURE)
    result = lane.verify_brief(brief,{'https://EXAMPLE.ORG:443/paper#page':'fetched'},transport,groups,s.base/'fetch')
    equal([r['route'] for r in result['claims']],['fetched']*2)
    equal([d['url'] for d in transport.dispatches],[robots,URL])
    equal(result['fetches'],1)
    ok('RF-SHARED-CHAIN')
    check('RF-HEADERS',sent=[robots,URL])
    filler = ' archive'*100
    for name,page,result in [('ABSENT',QUOTE+filler,'not-found'),('PRESENT',QUOTE+' maybe'+filler,'verified'),
                            ('BEFORE','maybe '+QUOTE+filler,'not-found')]:
        check('RV-SHORT-'+name,quote=QUOTE+' … maybe',page=page,result=result)
    for name,quote in [('SEGMENT',('abcdefghijklmno ... '*2)+'abcdefghijklmno'),
                       ('MINIMUM','x'*39),('ELLIPSES',QUOTE+' ... a ... b ... c ... d')]:
        check('RV-FORM-'+name,quote=quote,result='not-found',sent=[],looked=[])
    check('RV-FRACTION',quote='a'*40+' [...] [...] [...]',page='a'*40)
    check('RV-FRACTION-BELOW',quote='a'*24+' [...] [...] [...]',page='a'*24,result='not-found',sent=[],looked=[])
    for span in (3000,3001):
        page = QUOTE.ljust(span-3,'x')+'end'
        check(f'RV-SPAN-{span}',quote=QUOTE+' [...] end',page=page,result='verified' if span==3000 else 'not-found')
    check('RV-SPAN',quote=QUOTE+' [...] end',page=QUOTE+'x'*3000+'end',result='not-found')
    check('RV-OVERLAP',quote='a'*40+'...aaaa',page='a'*40+filler,result='not-found')
    check('RV-NORMALISE',quote='Ａ “Public” archive—preserves the original document.',
          page='a "public"  ar\xadchive-preserves\nthe original DOCUMENT.',route='search-summary')
    check('RV-ROUTE-FETCHED',route='fetched')
    check('RV-SHORT-MISSING-QUALIFIER',quote=QUOTE+' ... except',page=QUOTE,result='not-found')
    check('RV-SHORT-PAGE',page='different',result='unverifiable:js')


def setup(name,dest='claude-fetch',**cfg):
    s = Set(name)
    s.bind[lane.KEYS[1]] = dest
    s.freeze()
    s.script(**cfg)
    s.ready()
    if dest=='codex-search':
        s.risk()
    return s


def web_cases():
    def command(s,cmd):
        args = [cmd,str(s.folder),ID] + (['--for','1'] if cmd=='wait' else [])
        rc,output = s.shell(args)
        return rc,output.splitlines()[-1]

    def attempt(name,dest,outcome,code,control=False,**cfg):
        s = setup('web-'+name,dest,**cfg)
        if control:
            before = s.calls()
            equal(command(s,'run'),(99,f'RESEARCH {ID} refused reason=no-trusted-cell'))
            equal(s.calls(),before)
            assert not (s.base/ID).exists()
        cell = s.home/'cell.json'
        client.publish(cell,s.cell_config())
        s.wrapper_env.update(CYCLE_PYTHON=str(Path(ANCHOR).with_name('trusted_python')),
                             RESEARCH_FIXTURE_CELL=str(cell))
        rc,line = command(s,'run')
        equal(rc,code)
        assert line.startswith(f'RESEARCH {ID} run/{outcome} dest={dest} '),line
        for cmd in ('status','wait'):
            equal(command(s,cmd),(code,line))
        if outcome == 'invalid':
            verdict = client.read_json(s.base/ID/(ID+'_run_verdict.json'))
            equal((verdict['step'],verdict['verdict']),(7,'invalid'))
            equal(command(s,'status'),(code,line))
        if outcome in ('invalid','failed'):
            equal((s.base/'consumed.tsv').read_text(),f'{ID}\trun/{outcome}\n')
        return s

    def duplicate(s):
        before,calls = tree(s.base),s.calls()
        equal(command(s,'run'),(99,f'RESEARCH {ID} refused/wrapper why=path'))
        equal(tree(s.base),before)
        equal(s.calls(),calls)
        equal(list((s.base/ID).glob('*_run_request.json')),[s.base/ID/(ID+'_run_request.json')])

    for dest,artifact in [('codex-search','log'),('codex-search','events'),
                          ('claude-search','events'),('claude-fetch','events')]:
        s = attempt(dest+'-'+artifact,dest,'completed',0,control=True)
        duplicate(s)
        folder = s.base/ID
        path = folder/(ID + ('_log.txt' if artifact=='log' else '_log.txt.events'))
        original = path.read_bytes()
        path.write_bytes(bytes([original[0]^1])+original[1:])
        marker = folder/(ID+'_run_quarantine.json')
        snapshot = None
        for restored in (False,True):
            if restored:
                path.write_bytes(original)
            for cmd in ('status','wait'):
                equal(command(s,cmd),(4,f'RUN {ID} quarantined why={artifact} was=completed'))
                state = marker.read_bytes(),marker.stat().st_mtime_ns
                if snapshot is None:
                    snapshot = state
                equal(state,snapshot)
        duplicate(s)
        report = subprocess.check_output([HERE/'explicit_run.sh','admissions',s.folder],env=s.env,text=True)
        equal(report.splitlines()[-1],f'NOT-PROVED {ID} quarantined -')
        ok('RR-WEB-'+dest.upper()+'-'+artifact.upper())

    for name,dest,cfg in [
            ('codex-format','codex-search',dict(events_format='claude-web-events/1')),
            ('claude-format','claude-search',dict(events_format='codex-web-log/1')),
            ('codex-unknown','codex-search',dict(events_format='future')),
            ('claude-unknown','claude-fetch',dict(events_format='future')),
            ('log','codex-search',dict(flip_log=True)),
            ('log-format','codex-search',dict(flip_log=True,events_format='claude-web-events/1')),
            ('digest','claude-fetch',dict(flip_archive=True)),
            ('missing','claude-search',dict(missing_archive=True)),
            ('null','claude-fetch',dict(null_events=True)),
            ('path','codex-search',dict(events_path=None)),
            ('wrong-path','claude-search',dict(events_path='other')),
            ('bytes','claude-fetch',dict(events_bytes=1)),
            ('failed-null-path','codex-search',dict(child_exit=1,null_events=True,events_path='other')),
            ('failed-format','claude-fetch',dict(child_exit=1,events_format='future')),
            ('refused-format','claude-search',dict(verified_refusal='not-approved',events_format='future'))]:
        s = attempt(name,dest,'invalid',4,**cfg)
        if name in ('digest','missing'):
            (s.base/ID/(ID+'_log.txt.events')).write_bytes(b'{}\n')
            equal(command(s,'status'),(4,f'RUN {ID} quarantined why=events was=invalid'))
        ok('RR-WEB-INVALID-'+name.upper())
    attempt('failed','claude-fetch','failed',3,child_exit=1,null_events=True)
    attempt('failed-codex','codex-search','failed',3,child_exit=1,null_events=True)
    attempt('redacted','codex-search','completed',0,events_path='[redacted]')
    ok('RR-WEB-NULL-FAILED')
    ok('RR-WEB-REDACTED')


def gate_cases():
    def consumed(s):
        p = s.base/'consumed.tsv'
        return p.read_text().splitlines() if p.exists() else []

    def failed(s,why,cmd=None):
        rc,line = (cmd or s.invoke)('gate')
        equal(rc,1)
        assert ' gate/fail ' in line and line.endswith(' why='+why),line
        equal(consumed(s),[ID+'\tgate/fail'])
        return rc,line

    def rule_mocks():
        return {dest:Mock(side_effect=AssertionError) for dest in lane.DEST}

    def quarantined(s,kind):
        before = consumed(s)
        with patch.dict(lane.RULES,rule_mocks()) as rules:
            for cmd in ('gate','verify'):
                equal(s.invoke(cmd),(4,f'RUN {ID} quarantined why={kind} was=completed'))
            for rule in rules.values():
                rule.assert_not_called()
        equal(consumed(s),before)

    log = TEMP/'role.log'
    log.write_bytes((HERE/'fixtures/explicit/real/c01/c01_stdout.log').read_bytes())
    args = ['bash',HERE/'gate.sh',log,'--sandbox','read-only','--model','gpt-6.2-astra',
            '--workdir','/home/dev/projects/cycle-skills','--tier','medium']
    def ordinary():
        res = subprocess.run(args,text=True,capture_output=True)
        return res.returncode,res.stdout.strip()
    equal(ordinary(),(0,'PASS bwrap=0'))
    with log.open('a') as f:
        f.write('web search: reference\n')
    equal(ordinary(),(1,'FAIL web search events: 1'))
    ok('RG-ORDINARY-REJECTS-RESEARCH')
    for dest in sorted(lane.DEST):
        s = setup('missing-'+dest,dest)
        equal(s.invoke()[0],0)
        first = failed(s,'events-incomplete')
        ok('RG-NO-RULE-'+dest.upper())
    ok('RG-RESEARCH-REJECTS-PLAIN')
    equal(s.invoke('gate'),first)
    equal(consumed(s),[ID+'\tgate/fail'])
    ok('RG-REPEAT')
    equal(s.invoke('verify'),(99,f'RESEARCH {ID} refused/wrapper why=state'))
    ok('RV-REQUIRES-GATE')
    (s.base/ID/(ID+'_log.txt.events')).write_bytes(b'late')
    quarantined(s,'events')
    ok('RG-CHANGED-EVENTS')

    for name,output in [('absent',None),('present',json.dumps(document()))]:
        s = setup('rule-output-'+name,events=list(b'arbitrary'),output=output)
        rc,line = s.invoke()
        assert rc==0 and ' run/completed ' in line,line
        rule = Mock(return_value=('pass',None,{'searches':1,'fetches':0},{},True))
        with patch.dict(lane.RULES,{'claude-fetch':rule}), patch.object(lane,'content_check',wraps=lane.content_check) as check:
            if output is None:
                with patch.object(lane,'gate',side_effect=lane.EvidenceChanged('output')):
                    equal(s.invoke('gate'),(99,f'RESEARCH {ID} refused/wrapper why=state'))
                failed(s,'schema')
                check.assert_not_called()
            else:
                equal(s.invoke('gate'),(0,f'RESEARCH {ID} gate/pass dest=claude-fetch ver=2.1.336 searches=1 fetches=0 claims=1'))
                check.assert_called_once()
                equal(check.call_args.args[0],output.encode())
                equal(consumed(s),[])
        rule.assert_called_once()
        assert not (s.base/ID/(ID+'_run_quarantine.json')).exists()
    ok('RG-RULE-NO-OUTPUT')

    for name,config in [('RESIDUE',dict(residue=True)),('SANDBOX',dict(fields=dict(sandbox='workspace-write'))),
                        ('SERVICE-TIER',dict(fields=dict(service_tier='priority'))),('BLOCKED-TOOLS',dict(fields=dict(blocked_tools=['Read']))),
                        ('WEB-SWITCH',dict(fields=dict(web='none'))),
                        ('CELL-REMOVED',{}),('STALE-PROMPT',{}),('STALE-PROMPT-REFRESHED',{})]:
        s = setup(name,**config)
        equal(s.invoke()[0],0)
        if name.startswith('STALE-PROMPT'):
            s.table(text='How long do documents last?')
        if name=='STALE-PROMPT-REFRESHED':
            equal(s.call('check-questions')[0],0)
        failed(s,'router',(lambda cmd:s.call(cmd,ID)) if name=='CELL-REMOVED' else None)
        ok('RG-A-'+name)
    for name,router,version in [('old','0.24.1','2.1.337'), ('old-suffix','0.24.1','2.1.337-beta'),
                                ('0250','0.25.0','2.1.337-beta')]:
        s = setup('claude-version-'+name,version=router,fields=dict(tool_version=version))
        (s.folder/'run_status.json').unlink()
        rc,line = capture(client.Client(s.folder,'probe',s.bind,lane.versions()).check)
        equal(rc,99)
        assert line.startswith(f'RUN probe check/unavailable ver={router} ') and line.endswith(' why=version')
        ok('RG-CLAUDE-VERSION-'+name.upper())
    for name,router,version,status,code in [
            ('proved','0.26.0','2.1.337-beta','proved',0),
            ('untested','0.26.0','2.1.337-beta','untested',0),
            ('admitted','0.26.0','2.1.337-beta','admitted',0),
            ('missing','0.26.0','2.1.337-beta',None,5),
            ('unknown','0.26.0','2.1.337-beta','future',5)]:
        s = setup('claude-version-'+name,version=router,fields=dict(tool_version=version),
                  admission=status,level='live',warnings=['future-warning'])
        (s.folder/'run_status.json').unlink()
        equal(capture(client.Client(s.folder,'probe',s.bind,lane.versions()).check)[0],0)
        rc, line = s.invoke()
        equal(rc,code)
        equal(s.invoke('status'),(code,line))
        verdict = client.read_json(s.base/ID/(ID+'_run_verdict.json'))
        if code:
            equal(verdict['verdict'],'untrusted')
        else:
            equal(verdict['admission']['status'],status)
            equal(verdict['admission']['source'],'receipt')
            expected = {'proved':['future-warning'], 'untested':['tool-version-untested','future-warning'],
                        'admitted':['contract-admitted-locally','future-warning']}
            equal(verdict['warnings'],expected[status])
            assert f" adm={status} warn=" in line and len(line.encode()) < 160
            if status == 'admitted':
                args = [HERE/'explicit_run.sh','admissions',s.folder]
                equal(subprocess.check_output(args,env=s.env,text=True).splitlines()[-1],
                      f'NOT-PROVED {ID} admitted contract-admitted-locally,future-warning level=live')
                (s.folder/'state.md').write_text('## RESUME\n\n## LEDGER\n')
                subprocess.run(['bash', HERE.parents[1]/'cycle-checkpoint/reference/checkpoint.sh',
                                'ledger', s.folder, line], env=s.env, capture_output=True, check=True)
                equal((s.folder/'state.md').read_text().splitlines()[-1], line)
            # Passing the router checks advances to the independent events check.
            failed(s,'events-incomplete')
            if status == 'proved':
                args = [HERE/'explicit_run.sh','admissions',s.folder]
                equal(subprocess.check_output(args,env=s.env,text=True).splitlines(),
                      ['ADMISSIONS runs=1 proved=1 untested=0 admitted=0 other=0'])
                path = s.base/ID/(ID+'_run_request.json')
                request = client.read_json(path)
                request['router']['version'] = '0.26.1'
                client.publish(path,request,replace=True)
                equal(subprocess.check_output(args,env=s.env,text=True).splitlines(),
                      ['ADMISSIONS runs=1 proved=0 untested=0 admitted=0 other=1',
                       f'NOT-PROVED {ID} unreadable -'])
                ok('RG-ADMISSIONS-RESEARCH-COMPLETED')
        ok('RG-CLAUDE-VERSION-'+name.upper())
    for name, warnings in [('empty',[]), ('count',['first','second'])]:
        refusal = 'r'*32
        s = setup('refusal-bound-'+name,'claude-search',verified_refusal=refusal,
                  version='0.26.0',admission='proved',warnings=warnings)
        (s.folder/'run_status.json').unlink()
        equal(capture(client.Client(s.folder,'probe',s.bind,lane.versions()).check)[0],0)
        rc,line = s.invoke()
        equal(rc,2)
        equal(s.invoke('status'),(rc,line))
        assert len(line.encode()) < 160
        assert line.startswith(f'RESEARCH {ID} run/refused dest=claude-search exit=2 ref={refusal} ')
        verdict = client.read_json(s.base/ID/(ID+'_run_verdict.json'))
        # Keep both RUN hashes so the larger RESEARCH prefix crosses its own bound.
        assert re.search(r' out=[0-9a-f]{12} rcpt=[0-9a-f]{12} ',verdict['line'])
        if warnings:
            assert ' out=long ' in line or ' rcpt=long ' in line
        cfg = verdict['line'].split(' cfg=')[1].split()[0]
        assert re.fullmatch('[0-9a-f]{12}',cfg)
        assert re.search(r' out=(?:long|[0-9a-f]{12}) rcpt=(?:long|[0-9a-f]{12}) ',line)
        assert line.endswith(f" cfg={cfg} adm=proved warn=" + ('+2' if warnings else '-'))
        (s.folder/'state.md').write_text('## RESUME\n\n## LEDGER\n')
        subprocess.run(['bash', HERE.parents[1]/'cycle-checkpoint/reference/checkpoint.sh',
                        'ledger', s.folder, line], env=s.env, capture_output=True, check=True)
        equal((s.folder/'state.md').read_text().splitlines()[-1],line)
    ok('RG-REFUSAL-LEDGER-BOUND')
    s = setup('rehash')
    equal(s.invoke()[0],0)
    original_gate = lane.gate
    def change_after_reconcile(*args):
        path = s.base/ID/(ID+'_receipt.json')
        path.write_bytes(path.read_bytes()+b' ')
        return original_gate(*args)
    with patch.object(lane,'gate',change_after_reconcile):
        quarantined(s,'receipt')
    assert not (s.base/(ID+'_gate.json')).exists()
    assert (s.base/ID/(ID+'_run_quarantine.json')).is_file()
    s = setup('rehash-restored')
    equal(s.invoke()[0],0)
    receipt_path = s.base/ID/(ID+'_receipt.json')
    read_bytes = Path.read_bytes
    def restore_after_read(path):
        data = read_bytes(path)
        if path==receipt_path and data.endswith(b' '):
            path.write_bytes(data[:-1])
        return data
    with patch.object(lane,'gate',change_after_reconcile), patch.object(Path,'read_bytes',restore_after_read):
        quarantined(s,'receipt')
    assert not (s.base/(ID+'_gate.json')).exists()
    equal(s.outcomes(),[('research/'+ID,'completed'),('research/'+ID,'quarantined')])
    ok('RG-REHASH')
    s = setup('single-refusal',refusal='not-approved')
    calls = len(s.calls())
    code,line = s.invoke()
    assert code==2 and ' run/refused ' in line
    with patch.dict(lane.RULES,rule_mocks()) as rules:
        equal(s.invoke('gate'),(99,f'RESEARCH {ID} refused/wrapper why=state'))
        rules['claude-fetch'].assert_not_called()
    equal((len(s.calls())-calls,consumed(s)),(1,[]))
    ok('RG-REFUSED-ONE-CALL')

    def exchange(s,t,foreign=False):
        for suffix in (['_receipt.json','_log.txt.events'] if foreign else ['_log.txt.events']):
            left,right = (x.base/ID/(ID+suffix) for x in (s,t))
            a,b = left.read_bytes(),right.read_bytes()
            assert a!=b
            if suffix.endswith('events'):
                equal(len(a),len(b))
            left.write_bytes(b)
            right.write_bytes(a)
    for scenario in ('EXCHANGE','FOREIGN-RECEIPT','PREPUBLISH-EVENTS'):
        sets = [setup(scenario+str(i),events=[i,255]) for i in (1,2)]
        with subprocess.Popen([sys.executable,'-B',Path(__file__).with_name('stub_router.py'),
                               '--fixture-supervisor'],stdin=subprocess.PIPE) as child:
            try:
                for i,s in enumerate(sets,1):
                    live = scenario!='EXCHANGE'
                    s.script(events=[i,255],**(dict(supervisor_pid=child.pid) if live else {}))
                    equal(s.invoke()[0],20 if live else 0)
                recs = [checked_receipt(s) for s in sets]
                assert recs[0]['run_id']!=recs[1]['run_id'] and all(r['id']=='plan-cycle/'+ID for r in recs)
                exchange(*sets,foreign=scenario=='FOREIGN-RECEIPT')
            finally:
                child.stdin.close()
                child.wait()
        for s in sets:
            if scenario=='EXCHANGE':
                quarantined(s,'events')
            else:
                code,line = s.invoke('status')
                equal(code,4)
                assert ' run/invalid ' in line and 'gate/' not in line
                verdict = client.read_json(s.base/ID/(ID+'_run_verdict.json'))
                equal(verdict['step'],4 if scenario=='FOREIGN-RECEIPT' else 7)
                state = (99,f'RESEARCH {ID} refused/wrapper why=state')
                with patch.dict(lane.RULES,rule_mocks()) as rules:
                    equal(s.invoke('gate'),state)
                    assert not (s.base/(ID+'_gate.json')).exists()
                    equal(s.invoke('verify'),state)
                    for rule in rules.values():
                        rule.assert_not_called()
                equal(consumed(s),[ID+'\trun/invalid'])
        ok('RG-TWOSET-'+scenario)

    for observer in ('status','gate'):
        s = setup('state-consume-'+observer)
        with subprocess.Popen([sys.executable,'-B',Path(__file__).with_name('stub_router.py'),
                               '--fixture-supervisor'],stdin=subprocess.PIPE) as child:
            try:
                s.script(child_exit=124,supervisor_pid=child.pid)
                code,line = s.invoke()
                assert code==20 and ' started ' in line
            finally:
                child.stdin.close()
                child.wait()
        if observer=='status':
            code,line = s.invoke('status')
            assert code==3 and ' run/failed ' in line
            equal(consumed(s),[ID+'\trun/failed'])
        equal(s.invoke('gate'),(99,f'RESEARCH {ID} refused/wrapper why=state'))
        equal(consumed(s),[ID+'\trun/failed'])
    ok('RG-STATE-CONSUME')
    ok('RR-CONSUME-VOCAB')
    s = setup('verify-cli')
    equal(s.invoke()[0],0)
    equal(s.call('verify',ID),(99,f'RESEARCH {ID} refused/wrapper why=live'))
    ok('RV-LIVE')
    gatefile = s.base/(ID+'_gate.json')
    client.publish(gatefile,dict(status='pass',brief=document()))
    equal(s.shell(['verify',str(s.folder),ID,'--fetch-fixture',str(FIXTURE)]),
          (0,f'RESEARCH {ID} verify claims=1 verified=1 notfound=0 unverifiable=0 fetches=1'))
    rec = client.read_json(s.base/(ID+'_verify.json'))
    equal(rec['claims'][0]['route'],'unknown')
    equal(len(rec['dispatches']),2)
    ok('RV-CLI')
    s.baseline.unlink()
    equal(s.shell(['run',str(s.folder),ID]),(99,f'RESEARCH {ID} refused reason=no-baseline'))
    ok('RT-SHIM')
    # A fixture redirect crossing the privacy boundary publishes the set stop.
    fixture = s.home/'redirect'
    fixture.mkdir()
    spec = client.read_json(FIXTURE/'fixture.json')
    spec['responses'][URL] = dict(status=301,location=URL+'/secret-group')
    client.publish(fixture/'fixture.json',spec)
    equal(s.call('verify',ID,'--fetch-fixture',str(fixture)),
          (0,f'RESEARCH {ID} verify claims=1 verified=0 notfound=0 unverifiable=1 fetches=1'))
    equal(client.read_json(s.base/(ID+'_verify.json'))['claims'][0]['verification'],'unverifiable:privacy')
    equal((s.base/'safety.stop').read_text(),ID+'\n')
    for cmd in ('run','build','gate','verify','merge','sample-plan','freeze'):
        args = [ID] if cmd in ('run','build','gate','verify') else []
        tag = ID if args else '-'
        if cmd=='verify':
            args.extend(['--fetch-fixture',str(FIXTURE)])
        equal(s.call(cmd,*args),(99,f'RESEARCH {tag} refused/wrapper why=safety'))
    equal(s.invoke('status')[0],0)
    equal(s.invoke('wait')[0],0)
    ok('RG-SAFETY-STOP')
    (s.base/'safety.stop').unlink()
    (s.base/ID/(ID+'_out.md')).write_text('changed')
    quarantined(s,'output')
    ok('RG-QUARANTINE-FIRST')


def checked_receipt(s):
    return client.read_json(s.base/ID/(ID+'_receipt.json'))


def editorial_cases():
    for route in ('fetched','search-summary','unknown'):
        for v in ('verified','not-found','unverifiable:http'):
            equal(lane.eligible(dict(route=route,verification=v)),v=='verified' or (v.startswith('unverifiable') and route=='fetched'))
    ok('RE-ELIGIBILITY')
    s = Set('editorial')
    for number in (4,3,2,1):
        identifier = f'rq{number}a1'
        brief = document()
        template = brief['claims'][0]
        brief['claims'] = [template | dict(id=f'C{i}',labels=['conflicts:C2']) for i in range(1,13)]
        verified = [dict(id=c['id'],verification='verified',route='unknown',matched_chars=40,window='window',
                         provenance_unsupported=True) for c in brief['claims']]
        client.publish(s.base/(identifier+'_gate.json'),dict(status='pass',brief=brief,output_sha256=str(number)*64))
        client.publish(s.base/(identifier+'_verify.json'),dict(claims=verified))
    equal(s.call('merge'),(0,'RESEARCH merge briefs=4 claims=40'))
    claims = client.read_json(s.base/'merged.json')['claims']
    for n,c in enumerate(claims):
        group = n//12+1
        equal((c['id'],c['labels'],c['origin']),(f'C{n+1}',[f'conflicts:C{(group-1)*12+2}'],
              dict(id=f'rq{group}a1',claim_id=f'C{n%12+1}',output_sha256=str(group)*64)))
    ok('RE-MERGE')
    for n,target in [(0,0),(10,10),(11,11),(40,16)]:
        equal(len(lane.sample_ids(claims[:n])[0]),target)
    equal(lane.sample_ids([c|dict(verification='not-found') for c in claims]),([],0))
    ok('RE-SAMPLE-SIZE')
    equal(s.call('sample-plan')[0],0)
    ids = client.read_json(s.base/'sample_plan.json')['ids']
    expected = sorted(claims,key=lambda c:client.digest(f"{c['origin']['output_sha256']}:{c['origin']['claim_id']}".encode()))
    equal(ids,[c['id'] for c in expected[:16]])
    ok('RE-SAMPLE-ORDER')

    def labels(path,mapping):
        path.write_text('| ID | Label |\n| --- | --- |\n'+''.join(f'| {k} | {v} |\n' for k,v in mapping.items()))
    def prepare(name,values):
        t = Set('freeze-'+name)
        client.publish(t.base/'merged.json',dict(claims=values))
        equal(t.call('sample-plan')[0],0)
        planned = client.read_json(t.base/'sample_plan.json')['ids']
        if planned:
            labels(t.base/'sample.md',dict.fromkeys(planned,'supports'))
        return t
    claim = deepcopy(claims[0])
    claim.update(quote='`\x1bA\x00B\u202eC\u200bD``` | --- | end`', grade='A\x1b', route='unk\u200bnown')
    claim['source']['url'] = 'https://example.org/pa\u202eper'
    multiline = claim | dict(id='C2', quote='line one\nline two\ttab')
    t = prepare('render',[claim,multiline])
    equal(t.call('freeze')[0],0)
    equal((t.base/'brief.md').read_bytes(),
          b'| ID | Source | Grade | Route | Verification | Quote |\n'
          b'| --- | --- | --- | --- | --- | --- |\n'
          b'| C1 | https://example.org/paper | A | unknown | verified | ```` `ABCD``` \\| --- \\| end` ```` |\n'
          b'| C2 | https://example.org/paper | A | unknown | verified | `line one line two tab` |\n')
    equal(client.read_json(t.base/'brief.json')['claims'],[claim,multiline])
    ok('RE-BRIEF-RENDER')
    t = prepare('pass',claims[:5])
    labels(t.base/'sample.md',{c['id']:('overstated' if i==0 else 'supports') for i,c in enumerate(claims[:5])})
    equal(t.call('freeze')[0],0)
    equal((t.base/'sample.sealed.1').read_bytes(),(t.base/'sample.md').read_bytes())
    ok('RE-FREEZE-PASS')
    t = prepare('reject',claims[:1])
    labels(t.base/'sample.md',{'C1':'grade-wrong'})
    equal(t.call('freeze'),(1,'RESEARCH brief/rejected supports=0'))
    ok('RE-FREEZE-REJECT')
    first_seal = (t.base/'sample.sealed.1').read_bytes()
    client.publish(t.base/'merged.json',dict(claims=claims[:2]),replace=True)
    equal(t.call('sample-plan')[0],0)
    labels(t.base/'sample.md',{'C1':'supports','C2':'supports'})
    corrections = t.base/'corrections.md'
    corrections.write_text('grade C1 B\nunknown C2\n')
    equal(t.call('freeze'),(99,'RESEARCH - refused/wrapper why=corrections'))
    equal((t.base/'freeze_attempts').read_text(),'1\n')
    assert not (t.base/'sample.sealed.2').exists()
    corrections.unlink()
    ok('RE-FREEZE-BAD-NO-ATTEMPT')
    equal(t.call('freeze')[0],0)
    equal((t.base/'sample.sealed.1').read_bytes(),first_seal)
    second_data = (t.base/'sample.sealed.2').read_bytes()
    equal(second_data,(t.base/'sample.md').read_bytes())
    brief = client.read_json(t.base/'brief.json')
    equal((brief['sample_attempt'],brief['sample_sha256']),(2,client.digest(second_data)))
    plan = t.home/'plan'
    plan.write_text('[RB:C1]')
    args = ['cite-check',str(plan),str(t.base/'brief.json')]
    equal(t.shell(args),(0,'CITES OK n=1'))
    (t.base/'sample.sealed.2').write_bytes(first_seal)
    equal(t.shell(args),(99,'RESEARCH - refused/wrapper why=sample'))
    ok('RE-FREEZE-SECOND')
    equal(t.call('freeze'),(99,'RESEARCH - refused reason=cap'))
    ok('RE-FREEZE-CAP')
    t = prepare('none',[claims[0]|dict(verification='not-found')])
    code,line = t.call('freeze')
    assert code==0 and 'verified=0 leads=0' in line
    ok('RE-FREEZE-NO-CITABLE')
    for name,line in [('DROP','drop C1'),('GRADE','grade C1 B'),('META','meta C1 title Updated paper'),
                      ('BAD','rewrite C1'),('PRIVATE','meta C1 venue Secret Group')]:
        t = prepare(name,claims[:1])
        (t.base/'corrections.md').write_text(line+'\n')
        result = t.call('freeze')
        if name in ('BAD','PRIVATE'):
            equal(result,(99,'RESEARCH - refused/wrapper why=corrections'))
        else:
            equal(result[0],0)
            changed = client.read_json(t.base/'brief.json')['claims']
            if name=='DROP':
                equal(changed,[])
            elif name=='GRADE':
                equal(changed[0]['grade'],'B')
            else:
                equal(changed[0]['source']['title'],'Updated paper')
        ok('RE-FREEZE-'+name)
    t = prepare('published-bad',claims[:1])
    for value in ('yesterday','2025-02-29'):
        (t.base/'corrections.md').write_text('meta C1 published '+value)
        equal(t.call('freeze'),(99,'RESEARCH - refused/wrapper why=corrections'))
        assert not (t.base/'freeze_attempts').exists()
    ok('RE-FREEZE-META-PUBLISHED-BAD')
    t = prepare('mismatch',claims[:1])
    labels(t.base/'sample.md',{'C2':'supports'})
    equal(t.call('freeze'),(99,'RESEARCH - refused/wrapper why=sample'))
    assert not (t.base/'freeze_attempts').exists()
    ok('RE-FREEZE-SAMPLE-MISMATCH')

    for index,(v,r) in enumerate([('not-found','fetched'),('unverifiable:http','fetched'),('unverifiable:http','unknown')],1):
        claims[index].update(verification=v,route=r)
    seal = s.base/'sample.sealed.1'
    labels(seal,dict(C5='overstated',C6='metadata-wrong',C7='grade-wrong',C3='overstated'))
    client.publish(s.base/'brief.json',dict(claims=claims,sample_attempt=1,sample_sha256=client.digest(seal.read_bytes())))
    plan = s.home/'plan'
    def cite(line,post=False):
        plan.write_text(line)
        return capture(lane.main,['cite-check',str(plan),str(s.base/'brief.json')]+(['--post'] if post else []))
    for malformed in ('[RB: C1]','[RB:c1]','[RB:C1 Unverified]'):
        equal(cite('[RB:C80]\n'+malformed),(1,'CITES FAIL - malformed'))
    ok('RE-CITE-MALFORMED')
    for line,key,reason in [('[RB:C80]','C80','unknown-id'),('[RB:C2]','C2','not-found'),
                            ('[RB:C3]','C3','lead-marked-as-support'),('[RB:C4 unverified]','C4','no-page-evidence'),
                            ('[RB:C3 unverified]','C3','lead-without-support'),('[RB:C5]','C5','sample-overstated'),
                            ('[RB:C6]','C6','sample-metadata-wrong'),('[RB:C7]','C7','sample-grade-wrong')]:
        equal(cite(line),(1,f'CITES FAIL {key} {reason}'))
        ok('RE-CITE-'+reason.upper())
    equal(cite('[RB:C1 unverified]'),(1,'CITES FAIL C1 no-page-evidence'))
    equal(cite('[RB:C3]'),(1,'CITES FAIL C3 lead-marked-as-support'))
    ok('RE-CITE-PRECEDENCE')
    claims[7].update(verification='unverifiable:robots',route='fetched')
    client.publish(s.base/'brief.json',dict(claims=claims,sample_attempt=1,sample_sha256=client.digest(seal.read_bytes())),replace=True)
    equal(cite('[RB:C8 unverified] beside [RB:C1]'),(0,'CITES OK n=2'))
    equal(cite('[RB:C1]\n[RB:C8 unverified]'),(1,'CITES FAIL C8 lead-without-support'))
    equal(cite('[RB:C1]'),(0,'CITES OK n=1'))
    ok('RE-CITE-OK')
    equal(cite('[RB:C1]',True),(1,'CITES FAIL C1 sample-unlabelled'))
    ok('RE-CITE-SAMPLE-UNLABELLED')
    labels(s.base/'sample_post.md',{'C1':'grade-wrong'})
    equal(cite('[RB:C1]',True),(1,'CITES FAIL C1 sample-grade-wrong'))
    labels(s.base/'sample_post.md',{'C1':'supports'})
    equal(cite('[RB:C1]',True),(0,'CITES OK n=1'))
    ok('RE-CITE-POST')


def owner_commands():
    sys.path.insert(0, str(HERE.parents[1]/'cycle-checkpoint/reference/fixtures/claims'))
    from launch_case import claim_fixture
    for claimed in (False, True):
        s = Set('owner-commands-'+str(claimed))
        if claimed:
            claim_fixture(s.folder, s.env)
        with patch.dict(os.environ, s.env):
            s.ready()
            s.risk()
            s.script(events=list(b'arbitrary'),output=json.dumps(document()))
            result = s.invoke()
            equal(result[0],0)
            equal(s.invoke('status'),result)
            rule = Mock(return_value=('pass',None,{'searches':1,'fetches':0},{},True))
            with patch.dict(lane.RULES,{'claude-fetch':rule}):
                equal(s.invoke('gate')[0],0)
            equal(s.invoke('verify')[0],0)
            equal(s.call('merge')[0],0)
            equal(s.call('sample-plan')[0],0)
            ids = client.read_json(s.base/'sample_plan.json')['ids']
            (s.base/'sample.md').write_text('| ID | Label |\n| --- | --- |\n'+
                                            ''.join(f'| {i} | supports |\n' for i in ids))
            equal(s.call('freeze')[0],0)
            if claimed:
                args = [HERE/'explicit_run.sh','reject',s.folder,'research/'+ID,'--why','gate']
                equal(subprocess.check_output(args,env=s.env,text=True).strip(),f'RUN {ID} rejected why=gate')
                equal(s.outcomes(),[('research/'+ID,'completed'),('research/'+ID,'rejected')])
                ok('RR-CLAIMED-REJECT')


def claimed_takeover():
    sys.path.insert(0, str(HERE.parents[1]/'cycle-checkpoint/reference/fixtures/claims'))
    from launch_case import takeover
    s = setup('claimed',hold_after_record=True)
    cell = s.home/'cell.json'
    client.publish(cell,s.cell_config())
    env = dict(s.wrapper_env,CYCLE_PYTHON=str(Path(ANCHOR).with_name('trusted_python')),
               RESEARCH_FIXTURE_CELL=str(cell))
    command = HERE/'research_lane.sh'
    takeover(s.folder,env,[command,'run',s.folder,ID],[command,'wait',s.folder,ID,'--for','1'],
             [command,'status',s.folder,ID],s.base/ID/(ID+'_receipt.json.run'),s.home/'release',
             s.base/ID/(ID+'_run_verdict.json'),f'RESEARCH {ID} run/completed ',s.calls)


if __name__ == '__main__':
    with patch.object(lane,'home_dir',return_value=TEMP):
        owner_commands()
        claimed_takeover()
        baseline()
        schema_cases()
        dispatch_cases()
        web_cases()
        gate_cases()
        editorial_cases()
