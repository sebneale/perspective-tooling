"""Review provenance scenarios. All sets and producer outputs live under the corpus temp root."""
import ctypes
from hashlib import sha256
from itertools import count
import os
import subprocess
import select

from tier_route import within_row
from summary_cases import (APPROVALS, ASTRA, EXCLUDE, OTHER, POLICY, RESTRICT, RO, RW, SOL, SONNET,
                           append, contents, launch, receipt, record, sample, selection)

FABLE = 'claude-fable-5-2'
OPUS = 'claude-opus-5-6'
AGENTS = {'design': ('plan-drafter', 'plan-drafter', FABLE),
          'worker': ('plan-worker', 'plan-excluded', SONNET),
          'fallback': ('plan-worker', 'plan-worker', SONNET),
          'docs': ('implementation-worker', 'docs-excluded', SONNET),
          'impl': ('implementation-worker', 'impl-worker', SONNET),
          'fable': ('implementation-reviewer', 'review-fable', FABLE),
          'opus': ('implementation-reviewer-opus', 'review-opus', OPUS),
          'sonnet': ('implementation-reviewer-sonnet', 'review-sonnet', SONNET)}
CODEX = {'sol': ('plan-helper', SOL, RO, 'high'), 'astra': ('impl-primary', ASTRA, RW, 'medium'),
         'plan': ('plan-review', ASTRA, RO, 'high'), 'pr': ('pr-review', SOL, RO, 'high')}
SERIAL = count(1)
ROOTS = count(1)
SHA = 'c' * 40


def short_root(temp):
    """A folder with a short name: the ledger holds the full path of a set under it."""
    return temp / f'r{next(ROOTS)}'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def edit(folder, old, new):
    state = folder / 'state.md'
    s = state.read_text()
    assert old in s, old
    state.write_text(s.replace(old, new))


def producer(folder, attempt, kind, *, families=(), result='agree', compare=False):
    if kind in AGENTS:
        role, row, model = AGENTS[kind]
        sandbox = RW if kind in ('impl', 'docs') else RO
        pin = selection('claude', model, 'high', 'harness')
    else:
        row, model, sandbox, effort = CODEX[kind]
        pin = selection(model=model, effort=effort)
        role = 'codex'
    if compare:
        row = 'plan-review-d'
    if result == 'nofamily':
        append(folder, f'ROUTE {attempt} {row}/nofamily exit=- ms=0 would=- sha=-')
    elif result != 'missing':
        obj = receipt(row, next(SERIAL), pin=pin, sandbox=sandbox)
        obj['author_families'] = list(families)
        if kind == 'docs':
            obj.update(harness_only=True, exclude_runner='codex', skips=[EXCLUDE])
        if result != 'agree':
            choice = {'none': None, 'X3': selection('claude', FABLE, 'high', 'harness'),
                      'X4': selection(model=SOL, effort='high'),
                      'X5': selection('claude', SONNET, 'high')}[result]
            obj['shadow'].update(agrees=False, would_select=choice,
                                 differs=['model'] if result == 'X3' else ['runner', 'model'])
        record(folder, attempt, obj, result if result in ('agree', 'none') else 'differ')
    if not compare:
        if role == 'codex':
            launch(folder, attempt, model, sandbox, pin['effort'])
        else:
            append(folder, f'AGENT {attempt} {role} tokens=? ms=?')
    return folder, attempt + '/' + role, 'openai' if role == 'codex' else 'anthropic'


def checkpoint(here, folder, line):
    result = subprocess.run([here / '../../cycle-checkpoint/reference/checkpoint.sh', 'ledger',
                             folder, line], capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr


def authors(folder, attempt, row, entries, *, here=None, hashes=None):
    prefix = f'route-authors {attempt} {row} '
    if not entries:
        append(folder, prefix + 'none')
        return
    path = folder / f'{attempt}_authors_{row}.txt'
    lines = []
    for source, identity, family in entries:
        h = '-' if str(source) == str(folder) else (hashes or {}).get(str(source))
        if h is None:
            h = digest(source / 'state.md')
        lines.append(f'{source} {h} {identity} {family}')
    path.write_text('\n'.join(lines) + '\n')
    line = prefix + 'sha=' + digest(path)
    if here:
        checkpoint(here, folder, line)
    else:
        append(folder, line)
    return path


def review(folder, attempt, kind, entries, *, result='agree', families=None, **kwargs):
    row = AGENTS[kind][1] if kind in AGENTS else CODEX[kind][0]
    path = authors(folder, attempt, row, entries, **kwargs)
    producer(folder, attempt, kind, families=sorted({e[2] for e in entries}) if families is None else families,
             result=result)
    return path


def run(here, temp, done):
    def check(name, folders, groups, totals, notes=(), *, env=None, policy=POLICY):
        before = [contents(folder) for folder in folders]
        child_env = {'CYCLE_PYTHON': os.environ['CYCLE_PYTHON']}
        if env is not None:
            child_env.update(env)
        proc = subprocess.run([here / 'tier_route.sh', 'summary', *folders], capture_output=True,
                              text=True, timeout=10, env=child_env)
        assert before == [contents(folder) for folder in folders], name
        lines = proc.stdout.splitlines()
        assert proc.returncode == 0 and lines, (name, proc)
        assert APPROVALS[:12] not in proc.stdout
        final = 'ROUTE-SUMMARY groups=%d complete=%d hold=%d ruling=%d short=%d unattributed=0'
        assert lines[-1] == final % (len(groups), *totals), (name, lines)
        for row, outcome in groups.items():
            assert any(line.startswith(f'- {row} {policy} {outcome} receipts=')
                       for line in lines), (name, lines)
        for note in notes:
            assert note in proc.stdout, (name, note, lines)
        for folder in folders:
            assert all(len(line) <= 160 for line in (folder / 'state.md').read_bytes().splitlines()), name
        done(name)

    plan_cases(temp, check)
    item_cases(here, temp, check)
    pr_cases(here, temp, check)


def staged(folder, draft, entry, applied_id=None):
    attempt, role = entry[1].split('/')
    suffix = 'design' if role == 'plan-drafter' else 'document'
    path = folder / f'{attempt}_{suffix}.md'
    path.write_text(draft + ' ' + role)
    append(folder, f'applied {applied_id or draft} launch={entry[1]} sha={digest(path)}')


def plan_call(folder, number, entries, designs, *, d_result='agree', families=None, entries_override=None):
    attempt = f'round{number}a1'
    if designs is not None:
        authors(folder, attempt, 'plan-review-d', designs)
        producer(folder, attempt, 'plan', compare=True, families=['anthropic'], result=d_result)
    families = sorted({e[2] for e in entries}) if families is None else families
    return review(folder, attempt, 'plan', entries if entries_override is None else entries_override,
                  families=families, result='none' if len(families) == 2 else 'agree')


def plan_cases(temp, check):
    for name in ('S-PRD-MISSING', 'S-PRD-SHADOWONLY', 'S-PROV-NODESIGN'):
        no_design = name.endswith('NODESIGN')
        folders = [sample(temp / name, str(i)) for i in range(2)]
        for i, folder in enumerate(folders):
            designs = [] if no_design else [producer(folder, 'draft1a1', 'design')]
            if no_design:
                append(folder, 'helper=off')
            entries = designs + [producer(folder, 'draft1a1', 'worker' if no_design else 'sol')]
            for entry in entries:
                staged(folder, 'draft1a1', entry)
            for n in range(1, 2 if i else 3):
                plan_call(folder, n, entries, None if no_design else designs,
                          d_result='missing' if i and name.endswith('MISSING') else 'agree')
        if no_design:
            check(name, folders, {'plan-review': 'complete', 'plan-excluded': 'short'}, (1, 0, 0, 1),
                  ['round1a1/codex no design-only comparison', 'round2a1/codex no design-only comparison'])
        else:
            missing = name.endswith('MISSING')
            check(name, folders, {'plan-review': 'ruling', 'plan-review-d': 'hold' if missing else 'complete',
                                  'plan-drafter': 'short', 'plan-helper': 'short'},
                  (int(not missing), int(missing), 1, 2), ['shadow-only comparison that supports no Accept',
                  f'plan-drafter {POLICY} short receipts=2 sets=2', f'plan-helper {POLICY} short receipts=2 sets=2'])

    name = 'S-PROV-INVALID-APPLIED'
    f = sample(temp, name)
    entry = producer(f, 'draft1a1', 'sol')
    staged(f, 'draft1a1', entry)
    append(f, 'applied draft2a1')
    plan_call(f, 1, [entry], None)
    check(name, [f], {'plan-helper': 'short', 'plan-review': 'hold'}, (0, 1, 0, 1),
          ['round1a1/codex: invalid applied line\n'])

    for case, variants in [('INHERIT', ('', '-NARROW', '-APPLIED-SHA')),
                           ('NEWFAMILY', ('', '-NARROW', '-REPEATED')),
                           ('REUSE', ('', '-EXTRA', '-UNAPPLIED', '-UNAPPLIED-CLAIM'))]:
        for variant in variants:
            name = 'S-PROV-' + case + variant
            folder = sample(temp, name)
            design = producer(folder, 'draft1a1', 'design')
            groups = {'plan-review': 'short', 'plan-review-d': 'short', 'plan-drafter': 'short', 'plan-helper': 'short'}
            notes = []
            if case == 'REUSE':
                sol = producer(folder, 'draft1a1', 'sol')
                append(folder, 'Codex unavailable')
                worker = producer(folder, 'draft1a2', 'fallback')
                groups['plan-worker'] = 'short'
                applied_design = not variant.startswith('-UNAPPLIED')
                if applied_design:
                    staged(folder, 'draft1a1', design, 'draft1a2')
                staged(folder, 'draft1a2', worker)
                entries = [design, worker] if applied_design else [worker]
                plan_call(folder, 1, entries, [design] if variant != '-UNAPPLIED' else [],
                          entries_override=entries + [sol] if variant == '-EXTRA' else entries,
                          d_result='nofamily' if variant == '-UNAPPLIED' else 'agree')
            else:
                if case == 'NEWFAMILY':
                    append(folder, 'Codex unavailable')
                    groups['plan-worker'] = 'short'
                asm = producer(folder, 'draft1a1', 'fallback' if case == 'NEWFAMILY' else 'sol')
                for e in (design, asm):
                    staged(folder, 'draft1a1', e)
                plan_call(folder, 1, [design, asm], [design])
                revision = producer(folder, 'draft2a1', 'sol' if case == 'NEWFAMILY' else 'design')
                staged(folder, 'draft2a1', revision)
                if variant == '-APPLIED-SHA':
                    (folder / 'draft2a1_design.md').write_text('altered')
                plan_call(folder, 2, [design, asm, revision],
                          [design, revision] if case == 'INHERIT' else [design],
                          families=['anthropic'] if variant in ('-NARROW', '-REPEATED') else None,
                          entries_override=[design, asm] if variant == '-REPEATED' else None)
            if variant:
                if not variant.startswith('-UNAPPLIED'):
                    groups['plan-review'] = 'hold'
                if variant.startswith('-UNAPPLIED') or variant == '-APPLIED-SHA':
                    groups['plan-review-d'] = 'hold'
                notes = [{'-EXTRA': 'expected launch set', '-NARROW': 'receipt author_families',
                          '-REPEATED': 'expected launch set', '-APPLIED-SHA': 'applied staged sha',
                          '-UNAPPLIED': 'nofamily', '-UNAPPLIED-CLAIM': 'expected launch set mismatch'}[variant]]
            holds = list(groups.values()).count('hold')
            check(name, [folder], groups, (0, holds, 0, len(groups)-holds), notes)


def patch_hash(attempt):
    return sha256(attempt.encode()).hexdigest()


def commit_id(item):
    return sha256(('commit ' + item).encode()).hexdigest()[:40]


def frozen(folder, attempt, item=None):
    append(folder, f'{attempt} changeset sha256 {patch_hash(attempt)}')
    if item:
        commit(folder, attempt, item)


def commit(folder, attempt, item):
    append(folder, f'route-patch {attempt} sha={patch_hash(attempt)}', f'{item} commit {commit_id(item)}')


def phase(folder, n, items, entries, **kwargs):
    (folder / f'phase{n}_assessment.md').write_text('\n'.join(f'- {item}_assessment.md' for item in items))
    return review(folder, f'phase{n}_xrev1a1', 'fable', entries, **kwargs)


def item_cases(here, temp, check):
    for name in ('S-MIXED-PHASE', 'S-PROV-INCOMPLETE', 'X3', 'X4'):
        folders = []
        incomplete = name.endswith('INCOMPLETE')
        mixed = name not in ('X3', 'X4')
        for i in range(1 if incomplete else 2):
            f = sample(temp / name, str(i), cycle='implementation-cycle')
            folders.append(f)
            append(f, 'helper=off')
            for n in range(1, 2 if i or incomplete else 3):
                item = f'item{2*n}'
                e = producer(f, item + 'a1', 'docs' if name == 'X4' else 'astra')
                frozen(f, item + 'a1', item)
                if mixed:
                    second = f'item{2*n+1}'
                    doc = producer(f, second + 'a1', 'docs')
                    frozen(f, second + 'a1', second)
                    phase(f, n, [item, second+'a1'], [e] if incomplete else [e, doc],
                          result='agree' if incomplete else 'none')
                else:
                    review(f, item + '_xrev1a1', 'opus' if name == 'X3' else 'sonnet', [e], result=name)
        groups = {}
        if name != 'X4':
            groups['impl-primary'] = 'short' if incomplete else 'complete'
        if name != 'X3':
            groups['docs-excluded'] = 'short' if incomplete else 'complete'
        groups[{'X3': 'review-opus', 'X4': 'review-sonnet'}.get(name, 'review-fable')] = 'hold' if incomplete else 'ruling'
        check(name, folders, groups, (0, 1, 0, 2) if incomplete else (len(groups)-1, 0, 1, 0),
              ['expected launch set mismatch'] if incomplete else [name + ': ' if not mixed else 'none: '])

    for base, variants in [('VOID', ('', '-ITEM', '-PHASE')), ('RESTORED', ('', '-EXTRA'))]:
        for v in variants:
            name = 'S-PROV-' + base + v
            f = sample(temp, name, cycle='implementation-cycle')
            groups = {'review-opus': 'short', 'review-fable': 'short', 'impl-primary': 'short'}
            if base == 'VOID':
                append(f, 'Sol unavailable')
                extra = producer(f, 'item1a1', 'impl')
                append(f, 'route-void item1a1')
                current = producer(f, 'item1a2', 'astra')
                groups['impl-worker'] = 'short'
            else:
                current = producer(f, 'item1a1', 'astra')
            attempt = current[1].split('/')[0]
            frozen(f, attempt)
            review(f, 'item1_xrev1a1', 'opus', [current, extra] if v == '-ITEM' else [current])
            if base == 'RESTORED':
                for a in ('item1a2', 'item1a3'):
                    extra = producer(f, a, 'astra')
                    frozen(f, a)
            commit(f, attempt, 'item1')
            phase(f, 1, ['item1'], [current, extra] if v in ('-EXTRA', '-PHASE') else [current])
            if v:
                groups['review-opus' if v == '-ITEM' else 'review-fable'] = 'hold'
            check(name, [f], groups, (0, int(bool(v)), 0, len(groups)-int(bool(v))),
                  ['expected launch set mismatch'] if v else [])

    name = 'S-PROV-EXITONLY'
    f = sample(temp, name, cycle='implementation-cycle')
    worker = producer(f, 'item1a1', 'astra')
    edit(f, 'launched item1a1 pid 123\n', '')
    frozen(f, 'item1a1')
    review(f, 'item1_xrev1a1', 'opus', [worker])
    commit(f, 'item1a1', 'item1')
    check(name, [f], {'impl-primary': 'short', 'review-opus': 'hold'}, (0, 1, 0, 1),
          ['item1_xrev1a1/implementation-reviewer-opus: item worker launch missing\n'])

    for cutoff in (False, True):
        name = 'S-PROV-VOID-PREFIX' if cutoff else 'S-PROV-REWORK'
        f = sample(temp, name, cycle='implementation-cycle')
        append(f, 'helper=off')
        first = producer(f, 'item1a1', 'docs')
        second = producer(f, 'item1a2', 'astra')
        if cutoff:
            append(f, 'route-void item1a2')
        third = producer(f, 'item1a3', 'astra')
        frozen(f, 'item1a3', 'item1')
        phase(f, 1, ['item1'], [third] if cutoff else [first, second, third],
              result='agree' if cutoff else 'none')
        check(name, [f], dict.fromkeys(('impl-primary', 'docs-excluded', 'review-fable'), 'short'),
              (0, 0, 0, 3))

    for variant, fault in (
        ('FAMILY-ORDER', ''), ('FAMILY-DUP', 'receipt author_families mismatch'),
        ('LATE-VOID-INCLUDED', ''), ('LATE-VOID-OMITTED', 'expected launch set mismatch'),
    ):
        name = 'S-PROV-' + variant
        f = sample(temp, name, cycle='implementation-cycle')
        append(f, 'helper=off')
        previous = producer(f, 'item1a1', 'docs')
        current = producer(f, 'item1a2', 'astra')
        entries = [previous, current]
        families = ['openai', 'anthropic']
        if variant == 'FAMILY-DUP':
            families = ['anthropic', 'anthropic', 'openai']
        if variant.startswith('LATE-VOID'):
            append(f, 'route-void item1a1')
        if variant == 'LATE-VOID-OMITTED':
            entries, families = [current], ['openai']
        frozen(f, 'item1a2')
        review(f, 'item1_xrev1a1', 'opus', entries, families=families,
               result='none' if len(entries) == 2 else 'agree')
        groups = {'docs-excluded': 'short', 'impl-primary': 'short', 'review-opus': 'hold' if fault else 'short'}
        check(name, [f], groups, (0, int(bool(fault)), 0, 2 if fault else 3),
              [f'item1_xrev1a1/implementation-reviewer-opus: {fault}\n'] if fault else [])

    for variant in ('CONTINUED', 'RESOLVED-SET'):
        name = 'S-PROV-' + variant
        f = sample(temp, name, cycle='implementation-cycle')
        entry = producer(f, 'item1a1', 'astra')
        if variant == 'CONTINUED':
            append(f, 'continued item1a1 wait=monitor task=task2 pid=unknown')
        frozen(f, 'item1a1')
        review(f, 'item1_xrev1a1', 'opus', [entry])
        commit(f, 'item1a1', 'item1')
        if variant == 'RESOLVED-SET':
            link = temp / 'calling-set'
            link.symlink_to(f, target_is_directory=True)
            f = link
        check(name, [f], {'impl-primary': 'short', 'review-opus': 'short'}, (0, 0, 0, 2))

    for variant, fault in (
        ('TABLE', ''), ('UNCOMMITTED', ''), ('PROSE', ''),
        ('TWO-COMMITS', 'item commit missing or ambiguous'), ('VOIDED-PATCH', 'voided patch'),
        ('AUTHOR-HASH', 'invalid route-authors evidence'), ('LATE-AUTHOR', 'invalid route-authors evidence'),
        ('LOCAL-SOURCE', 'wrong source for local author'), ('UNKNOWN-UNIT', 'unknown review unit'),
    ):
        name = 'S-PROV-PHASE-' + variant
        f = sample(temp, name, cycle='implementation-cycle')
        entry = producer(f, 'item7a2', 'astra')
        frozen(f, 'item7a2')
        if variant == 'VOIDED-PATCH':
            append(f, 'route-void item7a2')
        commit(f, 'item7a2', 'item7')
        if variant == 'TWO-COMMITS':
            append(f, f'item7 commit {SHA}')
        listing = '- patches/item7a2_assessment.md'
        if variant == 'TABLE':
            listing = f'| item7 | phase1 | patches/item7a2_assessment.md | {SHA} |'
        if variant in ('UNCOMMITTED', 'PROSE'):
            producer(f, 'item8a1', 'astra')
            if variant == 'UNCOMMITTED':
                listing += '\n- patches/item8_assessment.md'
            else:
                frozen(f, 'item8a1', 'item8')
                listing += '\nSee item8_assessment.md from the previous phase.'
        (f / 'phase1_assessment.md').write_text(listing)
        attempt = 'other_xrev1a1' if variant == 'UNKNOWN-UNIT' else 'phase1_xrev1a1'
        path = review(f, attempt, 'fable', [entry])
        marker = f'route-authors {attempt} review-fable sha='
        original = marker + digest(path)
        if variant == 'AUTHOR-HASH':
            edit(f, original, marker + 'invalid')
        elif variant == 'LATE-AUTHOR':
            edit(f, original + '\n', '')
            append(f, original)
        elif variant == 'LOCAL-SOURCE':
            path.write_text(f'{f}/other - {entry[1]} openai\n')
            edit(f, original, marker + digest(path))
        check(name, [f], {'impl-primary': 'short', 'review-fable': 'hold' if fault else 'short'},
              (0, int(bool(fault)), 0, 1 if fault else 2),
              [f'{attempt}/implementation-reviewer: {fault}\n'] if fault else [])

    faults = {'': '', '-ALTERED': 'author file sha', '-MISSING': 'author file missing',
              '-SYMLINK': 'author file missing', '-TWO-LINES': 'route-authors missing or duplicate',
              '-DUPLICATE': 'duplicate author entry', '-WRONG-FAMILY': 'launch family mismatch',
              '-AMBIGUOUS': 'launch missing or ambiguous', '-PATCH-SHA': 'route-patch frozen sha',
              '-PATCH-ITEM': 'route-patch missing or wrong item', '-NO-PATCH': 'route-patch missing',
              '-NO-AUTHORS': 'route-authors missing', '-NO-WORKER': 'item worker launch missing', '-INDEX': 'phase index unreadable'}
    for v, fault in faults.items():
        name = 'S-PROV-LONG' + v
        f = sample(temp, name, cycle='implementation-cycle')
        entries, items = [], []
        for k in range(1, 21):
            item = f'item{k}'
            items.append(item)
            entries.append(producer(f, item + 'a1', 'astra'))
            frozen(f, item + 'a1', item)
        if v == '-DUPLICATE':
            entries.append(entries[0])
        if v == '-WRONG-FAMILY':
            entries[0] = (*entries[0][:2], 'anthropic')
        path = phase(f, 1, items, entries, here=here)
        if v == '-ALTERED':
            path.write_text('\n'.join(path.read_text().splitlines()[1:]) + '\n')
        elif v == '-MISSING':
            path.unlink()
        elif v == '-SYMLINK':
            path.symlink_to(path.rename(f / 'original'))
        elif v == '-TWO-LINES':
            append(f, 'route-authors phase1_xrev1a1 review-fable sha=' + digest(path))
        elif v in ('-PATCH-SHA', '-PATCH-ITEM', '-NO-PATCH'):
            old = 'route-patch item1a1 sha=' + patch_hash('item1a1')
            edit(f, old, {'-PATCH-SHA': old.replace(patch_hash('item1a1'), 'e'*64),
                          '-PATCH-ITEM': old.replace('item1a1', 'item2a1'), '-NO-PATCH': ''}[v])
        elif v == '-AMBIGUOUS':
            append(f, 'launched item1a1')
        elif v == '-NO-WORKER':
            edit(f, 'launched item1a1 pid 123', '')
            (f / 'item1a1_exit').unlink()
        elif v == '-NO-AUTHORS':
            edit(f, 'route-authors phase1_xrev1a1 review-fable sha=' + digest(path), '')
        elif v == '-INDEX':
            (f / 'phase1_assessment.md').unlink()
        check(name, [f], {'impl-primary': 'short', 'review-fable': 'hold' if v else 'short'},
              (0, int(bool(v)), 0, 1 if v else 2), [fault] if fault else [])


def scope_range(n):
    return f'{2*n:040x}..{2*n+1:040x}'


def full(folder, n):
    span = scope_range(n)
    base, head = span.split('..')
    snapshot = folder / f'snapshot{n}'
    snapshot.mkdir(exist_ok=True)
    (snapshot / 'briefa1.md').write_text(
        f'- Frozen head, target and merge-base SHAs: head={head} target={SHA} merge-base={base}\n')
    append(folder, f'route-scope snapshot{n}a1 full {span}')


def bindings(folder, scratch, *, denied='', missing=False):
    policy = folder / 'policy.md'
    policy.write_text(f'| `{denied}` | denied |\n' if denied else '| Path | Note |\n')
    (folder / 'hub_context.md').write_text(
        f'## Bindings\nCYCLE_HUB_ROOT={folder}\nCYCLE_SCRATCH_ROOT={scratch}\n' +
        ('' if missing else f'READ_POLICY={policy}\n'))
    append(folder, 'route policy read-policy: ' + digest(policy))


def range_record(here, folder, n, source, items, fixes=(), *, omit_state=False, label=None):
    prefix = f'route-record snapshot{n} '
    append(folder, prefix + 'range ' + scope_range(n))
    checkpoint(here, folder, prefix + 'set ' + (label or str(source)))
    if not omit_state:
        append(folder, prefix + 'state ' + digest(source / 'state.md'))
    for item in items:
        append(folder, prefix + f'item {item} {commit_id(item)}')
    for fix in fixes:
        append(folder, prefix + f'fix {fix} {commit_id(fix)}')


def delta(folder, fault=''):
    append(folder, 'ADJUDICATED snapshot1')
    entry = producer(folder, 'fix1a1', 'astra')
    if fault != '-NO-FREEZE':
        frozen(folder, 'fix1a1')
    if fault != '-NO-APPLY':
        applied = 'e' * 64 if fault == '-NO-MATCH' else patch_hash('fix1a1')
        append(folder, f'fix1a1 patch-applied sha256 {applied}')
    fix = 'fix9a1' if fault == '-NO-LAUNCH' else 'fix1a1'
    if fault == '-NO-LAUNCH':
        frozen(folder, fix)
        append(folder, f'{fix} patch-applied sha256 {patch_hash(fix)}')
    append(folder, 'route-scope snapshot1a2 delta ' + fix)
    review(folder, 'snapshot1a2', 'opus', [entry] if fault != '-NO-LAUNCH' else
           [(folder, fix + '/codex', 'openai')])
    return entry


def pr_cases(here, temp, check):
    for name in ('S-FOREIGN-PR', 'S-FIX-DELTA', 'S-PROV-HANDDELTA',
                 'S-FIX-DELTA-NO-APPLY', 'S-FIX-DELTA-NO-LAUNCH',
                 'S-FIX-DELTA-NO-FREEZE', 'S-FIX-DELTA-NO-MATCH'):
        f = sample(temp, name, cycle='review-cycle')
        groups = {}
        notes = []
        if name in ('S-FOREIGN-PR', 'S-PROV-HANDDELTA'):
            full(f, 1)
            review(f, 'snapshot1a1', 'fable', [], result='nofamily')
            groups['review-fable'] = 'hold'
            notes.append('nofamily')
        if name != 'S-FOREIGN-PR':
            fault = name.removeprefix('S-FIX-DELTA')
            delta(f, fault)
            groups['impl-primary'] = 'short'
            groups['review-opus'] = 'hold' if fault.startswith('-NO') else 'short'
            if fault.startswith('-NO'):
                notes.append('fix worker launch' if fault == '-NO-LAUNCH' else 'patch-applied missing')
        holds = list(groups.values()).count('hold')
        check(name, [f], groups, (0, holds, 0, len(groups)-holds), notes)

    for variant, fault in (
        ('MISSING', 'read policy digest missing'), ('REPEATED', 'read policy digest missing'),
        ('ABOVE-LEDGER', 'read policy digest missing'), ('OUTSIDE', 'read policy outside roots'),
        ('HOME', 'state.md denied by read policy'),
        ('MALFORMED', 'malformed read policy'), ('LATE-SCOPE', 'route-scope after author evidence'),
    ):
        name = 'S-PROV-FULL-' + variant
        root = short_root(temp)
        f = sample(root, 'review', cycle='review-cycle')
        source = sample(root, 'impl', cycle='implementation-cycle')
        bindings(f, root)
        policy = f / 'policy.md'
        marker = 'route policy read-policy: ' + digest(policy)
        if variant in ('MISSING', 'ABOVE-LEDGER'):
            edit(f, marker + '\n', '')
            if variant == 'ABOVE-LEDGER':
                edit(f, '## LEDGER', marker + '\n## LEDGER')
        elif variant == 'REPEATED':
            append(f, marker)
        elif variant == 'OUTSIDE':
            context = f / 'hub_context.md'
            context.write_text(context.read_text().replace(f'READ_POLICY={policy}', f'READ_POLICY={temp}/outside.md'))
        elif variant in ('HOME', 'MALFORMED'):
            if variant == 'HOME':
                policy.write_text('| `~/impl/state.md` | deny |\n')
            else:
                policy.write_text('| `**/state.md` except `impl` | skip |\n| `~/unused` | expand |\n| `bad row` | invalid |\n')
            edit(f, marker, 'route policy read-policy: ' + digest(policy))
        entry = producer(source, 'item1a1', 'astra')
        frozen(source, 'item1a1', 'item1')
        range_record(here, f, 1, source, ['item1'])
        full(f, 1)
        review(f, 'snapshot1a1', 'fable', [entry])
        if variant == 'LATE-SCOPE':
            scope = 'route-scope snapshot1a1 full ' + scope_range(1)
            edit(f, scope + '\n', '')
            append(f, scope)
        check(name, [f], {'review-fable': 'hold'}, (0, 1, 0, 0),
              [f'snapshot1a1/implementation-reviewer: {fault}\n'],
              env={'HOME': str(root.resolve())} if variant == 'HOME' else None)

    for base, variants in [('SPECIALIST', ('', '-NO-RECORD', '-NO-STATE', '-LONG-PATH')),
                           ('RESTORED-PR', ('', '-EXTRA')),
                           ('FULLREFRESH', ('', '-OMITTED', '-NO-SCOPE', '-OLD-RANGE',
                                            '-STALE-RECORD', '-NO-BRIEF', '-TWO-SCOPES'))]:
        for variant in variants:
            name = 'S-PROV-' + base + variant
            root = short_root(temp)
            f = sample(root, 'review', cycle='review-cycle')
            prefix = 'route-record snapshot1 set '
            label = 'i' * (159-len(prefix)-len(os.fsencode(root))-1) if variant == '-LONG-PATH' else 'impl'
            source = sample(root, label, cycle='implementation-cycle')
            if variant == '-LONG-PATH':
                assert len(os.fsencode(prefix + str(source))) == 159
            bindings(f, root)
            item = producer(source, 'item1a1', 'astra')
            frozen(source, 'item1a1')
            if base == 'RESTORED-PR':
                review(source, 'item1_xrev1a1', 'opus', [item])
                for a in ('item1a2', 'item1a3'):
                    discarded = producer(source, a, 'astra')
                    frozen(source, a)
            commit(source, 'item1a1', 'item1')
            if base == 'RESTORED-PR':
                phase(source, 1, ['item1'], [item])
            if base == 'SPECIALIST':
                append(source, 'item1 classification specialist')
            if variant != '-NO-RECORD':
                range_record(here, f, 1, source, ['item1'], omit_state=variant == '-NO-STATE')
            full(f, 1)
            review(f, 'snapshot1a1', 'fable', [item, discarded] if variant == '-EXTRA' else [item])
            groups = {'review-fable': 'short'}
            if base == 'FULLREFRESH':
                fix = delta(f)
                range_record(here, f, 2, source, ['item1'], ['fix1a1'])
                full(f, 2)
                scope = 'route-scope snapshot2a1 full '
                entries = [item, fix]
                if variant == '-NO-SCOPE':
                    edit(f, scope + scope_range(2), '')
                if variant == '-TWO-SCOPES':
                    append(f, scope + scope_range(2))
                if variant in ('-OLD-RANGE', '-STALE-RECORD'):
                    edit(f, scope + scope_range(2), scope + scope_range(1))
                if variant == '-OLD-RANGE':
                    entries = [item]
                if variant == '-STALE-RECORD':
                    record_line = 'route-record snapshot2 range '
                    edit(f, record_line + scope_range(2), record_line + scope_range(1))
                if variant == '-OMITTED':
                    entries = [fix]
                if variant == '-NO-BRIEF':
                    (f / 'snapshot2/briefa1.md').unlink()
                review(f, 'snapshot2a1', 'fable', entries)
                groups.update({'review-opus': 'short', 'impl-primary': 'short'})
            held = variant not in ('', '-LONG-PATH')
            if held:
                groups['review-fable'] = 'hold'
            faults = {'-NO-RECORD': 'missing range record', '-NO-STATE': 'record state missing',
                      '-EXTRA': 'expected launch set', '-NO-SCOPE': 'route-scope missing',
                      '-OLD-RANGE': 'full scope differs', '-OMITTED': 'expected implementation launch',
                      '-STALE-RECORD': 'snapshot2a1/implementation-reviewer: full scope differs from frozen brief\n',
                      '-TWO-SCOPES': 'route-scope missing or duplicate', '-NO-BRIEF': 'briefa1.md'}
            check(name, [f], groups, (0, int(held), 0, len(groups)-int(held)),
                  [faults[variant]] if held else [])

    sonnet_cases(here, temp, check)
    for name in ('X5', 'X5-HASH', 'X5-RECORDHASH', 'X5-OMITTED', 'X5-LOCAL',
                 'S-PROV-REDIRECT', 'S-PROV-REDIRECT-SYMLINK', 'S-PROV-DENIEDLEDGER',
                 'X5-DOTDOT', 'X5-NO-POLICY', 'X5-OUTSIDE', 'X5-SYMLINK',
                 'X5-ENTRYHASH', 'X5-POLICYHASH', 'X5-POLICYFILE', 'S-PROV-REDIRECT-INROOT'):
        x5_case(here, temp, check, name)


class WatchFIFO:
    def __init__(self, path, log):
        path.unlink(missing_ok=True)
        os.mkfifo(path)
        self.log = log
        log.touch()
        # Linux queues IN_OPEN on the inode even for a brief nonblocking read.
        libc = ctypes.CDLL(None, use_errno=True)
        self.fd = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), 'inotify_init1')
        in_open = 0x20
        if libc.inotify_add_watch(self.fd, os.fsencode(path), in_open) < 0:
            error = ctypes.get_errno()
            os.close(self.fd)
            raise OSError(error, 'inotify_add_watch', path)

    def finish(self):
        try:
            poll = select.poll()
            poll.register(self.fd, select.POLLIN)
            if poll.poll(0):
                self.log.write_text('opened\n')
        finally:
            os.close(self.fd)
        assert self.log.read_bytes() == b''


def sonnet_cases(here, temp, check):
    # Distinct synthetic packaged policies for the one-release receipt window.
    for model, version, policy in ((SONNET, '0.27.0', POLICY), ('claude-sonnet-5-5', '0.26.1', OTHER)):
        for label, row, worker, effort, sandbox in (
            ('X5', 'pr-review', SOL, 'high', RO),
            ('X6', 'impl-primary', ASTRA, 'medium', RW),
            ('DOCS-RESTRICTED', 'docs-restricted', SOL, 'medium', RW),
        ):
            name = f'S-{label}-{model.upper()}'
            root = short_root(temp)
            cycle = 'review-cycle' if label == 'X5' else 'implementation-cycle'
            f = sample(root, 'set', policy, cycle, version=version)
            attempt = 'snapshot1a1' if label == 'X5' else 'item1a1'
            obj = receipt(row, next(SERIAL), policy, selection(model=worker, effort=effort), sandbox)
            obj['modelrouter_version'] = version
            if label == 'X5':
                source = sample(root, 'impl', cycle='implementation-cycle')
                entry = producer(source, 'item1a1', 'astra')
                frozen(source, 'item1a1', 'item1')
                bindings(f, root)
                range_record(here, f, 1, source, ['item1'])
                full(f, 1)
                authors(f, attempt, row, [entry])
                obj.update(gate='routine-review', author_families=['openai'], effort_requested='high')
            elif label == 'X6':
                obj['tier'] = 'implement-agentic'
            notes = [f'  - versions: {version}\n', f'- {row} {policy} short receipts=1 sets=1']
            if row == 'docs-restricted':
                obj['effort_requested'] = 'medium'
                assert not within_row(row, obj, 'agree')
                obj['skips'] = [dict(RESTRICT, index=1, destination='claude/' + model)]
                record(f, attempt, obj)
            else:
                choice = selection('claude', model, 'high', index=1)
                differs = ['runner', 'model'] + (['effort'] if label == 'X6' else [])
                obj['selected'] = choice
                obj['shadow'].update(agrees=False, would_select=choice, differs=differs)
                path, sha = record(f, attempt, obj, 'differ')
                notes.append(f'  - {label}: {path} sha256={sha}\n')
            launch(f, attempt, worker, sandbox, effort, workdir='/other')
            check(name, [f], {row: 'short'}, (0, 0, 0, 1), notes, policy=policy)


def x5_case(here, temp, check, name):
    root = short_root(temp)
    scratch = root / 's'
    folders = []
    watch = None
    try:
        for i in range(2):
            f = sample(scratch, f'review{i}', cycle='review-cycle')
            folders.append(f)
            outside = i == 1 and name == 'X5-OUTSIDE'
            source = sample(root if outside else scratch, f'impl{i}', cycle='implementation-cycle')
            entries = []
            for k in (1, 2):
                entry = producer(source, f'item{k}a1', 'astra')
                frozen(source, f'item{k}a1', f'item{k}')
                entries.append(entry)
            denial = '**/impl1/state.md' if i and name == 'S-PROV-DENIEDLEDGER' else ''
            bindings(f, scratch, denied=denial, missing=bool(i and name == 'X5-NO-POLICY'))
            if i and name == 'X5-POLICYHASH':
                (f / 'policy.md').write_text('changed')
            if i and name == 'X5-POLICYFILE':
                (f / 'policy.md').unlink()
            for n in range(1, 2 if i else 3):
                label = str(source)
                target = source
                if i and name in ('S-PROV-REDIRECT', 'S-PROV-REDIRECT-SYMLINK', 'X5-SYMLINK', 'X5-DOTDOT',
                                  'S-PROV-REDIRECT-INROOT'):
                    if name in ('S-PROV-REDIRECT', 'S-PROV-REDIRECT-INROOT'):
                        target = (scratch if name.endswith('INROOT') else root) / 'other'
                        target.mkdir()
                    elif name == 'X5-DOTDOT':
                        label = str(scratch) + '/impl1/../impl1'
                    else:
                        target = scratch / 'link'
                        target.symlink_to(source, target_is_directory=True)
                    if name != 'X5-DOTDOT':
                        label = str(target)
                range_record(here, f, n, source, ['item1', 'item2'],
                             label=label if name in ('X5-SYMLINK', 'X5-DOTDOT') else None)
                if i and name == 'X5-RECORDHASH':
                    append(source, 'later')
                full(f, n)
                h = digest(source / 'state.md')
                if i and name == 'X5-ENTRYHASH':
                    h = 'f' * 64
                listed = [(label, e[1], e[2]) for e in entries]
                if i and name == 'X5-OMITTED':
                    listed.pop()
                if i and name == 'X5-LOCAL':
                    listed[0] = (f, *listed[0][1:])
                review(f, f'snapshot{n}a1', 'pr', listed, result='X5', hashes={label: h})
                if i and name == 'X5-HASH':
                    append(source, 'later')
                if i and (name.startswith('S-PROV-') or name in ('X5-DOTDOT', 'X5-OUTSIDE', 'X5-SYMLINK',
                                                                              'X5-POLICYFILE', 'X5-POLICYHASH', 'X5-NO-POLICY')):
                    watch = WatchFIFO(target / 'state.md', root / 'access.log')
        faults = {'X5-HASH': 'source state hash', 'X5-RECORDHASH': 'source state hash',
                  'X5-OMITTED': 'expected launch set', 'X5-LOCAL': 'expected launch set',
                  'X5-DOTDOT': 'invalid path component', 'X5-NO-POLICY': 'missing binding READ_POLICY',
                  'S-PROV-DENIEDLEDGER': 'denied by read policy', 'X5-OUTSIDE': 'outside root',
                  'S-PROV-REDIRECT': 'source set differs', 'S-PROV-REDIRECT-INROOT': 'source set differs', 'S-PROV-REDIRECT-SYMLINK': 'source set differs',
                  'X5-ENTRYHASH': 'source state hash', 'X5-POLICYHASH': 'read policy digest mismatch',
                  'X5-POLICYFILE': 'policy.md:', 'X5-SYMLINK': 'link:'}
        check(name, folders, {'pr-review': 'ruling' if name == 'X5' else 'hold'},
              (0, 0, 1, 0) if name == 'X5' else (0, 1, 0, 0), [faults.get(name, 'X5: ')])
    finally:
        if watch:
            watch.finish()
