"""Preflight routing artifact paths and pin directories for publication."""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from modelrouter._protected import protected_rule
from modelrouter.exceptions import ConfigurationError

if TYPE_CHECKING:
    from .runners._request import RunRequest

from .state import StateRefused, inference_root
from .tier_receipt import ReceiptError, preflight_receipt, publish_bytes


def _outside_git(directory: Path) -> None:
    for parent in (directory, *directory.parents):
        try:
            (parent / '.git').lstat()
        except FileNotFoundError:
            continue
        raise ReceiptError('git-directory')


def receipt_destination(roots: tuple[Path, ...], receipt: Path | None, *, state: Path,
                        approvals: Path, home: Path, override: Path | None,
                        inference: Path | None = None) -> tuple[Path | None, Path | None]:
    try:
        protected = inference_root(home) if inference is None else inference
        for root in roots:
            if not root.is_absolute() or protected_rule(PurePosixPath(root), home=PurePosixPath(home)):
                raise ReceiptError('invalid-artifact-root')
            if _inference_overlap(root, protected):
                raise ReceiptError('overlapping-artifact-root')
            if root.resolve(strict=True) != root:
                raise ReceiptError('invalid-artifact-root')
            info = root.stat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & stat.S_IWOTH:
                raise ReceiptError('invalid-artifact-root')
            if any(root.is_relative_to(p) or p.is_relative_to(root) for p in (state, approvals.resolve())):
                raise ReceiptError('overlapping-artifact-root')
            _outside_git(root)
        if receipt is None:
            return None, None
        parent = receipt.parent.resolve(strict=True)
        if (not receipt.is_absolute() or parent != receipt.parent or not parent.is_dir()
                or not any(parent.is_relative_to(root) for root in roots)):
            raise ReceiptError('invalid-receipt-parent')
        _outside_git(parent)
        preflight_receipt(receipt)
        reserved = override.resolve() if override is not None else None
        if receipt == reserved:
            raise ReceiptError('receipt-policy-alias')
        return receipt, reserved
    except (OSError, RuntimeError, ValueError):
        raise ReceiptError('invalid-receipt-path') from None


@contextmanager
def receipt_parent(path: Path, roots: tuple[Path, ...], *,
                   open_error: Callable[[], None] | None = None) -> Iterator[int]:
    """Reopen the validated directory by component and pin it for exclusive publication."""
    with ExitStack() as stack:
        flags = os.O_DIRECTORY | os.O_PATH | os.O_NOFOLLOW
        try:
            directory = Path('/')
            fd = os.open(directory, flags)
            stack.callback(os.close, fd)
            for part in path.parent.parts[1:]:
                try:
                    fd = os.open(part, flags, dir_fd=fd)
                except OSError:
                    if open_error:
                        open_error()
                    raise
                stack.callback(os.close, fd)
                directory /= part
                if directory in roots:
                    info = os.fstat(fd)
                    if info.st_uid != os.getuid() or info.st_mode & stat.S_IWOTH:
                        raise ReceiptError('invalid-artifact-root')
            parent = path.parent.resolve(strict=True)
            if parent != path.parent or not os.path.samestat(parent.stat(), os.fstat(fd)):
                raise ReceiptError('invalid-receipt-parent')
            _outside_git(parent)
        except (OSError, RuntimeError, ValueError):
            raise ReceiptError('invalid-receipt-parent') from None
        yield fd


RUNNER_REFUSAL_CODES = (
    'S3', 'S4', 'archive-exists', 'git-directory', 'invalid-artifact-root',
    'invalid-codex-option', 'invalid-exit-path', 'invalid-heartbeat', 'invalid-id',
    'invalid-initial-output', 'invalid-lifecycle', 'invalid-prompt', 'invalid-receipt-parent',
    'invalid-receipt-path', 'invalid-runner-path', 'invalid-sandbox', 'invalid-workdir',
    'missing-artifact-root', 'outside-artifact-root', 'overlapping-artifact-root',
    'path-alias', 'path-changed', 'relative-directory', 'relative-input', 'relative-target',
    'state-approvals-overlap', 'target-exists',
)


class RunMembers(frozenset[Path]):
    """Canonical P7 names and the prompt identity observed during preflight."""

    prompt_identity: tuple[int, int]

    def __new__(cls, paths: set[Path], prompt_identity: tuple[int, int]) -> RunMembers:
        members = super().__new__(cls, paths)
        members.prompt_identity = prompt_identity
        return members


class RunnerRefused(ConfigurationError):
    """A pre-launch configuration refusal, with a content-free code."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _overlaps(left: Path, right: Path) -> bool:
    return left.is_relative_to(right) or right.is_relative_to(left)


def _entry(path: Path) -> os.stat_result | None:
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _contained(path: Path, roots: tuple[Path, ...]) -> Path:
    if not path.is_absolute():
        raise RunnerRefused('relative-target')
    parent = path.parent.resolve(strict=True)
    resolved = path.resolve()
    if (not parent.is_dir() or path.name in ('', '..', '.git')
            or not any(parent.is_relative_to(root) for root in roots)
            or not any(resolved.is_relative_to(root) for root in roots)):
        raise RunnerRefused('outside-artifact-root')
    return parent / path.name


def _inference_overlap(path: Path, root: Path) -> bool:
    if _overlaps(path, root):
        return True
    resolved = root.resolve(strict=True) if root.exists() else root
    return _overlaps(path.resolve(), resolved)


def runner_paths(req: RunRequest, home: Path, *, inference: Path | None = None) -> RunMembers:
    """Check P1–P8 in order without creating anything. Return canonical P7 names."""
    try:
        return _runner_paths(req, home, inference_root(home) if inference is None else inference)
    except ReceiptError as exc:
        raise RunnerRefused(exc.code) from None
    except StateRefused as exc:
        raise RunnerRefused(exc.rule) from None
    except (OSError, ValueError, RuntimeError):
        raise RunnerRefused('invalid-runner-path') from None


def _runner_paths(req: RunRequest, home: Path, inference: Path) -> RunMembers:
    roots = req.artifact_roots
    if not roots:
        raise RunnerRefused('missing-artifact-root')
    if not all(p.is_absolute() for p in (req.state_dir.path, req.approvals_dir, req.workdir, home)):
        raise RunnerRefused('relative-directory')
    state, approvals = req.state_dir.path, req.approvals_dir.resolve()
    work = req.workdir.resolve()
    receipt_destination(roots, None, state=state, approvals=approvals, home=home, override=None, inference=inference)
    if any(_overlaps(root, work) for root in roots):
        raise RunnerRefused('overlapping-artifact-root')
    if (_inference_overlap(req.workdir, inference) or not req.workdir.resolve(strict=True).is_dir()
            or any(_overlaps(work, path) for path in (state, approvals))):
        raise RunnerRefused('invalid-workdir')

    reads = [p for p in (req.prompt_file, req.schema, req.policy_override, req.after, req.after_completion)
             if p is not None]
    if not all(p.is_absolute() for p in reads):
        raise RunnerRefused('relative-input')
    prompt = req.prompt_file.lstat()
    if not stat.S_ISREG(prompt.st_mode) or not prompt.st_size:
        raise RunnerRefused('invalid-prompt')

    exclusive = [req.log, req.exit_file]
    if req.receipt is not None:
        exclusive.append(req.receipt)
    archives = [p.with_name(f'{p.name}.a{k}') for k in range(1, req.chain_length + 1)
                for p in (req.log, req.output)]
    proof = req.log.with_name('codex_cli_validated')
    writes = [req.output, *exclusive, *archives, proof]
    canonical = [_contained(path, roots) for path in writes]
    for parent in {path.parent for path in canonical}:
        _outside_git(parent)
    _launch_state(exclusive, req.output)

    members: set[Path] = set()
    inodes: set[tuple[int, int]] = set()
    for path in (*canonical, *reads):
        resolved = path.resolve()
        if resolved in members:
            raise RunnerRefused('path-alias')
        members.add(resolved)
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        identity = info.st_dev, info.st_ino
        if identity in inodes:
            raise RunnerRefused('path-alias')
        inodes.add(identity)
    if any(_entry(path) is not None for path in archives):
        raise RunnerRefused('archive-exists')
    if _overlaps(state, approvals):
        raise RunnerRefused('state-approvals-overlap')
    # The StateDir was resolved at request construction; check its existing prefix again at launch.
    with req.state_dir._directory((), create=False):
        return RunMembers(members, (prompt.st_dev, prompt.st_ino))


def _launch_state(exclusive: list[Path], output: Path) -> None:
    if any(_entry(path) is not None for path in exclusive):
        raise RunnerRefused('target-exists')
    info = _entry(output)
    if info and (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                 or info.st_nlink != 1 or info.st_size):
        raise RunnerRefused('invalid-initial-output')


def attempt_paths(req: RunRequest, members: RunMembers) -> Path:
    """Recheck launch targets without applying the before-first-launch rules."""
    try:
        log, exit_file, output = (_contained(p, req.artifact_roots) for p in (req.log, req.exit_file, req.output))
        for path in (log, exit_file, output):
            if path not in members:
                raise RunnerRefused('path-changed')
            with receipt_parent(path, req.artifact_roots):
                pass
        _launch_state([log, exit_file], output)
        return log
    except ReceiptError as exc:
        raise RunnerRefused(exc.code) from None
    except (OSError, ValueError, RuntimeError):
        raise RunnerRefused('invalid-runner-path') from None


def output_digest(path: Path, roots: tuple[Path, ...]) -> tuple[str, int] | None:
    """P9. Verify the opened inode before reading any bytes; failure is G2."""
    try:
        path = _contained(path, roots)
        with receipt_parent(path, roots) as parent:
            info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return None
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, 'rb') as stream:
                actual = os.fstat(fd)
                if not os.path.samestat(actual, info) or actual.st_nlink != 1:
                    return None
                digest = hashlib.sha256()
                size = 0
                while block := stream.read(128 * 1024):
                    digest.update(block)
                    size += len(block)
                return digest.hexdigest(), size
    except (OSError, ValueError, RuntimeError, RunnerRefused, ReceiptError):
        return None


def write_exit_file(path: Path, code: int, *, roots: tuple[Path, ...], members: frozenset[Path],
                    suffix_source: Callable[[], str] | None = None) -> None:
    """Publish to the canonical preflight exit path, subject to current containment and Git rules."""
    if path not in members or not any(path.parent.is_relative_to(root) for root in roots):
        raise RunnerRefused('invalid-exit-path')
    with receipt_parent(path, roots) as parent:
        publish_bytes(path, f'{code}\n'.encode('ascii'), '.tier-exit-', members, suffix_source, parent)


def _archive_in(parent: int, source: str, target: str) -> str | None:
    """Move one regular file within a pinned directory, without replacing either name."""
    def info(name: str) -> os.stat_result | None:
        try:
            return os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return None

    try:
        original = info(source)
        if original is None:
            return None
        if not stat.S_ISREG(original.st_mode) or original.st_nlink != 1:
            return 'rename refused'
        os.link(source, target, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
    except OSError:
        return 'rename refused'

    def matches(name: str, links: int) -> bool:
        current = info(name)
        return current is not None and current.st_nlink == links and os.path.samestat(original, current)

    try:
        if not matches(source, 2) or not matches(target, 2):
            return 'rename incomplete'
        try:
            os.unlink(source, dir_fd=parent)
        except OSError:
            if matches(source, 2) and matches(target, 2):
                os.unlink(target, dir_fd=parent)
                if matches(source, 1) and info(target) is None:
                    return 'rename refused'
            return 'rename incomplete'
        if info(source) is None and matches(target, 1):
            return None
    except OSError:
        pass
    return 'rename incomplete'


def archive_artifact(path: Path, attempt: int, roots: tuple[Path, ...], members: RunMembers) -> str | None:
    """Recheck P7 membership and pin the artifact's directory before the P8 rename."""
    try:
        path = _contained(path, roots)
        target = path.with_name(f'{path.name}.a{attempt}')
        if path not in members or target not in members:
            return 'rename refused'
        with receipt_parent(path, roots) as parent:
            return _archive_in(parent, path.name, target.name)
    except (OSError, RuntimeError, ValueError, ReceiptError, RunnerRefused):
        return 'rename refused'


def completion_input(path: Path, *, roots: tuple[Path, ...] | None = None) -> tuple[Path, bytes, tuple[int, int]]:
    """Pin and read a regular input once. The finished output also obeys P3–P5."""
    with ExitStack() as stack:
        if roots is not None:
            if not path.is_absolute() or path.name in ('', '..', '.git'):
                raise ReceiptError('invalid-input')
            directory = path.parent.resolve(strict=True)
            if not any(directory.is_relative_to(root) for root in roots):
                raise ReceiptError('outside-artifact-root')
            path = directory / path.name
            parent = stack.enter_context(receipt_parent(path, roots))
        else:
            parent = None
        name = path if parent is None else path.name
        before = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode):
            raise ReceiptError('invalid-input')
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(fd)
            if not os.path.samestat(before, info) or (roots is not None and info.st_nlink != 1):
                raise ReceiptError('invalid-input')
            return path.parent.resolve(strict=True) / path.name, stream.read(), (info.st_dev, info.st_ino)
