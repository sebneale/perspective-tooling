"""Read-only skill inventory; package contents are never imported or executed.

The digest is SHA-256 of UTF-8 JSON: an array of [path, sha256, kind,
executable] arrays sorted by path, with ensure_ascii=True and separators
(',', ':'), and no trailing newline. Root and frontmatter are not extra inputs.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ..model import EvalConfigError
from ..security import DEFAULT_ALLOWED_ROOTS, PathRefused, ValidatedPath, read_validated, validate_path

MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_FILES = 4096
MAX_ENTRIES = 8192


@dataclass(frozen=True, slots=True)
class PackageFile:
    path: str
    sha256: str
    kind: Literal['skill', 'reference', 'hook', 'script', 'other']
    executable: bool


@dataclass(frozen=True, slots=True)
class SkillPackage:
    root: Path
    name: str | None
    version: str | None
    files: tuple[PackageFile, ...]
    digest: str


def _kind(path: Path, executable: bool) -> Literal['skill', 'reference', 'hook', 'script', 'other']:
    if path.as_posix() == 'SKILL.md':
        return 'skill'
    if 'hooks' in path.parts:
        return 'hook'
    if path.suffix in ('.sh', '.bash', '.py') or executable:
        return 'script'
    if path.parts[0] == 'reference':
        return 'reference'
    return 'other'


def _frontmatter(data: bytes) -> tuple[str | None, str | None]:
    try:
        lines = data.decode('utf-8-sig').splitlines()
    except UnicodeError:
        raise EvalConfigError('invalid SKILL.md UTF-8') from None
    values: dict[str, str | None] = {}
    if lines and lines[0].rstrip() == '---':
        for line in lines[1:]:
            if line.rstrip() == '---':
                break
            key, separator, value = line.partition(':')
            if separator and not line[0].isspace() and key.strip() in ('name', 'version'):
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                values[key.strip()] = value.strip() or None
        else:
            raise EvalConfigError('unclosed SKILL.md frontmatter')
    return values.get('name'), values.get('version')


def load_skill_package(
    root: str | os.PathLike[str], *, allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS,
) -> SkillPackage:
    """Preflight the entire tree before reading any regular file, with bounded reads."""
    directory = validate_path(root, directory=True, allowed_roots=allowed_roots).path
    pending = [directory]
    inventory: list[tuple[Path, ValidatedPath, bool]] = []
    entry_count = 0
    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    entry_count += 1
                    if entry_count > MAX_ENTRIES:
                        raise EvalConfigError('skill package entry count exceeds cap')
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISLNK(info.st_mode):
                        raise PathRefused('symlink')
                    is_directory = stat.S_ISDIR(info.st_mode)
                    if not is_directory and not stat.S_ISREG(info.st_mode):
                        raise PathRefused('file-type')
                    validated = validate_path(
                        entry.path, suite_dir=directory, allowed_roots=(), directory=is_directory,
                    )
                    if is_directory:
                        pending.append(validated.path)
                    else:
                        inventory.append((
                            validated.path.relative_to(directory), validated, bool(info.st_mode & 0o111),
                        ))
                        if len(inventory) > MAX_FILES:
                            raise EvalConfigError('skill package file count exceeds cap')
        except OSError:
            raise PathRefused('stat') from None
    if not any(path.as_posix() == 'SKILL.md' for path, _, _ in inventory):
        raise EvalConfigError('missing root SKILL.md')
    files = []
    name = version = None
    for path, validated, executable in sorted(inventory, key=lambda item: item[0].as_posix()):
        data = read_validated(validated, max_bytes=MAX_FILE_BYTES)
        kind = _kind(path, executable)
        files.append(PackageFile(path.as_posix(), hashlib.sha256(data).hexdigest(), kind, executable))
        if kind == 'skill':
            name, version = _frontmatter(data)
    canonical = json.dumps(
        [(f.path, f.sha256, f.kind, f.executable) for f in files], ensure_ascii=True, separators=(',', ':'),
    ).encode('utf-8')
    return SkillPackage(directory, name, version, tuple(files), hashlib.sha256(canonical).hexdigest())
