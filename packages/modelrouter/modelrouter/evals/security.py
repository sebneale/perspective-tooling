"""R-56 path validation and byte reads; no filesystem work at import time.

The pure ``protected_rule`` accepts an explicit home and repository roots for
policy testing. Runtime home lookup uses passwd, never the HOME environment.
Load-time fixture validation proves path policy. read_fixture re-validates and
pins device/inode at read time; the declared SHA-256 binds fixture content.
"""
from __future__ import annotations

import errno
import hashlib
import os
import pwd
import select
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import BinaryIO, Final

from modelrouter._protected import DEFAULT_ALLOWED_ROOTS as DEFAULT_ALLOWED_ROOTS
from modelrouter._protected import PROTECTED_RULES as PROTECTED_RULES
from modelrouter._protected import protected_rule as protected_rule

from .model import LIMIT_CEILINGS, EvalConfigError, Fixture, Limits


class PathRefused(EvalConfigError):
    """A path failed a named rule. Diagnostics contain no path or file data."""

    def __init__(self, rule: str, *, declared_id: str | None = None) -> None:
        self.rule = rule
        self.declared_id = declared_id
        # Only identifiers, never arbitrary user-controlled paths, enter diagnostics.
        suffix = f' (id={declared_id})' if declared_id and all(
            c.isalnum() or c in '_-' for c in declared_id) else ''
        super().__init__(f'path refused: {rule}{suffix}')


def _check(path: Path, declared_id: str | None) -> Path:
    try:
        home = PurePosixPath(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        raise PathRefused('home-lookup', declared_id=declared_id) from None
    normalised = Path(os.path.normpath('/' + str(path).lstrip('/')))
    # Check both lexical forms before even probing repository markers.
    for lexical in (path, normalised):
        rule = protected_rule(PurePosixPath(lexical), home=home)
        if rule:
            raise PathRefused(rule, declared_id=declared_id)
    path = normalised
    for parent in path.parents:
        if path.is_relative_to(parent / 'backups') or path.is_relative_to(parent / '.worktrees'):
            if os.path.lexists(parent / '.git'):
                rule = protected_rule(PurePosixPath(path), home=home, repository_roots=(PurePosixPath(parent),))
                if rule:
                    raise PathRefused(rule, declared_id=declared_id)
    return normalised


def _resolve(value: str | os.PathLike[str], declared_id: str | None = None) -> Path:
    try:
        path = Path(value)
        if not path.is_absolute():
            raise PathRefused('absolute-required', declared_id=declared_id)
        if '~' in str(path):
            raise PathRefused('literal-tilde', declared_id=declared_id)
        path = _check(path, declared_id)
        resolved = path.resolve(strict=True)
        _check(resolved, declared_id)
        return resolved
    except (OSError, RuntimeError, ValueError, TypeError):
        raise PathRefused('resolution', declared_id=declared_id) from None


@dataclass(frozen=True, slots=True)
class ValidatedPath:
    path: Path
    device: int
    inode: int
    declared_id: str | None = None


def validate_path(
    path: str | os.PathLike[str], *, allowed_roots: Iterable[str | os.PathLike[str]] = DEFAULT_ALLOWED_ROOTS,
    suite_dir: Path | None = None, declared_id: str | None = None, directory: bool = False,
) -> ValidatedPath:
    """Validate an absolute file/directory and pin its identity without reading bytes."""
    resolved = _resolve(path, declared_id)
    roots = (() if suite_dir is None else (suite_dir,))
    def contains(root: str | os.PathLike[str]) -> bool:
        try:
            return resolved.is_relative_to(_resolve(root))
        except PathRefused as exc:
            if exc.rule != 'resolution':
                raise
            return False

    contained = any(contains(root) for root in roots)
    if not contained:
        contained = any(contains(root) for root in allowed_roots)
    if not contained:
        raise PathRefused('containment', declared_id=declared_id)
    try:
        info = resolved.stat()
        if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
            raise PathRefused('file-type', declared_id=declared_id)
        return ValidatedPath(resolved, info.st_dev, info.st_ino, declared_id)
    except OSError:
        raise PathRefused('stat', declared_id=declared_id) from None


def validate_suite_directory(path: str | os.PathLike[str]) -> Path:
    """A committed suite is its own read root, subject to all protected rules."""
    resolved = _resolve(path)
    return validate_path(resolved, allowed_roots=(), suite_dir=resolved, directory=True).path


def suite_path(suite_dir: Path, value: str, *, declared_id: str | None = None) -> Path:
    path = Path(value)
    if '..' in path.parts:
        raise PathRefused('parent-traversal', declared_id=declared_id)
    if '~' in value:
        raise PathRefused('literal-tilde', declared_id=declared_id)
    return path if path.is_absolute() else suite_dir / path


def read_validated(validated: ValidatedPath, *, max_bytes: int | None = None) -> bytes:
    """Open no-follow, compare identities before the first read, then read bytes."""
    try:
        path = _check(validated.path, validated.declared_id)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise PathRefused('file-type', declared_id=validated.declared_id)
            current = path.stat()
            identity = (validated.device, validated.inode)
            if (info.st_dev, info.st_ino) != identity or (current.st_dev, current.st_ino) != identity:
                raise PathRefused('inode-mismatch', declared_id=validated.declared_id)
            if max_bytes is not None and info.st_size > max_bytes:
                raise PathRefused('size-limit', declared_id=validated.declared_id)
            chunks = []
            size = 0
            while chunk := os.read(fd, 65536):
                size += len(chunk)
                if max_bytes is not None and size > max_bytes:
                    raise PathRefused('size-limit', declared_id=validated.declared_id)
                chunks.append(chunk)
            return b''.join(chunks)
        finally:
            os.close(fd)
    except OSError:
        raise PathRefused('open-read', declared_id=validated.declared_id) from None


def validate_results_root(
    path: str | os.PathLike[str], *, allowed_roots: Iterable[str | os.PathLike[str]] = DEFAULT_ALLOWED_ROOTS,
) -> Path:
    root = validate_path(path, allowed_roots=allowed_roots, directory=True).path
    if any(os.path.lexists(parent / '.git') for parent in (root, *root.parents)):
        raise PathRefused('git-ancestor')
    return root


def create_run_directory(
    results_root: str | os.PathLike[str], name: str, *,
    allowed_roots: Iterable[str | os.PathLike[str]] = DEFAULT_ALLOWED_ROOTS,
) -> Path:
    if not isinstance(name, str) or not name or '\0' in name or '/' in name or name in ('.', '..') or '~' in name:
        raise PathRefused('run-name')
    roots = tuple(allowed_roots)
    root = validate_results_root(results_root, allowed_roots=roots)
    destination = root / name
    destination = _check(destination, None)
    try:
        destination.mkdir(mode=0o700, exist_ok=False)
    except OSError:
        raise PathRefused('run-create') from None
    created = validate_results_root(destination, allowed_roots=(root,))
    if not created.is_relative_to(root):
        raise PathRefused('containment')
    return created


CONTAINMENT_PROPERTY: Final[str] = (
    'containment of accidental leakage and runaway resource use, and best-effort evidence '
    'of file access — not prevention of hostile behaviour.'
)
CHILD_ENV_BASE: Final[Mapping[str, str]] = MappingProxyType({'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'})
_GROUP_WAIT_S = 2.0
_LAUNCHER = '''
import os, resource, signal, sys
values = [int(v) for v in sys.argv[1:6]]
for kind, pair in (
    (resource.RLIMIT_CPU, (values[0], values[1])),
    (resource.RLIMIT_AS, (values[2], values[2])),
    (resource.RLIMIT_NOFILE, (values[3], values[3])),
    (resource.RLIMIT_FSIZE, (values[4], values[4])),
    (resource.RLIMIT_CORE, (0, 0)),
):
    resource.setrlimit(kind, pair)
for sig in (signal.SIGPIPE, signal.SIGXFSZ, signal.SIGXCPU):
    signal.signal(sig, signal.SIG_DFL)
os.execv(sys.argv[6], sys.argv[6:])
'''


def child_environment(overrides: Mapping[str, str] = CHILD_ENV_BASE) -> dict[str, str]:
    return {**CHILD_ENV_BASE, **overrides}


@dataclass(frozen=True, slots=True)
class ContainedResult:
    exit_code: int | None
    termination: str | None
    duration_ms: int
    stdout: bytes
    stderr: bytes
    stdout_truncated: bool
    stderr_truncated: bool
    reaped: bool


def _kill_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _group_empty(pid: int) -> bool:
    deadline = time.monotonic() + _GROUP_WAIT_S
    while True:
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.01)


def run_contained(
    argv: Sequence[str], *, cwd: Path, limits: Limits, timeout_s: float,
    env: Mapping[str, str], pass_fds: tuple[int, ...] = (),
) -> ContainedResult:
    """Execute without a shell; caller supplies trusted argv and a prepared cwd.

    No preexec_fn or inherited environment. The unreaped leader pins its group
    identity until the final kill. A surviving group is reported, never hidden.
    """
    if not argv or not argv[0]:
        raise EvalConfigError('executable required')
    started = time.monotonic()
    command = [sys.executable, '-I', '-c', _LAUNCHER,
               *map(str, (limits.cpu_soft_s, limits.cpu_hard_s, limits.as_bytes,
                          limits.nofile, limits.fsize_bytes)), *argv]
    process = subprocess.Popen(command, cwd=cwd, env=dict(env), stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True,
                               pass_fds=pass_fds, start_new_session=True)
    streams = [bytearray(), bytearray()]
    truncated = [False, False]
    lock = threading.Lock()
    stop_readers = threading.Event()
    reader_errors: list[BaseException] = []
    termination: str | None = None

    def kill(reason: str) -> None:
        nonlocal termination
        with lock:
            if termination is None:
                termination = reason
            _kill_group(process.pid)

    def read(stream: BinaryIO, index: int, cap: int) -> None:
        try:
            poller = select.poll()
            poller.register(stream, select.POLLIN)
            while not stop_readers.is_set():
                if not poller.poll(50):
                    continue
                chunk = os.read(stream.fileno(), 65536)
                if not chunk:
                    break
                remaining = cap - len(streams[index])
                streams[index].extend(chunk[:remaining])
                if len(chunk) > remaining:
                    truncated[index] = True
                    kill('output-cap')
        finally:
            stream.close()

    def read_guarded(stream: BinaryIO, index: int, cap: int) -> None:
        try:
            read(stream, index, cap)
        except BaseException as error:
            with lock:
                reader_errors.append(error)
                _kill_group(process.pid)

    assert process.stdout is not None and process.stderr is not None
    threads = [threading.Thread(target=read_guarded, args=(stream, i, cap), daemon=True)
               for i, (stream, cap) in enumerate(((process.stdout, limits.stdout_bytes),
                                                  (process.stderr, limits.stderr_bytes)))]
    started_threads = []
    try:
        for thread in threads:
            thread.start()
            started_threads.append(thread)
        deadline = started + min(timeout_s, limits.wall_s)
        while os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG) is None:
            if time.monotonic() >= deadline:
                kill('timeout')
            time.sleep(0.005)
    finally:
        _kill_group(process.pid)
        # Drain before reaping: readers can still detect an over-cap buffered
        # tail and kill the group, whose identity must remain pinned throughout.
        drain_deadline = time.monotonic() + _GROUP_WAIT_S
        for thread in started_threads:
            thread.join(max(0.0, drain_deadline - time.monotonic()))
        # A descendant retaining a pipe must not make cleanup unbounded.
        stop_readers.set()
        for thread in started_threads:
            thread.join()
        process.stdout.close()
        process.stderr.close()
        code = process.wait()
        reaped = _group_empty(process.pid)
    if reader_errors:
        raise reader_errors[0]
    if termination is None and code < 0:
        signal_codes: dict[int, str] = {signal.SIGXCPU: 'cpu-limit', signal.SIGXFSZ: 'fsize-limit'}
        termination = signal_codes.get(-code, f'signal:{-code}')
    return ContainedResult(code if code >= 0 else None, termination,
                           int((time.monotonic() - started) * 1000), bytes(streams[0]), bytes(streams[1]),
                           truncated[0], truncated[1], reaped)


def prepare_work_tree(run_dir: Path, case_id: str) -> Path:
    if not case_id or '/' in case_id or '\0' in case_id or case_id in ('.', '..'):
        raise EvalConfigError('invalid case id')
    work = run_dir / 'cases' / case_id / 'work'
    work.mkdir(parents=True, exist_ok=False)
    return work


def copy_fixture(
    fixture: Fixture, *, work_dir: Path, suite_dir: Path,
    allowed_roots: Iterable[str | os.PathLike[str]] = DEFAULT_ALLOWED_ROOTS,
) -> Path:
    directory = validate_suite_directory(suite_dir)
    validated = validate_path(fixture.path, suite_dir=directory, allowed_roots=allowed_roots, declared_id=fixture.id)
    data = read_validated(validated, max_bytes=LIMIT_CEILINGS['fsize_bytes'])
    if hashlib.sha256(data).hexdigest() != fixture.sha256:
        raise EvalConfigError('fixture SHA-256 mismatch')
    if not fixture.id or '/' in fixture.id or '\0' in fixture.id or fixture.id in ('.', '..'):
        raise EvalConfigError('invalid fixture id')
    destination = work_dir / 'fixtures' / (fixture.id + validated.path.suffix)
    destination.parent.mkdir(exist_ok=True)
    with destination.open('xb') as stream:
        stream.write(data)
    return destination


@contextmanager
def fixture_permissions(work_dir: Path) -> Iterator[None]:
    """Only copied fixtures change mode; never chmod work or its ancestors."""
    def apply(directory_mode: int, file_mode: int, *, restoring: bool = False) -> None:
        restore_uid = os.geteuid() if restoring else None
        with_fd = os.open(work_dir, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            try:
                if restoring:
                    info = os.stat('fixtures', dir_fd=with_fd, follow_symlinks=False)
                    if not stat.S_ISDIR(info.st_mode) or info.st_uid != restore_uid:
                        return
                    os.chmod('fixtures', 0o755, dir_fd=with_fd, follow_symlinks=False)  # noqa: S103
                fd = os.open('fixtures', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=with_fd)
            except OSError as error:
                if error.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
                    return
                raise
            _chmod_tree(fd, directory_mode, file_mode, restore_uid=restore_uid)
        finally:
            os.close(with_fd)

    try:
        apply(0o555, 0o444)
        yield
    finally:
        try:
            apply(0o755, 0o644, restoring=True)
        except OSError as error:
            # A partial restore is acceptable when the solution removed access
            # or exhausted the walk's descriptor budget. Owned fds unwind first.
            if error.errno not in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP,
                                   errno.EACCES, errno.EMFILE, errno.ENFILE):
                raise


def _chmod_tree(
    fd: int, directory_mode: int, file_mode: int | None = None, *, restore_uid: int | None = None,
) -> None:
    """Consume fd; walk depth first with one owned descriptor per level."""
    stack: list[tuple[int, Iterator[str]]] = [(fd, iter(()))]
    try:
        os.fchmod(fd, directory_mode)
        stack[-1] = (fd, iter(os.listdir(fd)))
        while stack:
            parent, names = stack[-1]
            name = next(names, None)
            if name is None:
                os.close(stack.pop()[0])
                continue
            try:
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if restore_uid is not None and info.st_uid != restore_uid:
                    continue
                if stat.S_ISDIR(info.st_mode):
                    os.chmod(name, directory_mode, dir_fd=parent, follow_symlinks=False)
                    child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                    stack.append((child, iter(())))
                    stack[-1] = (child, iter(os.listdir(child)))
                elif (file_mode is not None and stat.S_ISREG(info.st_mode)
                      and (restore_uid is None or info.st_nlink == 1)):
                    os.chmod(name, file_mode, dir_fd=parent, follow_symlinks=False)
            except OSError as error:
                if file_mode is not None and error.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
                    continue
                raise
    finally:
        for opened, _ in reversed(stack):
            os.close(opened)


def remove_work_tree(path: Path) -> None:
    try:
        shutil.rmtree(path)
    except PermissionError:
        # Repair directories only, rooted here and without following links.
        # Retry the whole operation: rmtree callbacks omit os.open's flags.
        os.chmod(path, 0o755, follow_symlinks=False)  # noqa: S103
        _chmod_tree(os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW), 0o755)
        shutil.rmtree(path)
