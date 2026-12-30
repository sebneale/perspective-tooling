"""Measure adjudicated review rounds from a checkpoint set."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import subprocess
import track

from set_guard import ClaimError, set_guard
from validate_review import CLOSURE_ROW, HEADING, OVERALL

WINDOW, HALF_DENOMINATOR, MIN_FINDINGS = 2, 2, 2
ID = r'F[1-9]\d*\.[1-9]\d*'
STEM = r'(?:round|adjudication|item[1-9]\d*_xrev)'
LABEL = r'(?:[A-Za-z0-9._@+-]|%[0-9A-F]{2})+(?:/(?:[A-Za-z0-9._@+-]|%[0-9A-F]{2})+)*'
POINTER = r'[^\s]+:[1-9]\d*(?:-[1-9]\d*)?(?:,[1-9]\d*(?:-[1-9]\d*)?)*'
MATERIAL = {'BLOCKER', 'MAJOR'}


class Failure(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, 'ERROR invalid arguments\n')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inside(folder, path):
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path or folder not in path.parents:
        raise Failure('path outside set')
    return path


def read(folder, path):
    path = inside(folder, path)
    if not path.is_file():
        raise Failure(f'file missing: {path.name}')
    return path.read_bytes()


def replace(folder, path, data):
    path = inside(folder, path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        try:
            out.write(data)
            out.close()
            os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)


def part_order(p):
    return (0, int(p), p) if p.isdecimal() else (1, p)


def ids(values):
    return sorted(set(values), key=lambda i: tuple(map(int, i[1:].split('.'))))


def listing(values):
    return ','.join(values) or 'none'


def fit(template, **lists):
    fields = {k: listing(v) for k, v in lists.items()}
    for key in reversed(lists):
        if len(template.format(**fields).encode()) <= 160:
            break
        values = lists[key]
        if len(values) > 1:
            fields[key] = f'{values[0]}+{len(values)-1}'
    return template.format(**fields)


def inventory(data):
    status = {}
    for n, line in enumerate(data.splitlines(), 1):
        if not line:
            continue
        match = re.fullmatch(f'({LABEL})(?:\t(settled|unreviewed))?', line)
        if not match or match[1] in status:
            raise Failure(f'parts malformed: line {n}')
        status[match[1]] = match[2] or 'reviewed'
    if not status:
        raise Failure('parts missing')
    return status


def review_rows(data):
    delimiter = '--- verbatim second opinion below ---\n'
    if delimiter in data:
        data = data.split(delimiter, 1)[1]
    findings, rows = {}, {}
    current = None
    for line in data.splitlines():
        line = line.strip()
        if m := HEADING.match(line):
            current = f'F{m[1]}.{m[2]}'
            findings[current] = line
        elif current is None and (m := CLOSURE_ROW.match(line)):
            rows[m[1]] = m[2]
        elif current and not OVERALL.match(line):
            findings[current] += '\n' + line
    return findings, rows


def adjudicate(data, n, previous):
    findings, closures, splits = {}, {}, {}
    for number, line in enumerate(data.splitlines(), 1):
        fields = line.strip().removeprefix('- ').split(' — ', 4)
        i = fields[0]
        if len(fields) < 2 or not re.fullmatch(ID, i):
            continue
        kind = fields[1]
        bad = Failure(f'adjudication malformed: line {number}')
        if not fields[-1].strip():
            raise bad
        if kind == 'CLOSURE' and len(fields) == 5 and i not in closures:
            if fields[2] not in ('PRESENT-AND-SOUND', 'REGRESSED', 'NOT-LANDED') or fields[3] not in ('ACCEPTED', 'DISPUTED'):
                raise bad
            closures[i] = fields[2:4]
        elif kind == 'SPLIT' and len(fields) >= 4 and i in previous and i not in splits:
            m = re.fullmatch(r'origin=(?:stall-split|pre-existing)(?: ruling=(addendum[1-9]\d*))?', fields[2])
            if not m:
                raise bad
            splits[i] = m[1]
        elif i.startswith(f'F{n}.') and i not in findings:
            if kind == 'REJECTED' and len(fields) >= 3:
                findings[i] = None
                continue
            if kind not in ('SUSTAINED', 'SUSTAINED-AS-MODIFIED') or len(fields) < 4:
                raise bad
            tokens = re.findall(r'(\w+)=(EXPENSIVE\([^)]*\)|\S+)', fields[2])
            f = dict(tokens)
            if (len(f) != len(tokens) or ' '.join(f'{k}={v}' for k,v in tokens) != fields[2]
                    or not fields[2].startswith('severity=') or f['severity'] not in MATERIAL | {'MINOR'}
                    or not re.fullmatch(r'CHEAP|EXPENSIVE\([^)]+\)', f.get('cost',''))
                    or f.get('disposition') not in ('fix','ask','stop','backlog')
                    or set(f) - set('severity cost disposition locus introduced prior at recurs origin ruling'.split())
                    or ('recurs' in f and f['recurs'] not in previous)
                    or f.get('introduced','unknown') not in ('yes','no','unknown')
                    or f.get('origin','pre-existing') != 'pre-existing'
                    or not re.fullmatch(r'addendum[1-9]\d*', f.get('ruling','addendum1'))):
                raise bad
            findings[i] = f
        else:
            raise bad
    return findings, closures, splits


def ruling(folder, ledger, i, token, gate, stem, *, followup=False):
    target = i
    if stem.startswith('item'):
        if followup and re.fullmatch(ID, i):
            raise Failure(f'split needs addendum: {i}')
        if not followup:
            target = stem.split('_')[0] + '/' + i
    target_pattern = re.escape(target)
    if stem == 'adjudication' and re.fullmatch(ID, i):
        snapshot = i[1:].split('.')[0]
        target_pattern = rf'(?:S{snapshot}\.)?' + target_pattern
    target_pattern = r'(?<![\w./-])' + target_pattern + r'(?![\w/-]|\.[\w/-])'
    for line in ledger:
        m = re.fullmatch(r'(addendum[1-9]\d*) sha256 ([0-9a-f]{64})', line)
        if not m or token not in ('*', m[1]):
            continue
        path = folder / (m[1]+'.md')
        if path.is_file() and not path.is_symlink():
            data = read(folder, path)
            if digest(data) != m[2]:
                continue
            body = '\n'.join(line for line in data.decode().splitlines()
                             if not line.lstrip().startswith('>'))
            split_gate = r'(?<![\w-])' + re.escape(gate) + r'-SPLIT(?![\w-])'
            if re.search(split_gate, body) and re.search(target_pattern, body):
                return
    raise Failure(f'split needs addendum: {i}')


def load_round(folder, index, stem, n):
    path = folder / f'{stem}_roundstat{n}.json'
    rs = index.get((stem,n))
    if not rs or not path.is_file():
        raise Failure(f'round missing: {n}')
    data = read(folder,path)
    if digest(data)[:12] != rs:
        raise Failure(f'roundstat altered: {path.name}')
    return json.loads(data)


def check_rows(reviewer, prev, before, text, findings, rows, closures):
    def require(left,right,reason):
        for i in ids(set(left) - set(right)):
            raise Failure(f'{reason}: {i}')
    if reviewer:
        require(text,findings,'finding unadjudicated')
        require(findings,text,'finding line without finding')
        require(prev.get('prior_open',[]),rows,'closure row missing')
    require(rows,before,'closure row unknown')
    require(rows,closures,'closure row unadjudicated')
    require(closures,rows,'closure line without row')


def stat(a, ledger, index):
    folder, n, stem = a.folder, a.round, a.stem
    prev = load_round(folder,index,stem,n-1) if n > 1 else {}
    state = prev.get('state', {})
    before = set(state)
    previously_open = {i for i in before if state[i]['open']}
    d = dict(schema='roundstat/1', round=n, stem=stem, prev_rs=index.get((stem,n-1)),
             route='reviewer' if a.review is not None else 'no-reviewer', state=state)
    inputs = {}
    for name in ('parts','review','assessment','adjudication','closure'):
        path = getattr(a,name)
        if name == 'parts' and not inside(folder,path).is_file():
            raise Failure('parts missing')
        data = read(folder,path) if path is not None else None
        inputs[name] = data.decode() if path is not None else ''
        d[name] = dict(path=str(Path(path).relative_to(folder)),sha256=digest(data)) if path is not None else None
    status = inventory(inputs['parts'])
    parts = sorted(status,key=part_order)
    d.update(parts_sha256=d['parts']['sha256'], parts=parts, part_status=status)
    if a.assessment is not None:
        obj = d['assessment']
        for line in ledger:
            filed = re.fullmatch(r'FILED (.+) review_sha256=[0-9A-Fa-f]{64}', line)
            if filed:
                name = Path(filed[1]).name
                number = re.search(r'[0-9]+$', name.removesuffix('_second_opinion.md'))
                if not number:
                    raise Failure(f'filing without round: {name}')
                if int(number[0]) == n:
                    raise Failure(f'review exists for round {n}')
        if f"FROZEN {obj['path']} {obj['sha256']}" not in ledger:
            raise Failure('assessment not frozen')
    text, rows = review_rows(inputs['review'])
    findings, closures, splits = adjudicate(inputs['adjudication'], n, before)
    context = read(folder, folder / 'hub_context.md').decode() + '\n'
    bindings = re.split(r'^## Bindings\n', context, maxsplit=1, flags=re.M)[1].split('\n## ',1)[0]
    gate = re.search(r'^CYCLE_GATE_NAME=(.+)$', bindings,re.M)
    gate = gate[1] if gate else 'APPROVER-GATE'
    for line in ledger:
        m = re.fullmatch(r'FOLLOWUP (\S+) .*\bsev=(BLOCKER|MAJOR)(?: .*)?',line)
        if m:
            ruling(folder,ledger,m[1],'*',gate,stem,followup=True)
    check_rows(a.review is not None, prev, before, text, findings, rows, closures)
    prior = set(prev.get('material_open',[]))
    reopened, recur = set(), set()
    last_closed = {i for i in before if state[i].get('supervisor_closed') == n-1}

    def contradict(i):
        if i in last_closed:
            previously_open.add(i)
            chain = state[i]['chain']
            if prev['chains'][chain]['material']:
                prior.add(chain)
    for i,(verdict,decision) in closures.items():
        if verdict != rows[i]:
            raise Failure(f'closure line without row: {i}')
        if state[i]['disposition'] == 'backlog':
            continue
        if verdict == 'PRESENT-AND-SOUND' and decision == 'ACCEPTED':
            state[i]['open'] = state[i]['prior'] = False
            state[i].pop('supervisor_closed', None)
        else:
            reopened.add(i)
            if verdict != 'PRESENT-AND-SOUND':
                contradict(i)
            state[i]['open'] = state[i]['prior'] = True
            if verdict == 'REGRESSED' or verdict == 'NOT-LANDED' and state[i].get('not_landed'):
                recur.add(i)
            if verdict == 'NOT-LANDED':
                state[i]['not_landed'] = True
    for i in ids(findings):
        f = findings[i]
        if not f:
            continue
        material = f['severity'] in MATERIAL
        locus = f.get('locus')
        if material and not locus:
            raise Failure(f'locus missing: {i}')
        part = None
        if locus:
            part = max((p for p in parts if locus == p or locus.startswith(p+'/')), key=len, default=None)
            if not part or not re.fullmatch(LABEL,locus):
                raise Failure(f'locus not in parts: {i}')
            if status[part] == 'unreviewed':
                raise Failure(f'locus not reviewed: {i}')
        intro = f.get('introduced')
        if material and n >= WINDOW:
            if not intro:
                raise Failure(f'introduced missing: {i}')
            p = f.get('prior','')
            valid = (intro == 'unknown' and p == 'none' or intro in ('yes','no') and not p.startswith('absent:') and re.fullmatch(POINTER,p)
                     or intro == 'yes' and re.fullmatch(r'absent:\S+',p) and re.fullmatch(POINTER,f.get('at','')))
            if not valid:
                raise Failure(f'introduced evidence missing: {i}')
        chain = i
        if earlier := f.get('recurs'):
            chain = state[earlier]['chain']
            contradict(earlier)
            if 'supervisor_closed' in state[earlier]:
                state[earlier]['open'] = state[earlier]['prior'] = True
            if a.review is None or re.search(r'\b'+re.escape(earlier)+r'\b',text[i]):
                recur.add(earlier)
        opened = f['disposition'] != 'backlog'
        if not opened and material:
            ruling(folder,ledger,i,f.get('ruling'),gate,stem)
        state[i] = dict(f, chain=chain, open=opened, prior=opened, part=part)
        state[i].pop('at', None)
    for i,token in splits.items():
        if state[i]['severity'] in MATERIAL:
            ruling(folder,ledger,i,token,gate,stem)
        state[i].pop('supervisor_closed', None)
        state[i]['disposition'] = 'backlog'
        state[i]['open'] = state[i]['prior'] = False
    supervisor_closures(folder, stem, n, a.assessment, inputs['closure'], state, ledger)
    if a.assessment is not None:
        reopened.update(i for i in previously_open if state[i]['open'])
    summarize(d, prev, state, findings, parts, prior, reopened, recur)
    data = (json.dumps(d,sort_keys=True,indent=2)+'\n').encode()
    replace(folder,folder/f'{stem}_roundstat{n}.json',data)
    counters = ' '.join(f'{k}={d[k]}' for k in ('newB','newM','newm','reopened','t','bm'))
    print(fit(f'ROUNDSTAT {stem} round={n} {counters} recur={{recur}} persist={{persist}} rs={digest(data)[:12]}',recur=d['recur'],persist=d['persist']))


def supervisor_closures(folder, stem, n, assessment, data, state, ledger):
    prefix = f'delta-review {stem} {n} '
    latest = next((line[len(prefix):] for line in reversed(ledger) if line.startswith(prefix)), '')
    small = latest.startswith('supervisor DELTA size=small ') and 'special=no' in latest.split()
    for number,line in enumerate(data.splitlines(), 1):
        line = line.strip().removeprefix('- ')
        if not re.match(ID+' — ',line):
            continue
        m = re.fullmatch('('+ID+r') — SUPERVISOR-CLOSED — basis=(\S+) — (.+) ([0-9a-f]{64})',line)
        if not m:
            raise Failure(f'closure malformed: line {number}')
        i,basis,path,sha = m.groups()
        f = state.get(i,{})
        sev = f.get('severity')
        if assessment is not None:
            eligible = basis == 'no-reviewer'
        else:
            eligible = (basis=='plan-verify' and stem=='round' and sev!='BLOCKER'
                        or basis=='minor-verify' and stem.startswith('item') and sev=='MINOR'
                        or basis=='delta-small' and small and sev!='BLOCKER' and
                        (stem=='adjudication' or stem.startswith('item') and sev=='MAJOR' and f['cost']=='CHEAP'))
        if not f.get('open') or not eligible:
            raise Failure(f'closure not eligible: {i}')
        try:
            evidence = read(folder,folder/path)
        except Failure:
            evidence = None
        if evidence is None or digest(evidence)!=sha:
            raise Failure(f'closure evidence missing: {i}')
        f.update(open=False,supervisor_closed=n)
        if assessment is not None:
            f['prior'] = False


def summarize(d, prev, state, findings, parts, prior, reopened, recur):
    chains = {}
    rank = {'MINOR': 0, 'MAJOR': 1, 'BLOCKER': 2}
    for i in ids(state):
        f = state[i]
        c = chains.setdefault(f['chain'],dict(part=None,locus=None,material=False,open=False))
        if not c['part'] and f['part']:
            c.update(part=f['part'],locus=f['locus'])
        if rank[f['severity']] >= rank.get(c.get('severity'), -1):
            c['severity'] = f['severity']
        c['material'] = c['severity'] in MATERIAL
        c['open'] |= f['open']
    material = ids(i for i,c in chains.items() if c['open'] and c['material'])
    new = [state[i] for i in findings if findings[i]]
    newbm = [f for f in new if f['severity'] in MATERIAL]
    bypart = dict.fromkeys(parts, 0)
    bylocus = {}
    introduced = {p: dict.fromkeys(('yes', 'no', 'unknown'), 0) for p in parts}
    for f in newbm:
        p, locus = f['part'], f['locus']
        bypart[p] += 1
        bylocus[locus] = bylocus.get(locus, 0) + 1
        if f.get('introduced') in introduced[p]:
            introduced[p][f['introduced']] += 1
    d.update(new_bm_by_part=bypart, new_bm_by_locus=bylocus,
             open_bm_by_part={p:sum(chains[i]['part']==p for i in material) for p in parts},
             new_bm_introduced_by_part=introduced,
             material_open=material,prior_open=ids(i for i in state if state[i]['prior']),bm=len(material),
             recur=ids(recur),persist=ids(prior.intersection(material)),reopened=len(reopened),t=len(new)+len(reopened),chains=chains)
    for key,sev in zip(('newB','newM','newm'),('BLOCKER','MAJOR','MINOR')):
        d[key] = sum(f['severity']==sev for f in new)
    def concentrated(counts,p):
        return counts.get(p,0)>=MIN_FINDINGS and counts[p]*HALF_DENOMINATOR>=sum(counts.values())
    d['churn_loci'] = [p for p in parts if concentrated(bypart,p) and concentrated(prev.get('new_bm_by_part',{}),p)]


def table(rounds):
    d = rounds[-1]
    labels = sorted(set.union(*(set(r['parts']) for r in rounds)),key=part_order)
    lines = ['| Part | Status | Open B+M | '+' | '.join(str(r['round']) for r in rounds)+' |',
             '|'+'---|'*(3+len(rounds))]
    unstable = set(d['churn_loci']) | {d['chains'][i]['part'] for i in d['persist']}
    converged = []
    for p in labels:
        subs = sorted({f['locus'] for f in d['state'].values() if f['part']==p and f['locus']!=p})
        for label in [p,*subs]:
            opened = [i for i in d['material_open'] if d['chains'][i]['part'] == p
                      and (label == p or d['chains'][i]['locus'] == label)]
            details = ', '.join(f"{i} {d['chains'][i]['severity']}" for i in opened)
            cells = [label if label == p else '↳ '+label, d['part_status'].get(p, '-'),
                     f'{len(opened)} ({details})' if opened else '0']
            for r in rounds:
                if r['part_status'].get(p,'unreviewed')=='unreviewed':
                    cells.append('-')
                    continue
                fresh = [f for i,f in r['state'].items() if i.startswith(f"F{r['round']}.") and f['part']==p and f['severity'] in MATERIAL and (label==p or f['locus']==label)]
                counts = '/'.join(str(sum(f.get('introduced')==v for f in fresh)) for v in ('yes','no','unknown'))
                cells.append(f'{len(fresh)} ({counts})')
            lines.append('| '+' | '.join(cells)+' |')
        if (len(rounds)>=WINDOW and p not in unstable and not d['open_bm_by_part'].get(p)
                and all(r['part_status'].get(p) in ('settled','reviewed') and not r['new_bm_by_part'][p] for r in rounds[-WINDOW:])):
            converged.append(p)
    for name,values in [('converged',converged),('unstable',[p for p in d['parts'] if p in unstable]),
                        ('unreviewed',[p for p in d['parts'] if d['part_status'][p]=='unreviewed'])]:
        lines.append(f'{name}: {listing(values)}')
    return ('\n'.join(lines)+'\n').encode()


def stall(a,ledger,index,stem):
    if not stem:
        raise Failure('round missing: 1')
    n = max(k for s,k in index if s==stem)
    rounds = []
    for k in range(1,n+1):
        r = load_round(a.folder,index,stem,k)
        if r['prev_rs'] != index.get((stem,k-1)):
            raise Failure(f'roundstat stale: {k}')
        rounds.append(r)
    reasons = []
    if n>=WINDOW and r['t']>=rounds[-2]['t']:
        reasons.append('not-falling')
    if n>=WINDOW and r['recur']:
        reasons.append('recurring')
    def flag(event,due):
        if any(l.startswith(event+' ') for l in ledger):
            return 'spent'
        return 'due' if due else 'none'
    suffix = f" pass={flag('STALL-PASS',reasons)} stop={flag('STALL-STOP',r['persist'])}"
    answer = 'STALL no'+suffix
    if reasons:
        answer = fit('STALL yes why='+listing(reasons)+' ids={ids}'+suffix,ids=list(dict.fromkeys(r['recur']+r['persist'])))
    labels = r['churn_loci']
    suffix = ' stop='+flag('STALL-CHURN',labels)
    churn = 'CHURN no'+suffix
    if labels:
        end = f' rounds={n-1},{n}'+suffix
        churn = 'CHURN yes loci='+listing(labels)+end
        if len(churn.encode())>160:
            churn = f'CHURN yes loci=@{len(labels)} rs={index[stem,n]}'+end
    if a.table is not None:
        path = inside(a.folder, a.table)
        header = b'| Part | Status | Open'
        if path.relative_to(a.folder).parts[0] in ('.owner', '.stage') or path == a.folder/'state.md':
            raise Failure(f'table exists: {path.name}')
        if path.exists():
            if not path.is_file():
                raise Failure(f'table exists: {path.name}')
            with path.open('rb') as existing:
                if existing.read(len(header)) != header:
                    raise Failure(f'table exists: {path.name}')
        replace(a.folder,path,table(rounds))
    print(answer)
    print(churn)


def main():
    parser = Parser(add_help=False,allow_abbrev=False)
    parser.add_argument('command',choices=['stat','stall'])
    parser.add_argument('folder',type=Path)
    if sys.argv[1:2]==['stat']:
        for name in ('stem','adjudication','parts'):
            parser.add_argument('--'+name,required=True)
        parser.add_argument('--round',type=int,required=True)
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument('--review')
        group.add_argument('--assessment')
        parser.add_argument('--closure')
    else:
        parser.add_argument('--table')
    a = parser.parse_args()
    if "" in vars(a).values():
        parser.error("empty option")
    if a.command=='stat' and (not re.fullmatch(STEM,a.stem) or a.round<1 or a.assessment is not None and a.stem!='adjudication'):
        parser.error('stem or round')
    with set_guard(a.folder):
        ledger = read(a.folder,a.folder/'state.md').decode().splitlines() if (a.folder/'state.md').exists() else []
        if '## RESUME' in ledger or '## LEDGER' in ledger:
            ledger = ledger[ledger.index('## LEDGER') + 1:] if '## LEDGER' in ledger else []
        index = {}
        last = None
        for line in ledger:
            m = re.fullmatch(fr'ROUNDSTAT ({STEM}) round=(\d+) .* rs=([0-9a-f]{{12}})',line)
            if m:
                last = m[1]
                index[last,int(m[2])] = m[3]
        if a.command=='stat':
            stat(a,ledger,index)
        else:
            stall(a,ledger,index,last)


DIFF = ('--no-ext-diff', '--no-textconv', '--no-renames', '--ignore-submodules=none',
        '--diff-algorithm=myers', '--text')


def object_id(root, value, kinds):
    track.require(re.fullmatch('[0-9a-fA-F]{4,64}', value), 'object id')
    # Resolve the hex prefix as an object, independent of refs with hex names.
    ids = track.git(root, 'rev-parse', '--disambiguate=' + value.lower()).decode().splitlines()
    track.require(len(ids) == 1 and track.git(root, 'cat-file', '-t', ids[0]).decode().strip() in kinds,
                  'object type')
    return ids[0]


def changes(root, *revisions):
    empty_tree = track.git(root, 'hash-object', '-t', 'tree', '/dev/null').decode().strip()
    def fields(option):
        return track.git(root, '--attr-source=' + empty_tree, 'diff', *DIFF, '--no-abbrev', '-z', option, *revisions, '--').split(b'\0')[:-1]
    raw = fields('--raw')
    modes = dict(zip(raw[1::2], raw[::2], strict=True))
    for entry in fields('--numstat'):
        added, deleted, name = entry.split(b'\t', 2)
        old, new, old_id, new_id, status = modes[name][1:].split()
        for mode, oid in ((old, old_id), (new, new_id)):
            if mode not in (b'000000', b'160000'):
                if b'\0' in track.git(root, 'cat-file', 'blob', oid)[:8000]:
                    added = deleted = b'-'
                    break
        mode_change = b'160000' in (old, new) or (old != new and status not in (b'A', b'D'))
        yield name.decode(), status.decode(), added.decode(), deleted.decode(), mode_change


def markdown(lines):
    fence = ''
    for line in lines:
        marker = re.match(r'^ {0,3}(`{3,}|~{3,})(.*)$', line)
        hidden = bool(fence)
        if marker:
            run, tail = marker.groups()
            if fence and run.startswith(fence) and not tail.strip():
                fence = ''
            elif not fence and (run[0] == '~' or '`' not in tail):
                fence = run
                hidden = True
        yield line, hidden


def contexts(path, gate):
    headings = {}
    block = False
    authority = re.compile('authority gates|decisions|branch and delivery', re.I)
    result = []
    lines = path.read_bytes().decode().split('\n')
    if lines[-1] == '':
        lines.pop()  # A final newline terminates the last line.
    for line, hidden in markdown(lines):
        heading = re.match(r'^ {0,3}(#{1,6})(?:[ \t]+(.*)|$)', line)
        label = re.match(r'^\s*(?:(?:[-*+]|\d{1,9}[.)])\s+)?\*\*(.+?)\*\*', line)
        if not hidden and heading:
            level = len(heading[1])
            headings = {k:v for k,v in headings.items() if k < level}
            headings[level] = (heading[2] or '').strip().rstrip('#').strip()
            block = False
        elif not hidden and label:
            tail = line[label.end():]
            if authority.search(label[1]) and re.match(r'(?:[\s:.]|$)', tail):
                block = True
            elif tail.strip() in ('', ':', '.'):
                block = False
        section = tuple(headings.items()) if 2 in headings or 3 in headings else ()
        result.append((tuple((k,v) for k,v in section if k <= 3),
                       block or any(authority.search(h) for h in headings.values()) or gate in line,
                       line))
    return result


def plan_delta(a, bindings):
    track.require(a.repo is None and a.triggers is None, 'code options')
    paths = [Path(a.start), Path(a.end)]
    track.require(all(p == p.resolve() and a.folder in p.parents and p.is_file()
                      for p in paths), 'snapshot')
    diff = subprocess.run(['git', 'diff', '--no-index', *DIFF, '--no-color',
                           '-U0', '--inter-hunk-context=0', '--', *paths], capture_output=True)
    track.require(diff.returncode in (0, 1), 'diff')
    sides = [contexts(p, bindings.get('CYCLE_GATE_NAME') or 'APPROVER-GATE') for p in paths]
    touched = set()
    lines = 0
    old_text, new_text = ([line for _, sensitive, line in side if sensitive] for side in sides)
    special = old_text != new_text
    for match in re.finditer(rb'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@', diff.stdout, re.M):
        for side, start, count in zip(sides, match.groups()[::2], match.groups()[1::2]):
            first = int(start) - 1
            n = int(count or 1)
            lines += n
            for section, sensitive, _ in side[first:first+n]:
                if section:
                    touched.add(section)
                special |= sensitive
    return int(lines > 0), lines, len(touched), {'lines': lines > 60, 'sections': len(touched) > 3,
                                                  'authority': special}


def delta(a):
    bindings, minimum, _, patterns = track.frozen(a.folder)
    if a.kind == 'plan':
        files, lines, sections, reasons = plan_delta(a, bindings)
    else:
        root = track.repo_root(a.folder, a.repo or 'hub')
        revisions = [object_id(root, p, ('commit','tree')) for p in (a.start, a.end)]
        rows = list(changes(root, *revisions))
        files, sections = len(rows), '-'
        lines = sum(int(n) for row in rows for n in row[2:4] if n != '-')
        triggers = track.checklist(a.triggers) if a.triggers else {}
        reasons = {
            'lines': lines > 30, 'files': files > 3,
            'status': any(r[1] in ('A','D') for r in rows),
            'mode': any(r[4] for r in rows),
            'binary': any(r[2] == '-' for r in rows),
            'full-path': minimum == 'invalid-row' or (
                minimum == 'no-row' and any(k.startswith('CYCLE_TRACK_') for k in bindings)) or any(track.builtin(p, root, bindings)
                or any(g.fullmatch(p) for g in patterns.get('full', ())) for p,*_ in rows),
            'trigger': any(triggers.get(k) == 'yes' for k in (*track.SPECIALISTS,'external','release')),
            'no-triggers': not triggers}
    why = [key for key,value in reasons.items() if value]
    special = any(key in why for key in ('full-path','trigger','no-triggers','authority'))
    print(f'DELTA size={"large" if why else "small"} files={files} lines={lines} sections={sections} '
          f'special={"yes" if special else "no"} why={",".join(why) or "none"}')


def exact_runs(content, head):
    """The commands of one passed exact_capture.sh record at this head."""
    revision = re.search(r'^expected_head=([0-9a-f]{40})$', content, re.M)
    lines = content.rstrip('\n').split('\n')
    if not (revision and revision[1].startswith(head)
            and lines[-1].startswith(f'CAPTURE OK head={revision[1][:12]} ')):
        return
    runs = re.split(r'^\$ (.*)$', content, flags=re.M)
    count = re.search(r' commands=(\d+) ', lines[-1])
    if not count or len(runs) // 2 != int(count[1]):
        return  # An output line that looks like a command makes the rows unsafe.
    for cmd, body in zip(runs[1::2], runs[2::2]):
        exits = re.findall(r'^exit=(\d+)$', body, re.M)
        yield cmd, revision[1], exits[-1] if exits else '-'


def captures(folder, head):
    for path in sorted(folder.rglob('*')):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open('rb') as stream:
            first = stream.readline(32)
            exact = first == b'# exact_capture.sh v1\n'
            if not exact and not first.startswith((b'cmd: ', b'command: ')):
                continue
            stream.seek(0)
            data = stream.read()
        content = data.decode(errors='replace').replace('\r\n', '\n')
        if exact:
            for run in exact_runs(content, head):
                yield str(path.relative_to(folder)), digest(data), *run
            continue
        runs = re.split(r'^(?:cmd|command): (.*)$', content, flags=re.M)
        for cmd, body in zip(runs[1::2], runs[2::2]):
            revision = re.search(r'^HEAD: (.*)$', body, re.M)
            exits = re.findall(r'^exit(?:: |=)(-?\d+)(?=\s|$)', body, re.M)
            if revision and revision[1].startswith(head):
                yield str(path.relative_to(folder)), digest(data), cmd, revision[1], exits[-1] if exits else '-'


def cite_rows(root, head, path):
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        m = re.fullmatch(r'(.+?):([1-9]\d*) (.+)', line)
        track.require(m, 'cite')
        name, number, needle = m.groups()
        entry = track.git(root, 'ls-tree', '--full-tree', '-z', head, '--', name)
        meta, _, found = entry.partition(b'\t')
        matches = []
        if found == name.encode() + b'\0' and meta.split()[1] == b'blob':
            blob = track.git(root, 'cat-file', 'blob', head + ':' + name)
            encoded = needle.encode()
            matches = [i for i,s in enumerate(blob.split(b'\n'),1) if encoded in s]
        yield name, needle, min(matches, key=lambda i: abs(i-int(number)), default='missing')


def table_text(title, headers, rows):
    def row(cells):
        return '| ' + ' | '.join(str(v).replace('\\','\\\\').replace('|',r'\|').replace('\n',r'\n')
                                 for v in cells) + ' |'
    return '\n'.join(['## '+title, '', row(headers), row(['---']*len(headers)), *map(row, rows)])


def facts(a):
    out = Path(a.out)
    track.require(out.parent == a.folder and re.fullmatch(r'[\w.-]+_facts\.md',out.name), 'output')
    if os.path.lexists(out):
        raise Failure('exists: '+out.name)
    root = track.repo_root(a.folder, a.repo or 'hub')
    base, head = [object_id(root, val, ('commit',)) for val in (a.base,a.head)]
    rows = [(status, added, deleted, name) for name,status,added,deleted,_ in changes(root, base+'...'+head)]
    totals = (len(rows), *(sum(int(r[col]) for r in rows if r[col]!='-') for col in (1,2)))
    runs = list(captures(a.folder, head))
    cites = list(cite_rows(root, head, a.cites)) if a.cites else []
    content = '\n\n'.join([f'# Facts\n\nbase: {base}\nhead: {head}',
        table_text('Totals', ('files','added','deleted'), [totals]),
        table_text('Files', ('status','added','deleted','path'), rows),
        table_text('Captures', ('path','sha256','command','HEAD','exit'), runs),
        table_text('Cites', ('path','needle','line'), cites)]) + '\n'
    data = content.encode()
    with tempfile.NamedTemporaryFile(dir=a.folder) as stage:
        stage.write(data)
        stage.flush()
        try:
            os.link(stage.name, out)
        except FileExistsError:
            raise Failure('exists: '+out.name) from None
    files, added, deleted = totals
    found = sum(r[-1]!='missing' for r in cites)
    print(f'FACTS files={files} lines=+{added}/-{deleted} captures={len(runs)} '
          f'cites={found}/{len(cites)} sha={digest(data)[:12]}')


def verify(assessment, path):
    data = path.read_bytes()
    sections = {}
    rows = []
    for line in data.decode().splitlines():
        if line.startswith('## '):
            rows = sections[line[3:]] = []
        elif line.startswith('| '):
            cells = re.findall(r' ((?:\\.|[^|\\])*?) \|',line[1:])
            rows.append([re.sub(r'\\([|\\])',r'\1',c) for c in cells])
    total, = sections['Totals'][2:]
    count, added, deleted = total
    runs = {tuple(r[:2]) for r in sections['Captures'][2:]}
    lines = [(i,line) for i,(line,hidden) in enumerate(markdown(assessment.read_text().splitlines()),1) if not hidden]
    expected_sha = digest(data)

    def cited(line):
        m = re.fullmatch(r'facts: (.+) ([0-9a-f]{64})',line)
        return m and m[2]==expected_sha and any(p.resolve()==path.resolve() for p in
                                                (Path(m[1]),assessment.parent/m[1]))
    if not any(cited(line) for _,line in lines):
        raise Failure('facts not cited')
    figures = claims = 0
    for i,line in lines:
        if cited(line):
            continue
        citations = re.findall(r'\[capture: ([^\]]*)\]',line)
        if line.count('[capture:') != len(citations) or any(tuple(c.rsplit(' ',1)) not in runs for c in citations):
            raise Failure(f'capture: line {i}')
        for plus,minus in re.findall(r'\+(\d+)/[-−](\d+)\b',line):
            figures += 1
            if (plus,minus) != (added,deleted) and not any(
                (plus,minus)==(a,d) and any(re.search(r'(?<![\w./-])'+re.escape(n)+r'(?![\w/-]|\.[\w])',line)
                    for n in (name,Path(name).name)) for _,a,d,name in sections['Files'][2:]):
                raise Failure(f'figure: line {i}')
        for number in re.findall(r'\b(\d+) files?\b',line):
            figures += 1
            if number != count and not citations:
                raise Failure(f'files: line {i}')
        if re.search(r'\b(ran|passed|passes)\b',line,re.I):
            claims += 1
            if not citations:
                raise Failure(f'claim: line {i}')
    print(f'FACTS verify ok figures={figures} claims={claims}')


def evidence_command():
    p = Parser(add_help=False,allow_abbrev=False)
    if sys.argv[1:3] == ['facts','--verify']:
        p.add_argument('assessment',type=Path)
        p.add_argument('facts',type=Path)
        a = p.parse_args(sys.argv[3:])
        verify(a.assessment, a.facts)
        return
    p.add_argument('folder', type=Path)
    p.add_argument('--repo')
    if sys.argv[1]=='delta':
        p.add_argument('--kind',choices=('code','plan'),required=True)
        p.add_argument('--from',dest='start',required=True)
        p.add_argument('--to',dest='end',required=True)
        p.add_argument('--triggers',type=Path)
        delta(p.parse_args(sys.argv[2:]))
    else:
        for key in ('base','head','out'):
            p.add_argument('--'+key,required=True)
        p.add_argument('--cites',type=Path)
        a = p.parse_args(sys.argv[2:])
        with set_guard(a.folder):
            facts(a)


if __name__=='__main__':
    try:
        if sys.argv[1:2] in (['delta'],['facts']):
            evidence_command()
        else:
            main()
    except (Failure,ClaimError) as exc:
        print('FAIL',str(exc).removeprefix('FAIL '))
        sys.exit(1)
    except (OSError,UnicodeError,ValueError,KeyError):
        if sys.argv[1:2] in (['delta'],['facts']):
            print('ERROR input', file=sys.stderr)
            sys.exit(2)
        print('FAIL input')
        sys.exit(1)
