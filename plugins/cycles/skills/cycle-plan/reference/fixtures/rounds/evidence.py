"""End-to-end delta and facts cases with a disposable object database."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1])
folder = root / 'implementation-cycle' / 'evidence'
folder.mkdir(parents=True)
repo = root / 'repo'
repo.mkdir()
cli = Path(__file__).resolve().parents[2] / 'rounds.sh'
context = folder / 'hub_context.md'
bindings = f'## Bindings\nCYCLE_SCRATCH_ROOT={root}\nCYCLE_PYTHON={sys.executable}\nCYCLE_GATE_NAME=MY-GATE\n'
context.write_text(bindings)
(folder/'repos.tsv').write_text(f'hub\t{repo}\n')


def check(rc, expected, *args):
    result = subprocess.run([cli,*args], text=True,capture_output=True,
                            env=dict(os.environ,CYCLE_SCRATCH_ROOT=str(root),CLAUDE_CODE_SESSION_ID="fixture"))
    actual = result.returncode,result.stdout,result.stderr
    wanted = (rc,'',expected+'\n') if rc==2 else (rc,expected+'\n','')
    assert actual == wanted,(args,actual,wanted)


def git(*args):
    return subprocess.check_output(['git','-C',repo,'-c','user.name=Fixture',
        '-c','user.email=fixture@example.invalid',*args],stderr=subprocess.DEVNULL).decode().strip()


def commit():
    git('add','-A')
    git('commit','-qm','snapshot')
    return git('rev-parse','HEAD')


git('init','-q')
(repo/'a file.txt').write_text('intro\nsee gate.sh:12 here\n')
for name in ('a','b','c','d','policy','hooks/test','dir/a','binary'):
    p = repo/name
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(b'base\n' if name!='binary' else b'\0old')
(repo/'.gitattributes').write_text('binary diff\na diff\n')
(repo/'bytes').write_bytes(b'\xff\nneedle\n')
base = commit()
triggers = folder/'triggers'
keys = ('architecture','migration','security','concurrency','statistics','acceptance','external','release')
trigger_text = ''.join(k+': no — fixture\n' for k in keys)+'undo: cheap — fixture\nitems: 1\nrepos: 1\n'
triggers.write_text(trigger_text)


def answer(files, lines, sections, why, special):
    return (f'DELTA size={"large" if why else "small"} files={files} lines={lines} sections={sections} '
            f'special={"yes" if special else "no"} why={why or "none"}')


def code(files,lines,why='',special=False,*,start=base,end=None,trigger=True):
    end = end or git('write-tree')
    args = ['delta',folder,'--kind','code','--from',start,'--to',end]
    if trigger:
        args += ['--triggers',triggers]
    check(0,answer(files,lines,'-',why,special),*args)


def modified(names, n=1):
    git('reset','--hard',base)
    for name in names:
        with (repo/name).open('a') as out:
            out.write('more\n'*n)
    git('add','-A')


for n in (30,31):
    modified(['a'],n)
    code(1,n,'lines' if n>30 else '')
for n in (3,4):
    modified('abcd'[:n])
    code(n,n,'files' if n>3 else '')
modified(['new'])
code(1,1,'status')
modified([])
git('rm','a')
code(1,1,'status')
modified([])
git('mv','a','renamed')
code(2,2,'status')
modified([])
(repo/'a').chmod(0o755)
git('add','a')
code(1,0,'mode')
modified([])
(repo/'binary').write_bytes(b'\0new')
git('add','binary')
code(1,0,'binary')
binary_head = commit()
for name, end, lines, why in [('binary', binary_head, 0, 'binary'), ('a', None, 1, '')]:
    if end is None:
        modified([name])
        end = commit()
    code(1, lines, why, end=end)
    (repo/'.gitattributes').write_text('binary -diff\na -diff\n')
    code(1, lines, why, end=end)
    git('restore', '.gitattributes')
modified([])
(repo/'a').unlink()
(repo/'a').symlink_to('b')
git('add','a')
code(1,2,'mode')
modified([])
git('update-index','--add','--cacheinfo',f'160000,{base},module')
pointer_tree = git('write-tree')
git('update-index','--cacheinfo',f'160000,{binary_head},module')
code(1,2,'mode',start=pointer_tree)
modified(['hooks/test'])
code(1,1,'full-path',True)
modified(['policy'])
context.write_text(bindings+''.join(f'CYCLE_TRACK_{k}={v}\n' for k,v in dict(
    MIN='standard',QUICK='files:1,lines:1',STANDARD='files:2,lines:2',FULL_PATHS='pol*',
    STANDARD_PATHS='',PUBLISH='',COLLECT='',HOLD='').items()))
code(1,1,'full-path',True)
context.write_text(bindings+'CYCLE_TRACK_MIN=invalid\n')
code(1,1,'full-path',True)
context.write_text(bindings)
for key in keys:
    triggers.write_text(trigger_text.replace(key+': no',key+': yes'))
    code(1,1,'trigger',True)
triggers.write_text(trigger_text)
code(1,1,'no-triggers',True,trigger=False)
modified(['a','b','c','hooks/test'],8)
code(4,32,'lines,files,full-path,no-triggers',True,trigger=False)
modified(['policy'])
head = commit()
code(1,1,end=head)
code(1,1,start=git('rev-parse',base+'^{tree}'),end=git('rev-parse',head+'^{tree}'))
check(2,'ERROR input','delta',folder,'--kind','code','--from',git('branch','--show-current'),'--to',head)

old,new = folder/'before',folder/'after'
plan_args = ['delta',folder,'--kind','plan','--from',old,'--to',new]


def plan(before,after,lines,sections,why='',special=False):
    old.write_text(before)
    new.write_text(after)
    check(0,answer(int(before!=after),lines,sections,why,special),*plan_args)


plan('same','same',0,0)
for n in (60,61):
    plan('## One\n','## One\n'+'new\n'*n,n,1,'lines' if n>60 else '')
for n in (3,4):
    before = ''.join(f'## {i}\n### Repeated\nold\n' for i in range(n))
    plan(before,before.replace('old','new'),2*n,n,'sections' if n>3 else '')
plan('## Old\n','## New\n',2,2)
plan('','## New\n',1,1)
plan('## Gone\n','',1,1)
for prefix in ('## Authority gates\n','## A\n#### DECISIONS\n##### Child\n',
               '## A\n**Branch and delivery**\n'):
    plan(prefix+'old\n',prefix+'new\n',2,1,'authority',True)
plan('## A\n','## A\nMY-GATE\n',1,1,'authority',True)
for before, after, sections in (
    ('## Decisions\nrule\n', '```\n## Decisions\nrule\n', 0),
    ('## Decisions\nrule\n', '## Decisions\n## Other\nrule\n', 1),
    ('**Decisions**\nrule\n', '**Decisions**\n**Other**\nrule\n', 0),
    ('## Decisions\nrule\n## Other\ntext\n', '## Decisions\nrule\ntext\n', 1),
):
    plan(before, after, 1, sections, 'authority', True)
    plan(after, before, 1, sections, 'authority', True)
for label in ('- **Authority gates:** details', '* **Decisions** details'):
    prefix = f'## A\n{label}\n**ADA** rules apply\n'
    plan(prefix+'old\n', prefix+'new\n', 2, 1, 'authority', True)
    for end in ('- **Other**:', '* **Next**.'):
        plan(prefix+end+'\n', prefix+end+'\nbody\n', 1, 1)
prefix = '## A\n**Decisions**\n**Next**\n~~~\n## Authority gates\n'
plan(prefix,prefix+'body\n',1,1)
context.write_text(bindings.replace('CYCLE_GATE_NAME=MY-GATE\n',''))
plan('## A\n','## A\nAPPROVER-GATE\n',1,1,'authority',True)
check(2,'ERROR input',*plan_args,'--triggers',triggers)
check(2,'ERROR input',*plan_args,'--repo','hub')
check(2,'ERROR input',*plan_args[:-1],repo/'a')

(repo/'policy').write_text('base\n')  # Worktree disagrees with the committed cite.
record = folder/'nested'/'build'
record.parent.mkdir()
record.write_text(f'cmd: skip\nHEAD: {base}\nexit: 7\ncommand: build | test\nHEAD: {head} detail\n'
                  f'exit=0 seconds=1\ncmd: inspect\nHEAD: {head}\nexit=0\nexit=1 seconds=2\n'
                  f'cmd: unknown\nHEAD: {head}\nexit=0x\nexit code 3\n')
sha = hashlib.sha256(record.read_bytes()).hexdigest()
exact = folder/'nested'/'exact'
exact.write_text(f'# exact_capture.sh v1\nworkdir=/w\nexpected_head={head}\ncommands_file=/c\n$ make check\nexit=5\nran\nexit=0\n'
                 f'$ false\nexit=1\nafter head={head} ignored_clean=0 status_exit=0\nend_utc=now\n'
                 f'CAPTURE OK head={head[:12]} commands=2 nonzero=1\n')
exact_sha = hashlib.sha256(exact.read_bytes()).hexdigest()
(folder/'nested'/'exact_failed').write_text(exact.read_text().replace('CAPTURE OK head=','CAPTURE FAIL head_after='))
(folder/'nested'/'exact_ambiguous').write_text(exact.read_text().replace('ran\n','$ ran\n'))
(folder/'nested'/'exact_other').write_text(exact.read_text().replace(head,base).replace(head[:12],base[:12]))
(folder/'alias').symlink_to(record)
cites = folder/'refs'
cites.write_text('policy:9 more\n\npolicy:1 absent\na file.txt:2 see gate.sh:12 here\ndir:1 absent\nbytes:1 needle\n')
out = folder/'item_facts.md'
args = ['facts',folder,'--base',base,'--head',head,'--cites',cites,'--out']
expected = f"""# Facts

base: {base}
head: {head}

## Totals

| files | added | deleted |
| --- | --- | --- |
| 1 | 1 | 0 |

## Files

| status | added | deleted | path |
| --- | --- | --- | --- |
| M | 1 | 0 | policy |

## Captures

| path | sha256 | command | HEAD | exit |
| --- | --- | --- | --- | --- |
| nested/build | {sha} | build \\| test | {head} detail | 0 |
| nested/build | {sha} | inspect | {head} | 1 |
| nested/build | {sha} | unknown | {head} | - |
| nested/exact | {exact_sha} | make check | {head} | 0 |
| nested/exact | {exact_sha} | false | {head} | 1 |

## Cites

| path | needle | line |
| --- | --- | --- |
| policy | more | 2 |
| policy | absent | missing |
| a file.txt | see gate.sh:12 here | 2 |
| dir | absent | missing |
| bytes | needle | 2 |
"""
facts_hash = hashlib.sha256(expected.encode()).hexdigest()
for dest in (out,folder/'again_facts.md'):
    check(0,f'FACTS files=1 lines=+1/-0 captures=5 cites=3/5 sha={facts_hash[:12]}',*args,dest)
    assert dest.read_text()==expected
check(1,'FAIL exists: '+out.name,*args,out)
assessment = folder/'assessment'
citation = f'[capture: nested/build {sha}]'
line = f'facts: {out} {facts_hash}\n'


def verify(body,expected,rc=1):
    assessment.write_text(body)
    check(rc,expected,'facts','--verify',assessment,out)


verify(line+f'ran [capture: nested/exact {exact_sha}]','FACTS verify ok figures=0 claims=1',0)
verify(line+'1 file, +1/−0\nPassed 77 files '+citation+'\n~~~\nran\n~~~','FACTS verify ok figures=3 claims=1',0)
for body,why in [('+2/-0','figure'),('3 files','files'),('rAn','claim'),('passes','claim'),
                 (citation.replace(sha,'f'*64),'capture')]:
    verify(line+body,f'FAIL {why}: line 2')
verify('~~~\n'+line+'~~~','FAIL facts not cited')
(folder/'.owner').mkdir()
(folder/'.owner'/'claim').write_text('other-session')
(folder/'.owner.lock').touch()
check(1,'FAIL CLAIM refused owner=other-sessio beat=0 runs=0 why=owner',*args,folder/'foreign_facts.md')
assert not (folder/'foreign_facts.md').exists()

# A diverging base adds an unrelated file. Triple-dot figures start at the merge base.
git('restore','policy')
git('checkout','-qb','divergent',base)
(repo/'unrelated').write_text('divergent\n')
divergent = commit()
git('checkout','-q','--detach',head)
(repo/'dir/a').write_text('one\ntwo\nmatch\nthree\nmatch again\n')
revision = commit()
(folder/'.owner'/'claim').write_text('fixture')
cites.write_text('dir/a:6 match\n')
out = folder/'divergent_facts.md'
args = ['facts',folder,'--base',divergent,'--head',revision,'--cites',cites,'--out',out]
expected = (expected.replace(base,divergent).replace(head,revision)
            .replace('| 1 | 1 | 0 |','| 2 | 6 | 1 |')
            .replace('| M | 1 | 0 | policy |','| M | 5 | 1 | dir/a |\n| M | 1 | 0 | policy |'))
expected = '\n'.join(s for s in expected.split('\n') if not s.startswith('| nested/'))
expected = expected[:expected.index('| policy | more')]+'| dir/a | match | 5 |\n'
facts_hash = hashlib.sha256(expected.encode()).hexdigest()
check(0,f'FACTS files=2 lines=+6/-1 captures=0 cites=1/1 sha={facts_hash[:12]}',*args)
assert out.read_text()==expected
line = f'facts: {out} {facts_hash}\n'
verify(line+'dir/a +5/-1\n`a` +5/−1','FACTS verify ok figures=2 claims=0',0)
verify(line+'policy +5/-1','FAIL figure: line 2')

hub = repo
repo = root/'second'
repo.mkdir()
git('init','-q')
(folder/'repos.tsv').write_text(f'hub\t{hub}\nsecond\t{repo}\n')
(repo/'a').write_text('second\n')
second_base = commit()
(repo/'a').write_text('two\nlines\n')
second_head = commit()
check(0,answer(1,3,'-','',False),'delta',folder,'--kind','code','--repo','second',
      '--from',second_base,'--to',second_head,'--triggers',triggers)
out = folder/'second_facts.md'
second_expected = (expected.replace(divergent,second_base).replace(revision,second_head)
                   .replace('| 2 | 6 | 1 |','| 1 | 2 | 1 |')
                   .replace('| M | 5 | 1 | dir/a |\n| M | 1 | 0 | policy |','| M | 2 | 1 | a |')
                   .replace('| dir/a | match | 5 |\n',''))
short_hash = hashlib.sha256(second_expected.encode()).hexdigest()[:12]
check(0,f'FACTS files=1 lines=+2/-1 captures=0 cites=0/0 sha={short_hash}','facts',folder,
      '--repo','second','--base',second_base,'--head',second_head,'--out',out)
assert out.read_text() == second_expected
