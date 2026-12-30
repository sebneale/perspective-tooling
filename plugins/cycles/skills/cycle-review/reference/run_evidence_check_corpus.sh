#!/usr/bin/env bash
# All Git objects, rendered shell commands and pack mutations are synthetic.
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
for key in ${!GIT_@}; do unset "$key"; done
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
export GIT_AUTHOR_NAME=Fixture GIT_COMMITTER_NAME=Fixture
export GIT_AUTHOR_EMAIL=fixture@example.invalid GIT_COMMITTER_EMAIL=fixture@example.invalid
export GIT_AUTHOR_DATE=2001-01-01T00:00:00Z
export GIT_COMMITTER_DATE=$GIT_AUTHOR_DATE
tmp=$(mktemp -d "${CYCLE_CORPUS_TMP:-${TMPDIR:-/tmp}}/ec.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
"$CYCLE_PYTHON" -B - "$here/evidence_check.sh" "$tmp" <<'PY'
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

checker = sys.argv[1]
root = Path(sys.argv[2]).resolve()
assert not any(root.iterdir())
os.chdir(root)
real_git = shutil.which('git')
count = 0


def run(argv, env=None, ok=True):
    p = subprocess.run(argv, capture_output=True, stdin=subprocess.DEVNULL,
                       env={**os.environ, **(env or {})})
    if ok and p.returncode:
        raise AssertionError((argv, p.returncode, p.stderr))
    return p


def init(bare=False):
    target = Path(tempfile.mkdtemp(prefix='bare-' if bare else 'tree ', dir=root))
    assert not any(target.iterdir())
    run([real_git, 'init', *(['--bare'] if bare else []), target])
    for args in (['--absolute-git-dir'], ['--git-path', 'objects'], ['--git-path', 'index']):
        path = run([real_git, '-C', target, 'rev-parse', *args]).stdout.rstrip(b'\n')
        resolved = (target / os.fsdecode(path)).resolve()
        assert resolved == target or target in resolved.parents
    return target


repo = init()
alternate = init()
bare = init(True)


def git(*args):
    return run([real_git, '-C', repo, *args]).stdout


def put(name, data):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def commit(msg):
    git('add', '-A')
    git('commit', '-m', msg)
    return git('rev-parse', 'HEAD').decode().strip()


marker = root / 'touched'
touch = f'$(touch {marker})'
for name, data in {
        'a.md': b'symbol\n', 'b.md': b'symbol\n', 'source.c': b'sourcehit\n',
        'version.md': b'9.9.9\n', 'regex.md': b'9x9y9\n', 'secret/hidden.md': b'symbol\n',
        'literal': (touch + "\ncan't\n").encode(), 'old-name': b'rename payload\n',
        'delete': b'delete me\n', 'bad-blob': b'unreadable_only both_paths\n',
        'good-blob': b'both_paths\n', 'edit.md': b'before\n'}.items():
    put(name, data)
weird = ['we`ird name.md', 'qu"ote.md', 'tab\there.md', 'é.md', os.fsdecode(b'a\xff.md')]
for name in weird:
    put(name, b'oddname\n')
for i in range(205):
    put(f'large/{i:03}.md', b'lots\n')
base = commit('base')
put('edit.md', b'changedhit\n')
head = commit('edit')
git('update-ref', 'refs/heads/fixture', head)
run([real_git, '-C', bare, 'fetch', str(repo), 'refs/heads/fixture:refs/heads/fixture'])
specs = ['.', ':(exclude)secret/']
opts = ['--no-literal-pathspecs', '--no-lazy-fetch', '--no-replace-objects',
        '-c', 'core.quotePath=true']


def frozen(patterns=('symbol', ('fixed', '9.9.9'), 'absent_symbol'), **kwargs):
    searches = []
    for i, p in enumerate(patterns, 1):
        mode, pattern = ('regex', p) if isinstance(p, str) else p
        searches.append(dict(id=f'M{i}', mode=mode, pattern=pattern))
    return dict(dict(version=1, purpose='standalone', repo_path=str(repo), head_sha=head,
                     pathspecs=specs, searches=searches,
                     no_search_reason=None if searches else 'no changed symbol'), **kwargs)


def q(s):
    return "'" + s.replace("'", "'\\''") + "'"


def rendered(d):
    paths = ' '.join(map(q, d['pathspecs']))
    values = [paths if d['repo_path'] else 'none — searched path excluded']
    for s in d['searches']:
        dest = d['repo_path']
        if not re.fullmatch(r'[A-Za-z0-9_@%+=:,./-]+', dest):
            dest = q(dest)
        p = ('-F -e ' if s['mode'] == 'fixed' else '') + q(s['pattern'])
        values.append(f"{s['id']}: git -C {dest} {' '.join(opts)} grep -l {p} {d['head_sha']} -- {paths}")
    return values if d['searches'] else [*values, 'none — ' + d['no_search_reason']]


def brief(d):
    paths, *cmds = rendered(d)
    field = '  - Exact command(s):'
    if d['searches']:
        body = [field, *['    ' + c for c in cmds]]
    else:
        body = [field + ' ' + cmds[0]]
    return '\n'.join([f"- PR: fixture — head {d['head_sha']}, base fixture @ {base}, merge base {d.get('merge_base', base)}",
                      f"- Local objects: {d['repo_path']} (fetched; fixture)", '- Sol mention search:',
                      '  - Exclusion pathspecs: ' + paths, *body, '- Output: fixture', '']).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Pack:
    def __init__(self, d):
        self.d = d
        self.commands = rendered(d)[1:]
        self.blocks = []
        self.outputs = []
        self.files = []
        self.changed = ['none']
        self.gaps = []
        self.mentions = ['none'] if d['searches'] else ['none — no mention search ran: ' + d['no_search_reason']]
        for s, line in zip(d['searches'], self.commands):
            p = run(shlex.split(line.split(': ', 1)[1]), ok=False)
            assert p.returncode in (0, 1) and not p.stderr
            output = p.stdout.decode().splitlines()
            self.outputs.append(output)
            self.blocks.append(self.block(s['id'], line, p.returncode,
                                          'empty' if p.returncode else 'complete', output))

    @staticmethod
    def block(label, cmd, rc, form, lines):
        body = [f'### {label}', 'command: ' + cmd.split(': ', 1)[1], f'exit: {rc}', 'output: ' + form]
        if form not in ('error', 'empty'):
            body.extend(['~~~~', *lines, '~~~~'])
        return '\n'.join(body)

    def change(self, i, rc, form, lines):
        self.blocks[i] = self.block(f'M{i+1}', self.commands[i], rc, form, lines)

    def data(self):
        return ('\n'.join(['## Files', *['- ' + f for f in self.files],
                           '## Docs touched', '### Changed', *['- ' + p for p in self.changed],
                           *self.blocks, '### Mentions', *['- ' + p for p in self.mentions],
                           '## Gaps', *['- ' + p for p in self.gaps]]) + '\n').encode()


def invoke(mode, d, args, env=None, raw_json=None):
    (root / 'input').write_text(json.dumps(d) if raw_json is None else raw_json)
    return run([checker, mode, root / 'input', *args], env, ok=False)


def result(p, code, line, label):
    assert (p.returncode, p.stdout, p.stderr) == (code, (line + '\n').encode(), b''), (
        label, line, p.returncode, p.stdout, p.stderr)


def case(label, pack, *, d=None, data=None, binding=None, env=None, error=None, out=None,
         match=None, diff='-', missing='-', extra='-', unfrozen='-', malformed='-', trunc='-',
         mentions=0, hd=0, hr=0, unlisted=0, hashes='off', raw_json=None, pack_name='pack'):
    global count
    d = pack.d if d is None else d
    if out is None:
        out = root / f'out-{count}'
    (root / 'pack').write_bytes(pack.data() if data is None else data)
    args = ['--pack', root / pack_name, '--out', out]
    if binding is not None:
        (root / 'brief').write_bytes(binding)
        args.extend(['--brief', root / 'brief'])
    p = invoke('check', d, args, env, raw_json)
    if error:
        result(p, 2, 'ERROR ' + error, label)
        if error.startswith('input:'):
            assert not out.exists(), label
    else:
        assert (out / 'SHA256SUMS').is_file(), (label, p.stdout, p.stderr)
        index_data = b''.join(f'{sha(f.read_bytes())}  {f.name}\n'.encode() for f in sorted(out.iterdir())
                              if f.name != 'SHA256SUMS')
        assert (out / 'SHA256SUMS').read_bytes() == index_data
        assert (out / 'hashes.tsv').exists() == (hashes != 'off')
        assert (out / 'commands.txt').read_bytes() == ('\n'.join(rendered(d)) + '\n').encode()
        n = len(d['searches'])
        tail = (f"unlisted={unlisted} hashes={hashes} brief={'ok' if binding is not None else 'skipped'} "
                f'index={sha(index_data)[:12]}')
        if match is None:
            result(p, 0, f'PASS searches={n} truncated={trunc} {tail}', label)
        else:
            result(p, 1, f'SUPPLEMENT searches={n} match={match} diff={diff} missing={missing} '
                   f'extra={extra} not-frozen={unfrozen} malformed={malformed} truncated={trunc} '
                   f'mentions={mentions} hash-diff={hd} hash-rows={hr} {tail}', label)
    count += 1
    return out


standard = Pack(frozen())
standard.mentions = ['M1: a.md', 'M1: b.md', 'M2: version.md']
standard.files = ['M 1 1 supervisor edit.md']
case('E01', standard)
review = dict(standard.d, purpose='review', merge_base=base)
case('E01.review', standard, d=review, binding=brief(review), hashes=1)
p = copy.deepcopy(standard)
p.mentions = ['none']
p.change(0, 0, 'complete', sum(p.outputs, []))
p.blocks = p.blocks[:1]
case('E02', p, match=0, diff='M1', missing='M2,M3', unlisted=3)
regex = Pack(frozen(['9.9.9'])).outputs[0]
for frozen_cmd in (False, True):
    p = copy.deepcopy(standard)
    p.change(1, 0, 'complete', regex)
    if not frozen_cmd:
        p.blocks[1] = p.blocks[1].replace(' -F -e ', ' ')
    case('E03b' if frozen_cmd else 'E03', p, match=2, diff='M2' if frozen_cmd else '-',
         unfrozen='-' if frozen_cmd else 'M2')
empty = Pack(frozen(['absent_symbol']))
case('E04', empty)
p = Pack(frozen(['symbol']))
p.change(0, 1, 'empty', [])
case('E04b', p, match=0, diff='M1', unlisted=2)
p = copy.deepcopy(empty)
p.change(0, 0, 'complete', standard.outputs[0])
case('E04c', p, match=0, diff='M1')
large = Pack(frozen(['lots']))
for label, qsize, total, rc, gap, expected in (
        ('E05', 200, '205', 0, True, 'ok'), ('E05b', 200, '205', 0, True, 'swap'),
        ('E05c', 12, 'unknown', 0, True, 'ok'), ('E05d', 205, None, 0, True, 'diff'),
        ('E05e', 201, 'unknown', 0, True, 'diff'), ('E05f', 200, '205', 0, False, 'bad'),
        ('E05g', 12, 'unknown', 0, False, 'bad'), ('E05h', 200, '205', 1, True, 'diff')):
    p = copy.deepcopy(large)
    lines = p.outputs[0][:qsize]
    if expected == 'swap':
        lines.reverse()
    p.change(0, rc, 'complete' if total is None else f'first {qsize} of {total}', lines)
    p.gaps = ['M1: remainder'] if gap else []
    case(label, p, match=None if expected == 'ok' else 0,
         trunc='M1' if expected == 'ok' else '-', malformed='M1' if expected == 'bad' else '-',
         diff='M1' if expected in ('swap', 'diff') else '-', unlisted=205)
p = copy.deepcopy(standard)
p.blocks.pop()
case('E06', p, match=2, missing='M3')
p.blocks.append(standard.blocks[2])
p.blocks.append(p.blocks[2].replace('### M3', '### M9'))
case('E07', p, match=3, extra='M9')

digits = '1' * 5000
for label, rc, form in [('exit', digits, 'complete'), ('first', 0, f'first {digits} of unknown')]:
    p = copy.deepcopy(standard)
    p.change(0, rc, form, p.outputs[0])
    p.gaps = ['M1: remainder']
    case('E11.digits-' + label, p, match=2, malformed='M1')
p = copy.deepcopy(standard)
p.blocks.append('### M' + digits)
case('E07.long', p, match=3, extra='M' + digits)
p = copy.deepcopy(standard)
p.blocks.extend(['### M10', '### M9'])
case('E07.order', p, match=3, extra='M9,M10')

p = Pack(frozen(['changedhit'], merge_base=base))
p.files = ['M 1 1 ' + '0'*64 + ' edit.md']
case('E08', p, match=1, hd=1, hashes=1)
p.files = list(standard.files)
o = case('E08b', p, hashes=1)
independent = run(['bash', '-o', 'pipefail', '-c',
                   'git -C "$1" cat-file blob "$2:edit.md" | sha256sum', '_', repo, head]).stdout[:64]
assert (o / 'hashes.tsv').read_bytes() == b'M\t' + independent + b'\tedit.md\n'

def add_link(oid):
    git('update-index', '--add', '--cacheinfo', f'160000,{oid},sub')
    git('commit', '-m', 'gitlink')
    return git('rev-parse', 'HEAD').decode().strip()


link_base = add_link('1'*40)
link_head = add_link('2'*40)
p = Pack(frozen([], head_sha=link_head, merge_base=link_base))
p.files = ['M 0 0 none sub']
o = case('E08c', p, hashes=1)
assert (o / 'hashes.tsv').read_bytes() == b'M\tnone\tsub\n'
p.files = ['M 0 0 supervisor sub']
case('E08c.marker', p, match=0, hr=1, hashes=1)
git('reset', '--hard', head)
(repo / 'old-name').rename(repo / 'secret/old-name')
excluded_head = commit('rename into excluded path')
p = Pack(frozen([], head_sha=excluded_head, merge_base=head))
p.files = ['R100 0 0 excluded secret/old-name']
case('E08.excluded-rename', p, match=0, hr=1, hashes=1)
git('reset', '--hard', head)
(repo / 'delete').unlink()
put('empty', b'')
h = commit('delete and empty')
p = Pack(frozen([], head_sha=h, merge_base=head))
p.files = ['D 0 1 none delete', 'A 0 0 supervisor empty']
o = case('E08d', p, hashes=2)
assert (o / 'hashes.tsv').read_bytes() == b'D\tnone\tdelete\nA\t' + sha(b'').encode() + b'\tempty\n'
git('reset', '--hard', head)
put('edit.md', b'new bytes\n')
h = commit('edit again')
indices = []
for target in (head, h):
    p = Pack(frozen(['absent_symbol'], head_sha=target, merge_base=base))
    p.files = list(standard.files)
    o = case('E08e', p, hashes=1)
    indices.append((sha((o / 'SHA256SUMS').read_bytes())[:12], sha((o / 'hashes.tsv').read_bytes())))
assert all(x != y for x, y in zip(*indices))

p = Pack(frozen(['changedhit'], merge_base=base))
p.files = list(standard.files)
original = git('rev-parse', head + ':edit.md').decode().strip()
git('replace', original, git('rev-parse', h + ':edit.md').decode().strip())


def shell_line(d, i=0, env=None, prologue=''):
    rendered_output = invoke('render', d, [])
    assert rendered_output.stdout.decode().splitlines() == rendered(d)
    cmd = rendered_output.stdout.decode().splitlines()[i+1].split(': ', 1)[1]
    return run(['bash', '-c', prologue + cmd], env, ok=False)


o = case('E08g', p, hashes=1)
assert independent in (o / 'hashes.tsv').read_bytes()
assert shell_line(p.d).stdout == (o / 'M1.out').read_bytes() != b''
git('replace', '-d', original)

# Record any Git subprocess before delegating to the fixture's real executable.
shim = root / 'bin'
shim.mkdir()
log = root / 'calls'
(shim / 'git').write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\nexec "$REAL" "$@"\n')
(shim / 'git').chmod(0o755)
audit = dict(PATH=str(shim) + ':' + os.environ['PATH'], CALLS=str(log), REAL=real_git)


def early(label, p, reason, **kw):
    log.write_bytes(b'')
    o = case(label, p, env=audit, error='input: ' + reason, **kw)
    assert not log.read_bytes()
    return o


early('E08f', standard, 'merge base', d=dict(review, merge_base=head), binding=brief(review))
p = copy.deepcopy(standard)
p.change(0, 0, 'complete', list(reversed(p.outputs[0])))
case('E09', p, match=2, diff='M1')

git('mv', 'old-name', 'new\tname')
put('new\nfile', b'new payload\n')
h2 = commit('rename')
p = Pack(frozen(['oddname'], head_sha=h2, merge_base=h))
p.files = ['R100 0 0 supervisor "new\\tname"', 'A 1 0 supervisor "new\\nfile"']
p.mentions = ['M1: ' + l.split(':', 1)[1] for l in p.outputs[0]]
names = {'we`ird name.md', '"qu\\"ote.md"', '"tab\\there.md"', '"\\303\\251.md"', '"a\\377.md"'}
assert set(p.outputs[0]) == {h2 + ':' + n for n in names}
for setting in ('true', 'false'):
    git('config', 'core.quotePath', setting)
    o = case('E10.' + setting, p, hashes=2)
    assert set((o / 'mention-paths.tsv').read_bytes().splitlines()) == {
        b'listed\tunchanged\tM1\t' + name.encode() for name in names}
    table = (o / 'hashes.tsv').read_bytes()
    assert b'\t"new\\tname"\n' in table and b'\t"new\\nfile"\n' in table
o = case('E10b', p, hashes=2)
assert shell_line(p.d).stdout == (o / 'M1.out').read_bytes()
p.blocks[0] = p.blocks[0].replace('"\\303\\251.md"', 'é.md')
case('E10.raw', p, match=0, diff='M1', hashes=2)

for label, block in [('fence', standard.blocks[0].rsplit('\n~~~~', 1)[0]),
                     ('exit', standard.blocks[0].replace('exit: 0\n', '')),
                     ('duplicate', standard.blocks[0] + '\n' + standard.blocks[0]),
                     ('prose', standard.blocks[0].replace('\n~~~~\n', '\n~~~~\nprose\n'))]:
    p = copy.deepcopy(standard)
    p.mentions = ['none']
    p.blocks[0] = block
    case('E11.' + label, p, match=2, malformed='M1', unlisted=3)
p = copy.deepcopy(standard)
p.blocks[:2] = reversed(p.blocks[:2])
case('E11b', p, match=2, malformed='M1')
p = copy.deepcopy(standard)
p.blocks.insert(1, '### M9')
case('E11c', p, match=3, extra='M9')
for changed in (['none', 'a.md'], ['none', 'none'], []):
    p = copy.deepcopy(standard)
    p.changed = changed
    case('E11d.changed', p, match=3, malformed='pack')
for field in (b'### Changed', b'### Mentions'):
    case('E11d.repeat', standard, data=standard.data().replace(field, field+b'\n'+field),
         match=3, malformed='pack')

for patch, reason in ((dict(searches=[dict(id='M1', mode='regex', pattern='-x')]), 'pattern'),
                      (dict(pathspecs=['bad']), 'pathspecs'),
                      (dict(searches=[dict(id='M1', mode='fixed', pattern='x\ny')]), 'pattern'),
                      (dict(head_sha='bad'), 'head sha'), (dict(unknown=True), 'unknown key'),
                      (dict(purpose='review'), 'merge base')):
    early('E12.' + reason, standard, reason, d=dict(standard.d, **patch))
early('E12.mixed', standard, 'merge base', d=dict(standard.d, merge_base='a' * 64))
for label, patch, reason in (('head', dict(head_sha='1' * 40), 'head sha'),
                             ('base', dict(merge_base='1' * 40), 'merge base')):
    case('E12.unknown-' + label, standard, d=dict(standard.d, **patch), error='git: ' + reason)
for label, dest in (('E12b', repo / 'large'), ('E12e', bare / 'objects'), ('E12.gitdir', repo / '.git')):
    log.write_bytes(b'')
    o = case(label, standard, d=dict(standard.d, repo_path=str(dest)), env=audit,
             error='input: not a tree top')
    assert b'grep' not in log.read_bytes() and not list(o.glob('M*.out'))
p = Pack(frozen(repo_path=str(bare)))
case('E12e.root', p, unlisted=3)
zero = frozen([], purpose='review', merge_base=base, repo_path=None, no_search_reason='searched path excluded')
p = Pack(zero)
log.write_bytes(b'')
o = case('E12c', p, env=audit, binding=brief(zero))
assert not log.read_bytes()
assert sha((o / 'SHA256SUMS').read_bytes())[:12] == '5cbfd51602d2'
eligible = dict(zero, repo_path=str(repo))
p.files = list(standard.files)
case('E12d', p, d=eligible, binding=brief(eligible), hashes=1)
for patch in (dict(head_sha=base), dict(repo_path=str(bare))):
    early('E12f', standard, 'brief binding', d=dict(review, **patch), binding=brief(review))
early('E12g', p, 'brief drift', d=eligible,
      binding=brief(eligible).replace(rendered(eligible)[0].encode(), 'none — searched path excluded'.encode()))
p = Pack(frozen([('fixed', touch), ('fixed', "can't")]))
o = case('E13', p, unlisted=1)
assert not marker.exists()
for sample in (standard, p):
    o = case('E14', sample, unlisted=1 if sample is p else 0)
    for i, output in enumerate(sample.outputs):
        shell = shell_line(sample.d, i)
        assert shell.returncode == (0 if output else 1) and not shell.stderr
        assert shell.stdout == (o / f'M{i+1}.out').read_bytes()
assert not marker.exists()
exists = root / 'exists'
exists.mkdir()
log.write_bytes(b'')
case('E15', standard, out=exists, error='out: exists', env=audit)
assert not any(exists.iterdir()) and not log.read_bytes()

for label, env in [('E16', {}), ('E16b', dict(GIT_LITERAL_PATHSPECS='1')),
                   ('E16c', dict(GIT_DIR=str(alternate / '.git'),
                                 GIT_OBJECT_DIRECTORY=str(alternate / '.git/objects')))]:
    o = case(label, standard, d=review, binding=brief(review), env=env, hashes=1)
    assert all(b'secret/hidden.md' not in f.read_bytes() for f in o.iterdir())
    if label == 'E16b':
        assert shell_line(review, prologue='export GIT_LITERAL_PATHSPECS=1\n').stdout == (o / 'M1.out').read_bytes()

good = brief(review)
first, second, third = [('    ' + c + '\n').encode() for c in rendered(review)[1:]]
(root / 'brief').write_bytes(good)
result(invoke('render', review, ['--brief', root / 'brief'], audit), 0, 'BRIEF ok', 'E17.ok')
for label, changed, pos in (
        ('missing', good.replace(second, b''), 3),
        ('extra', good.replace(third, third + third.replace(b'M3:', b'M4:')), 5),
        ('duplicate', good.replace(first, first*2), 3),
        ('reordered', good.replace(first+second, second+first), 2),
        ('misplaced', good.replace(third, b'') + third, 4),
        ('paths', good.replace(b"specs: '.'", b"specs: 'x'"), 1)):
    early('E17.' + label, standard, 'brief drift', d=review, binding=changed)
    result(invoke('render', review, ['--brief', root / 'brief'], audit), 1,
           f'BRIEF drift: line {pos}', label)
    assert not log.read_bytes()

p = copy.deepcopy(standard)
p.mentions[0] = 'M2: a.md'
case('E18', p, match=3, mentions=1)
p.mentions = standard.mentions + ['M1: absent.md']
o = case('E18e', p, match=3, mentions=1)
assert b'listed\tunchanged\t-\tabsent.md\n' in (o / 'mention-paths.tsv').read_bytes()
p = copy.deepcopy(large)
p.change(0, 0, 'first 200 of 205', p.outputs[0][:200])
p.mentions = ['M1: ' + p.outputs[0][200].split(':', 1)[1]]
p.gaps = ['M1: remainder']
case('E18f', p, match=0, mentions=1, trunc='M1', unlisted=204)
p = Pack(frozen(['changedhit'], merge_base=base))
p.changed = ['edit.md']
p.files = list(standard.files)
o = case('E18d', p, hashes=1)
assert (o / 'mention-paths.tsv').read_bytes() == b'unlisted\tchanged\tM1\tedit.md\n'
p.mentions = ['M1: edit.md']
case('E18b', p, match=1, mentions=1, hashes=1)
p = Pack(frozen(['sourcehit']))
p.mentions = ['M1: source.c']
o = case('E18c', p)
assert (o / 'mention-paths.tsv').read_bytes() == b'listed\tunchanged\tM1\tsource.c\n'

p = Pack(frozen([], purpose='review', merge_base=base))
p.files = list(standard.files)
b = brief(p.d)
case('E19', p, binding=b, hashes=1)
p.blocks.append(standard.blocks[0])
case('E19.extra', p, binding=b, match=0, extra='M1', hashes=1)
p.blocks.clear()
p.mentions = ['none — no mention search ran: candidate checkout not verified']
case('E19.reason', p, binding=b, match=0, malformed='pack', hashes=1)
p = Pack(frozen(['absent_symbol'], purpose='review', merge_base=base))
p.files = list(standard.files)
case('E19.empty', p, binding=brief(p.d), hashes=1)
p.mentions.append('M1: absent.md')
case('E19.mixed', p, binding=brief(p.d), match=1, malformed='pack', mentions=1, hashes=1)
p = Pack(frozen(['absent_symbol']*65))
assert invoke('render', p.d, []).stdout.decode().splitlines() == rendered(p.d)
case('E20', p)

def remove_blob(oid):
    obj = repo / '.git/objects' / oid[:2] / oid[2:]
    saved = obj.read_bytes()
    obj.unlink()
    return obj, saved


# Give grep exactly one unreadable candidate or that candidate plus a readable one.
for name in ('bad-blob', 'good-blob'):
    (alternate / name).write_bytes((repo / name).read_bytes())
run([real_git, '-C', alternate, 'add', '-A'])
run([real_git, '-C', alternate, 'commit', '-m', 'two candidates'])
target = run([real_git, '-C', alternate, 'rev-parse', 'HEAD']).stdout.decode().strip()
target_args = dict(repo_path=str(alternate), head_sha=target)
one = Pack(frozen(['unreadable_only'], pathspecs=['.', ':(exclude)good-blob'], **target_args))
two = Pack(frozen(['both_paths'], **target_args))
oid = run([real_git, '-C', alternate, 'rev-parse', 'HEAD:bad-blob']).stdout.decode().strip()
(alternate / '.git/objects' / oid[:2] / oid[2:]).unlink()
for label, p, rc, lines in [('E21', one, 1, []), ('E21b', two, 0, [target + ':good-blob'])]:
    o = case(label, p, error='rerun: RERUN-ERROR M1')
    assert (o / 'M1.err').read_bytes() and (o / 'M1.out').read_text().splitlines() == lines
    cells = (o / 'rerun.tsv').read_text().rstrip().split('\t')
    assert cells == ['M1', 'regex', str(rc), str(len(lines)), sha((o / 'M1.out').read_bytes()), 'RERUN-ERROR']
    assert sorted(f.name for f in o.iterdir()) == ['M1.err', 'M1.out', 'SHA256SUMS', 'commands.txt', 'rerun.tsv']

p = Pack(frozen([], merge_base=base))
search = frozen(['changedhit'])
obj, saved = remove_blob(original)
git('config', 'core.repositoryformatversion', '1')
git('config', 'extensions.partialClone', 'fixture')
git('config', 'remote.fixture.promisor', 'true')
git('config', 'remote.fixture.url', str(root / 'nonexistent'))
trace = root / 'trace'
config = root / 'trace-config'
config.write_text('[trace2]\n\teventTarget = ' + str(trace) + '\n')
env = dict(GIT_CONFIG_GLOBAL=str(config))
o = case('E08h', p, env=env, error='git: blob')
assert not (o / 'hashes.tsv').exists() and (o / 'SHA256SUMS').exists()
shell = shell_line(search, env=env)
assert shell.returncode == 1 and not shell.stdout and shell.stderr
events = [json.loads(l) for l in trace.read_text().splitlines()]
assert any(e.get('name') == 'cat-file' for e in events)
assert any(e.get('name') == 'grep' for e in events)
assert not any(e.get('name') == 'fetch' or 'fetch' in e.get('argv', []) for e in events)
obj.write_bytes(saved)

# Pin comparisons whose result depends on the scope of a D4 rule.
case('E01.standalone-brief', standard, binding=brief(standard.d))
p = Pack(frozen([], merge_base=base, repo_path=str(repo / 'large')))
case('E12b.zero', p)
p = Pack(frozen([], merge_base=head))
case('E08d.empty-inventory', p, hashes=0)
p = Pack(frozen([], merge_base=base))
p.files = ['M 1 1 excluded edit.md', 'A 1 0 excluded secret/hidden.md']
case('E08.rows', p, hashes=1, match=0, hr=1)
p.files = ['M 1 1 none edit.md', 'A 1 0 supervisor not-changed.md']
case('E08.rows-markers', p, hashes=1, match=0, hr=2)
p.files = []
case('E08.rows-missing', p, hashes=1, match=0, hr=1)
case('E18.multiple-ids', standard, match=3, mentions=1, data=standard.data().replace(
    b'- M1: a.md', b'- M1,M2: a.md'))
early('E12.review-brief', standard, 'brief required', d=review)
case('E12.invalid-json', standard, raw_json='{', error='input: invalid data')
case('E12.missing-pack', standard, pack_name='missing-pack', error='input: file access')
case('E11d.layered', standard, data=standard.data().replace(b'### Changed', b'### Changed\n### Changed')
     .replace(b'exit: 0', b'exit: wrong', 1), match=2, malformed='pack', mentions=2)
case('E11.heading-in-code', standard,
     data=b'## Summary\n```text\n## Docs touched\n```\n' + standard.data())

# The checker must save all re-runs even if the first already failed.
(shim / 'git').write_text('''#!/bin/sh
case " $* " in
    *" grep -l symbol "*) printf 'bad-prefix\\n'; exit 0 ;;
    *" grep -l -F -e 9.9.9 "*) if [ -n "$FAIL_SECOND" ]; then exit 3; fi ;;
esac
exec "$REAL" "$@"
''')
for fail_second, reason in [('', 'RERUN-UNPARSEABLE M1'), ('1', 'RERUN-ERROR M2')]:
    o = case('E21.mixed', standard, env=dict(audit, FAIL_SECOND=fail_second),
             error='rerun: ' + reason)
    assert [l.split('\t')[-1] for l in (o / 'rerun.tsv').read_text().splitlines()] == [
        'RERUN-UNPARSEABLE', 'RERUN-ERROR' if fail_second else '-', '-']
    assert not (o / 'mention-paths.tsv').exists() and not (o / 'hashes.tsv').exists()
for value in ({}, {'CYCLE_PYTHON': ''}):
    env = {key: text for key, text in os.environ.items() if key != 'CYCLE_PYTHON'} | value
    p = subprocess.run([checker, 'render', 'none'], env=env, capture_output=True, text=True)
    assert (p.returncode, p.stdout, p.stderr) == (
        2, 'ERROR input: set CYCLE_PYTHON to the profile Python\n', ''), p
    count += 1
print(f'EVIDENCE-CHECK GREEN {count} cases')
PY
