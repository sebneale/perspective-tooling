"""Exercise the shipped classifier against a synthetic set and Git history."""
import os
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE))
from track import resolve_row

root = Path(sys.argv[1])
folder = root / 'implementation-cycle' / 'set'
folder.mkdir(parents=True)
repo = root / 'repo'
repo.mkdir()
(folder / 'repos.tsv').write_text(f'# repository roots\n\nhub\t{repo}\nmember\t{root}/member\n')
context = folder / 'hub_context.md'
plan = root / 'planned'
triggers = root / 'triggers'
env = dict(os.environ, CYCLE_SCRATCH_ROOT=str(root))
python = sys.executable
DEFAULT = 'min=standard; quick=files:5,lines:120; standard=files:25,lines:800'
SPECIAL = ('architecture', 'migration', 'security', 'concurrency', 'statistics', 'acceptance')
cases = 0


def freeze(row=DEFAULT, error=None, extra=''):
    bindings, issue = resolve_row(row)
    assert issue == error, (row, issue, error)
    if row in (None, 'off'):
        assert not bindings
    else:
        assert len(bindings) == 8
        if error:
            assert bindings.pop('CYCLE_TRACK_MIN') == 'full' and not any(bindings.values())
            bindings['CYCLE_TRACK_MIN'] = 'full'
    context.write_text('CYCLE_TRACK_MIN=quick\n## Bindings\n'
                       f'CYCLE_SCRATCH_ROOT={root}\nCYCLE_PYTHON={python}\nCYCLE_HUB_ROOT={repo}\n'
                       + ''.join(f'{k}={v}\n' for k, v in bindings.items()) + extra)


def checklist(**overrides):
    values = dict.fromkeys((*SPECIAL, 'release', 'external'), 'no — absent')
    values.update(undo='cheap — reversible', items='1', repos='1')
    values.update(overrides)
    triggers.write_text(''.join(f'{k}: {v}\n' for k, v in values.items()))


def check(why='min', floor='standard', files=1, lines=1, route='default', args=None,
          extra=(), bad=False, environ=None):
    global cases
    mode = ['--planned', plan] if args is None else args
    run = subprocess.run([HERE / 'track.sh', 'classify', folder, *mode, '--triggers', triggers,
                          *extra], capture_output=True, env=env if environ is None else environ,
                         timeout=10)
    expected = (f'TRACK floor={floor} files={files} lines={lines} why={why} route={route}\n').encode()
    if bad:
        assert (run.returncode == 2 and run.stdout == b'' and run.stderr.startswith(b'ERROR ')
                and len(run.stderr.splitlines()) == 1), run
    else:
        assert (run.returncode, run.stdout, run.stderr) == (3 if route == 'hold' else 0,
                                                            expected, b''), (expected, run)
    cases += 1


def candidate(track, why, files=1, lines=1):
    global cases
    run = subprocess.run([HERE / 'track.sh', 'candidate', folder, '--planned', plan,
                          '--triggers', triggers], env=env, text=True, capture_output=True, timeout=10)
    expected = f'CANDIDATE track={track} files={files} lines={lines} why={why}\n'
    assert (run.returncode, run.stdout, run.stderr) == (0, expected, ''), (expected, run)
    cases += 1


def one(path='docs/status.md'):
    plan.write_text(f'M\t1\t{path}\n')


one()
checklist()
for row in (None, 'off'):
    freeze(row)
    check('no-row', 'full')
    candidate('full', 'no-row')
for row, error in [
    (DEFAULT.replace('min=standard', 'min=quick'), 'min=quick'), (DEFAULT + '; quick=x', 'quick=x'),
    (DEFAULT + '; typo=x', 'typo=x'), ('min=standard; quick=files:5,lines:120', 'standard'),
    (DEFAULT.replace('files:5', 'files:x'), 'quick=files:x,lines:120'), (DEFAULT.replace('120', '801'), 'quick=files:5,lines:801'),
    (DEFAULT + '; hold=../x', 'hold=../x'), (DEFAULT + '; collect=a,b', 'collect=a,b'),
    (DEFAULT + '; publish=a b', 'publish=a b'), (DEFAULT + '; full=/x', 'full=/x'),
    (DEFAULT + '; standard-paths=x|y', 'standard-paths=x|y')]:
    freeze(row, error)
    check('invalid-row', 'full')
    candidate('full', 'invalid-row')
for key, old, new in [('MIN', 'standard', 'quick'), ('HOLD', '', 'x,,y'),
                      ('QUICK', 'files:5,lines:120', 'files:26,lines:120')]:
    freeze()
    context.write_text(context.read_text().replace(f'CYCLE_TRACK_{key}={old}\n',
                                                  f'CYCLE_TRACK_{key}={new}\n'))
    check('invalid-row', 'full')
for before, after in [('CYCLE_TRACK_HOLD=\n', ''), ('CYCLE_TRACK_HOLD=', 'CYCLE_TRACK_UNKNOWN='),
                      ('CYCLE_TRACK_HOLD=', 'CYCLE_TRACK_HOLD=\nCYCLE_TRACK_HOLD=')]:
    freeze()
    context.write_text(context.read_text().replace(before, after))
    check('invalid-row', 'full')
freeze()
check()
check(extra=['--commissioned', 'quick'])
check(environ=dict(env, CYCLE_PYTHON=''))
check(extra=['--repo', 'member'])
check(extra=['--repo', 'unknown'], bad=True)
check(extra=['--commissioned', 'tiny'], bad=True)
check(extra=['--head', 'deadbeef'], bad=True)
check(environ=dict(env, CYCLE_SCRATCH_ROOT=str(repo)), bad=True)

for count, lines, why in [(5, 120, 'min'), (6, 120, 'min'), (5, 121, 'min'), (6, 121, 'min'), (25, 800, 'min'), (26, 800, 'files'),
                          (25, 801, 'lines'), (26, 801, 'files,lines')]:
    plan.write_text(''.join(f'A\t{lines if i == 0 else 0}\tfile{i}\n' for i in range(count)))
    check(why, 'standard' if why == 'min' else 'full', count, lines)
    if why == 'min':
        reasons = [key for key, hit in [('quick-files', count > 5), ('quick-lines', lines > 120)] if hit]
        candidate('standard' if reasons else 'quick', ','.join(reasons) or 'none', count, lines)
    else:
        candidate('full', why, count, lines)
one()
for key in (*SPECIAL, 'external', 'release', 'repos', 'undo', 'items'):
    value = '2' if key in ('items', 'repos') else 'expensive — costly' if key == 'undo' else 'yes — applies'
    checklist(**{key: value})
    standard = key in ('undo', 'items')
    why = 'trigger' if key in SPECIAL else key
    candidate('standard' if standard else 'full', why)
    check(('min,' if standard else '') + why, 'standard' if standard else 'full')
checklist()
for row, why, files, lines in [('A\tbin\tpic', 'min,binary', 1, 0),
                               ('R\t4\ta.md\tb.py', 'min,rename', 2, 4),
                               ('R\t4\ta.md\tb.md', 'min', 2, 4)]:
    plan.write_text(row)
    check(why, files=files, lines=lines)
    candidate('quick' if why == 'min' else 'standard', why.partition(',')[2] or 'none', files, lines)
for row in ['A\t0\t/x', 'R\t0\tx\t../y', 'C\t0\tx', 'M\t-1\tx',
            'A\t1\tx\nD\t2\tx', 'R\t1\tx', 'R\t1\tx\tx', 'A\t1\t']:
    plan.write_text(row)
    check(bad=True)
one()
base_checklist = triggers.read_text()
for invalid in [base_checklist + 'typo: no — reason\n', base_checklist + 'repos: 1\n',
                base_checklist.replace(' — absent', ' — '), base_checklist.replace('items: 1\n', ''),
                base_checklist.replace('cheap', 'low'), base_checklist.replace('repos: 1', 'repos: -1')]:
    triggers.write_text(invalid)
    check(bad=True)
checklist()
for floor in ('standard', 'full'):
    for publish, collect, route in [(True, True, 'collect'), (True, False, 'hold'), (False, True, 'default')]:
        freeze(DEFAULT.replace('min=standard', 'min=' + floor) + '; publish=ship/**; hold=**'
               + ('; collect=release/*' if collect else ''))
        one('ship/pkg' if publish else 'docs/status.md')
        check(floor=floor, route=route)
        candidate('quick', 'none')
patterns = ('plugins/cycles/hooks/**,**/hooks/**,**/gate.sh,**/checkpoint.sh,**/capture.sh,'
            '**/exact_capture.sh,scripts/capture-guard/**,**/validate_*,**/track.sh,**/track.py,'
            '**/rounds.sh,**/rounds.py,**/explicit_run.*,**/tier_route.*,**/run_configs.json,'
            'plugins/cycles/agents/**,packages/modelrouter/tools/release/**,packages/modelrouter/docs/import/**,'
            'packages/modelrouter/docs/governance/**,packages/modelrouter/tests/test_import_manifest.py')
freeze(DEFAULT + '; full=' + patterns + '; standard-paths=src/**/a?.py', extra=
       f'CYCLE_PROFILE={repo}/profile\nREAD_POLICY=policy/r\nWRITE_POLICY=policy/w\n'
       f'PROTECTED_ROOTS={repo}/outside/list\nCYCLE_BACKLOG_INDEX=.claude/cycle/index.md\n')
for path in ('plugins/cycles/hooks/pre', 'hooks/pre', 'd/hooks/pre', 'gate.sh', 'sub/checkpoint.sh',
             'capture.sh', 'a/b/exact_capture.sh', 'scripts/capture-guard/x', 'validate_tree',
             'track.sh', 'sub/track.py', 'rounds.sh', 'sub/rounds.py', 'explicit_run.py',
             'tier_route.sh', 'run_configs.json', 'plugins/cycles/agents/worker.md',
             'packages/modelrouter/tools/release/pkg', 'packages/modelrouter/docs/import/r.md',
             'packages/modelrouter/docs/governance/a.md', 'packages/modelrouter/tests/test_import_manifest.py',
             '.claude/cycle/HUB.md', '.claude/settings.json', '.claude/settings-team.json',
             'd/.claude-plugin/plugin.json', 'profile', 'policy/r', 'policy/w', 'outside/list'):
    one(path)
    check('full-path', 'full')
    candidate('full', 'full-path')
for path in ('.claude/cycle/next/x.md', 'docs/status.md', '.claude/cycle/index.md', 'gateXsh',
             'validate_x/deeper', 'src/a/.py'):
    one(path)
    check()
for path in ('src/a1.py', 'src/a/b/az.py'):
    one(path)
    check('min,standard-path')
    candidate('standard', 'standard-path')

for key in ('CYCLE_DOC_POLICY', 'SENSITIVE_POLICY', 'CYCLE_ROUTER_POLICY'):
    for value, why in [('policy/file', 'full-path'), ('none', 'min')]:
        freeze(extra=f'{key}={value}\n')
        one(value)
        check(why, 'full' if why == 'full-path' else 'standard')

# Fast-import supplies two immutable synthetic trees without touching the caller's index.
def history(before, after):
    records = bytearray()
    for n, tree in enumerate((before, after), 1):
        records.extend(f'commit refs/heads/case{cases}\nmark :{n}\ncommitter Fixture <f@example.invalid> 1 +0000\ndata 1\nx\n'.encode())
        if n == 2:
            records.extend(b'from :1\n')
        records.extend(b'deleteall\n')
        for path, data in tree.items():
            records.extend(f'M 100644 inline {path}\ndata {len(data)}\n'.encode() + data + b'\n')
        records.extend(b'\n')
    subprocess.run(['git', '-C', repo, 'fast-import', '--quiet'], input=records, check=True)
    def sha(ref):
        return subprocess.check_output(['git', '-C', repo, 'rev-parse', ref], text=True).strip()
    return ['--base', sha(f'case{cases}^'), '--head', sha(f'case{cases}')]


subprocess.run(['git', 'init', '-q', repo], check=True)
freeze()
for args in (history({}, {'fix.py': b'change\n'}), ['--planned', plan, '--commissioned', 'quick']):
    run = subprocess.run([HERE / 'track.sh', 'candidate', folder, *args, '--triggers', triggers],
                         capture_output=True, env=env, timeout=10)
    assert (run.returncode == 2 and run.stdout == b'' and run.stderr.startswith(b'ERROR ')
            and len(run.stderr.splitlines()) == 1), run
    cases += 1

for name, before, after, why in [
    ('plugin.json', b'{}\n', b'{"version": "1"}\n', 'release'),
    ('marketplace.json', b'  "version": "1"\n', b'', 'release'),
    ('package.json', b'', b'  "version": "1"\n', 'release'),
    ('pyproject.toml', b'', b'version = "1"\n', 'release'),
    ('pyproject.toml', b'', b'"version" = "1"\n', 'release'),
    ('pyproject.toml', b"'version' = '1'\n", b'', 'release'),
    ('pyproject.toml', b'', b'project.version = "1"\n', 'release'),
    ('pyproject.toml', b'', b'tool.poetry.version = "1"\n', 'release'),
    ('pyproject.toml', b'', b'project = {"version" = "1"}\r\n', 'release'),
    ('pyproject.toml', b'', b'foo = {version = "1"}\n', 'min'),
    ('pyproject.toml', b'', b'python-version = "1"\n', 'min'),
    ('_version.py', b'', b'__version__ = "1"\n', 'release'),
    ('__init__.py', b'__version__ = "1"\n', b'', 'release'),
    ('SKILL.md', b'---\nmetadata:\n  version: 1\n---\n', b'---\nmetadata:\n---\n', 'release'),
    ('SKILL.md', b'---\nname: X\n---\n', b'---\nname: X\n---\nversion: example\n', 'min')]:
    args = history({name: before}, {name: after})
    lines = 2 if name == 'plugin.json' else 1
    check(why, 'standard' if why == 'min' else 'full', lines=lines, args=args)
for key in ('project', 'tool.poetry'):
    for fields in ('version = "1"', 'name = "x", version = "1"'):
        data = f'{key} = {{{fields}}}\n'.encode()
        check('release', 'full', args=history({}, {'pyproject.toml': data}))
for line, why in [('"version": "1"', 'release'), ('metadata: {version: "1"}', 'release'),
                  ('metadata: {name: X, version: "1"}', 'release'),
                  ("metadata: {name: 'it''s, version: 9', version: '1'}", 'release'),
                  ("metadata: {name: 'it''s, version: 9'}", 'release'),
                  ("metadata: {name: it's, version: 1}", 'release'),
                  ('custom: {name: C#, "version": 1}', 'release'),
                  ("metadata: {nested: {x: 0}, 'version': 1}", 'release'),
                  ('metadata: {python-version: 3}', 'min'),
                  ('description: use it, version: any', 'min'),
                  ("metadata: {" + "'" * 5000, 'min'),
                  ('description: example version: "1"', 'min')]:
    skeleton = b'---\n---\n'
    data = f'---\n{line}\n---\n'.encode()
    check(why, 'standard' if why == 'min' else 'full',
          args=history({'SKILL.md': skeleton}, {'SKILL.md': data}))
for retained, why in [(8, 'min,rename'), (2, 'min')]:
    old = [f'old{i}\n' for i in range(10)]
    new = old[:retained] + [f'new{i}\n' for i in range(retained, 10)]
    check(why, files=2, lines=20, args=history({'old.py': ''.join(old).encode()},
                                               {'new.py': ''.join(new).encode()}))
check('files', 'full', files=26, lines=26,
      args=history({}, {f'f{i}': b'x\n' for i in range(26)}))
freeze(DEFAULT + '; publish=ship/**; collect=release/*')
check(route='collect', args=history({}, {'ship/pkg': b'x\n'}))
freeze()
# Keep attributes constant across both trees and active in the worktree.
attributes = b'*.py -diff\n*.json -diff\n*.bin diff\n'
(repo / '.gitattributes').write_bytes(attributes)
tree = {'.gitattributes': attributes}
for path, before, after, why, floor, lines in [
    ('big.py', b'', b'pass\n' * 900, 'lines', 'full', 900),
    ('package.json', b'{"version": "1"}\n', b'{"version": "2"}\n', 'release', 'full', 2),
    ('old.bin', b'x' * 7999 + b'\0\nsame\n', b'text\nsame\n', 'min,binary', 'standard', 0),
    ('late.bin', b'', b'x' * 8000 + b'\0\n', 'min', 'standard', 1)]:
    args = history({**tree, path: before}, {**tree, path: after})
    check(why, floor, lines=lines, args=args)
(repo / '.gitattributes').unlink()
args = history({}, {'big.py': b'pass\n' * 900})
info = repo / '.git/info/attributes'
info.write_text('*.py -diff\n')
check('lines', 'full', lines=900, args=args)
info.unlink()
global_attrs = root / 'attributes'
global_attrs.write_text('*.py -diff\n')
check('lines', 'full', lines=900, args=args, environ=dict(
    env, GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='core.attributesFile',
    GIT_CONFIG_VALUE_0=str(global_attrs)))
args = history({'old.py': b'source\n'}, {'new.py': b'source\n'})
check('min,rename', files=2, lines=2, args=args)
args = history({'old.md': b'text\n'}, {'new.md': b'text\n'})
check('min', files=2, lines=2, args=args)
args = history({}, {'pic': b'\0'})
check('min,binary', lines=0, args=args)
args = history({'old.py': b'code\n'}, {'café name.py': b'code\n', 'pic': b'\0'})
freeze(DEFAULT + '; standard-paths=café*.py')
check('min,standard-path,binary,rename', files=3, lines=2, args=args)
print(f'{cases} track cases passed')

template = (HERE.parents[1] / 'cycle-implement/reference/quick-record-template.md').read_text()
filled = template.replace('<64 hex SHA-256>', 'a' * 64)
for label, value in (('C', 'fixture'), ('status', 'complete'), ('criterion', 'Add example.md'),
                     (r'command, writing a pipe as `\|`', 'git diff --check'), ('capture path', 'capture.txt'),
                     ('Describe the outcome. No set writes this record in this release because quick is off.',
                      'Added example.md.'),
                     ('Prefix every commission line with > and a space. Put unquoted criterion lines below.',
                      'Create a one-line example.'),
                     ('Defaults and decisions.', 'None.'), ('Follow-ups or none.', 'None.'),
                     ('result', 'pass'), ('PR and linked issues', '#1')):
    filled = filled.replace(f'<{label}>', value)
record = root / 'record.md'


def check_record(body, why=None):
    record.write_text(body)
    run = subprocess.run([HERE / 'track.sh', 'record-check', record], capture_output=True,
                         text=True, env=dict(env, CYCLE_PYTHON=python), timeout=10)
    expected = 'RECORD ok' if why is None else f'RECORD fail why={why}'
    assert (run.returncode, run.stdout, run.stderr) == (3 if why else 0, expected + '\n', ''), (expected, run)


check_record(filled)
check_record(filled.replace('> Create a one-line example.', '> ## Scope\n> C3 appears in the commission.'))
check_record(filled.replace('git diff --check', r'git diff \| wc -l')
             .replace('capture.txt', r'capture\|diff.txt').replace('| pass', r'| pass \| no errors'))
parts = filled.split('\n## ')
for i in range(1, len(parts)):
    check_record('\n## '.join(parts[:i] + parts[i+1:]), 'section-missing')
    check_record('\n## '.join(parts[:i] + [parts[i]] + parts[i:]), 'section-repeated')
    check_record('\n## '.join(parts[:i] + [parts[i].splitlines()[0]] + parts[i+1:]), 'section-empty')
check_record('\n## '.join(parts[:1] + parts[2:3] + parts[1:2] + parts[3:]), 'section-order')
for before, after, why in (
    ('TRACK commissioned=quick floor=standard effective=standard', 'Standard track applies.', 'track'),
    ('C1: Add', 'C1: Another criterion\nC1: Add', 'criterion'),
    ('PR: #1', 'PR: #1\nPR: #2', 'pr'),
    ('## Audit', '## Extra', 'section-unknown'), ('# Quick record', '# Record', 'title'),
    ('Status: complete', 'Status:', 'status'), ('C1: Add', 'C1 Add', 'criterion'),
    ('floor=standard', 'floor=invalid', 'track'), ('1\t0', '9' * 100000 + 'x\t0', 'numstat'),
    ('numstat:', 'counts:', 'numstat'), ('name-status:\nM\texample.md', '', 'name-status'),
    ('M\texample', 'Z\texample', 'name-status'), ('C1 |', 'C2 |', 'verification'),
    ('git diff --check', 'git diff | wc -l', 'verification'),
    ('git diff --check', '', 'command'), ('capture.txt', '', 'capture'),
    ('a' * 64, 'a' * 63, 'sha256'), ('| pass', '| ', 'result'),
    ('C1: Add', 'C2: Extra\nC1: Add', 'verification-missing'), ('PR: #1', 'PR:', 'pr'),
    ('audit: none — the quick track is off in this release', 'audit: after merge — see the review record', 'audit'),
):
    assert before in filled
    check_record(filled.replace(before, after), why)
# Earlier bad evidence wins even when a later section is missing.
check_record(filled.replace('floor=standard', 'floor=?').split('## Audit')[0], 'track')
record.write_bytes(b'\xff')
for args, interpreter in (([record], python), ([], python), ([record, record], python), ([root / 'missing'], python),
                          ([record], ''), ([record], '/bin/false')):
    run = subprocess.run([HERE / 'track.sh', 'record-check', *args], capture_output=True,
                         env=dict(env, CYCLE_PYTHON=interpreter), timeout=10)
    assert run.returncode == 2 and not run.stdout and len(run.stderr.splitlines()) == 1 and run.stderr.startswith(b'ERROR ')
print('Record cases passed')
