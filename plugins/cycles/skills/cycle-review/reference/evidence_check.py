#!/usr/bin/env python3
"""Compare a frozen Sol pack against independent object-based Git reads."""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


OPTIONS = ['--no-literal-pathspecs', '--no-lazy-fetch', '--no-replace-objects',
           '-c', 'core.quotePath=true']
STOP = ('searched path excluded', 'searched path not a tree top',
        'candidate checkout not verified', 'no changed symbol')
ENV = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') or
       k in ('GIT_CONFIG_GLOBAL', 'GIT_CONFIG_SYSTEM', 'GIT_CONFIG_NOSYSTEM')}
ENV.update(GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1')


class Fault(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Fault('input: ' + reason)


def string(value):
    return isinstance(value, str) and not re.search(r'[\n\x00\ud800-\udfff]', value)


def keys(obj, required, optional=()):
    require(isinstance(obj, dict), 'object')
    require(not obj.keys() - set(required) - set(optional), 'unknown key')
    for key in required:
        require(key in obj, key)


def validate(d):
    keys(d, ('version', 'purpose', 'head_sha', 'repo_path', 'pathspecs',
             'searches', 'no_search_reason'), ('merge_base',))
    require(type(d['version']) is int and d['version'] == 1, 'version')
    require(d['purpose'] in ('review', 'standalone'), 'purpose')
    require(d['purpose'] != 'review' or 'merge_base' in d, 'merge base')
    for key in ('head_sha', 'merge_base'):
        if key in d:
            require(string(d[key]) and re.fullmatch('[0-9a-f]{40}(?:[0-9a-f]{24})?', d[key]),
                    key.replace('_', ' '))
    require(len(d.get('merge_base', d['head_sha'])) == len(d['head_sha']), 'merge base')
    repo = d['repo_path']
    require(repo is None or string(repo) and os.path.isabs(repo), 'repo path')
    paths = d['pathspecs']
    require(isinstance(paths, list) and paths[:1] == ['.'] and
            all(string(p) and p.startswith((':(exclude)', ':(exclude,glob)'))
                for p in paths[1:]), 'pathspecs')
    searches = d['searches']
    require(isinstance(searches, list), 'searches')
    reason = d['no_search_reason']
    require(reason is None if searches else reason in STOP, 'no search reason')
    require(repo is not None or not searches and reason == STOP[0], 'repo path')
    for i, s in enumerate(searches, 1):
        keys(s, ('id', 'mode', 'pattern'))
        require(s['id'] == f'M{i}', 'id')
        require(s['mode'] in ('fixed', 'regex'), 'mode')
        pattern = s['pattern']
        require(string(pattern) and pattern and
                (s['mode'] == 'fixed' or not pattern.startswith('-')), 'pattern')


def quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def grep_args(d, s, display=False):
    repo = d['repo_path']
    pattern = s['pattern']
    paths = d['pathspecs']
    if display:
        if not re.fullmatch(r'[A-Za-z0-9_@%+=:,./-]+', repo):
            repo = quote(repo)
        pattern = quote(pattern)
        paths = list(map(quote, paths))
    mode = ['-F', '-e'] if s['mode'] == 'fixed' else []
    return ['git', '-C', repo, *OPTIONS, 'grep', '-l', *mode, pattern,
            d['head_sha'], '--', *paths]


def render(d):
    paths = ' '.join(map(quote, d['pathspecs'])) if d['repo_path'] else 'none — ' + STOP[0]
    commands = [s['id'] + ': ' + ' '.join(grep_args(d, s, True)) for s in d['searches']]
    return [v.encode() for v in [paths, *(commands or ['none — ' + d['no_search_reason']])]]


def brief_check(d, brief, expected):
    lines = brief.split(b'\n')
    pr = [re.fullmatch(rb'- PR: .*? \xe2\x80\x94 head ([^,]+), .*?, merge base (\S+)', line)
          for line in lines if line.startswith(b'- PR: ')]
    require(len(pr) == 1 and pr[0] and pr[0][1] == d['head_sha'].encode(), 'brief binding')
    if d['purpose'] == 'review':
        require(pr[0][2] == d['merge_base'].encode(), 'merge base')
    local = [l.removeprefix(b'- Local objects: ').rsplit(b' (fetched', 1)[0]
             for l in lines if l.startswith(b'- Local objects: ')]
    if d['repo_path']:
        require(local == [d['repo_path'].encode()], 'brief binding')
    start = b'  - Exclusion pathspecs: '
    field = b'  - Exact command(s):'
    paths = [i for i, l in enumerate(lines) if l.startswith(start)]
    cmds = [i for i, l in enumerate(lines) if l.startswith(field)]
    if len(paths) != 1 or lines[paths[0]][len(start):] != expected[0]:
        return 1
    if cmds != [paths[0] + 1]:
        return 2
    i = cmds[0]
    tail = lines[i][len(field):]
    if d['searches'] and tail or not d['searches'] and not tail.startswith(b' '):
        return 2
    values = [tail[1:]] if tail else []
    j = i + 1
    while j < len(lines) and not lines[j].startswith((b'- ', b'  - ')):
        if lines[j] == b'' and j == len(lines) - 1:
            break
        values.append(lines[j][4:] if lines[j].startswith(b'    ') else None)
        j += 1
    for n, (a, b) in enumerate(zip(values, expected[1:]), 2):
        if a != b:
            return n
    if len(values) != len(expected) - 1:
        return min(len(values) + 1, len(expected)) + 1
    if any(re.match(rb'^\s*M[1-9][0-9]*:', l) for l in lines[:i] + lines[j:]):
        return len(expected) + 1
    return 0


def run(argv):
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, env=ENV)
    except OSError:
        raise Fault('git: cannot run git') from None


def top(d):
    repo = d['repo_path']
    if repo is None:
        return False
    argv = ['git', '-C', repo, 'rev-parse']
    def equals(option, value):
        p = run([*argv, option])
        return p.returncode == 0 and p.stdout == value + b'\n'
    path = os.fsencode(os.path.realpath(repo))
    ok = equals('--show-toplevel', path) or (equals('--is-bare-repository', b'true')
                                             and equals('--absolute-git-dir', path))
    require(ok or not d['searches'], 'not a tree top')
    if ok:
        for key in ('head_sha', 'merge_base'):
            if key in d:
                p = run([*argv, '--verify', '--quiet', d[key] + '^{commit}'])
                if p.returncode or p.stdout != d[key].encode() + b'\n':
                    raise Fault('git: ' + key.replace('_', ' '))
    return ok


ESC = dict(zip(b'\a\b\t\n\v\f\r"\\', b'abtnvfr"\\'))
UNESC = {v: k for k, v in ESC.items()}


def printed(path):
    if all(32 <= c < 127 and c not in ESC for c in path):
        return path
    chunks = [b'"']
    for c in path:
        if c in ESC:
            chunks.append(bytes([92, ESC[c]]))
        elif 32 <= c < 127:
            chunks.append(bytes([c]))
        else:
            chunks.append(b'\\%03o' % c)
    return b''.join(chunks) + b'"'


def decoded(path):
    if not path.startswith(b'"'):
        return path
    if not re.fullmatch(rb'"(?:[^"\\]|\\(?:[abtnvfr"\\]|[0-3][0-7]{2}))*"', path):
        return None
    def unescape(m):
        token = m[1]
        return bytes([UNESC[token[0]] if len(token) == 1 else int(token, 8)])
    return re.sub(rb'\\([0-3][0-7]{2}|.)', unescape, path[1:-1])


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inventory(d):
    prefix = ['git', '-C', d['repo_path']]
    result = run([*prefix, *OPTIONS, 'diff', '--raw', '-z', '--no-abbrev',
                  d['merge_base'], d['head_sha'], '--', *d['pathspecs']])
    if result.returncode:
        raise Fault('git: inventory')
    fields = iter(result.stdout.split(b'\0'))
    rows = {}
    try:
        for raw in fields:
            if not raw:
                break
            _, mode, _, oid, status = raw.split()
            path = next(fields)
            if status[:1] in (b'R', b'C'):
                path = next(fields)
            value = b'none'
            if status != b'D' and mode != b'160000':
                blob = run([*prefix, 'cat-file', 'blob', oid])
                if blob.returncode:
                    raise Fault('git: blob')
                value = digest(blob.stdout).encode()
            rows[path] = (status, value)
    except (ValueError, StopIteration):
        raise Fault('git: inventory') from None
    return rows


def file_errors(lines, rows):
    seen = set()
    differences = errors = 0
    for line in lines:
        m = re.fullmatch(rb'- (\S+) (?:\d+|-) (?:\d+|-) (\S+) (.+)', line)
        if not m:
            continue
        marker, path = m[2], decoded(m[3])
        if path not in rows:
            errors += marker != b'excluded'
            continue
        seen.add(path)
        value = rows[path][1]
        if marker == value:
            continue
        if re.fullmatch(b'[0-9A-Fa-f]{64}', marker) and value != b'none':
            differences += marker.lower() != value
        elif marker != b'supervisor' or value == b'none':
            errors += 1
    return differences, errors + len(rows.keys() - seen)


def sections(pack):
    result = defaultdict(list)
    current = None
    fence = None
    for line in pack.split(b'\n'):
        if line.startswith(b'## ') and fence is None:
            current = []
            for name in (b'Docs touched', b'Files', b'Gaps'):
                if line == b'## ' + name or line.startswith(b'## ' + name + b' '):
                    result[name].append(current)
            continue
        if current is not None:
            current.append(line)
        marker = re.match(rb'^ {0,3}(`{3,}|~{3,})(.*)$', line)
        if marker:
            token, tail = marker.groups()
            if fence is None:
                fence = token
            elif token.startswith(fence) and not tail.strip():
                fence = None
    return result


def doc_blocks(lines):
    groups = defaultdict(list)
    current = None
    order = []
    for line in lines:
        header = line.rstrip(b' \t\r')
        if re.fullmatch(rb'### (Changed|Mentions|M[1-9][0-9]*)', header):
            name = header[4:].decode()
            current = []
            groups[name].append(current)
            order.append(name)
        elif current is not None:
            current.append(line)
    return groups, order


@dataclass
class Search:
    settings: dict
    exit: int
    output: bytes
    lines: list
    paths: set
    verdict: str
    quoted: set


def compare(group, command, search, prefix, gap):
    # Outside fences blank lines are ignored, and only headers lose trailing whitespace.
    header = []
    rest = iter(group)
    for line in rest:
        if line.strip(b' \t\r'):
            header.append(line.rstrip(b' \t\r'))
            if len(header) == 3:
                break
    if len(header) != 3 or not header[0].startswith(b'command: '):
        return 'MALFORMED'
    rc = re.fullmatch(rb'exit: (-?\d+)', header[1])
    form = re.fullmatch(rb'output: (complete|empty|error|first (\d+) of (\d+|unknown))', header[2])
    if not rc or not form:
        return 'MALFORMED'
    lines = list(rest)
    while lines and not lines[-1].strip(b' \t\r'):
        lines.pop()
    quoted = []
    if form[1] == b'complete' or form[2]:
        if len(lines) < 2 or lines[0] != b'~~~~' or lines[-1] != b'~~~~':
            return 'MALFORMED'
        quoted = lines[1:-1]
        if any(not l.startswith(prefix) for l in quoted):
            return 'MALFORMED'
    elif lines:
        return 'MALFORMED'
    search.quoted.update(decoded(l[len(prefix):]) for l in quoted)
    try:
        exit_code = int(rc[1])
        q = int(form[2]) if form[2] else None
        total = int(form[3]) if form[3] not in (None, b'unknown') else None
    except ValueError:
        return 'MALFORMED'
    if form[2] and not gap:
        return 'MALFORMED'
    if header[0][9:] != command:
        return 'NOT-FROZEN'
    if form[1] == b'empty' and exit_code == search.exit == 1 and not search.output:
        return 'MATCH'
    if exit_code == search.exit == 0:
        n = len(search.lines)
        if form[1] == b'complete' and n <= 200 and quoted == search.lines:
            return 'MATCH'
        if q is not None:
            if quoted == search.lines[:q] and len(quoted) == q:
                if form[3] == b'unknown' and 1 <= q <= 200 and q < n:
                    return 'TRUNCATED-OK'
                if total == n > 200 and q == 200:
                    return 'TRUNCATED-OK'
    return 'DIFF'


def bullets(groups):
    return [l[2:] for group in groups for l in group if l.startswith(b'- ')]


def mentions(items, searches, reason, rows):
    sentinel = [p for p in items if p == b'none' or p.startswith('none — '.encode())]
    bad = False
    if sentinel or not items or not searches:
        expected = b'none' if searches else ('none — no mention search ran: ' + reason).encode()
        bad = items != [expected]
    hits = defaultdict(list)
    for label, search in searches.items():
        for path in search.paths:
            hits[path].append(label)
    listed = set()
    errors = 0
    for item in items:
        if item in sentinel:
            continue
        m = re.fullmatch(rb'(M[1-9]\d*(?:,M[1-9]\d*)*): (.+)', item)
        if not m or (path := decoded(m[2])) is None:
            errors += 1
            continue
        listed.add(path)
        errors += path in rows or any(
            label not in hits.get(path, ()) or path not in searches[label].quoted
            for label in m[1].decode().split(','))
    table = []
    unlisted = 0
    for path in sorted(listed | hits.keys()):
        unlisted += path not in listed and path not in rows
        table.append(b'\t'.join((b'listed' if path in listed else b'unlisted',
                                 b'changed' if path in rows else b'unchanged',
                                 ids(hits[path]).encode(), printed(path))) + b'\n')
    return bad, errors, unlisted, b''.join(table)


def ids(labels):
    return ','.join(labels) or '-'


def sums(out):
    data = b''.join(f'{digest(p.read_bytes())}  {p.name}\n'.encode() for p in sorted(out.iterdir()))
    (out / 'SHA256SUMS').write_bytes(data)
    return digest(data)[:12]


def save_runs(out, runs):
    with (out / 'rerun.tsv').open('wb') as f:
        for label, r in runs.items():
            cells = [label, r.settings['mode'], str(r.exit), str(r.output.count(b'\n')),
                     digest(r.output), r.verdict]
            f.write(('\t'.join(cells) + '\n').encode())


def check(d, args, rendered):
    out = args.out
    if os.path.lexists(out):
        raise Fault('out: exists')
    pack = args.pack.read_bytes()
    hashing = top(d) and 'merge_base' in d
    try:
        out.mkdir()
    except FileExistsError:
        raise Fault('out: exists') from None
    prefix = d['head_sha'].encode() + b':'
    runs = {}
    for s in d['searches']:
        label = s['id']
        p = run(grep_args(d, s))
        (out / (label + '.out')).write_bytes(p.stdout)
        if p.stderr:
            (out / (label + '.err')).write_bytes(p.stderr)
        lines = p.stdout.removesuffix(b'\n').split(b'\n') if p.stdout else []
        paths = {decoded(l[len(prefix):]) for l in lines}
        verdict = '-'
        if p.stderr or p.returncode not in (0, 1):
            verdict = 'RERUN-ERROR'
        elif None in paths or any(not l.startswith(prefix) for l in lines):
            verdict = 'RERUN-UNPARSEABLE'
        runs[label] = Search(s, p.returncode, p.stdout, lines, paths, verdict, set())
    (out / 'commands.txt').write_bytes(b'\n'.join(rendered) + b'\n')
    for fault in ('RERUN-ERROR', 'RERUN-UNPARSEABLE'):
        labels = [k for k, r in runs.items() if r.verdict == fault]
        if labels:
            save_runs(out, runs)
            sums(out)
            raise Fault('rerun: ' + fault + ' ' + ids(labels))
    try:
        rows = inventory(d) if hashing else {}
    except Fault:
        sums(out)
        raise
    parts = sections(pack)
    docs = parts[b'Docs touched']
    groups, order = doc_blocks(docs[0] if docs else [])
    structural = [k for k in order if k in runs or k in ('Changed', 'Mentions')]
    changed = bullets(groups['Changed'])
    bad = (len(docs) != 1 or len(groups['Changed']) != 1 or len(groups['Mentions']) != 1
           or structural[:1] != ['Changed'] or structural[-1:] != ['Mentions']
           or not changed or b'' in changed or b'none' in changed and changed != [b'none'])
    high = 0
    unordered = set()
    for label in order:
        if label in runs:
            number = int(label[1:])
            if number < high:
                unordered.add(label)
            high = max(high, number)
    extra = sorted({k for k in order if k.startswith('M') and k != 'Mentions' and k not in runs},
                   key=lambda k: (len(k), k))
    gaps = bullets(parts[b'Gaps'])
    verdicts = defaultdict(list)
    for (label, r), line in zip(runs.items(), rendered[1:]):
        blocks = groups[label]
        if not blocks:
            r.verdict = 'MISSING'
        else:
            gap = any(g.startswith(label.encode() + b': ') and len(g) > len(label) + 2 for g in gaps)
            command = line.split(b': ', 1)[1]
            for block in blocks:
                r.verdict = compare(block, command, r, prefix, gap)
            if len(blocks) != 1 or label in unordered:
                r.verdict = 'MALFORMED'
        verdicts[r.verdict].append(label)
    bad_sentinel, errors, unlisted, table = mentions(bullets(groups['Mentions']), runs,
                                                    d['no_search_reason'], rows)
    bad |= bad_sentinel
    differences = row_errors = 0
    if hashing:
        differences, row_errors = file_errors([l for group in parts[b'Files'] for l in group], rows)
        (out / 'hashes.tsv').write_bytes(b''.join(
            b'\t'.join((status, value, printed(path))) + b'\n'
            for path, (status, value) in rows.items()))
    save_runs(out, runs)
    (out / 'mention-paths.tsv').write_bytes(table)
    tail = (f'unlisted={unlisted} hashes={len(rows) if hashing else "off"} '
            f'brief={"ok" if args.brief else "skipped"} index={sums(out)}')
    n = len(runs)
    matched = len(verdicts['MATCH'])
    truncated = ids(verdicts['TRUNCATED-OK'])
    if matched + len(verdicts['TRUNCATED-OK']) == n and not any(
            (bad, extra, errors, differences, row_errors)):
        print(f'PASS searches={n} truncated={truncated} {tail}')
        return 0
    malformed = 'pack' if bad else ids(verdicts['MALFORMED'])
    print(f'SUPPLEMENT searches={n} match={matched} diff={ids(verdicts["DIFF"])} '
          f'missing={ids(verdicts["MISSING"])} extra={ids(extra)} '
          f'not-frozen={ids(verdicts["NOT-FROZEN"])} malformed={malformed} '
          f'truncated={truncated} mentions={errors} hash-diff={differences} hash-rows={row_errors} {tail}')
    return 1


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_subparsers(dest='action', required=True)
    for action in ('render', 'check'):
        mode = modes.add_parser(action)
        mode.add_argument('json', type=Path)
        mode.add_argument('--brief', type=Path)
        if action == 'check':
            mode.add_argument('--pack', type=Path, required=True)
            mode.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        d = json.loads(args.json.read_bytes())
        validate(d)
        rendered = render(d)
        if args.brief:
            drift = brief_check(d, args.brief.read_bytes(), rendered)
            if args.action == 'render':
                print(f'BRIEF drift: line {drift}' if drift else 'BRIEF ok')
                return int(bool(drift))
            require(not drift, 'brief drift')
        elif args.action == 'check':
            require(d['purpose'] != 'review', 'brief required')
        if args.action == 'render':
            sys.stdout.buffer.write(b'\n'.join(rendered) + b'\n')
            return 0
        return check(d, args, rendered)
    except Fault as e:
        kind, reason = str(e).split(': ', 1)
        print(f'ERROR {kind}: {reason[:160]}')
    except (ValueError, UnicodeError, RecursionError):
        print('ERROR input: invalid data')
    except OSError:
        print('ERROR ' + ('out' if args.action == 'check' and args.out.is_dir()
                          else 'input') + ': file access')
    return 2


if __name__ == '__main__':
    sys.exit(main())
