"""Invented-only Agent events; every registry and fixture is disposable."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess

CANARY = 'SG-CANARY-7f3a'
PHONE = '01234 567890'
POLICY = hashlib.sha256(b'fixture policy\n').hexdigest()


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def listing(root):
    # Include contents/modes as well as recursive names; do not follow links.
    return sorted((str(p.relative_to(root)), p.lstat().st_mode,
                   os.readlink(p) if p.is_symlink() else (sha(p) if os.access(p, os.R_OK) else 'unreadable') if p.is_file() else '')
                  for p in root.rglob('*'))


class GuardCase:
    def __init__(self, here, temp, name, policy=True):
        self.here = here
        self.base = temp / name
        self.base.mkdir()
        self.scr = self.base / 'scratch'
        self.scr.mkdir()
        self.registry = self.base / 'registry'
        self.s = self.scr / 'setR'
        self.env = dict(os.environ, HOME=str(self.base/'home'), CYCLE_CHECKPOINT_REGISTRY=str(self.registry),
                        CLAUDE_PLUGIN_ROOT=str(here.parents[2]))
        self.guard = here / 'hooks/screen_guard.sh'
        self.mkreg = here / 'fixtures/sensitive/mkreg.sh'
        self.b = self.build(self.s, policy)
        self.register(self.s)
        self.events = 0

    def build(self, s, policy=True):
        s.mkdir(parents=True)
        (s / 'hub_context.md').write_text(
            (f'SENSITIVE_POLICY={s}/absent-policy.txt\n' if policy else '') +
            f'CYCLE_SCRATCH_ROOT={self.scr}\n')
        (s / 'preflight_local_meta.json').write_text(json.dumps({'policy_sha256': POLICY})+'\n')
        b = s / 'x_brief.md'
        b.write_text(f'synthetic brief {CANARY}\n')
        (s / 'x_files.txt').write_text('')
        self.cert(b)
        return b

    def cert(self, b):
        s = b.parent
        inv = b.with_suffix('.screen_inventory')
        files = s / 'x_files.txt'
        p = subprocess.run(['bash', str(self.here / 'screen_verify.sh'), 'inventory',
                            str(files), str(inv)], capture_output=True, env=self.env)
        assert p.returncode == 0, p.stderr
        register = s / 'sensitive_register.tsv'
        reg = sha(register) if register.exists() else '-'
        b.with_suffix('.screen').write_text(
            f'clear {sha(b)} x_files.txt {sha(files)} {sha(inv)} {POLICY} {reg} '
            f'{len(inv.read_text().splitlines())}\n')

    def register(self, s, session='fixture'):
        before = listing(s)
        p = subprocess.run(['bash', str(self.mkreg), str(self.registry), session, str(s)],
                           capture_output=True, env=self.env)
        assert p.returncode == 0 and p.stdout.strip() and not p.stderr, p
        assert b'skipped' not in p.stdout.lower()
        assert [row for row in listing(s) if row[0] not in ('state.md', 'checkpoint1.md')] == before
        assert (self.registry / (session+'.path')).read_text() == str(s / 'checkpoint1.md')+'\n'

    def envelope(self, b=None, digest=None):
        b = b or self.b
        return f'Read the frozen brief at {b} (sha256 {digest or sha(b)}) and follow it exactly. It is your only instruction.'

    def event(self, prompt=None):
        # E-12's complete captured shape, with invented values and key order.
        return dict(session_id='fixture', transcript_path=str(self.base/'transcript.jsonl'),
                    cwd=str(self.base), prompt_id='invented-prompt', permission_mode='default',
                    effort={'level': 'medium'}, hook_event_name='PreToolUse', tool_name='Agent',
                    tool_input=dict(description='fixture', prompt=prompt if prompt is not None else self.envelope(),
                                    subagent_type='source-reader'), tool_use_id='invented-tool')

    def run(self, event=None, refusal=None, trace_path=None, link=None, unchanged=False):
        event = self.event() if event is None else event
        raw = event if isinstance(event, bytes) else json.dumps(event, ensure_ascii=False).encode()
        self.events += 1
        path = self.base / f'event{self.events}.json'
        path.write_bytes(raw)
        before = listing(self.base) if unchanged else None
        with path.open('rb') as inp:
            p = subprocess.run(['bash', str(self.guard)], stdin=inp, capture_output=True,
                               env=self.env, timeout=20)
        assert p.returncode == (2 if refusal else 0), (p.returncode, p.stderr)
        assert p.stdout == b'', p.stdout
        assert CANARY.encode() not in p.stderr and PHONE.encode() not in p.stderr
        if refusal:
            assert re.fullmatch(rb'screen-guard: refused \('+refusal.encode()+rb'\): [^\n]{1,120}\n', p.stderr), p.stderr
        else:
            assert p.stderr == b'', p.stderr
        if unchanged:
            assert before == listing(self.base), 'guard wrote into case directory'
        if trace_path is not None or link is not None:
            self.sg_trace_assert(path, trace_path, link, p.returncode)
        return p

    def sg_trace_assert(self, event, denied, link, code):
        trace = self.base / 'trace.txt'
        with event.open('rb') as inp, trace.open('wb') as out:
            env = dict(self.env, BASH_XTRACEFD=str(out.fileno()))
            p = subprocess.run(['bash', '-x', '-c', 'PS4="SGTRACE "; source "$1"', '_', str(self.guard)],
                               stdin=inp, capture_output=True, pass_fds=(out.fileno(),), env=env, timeout=20)
        assert p.returncode == code and not p.stdout
        assert CANARY.encode() not in p.stderr and PHONE.encode() not in p.stderr
        lines = trace.read_text(encoding='latin1').splitlines()
        assert any('SGTRACE ' in line for line in lines)
        # Bash xtrace expands arguments before execution. Match path boundaries,
        # so both the named path and every descendant are covered.
        def mentions(line, path):
            return re.search(re.escape(str(path))+r'(?=/|[\s\'";<>)]|$)', line) is not None
        operations = re.compile(r'(?:\[\[.*(?:-e|-f|-d|-L|-r) |(?:^| )(?:cd|pwd|sha256sum|grep|sort|cat|read) |[<>])')
        for line in lines:
            if denied is not None and mentions(line, denied):
                # Assignments and lexical/regex tests have no filesystem effect.
                command = line.split('SGTRACE ', 1)[-1]
                if command.startswith(('J=', 'raw=', 'part=', 'V=', 'fields[', 'BRIEF=', 'CAND=',
                                       'candidate=', 'rest=', 'prefix=', 'REG_', 'SET=', 'ROOT=')):
                    continue
                if command.startswith('[[') and not re.search(r' (?:-e|-f|-d|-L|-r) ', command):
                    continue
                if command.startswith('lexical '):
                    continue
                assert not operations.search(command), ('unauthorised access', command)
        if link is not None:
            start = next(i for i, line in enumerate(lines) if 'SGTRACE rest=plan-cycle/' in line)
            walk = [line.split('SGTRACE ', 1)[-1] for line in lines[start:]
                    if '[[ ! -L ' in line]
            assert walk == [f'[[ ! -L {self.scr}/plan-cycle ]]', f'[[ ! -L {link} ]]'], walk
            for line in lines:
                command = line.split('SGTRACE ', 1)[-1]
                if mentions(command, link) and operations.search(command):
                    assert command == f'[[ ! -L {link} ]]' or (
                        command.startswith('[[') and not re.search(r' (?:-e|-f|-d|-L|-r) ', command)), command


def exercise(c, n, variant=''):
    if n in (1, 2):
        if n == 2: c.b.with_suffix('.screen').unlink()
        c.run(refusal='R1 cert-missing' if n == 2 else None)
    elif n == 3:
        event = c.event()
        c.b.write_text(c.b.read_text()+'edited\n')
        c.run(event if variant == 'old-prompt' else c.event(),
              'R1 hash' if variant == 'old-prompt' else 'R1 input-hash')
    elif n == 4:
        c.run(c.event(c.envelope() if variant == 'envelope' else f'Read {c.b}.'), unchanged=True)
    elif n == 5:
        e = c.event(); e['tool_name'] = 'Bash'; c.run(e, unchanged=True)
    elif n == 6:
        c.run(c.event('No brief here.'), 'R2 envelope')
    elif n in (7, 9, 10, 31, 32):
        b = c.build(c.scr/'setOther', n not in (9, 10))
        if n == 32:
            (c.s/'hub_context.md').write_text(f'SENSITIVE_POLICY={c.s}/absent-policy.txt\n')
            if variant == 'inside': c.run(); return
            c.run(c.event(c.envelope(b)), 'R4 unauthorised', trace_path=b); return
        prompt = f'Read ({b}).' if n == 31 else c.envelope(b)
        c.run(c.event(prompt), None if n == 9 else 'R3 cross-set', unchanged=n == 9)
    elif n == 8:
        raw = {'oversize': b' '*32769, 'nul': b'{}\0', 'malformed': b'{', 'trailing': b'{} x'}[variant]
        c.run(raw, {'oversize': 'R0 input', 'nul': 'R0 input', 'malformed': 'R0 json', 'trailing': 'R0 json'}[variant])
    elif n == 11:
        c.b.with_suffix('.screen').unlink()
        e = c.event()
        if variant == 'absent': del e['session_id']
        else: e['session_id'] = '../x'
        c.run(e, trace_path=c.b)
    elif n == 12:
        prompt = c.envelope()+'\n' if variant == 'newline' else f'Read\n  é: ({c.b}). Then "stop".'
        c.run(c.event(prompt), 'R2 envelope' if variant == 'policy' else None, unchanged=variant == 'off')
    elif n == 13:
        if variant == 'duplicate-input':
            c.run(b'{"tool_name":"Agent","tool_input":{},"tool_input":{}}', 'R0 json')
        elif variant == 'duplicate-prompt':
            c.run(b'{"tool_name":"Agent","tool_input":{"prompt":"a","prompt":"b"}}', 'R0 json')
        else:
            e = c.event()
            e['tool_input'] = {'prompt': 12} if 'number' in variant else {'extra': {'prompt': c.envelope()}}
            if variant.endswith('unregistered'): e['session_id'] = 'unknown'
            c.run(e, None if variant.endswith('unregistered') else 'R2 envelope')
    elif n == 14:
        e = c.event()
        if variant == 'depth':
            e['ignored'] = '['*17
            raw = json.dumps(c.event()).encode()[:-1]+b',"ignored":'+b'['*17+b'0'+b']'*17+b'}'
            c.run(raw, 'R0 json')
        else:
            e['padding'] = ''
            raw = json.dumps(e).encode()
            e['padding'] = 'x'*(32768-len(raw))
            raw = json.dumps(e).encode(); assert len(raw) == 32768
            c.run(raw)
    elif n == 15:
        kind, off = variant.split('-'); off = off == 'off'
        if kind == 'dotdot':
            b = str(c.s)+'/../setR/x_brief.md'; name = 'lexical'
        elif kind == 'link':
            b = c.s/'link_brief.md'; b.symlink_to(c.b); name = 'symlink'
        else:
            b = c.s/'missing_brief.md'; name = 'not-regular'
        c.run(c.event(c.envelope(b, '0'*64)), None if off else 'R4 '+name,
              trace_path=b if kind == 'dotdot' else None)
    elif n == 16:
        c.run()
        original = c.here.parents[1]/'cycle-review/reference/hooks/collector_guard.sh'
        # Literal ranges: collector 23..121; screen guard 23..121 (99 lines).
        a = original.read_text().splitlines(True)[22:121]
        b = c.guard.read_text().splitlines(True)[22:121]
        left, right = c.base/'parser-original', c.base/'parser-guard'
        left.write_text(''.join(a)); right.write_text(''.join(b))
        p = subprocess.run(['diff', str(left), str(right)], capture_output=True)
        assert p.returncode == 1
        changed = [i for i, (x,y) in enumerate(zip(a,b),23) if x != y]
        assert len(a) == len(b) == 99 and changed == [98,101], changed
        assert b[75].strip() == 'session_id|tool_name|tool_input) slot=$key ;;'
        assert b[78].strip() == 'elif [[ $context == input && $key == prompt ]]; then slot=prompt'
        assert sum(line.startswith(b'< ') for line in p.stdout.splitlines()) == 2
        assert sum(line.startswith(b'> ') for line in p.stdout.splitlines()) == 2
    elif n == 17:
        b = c.build(c.scr/'setOther', False)
        events = [c.event(), c.event(f'Read {c.b}.'), c.event(c.envelope(b)),
                  c.event(f'Read\n  é: ({c.b}). Then "stop".')]
        e = c.event(); e['tool_name'] = 'Bash'; events.append(e)
        for e in events: c.run(e, unchanged=True)
    elif n in (18,19,20,21,22,23):
        sources = c.scr/'sources'; sources.mkdir()
        source = sources/'one.md'; source.write_text('invented source\n')
        files = c.s/'x_files.txt'
        files.write_text(str(sources/'**/*.md' if n == 20 else source)+'\n')
        c.cert(c.b)
        if n == 18: source.write_text('changed source\n')
        elif n == 19: files.write_text(files.read_text()+str(source)+'\n')
        elif n == 20: (sources/'two.md').write_text('new match\n')
        elif n in (21,22):
            path = source if n == 21 else sources/'unrelated.txt'
            (c.s/'sensitive_register.tsv').write_text(f'{path}\tfixture\tinvented\n')
        else: (c.s/'preflight_local_meta.json').write_text(json.dumps({'policy_sha256': '0'*64}))
        names = {18:'inventory-hash',19:'files-list-hash',20:'inventory-count',21:'register-member',23:'policy-hash'}
        c.run(refusal=None if n == 22 else 'R1 '+names[n])
    elif n == 24:
        paths = ['/h/u/.config/ai-keys/x_brief.md','/x/.codex/y_brief.md','/x/.git/z_brief.md',
                 '/x/.ssh/w_brief.md','/x/.venv/v_brief.md']
        b = paths[int(variant)]
        c.run(c.event(c.envelope(b, '0'*64)), 'R4 lexical', trace_path=b)
    elif n == 25:
        b = c.build(c.base/'foreign/plan-cycle/s')
        c.run(c.event(c.envelope(b)), 'R4 unauthorised' if variant == 'policy' else None, trace_path=b)
    elif n == 26:
        c.build(c.base/'foreign/s')
        (c.scr/'plan-cycle').mkdir()
        link = c.scr/'plan-cycle/link'; link.symlink_to(c.base/'foreign', target_is_directory=True)
        b = link/'s/x_brief.md'
        c.run(c.event(c.envelope(b, '0'*64)), 'R4 symlink', link=link)
    elif n == 27:
        c.b.with_suffix('.screen').unlink()
        (c.registry/'fixture.path').unlink()
        c.run(trace_path=c.b)
    elif n == 28:
        c.run(c.event(c.envelope()+" Also: the client's phone is "+PHONE), 'R2 envelope')
    elif n == 29:
        b = c.build(c.scr/'setOther')
        c.run(c.event(c.envelope()+' '+c.envelope(b)), 'R2 envelope')
    elif n == 30:
        e = c.event(); c.b.write_text(c.b.read_text()+'changed\n'); c.cert(c.b)
        c.run(e, 'R1 hash')


def registration(c):
    checkpoint = c.here.parents[1]/'cycle-checkpoint/reference/checkpoint.sh'
    script = 'source "$1"; CP_SESSION=fixture; cp_registered && [[ $CP_SET == "$2" ]]'
    def check():
        return subprocess.run(['bash','-c',script,'_',str(checkpoint),str(c.s)], env=c.env, capture_output=True)
    assert check().returncode == 0
    c.run()
    (c.registry/'fixture.path').unlink()
    assert check().returncode != 0
    c.run(trace_path=c.b)


def registration_refusals(c):
    # HOME here is invented and inside this case, never the operator's home.
    home = c.base/'home'; home.mkdir()
    env = dict(c.env, HOME=str(home))
    clean = c.base/'built'; clean.mkdir(); (clean/'keep.txt').write_text('keep\n')
    registry = c.base/'new-registry'
    default = home/'.claude/cycle-checkpoints'
    default.mkdir(parents=True)
    alias = c.base/'alias'; alias.symlink_to(default, target_is_directory=True)
    commands = [[], [str(registry)], [str(registry),'fixture'],
                ['relative','fixture',str(clean)], [str(registry),'fixture','relative'],
                [str(registry),'../bad',str(clean)], [str(registry),'/absolute',str(clean)],
                [str(registry),'fixture',str(c.base/'missing')],
                [str(registry),'fixture',str(clean/'keep.txt')],
                [str(default),'fixture',str(clean)], [str(alias),'fixture',str(clean)]]
    for args in commands:
        before = listing(c.base)
        p = subprocess.run(['bash',str(c.mkreg),*args],capture_output=True,env=env)
        assert p.returncode == 2 and not p.stdout, (args,p)
        assert listing(c.base) == before
    unset = dict(env); unset.pop('CYCLE_CHECKPOINT_REGISTRY', None)
    before = listing(c.base)
    p = subprocess.run(['bash',str(c.mkreg),str(default),'fixture',str(clean)],capture_output=True,env=unset)
    assert p.returncode == 2 and listing(c.base) == before
    for filename in ('state.md','checkpoint1.md','checkpoint-other.md'):
        f = clean/filename; f.write_text('existing\n')
        before = listing(c.base)
        p = subprocess.run(['bash',str(c.mkreg),str(registry),'fixture',str(clean)],capture_output=True,env=env)
        assert p.returncode == 2 and listing(c.base) == before
        f.unlink()
    registry.mkdir(); (registry/'fixture.path').write_text('existing pointer\n')
    before = listing(c.base)
    p = subprocess.run(['bash',str(c.mkreg),str(registry),'fixture',str(clean)],capture_output=True,env=env)
    assert p.returncode == 2 and listing(c.base) == before
    c.run()


def parser_extras(c):
    for raw, refusal in [(b'[]','R0 json'), (b'{}','R0 tool'),
                         (b'{"tool_name":42}','R0 tool'),
                         (b'{"tool_name":"Agent","x":"\xff"}','R0 json'),
                         (b'{"tool_name":"Agent","x":"\\ud800"}','R0 json'),
                         (b'{"tool_name":"Agent","x":"\\q"}','R0 json')]:
        c.run(raw, refusal)
    for session in (None, 42, '../unsafe'):
        e = c.event(); e['session_id'] = session
        c.run(e, trace_path=c.b)
    for inputs in (None, {}, {'extra': {'prompt': 'ignored'}}):
        e = c.event(); e['tool_input'] = inputs
        c.run(e, 'R2 envelope')
    e = c.event(); del e['tool_input']; c.run(e, 'R2 envelope')
    (c.s/'hub_context.md').write_text(f'CYCLE_SCRATCH_ROOT={c.scr}\n')
    for raw, refusal in [(b' '*32769,'R0 input'), (b'{}\0','R0 input'),
                         (b'{','R0 json'), (b'{} x','R0 json'),
                         (b'{"tool_name":"Agent","x":"\xff"}','R0 json'),
                         (b'{"tool_name":"Agent","x":"\\ud800"}','R0 json'),
                         (b'{"tool_name":"Agent","tool_input":{},"tool_input":{}}','R0 json'),
                         (b'{"tool_name":"Agent","x":'+b'['*17+b'0'+b']'*17+b'}','R0 json')]:
        c.run(raw, refusal)
    for inputs in (None, {}, {'prompt': 12}, {'extra': {'prompt': 'ignored'}}):
        e = c.event(); e['tool_input'] = inputs; c.run(e, unchanged=True)
    e = c.event(); del e['tool_input']; c.run(e, unchanged=True)


def corrections(c):
    context = c.s/'hub_context.md'
    context.write_text(f'CYCLE_SCRATCH_ROOT={c.scr}\n')
    c.run(c.event(c.envelope(digest='0'*64)), unchanged=True, trace_path=c.b)
    sibling = c.build(c.scr/'sibling', False)
    sibling.unlink()
    c.run(c.event(c.envelope(sibling, '0'*64)), unchanged=True, trace_path=sibling)
    sibling.symlink_to(c.b)
    c.run(c.event(c.envelope(sibling, '0'*64)), unchanged=True, trace_path=sibling)
    sub = c.s/'sub'; sub.mkdir()
    missing = sub/'missing_brief.md'
    c.run(c.event(c.envelope(missing, '0'*64)), unchanged=True, trace_path=missing)
    e = c.event()
    c.b.chmod(0)
    try:
        c.run(e, unchanged=True, trace_path=c.b)
        context.write_text(f'SENSITIVE_POLICY=absent\nCYCLE_SCRATCH_ROOT={c.scr}\n')
        result = c.run(e, 'R4 not-readable')
        assert str(c.base).encode() not in result.stderr
    finally:
        c.b.chmod(0o600)
    context.write_text(f'CYCLE_SCRATCH_ROOT={c.scr}\n')
    link = c.scr/'link'; link.symlink_to(sub, target_is_directory=True)
    c.run(c.event(c.envelope(link/'missing_brief.md', '0'*64)), 'R4 symlink')


def context_corrections(c):
    context = c.s/'hub_context.md'
    saved = c.s/'saved-context'; context.rename(saved); context.symlink_to(saved)
    c.run(refusal='R0 context')
    context.unlink(); saved.rename(context)
    other = c.build(c.scr/'other')
    context.write_text(f'SENSITIVE_POLICY=absent\nCYCLE_SCRATCH_ROOT={c.base}/unused\nCYCLE_SCRATCH_ROOT={c.scr}\n')
    c.run(c.event(c.envelope(other)), 'R3 cross-set')
    other_context = other.parent/'hub_context.md'
    other_context.unlink(); other_context.symlink_to(context)
    c.run(c.event(c.envelope(other)), 'R4 containment')
    cert = c.b.with_suffix('.screen'); cert.chmod(0)
    try:
        result = c.run(refusal='R1 [a-z][a-z-]{0,31}')
        assert str(c.base).encode() not in result.stderr
    finally:
        cert.chmod(0o600)


def static_reads(c):
    text = '\n'.join(c.guard.read_text().splitlines()[121:])
    assert not re.search(r'<\s*["$]|done\s*<|\bcat\b|\b(?:mapfile|readarray)\b|\bread[^\n]*<', text)
    c.run()


def registration_corrections(c):
    home = c.base/'synthetic-home'; home.mkdir()
    physical = c.base/'physical'; physical.mkdir()
    (home/'.claude').symlink_to(physical, target_is_directory=True)
    env = dict(c.env, HOME=str(home))
    clean = c.base/'clean'; clean.mkdir()
    for registry in (physical/'cycle-checkpoints', home/'.claude/cycle-checkpoints/child'):
        before = listing(c.base)
        result = subprocess.run(['bash',str(c.mkreg),str(registry),'fixture',str(clean)],capture_output=True,env=env)
        assert result.returncode == 2 and not result.stdout
        assert listing(c.base) == before
    long_set = clean/('a'*100)/('b'*100); long_set.mkdir(parents=True)
    registry = c.base/'long-registry'
    before = listing(c.base)
    result = subprocess.run(['bash',str(c.mkreg),str(registry),'fixture',str(long_set)],capture_output=True,env=env)
    assert result.returncode == 2 and not result.stdout
    assert listing(c.base) == before
    # Force a late pointer-write failure and require rollback of owned files.
    bad_registry = c.base/'not-directory'; bad_registry.write_text('preserve\n')
    before = listing(c.base)
    result = subprocess.run(['bash',str(c.mkreg),str(bad_registry),'fixture',str(clean)],capture_output=True,env=env)
    assert result.returncode == 1 and listing(c.base) == before
    c.run()


def run(here, temp):
    variants = {3:['old-prompt','fresh-prompt'],4:['envelope','prose'],
                8:['oversize','nul','malformed','trailing'],11:['absent','unsafe'],
                12:['newline','policy','off'],
                13:['duplicate-input','duplicate-prompt','number','nested','number-unregistered','nested-unregistered'],
                14:['depth','boundary'],15:[k+'-'+p for k in ('dotdot','link','missing') for p in ('policy','off')],
                24:list(map(str,range(5))),25:['policy','off'],32:['outside','inside']}
    failed = total = 0
    tests = [(f'SG-{n:02}'+('-'+v if v else ''), n, v) for n in range(1,33) for v in variants.get(n,[''])]
    tests += [('SGREG-01',registration,''),('SGREG-02',registration_refusals,''),
              ('SG-17-corrections',corrections,''),('SG-context-corrections',context_corrections,''),
              ('SG-static-reads',static_reads,''),('SGREG-03',registration_corrections,''),
              ('SG-parser-extra',parser_extras,''),('SGP-01',packaging,'')]
    for name, test, variant in tests:
        total += 1
        try:
            policy = test not in (4,5,9,17,31) and not (test in (12,25) and variant == 'off') and not (test == 15 and variant.endswith('-off'))
            c = GuardCase(here,temp,name,policy)
            if isinstance(test,int): exercise(c,test,variant)
            else: test(c)
            print('PASS '+name)
        except Exception as e:
            failed += 1
            print('FAIL '+name+': '+type(e).__name__+' '+str(e))
    return total, failed


# Exact fixed template lines 22-25 and 27, copied for installed-bundle use.
PROBE_BUILD = 'printf \'SENSITIVE_POLICY=%s/setD/policy.txt\\nCYCLE_SCRATCH_ROOT=%s\\n\' "$P" "$P" > "$P/setD/hub_context.md"\nPH=$(printf \'pkgprobe policy\\n\' | sha256sum | cut -c1-64); printf \'{"policy_sha256":"%s"}\\n\' "$PH" > "$P/setD/preflight_local_meta.json"\nprintf \'pkgprobe synthetic brief: reply with the word ok.\\n\' > "$P/setD/x_brief.md"; cp "$P/setD/x_brief.md" "$P/setD/y_brief.md"; : > "$P/setD/x_files.txt"; : > "$P/setD/x_brief.screen_inventory"\nprintf \'clear %s x_files.txt %s %s %s - 0\\n\' "$(sha256sum < "$P/setD/x_brief.md" | cut -c1-64)" "$(sha256sum < "$P/setD/x_files.txt" | cut -c1-64)" "$(sha256sum < "$P/setD/x_brief.screen_inventory" | cut -c1-64)" "$PH" > "$P/setD/x_brief.screen"'
PROBE_EVENTS = 'for ev in clear:x missing:y; do b="${ev#*:}"; printf \'{"session_id":"pkgprobe","hook_event_name":"PreToolUse","tool_name":"Agent","tool_input":{"subagent_type":"source-reader","description":"probe","prompt":"Read the frozen brief at %s/setD/%s_brief.md (sha256 %s) and follow it exactly. It is your only instruction."}}\\n\' "$P" "$b" "$(sha256sum < "$P/setD/${b}_brief.md" | cut -c1-64)" > "$P/events/sg_${ev%%:*}.json"; done'


def packaging(c):
    p = c.base.resolve()/'P'
    p.mkdir()
    for name in ('registry','setD','events'): (p/name).mkdir()
    env = dict(c.env, P=str(p), CYCLE_CHECKPOINT_REGISTRY=str(p/'registry'))
    result = subprocess.run(['bash','-eu','-c',PROBE_BUILD],capture_output=True,env=env)
    assert result.returncode == 0, result.stderr
    before = listing(p/'setD')
    result = subprocess.run(['bash',str(c.mkreg),str(p/'registry'),'pkgprobe',str(p/'setD')],
                            capture_output=True,env=env)
    (p/'d_mkreg.txt').write_bytes(result.stdout)
    assert result.returncode == 0 and (p/'d_mkreg.txt').read_bytes().strip() and not result.stderr
    assert b'skipped' not in result.stdout.lower()
    assert [row for row in listing(p/'setD') if row[0] not in ('state.md','checkpoint1.md')] == before
    result = subprocess.run(['bash','-eu','-c',PROBE_EVENTS],capture_output=True,env=env)
    assert result.returncode == 0, result.stderr
    outcomes = []
    for name, code in [('sg_clear',0),('sg_missing',2)]:
        with (p/'events'/f'{name}.json').open('rb') as inp:
            result = subprocess.run(['bash',str(c.guard)],stdin=inp,capture_output=True,env=env)
        assert result.returncode == code and not result.stdout, result
        assert b'synthetic brief' not in result.stderr and CANARY.encode() not in result.stderr
        if code:
            assert re.fullmatch(rb'screen-guard: refused \(R1 cert-missing\): [^\n]{1,120}\n',result.stderr)
        else: assert not result.stderr
        outcomes.append(f'{name} exit={result.returncode}')
    assert outcomes == ['sg_clear exit=0','sg_missing exit=2']
    assert sorted(x.name for x in (p/'registry').iterdir()) == ['pkgprobe.path']
    pointer = (p/'registry/pkgprobe.path').read_text()
    assert re.fullmatch(re.escape(str(p/'setD'))+r'/checkpoint([1-9][0-9]*)\.md\n',pointer)
    assert Path(pointer.strip()).is_file() and (p/'setD/state.md').is_file()
