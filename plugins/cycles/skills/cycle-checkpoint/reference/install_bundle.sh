#!/usr/bin/env bash
# Plan ownership and rollback before copying any bundle file.
set -euo pipefail
SOURCE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd -P)
exec "${CYCLE_PYTHON:?CYCLE_PYTHON is unset; export the profile\'s Python binding (hub-context.md)}" - "$SOURCE" "$@" <<'PY'
import datetime, hashlib, os, re, subprocess, sys, tarfile
from pathlib import Path

MANIFEST = 'skills/cycle-checkpoint/reference/bundle_manifest.sha256'
STUBS = 'skills/cycle-checkpoint/reference/bundle_stubs.sha256'
def fail(message):
    raise ValueError(message)
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def safe(root, rel, stub=False):
    p = Path(rel)
    if (p.is_absolute() or '..' in p.parts or not p.parts or
        p.parts[0] not in (('skills', 'agents', 'stubs') if stub else ('skills', 'agents'))):
        fail('unsafe manifest path')
    target = root / p
    for q in [target, *target.parents]:
        if q.is_symlink(): fail('symlink in bundle path')
        if q == root: break
    return target

def read_manifest(root, path, stub=False):
    entries = {}
    for line in path.read_text().splitlines():
        m = re.fullmatch(r'([0-9a-f]{64})  (.+)', line)
        if not m or m[2] in entries: fail('invalid manifest')
        safe(root, m[2], stub)
        entries[m[2]] = m[1]
    return entries

def owned(rel):
    return 'agents' if rel.startswith('agents/') else '/'.join(rel.split('/')[:2])
def regular_files(root, directories):
    result = set()
    for rel in sorted(directories):
        base = safe(root, rel)
        if not base.exists(): continue
        if not base.is_dir(): fail('bundle directory is not a directory')
        for directory, dirs, names in os.walk(base, followlinks=False):
            dirs[:] = [d for d in dirs if not (Path(directory) / d).is_symlink()]
            for name in names:
                p = Path(directory) / name
                if p.is_file() and not p.is_symlink(): result.add(p.relative_to(root).as_posix())
    return result

def main():
    args = sys.argv[1:]
    source = Path(args.pop(0))
    if not args: fail('usage: install_bundle.sh <hub-root> [options]')
    hub = Path(args.pop(0)).resolve(strict=True)
    dest = hub / '.claude'
    if dest.is_symlink(): fail('symlink destination')
    mode = legacy = backup = None
    dirty_ok = keep = False
    while args:
        a = args.pop(0)
        if a == '--mode': mode = args.pop(0)
        elif a == '--legacy-manifest': legacy = Path(args.pop(0))
        elif a == '--backup': backup = Path(args.pop(0))
        elif a == '--dirty-ok': dirty_ok = True
        elif a == '--keep-modified': keep = True
        else: fail('unknown option')
    if mode not in (None, 'fresh', 'upgrade'): fail('invalid mode')
    new = read_manifest(source, source / MANIFEST)
    shipped = dict(new)
    shipped[MANIFEST] = digest(source / MANIFEST)
    stub_entries = read_manifest(source, source / STUBS, True) if (source / STUBS).is_file() else {}
    copies = {r: r for r in shipped}
    stub_targets = set()
    for r, h in stub_entries.items():
        target = 'skills/' + r[len('stubs/'):] if r.startswith('stubs/') else r
        safe(dest, target)
        if target in new: fail('stub overlaps active manifest')
        copies[target] = r
        shipped[r] = h
        stub_targets.add(target)
    if stub_entries or (source / STUBS).is_file():
        copies[STUBS] = STUBS
        shipped[STUBS] = digest(source / STUBS)
    for r, h in shipped.items():
        p = safe(source, r, True)
        if not p.is_file() or digest(p) != h: fail('source bundle drift')
    newdirs = {owned(r) for r in copies}
    previous_path = safe(dest, MANIFEST)
    has_manifest = previous_path.is_file()
    existing_dirs = any(safe(dest, d).exists() for d in newdirs)
    if not has_manifest and existing_dirs and not (mode == 'upgrade' and legacy is not None):
        if mode == 'fresh': fail('fresh destination already contains bundle directories')
        fail('unversioned destination; pass --legacy-manifest <path>')
    mode = mode or ('upgrade' if has_manifest else 'fresh')
    if mode == 'fresh' and existing_dirs: fail('fresh destination already contains bundle directories')
    if mode == 'upgrade' and not has_manifest and legacy is None: fail('upgrade needs a previous manifest')
    previous = read_manifest(dest, previous_path if has_manifest else legacy) if mode == 'upgrade' else {}
    old_stubs = safe(dest, STUBS)
    if mode == 'upgrade' and old_stubs.is_file():
        for r, h in read_manifest(dest, old_stubs, True).items():
            target = 'skills/' + r[len('stubs/'):] if r.startswith('stubs/') else r
            previous.setdefault(target, h)
        previous.setdefault(STUBS, digest(old_stubs))
    # The manifest itself is installation metadata and must always be refreshed.
    if has_manifest: previous[MANIFEST] = digest(previous_path)
    directories = newdirs | {owned(r) for r in previous}
    present = regular_files(dest, directories)
    extras = present - set(previous) - set(copies)
    modified = set()
    deletes, writes = [], []
    for r, h in previous.items():
        p = safe(dest, r)
        if p.exists() and not p.is_file(): fail('non-file at manifest path')
        if p.is_file() and digest(p) != h:
            modified.add(r)
        elif p.is_file() and r not in copies:
            deletes.append(r)
    for r, src in copies.items():
        p = safe(dest, r)
        if p.exists() and not p.is_file(): fail('non-file at install path')
        if r in modified: continue
        # New manifest paths do not confer ownership of pre-existing local files.
        if p.exists() and r not in previous:
            modified.add(r)
            continue
        writes.append(r)
    if modified and not keep:
        fail(f'locally changed files modified={len(modified)} first={min(modified)}; pass --keep-modified')
    replacing = sorted(set(deletes) | {r for r in writes if (dest / r).exists()})
    git = subprocess.run(['git', '-C', str(hub), 'rev-parse', '--is-inside-work-tree'], capture_output=True, text=True)
    is_git = git.returncode == 0 and git.stdout.strip() == 'true'
    if is_git:
        status = subprocess.run(['git', '-C', str(hub), 'status', '--porcelain', '--', '.claude'], capture_output=True, text=True)
        if status.returncode: fail('cannot read destination Git status')
        if status.stdout and not dirty_ok: fail('dirty destination; pass --dirty-ok')
    if backup is not None:
        if not backup.is_absolute(): fail('backup must be an absolute directory outside .claude')
        backup = backup.resolve()
        if backup == dest or dest in backup.parents: fail('backup must be outside .claude')
    if not is_git and replacing and backup is None: fail('replacement requires --backup <abs dir outside .claude>')
    # Removing a file, adding one, or replacing one that cannot be opened for writing takes
    # write access to its directory; a writable file is rewritten in place and needs none.
    removing = set(deletes)
    removed_paths = {dest / r for r in removing}
    for r in sorted(removing | set(writes)):
        p = dest / r
        if r not in removing and p.is_file() and os.access(p, os.W_OK): continue
        q = p.parent
        while not q.exists() or q in removed_paths: q = q.parent
        if not q.is_dir(): fail('bundle directory is not a directory')
        if not os.access(q, os.W_OK | os.X_OK): fail(f'destination is not writable: {r}')
    # All refusals above precede the first write, including backup creation.
    if replacing and backup is not None:
        backup.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
        with tarfile.open(backup / f'bundle-backup-{stamp}.tar', 'x') as archive:
            for r in replacing: archive.add(dest / r, arcname=r, recursive=False)
    for r in deletes: (dest / r).unlink()
    for r in writes:
        p = dest / r
        p.parent.mkdir(parents=True, exist_ok=True)
        # -f: a file that cannot be opened for writing (mode 444) is removed and written anew.
        subprocess.run(['cp', '-f', '--preserve=mode', '--', str(source / copies[r]), str(p)], check=True, capture_output=True)
    # Remove only empty, formerly owned directories. Unknown files survive.
    parents = {p for r in deletes for p in (dest / r).parents if p != dest and dest in p.parents}
    for p in sorted(parents, key=lambda p: len(p.parts), reverse=True):
        if p == dest / 'skills': continue
        try: p.rmdir()
        except OSError: pass
    result = subprocess.run(['bash', str(source / 'skills/cycle-checkpoint/reference/check_bundle.sh'), str(dest)], capture_output=True, text=True)
    out = result.stdout.strip()
    if '\n' in out or not out.startswith('BUNDLE '): fail('checker did not return one bundle line')
    rc = int(result.returncode != 0)
    if out.startswith('BUNDLE OK'):
        out += f' extra={len(extras)} modified={len(modified)}'
    elif modified:
        out += f' modified={len(modified)}'
    # Keeping local changes waives only drift attributable to those changes.
    if keep and modified:
        check_entries = read_manifest(dest, dest / MANIFEST)
        remaining = [r for r, h in check_entries.items() if r not in modified and
                     (not (dest / r).is_file() or digest(dest / r) != h)]
        if not remaining and not extras: rc = 0
    print(out)
    return rc
try:
    sys.exit(main())
except (OSError, ValueError, IndexError, subprocess.CalledProcessError, tarfile.TarError) as e:
    print('BUNDLE FAIL ' + ' '.join(str(e).splitlines()))
    sys.exit(1)
PY
