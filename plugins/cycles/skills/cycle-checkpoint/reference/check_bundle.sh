#!/usr/bin/env bash
# Hash ownership, portability and frontmatter budgets; Python uses only the standard library.
set -euo pipefail
exec "${CYCLE_PYTHON:?CYCLE_PYTHON is unset; export the profile\'s Python binding (hub-context.md)}" - "$@" <<'PY'
import hashlib, os, re, subprocess, sys
from pathlib import Path

MANIFEST = 'skills/cycle-checkpoint/reference/bundle_manifest.sha256'
STUBS = 'skills/cycle-checkpoint/reference/bundle_stubs.sha256'
# The plugin's own wiring lies outside skills/ and agents/. Its hashes are kept in a list that the
# manifest covers like any other bundle file, so a change to the wiring also changes the manifest.
# Only these two files are covered: other things a plugin root may hold are not compared.
WIRING = 'skills/cycle-checkpoint/reference/plugin_files.sha256'
WIRING_FILES = ('.claude-plugin/plugin.json', 'hooks/hooks.json')
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def safe(root, rel, stub=False):
    p = Path(rel)
    if p.is_absolute() or '..' in p.parts or not p.parts or p.parts[0] not in (('skills', 'agents', 'stubs') if stub else ('skills', 'agents')):
        raise ValueError('unsafe manifest path')
    target = root / p
    if any(q.is_symlink() for q in [target, *target.parents] if q != root.parent):
        raise ValueError('symlink in bundle path')
    return target

def manifest(root, path, stub=False):
    result = {}
    for line in path.read_text().splitlines():
        m = re.fullmatch(r'([0-9a-f]{64})  (.+)', line)
        if not m or m[2] in result:
            raise ValueError('invalid manifest')
        safe(root, m[2], stub)
        result[m[2]] = m[1]
    return result

def files(root):
    result = []
    for name in ('skills', 'agents'):
        base = safe(root, name)
        if not base.exists():
            continue
        for directory, dirs, names in os.walk(base, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not (Path(directory) / d).is_symlink())
            for name in names:
                p = Path(directory) / name
                if p.is_file() and not p.is_symlink():
                    result.append(p.relative_to(root).as_posix())
    return sorted(result, key=os.fsencode)

def owned(rel):
    parts = Path(rel).parts
    return 'agents' if parts[0] == 'agents' else '/'.join(parts[:2])

def plugin_root(root, given):
    # A root that holds a plugin manifest directory is a plugin, whatever it is called. Without
    # one, only a directory called .claude is taken for a copy installation: that carries the list
    # but no wiring, and the hub may keep a hooks file of its own there. Every other root is
    # compared, so a plugin that has lost its wiring is reported and not taken for a copy.
    return os.path.lexists(root / '.claude-plugin') or '.claude' not in (root.name, given.name)

def wiring_file(root, rel):
    target = root / rel
    if target.is_symlink() or target.parent.is_symlink():
        raise ValueError('symlink in bundle path')
    return target

def wiring(root):
    # The list names wiring files only, once each. Which of them it names is compared with
    # what the root holds, so a file added or removed without a rewrite is reported.
    result = {}
    for line in safe(root, WIRING).read_text().splitlines():
        m = re.fullmatch(r'([0-9a-f]{64})  (.+)', line)
        if not m or m[2] in result or m[2] not in WIRING_FILES:
            raise ValueError('invalid plugin file list')
        result[m[2]] = m[1]
    return result

def write_wiring(root):
    present = [rel for rel in WIRING_FILES if os.path.lexists(wiring_file(root, rel))]
    for rel in present:
        if not (root / rel).is_file():
            raise ValueError('plugin file is not a regular file: ' + rel)
    target = safe(root, WIRING)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(''.join(f'{digest(root / rel)}  {rel}\n' for rel in present))

def frontmatter(text):
    # Scalar YAML used by skill frontmatter: plain/quoted, literal and folded blocks.
    lines = text.splitlines()
    if not lines or lines[0] != '---':
        return {}
    values, key, chunk = {}, None, []
    def finish():
        if key is None:
            return
        raw = chunk[0].strip()
        tail = chunk[1:]
        if re.fullmatch(r'[>|][+-]?[1-9]?', raw):
            indent = min((len(s) - len(s.lstrip()) for s in tail if s.strip()), default=0)
            tail = [s[indent:] for s in tail]
            if raw.startswith('|'):
                value = '\n'.join(tail)
            else:
                value = ''
                for i, s in enumerate(tail):
                    if i:
                        previous = tail[i - 1]
                        value += '\n' if not s or not previous or s.startswith(' ') or previous.startswith(' ') else ' '
                    value += s
            value = value.rstrip('\n') + ('' if '-' in raw else '\n')
        else:
            value = ' '.join(s.strip() for s in chunk).strip()
            if value.startswith('"') and value.endswith('"'):
                import json
                value = json.loads(value)
            elif value.startswith("'") and value.endswith("'"):
                value = value[1:-1].replace("''", "'")
            else:
                value = re.split(r'\s+#', value, maxsplit=1)[0]
        values[key] = value
    for line in lines[1:]:
        if line == '---':
            finish()
            return values
        m = re.match(r'^([\w-]+):\s*(.*)$', line)
        if m:
            finish()
            key, chunk = m[1], [m[2]]
        elif key is not None and (not line.strip() or line[0].isspace()):
            chunk.append(line)
    return {}

def main():
    args = sys.argv[1:]
    write = legacy = lint = budget = False
    root_arg = manifest_arg = None
    while args:
        a = args.pop(0)
        if a == '--write': write = True
        elif a == '--legacy': legacy = True
        elif a == '--lint': lint = True
        elif a == '--budget': budget = True
        elif a == '--manifest': manifest_arg = args.pop(0)
        elif a.startswith('-') or root_arg is not None: raise ValueError('usage')
        else: root_arg = a
    if root_arg is None or (legacy and not write) or (write and (lint or budget)):
        raise ValueError('usage')
    root = Path(root_arg).resolve(strict=True)
    mp = Path(manifest_arg) if manifest_arg else root / MANIFEST
    stubp = safe(root, STUBS)
    stubs = manifest(root, stubp, True) if stubp.is_file() and not legacy else {}
    stubs = {('skills/' + r[len('stubs/'):] if r.startswith('stubs/') else r): h for r, h in stubs.items()}
    def excluded(rel):
        return ((root / rel).absolute() == mp.absolute() or rel in stubs)
    is_plugin = plugin_root(root, Path(root_arg))
    if write and mp.is_symlink(): raise ValueError('symlink manifest')
    # A manifest written somewhere else describes the tree as it is, so the tree is not touched.
    if write and not legacy and manifest_arg is None and is_plugin:
        write_wiring(root)
    allfiles = files(root)
    current = [r for r in allfiles if legacy or not excluded(r)]
    if write:
        content = ''.join(f'{digest(root / r)}  {r}\n' for r in current)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(content)
        print(f'BUNDLE OK {len(current)} files manifest={digest(mp)[:12]}')
        return 0
    rc = 0
    if not mp.is_file():
        out = f'BUNDLE UNVERSIONED — no manifest at {mp}; run check_bundle.sh --write {root}'
        rc = 1
    else:
        entries = manifest(root, mp)
        dirs = {owned(r) for r in entries}
        missing = [r for r in entries if not (root / r).is_file()]
        changed = [r for r, h in entries.items() if (root / r).is_file() and digest(root / r) != h]
        extra = [r for r in current if r not in entries and owned(r) in dirs]
        if is_plugin:
            if not safe(root, WIRING).is_file():
                # Without the list the wiring cannot be compared, and that is never a pass.
                if WIRING not in missing: missing.append(WIRING)
            else:
                listed = wiring(root)
                for r in WIRING_FILES:
                    p = wiring_file(root, r)
                    if r not in listed:
                        if os.path.lexists(p): extra.append(r)
                    elif not p.is_file(): missing.append(r)
                    elif digest(p) != listed[r]: changed.append(r)
        differences = sorted(missing + changed + extra, key=os.fsencode)
        if differences:
            out = f'BUNDLE DRIFT changed={len(changed)} missing={len(missing)} extra={len(extra)} first={differences[0]}'
            rc = 1
        else:
            out = f'BUNDLE OK {len(entries)} files manifest={digest(mp)[:12]}'
    # Lint and budget cover bundle-owned directories only; a host's own skills are not the bundle's.
    if mp.is_file():
        owned_dirs = {owned(r) for r in manifest(root, mp)}
        allfiles = [r for r in allfiles if owned(r) in owned_dirs]
    skillfiles = sorted((p for p in root.glob('skills/*/SKILL.md') if owned(p.relative_to(root).as_posix()) in owned_dirs) if mp.is_file() else root.glob('skills/*/SKILL.md'), key=lambda p: os.fsencode(str(p)))
    fmfiles = skillfiles + sorted(root.glob('agents/*.md'))
    parsed = {}
    hits = 0
    for p in fmfiles:
        safe(root, p.relative_to(root).as_posix())
        text = p.read_text()
        try:
            fm = frontmatter(text)
        except (ValueError, TypeError):
            fm = {}
        parsed[p] = fm
        hits += sum(k not in fm for k in ('name', 'description'))
        hits += int(p.name == 'SKILL.md' and 'name' in fm and fm['name'] != p.parent.name)
        block = re.match(r'\A---\r?\n(.*?)^---(?:\r?\n|\Z)', text, re.M | re.S)
        hits += int(block is not None and '{' * 2 in block[1])
        hits += int(len(fm.get('description', '')) + len(fm.get('when_to_use', '')) > 1536)
    if lint:
        for r in (entries if mp.is_file() else ()):
            if Path(r).match('skills/*/reference/forge/*.md'):
                p = root / r
                hits += int(not p.is_file() or 'verified against:' not in '\n'.join(p.read_text().splitlines()[:3]))
        # Assemble the expression so the checker does not lint its own pattern literal.
        pattern = '|'.join(('S' + 'eb', 'SEB' + '-GATE', 'pba' + '-scratch', 'P' + 'BA',
                            'Soci' + 'era', 'fa' + 'net', r'git\.' + 'fa' + r'net\.world'))
        for r in allfiles:
            if ('fixtures' in Path(r).parts or
                Path(r).name == 'run_checkpoint_corpus.sh'):
                continue
            result = subprocess.run(['grep', '-nwE', pattern, str(root / r)], capture_output=True)
            if result.returncode not in (0, 1): raise ValueError('grep failed')
            hits += len(result.stdout.splitlines())
        # The default effort of the supervisor: both rows of the role table and each skill that names or checks it.
        # No cycle skill sets its own effort.
        roles = root / 'skills/cycle-plan/reference/claude-roles.md'
        if roles.is_file():
            rows = [l for l in roles.read_text().splitlines() if l.startswith('| Supervisor of ')]
            hits += int(len(rows) != 2) + sum(not l.endswith('| `medium` |') for l in rows)
            need = {'cycle-spec': '', 'cycle-plan': '`supervisor=medium`',
                    'cycle-implement': 'Opus supervision defaults to `medium`', 'cycle-review': '"$CLAUDE_EFFORT"'}
            for p in skillfiles:
                if p.parent.name in need:
                    hits += int('effort' in parsed[p]) + int(need[p.parent.name] not in p.read_text())
        out += f' lint={hits}'
        rc |= int(hits > 0)
    if budget:
        failure = None
        caps = {'cycle-spec': (150, 12000),
                'cycle-plan': (240, 18000),
                'cycle-implement': (240, 18000),
                'cycle-review': (240, 18000),
                'cycle-checkpoint': (200, 14000), 'cycle-docs': (130, 9000)}
        for p in skillfiles:
            r = p.relative_to(root).as_posix()
            lc, bc = (10, None) if r in stubs else caps.get(p.parent.name, (None, None))
            data, fm = p.read_bytes(), parsed[p]
            lines, size = data.count(b'\n'), len(data)
            d, w = len(fm.get('description', '')), len(fm.get('when_to_use', ''))
            if p.parent.name == 'cycle-spec' and bc is not None and size > bc:
                failure = f'FAIL:{r} bytes={size} cap={bc}'
                break
            if (lc is not None and lines > lc) or d > 500 or w > 300 or d + w > 1536:
                failure = f'FAIL:{r} lines={lines} cap={lc if lc is not None else "none"} (bytes={size} informational) description={d}/500 when_to_use={w}/300 combined={d + w}/1536'
                break
        out += ' budget=' + (failure or 'OK')
        rc |= int(failure is not None)
    print(out)
    return rc
try:
    sys.exit(main())
except (OSError, ValueError, IndexError) as e:
    print('BUNDLE FAIL ' + ' '.join(str(e).splitlines()))
    sys.exit(1)
PY
