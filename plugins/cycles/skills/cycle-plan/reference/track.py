"""Classify a planned or measured change against the set's frozen Tracks row."""
import argparse
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True

KEYS = {'min': 'MIN', 'quick': 'QUICK', 'standard': 'STANDARD', 'full': 'FULL_PATHS',
        'standard-paths': 'STANDARD_PATHS', 'publish': 'PUBLISH', 'collect': 'COLLECT', 'hold': 'HOLD'}
SPECIALISTS = ('architecture', 'migration', 'security', 'concurrency', 'statistics', 'acceptance')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def glob(pattern):
    require(pattern and not re.search(r'[\s,|]', pattern) and not pattern.startswith('/')
            and '..' not in pattern.split('/'), 'bad glob')
    fragments = []
    for token in re.findall(r'\*\*/|\*\*|\*|\?|.', pattern):
        fragments.append({'**/': '(?:.*/)?', '**': '.*', '*': '[^/]*',
                          '?': '[^/]'}.get(token, re.escape(token)))
    return re.compile(''.join(fragments), re.DOTALL)


def rules(row):
    require(row['min'] in ('standard', 'full'), 'min')
    limits = {}
    for key in ('quick', 'standard'):
        match = re.fullmatch(r'files:([0-9]+),lines:([0-9]+)', row[key])
        require(match, key)
        limits[key] = tuple(map(int, match.groups()))
    require(all(q <= s for q, s in zip(limits['quick'], limits['standard'])), 'quick')
    patterns = {}
    for key in ('full', 'standard-paths', 'publish', 'hold', 'collect'):
        values = row[key].split(',') if row[key] else []
        require(key != 'collect' or len(values) <= 1, key)
        try:
            patterns[key] = [glob(value) for value in values]
        except ValueError as error:
            raise ValueError(key) from error
    return limits, patterns


def resolve_row(value):
    """Return the preflight bindings and offending token (if any)."""
    if value is None or value.strip() == 'off':
        return {}, None
    row = {}
    try:
        for token in value.split(';'):
            key, sep, setting = token.strip().partition('=')
            require(sep and key in KEYS and key not in row, token.strip() or 'Tracks')
            row[key] = setting
        for key in ('min', 'quick', 'standard'):
            require(key in row, key)
        row = {key: row.get(key, '') for key in KEYS}
        rules(row)
        error = None
    except ValueError as exc:
        key = str(exc)
        error = f'{key}={row[key]}' if key in row else key
        row = dict.fromkeys(KEYS, '')
        row['min'] = 'full'
    return {'CYCLE_TRACK_' + suffix: row[key] for key, suffix in KEYS.items()}, error


def frozen(folder):
    bindings = {}
    inside = False
    repeated = set()
    for line in (folder / 'hub_context.md').read_text().splitlines():
        if line.startswith('## '):
            inside = line == '## Bindings'
        elif inside and '=' in line:
            key, value = line.split('=', 1)
            if key in bindings:
                repeated.add(key)
            bindings[key] = value
    row = {k.removeprefix('CYCLE_TRACK_'): v for k, v in bindings.items()
           if k.startswith('CYCLE_TRACK_')}
    if 'MIN' not in row:
        return bindings, 'no-row', (), {}
    try:
        require(set(row) == set(KEYS.values()) and not any(
            k.startswith('CYCLE_TRACK_') for k in repeated), 'track keys')
        limits, patterns = rules({k: row[v] for k, v in KEYS.items()})
        return bindings, row['MIN'], limits, patterns
    except ValueError:
        return bindings, 'invalid-row', (), {}


def checklist(path):
    result = {}
    for line in path.read_text().splitlines():
        key, sep, value = line.partition(': ')
        require(sep and key not in result, 'trigger row')
        if key in ('items', 'repos'):
            require(re.fullmatch('[0-9]+', value), 'trigger count')
            result[key] = int(value)
        else:
            choice, sep, reason = value.partition(' — ')
            allowed = ('expensive', 'cheap') if key == 'undo' else ('yes', 'no')
            require(sep and reason.strip() and choice in allowed, 'trigger value')
            result[key] = choice
    require(set(result) == {*SPECIALISTS, 'undo', 'items', 'repos', 'external', 'release'},
            'trigger keys')
    return result


@dataclass
class Change:
    paths: set = field(default_factory=set)
    lines: int = 0
    binary: bool = False
    rename: bool = False
    release: bool = False


def planned(path):
    change = Change()
    for line in path.read_text().splitlines():
        fields = line.split('\t')
        kind = fields[0]
        require((kind in ('A', 'M', 'D') and len(fields) == 3) or
                (kind == 'R' and len(fields) == 4), 'planned row')
        count, *paths = fields[1:]
        for name in paths:
            require(name and not name.startswith('/') and '..' not in name.split('/')
                    and '\x00' not in name, 'planned path')
            name = str(Path(name))
            require(name != '.' and name not in change.paths, 'duplicate or empty path')
            change.paths.add(name)
        if count == 'bin':
            change.binary = True
        else:
            require(re.fullmatch('[0-9]+', count), 'planned count')
            change.lines += int(count)
        if kind == 'R' and any(not p.endswith('.md') for p in paths):
            change.rename = True
    return change


def repo_root(folder, repo):
    mapping = {}
    for line in (folder / 'repos.tsv').read_text().splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        fields = line.split('\t')
        require(len(fields) == 2, 'repo map')
        key, root = fields
        require(re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]*', key) and key not in mapping
                and os.path.isabs(root) and root not in mapping.values(), 'repo map')
        mapping[key] = root
    require(repo in mapping, 'repo')
    return Path(mapping[repo])


def git(root, *args):
    result = subprocess.run(['git', '--literal-pathspecs', '-C', root, *args],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    require(result.returncode == 0, 'git input')
    return result.stdout


def version_pattern(path):
    name = Path(path).name
    if name in ('package.json', 'plugin.json', 'marketplace.json'):
        field_pattern = rb'(?<!\\)"version"\s*:'
    elif name == 'pyproject.toml':
        field_pattern = rb"""^\s*(?:(?:project|tool\s*\.\s*poetry)\s*\.\s*)?(?:version|"version"|'version')\s*="""
    elif name in ('_version.py', '__init__.py'):
        field_pattern = rb'^\s*__version__\s*(?::[^=]+)?='
    elif name == 'SKILL.md':
        field_pattern = rb"""^\s*(?:version|"version"|'version')\s*:"""
    else:
        return None
    return re.compile(field_pattern)


def inline_version(content, markdown):
    if markdown:
        prefix = re.match(rb'^[^:]+:\s*\{', content)
        separator = b':'
    else:
        prefix = re.match(rb'^\s*(?:project|tool\s*\.\s*poetry)\s*=\s*\{', content)
        separator = b'='
    if not prefix:
        return False
    key = rb"""[{,]\s*(?:version|"version"|'version')\s*"""
    return re.compile(key + separator).search(content, prefix.end() - 1) is not None


def inspect_patch(patch, path):
    """Full hunk context supplies the content prefix on each side of the diff."""
    field = version_pattern(path)
    markdown = Path(path).name == 'SKILL.md'
    states = {b'-': 'first', b'+': 'first'}
    remaining = {b'-': 8000, b'+': 8000}
    release = False
    changed_lines = 0
    hunk = False
    for line in patch.split(b'\n'):
        if line.startswith(b'diff --git '):
            hunk = False
        elif line.startswith(b'@@ '):
            hunk = True
        elif hunk and line[:1] in (b' ', b'+', b'-'):
            mark, content = line[:1], line[1:]
            changed_lines += mark != b' '
            for side in states if mark == b' ' else (mark,):
                size = remaining[side]
                if b'\0' in content[:size]:
                    return True, False, 0
                remaining[side] = max(0, size - len(content) - 1)
                if markdown:
                    delimiter = content.rstrip() == b'---'
                    if states[side] == 'first':
                        states[side] = 'header' if delimiter else 'body'
                        continue
                    if delimiter:
                        states[side] = 'body'
                    if states[side] != 'header':
                        continue
                if field and mark != b' ' and (field.search(content) or (
                        (markdown or Path(path).name == 'pyproject.toml') and inline_version(content, markdown))):
                    release = True
    return False, release, changed_lines


def measured(root, base, head):
    require(all(re.fullmatch('[0-9a-fA-F]{4,64}', sha) for sha in (base, head)), 'revision')
    revisions = f'{base}...{head}'
    options = ('diff', '--no-ext-diff', '--no-textconv')
    change = Change()
    # Force text so attributes cannot hide a hunk or classify a blob. The
    # NUL-delimited stats carry the original paths, even for quoted headers.
    output = git(root, *options, '--numstat', '-z', '--no-renames', '--text',
                 '--no-color', '--diff-algorithm=myers', '--submodule=short',
                 '-U2147483647', '-p', revisions, '--')
    if not output:
        return change
    stats, patch = output.split(b'\0\0', 1)
    # A file-type change has two consecutive patches with the same header.
    patches = re.split(rb'(?m)^(?=diff --git )', patch)[1:]
    index = 0
    has_add = has_delete = False
    for entry in stats.split(b'\0'):
        added, removed, raw = entry.split(b'\t', 2)
        path = os.fsdecode(raw)
        change.paths.add(path)
        section = patches[index]
        index += 1
        header = section.split(b'\n', 1)[0] + b'\n'
        if index < len(patches) and patches[index].startswith(header):
            section += patches[index]
            index += 1
        has_add |= b'\nnew file mode ' in section
        has_delete |= b'\ndeleted file mode ' in section
        binary, release, changed_lines = inspect_patch(section, path)
        if b'\nold mode ' in section and b'\n@@ ' not in section:
            # A chmod-only patch has no hunk from which to read the prefix.
            binary = b'\0' in git(root, 'cat-file', 'blob', f'{head}:{path}')[:8000]
        change.binary |= binary
        if not binary:
            # Numstat can still report '-' for a forced-text patch.
            change.lines += changed_lines if added == b'-' else int(added) + int(removed)
            change.release |= release
    if not (has_add and has_delete):
        return change
    entries = iter(git(root, *options, '--name-status', '-z', '-M50%', revisions, '--').split(b'\0')[:-1])
    for status in entries:
        old = next(entries)
        if status.startswith(b'R'):
            new = next(entries)
            if not (old.endswith(b'.md') and new.endswith(b'.md')):
                change.rename = True
    return change


def builtin(path, root, bindings):
    hub = Path(bindings.get('CYCLE_HUB_ROOT') or root)
    def bound(key):
        value = bindings.get(key)
        return value and root / path == hub / value
    parts = Path(path).parts
    if bound('CYCLE_BACKLOG_INDEX') or path.startswith('.claude/cycle/next/'):
        return False
    return ('hooks' in parts[:-1] or '.claude-plugin' in parts[:-1]
            or path.startswith('.claude/cycle/') or glob('.claude/settings*.json').fullmatch(path)
            or any(bound(k) for k in ('CYCLE_PROFILE', 'WRITE_POLICY', 'READ_POLICY',
                                      'PROTECTED_ROOTS', 'CYCLE_DOC_POLICY', 'SENSITIVE_POLICY',
                                      'CYCLE_ROUTER_POLICY') if bindings.get(k) != 'none'))


def classify(args):
    candidate = args.command == 'candidate'
    require(not candidate or (args.planned and args.commissioned is None), 'usage')
    bindings, minimum, limits, patterns = frozen(args.folder)
    root = repo_root(args.folder, args.repo)
    triggers = checklist(args.triggers)
    require((args.base is None) == (args.head is None), 'base and head required together')
    change = planned(args.planned) if args.planned else measured(root, args.base, args.head)
    def matches(key):
        return any(g.fullmatch(p) for g in patterns.get(key, ()) for p in change.paths)

    full = [
        ('no-row', minimum == 'no-row'), ('invalid-row', minimum == 'invalid-row'),
        ('min', not candidate and minimum == 'full'),
        ('full-path', matches('full') or any(builtin(p, root, bindings) for p in change.paths)),
        ('trigger', any(triggers[k] == 'yes' for k in SPECIALISTS)),
        ('external', triggers['external'] == 'yes'), ('release', change.release or triggers['release'] == 'yes'),
        ('files', limits and len(change.paths) > limits['standard'][0]),
        ('lines', limits and change.lines > limits['standard'][1]),
        ('repos', triggers['repos'] > 1)]
    standard = [('min', not candidate and minimum == 'standard'), ('standard-path', matches('standard-paths')),
                ('undo', triggers['undo'] == 'expensive'), ('items', triggers['items'] > 1),
                ('binary', change.binary), ('rename', change.rename)]
    if candidate and limits:
        quick_files, quick_lines = limits['quick']
        standard.extend([('quick-files', len(change.paths) > quick_files),
                         ('quick-lines', change.lines > quick_lines)])
    why = [key for key, hit in full if hit]
    floor = 'full' if why else 'standard'
    if not why:
        why = [key for key, hit in standard if hit]
    if candidate:
        track = floor if why else 'quick'
        print(f'CANDIDATE track={track} files={len(change.paths)} lines={change.lines} '
              f'why={",".join(why) or "none"}')
        return 0
    route = 'default'
    if matches('publish'):
        route = 'collect' if patterns['collect'] else 'hold'
    print(f'TRACK floor={floor} files={len(change.paths)} lines={change.lines} '
          f'why={",".join(why) or "none"} route={route}')
    return 3 if route == 'hold' else 0


SECTIONS = ('Plain-English summary', 'Commission and criteria', 'Track', 'Change',
            'Verification', 'Decisions', 'Follow-ups', 'Delivery', 'Audit')
LEVEL = r'(?:quick|standard|full)'
AUDIT = 'audit: none — the quick track is off in this release'


def record_section(name, lines, criteria):
    require(lines, 'section-empty')
    if name == 'Commission and criteria':
        for line in lines:
            if re.match(r'C[0-9]', line):
                key, sep, value = line.partition(':')
                require(re.fullmatch(r'C[1-9][0-9]*', key) and sep and value.strip()
                        and key not in criteria, 'criterion')
                criteria.add(key)
        require(criteria, 'criterion')
    elif name == 'Track':
        found = False
        for line in lines:
            if line.startswith('TRACK'):
                require(re.fullmatch(f'TRACK commissioned={LEVEL} floor={LEVEL} effective={LEVEL}', line), 'track')
                found = True
        require(found, 'track')
    elif name == 'Change':
        require(lines[0] == 'numstat:', 'numstat')
        block = 'numstat'
        rows = 0
        for line in lines[1:]:
            if line == 'name-status:' and block == 'numstat':
                require(rows, block)
                block, rows = 'name-status', 0
                continue
            fields = line.split('\t')
            if block == 'numstat':
                require(len(fields) == 3 and fields[2] and (fields[:2] == ['-', '-']
                        or all(re.fullmatch(r'[0-9]+', value) for value in fields[:2])), block)
            else:
                require((len(fields) == 2 and re.fullmatch('[ADMTUXB]', fields[0])
                         or len(fields) == 3 and re.fullmatch('[RC][0-9]{1,3}', fields[0])
                         and int(fields[0][1:]) <= 100)
                        and all(fields[1:]), block)
            rows += 1
        require(rows, block)
        require(block == 'name-status', 'name-status')
    elif name == 'Verification':
        verified = set()
        for line in lines:
            fields = [value.replace(r'\|', '|').strip() for value in re.split(r'(?<!\\)\|', line)]
            require(len(fields) == 5 and fields[0] in criteria, 'verification')
            for code, value in zip(('command', 'capture', 'sha256', 'result'), fields[1:]):
                require(value and (code != 'sha256' or re.fullmatch('[0-9a-fA-F]{64}', value)), code)
            verified.add(fields[0])
        require(verified == criteria, 'verification-missing')
    elif name == 'Delivery':
        entries = [line for line in lines if line.startswith('PR:')]
        require(len(entries) == 1 and entries[0][3:].strip(), 'pr')
    elif name == 'Audit':
        require(lines == [AUDIT], 'audit')


def record_check(path):
    lines = path.read_text(encoding='utf-8').splitlines()
    criteria = set()
    try:
        require(lines and re.fullmatch(r'# Quick record — \S.*', lines[0]), 'title')
        require(len(lines) >= 2 and lines[1].startswith('Status: ') and lines[1][8:].strip(), 'status')
        headings = {line[3:] for line in lines if line.startswith('## ')}
        index = 0
        content = []
        for line in lines[2:]:
            if line.startswith('## '):
                if index:
                    record_section(SECTIONS[index-1], content, criteria)
                name = line[3:]
                require(name in SECTIONS, 'section-unknown')
                require(name not in SECTIONS[:index], 'section-repeated')
                if name != SECTIONS[index]:
                    raise ValueError('section-order' if SECTIONS[index] in headings else 'section-missing')
                index += 1
                content = []
            elif line.strip():
                require(index, 'section-order')
                content.append(line)
        if index:
            record_section(SECTIONS[index-1], content, criteria)
        require(index == len(SECTIONS), 'section-missing')
    except ValueError as error:
        print(f'RECORD fail why={error}')
        return 3
    print('RECORD ok')
    return 0


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError('usage')


def main():
    if sys.argv[1:2] == ["record-check"]:
        require(len(sys.argv) == 3, "usage")
        return record_check(Path(sys.argv[2]))
    parser = Parser(add_help=False, allow_abbrev=False)
    parser.add_argument('command', choices=['classify', 'candidate'])
    parser.add_argument('folder', type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--planned', type=Path)
    mode.add_argument('--base')
    parser.add_argument('--head')
    parser.add_argument('--repo', default='hub')
    parser.add_argument('--commissioned', choices=('quick', 'standard', 'full'))
    parser.add_argument('--triggers', type=Path, required=True)
    return classify(parser.parse_args())


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError) as error:
        reason = 'unreadable input' if isinstance(error, (OSError, UnicodeError)) else str(error)
        print('ERROR', reason, file=sys.stderr)
        sys.exit(2)
