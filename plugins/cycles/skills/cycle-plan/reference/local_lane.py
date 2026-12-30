"""Local helper calls and deterministic evidence projections (stdlib only).

Rank query text is visible in the local process list. Diagnostics are files only.
Sensitive claims and summaries require a later clear screening certificate.
"""
from contextlib import contextmanager, nullcontext
from shutil import copyfileobj
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import tempfile
import unicodedata
from datetime import datetime, timezone

sys.dont_write_bytecode = True
from set_guard import set_guard, staging_directory, ClaimError


ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}\Z")
MODES = {'status', 'chat', 'summarise', 'embed', 'rank', 'anchors', 'project', 'screen'}
ROLES = {'extract', 'summarise', 'rank', 'screen'}
CAP = 400_000
WAKE_FLOOR = (1, 5, 0)
WAKE_BUDGET = 480
WAKE_GRACE = 30
WAKE_MIN_TIMEOUT = 40
STATUS_KILL = 15
MAX_ANCHORS = 10_000
MAX_ANSWERS_AND_ANCHORS = 999_999


class Refusal(Exception):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


@contextmanager
def capture(folder, path, mode):
    if not (folder/'.owner').is_dir() and not (folder/'.owner.lock').exists():
        with path.open(mode) as stream:
            yield stream
        return
    with set_guard(folder):
        capture_file = tempfile.TemporaryFile(dir=path.parent)
    with capture_file as staged:
        try:
            yield staged
        finally:
            staged.seek(0)
            with set_guard(folder), path.open(mode) as stream:
                copyfileobj(staged, stream)


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=True, indent=2) + '\n')


def atomic(path, text):
    tmp = path.with_name(path.name + '.tmp')
    with tmp.open('x') as f:
        f.write(text)
    os.replace(tmp, path)


def read_json(path):
    return json.loads(path.read_bytes())


def absolute(value):
    p = Path(value)
    if not p.is_absolute() or '..' in p.parts or any(c in value for c in '\n\r\t'):
        raise Refusal('absolute path required')
    return p


def fresh(paths):
    if any(p.exists() or p.is_symlink() for p in paths):
        raise Refusal('capture already exists')


def private(s):
    p = s / 'sensitive'
    if p.is_symlink():
        raise Refusal('sensitive directory symlink')
    with set_guard(s):
        p.mkdir(mode=0o700, exist_ok=True)
        p.chmod(0o700)
    return p


def clean_env():
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('LOCALAI_', 'VLLM_'))
           and k not in {'SSL_CERT_FILE', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE'}}
    env['LOCALAI_KEY_FILE'] = '/dev/null'
    return env


def normal(text):
    text = unicodedata.normalize('NFKC', text).lower().translate(str.maketrans({'‘': "'", '’': "'", '“': '"', '”': '"'}))
    text = ' '.join(text.split())
    text = re.sub(r'(?<=\d),(?=\d)', '', text)
    return text[:-1] if text.endswith(('.', '?', '!')) else text


CLASSES = {'pii', 'client', 'corporate', 'secret'}
DENIED_COMPONENTS = {'.config', '.ssh', '.gnupg', '.codex', '.venv', '.git'}
HERE = Path(__file__).parent


def lexical(value):
    return (isinstance(value, str) and value.startswith('/') and
            not any(c.isspace() for c in value) and
            all(c not in {'', '.', '..'} for c in value.split('/')[1:]))


def glob_re(pattern):
    """Component globs: ** includes zero components, * never crosses /."""
    parts = pattern.rstrip('/').split('/')
    out = ''
    for i, part in enumerate(parts):
        if part == '**':
            if i < len(parts)-1:
                out += '(?:[^/]+/)*'
            else:
                out = out[:-1] + '(?:/.*)?' if out.endswith('/') else out + '.*'
        else:
            out += ''.join('[^/]*' if c == '*' else '[^/]' if c == '?' else re.escape(c) for c in part)
            if i < len(parts)-1:
                out += '/'
    if pattern.endswith('/'):
        out += '(?:/.*)?'
    return re.compile(out + r'\Z')


class ReadSurface:
    def __init__(self, s):
        self.mapped = repository_map(bool(os.environ.get('SENSITIVE_POLICY')))
        self.roots = [s] + list(self.mapped.values())
        scratch = os.environ.get('CYCLE_SCRATCH_ROOT', '')
        if lexical(scratch):
            self.roots.append(Path(scratch))
        self.patterns = []
        value = os.environ.get('READ_POLICY', '')
        try:
            if not lexical(value):
                raise ValueError
            for line in Path(value).read_text().splitlines():
                if not line.lstrip().startswith('|'):
                    continue
                cell = line.strip().split('|')[1].strip()
                if '`' not in cell:
                    continue
                if re.search(r'\bexcept\b', re.sub(r'`[^`]*`', '', cell)):
                    continue
                tokens = re.findall(r'`([^`]+)`', cell)
                if not tokens or cell.count('`') != 2*len(tokens):
                    raise ValueError
                for token in tokens:
                    if any(c.isspace() for c in token) or not token.strip('/'):
                        raise ValueError
                    self.patterns.append(token)
        except (OSError, ValueError, UnicodeError):
            raise Refusal('read policy unavailable') from None

    def denied(self, value, extra_roots=()):
        for token in self.patterns:
            if token.startswith('/'):
                if glob_re(token).fullmatch(value):
                    return True
            else:
                for root in [*self.roots, *extra_roots]:
                    if value.startswith(str(root) + '/'):
                        rel = value[len(str(root))+1:]
                        if glob_re('**/' + token).fullmatch(rel):
                            return True
        return False

    def check(self, value, schema=False):
        value = str(value)
        if not lexical(value):
            raise Refusal('outside read roots')
        owners = [r for r in self.roots if value == str(r) or value.startswith(str(r) + '/')]
        bundle_schema = schema and Path(value).parent == HERE / 'schemas'
        if bundle_schema:
            owners.append(HERE / 'schemas')
        if not owners:
            raise Refusal('outside read roots')
        if DENIED_COMPONENTS.intersection(value.split('/')):
            raise Refusal('denied component')
        if self.denied(value, [HERE / 'schemas'] if bundle_schema else []):
            raise Refusal('denied path')
        root = max(owners, key=lambda p: len(str(p)))
        prefix = root
        # Only the root and components beneath it: never follow a link.
        if prefix.is_symlink():
            raise Refusal('symlink component')
        for part in Path(value).relative_to(root).parts:
            prefix = prefix / part
            if prefix.is_symlink():
                raise Refusal('symlink component')
        if bundle_schema and not Path(value).is_file():
            raise Refusal('outside read roots')
        return Path(value)


def policy_tokens(path, mapped, surface=None):
    """D-LML-41 rows; diagnostics contain row numbers and the offending token."""
    rows, seen, repos = [], {}, {}
    def bad(number, token, prior=None):
        suffix = f' row {prior}' if prior is not None else ''
        raise Refusal(f'policy row {number}{suffix} token {token}')
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        parts = line.split()
        if len(parts) < 2 or parts[0] not in mapped:
            bad(number, parts[0] if parts else '-')
        repo, cls, *tokens = parts
        if (repo, cls) in seen:
            bad(number, cls, seen[repo, cls])
        if '-' in repos.get(repo, {}) or (cls == '-' and repo in repos):
            bad(number, '-', next(iter(repos[repo].values())))
        if cls == '-':
            if tokens:
                bad(number, tokens[0])
        elif cls not in CLASSES or not tokens:
            bad(number, cls)
        for token in tokens:
            if token == '-' or token.startswith(('/', '~')) or any(c in {'..', '.', ''} for c in token.rstrip('/').split('/')) or any(c in token for c in "\"'"):
                bad(number, token)
            if surface:
                # Fixed territory first; unanchored rows still win at read time.
                absolute_token = str(mapped[repo]) + '/' + token
                fixed = fixed_path(absolute_token)
                ancestors = [fixed] + [str(p) for p in Path(fixed).parents
                                       if p == mapped[repo] or mapped[repo] in p.parents]
                for denied in surface.patterns:
                    pattern = denied if denied.startswith('/') else str(mapped[repo]) + '/**/' + denied
                    inside = any(glob_re(pattern).fullmatch(p) for p in ancestors)
                    denied_fixed = fixed_path(denied)
                    covers = (denied.startswith('/') and
                              (denied_fixed == fixed or denied_fixed.startswith(fixed + '/')) and
                              pattern_overlap(absolute_token if any(c in token for c in '*?[')
                                              else absolute_token.rstrip('/') + '/**', denied))
                    if inside or covers:
                        bad(number, token)
            rows.append((repo, cls, token))
        seen[repo, cls] = number
        repos.setdefault(repo, {})[cls] = number
    for repo in mapped:
        if repo not in repos:
            bad(0, repo)
    return rows


def fixed_path(pattern):
    parts = []
    for part in pattern.split('/'):
        if any(c in part for c in '*?['):
            break
        parts.append(part)
    return '/'.join(parts).rstrip('/') or '/'


def pattern_overlap(a, b):
    """Intersection of component glob languages (no filesystem inspection)."""
    def chars(x, y):
        todo, visited = [(0, 0)], set()
        while todo:
            i, j = todo.pop()
            if (i, j) in visited:
                continue
            visited.add((i, j))
            if i == len(x) and j == len(y):
                return True
            if i < len(x) and x[i] == '*':
                todo.append((i+1, j))
            if j < len(y) and y[j] == '*':
                todo.append((i, j+1))
            if i < len(x) and j < len(y) and (x[i] in '*?' or y[j] in '*?' or x[i] == y[j]):
                todo.append((i if x[i] == '*' else i+1, j if y[j] == '*' else j+1))
        return False
    def parts(p):
        return (p + '**' if p.endswith('/') else p).split('/')
    x, y = parts(a), parts(b)
    todo, visited = [(0, 0)], set()
    while todo:
        i, j = todo.pop()
        if (i, j) in visited:
            continue
        visited.add((i, j))
        if i == len(x) and j == len(y):
            return True
        if i < len(x) and x[i] == '**':
            todo.append((i+1, j))
        if j < len(y) and y[j] == '**':
            todo.append((i, j+1))
        if i < len(x) and j < len(y) and (x[i] == '**' or y[j] == '**' or chars(x[i], y[j])):
            todo.append((i if x[i] == '**' else i+1, j if y[j] == '**' else j+1))
    return False


def classes_for(path, rows, mapped, checkouts=()):
    value = str(path)
    return sorted({cls for repo, cls, token in rows
                   for root in [mapped[repo], *(r for r, owner in checkouts if owner == repo)]
                   if value.startswith(str(root) + '/') and
                   (glob_re(token).fullmatch(value[len(str(root))+1:]) or
                    value[len(str(root))+1:].startswith(token.rstrip('/') + '/'))})


def canonical_equivalents(path, mapped, checkouts):
    # Lexical identities only: register rows must never cause filesystem reads.
    value = str(path)
    return {value} | {str(mapped[repo] / value[len(str(root))+1:])
                      for root, repo in checkouts if value.startswith(str(root) + '/')}


def repository_map(required):
    value = os.environ.get('CYCLE_REPO_MAP', '')
    if not value and not required:
        return {}
    try:
        path = absolute(value)
        rows = path.read_text().splitlines()
        mapped = {}
        for row in rows:
            parts = row.split('\t')
            if len(parts) != 2 or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', parts[0]):
                raise ValueError
            ident, name = parts
            root = absolute(name)
            if str(root.resolve(strict=True)) != name or not root.is_dir():
                raise ValueError
            if ident in mapped or root in mapped.values():
                raise ValueError
            mapped[ident] = root
        if not mapped:
            raise ValueError
        return mapped
    except (OSError, ValueError, Refusal):
        raise Refusal('invalid repository map') from None


def sensitive(s, ident, inputs, args):
    policy = os.environ.get('SENSITIVE_POLICY', '')
    mapped = repository_map(bool(policy))
    try:
        rows = policy_tokens(args.surface.check(policy), mapped, args.surface) if policy else []
    except Refusal as e:
        if str(e).startswith('policy row'):
            raise Refusal('invalid policy row') from None
        raise
    paths = list(inputs)
    allow = args.surface.check(s / (ident + '_files.txt'))
    if allow.exists():
        lines = allow.read_text().splitlines()
        if len(lines) > 2000:
            raise Refusal('allow list too large')
        for name in lines:
            if policy:
                try:
                    paths.append(absolute(name))
                except Refusal:
                    raise Refusal('invalid files list path') from None
            elif name:
                p = Path(name)
                paths.extend([p] if p.is_absolute() else [root / p for root in mapped.values()])
    register = args.surface.check(s / 'sensitive_register.tsv')
    registered = set()
    if register.exists():
        for row in register.read_text().splitlines():
            if row:
                p = Path(row.split('\t')[0])
                registered.update([p] if p.is_absolute() else [root / p for root in mapped.values()])
    for p in paths:
        if any(p == registered_path for registered_path in registered):
            return True
        if classes_for(p, rows, mapped):
            return True

    return False


def output_path(s, ident, meta):
    ext = {'chat': 'json', 'summarise': 'txt', 'embed': 'jsonl', 'rank': 'json'}[meta['mode']]
    return (private(s) if meta.get('sensitive') else s) / f'{ident}_local_stdout.{ext}'


def extraction(path):
    data = read_json(path)
    if not isinstance(data, dict) or set(data) != {'answers'} or not isinstance(data['answers'], list):
        raise Refusal('invalid extraction')
    count = 0
    for a in data['answers']:
        if not isinstance(a, dict) or set(a) != {'question', 'status', 'claim', 'anchors'}:
            raise Refusal('invalid answer')
        if not all(isinstance(a[k], str) for k in ('question', 'status', 'claim')) or a['status'] not in {'found', 'not_present'} or not isinstance(a['anchors'], list):
            raise Refusal('invalid answer')
        for anchor in a['anchors']:
            if not isinstance(anchor, dict) or set(anchor) != {'path', 'line', 'quote'}:
                raise Refusal('invalid anchor')
            if not isinstance(anchor['path'], str) or type(anchor['line']) is not int or anchor['line'] < 1 or not isinstance(anchor['quote'], str) or not anchor['quote']:
                raise Refusal('invalid anchor')
            count += 1
    if count > MAX_ANCHORS or len(data['answers']) + count > MAX_ANSWERS_AND_ANCHORS:
        raise Refusal('resolver cap')
    return data


def disable(s, role, reason):
    p = s / 'preflight_local_meta.json'
    with set_guard(s):
        meta = read_json(p) if p.exists() else {'roles': {}}
        meta.setdefault('roles', {})[role] = {'available': False, 'reason': reason}
        atomic(p, json.dumps(meta) + '\n')


def resolve(s, ident, args, meta):
    root, allow = absolute(args.root), absolute(args.allow)
    names = allow.read_text().splitlines()
    if len(names) > 2000:
        raise Refusal('allow list too large')
    permitted = {}
    rejected = {}
    surface = getattr(args, 'surface', None)
    for name in names:
        entry = Path(name)
        full = entry if entry.is_absolute() else root / entry
        if full.is_relative_to(root) and '..' not in entry.parts:
            permitted[str(full)] = full.relative_to(root).as_posix()
            if surface:
                try:
                    surface.check(str(root) + '/' + name if not name.startswith('/') else name)
                except Refusal as e:
                    rejected[str(full)] = 'symlink' if str(e) == 'symlink component' else 'parent-component' if not lexical(str(root) + '/' + name if not name.startswith('/') else name) else 'allow-list'
    data = extraction(output_path(s, ident, meta))
    target = s / f'{ident}_local_anchors.txt'
    fresh([target])
    rows, ok, bad = [], 0, 0
    for answer in data['answers']:
        if (answer['status'] == 'found') != bool(answer['anchors']):
            bad += 1
        for a in answer['anchors']:
            p, n, reason = Path(a['path']), a['line'], None
            full = root / p
            if '..' in p.parts:
                reason = 'parent-component'
            elif p.is_absolute() or str(full) not in permitted or any(c in a['path'] for c in '\t\r\n'):
                reason = 'allow-list'
            # Include --root itself, but never inspect ancestors above it.
            elif any((root.joinpath(*p.parts[:i])).is_symlink() for i in range(len(p.parts) + 1)):
                reason = 'symlink'
            elif str(full) in rejected:
                reason = rejected[str(full)]
            elif surface and not lexical(str(root) + '/' + a['path']):
                reason = 'parent-component'
            elif not full.is_file():
                reason = 'missing-file'
            else:
                lines = full.read_text().splitlines()
                if n > len(lines):
                    reason = 'line-beyond-eof'
                elif ' '.join(a['quote'].split()) not in ' '.join(' '.join(lines[max(0, n-2):n+1]).split()):
                    reason = 'quote-mismatch'
            ok += reason is None
            bad += reason is not None
            # Only supervisor-supplied allow-list text may leave containment.
            name = permitted.get(str(full), '-') if reason not in {'parent-component', 'allow-list'} else '-'
            name = json.dumps(name, ensure_ascii=True)[1:-1]
            rows.append(f'{name}\t{n}\t' + ('bad:' + reason if reason else 'ok'))
    verdict = 'discard' if bad else 'pass'
    line = f'ANCHORS {ident} ok={ok} bad={bad} answers={len(data["answers"])} verdict={verdict}'
    with set_guard(s):
        target.write_text('\n'.join(rows + [line]) + '\n')
    anchors = {'verdict': verdict, 'stdout_sha256': digest(output_path(s, ident, meta).read_bytes())}
    with set_guard(s):
        path = s / f'{ident}_local_meta.json'
        current = read_json(path) if path.exists() else meta
        current['anchors'] = anchors
        dump(path, current)
    if bad:
        discards = sum('verdict=discard' in p.read_text().splitlines()[-1] for p in s.glob('*_local_anchors.txt') if p.stat().st_size)
        if discards >= 2:
            disable(s, 'extract', 'two discarded outputs')
    return (1 if bad else 0), line


def project(s, ident, args, meta):
    source = output_path(s, ident, meta)
    if args.level == 'index':
        if meta['mode'] not in {'embed', 'rank'}:
            raise Refusal('index requires embed or rank')
        if meta['mode'] == 'embed':
            records = [json.loads(x) for x in source.read_text().splitlines() if x]
            keys = ('index', 'embedding')
        else:
            records = read_json(source)
            keys = ('input_index', 'score')
        if not isinstance(records, list):
            raise Refusal('invalid index records')
        result = []
        for row in records:
            item = {k: row[k] for k in keys}
            if type(item[keys[0]]) is not int or item[keys[0]] < 0:
                raise Refusal('invalid index')
            values = item[keys[1]] if keys[1] == 'embedding' else [item[keys[1]]]
            if not isinstance(values, list) or not all(type(v) in (int, float) and abs(v) < float('inf') for v in values):
                raise Refusal('invalid numeric projection')
            result.append(item)
    elif args.level in {'status', 'claims'}:
        checked = meta.get('anchors', {})
        if checked.get('verdict') != 'pass' or checked.get('stdout_sha256') != digest(source.read_bytes()):
            raise Refusal('anchors not passed for this output')
        verdict = (s / f'{ident}_local_anchors.txt').read_text().splitlines()[-1]
        if not re.fullmatch(r'ANCHORS ' + re.escape(ident) + r' ok=\d+ bad=0 answers=\d+ verdict=pass', verdict):
            raise Refusal('anchors not passed')
        qpath = absolute(args.questions)
        if not qpath.resolve().is_relative_to(s.resolve()):
            raise Refusal('questions outside set')
        rawq = qpath.read_bytes()
        questions = json.loads(rawq)
        if not isinstance(questions, list) or not all(isinstance(q, str) for q in questions):
            raise Refusal('invalid questions')
        data = extraction(source)
        result = []
        for answer in data['answers']:
            qid = next((i for i, q in enumerate(questions, 1) if normal(q) == normal(answer['question'])), None)
            item = {'qid': qid, 'status': answer['status'], 'anchors': [
                {'path': a['path'], 'line': a['line'], 'verdict': 'ok'} for a in answer['anchors']], 'questions_sha256': digest(rawq)}
            if args.level == 'claims':
                item['claim'] = answer['claim']
            result.append(item)
    else:
        raise Refusal('invalid projection level')
    base = private(s) if args.level == 'claims' and meta.get('sensitive') else s
    target = base / f'{ident}_local_projection_{args.level}.json'
    fresh([target])
    with set_guard(s):
        dump(target, result)
    return digest(target.read_bytes())[:12]


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal('invalid arguments')


def parser(mode):
    p = Parser(add_help=False, allow_abbrev=False)
    p.add_argument('mode', choices=sorted(MODES))
    p.add_argument('set')
    p.add_argument('id')
    options = {
        'chat': ('schema', 'max-tokens', 'file'),
        'summarise': ('file', 'max-tokens'),
        'embed': ('stdin',),
        'rank': ('query', 'stdin', 'n'),
        'anchors': ('root', 'allow'),
        'project': ('level', 'questions'),
        'screen': ('input', 'files', 'root', 'policy', 'repo'),
        'status': (),
    }
    p.set_defaults(file=[], max_tokens=4096, n=10)
    for key in options[mode]:
        if key == 'file':
            flags = ('--file', '-f') if mode == 'chat' else ('--file',)
            p.add_argument(*flags, action='append', default=[])
        elif key == 'root' and mode == 'screen':
            p.add_argument('--root', action='append', default=[])
        elif key in {'max-tokens', 'n'}:
            p.add_argument('-n' if key == 'n' else '--max-tokens', type=int,
                           default=10 if key == 'n' else 4096)
        else:
            p.add_argument('--' + key)
    return p


def client():
    value = os.environ.get('CYCLE_LOCALAI', '')
    if not value:
        raise Refusal('lane off')
    p = absolute(value)
    if not p.is_file() or not os.access(p, os.X_OK):
        raise Refusal('client unavailable')
    return str(p)


def status(s, ident, args):
    paths = [s / f'{ident}_{tail}' for tail in ('version.txt', 'status.json', 'meta.json')]
    wake_path = s / f'{ident}_wake.txt'
    before_path = s / f'{ident}_status_before_wake.json'
    fresh(paths + [wake_path, before_path])
    meta = {'roles': {}, 'version': None, 'reason': None}
    enabled = os.environ.get('CYCLE_LOCALAI_ROLES', '').split(',')
    try:
        policy = os.environ.get('SENSITIVE_POLICY', '')
        meta['sensitive'] = 'on' if policy else 'off'
        surface = ReadSurface(s) if policy or os.environ.get('CYCLE_LOCALAI') else None
        if policy:
            path = surface.check(policy)
            policy_tokens(path, surface.mapped, surface)
            meta['policy_sha256'] = digest(path.read_bytes())
            label = os.environ.get('CYCLE_GATE_NAME', 'APPROVER-GATE')
            if not re.fullmatch(r'[A-Z][A-Z0-9-]{0,39}', label):
                raise Refusal('invalid gate label')
            meta['gate'] = label + '-SENSITIVE'
            if 'screen' not in enabled:
                raise Refusal('screen role not enabled')
        if not os.environ.get('CYCLE_LOCALAI') or not os.environ.get('CYCLE_LOCALAI_ROLES'):
            raise Refusal('lane off')
        if not set(enabled) <= ROLES:
            raise Refusal('invalid role')
        cli = client()
        version = subprocess.run([cli, '--version'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=clean_env(), timeout=15)
        with set_guard(s):
            paths[0].write_bytes(version.stdout)
        match = re.fullmatch(rb'localai (\d+)\.(\d+)\.(\d+)\s*', version.stdout)
        if version.returncode or not match:
            raise Refusal('version unavailable')
        meta['version'] = '.'.join(x.decode() for x in match.groups())
        if tuple(map(int, match.groups())) < tuple(map(int, args.floor.split('.'))):
            raise Refusal('version ' + meta['version'] + ' below floor ' + args.floor)
        can_wake = (os.environ.get('CYCLE_LOCALAI_WAKE') == 'on' and
                    tuple(map(int, match.groups())) >= WAKE_FLOOR and
                    re.fullmatch(r'preflight_local(?:[2-9]|[1-9][0-9]+)?', ident) is not None)
        if can_wake:
            meta['wake'] = {'attempted': False, 'first_status': None, 'calls': [], 'reason': None}
            deadline = time.monotonic() + WAKE_BUDGET

        def probe():
            result = subprocess.run([cli, 'status', '--json', '--timeout', '10'],
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    env=clean_env(), timeout=STATUS_KILL)
            with set_guard(s):
                paths[1].write_bytes(result.stdout)
            if can_wake and meta['wake']['first_status'] is None:
                meta['wake']['first_status'] = result.returncode
            rows = json.loads(result.stdout)
            if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                raise Refusal('status unavailable')
            endpoints = {r['endpoint']: r for r in rows}
            if result.returncode not in (0, 3):
                raise Refusal('status unavailable')
            return result, endpoints

        try:
            proc, endpoints = probe()
        except subprocess.TimeoutExpired:
            if not can_wake:
                raise
            meta['wake']['first_status'] = 'timeout'
            proc, endpoints = None, {}
        if can_wake:
            required = (['gemma'] if set(enabled) & {'extract', 'summarise', 'screen'} else [])
            if 'rank' in enabled:
                required.append('embed')
            aliases = [alias for alias in required if proc is None or
                       (proc.returncode == 3 and alias in endpoints and
                        endpoints[alias].get('healthy') is not True)]
            wake = meta['wake']
            if aliases:
                wake['attempted'] = True
            succeeded = False
            for alias in aliases:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or (wake['calls'] and remaining < WAKE_MIN_TIMEOUT):
                    wake['reason'] = 'wake budget exhausted'
                    break
                code = None
                try:
                    with capture(s,wake_path,'ab') as out:
                        result = subprocess.run([cli, 'wake', '--service', alias, '--quiet',
                                                 '--timeout', str(max(1, int(remaining)))],
                                                stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                stdout=out, env=clean_env(), timeout=remaining + WAKE_GRACE)
                    code = result.returncode
                    if code != 0:
                        wake['reason'] = f'wake exit {code}'
                except subprocess.TimeoutExpired:
                    wake['reason'] = 'wake killed at budget'
                except OSError:
                    wake['reason'] = 'wake failed to start'
                wake['calls'].append({'service': alias, 'exit': code})
                if code != 0:
                    break
                succeeded = True
            if succeeded:
                with set_guard(s):
                    if paths[1].exists() and paths[1].stat().st_size:
                        before_path.write_bytes(paths[1].read_bytes())
                    paths[1].unlink(missing_ok=True)
                proc, endpoints = probe()
            elif proc is None:
                raise Refusal('status unavailable')
        meta['models'] = {k: v.get('model') for k, v in endpoints.items()}
        down = ','.join(k for k, v in endpoints.items() if v.get('healthy') is not True)
        for role in enabled:
            alias = 'embed' if role == 'rank' else 'gemma'
            meta['roles'][role] = {'available': endpoints.get(alias, {}).get('healthy') is True,
                                   'reason': ('unhealthy: ' + down) if down else 'healthy'}
        if policy and not meta['roles'].get('screen', {}).get('available'):
            raise Refusal('screen role unavailable')
        rc = proc.returncode
    except ClaimError:
        raise
    except Exception as e:
        meta['reason'] = str(e) if isinstance(e, Refusal) else 'status unavailable'
        meta['roles'] = {r: {'available': False, 'reason': meta['reason']} for r in enabled if r in ROLES}
        rc = 99
    for p in paths[:2]:
        with set_guard(s):
            if not p.exists():
                p.write_bytes(b'')
    meta['exit'] = rc
    with set_guard(s):
        dump(paths[2], meta)
    if re.fullmatch(r'preflight_local(?:[2-9]|[1-9][0-9]+)', ident) and rc in (0, 3):
        with set_guard(s):
            atomic(s / 'preflight_local_meta.json', json.dumps(meta) + '\n')
    return rc, digest(paths[1].read_bytes())[:12] if paths[1].stat().st_size else '-'


def call(s, ident, args):
    mode = args.mode
    alias = 'gemma' if mode in {'chat', 'summarise'} else 'embed'
    meta_path = s / f'{ident}_local_meta.json'
    fixed = [s / f'{ident}_{tail}' for tail in ('local_cmd.txt', 'local_stderr.log', 'local_meta.json', 'exit')]
    fresh(fixed + [base / f'{ident}_local_stdout.{ext}' for base in (s, s / 'sensitive') for ext in ('json', 'jsonl', 'txt')])
    inputs = [absolute(x) for x in args.file]
    if args.max_tokens < 1 or args.n < 1:
        raise Refusal('invalid count')
    if mode in {'chat', 'summarise'}:
        prompt = args.surface.check(s / f'{ident}_prompt.md')
        if not prompt.is_file() or not prompt.stat().st_size:
            raise Refusal('prompt missing')
        payload = prompt.read_bytes()
        if mode == 'chat':
            schema = absolute(args.schema)
            if not schema.is_file():
                raise Refusal('schema missing')
        elif len(inputs) != 1:
            raise Refusal('one source required')
        argv = ['chat', '--timeout', '540', '--model', 'gemma', '--temperature', '0.2', '--max-tokens', str(args.max_tokens)]
        if mode == 'chat':
            argv += ['--schema', str(schema)]
        for p in inputs:
            argv += ['-f', str(p)]
        argv += ['--usage', '--', '-']
        size = len(payload) + sum(p.stat().st_size for p in inputs)
        inputs.append(prompt)
    else:
        if inputs:
            raise Refusal('unexpected file')
        source = absolute(args.stdin)
        payload = source.read_bytes()
        inputs.append(source)
        size = len(payload)
        if mode == 'embed':
            argv = ['embed', '--timeout', '540', '--kind', 'document'] + (['--jsonl'] if payload.startswith(b'{') else []) + ['--', '-']
        else:
            query = absolute(args.query)
            raw = query.read_bytes()
            text = raw.decode('utf-8')
            value = text[:-1] if text.endswith('\n') else text
            if not 1 <= len(raw) <= 2000 or not value or value.startswith('-') or '\n' in value or '\r' in value or '\0' in value:
                raise Refusal('invalid query')
            inputs.append(query)
            size += len(raw)
            argv = ['rank', '--timeout', '540', '--json', '-n', str(args.n), '--', value, '-']
    if size > CAP:
        raise Refusal('input too large; split')
    cli = client()
    preflight = s / 'preflight_local_meta.json'
    prior = read_json(preflight) if preflight.exists() else {}
    role = {'chat': 'extract', 'embed': 'rank'}.get(mode, mode)
    if role not in os.environ.get('CYCLE_LOCALAI_ROLES', '').split(','):
        raise Refusal('role not enabled')
    if prior.get('roles', {}).get(role, {}).get('available') is False:
        raise Refusal('role unavailable')
    meta = {'mode': mode, 'sensitive': sensitive(s, ident, inputs, args), 'version': prior.get('version'),
            'model_alias': alias, 'model_id': prior.get('models', {}).get(alias), 'attempts': [],
            'input_sha256': {str(p): digest(p.read_bytes()) for p in inputs},
            'started': datetime.now(timezone.utc).isoformat()}
    target = output_path(s, ident, meta)
    # A sensitive rank query is itself content-bearing argv; keep that capture private too.
    cmdfile = (private(s) if meta['sensitive'] else s) / f'{ident}_local_cmd.txt'
    errfile = (private(s) if meta['sensitive'] else s) / f'{ident}_local_stderr.log'
    fresh([cmdfile, errfile, target])
    with set_guard(s):
        cmdfile.write_text('\n'.join([cli] + argv) + '\n')
    start = time.monotonic()
    for attempt in (1, 2):
        begin = time.monotonic()
        with capture(s,target,'wb') as out, capture(s,errfile,'ab') as err:
            try:
                proc = subprocess.run([cli] + argv, input=payload, stdout=out, stderr=err, env=clean_env(), timeout=550)
                rc = proc.returncode if 0 <= proc.returncode <= 255 else 99
            except subprocess.TimeoutExpired:
                rc = 3
        meta['attempts'].append({'attempt': attempt, 'exit': rc, 'ms': int((time.monotonic()-begin)*1000), 'output_sha256': digest(target.read_bytes())})
        if attempt == 2 or rc not in (3, 5):
            break
        # Preserve failed raw replies, including malformed schema output.
        with set_guard(s):
            target.with_name(target.stem + f'_attempt{attempt}' + target.suffix).write_bytes(target.read_bytes())
        if rc == 3:
            time.sleep(max(0, float(os.environ.get('LOCAL_RETRY_PAUSE', '30'))))
    if rc == 3:
        disable(s, role, 'endpoint unavailable')
    meta.update(exit=rc, ms=int((time.monotonic()-start)*1000), ended=datetime.now(timezone.utc).isoformat(), output_sha256=digest(target.read_bytes()))
    with set_guard(s):
        dump(meta_path, meta)
    return rc, meta['output_sha256'][:12]


def screen_inventory(surface, files, target):
    """The bash inventory owns expansion. Authorise each prefix before descent.

    A line protocol (never shell evaluation) gates the bash walk before it stats
    a candidate or hashes a file. All checks finish before any detector call.
    """
    for line in files.read_text().splitlines():
        try:
            surface.check(line)
        except Refusal as e:
            # The shared inventory refuses links without traversing them.
            if str(e) != 'symlink component':
                raise
    script = r'''
source "$1"
sv_authorize() {
  printf 'CHECK\t%s\n' "$1" >&3
  local answer
  IFS= read -r answer <&4
  [[ $answer == yes ]]
}
sv_count() { printf 'COUNT\t%s\n' "$1" >&3; }
sv_member() { printf 'MEMBER\t%s\n' "$1" >&3; }
sv_inventory "$2" "$3" 3>&1 4<&0
'''
    proc = subprocess.Popen(['bash', '-c', script, 'screen-inventory', str(HERE / 'screen_verify.sh'), str(files), str(target)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    failure, expanded_count, members = None, 0, []
    try:
        for line in proc.stdout:
            if line.startswith('MEMBER\t'):
                members.append(Path(line[7:].rstrip('\n')))
                continue
            if line.startswith('COUNT\t'):
                expanded_count = int(line[6:].strip())
                continue
            if not line.startswith('CHECK\t'):
                failure = Refusal('invalid inventory')
                break
            value = line[6:].rstrip('\n')
            try:
                # Literal prefixes above an authorised root are traversal scaffolding,
                # never wildcard candidates: raw patterns already passed check().
                if not any(str(r).startswith(value + '/') for r in surface.roots):
                    surface.check(value)
                answer = 'yes'
            except Refusal as e:
                failure, answer = e, 'no'
            proc.stdin.write(answer + '\n')
            proc.stdin.flush()
        rc = proc.wait()
    finally:
        proc.stdin.close()
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if failure:
        raise failure
    return rc, expanded_count, members


def screen_reply(raw):
    data = json.loads(raw)
    kinds = {'person_name', 'postal_address', 'email', 'phone', 'national_id',
             'financial_account', 'client_identifier', 'corporate_marker', 'credential'}
    if not isinstance(data, dict) or set(data) != {'verdict', 'classes', 'findings'}:
        raise ValueError
    if data['verdict'] not in {'clear', 'sensitive'} or not isinstance(data['classes'], list) or not all(isinstance(c, str) and c in CLASSES for c in data['classes']):
        raise ValueError
    if not isinstance(data['findings'], list) or len(data['findings']) > 10000:
        raise ValueError
    for row in data['findings']:
        if not isinstance(row, dict) or set(row) != {'kind', 'line', 'count'} or row['kind'] not in kinds:
            raise ValueError
        if any(type(row[k]) is not int or not 1 <= row[k] <= 999999 for k in ('line', 'count')):
            raise ValueError
    if data['verdict'] == 'clear' and (data['classes'] or data['findings']):
        raise ValueError
    if data['verdict'] == 'sensitive' and not data['classes']:
        raise ValueError
    return data


def screen(s, ident, args):
    start = time.monotonic()
    surface = args.surface
    source, files = surface.check(args.input), surface.check(args.files)
    if not args.root:
        raise Refusal('outside read roots')
    if args.repo and args.repo not in surface.mapped:
        raise Refusal('invalid repository')
    checkouts = []
    scratch = os.environ.get('CYCLE_SCRATCH_ROOT', '')
    for value in args.root:
        root = surface.check(value)
        if root not in surface.mapped.values():
            if not lexical(scratch) or not str(root).startswith(scratch + '/'):
                raise Refusal('outside read roots')
            if not args.repo:
                raise Refusal('invalid repository')
            checkouts.append((root, args.repo))
        if not root.is_dir():
            raise Refusal('invalid repository')
    policy = args.policy or os.environ.get('SENSITIVE_POLICY', '')
    if not policy:
        raise Refusal('sensitive policy unavailable')
    policy = surface.check(policy)
    rows = policy_tokens(policy, surface.mapped, surface)
    policy_hash = digest(policy.read_bytes())
    prior = read_json(surface.check(s / 'preflight_local_meta.json'))
    if prior.get('policy_sha256') != policy_hash:
        raise Refusal('policy hash changed')
    stem = source.with_suffix('') if source.suffix == '.md' else source
    cert = Path(str(stem) + '.screen')
    inventory = Path(str(stem) + '.screen_inventory')
    callfile, findingsfile = [s / f'{ident}_screen_{kind}.jsonl' for kind in ('calls', 'findings')]
    meta_path = s / f'{ident}_meta.json'
    fresh([callfile, findingsfile, meta_path, s / f'{ident}_exit'])
    for target in (cert, inventory):
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise Refusal('invalid screen capture')
    if files.parent != source.parent:
        raise Refusal('files list must be beside input')
    prompt = (HERE / 'local-screen-prompt.md').read_bytes()
    meta = {'mode': 'screen', 'prompt_sha256': digest(prompt), 'policy_sha256': policy_hash,
            'gate': prior.get('gate'), 'trigger': None}
    calls, findings = [], []
    hits = unscreened = 0
    verdict, rc = 'clear', 0
    paths = []
    remainder = 0
    inventory_error = False
    if not prior.get('roles', {}).get('screen', {}).get('available') or 'screen' not in os.environ.get('CYCLE_LOCALAI_ROLES', '').split(','):
        verdict, rc, meta['trigger'] = 'failed', 3, 'a'
        with set_guard(s):
            atomic(inventory, '')
    else:
        pending = inventory.with_name(inventory.name + '.tmp')
        fresh([pending])
        staged = (s/'.owner').is_dir()
        with staging_directory(s) if staged else nullcontext() as directory:
            temp = Path(directory)/'inventory' if staged else pending
            try:
                temp.touch(exist_ok=False)
                invrc, expanded_count, paths = screen_inventory(surface, files, temp)
                with set_guard(s):
                    if staged:
                        atomic(inventory,temp.read_text())
                    else:
                        os.replace(temp, inventory)
            finally:
                temp.unlink(missing_ok=True)
        inventory_error = invrc == 1
        paths = list(dict.fromkeys([source] + paths))
        if invrc == 2:
            remainder = max(1, expanded_count - 2000)
            unscreened += remainder
            verdict, rc, meta['trigger'] = 'blocked', 1, 'd'
        register = s / 'sensitive_register.tsv'
        surface.check(register)
        registered = {}
        if register.exists():
            for line in register.read_text().splitlines():
                parts = line.split('\t')
                if len(parts) >= 2:
                    for equivalent in canonical_equivalents(parts[0], surface.mapped, checkouts):
                        registered.setdefault(equivalent, set()).update(parts[1].split(','))
        cap = int(os.environ.get('SCREEN_MAX_CALLS', '200'))
        if not 1 <= cap <= 9999:
            raise Refusal('invalid call cap')
        cli = client()
        private_root = private(s)
        with set_guard(s):
            chunks = tempfile.TemporaryDirectory(prefix='screen-', dir=private_root)
        with chunks as tmp:
            chunk_path = Path(tmp) / 'chunk.txt'
            for path in paths:
                surface.check(path)
                classes = set(classes_for(path, rows, surface.mapped, checkouts))
                for equivalent in canonical_equivalents(path, surface.mapped, checkouts):
                    classes.update(registered.get(equivalent, ()))
                classes = sorted(classes)
                detected = False
                partial = False
                data_hash = None
                if classes:
                    try:
                        data_hash = digest(path.read_bytes())
                    except OSError:
                        unscreened += 1
                        meta['trigger'] = meta['trigger'] or 'd'
                        continue
                else:
                    try:
                        if not path.is_file() or path.stat().st_size > 5_000_000 or not path.stat().st_mode & 0o444:
                            raise OSError
                        data = path.read_bytes()
                        if b'\0' in data[:8192]:
                            raise OSError
                        data_hash = digest(data)
                    except OSError:
                        unscreened += 1
                        meta['trigger'] = meta['trigger'] or 'd'
                        continue
                    for chunk_no, offset in enumerate(range(0, max(1, len(data)), 200_000), 1):
                        if rc == 3 or len(calls) >= cap:
                            unscreened += 1
                            meta['trigger'] = meta['trigger'] or 'd'
                            partial = True
                            break
                        chunk = data[offset:offset+200_000]
                        chunk_path.write_bytes(chunk)
                        argv = [cli, 'chat', '--timeout', '540', '--model', 'gemma', '--temperature', '0.2',
                                '--max-tokens', '2048', '--schema', str(HERE / 'schemas/local-screen.schema.json'),
                                '-f', str(chunk_path), '--usage', '--', '-']
                        reply = None
                        for attempt in (1, 2):
                            begin = time.monotonic()
                            try:
                                proc = subprocess.run(argv, input=prompt, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                                      env=clean_env(), timeout=550)
                                final = proc.returncode
                                if final == 0:
                                    try:
                                        reply = screen_reply(proc.stdout)
                                    except (ValueError, KeyError, TypeError):
                                        final = 5
                            except subprocess.TimeoutExpired:
                                final = 3
                            calls.append({'path': str(path), 'chunk': chunk_no, 'attempt': attempt, 'exit': final,
                                          'ms': int((time.monotonic()-begin)*1000), 'sha256': digest(chunk)})
                            if final not in (3, 5) or attempt == 2 or len(calls) >= cap:
                                break
                            if final == 3:
                                time.sleep(max(0, float(os.environ.get('LOCAL_RETRY_PAUSE', '30'))))
                        if final != 0:
                            unscreened += 1
                            partial = True
                            if final == 3:
                                disable(s, 'screen', 'endpoint unavailable')
                                rc, meta['trigger'] = 3, 'a'
                            else:
                                meta['trigger'] = meta['trigger'] or 'c'
                            break
                        if reply['verdict'] == 'sensitive':
                            classes = sorted(set(reply['classes']))
                            detected, partial = True, offset+200_000 < len(data)
                            findings.append({'path': str(path), 'chunk': chunk_no, 'classes': classes,
                                             'findings': reply['findings'], 'partial': partial})
                            break
                if classes:
                    hits += 1
                    with set_guard(s), register.open('a') as f:
                        f.write(f'{path}\t{",".join(classes)}\tsource={"detected" if detected else "declared"}\t{data_hash}\tscreened_by={ident}\n')
                    if not detected:
                        findings.append({'path': str(path), 'classes': classes, 'findings': [], 'partial': False})
                elif partial:
                    findings.append({'path': str(path), 'findings': [], 'partial': True})
        if inventory_error and not unscreened:
            unscreened = 1
            meta['trigger'] = meta['trigger'] or 'd'
        if rc == 3:
            verdict = 'failed'
        elif hits or unscreened:
            verdict, rc = 'blocked', 1
    with set_guard(s):
        callfile.write_text(''.join(json.dumps(c) + '\n' for c in calls))
    with set_guard(s):
        findingsfile.write_text(''.join(json.dumps(f) + '\n' for f in findings))
    register = s / 'sensitive_register.tsv'
    surface.check(register)
    register_hash = digest(register.read_bytes()) if register.exists() else '-'
    count = len(inventory.read_text().splitlines())
    try:
        input_hash = digest(source.read_bytes())
    except OSError:
        input_hash = None
    # No invented hashes when an unreadable input prevents certification.
    text = 'failed' if verdict == 'failed' or input_hash is None or inventory_error else ' '.join([verdict, input_hash, files.name,
            digest(files.read_bytes()), digest(inventory.read_bytes()), policy_hash, register_hash, str(count)])
    with set_guard(s):
        atomic(cert, text + '\n')
    ms = int((time.monotonic()-start)*1000)
    file_count = min(999999, len(paths) + remainder)
    unscreened = min(999999, unscreened)
    meta.update(exit=rc, files=file_count, hits=hits, unscreened=unscreened, calls=len(calls), ms=ms)
    with set_guard(s):
        dump(meta_path, meta)
    return rc, f'SCREEN {ident} {verdict} files={file_count} hits={hits} unscreened={unscreened} calls={len(calls)} ms={ms if ms <= 999999999 else "?"}'


def diagnostic(s, ident, reason):
    # Diagnostics are best effort: a failed capture must never escape to stderr.
    try:
        if s is not None and s.is_dir():
            p = s / f'{ident}_local_error.json'
            if not p.exists() and not p.is_symlink():
                with set_guard(s):
                    dump(p, {'reason': reason})
            target = s / f'{ident}_meta.json'
            if not target.exists() and not target.is_symlink():
                with set_guard(s):
                    dump(target, {'reason': reason, 'exit': 99})
    except ClaimError:
        raise
    except Exception:
        pass


def run(argv):
    # Obtain only bounded display tokens before argument validation; never echo inputs.
    mode = argv[2] if len(argv) > 2 and argv[2] in MODES else 'status'
    ident = argv[4] if len(argv) > 4 else 'invalid'
    safe_id = re.sub('[^A-Za-z0-9_-]', '_', ident[:40]) or 'invalid'
    if not safe_id[0].isalnum():
        safe_id = 'x' + safe_id[1:]
    rc, sha, ms, line, s = 99, '-', 0, None, None
    try:
        s = absolute(argv[3]) if len(argv) > 3 else None
        if s is not None:
            with set_guard(s):
                pass
        args = parser(mode).parse_args(argv[2:])
        args.floor = argv[1]
        s = absolute(args.set)
        if not s.is_dir():
            raise Refusal('set missing')
        if not ID.fullmatch(ident):
            raise Refusal('invalid lane id')
        if mode != 'status':
            args.surface = ReadSurface(s)
            for key in ('file', 'stdin', 'query', 'schema', 'allow', 'input', 'files', 'root', 'policy', 'questions'):
                values = getattr(args, key, None)
                for value in values if isinstance(values, list) else [values] if values else []:
                    args.surface.check(value, schema=key == 'schema')
            if os.environ.get('SENSITIVE_POLICY'):
                args.surface.check(os.environ['SENSITIVE_POLICY'])
        begin = time.monotonic()
        if mode == 'status':
            rc, sha = status(s, ident, args)
        elif mode == 'screen':
            rc, line = screen(s, ident, args)
        elif mode in {'anchors', 'project'}:
            meta_path = s / f'{ident}_local_meta.json'
            meta = read_json(meta_path) if meta_path.exists() else {'mode': 'chat', 'sensitive': False}
            if mode == 'anchors':
                rc, line = resolve(s, ident, args, meta)
            else:
                sha, rc = project(s, ident, args, meta), 0
        else:
            rc, sha = call(s, ident, args)
        ms = int((time.monotonic() - begin)*1000)
        if mode == 'status' and sha == '-':
            ms = 0
    except ClaimError:
        raise
    except Exception as e:
        # The CLI boundary also contains malformed metadata and unexpected failures.
        rc, sha, ms, line = 99, '-', 0, None
        diagnostic(s, safe_id, str(e) if isinstance(e, Refusal) else 'invalid or missing input')
    try:
        if s is not None and s.is_dir():
            path = s / f'{safe_id}_exit'
            with set_guard(s):
                if not path.exists() and not path.is_symlink():
                    atomic(path, str(rc) + '\n')
    except ClaimError:
        raise
    except Exception:
        rc, sha, ms, line = 99, '-', 0, None
        diagnostic(s, safe_id, 'exit capture unavailable')
    if mode == 'anchors' and line is None:
        line = f'ANCHORS {safe_id} ok=0 bad=0 answers=0 verdict=error'
    if mode == 'screen' and line is None:
        line = f'SCREEN {safe_id} failed files=0 hits=0 unscreened=0 calls=0 ms=0'
    if line is None:
        alias = ('gemma' if mode in {'chat', 'summarise'} else 'embed') if mode in {'chat', 'summarise', 'embed', 'rank'} and sha != '-' else '-'
        line = f'LOCAL {safe_id} {mode}/{alias} exit={rc} ms={ms if ms <= 999999999 else "?"} sha={sha}'
    if len(line.encode()) > 160:
        rc = 99
        line = f'LOCAL {safe_id} {mode}/- exit=99 ms=0 sha=-'
    print(line)
    return rc


if __name__ == '__main__':
    try:
        sys.exit(run(sys.argv[1:]))
    except ClaimError as exc:
        print(exc)
        sys.exit(exc.code)
