"""Synthetic finished sets for the read-only summary, independent of the router stub."""
from copy import deepcopy
from hashlib import sha256
import errno
import json
import os
from pathlib import Path
import stat
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

from tier_route import EFFORTS, ROWS, classify, effective_request, request, version_order


POLICY = 'a' * 64
EXPLAIN_ENVELOPE = json.loads((Path(__file__).parent / 'real/explain_receipt_0.22.2.json').read_bytes())
OTHER = 'a' * 63 + 'b'
APPROVALS = '91e2fbb0a76358d1a4d3c026f7e149b08d2cc743a938f0a041ad8635b0f72e19'
LUNA = 'gpt-6-luna'
SOL = 'gpt-6.2-sol'
PREVIOUS_ASTRA = 'gpt-6.2-astra'
ASTRA = 'gpt-6.3-astra'
SONNET = 'claude-sonnet-5-6'
RO = 'read-only'
RW = 'workspace-write'
RESTRICT = {'index': 0, 'destination': 'claude/' + SONNET, 'reason': 'constraint: effort unsupported'}
EXCLUDE = {'index': 0, 'destination': 'codex/' + SOL, 'reason': 'availability: runner excluded'}


def selection(runner='codex', model=SOL, effort='medium', launch='cli', index=0):
    return dict(index=index, destination=f'{runner}/{model}', model=model, effort=effort, launch=launch)


def receipt(row='extract', number=1, policy=POLICY, pin=None, sandbox=RO):
    choice = pin or selection()
    pin = dict(choice)
    pin['runner'] = pin.pop('destination').split('/', 1)[0]
    return dict(schema_version=2, kind='tier-route', mode='explain', role=row, id='explain',
                route_id=f'{number:032x}', modelrouter_version='0.22.2',
                policy=dict(source='packaged', sha256=policy), approvals=dict(sha256=APPROVALS),
                tier=ROWS[row].tier, gate=None, effort_requested='medium' if row == 'extract' else None,
                sandbox=sandbox, author_families=[], harness_offered=False,
                harness_only=False, exclude_runner=None, selected=deepcopy(choice), skips=[],
                shadow=dict(pinned=pin, agrees=True, differs=[], would_select=deepcopy(choice)))


def override_receipt(row, pin, sandbox=RO):
    obj = receipt(row, pin=pin, sandbox=sandbox)
    pinned = obj['shadow']['pinned']
    requested, flags = effective_request(ROWS[row], pinned['runner'], pinned['effort'])
    obj['effort_requested'] = requested
    obj['exclude_runner'] = flags[flags.index('--exclude-runner') + 1] if '--exclude-runner' in flags else None
    return obj


def helper_parity(done):
    with patch.dict(os.environ, CYCLE_ROUTER_CLASS='public'):
        for row, spec in ROWS.items():
            for runner in ('claude', 'codex'):
                for effort in EFFORTS:
                    requested, flags = effective_request(spec, runner, effort)
                    args = SimpleNamespace(row=row, pin=f'{runner}/model/{effort}', author_family=[], folder='.')
                    argv = request(args, spec, 'receipt')
                    efforts = [argv[i + 1] for i, arg in enumerate(argv) if arg == '--effort']
                    assert efforts == ([] if requested is None else [requested]), (row, runner, effort)
                    start = argv.index('--sandbox') + 2
                    if requested is not None:
                        start += 2
                    if spec.gate:
                        start += 2
                    assert argv[start:argv.index('--pinned-runner')] == flags, (row, runner, effort)
    done('S-HELPER-PARITY')


def classification_cases(done):
    for expected, row, choice, families, differs, requested in (
        ('X1', 'impl-worker', selection(model=SOL, effort='medium'), [], ['runner', 'model', 'effort'], None),
        ('X3', 'review-opus', selection('claude', 'claude-fable-5-2'), ['openai'], ['model'], None),
        ('X4', 'review-sonnet', selection(model=ASTRA), ['anthropic'], ['runner', 'model'], None),
        ('X4', 'review-opus', selection(model=PREVIOUS_ASTRA), ['anthropic'], ['runner', 'model'], None),
        ('X5', 'pr-review', selection('claude', SONNET), [], ['runner', 'model'], None),
        ('X6', 'impl-primary', selection('claude', SONNET), [], ['runner', 'model'], None),
        ('X7', 'evidence', selection('local', 'local-model', launch='call'), [], ['runner', 'model'], None),
        ('X8', 'extract', selection(model=ASTRA, index=1), [], ['model'], None),
        ('unnamed', 'extract', selection(model=ASTRA), [], ['model'], None),
        ('pinned-effort', 'extract', None, [], [], 'high'),
        ('unnamed', 'extract', None, [], [], 'medium'),
        ('none', 'plan-review', None, ['anthropic', 'openai'], [], None),
    ):
        obj = receipt(row)
        obj.update(author_families=families, effort_requested=requested)
        obj['shadow'].update(agrees=False, differs=differs, would_select=choice)
        assert classify(row, obj) == expected
        suffix = '-PREVIOUS' if choice and choice['model'] == PREVIOUS_ASTRA else ''
        done('S-CLASS-' + expected.upper() + (('-' + requested.upper()) if requested else suffix))


def append(folder, *lines):
    with (folder / 'state.md').open('a') as stream:
        for line in lines:
            print(line, file=stream)


def sample(root, name, policy=POLICY, cycle='plan-cycle', session='/session', status='ok', version='0.22.2'):
    folder = root / name
    folder.mkdir(parents=True)
    append(folder, '## RESUME', 'Cycle: ' + cycle, '## LEDGER')
    if session is not None:
        append(folder, 'route session worktree: ' + session)
    if status:
        append(folder, f'ROUTE preflight status/{status} exit=0 ms=1 ver={version} pol={policy[:12]}')
    (folder / 'route_status.json').write_text(json.dumps({'modelrouter_version': version, 'policy': {'sha256': policy}}))
    return folder


def launch(folder, attempt, model=SOL, sandbox=RO, effort='medium', workdir='/session', ledger=True):
    if ledger:
        append(folder, f'launched {attempt} pid 123')
    (folder / f'{attempt}_exit').write_text('0\n')
    (folder / f'{attempt}_stdout.log').write_text(
        f'model: outside\n--------\nmodel: {model}\nsandbox: {sandbox} (details)\n'
        f'reasoning effort: {effort}\nworkdir: {workdir}\n--------\nmodel: outside\n')


def record(folder, attempt, obj, verdict='agree'):
    row = obj['role']
    data = json.dumps(obj).encode()
    path = folder / f'{attempt}_route_{row}.json'
    path.write_bytes(data)
    digest = sha256(data).hexdigest()
    envelope = dict(EXPLAIN_ENVELOPE, receipt=obj, receipt_sha256=digest, selected=obj['selected'])
    (folder / f'{attempt}_renv_{row}.json').write_text(json.dumps(envelope))
    (folder / f'{attempt}_rerr_{row}.log').touch()
    append(folder, f'ROUTE {attempt} {row}/{verdict} exit=0 ms=1 would=- sha={digest[:12]}')
    return path, digest


def contents(folder):
    tree = {}
    for path in folder.rglob('*'):
        metadata = path.lstat()
        entry = metadata.st_mode
        if stat.S_ISREG(metadata.st_mode):
            entry = (entry, metadata.st_size, sha256(path.read_bytes()).digest())
        tree[path.relative_to(folder)] = entry
    return tree


def group_block(lines, header):
    start = lines.index(header, lines.index('## Evidence groups') + 1) + 1
    block = []
    for line in lines[start:]:
        if not line.startswith('  '):
            break
        block.append(line)
    return block


def run(here, temp, done):
    classification_cases(done)
    helper_parity(done)

    numeric = ['0.22.10', '0.22.2', '0.22.1', '0.25.0', '0.25.0rc10', '0.25.0a3', '0.25.0rc2', '0.25.0b1']
    ascending = ['0.22.1', '0.22.2', '0.22.10', '0.25.0a3', '0.25.0b1', '0.25.0rc2', '0.25.0rc10', '0.25.0']
    assert sorted(numeric, key=version_order) == ascending
    assert sorted(['0.22.x', *numeric], key=version_order) == [*ascending, '0.22.x']
    done('S-ROUTER-VERSION-ORDER')

    def check(name, folders, groups, totals, notes=(), unattributed=0, rc=0, absent_notes=(), blocks=None):
        before = [contents(f) for f in folders if f.is_dir()]
        result = subprocess.run([here / 'tier_route.sh', 'summary', *folders], capture_output=True,
                                text=True, timeout=10, env={'CYCLE_PYTHON': os.environ['CYCLE_PYTHON']})
        assert result.returncode == rc, (name, result)
        assert before == [contents(f) for f in folders if f.is_dir()], name
        assert APPROVALS not in result.stdout and APPROVALS[:12] not in result.stdout, name
        if rc:
            assert result.stdout == '', name
        else:
            lines = result.stdout.splitlines()
            group_lines = [line for line in lines[lines.index('## Evidence groups') + 1:] if line.startswith('- ')]
            assert group_lines == ['- %s %s %s receipts=%d sets=%d' % g for g in groups], (name, lines)
            final = ('ROUTE-SUMMARY groups=%d complete=%d hold=%d ruling=%d short=%d unattributed=%d'
                     % (len(groups), *totals, unattributed))
            assert lines[-1] == final and result.stdout.endswith(final + '\n'), (name, lines)
            assert all(note in result.stdout for note in notes), (name, notes, lines)
            assert all(note not in result.stdout for note in absent_notes), (name, absent_notes, lines)
            for group, expected in (blocks or {}).items():
                header = '- %s %s %s receipts=%d sets=%d' % group
                actual = group_block(lines, header)
                assert actual == expected, (name, actual, expected)
                print(header, *actual, sep='\n')
        done(name)

    def sets(name, **kwargs):
        return [sample(temp / name, n, **kwargs) for n in ('first', 'second')]

    short, hold, complete, ruling = (0, 0, 0, 1), (0, 1, 0, 0), (1, 0, 0, 0), (0, 0, 1, 0)
    empty = (0, 0, 0, 0)
    docs = 'docs-restricted'
    for row in ('extract', 'synth'):
        f = sample(temp, 'S-UNIQUE-' + row.upper())
        launch(f, 'task')
        record(f, 'task', receipt(row))
        check(f.name, [f], [(row, POLICY, 'short', 1, 1)], short)

    for conflict in (False, True):
        name = 'S-SOL-CONFLICT' if conflict else 'S-SOL-MISSING'
        folders = sets(name)
        groups, blocks = [], {}
        for j, row in enumerate(('extract', 'synth')):
            for i, f in enumerate([folders[0], *folders]):
                attempt = row + str(i)
                launch(f, attempt)
                record(f, attempt, receipt(row, 3*j + i))
            group = (row, POLICY, 'hold' if conflict else 'complete', 3, 2)
            groups.append(group)
            blocks[group] = ['  - versions: 0.22.2',
                             *(f'  - contributing set: {f}' for f in folders)]
            if conflict:
                append(folders[0], f'ROUTE extra {row}/agree sha=-')
                blocks[group].append(f'  - {folders[0]}/extra/codex: conflicting ROUTE rows')
        launch(folders[0], 'extra')
        check(name, folders, groups, (0, 2, 0, 0) if conflict else (2, 0, 0, 0),
              unattributed=int(not conflict), blocks=blocks)

    old = EXPLAIN_ENVELOPE['receipt']
    digest = old['policy']['sha256']
    f = sample(temp, 'S-HISTORICAL-EXTRACT', digest)
    launch(f, 'task', LUNA, RO, 'low')
    obj = receipt(policy=digest, pin=selection(model=LUNA, effort='low'))
    obj.update(tier='extract-cheap', effort_requested=None, chain=old['chain'])
    record(f, 'task', obj)
    check(f.name, [f], [('extract', digest, 'short', 1, 1)], short)

    f = sample(temp, 'S-HISTORICAL-AND-CURRENT-EXTRACT', digest)
    launch(f, 'task', LUNA, RO, 'low')
    record(f, 'task', obj)
    launch(f, 'later')
    record(f, 'later', receipt(number=2, policy=digest))
    check(f.name, [f], [('extract', digest, 'short', 2, 1)], short)

    f = sample(temp, 'S-HISTORICAL-EXTRACT-MISSING-ROUTE', digest)
    launch(f, 'task', LUNA, RO, 'low')
    check(f.name, [f], [('extract', digest, 'hold', 0, 0)], hold, ['missing ROUTE line'])

    f = sample(temp, 'S-HISTORICAL-EXTRACT-PREFLIGHT-VERSION', digest)
    state = f / 'state.md'
    state.write_text(state.read_text().replace('ver=0.22.2', 'ver=0.26.0'))
    launch(f, 'task', LUNA, RO, 'low')
    record(f, 'task', obj)
    check(f.name, [f], [('extract', digest, 'hold', 0, 0)], hold, ['invalid historical extraction'])

    for fault, change in (('VERSION', dict(modelrouter_version='0.26.0')),
                          ('TIER', dict(tier='synthesise-mid')),
                          ('CHAIN', dict(chain=old['chain'][1:]))):
        f = sample(temp, 'S-HISTORICAL-EXTRACT-' + fault, digest)
        launch(f, 'task', LUNA, RO, 'low')
        record(f, 'task', dict(obj, **change))
        check(f.name, [f], [('extract', digest, 'hold', 0, 0)], hold, ['invalid historical extraction'])

    haiku = selection('claude', 'claude-haiku-5-5', 'low', 'harness')
    for name, policy, version, label in (
        ('S-READER-AGREE', POLICY, '0.27.0', 'agree'),
        ('S-READER-CURRENT', POLICY, '0.27.0', 'unnamed difference'),
        ('S-READER-HISTORICAL', digest, '0.22.2', 'X2'),
        ('S-READER-VERSION-MISMATCH', digest, '0.22.2', 'unnamed difference'),
    ):
        f = sample(temp, name, policy, version=version)
        append(f, 'AGENT reader source-reader tokens=? ms=?')
        obj = receipt('source-reader', policy=policy, pin=haiku)
        obj.update(modelrouter_version=version, harness_offered=True,
                   chain=old['chain'] if policy == digest else [haiku])
        if name == 'S-READER-VERSION-MISMATCH':
            obj['modelrouter_version'] = '0.26.0'
        if label != 'agree':
            choice = selection(model=LUNA, effort='low')
            obj.update(selected=choice)
            obj['shadow'].update(agrees=False, differs=['runner', 'model'], would_select=choice)
        path, sha = record(f, 'reader', obj, 'agree' if label == 'agree' else 'differ')
        result = 'hold' if label == 'unnamed difference' else 'short'
        check(name, [f], [('source-reader', policy, result, 1, 1)], hold if result == 'hold' else short,
              [] if label == 'agree' else [f'  - {label}: {path} sha256={sha}\n'],
              absent_notes=[] if label == 'X2' else ['  - X2:'])

    name = 'S-MIXDIGEST'
    folders = [sample(temp / name, str(i), digest) for i, digest in enumerate([POLICY, OTHER, OTHER])]
    for i, f in enumerate([folders[0], *folders]):
        launch(f, str(i))
        record(f, str(i), receipt(number=i, policy=POLICY if i < 2 else OTHER))
    check(name, folders, [('extract', POLICY, 'short', 2, 1), ('extract', OTHER, 'short', 2, 2)], (0, 0, 0, 2))

    for name in ('S-TIMEOUT-NORECEIPT', 'S-OUTOFROW', 'S-ENV-BESIDE', 'S-DUP-ROUTEID',
                 'S-DUP-ROUTEID-DIFFERENT', 'S-DOCS-NOROUTE', 'S-DOCS-NOROUTE-OTHER',
                 'S-READONLY', 'S-UNNAMED', 'S-RULING'):
        folders = sets(name)
        notes = []
        row = 'extract'
        for i, f in enumerate([folders[0], folders[1], folders[1]]):
            attempt = f'a{i}'
            pin, sandbox = selection(), RO
            if name == 'S-OUTOFROW':
                row, pin = 'plan-helper', selection(model=SOL, effort='high')
            if name.startswith('S-DOCS'):
                row, pin, sandbox = docs, selection(model=SOL, effort='medium'), RW
            obj = receipt(row, 0 if name.startswith('S-DUP-ROUTEID') else i, pin=pin, sandbox=sandbox)
            if name == 'S-DUP-ROUTEID-DIFFERENT':
                obj['skips'] = [dict(RESTRICT, index=i)]
            if row == docs:
                obj['skips'] = [RESTRICT]
            verdict = 'agree'
            if i == 1 and name == 'S-OUTOFROW':
                obj['selected']['effort'] = 'medium'
            if i == 1 and name in ('S-UNNAMED', 'S-RULING'):
                verdict = 'differ'
                obj['shadow'].update(agrees=False, differs=['model'],
                                     would_select=selection(model=ASTRA, index=int(name == 'S-RULING')))
            path, digest = record(f, attempt, obj, verdict)
            launch(f, attempt, pin['model'], sandbox, pin['effort'],
                   '/other' if name.endswith('-OTHER') else '/session')
            append(f, f'launched {attempt} continuation')
            if verdict == 'differ':
                label = 'unnamed difference' if name == 'S-UNNAMED' else 'X8'
                notes.append(f'{label}: {path} sha256={digest}')
        result, totals, count, nsets = 'complete', complete, 3, 2
        if name.startswith('S-DUP-ROUTEID'):
            result, totals, count, nsets = 'hold', hold, 1, 1
            notes.append('duplicate route_id')
        if name == 'S-TIMEOUT-NORECEIPT':
            launch(folders[0], 'late')
            append(folders[0], 'ROUTE late extract/timeout exit=- ms=? would=- sha=-')
            notes.append('late/codex: timeout')
        if name in ('S-OUTOFROW', 'S-TIMEOUT-NORECEIPT', 'S-UNNAMED'):
            result, totals = 'hold', hold
        if name == 'S-OUTOFROW':
            notes.append('selection outside the row')
        if name == 'S-RULING':
            result, totals = 'ruling', ruling
        groups = [(row, POLICY, result, count, nsets)]
        if name == 'S-DOCS-NOROUTE':
            groups.append(('docs-eligible', POLICY, 'hold', 0, 0))
            totals = (1, 1, 0, 0)
        check(name, folders, groups, totals, notes)

    f = sample(temp, 'S-DUPSET')
    alias = temp / 'alias'
    alias.symlink_to(f)
    check('S-DUPSET', [f, alias], [], empty, rc=2)
    check('S-MISSING-SET', [f, temp / 'missing'], [], empty, rc=2)
    missing = temp / 'missing-state'
    missing.mkdir()
    check('S-MISSING-STATE', [f, missing], [], empty, rc=2)

    for row in (docs, 'docs-eligible', 'docs-excluded'):
        for valid in (True, False):
            name = 'S-' + row.upper() + ('-PASS' if valid else '-FAIL')
            f = sample(temp, name, session='none' if row == docs else None)
            if row == 'docs-excluded':
                pin = selection('claude', SONNET, 'high', 'harness')
                append(f, 'AGENT doc implementation-worker tokens=? ms=?')
            else:
                pin = selection(model=SOL, effort='medium')
                launch(f, 'doc', SOL, RW, 'medium')
            obj = receipt(row, pin=pin, sandbox=RW)
            groups = []
            if row == docs:
                obj['skips'] = [RESTRICT] if valid else []
            else:
                obj.update(harness_only=True, harness_offered=True)
                if row == 'docs-excluded':
                    obj.update(exclude_runner='codex', skips=[EXCLUDE] if valid else [])
                else:
                    restricted = receipt(docs, number=2, pin=pin, sandbox=RW)
                    restricted['skips'] = [RESTRICT]
                    record(f, 'doc', restricted)
                    groups.append((docs, POLICY, 'short', 1, 1))
                    obj['harness_only'] = valid
            record(f, 'doc', obj)
            groups.append((row, POLICY, 'short' if valid else 'hold', 1, 1))
            check(name, [f], groups, (0, int(not valid), 0, len(groups) - int(not valid)))

    f = sample(temp, 'S-T6-AGREE')
    append(f, 'AGENT worker plan-worker tokens=? ms=?')
    obj = receipt('plan-excluded', pin=selection(model=SOL, effort='high'))
    obj['exclude_runner'] = 'codex'
    path, _ = record(f, 'worker', obj)
    check(f.name, [f], [('plan-excluded', POLICY, 'hold', 1, 1)], hold,
          [f'  - {path}: selection outside the row\n'])

    f = sample(temp, 'S-T6-XROW')
    append(f, 'AGENT worker implementation-worker tokens=? ms=?')
    obj = receipt('impl-worker', pin=selection('claude', SONNET, 'high', 'harness'), sandbox=RW)
    obj['shadow'].update(agrees=False, differs=['runner', 'model', 'effort'],
                         would_select=selection(model=SOL, effort='medium'))
    path, digest = record(f, 'worker', obj, 'differ')
    # pr-review has no owed launch in 3A, so exercise X5 at the classifier.
    review = receipt('pr-review', pin=selection(model=SOL, effort='high'))
    review['shadow'].update(agrees=False, differs=['runner', 'model'],
                            would_select=selection('claude', SONNET, 'high'))
    assert classify('pr-review', review) == 'X5'
    outside = 'selection outside the row'
    check(f.name, [f], [('impl-worker', POLICY, 'short', 1, 1)], short,
          [f'  - X1: {path} sha256={digest}\n'], absent_notes=[outside])

    folders = sets('S-X1-RULING')
    notes = []
    for i, f in enumerate((folders[0], folders[0], folders[1]), start=1):
        attempt = f'worker{i}'
        append(f, f'AGENT {attempt} implementation-worker tokens=? ms=?')
        obj['route_id'] = f'{i:032x}'
        path, digest = record(f, attempt, obj, 'differ')
        notes.append(f'  - X1: {path} sha256={digest}\n')
    check('S-X1-RULING', folders, [('impl-worker', POLICY, 'ruling', 3, 2)], ruling,
          notes, absent_notes=[outside])

    f = sample(temp, 'S-DEFAULT-EFFORT-AGREE')
    append(f, 'AGENT worker implementation-worker tokens=? ms=?')
    obj = receipt('impl-worker', pin=selection('claude', SONNET, 'high', 'harness'), sandbox=RW)
    obj['shadow']['would_select']['effort'] = 'medium'
    path, _ = record(f, 'worker', obj)
    check(f.name, [f], [('impl-worker', POLICY, 'hold', 1, 1)], hold, [f'  - {path}: {outside}\n'])

    f = sample(temp, 'S-DEFAULT-EFFORT-UNNAMED')
    append(f, 'AGENT worker implementation-worker tokens=? ms=?')
    obj['shadow'].update(agrees=False, differs=['runner', 'model', 'effort'],
                         would_select=selection(model=ASTRA, effort='medium'))
    path, digest = record(f, 'worker', obj, 'differ')
    check(f.name, [f], [('impl-worker', POLICY, 'hold', 1, 1)], hold,
          [f'  - unnamed difference: {path} sha256={digest}\n', f'  - {path}: {outside}\n'])

    f = sample(temp, 'S-EXPLICIT-EFFORT-NAMED')
    append(f, 'AGENT collector evidence-collector tokens=? ms=?')
    obj = receipt('evidence', pin=selection('claude', SONNET, 'medium', 'harness'))
    obj['shadow'].update(agrees=False, differs=['runner', 'model', 'effort'],
                         would_select=selection('local', 'local-model', 'low', 'call'))
    path, digest = record(f, 'collector', obj, 'differ')
    check(f.name, [f], [('evidence', POLICY, 'hold', 1, 1)], hold,
          [f'  - X7: {path} sha256={digest}\n', f'  - {path}: {outside}\n'])

    pin = selection(model=ASTRA, effort='high')
    f = sample(temp, 'S-OVERRIDE-DEFAULT-NAMED')
    launch(f, 'primary', ASTRA, RW, 'high')
    obj = override_receipt('impl-primary', pin=pin, sandbox=RW)
    choice = selection('claude', SONNET, 'medium')
    obj['selected'] = choice
    obj['shadow'].update(agrees=False, differs=['runner', 'model', 'effort'], would_select=choice)
    path, digest = record(f, 'primary', obj, 'differ')
    check(f.name, [f], [('impl-primary', POLICY, 'hold', 1, 1)], hold,
          [f'  - X6: {path} sha256={digest}\n', f'  - {path}: {outside}\n'])

    f = sample(temp, 'S-OVERRIDE-DEFAULT-AGREE')
    launch(f, 'primary', ASTRA, RW, 'high')
    obj = override_receipt('impl-primary', pin=pin, sandbox=RW)
    record(f, 'primary', obj)
    check(f.name, [f], [('impl-primary', POLICY, 'short', 1, 1)], short, absent_notes=[outside])

    f = sample(temp, 'S-OVERRIDE-EXPLICIT')
    append(f, 'AGENT worker plan-worker tokens=? ms=?')
    obj = override_receipt('plan-worker', pin=selection('claude', SONNET, 'xhigh', 'harness'))
    obj['harness_offered'] = True
    record(f, 'worker', obj)
    check(f.name, [f], [('plan-worker', POLICY, 'short', 1, 1)], short, absent_notes=[outside])

    f = sample(temp, 'S-OVERRIDE-EXCLUDED')
    append(f, 'AGENT worker plan-worker tokens=? ms=?')
    choice = selection('codex', SOL, 'xhigh', 'cli')
    obj['selected'] = choice
    obj['shadow'].update(agrees=False, differs=['runner', 'model'], would_select=choice)
    path, digest = record(f, 'worker', obj, 'differ')
    check(f.name, [f], [('plan-worker', POLICY, 'hold', 1, 1)], hold,
          [f'  - X1: {path} sha256={digest}\n', f'  - {path}: {outside}\n'])

    for name, differs, result in (
        ('S-DIFFERS-CONJUNCT', ['runner', 'model', 'effort'], 'short'),
        ('S-DIFFERS-CONJUNCT-NO-EFFORT', ['runner', 'model'], 'hold'),
    ):
        f = sample(temp, name)
        append(f, 'AGENT reader source-reader tokens=? ms=?')
        obj = receipt('source-reader', pin=selection('claude', 'claude-haiku-5-5', 'low', 'harness'))
        choice = selection('local', 'local-model', 'medium', 'call')
        obj.update(selected=choice, harness_offered=True)
        obj['shadow'].update(agrees=False, differs=differs, would_select=choice)
        path, digest = record(f, 'reader', obj, 'differ')
        notes = [f'  - X7: {path} sha256={digest}\n']
        if result == 'hold':
            notes.append(f'  - {path}: {outside}\n')
        check(name, [f], [('source-reader', POLICY, result, 1, 1)], short if result == 'short' else hold,
              notes, absent_notes=[outside] if result == 'short' else [])

    f = sample(temp, 'S-AGENT-NOROUTE')
    append(f, 'AGENT reader cycles:source-reader tokens=12 ms=1')
    check(f.name, [f], [('source-reader', POLICY, 'hold', 0, 0)], hold, ['reader/source-reader: missing ROUTE line'])

    f = sample(temp, 'S-EXCLUDED')
    launch(f, 'preflight1')
    launch(f, 'probe', SOL, RW, 'medium', '/probe')
    (f / 'probes.tsv').write_text('writeprobe2\t/probe\n')
    check(f.name, [f], [], empty, ['preflight1/codex excluded', 'probe/codex excluded'])

    f = sample(temp, 'S-UNSHADOWED', status='unavailable')
    append(f, 'ROUTE later status/ok pol=' + POLICY[:12])
    launch(f, 'task')
    absent = sample(temp, 'no-status', status=None)
    launch(absent, 'task')
    check(f.name, [f, absent], [], empty, [f'{s} | unshadowed' for s in (f, absent)])

    f = sample(temp, 'S-UNATTRIBUTED')
    append(f, 'AGENT worker plan-worker tokens=? ms=?', 'AGENT mystery unknown tokens=1 ms=?')
    (f / 'missingbanner_exit').touch()
    (f / 'symlink_exit').symlink_to(f / 'missingbanner_exit')
    check(f.name, [f], [], empty, [a + ' unattributed' for a in ('worker/plan-worker', 'mystery/unknown', 'missingbanner/codex')], 3)

    for name, attempt, line, files in (
        ('S-LOCAL-STATUS', 'preflight_local', 'LOCAL preflight_local status/- exit=0 ms=5 sha=-', ()),
        ('S-LOCAL-SCREEN', 'item1a1_screen1', 'SCREEN item1a1_screen1 clear files=1 hits=0 unscreened=0 calls=1 ms=5', ()),
        ('S-LOCAL-CHAT', 'loc1', '', ('cmd.txt', 'meta.json')),
        ('S-LOCAL-REFUSAL', 'loc2', 'LOCAL loc2 chat/- exit=99 ms=0 sha=-', ('error.json',)),
        ('S-LOCAL-ERRORONLY', 'loc3', '', ('error.json',)),
    ):
        f = sample(temp, name)
        if line:
            append(f, line)
        for suffix in files:
            (f / f'{attempt}_local_{suffix}').touch()
        (f / f'{attempt}_exit').write_text('99\n' if attempt in ('loc2', 'loc3') else '0\n')
        check(name, [f], [], empty, [f'  - {attempt}/codex excluded\n'])

    f = sample(temp, 'S-LOCAL-SYMLINK')
    (f / 'bare_exit').touch()
    (f / 'bare_local_meta.json').symlink_to(f / 'bare_exit')
    check(f.name, [f], [], empty, ['  - bare/codex unattributed\n'], 1)

    for model in (PREVIOUS_ASTRA, ASTRA):
        f = sample(temp, 'S-ASTRA-' + model)
        launch(f, 'review', model, RO, 'high')
        launch(f, 'implement', model, RW, 'medium')
        check(f.name, [f], [(row, POLICY, 'hold', 0, 0) for row in ('plan-review', 'impl-primary')],
              (0, 2, 0, 0))

    f = sample(temp, 'S-UNWIRED', cycle='review-cycle')
    for i, suffix in enumerate(('', '-opus', '-sonnet')):
        append(f, f'AGENT r{i} implementation-reviewer{suffix} tokens=? ms=?')
    launch(f, 'sol', SOL, RO, 'high')
    launch(f, 'astra', ASTRA, RO, 'medium')
    append(f, 'ROUTE astra plan-review/agree sha=abcdef012345')
    check(f.name, [f], [(row, POLICY, 'hold', 0, 0) for row in (
        'review-fable', 'review-opus', 'review-sonnet', 'pr-review', 'plan-review')], (0, 5, 0, 0))

    f = sample(temp, 'S-STATUS-MISMATCH')
    (f / 'route_status.json').write_text(json.dumps({'policy': {'sha256': 'b' * 64}}))
    launch(f, 'task')
    record(f, 'task', receipt())
    check(f.name, [f], [('extract', 'unknown', 'hold', 0, 0)], hold, ['Preflight fault'])

    f = sample(temp, 'S-EVIDENCE-FAULT')
    append(f, 'launched lost pid 1', 'ROUTE lost synth/agree sha=-',
           'AGENT both plan-worker tokens=? ms=?', 'ROUTE both plan-worker/agree sha=-',
           'ROUTE both plan-excluded/agree sha=-')
    check(f.name, [f], [(row, POLICY, 'hold', 0, 0) for row in ('synth', 'plan-worker', 'plan-excluded')],
          (0, 3, 0, 0), ['lost/codex: unreadable launch class', 'both/plan-worker: conflicting ROUTE rows'])

    for name in ('S-SHARED-ID', 'S-SHARED-ID-NORECEIPT'):
        folders = sets(name)
        missing = name.endswith('NORECEIPT')
        for i, f in enumerate((folders[0], folders[1], folders[1])):
            attempt = f'draft{i + 1}a1'
            agent = f'AGENT {attempt} plan-drafter tokens=10 ms=1'
            append(f, agent, agent)
            drafter = receipt('plan-drafter', 2*i, pin=selection('claude', 'claude-fable-5-2', 'high', 'harness'))
            drafter.update(tier='design-frontier', harness_only=True, harness_offered=True, exclude_runner='codex')
            record(f, attempt, drafter)
            launch(f, attempt, SOL, RO, 'high')
            if i or not missing:
                record(f, attempt, receipt('plan-helper', 2*i + 1, pin=selection(model=SOL, effort='high')))
        groups = [('plan-drafter', POLICY, 'complete', 3, 2),
                  ('plan-helper', POLICY, 'hold', 2, 1) if missing else ('plan-helper', POLICY, 'complete', 3, 2)]
        notes = [f'  - {folders[0]}/draft1a1/codex: missing ROUTE line\n'] if missing else []
        check(name, folders, groups, (1, 1, 0, 0) if missing else (2, 0, 0, 0), notes)

    for name, version in (('S-ROUTER-VERSION', '0.22.0'), ('S-ROUTER-VERSION-0221', '0.22.1'),
                          ('S-ROUTER-VERSION-0223', '0.22.3'), ('S-ROUTER-VERSION-0230', '0.23.0'),
                          ('S-ROUTER-VERSION-0240', '0.24.0'), ('S-ROUTER-VERSION-0241', '0.24.1'),
                          ('S-ROUTER-VERSION-0242', '0.24.2'), ('S-ROUTER-VERSION-0250RC1', '0.25.0rc1'),
                          ('S-ROUTER-VERSION-0250', '0.25.0'), ('S-ROUTER-VERSION-0260RC1', '0.26.0rc1')):
        f = sample(temp, name, version=version)
        launch(f, 'task')
        obj = receipt()
        obj['modelrouter_version'] = version
        record(f, 'task', obj)
        if version == '0.22.1':
            check(name, [f], [('extract', POLICY, 'short', 1, 1)], short)
        else:
            check(name, [f], [('extract', POLICY, 'hold', 0, 0)], hold,
                  [f'  - {f}/task/codex: unvalidated router version\n'])

    for name, north_version, expected_versions in (
        ('S-ROUTER-VERSION-MIXED', '0.22.1', '0.22.1, 0.22.2'),
        ('S-ROUTER-VERSION-MIXED-0260', '0.26.0', '0.22.2, 0.26.0'),
        ('S-ROUTER-VERSION-MIXED-RC', '0.27.0rc1', '0.22.2, 0.27.0rc1'),
        ('S-ROUTER-VERSION-SINGLE', '0.22.2', '0.22.2'),
        ('S-ROUTER-VERSION-FAULT', '0.22.2', '0.22.2'),
    ):
        south = sample(temp / name / 'south', 'set')
        north = sample(temp / name / 'north', 'set', version=north_version)
        folders = [south, north]
        for i, (folder, version) in enumerate(((south, '0.22.2'), (north, north_version), (south, '0.22.2'))):
            attempt = f'task{i}'
            launch(folder, attempt)
            record(folder, attempt, dict(receipt(number=i), modelrouter_version=version))
        expected = ['  - versions: ' + expected_versions,
                    *(f'  - contributing set: {folder.resolve()}' for folder in folders)]
        group = ('extract', POLICY, 'complete', 3, 2)
        totals = complete
        if name == 'S-ROUTER-VERSION-FAULT':
            west = sample(temp / name / 'west', 'set', version='0.22.1')
            folders.append(west)
            launch(west, 'task')
            record(west, 'task', dict(receipt(number=3, policy=OTHER), modelrouter_version='0.22.1'))
            expected.append(f'  - {west.resolve()}/task/codex: policy digest mismatch')
            group = ('extract', POLICY, 'hold', 3, 2)
            totals = hold
        check(name, folders, [group], totals, blocks={group: expected})

    symlink_error = os.strerror(errno.ELOOP)
    envelope_schema_cases = {
        'S-ENVELOPE-STRING': {'schema_version': '1'},
        'S-ENVELOPE-TWO': {'schema_version': 2},
        'S-ENVELOPE-BOOL': {'schema_version': True},
        'S-ENVELOPE-MISSING': {},
        'S-ENVELOPE-SCHEMA': {'schema': 1},
    }
    for name, fault in (
        ('S-SHA-PREFIX', 'receipt digest mismatch'),
        ('S-ENVELOPE-DIGEST', 'receipt digest mismatch'),
        *((case, 'invalid envelope') for case in envelope_schema_cases),
        ('S-RECEIPT-MODE', 'receipt schema, mode or role mismatch'),
        ('S-POLICY-DIGEST', 'policy digest mismatch'),
        ('S-BANNER-PIN', 'banner pin mismatch'),
        ('S-RECEIPT-SYMLINK', 'task_route_extract.json: ' + symlink_error),
        ('S-RECEIPT-FIFO', 'expected regular file'),
        ('S-VERDICT-ERROR', 'error'),
        ('S-VERDICT-REFUSED', 'refused'),
        ('S-VERDICT-DRIFT', 'drift'),
        ('S-VERDICT-NOFAMILY', 'nofamily'),
        ('S-NODEST', 'invalid selection destination'),
        ('S-NOLAUNCH', "'launch'"),
        ('S-BAD-REQUESTED', 'invalid effort_requested'),
    ):
        f = sample(temp, name)
        launch(f, 'task')
        obj = receipt()
        if name == 'S-RECEIPT-MODE':
            obj['mode'] = 'status'
        elif name == 'S-POLICY-DIGEST':
            obj['policy']['sha256'] = OTHER
        elif name == 'S-BANNER-PIN':
            obj['shadow']['pinned']['effort'] = 'high'
        elif name == 'S-NODEST':
            obj['shadow']['would_select']['destination'] = 'codex/'
        elif name == 'S-NOLAUNCH':
            del obj['shadow']['would_select']['launch']
        elif name == 'S-BAD-REQUESTED':
            obj['effort_requested'] = 'turbo'
        path, digest = record(f, 'task', obj, fault if name.startswith('S-VERDICT-') else 'agree')
        wrong = ('1' if digest.startswith('0') else '0') + digest[1:]
        if name == 'S-SHA-PREFIX':
            state = f / 'state.md'
            state.write_text(state.read_text().replace('sha=' + digest[:12], 'sha=' + wrong[:12]))
        elif name == 'S-ENVELOPE-DIGEST' or name in envelope_schema_cases:
            envelope = f / 'task_renv_extract.json'
            data = json.loads(envelope.read_text())
            if name == 'S-ENVELOPE-DIGEST':
                data['receipt_sha256'] = wrong
            else:
                del data['schema_version']
                data.update(envelope_schema_cases[name])
            envelope.write_text(json.dumps(data))
        elif name == 'S-RECEIPT-SYMLINK':
            target = path.rename(f / 'valid.json')
            path.symlink_to(target)
        elif name == 'S-RECEIPT-FIFO':
            path.unlink()
            os.mkfifo(path)
        group = ('extract', POLICY, 'hold', 0, 0)
        note = f'  - {f}/task/codex: {fault}'
        blocks = {group: ['  - versions: none', note]} if name == 'S-POLICY-DIGEST' else None
        check(name, [f], [group], hold, [note + '\n'], blocks=blocks)

    f = sample(temp, 'S-BAD-PINNED-EFFORT')
    launch(f, 'task', ASTRA, RW, 'turbo')
    obj = override_receipt('impl-primary', pin=selection(model=ASTRA), sandbox=RW)
    obj['shadow']['pinned']['effort'] = 'turbo'
    record(f, 'task', obj)
    check(f.name, [f], [('impl-primary', POLICY, 'hold', 0, 0)], hold,
          [f'  - {f}/task/codex: invalid pinned effort\n'])

    for name, reason in (('S-PROBES-SYMLINK', symlink_error), ('S-PROBES-FIFO', 'expected regular file')):
        f = sample(temp, name)
        launch(f, 'task', workdir='/probe')
        record(f, 'task', receipt())
        launch(f, 'helper', SOL, RO, 'high')
        record(f, 'helper', receipt('plan-helper', 2, pin=selection(model=SOL, effort='high')))
        probe_map = f / 'probes.tsv'
        if name == 'S-PROBES-SYMLINK':
            target = temp / 'outside-probes.tsv'
            target.write_text('writeprobe\t/probe\n')
            probe_map.symlink_to(target)
        else:
            os.mkfifo(probe_map)
        groups = [(row, POLICY, 'hold', 0, 0) for row in ('extract', 'plan-helper')]
        check(name, [f], groups, (0, 2, 0, 0), [f'  - Preflight fault: probes.tsv: {reason}\n'])

    f = sample(temp, 'S-CLICHECK')
    for attempt in ('clicheck1', 'clicheck2'):
        launch(f, attempt, ledger=False)
    check(f.name, [f], [], empty, ['  - clicheck1/codex excluded\n', '  - clicheck2/codex excluded\n'])

    f = sample(temp, 'S-CLICHECK-SCREEN-LAYOUT')
    screens = []
    for attempt in ('clicheck1a', 'clicheck1b'):
        folder = f / 'clicheck' / attempt
        folder.mkdir(parents=True)
        launch(folder, attempt, ledger=False)
        screen = attempt + '_screen1'
        (f / f'{screen}_exit').write_text('0\n')
        screens.append(screen)

    # Run the same set through the parent exclusion pattern.
    source = (here / 'tier_route.py').read_text()
    current = r'(?:preflight[0-9]+|clicheck[0-9]+(?:[ab](?:_screen[0-9]+)?)?)'
    parent = r'(?:preflight[0-9]+|clicheck[0-9]+[ab]?)'
    assert source.count(current) == 1
    mutant = temp / 'tier_route_parent.py'
    mutant.write_text(source.replace(current, parent))
    result = subprocess.run([os.environ['CYCLE_PYTHON'], '-B', mutant, '0.26.0', '0.22.1 0.22.2', 'summary', f],
                            env=dict(os.environ, PYTHONPATH=str(here)),
                            capture_output=True, text=True, timeout=10, check=True)
    assert result.stdout.endswith(' unattributed=2\n')
    assert all(f'  - {screen}/codex unattributed\n' in result.stdout for screen in screens)
    check(f.name, [f], [], empty, [f'  - {screen}/codex excluded\n' for screen in screens])

    f = sample(temp, 'S-LEDGER-HASHLINE')
    append(f, '## note')
    launch(f, 'task', SOL, RO, 'high', ledger=True)
    (f / 'task_exit').unlink()
    record(f, 'task', receipt('plan-helper', pin=selection(model=SOL, effort='high')))
    check(f.name, [f], [('plan-helper', POLICY, 'short', 1, 1)], short)
