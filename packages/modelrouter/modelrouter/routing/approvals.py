"""Read the account's remote-launch approvals."""

import datetime
import hashlib
import os
import pwd
import re
import stat
import tomllib
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from ._ids import secret_shaped
from .origins import Origin, covers

_LIMIT = 1024 * 1024
_DIR = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
_AGENT = re.compile(r'(codex|claude|gemini)/[a-z0-9][a-z0-9_.-]{0,63}')
_SEGMENT = r'[a-z0-9][a-z0-9_.-]{0,63}'
_RUN_DESTINATION = re.compile(rf'(?:(?:codex|claude|agy)/{_SEGMENT}|http/{_SEGMENT}/{_SEGMENT})')
_RUN_CLASS = re.compile(r'[a-z][a-z0-9_.-]{0,63}')


def account_home(uid: int | None = None) -> Path:
    return Path(pwd.getpwuid(os.getuid() if uid is None else uid).pw_dir)


def approvals_path(home: Path) -> Path:
    return home / '.config' / 'modelrouter' / 'remote-approvals.toml'


def run_approvals_path(home: Path) -> Path:
    return approvals_path(home).with_name('run-approvals.toml')


@dataclass(frozen=True)
class Approvals:
    present: bool
    sha256: str | None
    usable: bool
    reason: str | None
    source: str
    _rows: Mapping[str, frozenset[str]] = field(default_factory=dict, repr=False)
    _origins: Mapping[str, tuple[str, ...]] = field(default_factory=dict, repr=False)

    def receipt(self) -> dict[str, object]:
        return {k: getattr(self, k) for k in ('present', 'sha256', 'usable', 'reason', 'source')}

    def match(self, destination: str, data_class: str) -> str | None:
        if not self.present:
            return 'no approvals file'
        if not self.usable:
            return 'approvals unusable'
        if destination not in self._rows:
            return 'destination not listed'
        if data_class not in self._rows[destination]:
            return 'data class not listed'
        return None

    def _destination_reason(self, destination: str) -> str | None:
        if not self.present:
            return 'no approvals file'
        if not self.usable:
            return 'approvals unusable'
        if destination not in self._rows:
            return 'destination not listed'
        return None

    def _class_reason(self, destination: str, classes: Sequence[str]) -> str | None:
        if not classes:
            return 'data class missing'
        if not self._rows[destination].issuperset(classes):
            return 'data class not listed'
        return None

    def match_all(self, destination: str, classes: Sequence[str]) -> str | None:
        return self._destination_reason(destination) or self._class_reason(destination, classes)

    def cover(self, destination: str, origin: Origin, classes: Sequence[str]) -> str | None:
        if reason := self._destination_reason(destination):
            return reason
        if not any(covers(entry, origin) for entry in self._origins.get(destination, ())):
            return 'origin not covered'
        return self._class_reason(destination, classes)

    def covers_origin(self, origin: Origin, classes: Sequence[str]) -> bool:
        return any(self.cover(dest, origin, classes) is None for dest in self._origins if dest.startswith('http/'))


class _Invalid(ValueError):
    pass


def _trusted(info: os.stat_result, uid: int | tuple[int, ...], kind: str) -> None:
    if info.st_uid not in ((uid,) if isinstance(uid, int) else uid):
        raise _Invalid(f'{kind} owner')
    if info.st_mode & 0o022:
        raise _Invalid(f'{kind} mode')


def _read(path: Path, uid: int | tuple[int, ...], *, directory_depth: int = 1,
          private: Callable[[bytes], bool] | None = None) -> bytes:
    """Open without following links and trust-check the closest directory_depth parents.

    private decides from the content whether the file must be closed to group and others.
    """
    if not path.is_absolute() or '..' in path.parts or not path.name:
        raise _Invalid('path')
    with ExitStack() as stack:
        directory = os.open('/', _DIR)
        stack.callback(os.close, directory)
        parts = path.parent.parts[1:]
        if len(parts) < directory_depth:
            _trusted(os.fstat(directory), uid, 'directory')
        for index, part in enumerate(parts):
            directory = os.open(part, _DIR, dir_fd=directory)
            stack.callback(os.close, directory)
            if index >= len(parts) - directory_depth:
                _trusted(os.fstat(directory), uid, 'directory')
        before = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode):
            raise _Invalid('file type')
        fd = os.open(path.name, os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        stream = stack.enter_context(os.fdopen(fd, 'rb'))
        info = os.fstat(fd)
        current = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        if not os.path.samestat(before, info) or not os.path.samestat(info, current):
            raise _Invalid('file changed')
        _trusted(info, uid, 'file')
        if info.st_size > _LIMIT:
            raise _Invalid('file size')
        data = stream.read(_LIMIT + 1)
        if len(data) > _LIMIT:
            raise _Invalid('file size')
        if info.st_mode & 0o077 and private is not None and private(data):
            raise _Invalid('file holds a secret and is open to group or others, use mode 0600')
        return data


read_trusted_file = _read


def _parse(
    data: bytes, destination_pattern: re.Pattern[str] = _AGENT, class_pattern: re.Pattern[str] | None = None,
) -> tuple[Mapping[str, frozenset[str]], Mapping[str, tuple[str, ...]]]:
    doc = tomllib.loads(data.decode())
    if doc.keys() != {'schema_version', 'approved'}:
        raise _Invalid('document keys')
    version = doc['schema_version']
    versions = (1, 2) if destination_pattern is _RUN_DESTINATION else (1,)
    if type(version) is not int or version not in versions:
        raise _Invalid('schema version')
    if not isinstance(doc['approved'], list):
        raise _Invalid('approved rows')
    rows: dict[str, frozenset[str]] = {}
    origins: dict[str, tuple[str, ...]] = {}
    required = {'destination', 'data_classes', 'approved_by', 'approved_on'}
    for row in doc['approved']:
        if not isinstance(row, dict):
            raise _Invalid('row keys')
        if row.keys() != required and not (version == 2 and row.keys() == required | {'origins'}):
            raise _Invalid('row keys')
        dest = row['destination']
        if not isinstance(dest, str) or not destination_pattern.fullmatch(dest) or secret_shaped(dest):
            raise _Invalid('destination')
        if dest in rows:
            raise _Invalid('duplicate destination')
        if 'origins' in row:
            if not dest.startswith('http/'):
                raise _Invalid('row keys')
            entries = row['origins']
            if not isinstance(entries, list) or not entries or not all(isinstance(s, str) and s for s in entries):
                raise _Invalid('origins')
            origins[dest] = tuple(entries)
        classes = row['data_classes']
        if not isinstance(classes, list) or not classes or not all(
            isinstance(c, str) and c.strip() and (class_pattern is None or class_pattern.fullmatch(c))
            for c in classes
        ):
            raise _Invalid('data classes')
        if not isinstance(row['approved_by'], str) or not row['approved_by'].strip():
            raise _Invalid('approved by')
        date = row['approved_on']
        if type(date) is not datetime.date and not (isinstance(date, str) and date.strip()):
            raise _Invalid('approved on')
        rows[dest] = frozenset(classes)
    return MappingProxyType(rows), MappingProxyType(origins)


def read_approvals(path: Path | None = None, *, home: Path | None = None, uid: int | None = None) -> Approvals:
    return _read_approvals(path, home, uid, approvals_path, _AGENT, None)


def read_run_approvals(path: Path | None = None, *, home: Path | None = None, uid: int | None = None) -> Approvals:
    return _read_approvals(path, home, uid, run_approvals_path, _RUN_DESTINATION, _RUN_CLASS)


def _read_approvals(
    path: Path | None, home: Path | None, uid: int | None, default_path: Callable[[Path], Path],
    destination_pattern: re.Pattern[str], class_pattern: re.Pattern[str] | None,
) -> Approvals:
    source = 'trusted-path' if path is None and home is None and uid is None else 'injected'
    digest = None
    try:
        if path is None:
            path = default_path(home if home is not None else account_home(uid))
        data = _read(path, os.getuid() if uid is None else uid)
        digest = hashlib.sha256(data).hexdigest()
        return Approvals(True, digest, True, None, source, *_parse(data, destination_pattern, class_pattern))
    except FileNotFoundError:
        return Approvals(False, None, False, None, source)
    except _Invalid as exc:
        reason = str(exc)
    except (ValueError, RecursionError):
        reason = 'parse error'
    except (OSError, KeyError):
        reason = 'path unreadable'
    return Approvals(True, digest, False, reason, source)
