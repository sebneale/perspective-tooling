"""Exercise the round CLI with a ledger maintained by its caller."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1])
CLI = HERE.parents[1] / 'rounds.sh'


def new_set(name, kind='plan-cycle'):
    folder = ROOT / kind / name
    folder.mkdir(parents=True)
    (folder/'hub_context.md').write_text(f'## Bindings\nCYCLE_SCRATCH_ROOT={ROOT}\nCYCLE_PYTHON={sys.executable}\n')
    return folder


def run(folder, command, *args, rc=0):
    result = subprocess.run([CLI, command, folder, *map(str,args)],capture_output=True,text=True,
                            env=dict(os.environ,CYCLE_SCRATCH_ROOT=str(ROOT)))
    assert result.returncode == rc,(command,result.returncode,result.stdout,result.stderr)
    if rc==2:
        assert not result.stdout and result.stderr.startswith('ERROR ') and len(result.stderr.splitlines())==1
    else:
        assert not result.stderr,result.stderr
    return result.stdout.rstrip('\n')


def ledger(folder,line):
    with (folder/'state.md').open('a') as out:
        print(line,file=out)


def replay(kind='plan-cycle'):
    folder = new_set('replay', kind)
    shutil.copytree(HERE/'replay',folder,dirs_exist_ok=True)
    expected = {}
    for line in (folder/'replay_expected.tsv').read_text().splitlines():
        row = line.split()
        if row[0]=='boundary':
            boundary = int(row[1])
        elif row[0]=='loci':
            loci = row[1]
        else:
            expected[int(row[0]),row[1]] = int(row[2])
    lines = []
    for n in range(1,11):
        review = folder/f'round{n}_review.md'
        if n>1:
            prior = [s.split('|')[1].strip() for s in review.read_text().splitlines() if s.startswith('| F') and not s.startswith('| Finding')]
            assert set(prior)==set(d['prior_open']),n
        subprocess.run([sys.executable,'-B',CLI.with_name('validate_review.py'),review,
                        '--mode','raw','--object','Plan','--round',str(n),'--prior',
                        ','.join(d['prior_open']) if n>1 else ''],check=True,capture_output=True)
        answer = run(folder,'stat','--stem','round','--round',n,'--review',review,
                     '--adjudication',folder/f'round{n}_adjudication.md','--parts',folder/'parts.txt')
        ledger(folder,answer)
        data = (folder/f'round_roundstat{n}.json').read_bytes()
        assert answer.endswith('rs='+hashlib.sha256(data).hexdigest()[:12])
        d = json.loads(data)
        counts = {p:expected.get((n,p),0) for p in (folder/'parts.txt').read_text().splitlines()}
        assert d['new_bm_by_part']==counts,(n,d['new_bm_by_part'],counts)
        stall,churn = run(folder,'stall').splitlines()
        if n<boundary:
            assert churn=='CHURN no stop=none',n
        if n==boundary:
            assert churn==f'CHURN yes loci={loci} rounds={n-1},{n} stop=due',churn
        if n==2:
            assert stall.endswith('stop=due') and d['persist']
        lines.extend((answer,stall,churn))
    return '\n'.join(lines)+'\n'


folder = new_set('not-specified', 'spec-cycle')
(folder/'parts.txt').write_text('Not%20specified\n')
(folder/'review.md').write_text('F1.1 — MAJOR — Not%20specified\nClaim: OMISSION missing passage\n'
                                'Evidence: narrative line 5\nRecommended change: account for line 5\n')
(folder/'adj.md').write_text('F1.1 — SUSTAINED — severity=MAJOR cost=CHEAP disposition=fix '
                             'locus=Not%20specified — narrative line 5\n')
run(folder, 'stat', '--stem', 'round', '--round', 1, '--review', folder/'review.md',
    '--adjudication', folder/'adj.md', '--parts', folder/'parts.txt')
assert json.loads((folder/'round_roundstat1.json').read_text())['new_bm_by_part']['Not%20specified'] == 1

actual = replay()
assert replay('spec-cycle') == actual
for kind in ('spec-cycle', 'unknown-cycle'):
    folder = new_set('lane-check', kind)
    env = {'PATH': os.defpath, 'CYCLE_SCRATCH_ROOT': str(ROOT)}
    cases = [('track.sh', ['classify', folder], 2, '', 'ERROR set')]
    if kind == 'unknown-cycle':
        cases.append(('rounds.sh', ['stall', folder], 2, '', 'ERROR set'))
    for python in ({}, {'CYCLE_PYTHON': sys.executable}):
        for name, args, code, out, err in cases + [
                ('research_lane.sh', ['status', folder, 'rq1a1'], 99,
                 'RESEARCH rq1a1 refused/wrapper why=set', '')]:
            result = subprocess.run([CLI.with_name(name), *args], env=env | python, capture_output=True, text=True)
            assert (result.returncode, result.stdout.strip(), result.stderr.strip()) == (code, out, err), result
    if kind == 'spec-cycle':
        (folder/'state.md').write_text('## RESUME\nCycle: spec-cycle\n## LEDGER\n')
        result = subprocess.run([CLI.with_name('tier_route.sh'), 'summary', folder], capture_output=True,
                                text=True, env=env | {'CYCLE_PYTHON': sys.executable}, check=True)
        assert 'unshadowed | digest=unknown | cycle=spec-cycle' in result.stdout
assert actual == (HERE/"replay_lines.txt").read_text()


class Cycle:
    def __init__(self,name,stem='round',parts='5\n9\n'):
        self.folder = new_set(name)
        self.stem = stem
        self.put('parts',parts)
        self.put('state.md','## RESUME\n## LEDGER\n')
        self.put('capture','tested bytes')
        self.sha = hashlib.sha256(b'tested bytes').hexdigest()

    def put(self,name,body):
        path = self.folder/name
        path.write_text(body)
        return path

    def measure(self,n,findings=(),rows=(),*,assessment=False,closure='',extra='',fail='',save=True,
                review_extra='',skip='',omit_review='',frozen=True):
        adj,review = [],[]
        for i,v,decision in rows:
            review.append(f'| {i} | {v} | capture |')
            if i!=skip:
                adj.append(f'{i} — CLOSURE — {v} — {decision} — evidence')
        for k,tokens in enumerate(findings,1):
            i = f'F{n}.{k}'
            if i!=omit_review:
                review.append(f'{i} — MAJOR — 5\nClaim: {review_extra}\nEvidence: tested\nRecommended change: fix')
            if i!=skip:
                adj.append(f'{i} — SUSTAINED — {tokens} — evidence')
        args = ['--round',n,'--stem',self.stem,'--parts',self.folder/'parts',
                '--adjudication',self.put(f'adj{n}','\n'.join(adj+[extra]))]
        route = 'assessment' if assessment else 'review'
        path = self.put(f'{route}{n}.md','assessment' if assessment else '\n'.join(review))
        if assessment and frozen:
            ledger(self.folder,f'FROZEN {path.name} {hashlib.sha256(path.read_bytes()).hexdigest()}')
        args.extend(['--'+route,path])
        if closure:
            args.extend(['--closure',self.put(f'closure{n}',closure)])
        result = run(self.folder,'stat',*args,rc=1 if fail else 0)
        if fail:
            assert result=='FAIL '+fail,(fail,result)
            return
        data = (self.folder/f'{self.stem}_roundstat{n}.json').read_bytes()
        d = json.loads(data)
        for key in ('review','assessment','closure','adjudication'):
            if obj:=d[key]:
                assert obj['sha256']==hashlib.sha256((self.folder/obj['path']).read_bytes()).hexdigest()
        assert d['route']==('no-reviewer' if assessment else 'reviewer') and d[route] and not d['review' if assessment else 'assessment']
        self.rs = hashlib.sha256(data).hexdigest()[:12]
        assert result.endswith('rs='+self.rs)
        self.last = result
        if save:
            self.record(result)
        return d

    def record(self,line):
        checkpoint = CLI.parents[2]/'cycle-checkpoint/reference/checkpoint.sh'
        subprocess.run(['bash',checkpoint,'ledger',self.folder,line],check=True,capture_output=True)

    def stall(self,expected,churn='no stop=none'):
        result = run(self.folder,'stall','--table',self.folder/'table.md')
        assert result==f'STALL {expected}\nCHURN {churn}',result

    def close(self,i,basis):
        return f'{i} — SUPERVISOR-CLOSED — basis={basis} — capture {self.sha}'


def finding(sev='MAJOR',part='5',intro='',disp='fix'):
    return ' '.join(filter(None,[f'severity={sev} cost=CHEAP disposition={disp}',
                                 'locus='+part if part else '',intro]))


UNKNOWN = 'introduced=unknown prior=none'
MINOR = finding('MINOR','')
MAJOR = finding()
BLOCKER = finding('BLOCKER')
SOUND,NL,REG = 'PRESENT-AND-SOUND','NOT-LANDED','REGRESSED'


def closed(n,k):
    return [(f'F{n}.{i}',SOUND,'ACCEPTED') for i in range(1,k+1)]


def exact(c,n,new_b,new_m,new_minor,reopened,bm,recur='none',persist='none'):
    total = new_b + new_m + new_minor + reopened
    assert c.last == (f'ROUNDSTAT {c.stem} round={n} newB={new_b} newM={new_m} newm={new_minor} '
                      f'reopened={reopened} t={total} bm={bm} recur={recur} persist={persist} rs={c.rs}')


def churn_case(name,parts,first,second,expected,*,intro=UNKNOWN,common=False,stem='round'):
    c = Cycle(name,stem,parts)
    c.measure(1,[finding(part=p) for p in first])
    c.stall('no pass=none stop=none')
    rows = closed(1,len(first))
    if common:
        rows[0] = ('F1.1',NL,'ACCEPTED')
    d = c.measure(2,[finding(part=p,intro=intro) for p in second],rows)
    labels = expected.split(',') if expected else []
    assert d['churn_loci']==labels
    loci = expected
    if expected and len(f'CHURN yes loci={expected} rounds=1,2 stop=due'.encode())>160:
        loci = f'@{len(labels)} rs={c.rs}'
    churn = f'yes loci={loci} rounds=1,2 stop=due' if expected else 'no stop=none'
    stall = ('yes why=not-falling ids='+('F1.1' if common else 'none')+' pass=due' if len(second)+common>=len(first) else 'no pass=none')
    stop = 'due' if common else 'none'
    c.stall(stall+' stop='+stop,churn)
    if labels:
        c.record('STALL-CHURN round=2 loci='+loci)
        c.stall(stall+' stop='+stop,churn.replace('stop=due','stop=spent'))
    if common:
        c.record('STALL-STOP round=2 ids=F1.1')
        c.stall(stall+' stop=spent',churn.replace('stop=due','stop=spent'))
    return c,d


for a,b in [('5','9'),('9','5'),('10','9'),('plugins/cycles','9'),('a'*70,'b'*70)]:
    ordered = ('9,10' if a=='10' else '9,plugins/cycles' if a=='plugins/cycles' else ','.join(sorted([a,b])))
    c,d = churn_case('two-'+a.replace('/','_'),a+'\n'+b,[a,b]*2,[b,a]*2,ordered)
    assert all(p in (c.folder/'table.md').read_text() for p in [a,b])
for name,parts,first,second,expected in [
    ('one-round','5\n6\n9',['5/C6','5/C7','5/C6','9'],['9','6'],''),
    ('below-two','5',['5'],['5'],''),
    ('below-half','1\n2\n3\n5',['5','5','1','2','3'],['5','5','1','2','3'],''),
    ('different','5\n9',['5','5'],['9','9'],''),
    ('assessment-part','plugins/cycles\nassessment',['assessment']*2,['assessment']*2,'assessment'),
    ('unread','item1\nitem2\tunreviewed\nitem3\tunreviewed',['item1']*2,['item1']*2,'item1'),
    ('full-inventory','1\n2\n3\n4\n5\nsummary\ndecisions\ngates\nscope\ngaps',['5/C6']*2,['5/C6']*2,'5'),
    ('short-inventory','4\n5',['5/C6']*2,['5/C6']*2,'5'),
]:
    stem = 'adjudication' if name=='assessment-part' else 'item1_xrev' if name=='unread' else 'round'
    c,d = churn_case(name,parts,first,second,expected,stem=stem)
    table = (c.folder/'table.md').read_text()
    if name=='unread':
        assert table.endswith('converged: none\nunstable: item1\nunreviewed: item2,item3\n')
    if name.endswith('inventory'):
        converged = '4' if name=='short-inventory' else '1,2,3,4,decisions,gaps,gates,scope,summary'
        labels = ['4','5'] if name=='short-inventory' else ['1','2','3','4','5','decisions','gaps','gates','scope','summary']
        lines = ['| Part | Status | Open B+M | 1 | 2 |', '|---|---|---|---|---|']
        for label in labels:
            if label == '5':
                counts = 'reviewed | 2 (F2.1 MAJOR, F2.2 MAJOR) | 2 (0/0/0) | 2 (0/0/2) |'
                lines.extend([f'| 5 | {counts}', f'| ↳ 5/C6 | {counts}'])
            else:
                lines.append(f'| {label} | reviewed | 0 | 0 (0/0/0) | 0 (0/0/0) |')
        lines.extend(['converged: '+converged, 'unstable: 5', 'unreviewed: none'])
        assert table == '\n'.join(lines)+'\n'
        assert d['new_bm_introduced_by_part']['5'] == {'yes':0,'no':0,'unknown':2}

c,d = churn_case('churn','5\n9',['5/C6','5/C7','5/C6','9'],['5/C6']*2,'5',common=True)
assert d['new_bm_by_locus']=={'5/C6':2} and d['open_bm_by_part']=={'5':3,'9':0}
c.measure(3,[finding(intro=UNKNOWN)]*2,closed(2,2)+closed(1,1))
c.stall('no pass=none stop=spent','yes loci=5 rounds=2,3 stop=spent')

c = Cycle('counts')
for n,k in enumerate((15,19,9,4),1):
    c.measure(n,[MINOR]*k,closed(n-1,old) if n>1 else [])
    c.stall('yes why=not-falling ids=none pass=due stop=none' if n==2 else 'no pass=none stop=none')
    old = k

c = Cycle('four')
c.measure(1,[MINOR]*3)
c.stall('no pass=none stop=none')
rows = [(f'F1.{i}',NL,'ACCEPTED') for i in (1,2,3)]
c.measure(2,rows=rows)
c.stall('yes why=not-falling ids=none pass=due stop=none')
c.record('STALL-PASS round=2 split=0 stepped=0')
c.measure(3,[finding(intro=UNKNOWN)],closed(1,3))
c.stall('no pass=spent stop=none')
c.measure(4,rows=[('F3.1',NL,'ACCEPTED')])
c.stall('yes why=not-falling ids=F3.1 pass=spent stop=due')
c.record('STALL-STOP round=4 ids=F3.1')
c.measure(5,rows=[('F3.1',NL,'DISPUTED')])
c.stall('yes why=not-falling,recurring ids=F3.1 pass=spent stop=spent')

c = Cycle('closure')
c.measure(1,[BLOCKER])
for verdict,decision,expected in [(SOUND,'ACCEPTED',False),(SOUND,'DISPUTED',True),(NL,'ACCEPTED',True),(REG,'ACCEPTED',True)]:
    d = c.measure(2,rows=[('F1.1',verdict,decision)])
    assert d['bm']==int(expected) and d['prior_open']==(['F1.1'] if expected else [])
    why = 'not-falling,recurring' if verdict==REG else 'not-falling'
    c.stall(f'yes why={why} ids=F1.1 pass=due stop=due' if expected else 'no pass=none stop=none')
c.measure(1,[BLOCKER],closure=c.close('F1.1','plan-verify'),fail='closure not eligible: F1.1')
for kwargs,fail in [
    ({},'closure row missing: F1.1'),
    ({'rows':closed(1,1),'skip':'F1.1'},'closure row unadjudicated: F1.1'),
    ({'rows':closed(1,2)},'closure row unknown: F1.2'),
    ({'rows':closed(1,1),'extra':'F1.2 — CLOSURE — NOT-LANDED — ACCEPTED — evidence'},'closure line without row: F1.2')]:
    c.measure(2,fail=fail,**kwargs)

c = Cycle('supervisor')
c.measure(1,[MAJOR],closure=c.close('F1.1','plan-verify'))
d = c.measure(2,rows=[('F1.1',NL,'ACCEPTED')])
assert d['persist']==['F1.1']
for cited in (False,True):
    d = c.measure(2,[finding(intro=UNKNOWN)+' recurs=F1.1'],closed(1,1),review_extra='F1.1' if cited else '')
    assert d['recur']==(['F1.1'] if cited else []) and d['persist']==['F1.1']
    assert d['prior_open']==['F2.1']
d = c.measure(3,[MINOR+' recurs=F1.1'],closed(2,1),review_extra='F1.1')
assert d['prior_open']==['F3.1'] and d['persist']==['F1.1']

c = Cycle('assessment','adjudication')
d = c.measure(1,[MAJOR,BLOCKER],assessment=True)
assert c.last==f'ROUNDSTAT adjudication round=1 newB=1 newM=1 newm=0 reopened=0 t=2 bm=2 recur=none persist=none rs={c.rs}'
assert d['prior_open']==d['material_open']==['F1.1','F1.2']
closure = '\n'.join(c.close(i,'no-reviewer') for i in d['prior_open'])
c.measure(2,assessment=True,closure=closure)
c.stall('no pass=none stop=none')
d = c.measure(3,[finding(intro=UNKNOWN)+' recurs=F1.2'],assessment=True)
exact(c,3,0,1,0,1,1,'F1.2','F1.2')
assert d['recur']==d['persist']==['F1.2'] and d['prior_open']==['F1.2','F3.1']
c.measure(2,assessment=True,closure=c.close('F1.1','no-reviewer'))
for value in (closure.rsplit('capture',1)[0]+'missing '+c.sha,
              closure[:-64]+'f'*64):
    c.measure(2,assessment=True,closure=value,fail='closure evidence missing: F1.2')
c.measure(2,assessment=True,extra='F1.1 — CLOSURE — REGRESSED — ACCEPTED — test',fail='closure line without row: F1.1')
c.measure(2,rows=[('F1.1',NL,'ACCEPTED'),('F1.2',NL,'ACCEPTED')],closure=closure,fail='closure not eligible: F1.1')
filing = f'FILED docs/audits/pr_snapshot2_second_opinion.md review_sha256={c.sha}'
for unrelated in ('FILED round=2 audit', filing.replace('snapshot2', 'snapshot20'),
                  'note '+filing, filing.replace('snapshot2','snapshot12')):
    ledger(c.folder,unrelated)
c.measure(2,assessment=True)
ledger(c.folder,filing)
c.measure(2,assessment=True,fail='review exists for round 2')
c = Cycle('unfrozen','adjudication')
for l in ('', 'FROZEN assessment1.md '+'0'*64):
    ledger(c.folder,l)
    c.measure(1,assessment=True,frozen=False,fail='assessment not frozen')

c = Cycle('faults')
for parts,fail in [('', 'parts missing'),('5\tother','parts malformed: line 1'),('5\n5','parts malformed: line 2'),('bad label','parts malformed: line 1'),('5\tunreviewed','locus not reviewed: F1.1'),('9','locus not in parts: F1.1')]:
    c.put('parts',parts)
    c.measure(1,[MAJOR],fail=fail)
(c.folder/'parts').unlink()
c.measure(1,[MAJOR],fail='parts missing')
c.put('parts','5')
for kwargs,reason in [
    ({'findings':[finding(part='')]},'locus missing: F1.1'),
    ({'findings':[MAJOR],'skip':'F1.1'},'finding unadjudicated: F1.1'),
    ({'findings':[MAJOR],'omit_review':'F1.1'},'finding line without finding: F1.1'),
    ({'extra':'F1.2 — nonsense'},'adjudication malformed: line 1'),
    ({'findings':[MINOR],'extra':'F1.1 — REJECTED — reason'},'adjudication malformed: line 2'),
]:
    c.measure(1,fail=reason,**kwargs)
c.measure(1,[MINOR])
for intro,reason in [('', 'introduced missing'),('introduced=yes prior=absent:head:file','introduced evidence missing'),('introduced=no prior=file','introduced evidence missing'),('introduced=yes prior=none','introduced evidence missing')]:
    c.measure(2,[finding(intro=intro)],closed(1,1),fail=reason+': F2.1')
for flags in [[],['--review','file','--assessment','file'],['--assessment','file']]:
    run(c.folder,'stat','--stem','round','--round',1,'--adjudication','file','--parts','file',*flags,rc=2)
run(c.folder,'stat','--stem','item1_xrev','--round',1,'--adjudication','file','--parts','file','--assessment','file',rc=2)
run(c.folder,'stat','--stem','round','--round',1,'--adjudication','file','--review','file',rc=2)
c.measure(3,fail='round missing: 2')
c.measure(2,rows=closed(1,1))
c.measure(1,[MAJOR])
assert run(c.folder,'stall',rc=1)=='FAIL roundstat stale: 2'
c.put('round_roundstat1.json','altered')
c.measure(2,fail='roundstat altered: round_roundstat1.json')
assert run(c.folder,'stall',rc=1)=='FAIL roundstat altered: round_roundstat1.json'
(c.folder/'round_roundstat1.json').unlink()
assert run(c.folder,'stall',rc=1)=='FAIL round missing: 1'

# A review MAJOR at the six-round extension cap needs a ruling even off-stall.
c = Cycle('cap-split','adjudication', parts=''.join(f'{n}\n' for n in range(1, 7)))
for n in range(1, 6):
    count = 7 - n
    rows = closed(n-1, count+1) if n > 1 else ()
    c.measure(n, [finding(part=str(n), intro=UNKNOWN if n > 1 else '')] * count, rows)
cap_major = finding(part='6', intro=UNKNOWN).replace('CHEAP', 'EXPENSIVE(F3)')
c.measure(6, [cap_major], closed(5,2))
c.stall('no pass=none stop=none')
c.measure(6, [cap_major.replace('disposition=fix', 'disposition=backlog')], closed(5,2),
          fail='split needs addendum: F6.1')

c = Cycle('split')
reason = 'split needs addendum: F1.1'
for sev in ('BLOCKER','MAJOR'):
    c.measure(1,[finding(sev,disp='backlog')],fail=reason)
c.measure(1,[finding('MINOR',disp='backlog')])
backlog = finding(disp='backlog')+' ruling=addendum1'
c.measure(1,[backlog],fail=reason)
for body,correct_hash,passes in [
    ('APPROVER-GATE-SPLIT F1.1',False,False),
    ('OTHER-SPLIT F1.1',True,False),
    ('APPROVER-GATE-SPLIT F1.10',True,False),
    ('APPROVER-GATE-SPLIT F1.1',True,True),
]:
    path = c.put('addendum1.md',body)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    ledger(c.folder,'addendum1 sha256 '+(sha if correct_hash else '0'*64))
    c.measure(1,[backlog],fail='' if passes else reason)
c.measure(1,[MAJOR,MINOR])
rows = [('F1.1',NL,'ACCEPTED'),('F1.2',NL,'ACCEPTED')]
split = 'F1.1 — SPLIT — origin=stall-split'
c.measure(2,rows=rows,extra=split+' — split',fail=reason)
d = c.measure(2,rows=rows,extra=split+' ruling=addendum1 — split\nF1.2 — SPLIT — origin=pre-existing — split')
assert not d['prior_open'] and not d['material_open']
ledger(c.folder,'FOLLOWUP F1.1 #1 origin=stall-split sev=MAJOR')
c.measure(1,[MAJOR])
ledger(c.folder,'FOLLOWUP F1.2 #2 origin=stall-split sev=MINOR')
c.measure(1,[MAJOR])
ledger(c.folder,'FOLLOWUP F1.3 #3 origin=stall-split sev=BLOCKER')
c.measure(1,[MAJOR],fail='split needs addendum: F1.3')

c = Cycle('delta','item1_xrev')
c.measure(1,[MAJOR])
row = [('F1.1',NL,'ACCEPTED')]
args = dict(rows=row,closure=c.close('F1.1','delta-small'))
for delta in ('delta-review 2','delta-review round 2'):
    ledger(c.folder,delta+' supervisor DELTA size=small files=1 special=no why=none')
    c.measure(2,**args,fail='closure not eligible: F1.1')
c.measure(2,rows=row)
c.stall('yes why=not-falling ids=F1.1 pass=due stop=due')
c.record('STALL-PASS round=2 split=0 stepped=1')
ledger(c.folder,'delta-review item1_xrev 2 supervisor DELTA size=small files=1 special=no why=none')
d = c.measure(2,**args)
assert not d['persist']
c.stall('yes why=not-falling ids=none pass=spent stop=none')

c = Cycle('stop-alone')
c.measure(1,[MAJOR]+[MINOR]*3)
c.measure(2,[MINOR],[('F1.1',NL,'ACCEPTED')]+closed(1,4)[1:])
c.stall('no pass=none stop=due')

def git(repo,*args,check=True):
    return subprocess.run(['git','-C',repo,*args],check=check,capture_output=True,text=True,
                          env=dict(os.environ,GIT_AUTHOR_NAME='fixture',GIT_AUTHOR_EMAIL='fixture@example.invalid',
                                   GIT_COMMITTER_NAME='fixture',GIT_COMMITTER_EMAIL='fixture@example.invalid'))

c = Cycle('absence','adjudication')
repo = c.folder/'tree'
repo.mkdir()
git(repo,'init')
history = """commit refs/heads/base
mark :1
committer Fixture <fixture@example.invalid> 1 +0000
data 4
base
commit refs/heads/current
committer Fixture <fixture@example.invalid> 2 +0000
data 3
add
from :1
M 100644 inline added
data 4
new

done
"""
subprocess.run(['git','-C',repo,'fast-import','--quiet'],input=history,text=True,check=True)
base = git(repo,'rev-parse','base').stdout.strip()
assert git(repo,'cat-file','-e',base+':added',check=False).returncode
git(repo,'cat-file','-e','current:added')
c.measure(1,assessment=True)
intro = f'introduced=yes prior=absent:{base}:added'
c.measure(2,[finding(intro=intro+' at=added:1')],assessment=True)
c.measure(2,[finding(intro=intro)],assessment=True,fail='introduced evidence missing: F2.1')

for name in ('yes','no'):
    c,d = churn_case('intro-'+name,'5',['5/C6']*2,['5/C6']*2,'5',intro=f'introduced={name} prior=plan:1-2,4')
    assert d['new_bm_introduced_by_part']['5'][name]==2
    line = c.last.rsplit(' rs=',1)[0]
    result = (c.folder/'table.md').read_text()
    if name=='yes':
        before,answer = result,line
    else:
        assert before.replace('2 (2/0/0)','2 (0/2/0)')==result and answer==line

for command in ('stat','stall'):
    c = Cycle('owned-'+command)
    c.measure(1,[MINOR])
    owner = c.folder/'.owner'
    owner.mkdir()
    (owner/'claim').write_text('another-session 1\n')
    (c.folder/'.owner.lock').touch()
    snapshot = {p:p.read_bytes() for p in c.folder.rglob('*') if p.is_file()}
    args = ['--table',c.folder/'other-table'] if command=='stall' else ['--stem','round','--round',2,
            '--review',c.folder/'review1.md','--adjudication',c.folder/'adj1','--parts',c.folder/'parts']
    assert run(c.folder,command,*args,rc=1).startswith('FAIL CLAIM refused')
    assert snapshot=={p:p.read_bytes() for p in c.folder.rglob('*') if p.is_file()}

# Re-ledger an older stem after another item's round has become the latest.
c = Cycle('stems','item1_xrev')
d = c.measure(1,[MAJOR])
assert c.last==f'ROUNDSTAT item1_xrev round=1 newB=0 newM=1 newm=0 reopened=0 t=1 bm=1 recur=none persist=none rs={c.rs}'
c.stem = 'item2_xrev'
c.measure(1,[MINOR])
c.measure(2,rows=closed(1,1))
c.stall('no pass=none stop=none')
c.stem = 'item1_xrev'
d = c.measure(2,rows=[('F1.1',NL,'ACCEPTED')])
assert d['persist']==['F1.1']
c.stall('yes why=not-falling ids=F1.1 pass=due stop=due')

c = Cycle('chain')
c.measure(1,[MINOR])
c.measure(2,[finding(intro=UNKNOWN)],closed(1,1))
d = c.measure(3,[MINOR,finding(intro=UNKNOWN)+' recurs=F2.1'],closed(2,1),review_extra='F2.1')
assert d['persist']==d['material_open']==['F2.1']
c.stall('yes why=not-falling,recurring ids=F2.1 pass=due stop=due')

c = Cycle('spent-stop')
c.measure(1,[MAJOR,MAJOR])
c.measure(2,rows=[('F1.1',NL,'DISPUTED'),('F1.2',SOUND,'ACCEPTED')])
c.record('STALL-STOP round=2 ids=F1.1')
c.measure(3,[finding(intro=UNKNOWN)]*2,closed(1,1))
c.measure(4,[finding(intro=UNKNOWN)]*2,closed(3,2))
c.stall('yes why=not-falling ids=none pass=due stop=spent','yes loci=5 rounds=3,4 stop=due')

c = Cycle('spent-churn')
for n in (1,2):
    c.measure(n,[finding(intro=UNKNOWN if n>1 else '')]*2,closed(1,2) if n==2 else ())
c.record('STALL-CHURN round=2 loci=5')
c.measure(3,rows=[('F2.1',NL,'ACCEPTED'),('F2.2',SOUND,'ACCEPTED')])
c.stall('no pass=none stop=due','no stop=spent')

c = Cycle('assessment-missing-part','adjudication','plugins/cycles')
c.measure(1,[finding(part='assessment')],fail='locus not in parts: F1.1')

c = Cycle('closed-earlier','adjudication')
c.measure(1,[BLOCKER],assessment=True,closure=c.close('F1.1','no-reviewer'))
c.measure(2,assessment=True)
d = c.measure(3,[MINOR+' recurs=F1.1'],assessment=True)
exact(c,3,0,0,1,0,1,'F1.1')
assert d['bm']==1 and not d['persist'] and d['prior_open']==['F1.1','F3.1']

c = Cycle('dispositions')
d = c.measure(1,[finding(disp='ask'),finding(disp='stop')])
assert d['prior_open']==['F1.1','F1.2']
c.measure(2,[finding(intro=UNKNOWN)+' recurs=F2.1'],closed(1,2),fail='adjudication malformed: line 3')
c.measure(2,rows=closed(1,2),closure=c.close('F1.1','plan-verify'),fail='closure not eligible: F1.1')

c = Cycle('falling')
for n,k in enumerate((15,9,4),1):
    c.measure(n,[MINOR]*k,closed(n-1,old) if n>1 else ())
    old = k
    c.stall('no pass=none stop=none')

c = Cycle('minor-verify','item1_xrev')
d = c.measure(1,[MINOR],closure=c.close('F1.1','minor-verify'))
assert d['prior_open']==['F1.1'] and not d['state']['F1.1']['open']
for bad in ('missing',str(c.folder.parent/'capture')):
    c.measure(1,[MINOR],closure=c.close('F1.1','minor-verify').replace('capture',bad),
              fail='closure evidence missing: F1.1')
c.measure(1,[MAJOR],closure=c.close('F1.1','minor-verify'),fail='closure not eligible: F1.1')
c = Cycle('uncontradicted-plan')
c.measure(1,[MAJOR],closure=c.close('F1.1','plan-verify'))
d = c.measure(2,rows=closed(1,1))
assert not d['persist'] and not d['prior_open']

c = Cycle('statuses','adjudication','packages/app\npackages/app/api\nassessment\nold')
c.measure(1,[finding(part='packages/app/api/http')],assessment=True)
c.put('parts','packages/app\nunread\tunreviewed\nassessment\tsettled')
d = c.measure(2,assessment=True)
c.stall('yes why=not-falling ids=F1.1 pass=due stop=due')
table = (c.folder/'table.md').read_text()
assert '| old | - | 0 | 0 (0/0/0) | - |' in table
assert '| unread | unreviewed | 0 | - | - |' in table
assert 'converged: assessment,packages/app\n' in table

c = Cycle('all-lines',parts='x'*70+'\n'+'y'*70)
for n in (1,2):
    d = c.measure(n,[finding(part=p*70,intro=UNKNOWN if n>1 else '') for p in 'xyxy'],closed(1,4) if n==2 else [])
    for line in run(c.folder,'stall').splitlines():
        c.record(line)
c.record(f'STALL-CHURN round=2 loci=@2 rs={c.rs}')
assert run(c.folder,'stall').endswith(f'CHURN yes loci=@2 rs={c.rs} rounds=1,2 stop=spent')

c = Cycle('closure-mismatch')
c.measure(1,[MAJOR])
c.measure(2,rows=closed(1,1),skip='F1.1',extra='F1.1 — CLOSURE — REGRESSED — ACCEPTED — e',
          fail='closure line without row: F1.1')
c.measure(2,rows=closed(1,1),extra='F1.1 — CLOSURE — REGRESSED — ACCEPTED — e',
          fail='adjudication malformed: line 2')
c = Cycle('explicit-ruling')
c.put('hub_context.md',f'## Bindings\nCYCLE_GATE_NAME=PROJECT-GATE\nCYCLE_SCRATCH_ROOT={ROOT}\nCYCLE_PYTHON={sys.executable}\n')
path = c.put('addendum2.md','PROJECT-GATE-SPLIT F1.1')
ledger(c.folder,'addendum2 sha256 '+hashlib.sha256(path.read_bytes()).hexdigest())
c.measure(1,[finding(disp='backlog')+' ruling=addendum1'],fail=reason)
c.measure(1,[finding(disp='backlog')+' ruling=addendum2'])

# The same validated reviewer input maps to each cycle's own statistics.
for stem in ('round','item1_xrev','adjudication'):
    folder = new_set('validator-'+stem)
    shutil.copytree(HERE/'replay',folder,dirs_exist_ok=True)
    prior = ''
    for n in (1,2):
        review = folder/f'round{n}_review.md'
        subprocess.run([sys.executable,'-B',CLI.with_name('validate_review.py'),review,
                        '--round',str(n),'--mode','raw','--object','Plan','--prior',prior],
                       check=True,capture_output=True)
        answer = run(folder,'stat','--stem',stem,'--round',n,'--review',review,
                     '--parts',folder/'parts.txt','--adjudication',folder/f'round{n}_adjudication.md')
        ledger(folder,answer)
        prior = ','.join(json.loads((folder/f'{stem}_roundstat{n}.json').read_bytes())['prior_open'])


c = Cycle('no-reviewer-closures','adjudication')
d = c.measure(1,[MAJOR,BLOCKER],assessment=True)
exact(c,1,1,1,0,0,2)
c.stall('no pass=none stop=none')
d = c.measure(2,assessment=True,closure=c.close('F1.1','no-reviewer'))
exact(c,2,0,0,0,1,1,persist='F1.2')
c.stall('no pass=none stop=due')
closures = '\n'.join(c.close(i,'no-reviewer') for i in ('F1.1','F1.2'))
d = c.measure(2,assessment=True,closure=closures)
exact(c,2,0,0,0,0,0)
assert d['prior_open']==d['material_open']==[]
c.stall('no pass=none stop=none')

c = Cycle('churn-blockers')
d = c.measure(1,[finding(part=p) for p in ('5/C6','5/C7','5/C6','9')])
assert d['new_bm_by_part']==d['open_bm_by_part']=={'5':3,'9':1}
assert d['new_bm_by_locus']=={'5/C6':2,'5/C7':1,'9':1}
exact(c,1,0,4,0,0,4)
c.stall('no pass=none stop=none')
d = c.measure(2,[finding('BLOCKER','5/C6',UNKNOWN)]*2,closed(1,4))
exact(c,2,2,0,0,0,2)
c.stall('no pass=none stop=none','yes loci=5 rounds=1,2 stop=due')
c.record('STALL-CHURN round=2 loci=5')
c.measure(3,[finding('BLOCKER','5/C7',UNKNOWN)]*2,closed(2,2))
c.stall('yes why=not-falling ids=none pass=due stop=none','yes loci=5 rounds=2,3 stop=spent')
assert (c.folder/'state.md').read_text().count('STALL-CHURN ')==1

c = Cycle('review-grades')
args = ['--stem','round','--round',1,'--parts',c.folder/'parts','--review',
        c.put('review','F1.1 — BLOCKER — 5\nF1.2 — BLOCKER — 5'),'--adjudication',
        c.put('adj','- F1.1 — SUSTAINED-AS-MODIFIED — severity=MINOR disposition=fix cost=EXPENSIVE(F3) — ruling\n- F1.2 — REJECTED — evidence')]
result = run(c.folder,'stat',*args)
sha = hashlib.sha256((c.folder/'round_roundstat1.json').read_bytes()).hexdigest()
assert result==f'ROUNDSTAT round round=1 newB=0 newM=0 newm=1 reopened=0 t=1 bm=0 recur=none persist=none rs={sha[:12]}'
assert run(c.folder,'stat',*args)==result

c = Cycle('ruling-file')
sha = hashlib.sha256(b'APPROVER-GATE-SPLIT F1.1').hexdigest()
ledger(c.folder,'addendum1 sha256 '+sha)
c.measure(1,[backlog],fail='split needs addendum: F1.1')
c = Cycle('round-missing-file')
c.measure(1,[MINOR])
(c.folder/'round_roundstat1.json').unlink()
c.measure(2,fail='round missing: 1')

c = Cycle('review-closure-before-finding')
c.measure(1,[MAJOR])
d = c.measure(2,[MINOR+' recurs=F1.1'],closed(1,1),
              review_extra='F1.1\n| F1.1 | NOT-LANDED | quoted evidence |')
assert d['prior_open']==['F2.1'] and d['persist']==['F1.1']

c = Cycle('table-targets','adjudication')
c.measure(1,assessment=True)
for name in ('hub_context.md','assessment1.md','state.md'):
    path = c.folder/name
    original = path.read_bytes()
    assert run(c.folder,'stall','--table',path,rc=1)==f'FAIL table exists: {name}'
    assert path.read_bytes()==original
for directory in ('.stage','.owner'):
    target = c.folder/directory/'table.md'
    assert run(c.folder,'stall','--table',target,rc=1)=='FAIL table exists: table.md'
    assert not target.exists()
c.stall('no pass=none stop=none')
c.measure(2,assessment=True)
c.stall('yes why=not-falling ids=none pass=due stop=none')
assert '| 1 | 2 |' in (c.folder/'table.md').read_text()

c = Cycle('assessment-delta','adjudication')
ledger(c.folder,'delta-review adjudication 1 supervisor DELTA size=small files=1 special=no')
c.measure(1,[MAJOR],assessment=True,closure=c.close('F1.1','delta-small'),
          fail='closure not eligible: F1.1')
c.measure(1,[MAJOR],assessment=True,closure='prose\nF1.1 — SUPERVISOR-CLOSED — incomplete',
          fail='closure malformed: line 2')

c = Cycle('latest-delta','item1_xrev')
prefix = 'delta-review item1_xrev 1 supervisor DELTA '
for superseding in ('size=large files=4 special=no','size=small files=1 special=yes'):
    ledger(c.folder,prefix+'size=small files=1 special=no')
    ledger(c.folder,prefix+superseding)
    ledger(c.folder,prefix.replace('item1_xrev','item2_xrev')+'size=small files=1 special=no')
    ledger(c.folder,prefix.replace(' 1 supervisor',' 10 supervisor')+'size=small files=1 special=no')
    c.measure(1,[MAJOR],closure=c.close('F1.1','delta-small'),fail='closure not eligible: F1.1')

c = Cycle('nested-locus',parts='plugins\nplugins/cycles')
label = 'plugins/cycles/skills/cycle-plan'
d = c.measure(1,[finding(part=label)])
assert d['new_bm_by_locus']=={label:1} and d['new_bm_by_part']=={'plugins':0,'plugins/cycles':1}

c = Cycle('option-values','adjudication')
c.measure(1,assessment=True)
args = ['--stem','adjudication','--round',1,'--review',c.folder/'capture',
        '--parts',c.folder/'parts','--adjudication',c.folder/'adj1','--closure',c.folder/'capture']
for option in ('--stem','--round','--review','--parts','--adjudication','--closure','--assessment'):
    empty = args.copy()
    if option == '--assessment':
        empty[empty.index('--review')] = option
    empty[empty.index(option)+1] = ''
    run(c.folder,'stat',*empty,rc=2)
run(c.folder,'stall','--table','',rc=2)

directory = c.folder/'directory'
directory.mkdir()
outside = c.folder.parent/'other-input'
outside.write_text('outside')
link = c.folder/'link'
link.symlink_to(outside)
for path in ('relative', outside, directory, link):
    args[args.index('--review')+1] = path
    input_reason = 'file missing: directory' if path == directory else 'path outside set'
    table_reason = 'table exists: directory' if path == directory else 'path outside set'
    assert run(c.folder,'stat',*args,rc=1) == 'FAIL '+input_reason
    assert run(c.folder,'stall','--table',path,rc=1) == 'FAIL '+table_reason

for name in ('adjudication2','snapshot2','docs/audits/2026-12-19_modelrouter_0_26_0_cycles_2_4_0_implementation_plan_snapshot2_second_opinion.md','snapshot20','snapshot12','audit/snapshot'):
    c = Cycle('filed-'+Path(name).name,'adjudication')
    c.measure(1,assessment=True)
    line = f'FILED {name} review_sha256={c.sha}'
    if len(line) <= 160:
        c.record(line)
    else:
        ledger(c.folder,line)
    refusal = 'review exists for round 2'
    if name in ('snapshot20','snapshot12'):
        refusal = ''
    elif name == 'audit/snapshot':
        refusal = 'filing without round: snapshot'
    c.measure(2,assessment=True,fail=refusal)

c = Cycle('shortened-ids')
c.measure(1,[MAJOR]*30)
for count in (1,30):
    rows = [(f'F1.{k}',REG if k <= count else NL,'ACCEPTED') for k in range(1,31)]
    c.measure(2,rows=rows)
    exact(c,2,0,0,0,30,30,'F1.1' if count==1 else 'F1.1+29','F1.1+29')
    c.stall('yes why=not-falling,recurring ids=F1.1+29 pass=due stop=due')
    assert all(len(line.encode())<=160 for line in [c.last,*run(c.folder,'stall').splitlines()])

c = Cycle('disposed-chain')
c.measure(1,[MINOR,finding('MINOR',disp='backlog')],closure=c.close('F1.1','plan-verify'))
c.measure(2,rows=[('F1.1',NL,'ACCEPTED')],extra=split+' — split')
d = c.measure(3,[finding(intro=UNKNOWN)+' recurs=F1.1',MINOR+' recurs=F1.2'],review_extra='F1.1 F1.2')
assert d['prior_open']==['F3.1','F3.2']
assert d['material_open']==['F1.1'] and not d['state']['F1.1']['open']
d = c.measure(4,rows=closed(3,2))
assert not d['prior_open'] and not d['material_open']

c = Cycle('qualified-rulings')
def record_ruling(c,body):
    path = c.put('addendum1.md',body)
    c.record('addendum1 sha256 '+hashlib.sha256(path.read_bytes()).hexdigest())

def authorize(c,target):
    record_ruling(c,'APPROVER-GATE-SPLIT '+target)

authorize(c,'item1/F1.1')
for stem in ('item1_xrev','item2_xrev','round','adjudication'):
    c.stem = stem
    c.measure(1,[backlog],fail='' if stem=='item1_xrev' else reason)
c.stem = 'item2_xrev'
authorize(c,'F1.1')
c.measure(1,[backlog],fail=reason)
authorize(c,'item2/F1.1')
c.measure(1,[backlog])
c.record('FOLLOWUP item2/F1.1 #1 sev=MAJOR')
c.measure(1,[MINOR])
c.record('FOLLOWUP item1/F1.1 #2 sev=BLOCKER')
c.measure(1,[MINOR],fail='split needs addendum: item1/F1.1')
authorize(c,'item1/F1.1 item2/F1.1 F1.1')
c.measure(1,[MINOR])
c.record('FOLLOWUP F1.1 #3 sev=MAJOR')
c.measure(1,[MINOR],fail=reason)

for stem in ('item2_xrev','round'):
    c = Cycle('followup-item-'+stem)
    c.stem = stem
    c.record('FOLLOWUP bug-2 #1 sev=MAJOR')
    failure = 'split needs addendum: bug-2'
    c.measure(1,[MINOR],fail=failure)
    authorize(c,'bug-21 my-bug-2')
    c.measure(1,[MINOR],fail=failure)
    authorize(c,'bug-2')
    c.measure(1,[MINOR])
    c.record('FOLLOWUP item3 #2 sev=BLOCKER')
    authorize(c,'bug-2 item3')
    c.measure(1,[MINOR])

gate = 'APPROVER-GATE-SPLIT'
for index,(stem,body,allowed) in enumerate([
    ('round',f'{gate} F1.1',True),
    ('adjudication',f'{gate} F1.1',True),
    ('adjudication',f'{gate} S1.F1.1',True),
    ('round',f'{gate} F1.1.',True),
    ('round',f'{gate} F1.1, approved',True),
    ('adjudication',f'> {gate} F1.1\n{gate} S1.F1.1',True),
    ('adjudication',f'{gate} prior-record/S1.F1.1',False),
    ('adjudication',f'  > {gate} F1.1',False),
    ('adjudication',f'{gate} S2.F1.1',False),
    ('adjudication',f'{gate} XS1.F1.1',False),
    ('round',f'{gate} S1.F1.1',False),
    ('adjudication',f'> {gate} F1.1\n{gate} S1.F1.2',False),
    ('item1_xrev',f'> {gate} item1/F1.1\n{gate} item2/F1.1',False),
    ('round',f'> {gate}\nF1.1',False),
    ('round',f'{gate} F1.1.more pre-F1.1 F1.1-post',False),
]):
    c = Cycle(f'binding-{index}',stem)
    record_ruling(c,body)
    c.measure(1,[backlog],fail='' if allowed else reason)

c = Cycle('quoted-bug')
c.record('FOLLOWUP bug-2 #1 sev=MAJOR')
record_ruling(c,f'> {gate} bug-2\n{gate} bug-3')
c.measure(1,[MINOR],fail='split needs addendum: bug-2')
