"""Descriptor-relative access to the per-user routing state directory."""

import fcntl
import hashlib
import json
import os
import secrets
import stat
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from modelrouter.exceptions import ConfigurationError
from modelrouter.utils._env import getenv

from . import approvals

_DIR = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW


class StateRefused(ConfigurationError):
    def __init__(self, rule: str, detail: str):
        self.rule = rule
        self.detail = detail
        super().__init__(f'{rule}: {detail}')


class Slot(ExitStack):
    """Own the locked descriptor until release or context exit."""

    def release(self) -> None:
        self.close()


class StateExists(StateRefused):
    """An exclusive create found the final name occupied."""


class ReadError(Enum):
    UNREADABLE = 'unreadable'


def _name(name: str) -> str:
    if name in ('', '.', '..', '.git') or '/' in name or '\x00' in name:
        raise StateRefused('S5', 'invalid component')
    return name


def _no_git(fd: int) -> None:
    try:
        os.stat('.git', dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    except OSError:
        raise StateRefused('S3', 'cannot check for Git') from None
    raise StateRefused('S3', 'Git entry')


def _owned_dir(fd: int, uid: int) -> int:
    info = os.fstat(fd)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o002:
        raise StateRefused('S4', 'unsafe directory')
    return stat.S_IMODE(info.st_mode)


def _target(info: os.stat_result, uid: int) -> None:
    if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_nlink != 1:
        raise StateRefused('S5', 'unsafe file')


def _restore_dir_mode(fd: int, mode: int) -> None:
    try:
        os.chmod(f'/proc/self/fd/{fd}', mode)
    except OSError:
        pass


def _set_file_mode(fd: int) -> None:
    try:
        os.fchmod(fd, 0o600)
    except OSError:
        raise StateRefused('S4', 'cannot set file mode') from None


def _check_target(fd: int, name: str, uid: int) -> bool:
    try:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    _target(info, uid)
    handle = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=fd)
    try:
        actual = os.fstat(handle)
        _target(actual, uid)
        if not os.path.samestat(info, actual):
            raise StateRefused('S5', 'file changed')
    finally:
        os.close(handle)
    return True


@dataclass(frozen=True, kw_only=True)
class StateDir:
    path: Path
    state_dir_sha256: str
    _uid: int
    _prefix_depth: int
    _suffix: Callable[[], str]
    _before_create: Callable[[Path], None] | None
    _private: bool = False

    @contextmanager
    def _directory(self, subdir: tuple[str, ...], *, create: bool) -> Iterator[list[int]]:
        parts = (*self.path.parts[1:], *(_name(s) for s in subdir))
        state_depth = len(self.path.parts) - 1
        with ExitStack() as stack, ExitStack() as repairs:
            root = os.open('/', _DIR)
            stack.callback(os.close, root)
            handles = [root]
            made: list[tuple[int, str, int]] = []
            try:
                for depth, part in enumerate(parts, 1):
                    parent = handles[-1]
                    _no_git(parent)
                    created = False
                    try:
                        child = os.open(part, _DIR, dir_fd=parent)
                    except FileNotFoundError:
                        if not create:
                            yield []
                            return
                        if self._before_create:
                            self._before_create(Path('/', *parts[:depth]))
                        for fd in handles:
                            _no_git(fd)
                        try:
                            os.mkdir(part, 0o700, dir_fd=parent)
                            created = True
                        except FileExistsError:
                            pass
                        child = os.open(part, _DIR, dir_fd=parent)
                        if created:
                            made.append((parent, part, child))
                    stack.callback(os.close, child)
                    handles.append(child)
                    if created or depth >= state_depth or depth > self._prefix_depth:
                        mode = _owned_dir(child, self._uid)
                        # O_PATH cannot be fchmod'ed. procfs addresses the opened inode.
                        if created:
                            os.chmod(f'/proc/self/fd/{child}', 0o700)
                        elif self._private and depth >= state_depth and mode != 0o700:
                            raise StateRefused('S4', 'unsafe directory mode')
                        elif create and depth >= state_depth and mode & 0o700 != 0o700:
                            if mode & 0o100:
                                _no_git(child)
                            os.chmod(f'/proc/self/fd/{child}', mode | 0o700)
                            repairs.callback(_restore_dir_mode, child, mode)
                for fd in handles:
                    _no_git(fd)
            except (OSError, StateRefused) as exc:
                for parent, part, child in reversed(made):
                    try:
                        if os.path.samestat(os.stat(part, dir_fd=parent, follow_symlinks=False), os.fstat(child)):
                            os.rmdir(part, dir_fd=parent)
                    except OSError:
                        pass
                if isinstance(exc, StateRefused):
                    raise
                raise StateRefused('S4', 'directory open or creation failed') from None
            yield handles
            repairs.pop_all()

    def ensure(self, *subdir: str) -> Path:
        with self._directory(subdir, create=True):
            return self.path.joinpath(*subdir)

    def read(self, name: str, *subdir: str) -> bytes | None | ReadError:
        _name(name)
        with self._directory(subdir, create=False) as handles:
            if not handles:
                return None
            try:
                while True:
                    info = os.stat(name, dir_fd=handles[-1], follow_symlinks=False)
                    if not stat.S_ISREG(info.st_mode):
                        return ReadError.UNREADABLE
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=handles[-1])
                    with os.fdopen(fd, 'rb') as stream:
                        info = os.fstat(fd)
                        if info.st_nlink == 0:  # A concurrent rename retired this inode. Reopen the current one.
                            continue
                        _target(info, self._uid)
                        return stream.read()
            except FileNotFoundError:
                return None
            except (OSError, StateRefused):
                return ReadError.UNREADABLE

    @contextmanager
    def lock(self, name: str, *, target: str | None = None) -> Iterator[None]:
        if name not in ('cooldown.lock', 'completions.lock'):
            raise StateRefused('S5', 'invalid lock')
        with self._directory((), create=True) as handles, ExitStack() as stack:
            parent = handles[-1]
            try:
                if target is not None:
                    try:
                        info = os.stat(_name(target), dir_fd=parent, follow_symlinks=False)
                    except FileNotFoundError:
                        pass
                    else:
                        # A rename can unlink this inode during stat; recheck under the lock.
                        if info.st_nlink:
                            _target(info, self._uid)
                for fd in handles:
                    _no_git(fd)
                flags = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDWR
                try:
                    handle = os.open(name, flags | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent)
                    created = True
                except FileExistsError:
                    pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
                    stack.callback(os.close, pinned)
                    existing = os.fstat(pinned)
                    _target(existing, self._uid)
                    mode = stat.S_IMODE(existing.st_mode)
                    if mode & 0o600 != 0o600:
                        os.chmod(f'/proc/self/fd/{pinned}', mode | 0o600)
                    handle = os.open(name, flags, dir_fd=parent)
                    created = False
                stack.callback(os.close, handle)
                opened = os.fstat(handle)
                _target(opened, self._uid)
                if not created and not os.path.samestat(existing, opened):
                    raise StateRefused('S5', 'lock changed')
                if created:
                    _set_file_mode(handle)
                fcntl.flock(handle, fcntl.LOCK_EX)
                locked = os.fstat(handle)
                _target(locked, self._uid)
                if not os.path.samestat(os.stat(name, dir_fd=parent, follow_symlinks=False), locked):
                    raise StateRefused('S5', 'lock changed')
                if target is not None:
                    _check_target(parent, target, self._uid)
            except OSError:
                raise StateRefused('S5', 'lock failed') from None
            yield

    def slot(self, profile: str, model: str, limit: int) -> Slot | None:
        pair = json.dumps([profile, model], separators=(',', ':')).encode()
        digest = hashlib.sha256(pair).hexdigest()[:32]
        with self._directory(('slots',), create=True) as handles:
            parent = handles[-1]
            flags = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDWR
            try:
                for index in range(limit):
                    name = f'{digest}.{index}'
                    with Slot() as slot:
                        try:
                            fd = os.open(name, flags | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent)
                            created = True
                        except FileExistsError:
                            _check_target(parent, name, self._uid)
                            fd = os.open(name, flags, dir_fd=parent)
                            created = False
                        slot.callback(os.close, fd)
                        opened = os.fstat(fd)
                        _target(opened, self._uid)
                        if created:
                            _set_file_mode(fd)
                        elif stat.S_IMODE(opened.st_mode) != 0o600:
                            raise StateRefused('S5', 'unsafe slot mode')
                        try:
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            continue
                        locked = os.fstat(fd)
                        _target(locked, self._uid)
                        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
                        if stat.S_IMODE(locked.st_mode) != 0o600 or not os.path.samestat(current, locked):
                            raise StateRefused('S5', 'slot changed')
                        return slot.pop_all()
            except OSError:
                raise StateRefused('S5', 'slot failed') from None
        return None

    def replace(self, name: str, data: bytes, *subdir: str) -> None:
        self._write(name, data, subdir, exclusive=False)

    def create(self, name: str, data: bytes, *subdir: str) -> None:
        self._write(name, data, subdir, exclusive=True)

    def _write(self, name: str, data: bytes, subdir: tuple[str, ...], *, exclusive: bool) -> None:
        _name(name)
        with self._directory(subdir, create=True) as handles:
            parent = handles[-1]
            try:
                if _check_target(parent, name, self._uid) and exclusive:
                    raise StateExists('S5', 'name exists')
                while True:
                    tmp = f'.{name}.{_name(self._suffix())}'
                    for fd in handles:
                        _no_git(fd)
                    try:
                        handle = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                         0o600, dir_fd=parent)
                        break
                    except FileExistsError:
                        continue
                renamed = False
                link_resolved = False
                try:
                    with os.fdopen(handle, 'wb') as stream:
                        _target(os.fstat(handle), self._uid)
                        _set_file_mode(handle)
                        stream.write(data)
                        stream.flush()
                        os.fsync(handle)
                        _check_target(parent, name, self._uid)
                        for fd in handles:
                            _no_git(fd)
                        info = os.stat(tmp, dir_fd=parent, follow_symlinks=False)
                        _target(info, self._uid)
                        if not os.path.samestat(info, os.fstat(handle)):
                            raise StateRefused('S5', 'temporary changed')
                        if exclusive:
                            try:
                                os.link(tmp, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                            except FileExistsError:
                                _check_target(parent, name, self._uid)
                                link_resolved = True
                                raise StateExists('S5', 'name exists') from None
                            link_resolved = True
                        else:
                            os.rename(tmp, name, src_dir_fd=parent, dst_dir_fd=parent)
                            renamed = True
                finally:
                    if not renamed:
                        try:
                            os.unlink(tmp, dir_fd=parent)
                        except FileNotFoundError:
                            pass
                        except OSError:
                            if not link_resolved:
                                raise
            except OSError:
                raise StateRefused('S5', 'write failed') from None


def _resolved_approvals_dir(path: Path) -> Path:
    for prefix in (path, *path.parents):
        try:
            prefix.lstat()
        except FileNotFoundError:
            continue
        return prefix.resolve(strict=True) / path.relative_to(prefix)
    raise StateRefused('S2', 'approvals directory unavailable')


def resolve_state_dir(*, uid: int | None = None, suffix_source: Callable[[], str] = secrets.token_hex,
                      before_create: Callable[[Path], None] | None = None) -> StateDir:
    raw = getenv('STATE_DIR')
    if raw is None:
        base = os.environ.get('XDG_STATE_HOME')
        if base:
            raw = ('/' if base == '/' else base + '/') + 'modelrouter'
        elif home := os.environ.get('HOME'):
            raw = ('/' if home == '/' else home + '/') + '.local/state/modelrouter'
    if not raw or not raw.startswith('/') or '\x00' in raw or (
        raw != '/' and any(s in ('', '.', '..') for s in raw[1:].split('/'))
    ):
        raise StateRefused('S1', 'invalid absolute path')
    path = Path(raw)
    owner = os.getuid() if uid is None else uid
    try:
        protected = approvals.approvals_path(approvals.account_home(owner)).parent
        protected = _resolved_approvals_dir(protected)
    except (OSError, KeyError, RuntimeError):
        raise StateRefused('S2', 'account home unavailable') from None
    if path.is_relative_to(protected) or protected.is_relative_to(path):
        raise StateRefused('S2', 'overlaps approvals directory')
    return _resolve(path, owner, suffix_source, before_create, private=False)


def inference_root(home: Path) -> Path:
    return home / '.local/state/modelrouter-inference'


def _inference_home(uid: int) -> Path:
    return approvals.account_home(uid)


def resolve_inference_state(*, home: Path | None = None, uid: int | None = None,
                            before_create: Callable[[Path], None] | None = None) -> StateDir:
    owner = os.getuid() if uid is None else uid
    try:
        path = inference_root(_inference_home(owner) if home is None else home)
    except (OSError, KeyError, RuntimeError):
        raise StateRefused('S2', 'account home unavailable') from None
    if path.anchor != '/' or '..' in path.parts or '\x00' in str(path):
        raise StateRefused('S1', 'invalid absolute path')
    return _resolve(path, owner, secrets.token_hex, before_create, private=True)


def _resolve(path: Path, owner: int, suffix_source: Callable[[], str],
             before_create: Callable[[Path], None] | None, *, private: bool) -> StateDir:
    if '.git' in path.parts:
        raise StateRefused('S3', 'Git entry')
    prefix = Path('/')
    try:
        with ExitStack() as stack:
            fd = os.open('/', _DIR)
            stack.callback(os.close, fd)
            ancestors = [fd]
            for part in path.parts[1:]:
                try:
                    fd = os.open(part, _DIR, dir_fd=fd)
                except FileNotFoundError:
                    break
                stack.callback(os.close, fd)
                ancestors.append(fd)
                prefix /= part
            if prefix.resolve(strict=True) != prefix or not os.path.samestat(prefix.stat(), os.fstat(fd)):
                raise StateRefused('S1', 'existing prefix changed')
            for ancestor in ancestors:
                _no_git(ancestor)
            if prefix == path:
                mode = _owned_dir(fd, owner)
                if private and mode != 0o700:
                    raise StateRefused('S4', 'unsafe directory mode')
    except OSError:
        raise StateRefused('S1', 'unsafe existing prefix') from None
    return StateDir(path=path, state_dir_sha256=hashlib.sha256(os.fsencode(str(path))).hexdigest(),
                    _uid=owner, _prefix_depth=len(prefix.parts) - 1,
                    _suffix=suffix_source, _before_create=before_create, _private=private)
