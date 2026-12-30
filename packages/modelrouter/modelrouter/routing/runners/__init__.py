"""Preflight and supervise one CLI attempt."""

import ctypes
import hashlib
import math
import os
import secrets
import select
import signal
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, closing, contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import FrameType, MappingProxyType
from typing import BinaryIO, Protocol, TextIO

from .. import tier_receipt
from .._ids import public_id
from ..approvals import account_home
from ..tier_paths import RunMembers, RunnerRefused, attempt_paths, output_digest, receipt_parent, runner_paths
from . import _claude, _codex, _gemini
from ._request import RunRequest
from ._usage import DiagnosticSource, FinishedAttempt, UsageLimits

__all__ = ['ADAPTERS', 'Adapter', 'FinishedAttempt', 'RunInterrupted', 'RunMembers', 'RunRequest',
           'RunResult', 'RunnerRefused', 'UsageLimits', 'build_adapter', 'launch', 'preflight']


@dataclass(frozen=True)
class Adapter:
    name: str
    argv_template: str
    argv: Callable[[RunRequest], list[str]]
    limits: UsageLimits


def build_adapter(name: str, argv_template: str, argv: Callable[[RunRequest], list[str]],
                  source: DiagnosticSource | None, rules: tuple[bytes, ...]) -> Adapter:
    """Validate a diagnostics declaration when constructing its registry entry."""
    return Adapter(name, argv_template, argv, UsageLimits(source, rules))


ADAPTERS = MappingProxyType({
    'codex': build_adapter('codex', 'codex-exec/2', _codex.argv, _codex.USAGE_LIMIT_SOURCE, _codex.USAGE_LIMIT_RULES),
    'claude': build_adapter('claude', 'claude-print/1', _claude.argv,
                            _claude.USAGE_LIMIT_SOURCE, _claude.USAGE_LIMIT_RULES),
    'gemini': build_adapter(_gemini.EXECUTABLE, 'gemini-unverified', _gemini.argv,
                            _gemini.USAGE_LIMIT_SOURCE, _gemini.USAGE_LIMIT_RULES),
})


def _argv(req: RunRequest, adapter: Adapter) -> list[str]:
    if req.sandbox not in ('read-only', 'workspace-write'):
        raise RunnerRefused('invalid-sandbox')
    return adapter.argv(req)


def preflight(req: RunRequest, *, adapter: Adapter | None = None, home: Path | None = None) -> RunMembers:
    """Validate the entire launch, returning its P7 set for receipt publication."""
    if any(public_id(value) != value or value == '[redacted]' for value in (req.id, req.destination)):
        raise RunnerRefused('invalid-id')
    if (req.lifecycle not in ('blocking', 'background') or not 1 <= req.attempt <= req.chain_length
            or req.timeout is not None and (not math.isfinite(req.timeout) or req.timeout <= 0)):
        raise RunnerRefused('invalid-lifecycle')
    _argv(req, adapter or ADAPTERS['codex'])
    return runner_paths(req, home or account_home())


@dataclass(frozen=True)
class RunResult:
    """Public metadata. An exited attempt still requires the caller's completion checks."""

    outcome: str
    exit_code: int | None
    pid: int | None
    child_exit_code: int | None
    started_at: datetime
    elapsed_ms: int
    argv: tuple[str, ...]
    argv_template: str
    prompt_sha256: str
    prompt_bytes: int
    output_sha256: str | None
    output_bytes: int | None

    def attempt_row(self, index: int, destination: str, *, outcome: str | None = None) -> tier_receipt.Row:
        """Supply the checked outcome when converting an exited attempt to a receipt row."""
        return tier_receipt.attempt_row(index=index, destination=public_id(destination), launch='cli',
                                        outcome=outcome or self.outcome, argv=self.argv,
                                        argv_template=self.argv_template,
                                        pid=self.pid, started_at=self.started_at, elapsed_ms=self.elapsed_ms,
                                        exit_code=self.exit_code, signal=-self.child_exit_code
                                        if self.child_exit_code is not None and self.child_exit_code < 0 else None)


def _parent_hook() -> Callable[[], None] | None:
    if sys.platform != 'linux':
        return None
    parent_pid = os.getpid()
    libc = ctypes.CDLL(None, use_errno=True)

    def arm() -> None:
        if libc.prctl(1, signal.SIGTERM, 0, 0, 0) != 0:  # PR_SET_PDEATHSIG
            raise OSError(ctypes.get_errno(), 'parent-death signal')
        if parent_pid != os.getppid():
            os.kill(os.getpid(), signal.SIGTERM)

    return arm


class RunInterrupted(KeyboardInterrupt):
    def __init__(self, result: RunResult):
        super().__init__()
        self.result = result


def _group_live(pgid: int) -> int:
    """A zombie pins the group ID but cannot run or write artifacts."""
    count = 0
    for entry in os.listdir('/proc'):
        if not entry.isdecimal():
            continue
        pid = int(entry)
        try:
            if os.getpgid(pid) == pgid:
                fields = Path('/proc', entry, 'stat').read_bytes().rsplit(b')', 1)[1].split()
                if int(fields[2]) == pgid and fields[0] not in (b'Z', b'X'):
                    count += 1
        except (ProcessLookupError, FileNotFoundError):
            continue
    return count


class _DeferredInterrupt:
    pending = False

    def defer(self, signum: int, frame: FrameType | None) -> None:
        self.pending = True

    def install(self, stack: ExitStack) -> None:
        # Python delivers SIGINT to the main thread. Preserve an ignored SIGINT.
        if threading.current_thread() is threading.main_thread() and signal.getsignal(signal.SIGINT) != signal.SIG_IGN:
            previous = signal.signal(signal.SIGINT, self.defer)
            stack.callback(signal.signal, signal.SIGINT, signal.SIG_DFL if previous is None else previous)


def _stop(child: subprocess.Popen[bytes], request_id: str, stderr: TextIO) -> bool:
    """Stop the pinned group, returning whether an interrupt arrived during cleanup."""
    if child.returncode is not None:
        return False
    signals = _DeferredInterrupt()

    def poll_group(interval: float) -> int:
        deadline = time.monotonic() + 5
        while True:
            try:
                survivors = _group_live(child.pid)
                remaining = deadline - time.monotonic()
                if not survivors or remaining <= 0:
                    return survivors
                time.sleep(min(interval, remaining))
            except KeyboardInterrupt:
                # A synchronous interrupt in the poll keeps the original deadline.
                signals.pending = True

    with ExitStack() as stack:
        signals.install(stack)
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(child.pid, signal.SIGTERM)
        survivors = poll_group(.05)
        if survivors:
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(child.pid, signal.SIGKILL)
            survivors = poll_group(.01)
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            survivors = max(survivors, 1)
        if survivors:
            print(f'stop {request_id} group {child.pid} survivors {survivors}', file=stderr, flush=True)
    return signals.pending


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Relay(Protocol):
    mismatch: str | None
    keep_archive: bool
    file_prompt: bool
    event_answer: bool

    def feed(self, chunk: bytes) -> None: ...
    def seal(self, *, exited: bool, code: int, complete: bool) -> bytes: ...
    def finish(self, archive: tuple[str, int] | None, *, complete: bool = True) -> bytes | None: ...


class _RelayIOError(Exception):
    pass


def _wait(child: subprocess.Popen[bytes], req: RunRequest, prompt: bytes, stderr: TextIO,
          clock: Callable[[], datetime], interval: float,
          receive: Callable[[bytes], bool] | None = None,
          read_event: Callable[[int, int], bytes] | None = None) -> tuple[str, int]:
    """Pump stdin and monitor the leader without letting Popen reap it early."""
    now = time.monotonic()
    beat = now + interval
    timeout = req.effective_timeout
    deadline = now + timeout if timeout is not None else math.inf
    assert child.stdin is not None
    pipe = child.stdin.fileno()
    os.set_blocking(pipe, False)
    pending = memoryview(prompt)
    poll = select.poll()
    poll.register(pipe, select.POLLOUT)
    event_fd = None
    if receive is not None:
        assert child.stdout is not None
        event_fd = child.stdout.fileno()
        poll.register(event_fd, select.POLLIN)
    with ExitStack() as stack:
        leader = os.pidfd_open(child.pid)
        stack.callback(os.close, leader)
        poll.register(leader, select.POLLIN)
        while True:
            status = os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG)
            if status:
                if _group_live(child.pid):
                    if _stop(child, req.id, stderr):
                        return 'interrupted', 130
                    code = status.si_status if status.si_code == os.CLD_EXITED else -status.si_status
                    return 'exited', code
                return 'exited', child.wait()
            now = time.monotonic()
            if now >= deadline:
                if _stop(child, req.id, stderr):
                    return 'interrupted', 130
                return 'timeout', 124
            if now >= beat:
                print(f'heartbeat {req.id} {clock().astimezone(UTC):%H:%M}Z', file=stderr, flush=True)
                beat = now + interval
            for fd, _ in poll.poll(min(2**31 - 1, math.ceil((min(deadline, beat) - now) * 1000))):
                if fd == event_fd and receive is not None:
                    block = (read_event or os.read)(fd, 65536)
                    if block:
                        if receive(block):
                            if _stop(child, req.id, stderr):
                                return 'interrupted', 130
                            return 'check_failed', child.returncode if child.returncode is not None else 5
                    else:
                        poll.unregister(fd)
                if fd == pipe:
                    try:
                        written = os.write(pipe, pending[:65536])
                        pending = pending[written:]
                    except BlockingIOError:
                        continue
                    except BrokenPipeError:
                        pending = pending[:0]
                    if not pending:
                        poll.unregister(pipe)
                        child.stdin.close()


def _wait_relay(child: subprocess.Popen[bytes], req: RunRequest, prompt: bytes, stderr: TextIO,
                clock: Callable[[], datetime], interval: float, relay: Relay,
                archive: BinaryIO | None, log: BinaryIO | None = None) -> tuple[str, int, bool]:
    import fcntl

    assert child.stdout is not None
    fd = child.stdout.fileno()

    def read_event(pipe: int, size: int) -> bytes:
        try:
            return os.read(pipe, size)
        except OSError as exc:
            raise _RelayIOError from exc

    def receive(block: bytes) -> bool:
        # Keep the reader digest and the flushed archive at the same block boundary.
        signals = _DeferredInterrupt()
        try:
            with ExitStack() as restore:
                signals.install(restore)
                relay.feed(block)
                for stream in (archive, log):
                    if stream is not None:
                        try:
                            stream.write(block)
                            stream.flush()
                        except OSError as exc:
                            if log is not None:
                                raise _RelayIOError from exc
                            raise
        except BaseException as error:
            if signals.pending:
                raise KeyboardInterrupt from error
            raise
        if signals.pending:
            raise KeyboardInterrupt
        return relay.mismatch is not None

    read = os.read if log is None else read_event
    try:
        os.set_blocking(fd, False)
        wait = _wait if log is None else partial(_wait, read_event=read_event)
        outcome, code = wait(child, req, b'' if relay.file_prompt else prompt, stderr, clock, interval, receive)
    except KeyboardInterrupt:
        _stop(child, req.id, stderr)
        outcome, code = 'interrupted', 130
    except _RelayIOError:
        if _stop(child, req.id, stderr):
            return 'interrupted', 130, False
        return 'check_failed', child.returncode if child.returncode is not None else 5, False

    # waitid can report exit before poll delivers the final buffered bytes.
    # Bound the drain even if an escaped descendant inherited the writer.
    try:
        remaining = fcntl.fcntl(fd, fcntl.F_GETPIPE_SZ) + 1
        while remaining:
            block = read(fd, min(remaining, 65536))
            if not block:
                return outcome, code, True
            receive(block)
            remaining -= len(block)
    except (BlockingIOError, _RelayIOError):
        pass
    return outcome, code, False


def _prompt(path: Path, identity: tuple[int, int]) -> bytes:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(fd)
            if stat.S_ISREG(info.st_mode) and (info.st_dev, info.st_ino) == identity and (data := stream.read()):
                return data
    except OSError:
        pass
    raise RunnerRefused('invalid-prompt')


@contextmanager
def _open_log(log: Path, roots: tuple[Path, ...], *, append: bool = False,
              unbuffered: bool = False) -> Iterator[tuple[int, BinaryIO]]:
    with ExitStack() as stack:
        try:
            parent = stack.enter_context(receipt_parent(log, roots))
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            fd = os.open(log.name, flags | (os.O_APPEND if append else 0), 0o600, dir_fd=parent)
            stream = stack.enter_context(os.fdopen(fd, 'wb', buffering=0 if unbuffered else -1))
            os.fchmod(fd, 0o600)
        except FileExistsError:
            raise RunnerRefused('target-exists') from None
        except tier_receipt.ReceiptError as exc:
            raise RunnerRefused(exc.code) from None
        except OSError:
            raise RunnerRefused('invalid-runner-path') from None
        yield parent, stream


@contextmanager
def _capture_output(
    req: RunRequest, members: RunMembers, *, suffix_source: Callable[[], str] = lambda: secrets.token_hex(16),
) -> Iterator[tuple[BinaryIO, Callable[[], bool]]]:
    path = req.output.parent.resolve(strict=True) / req.output.name
    if path not in members or not any(path.is_relative_to(root) for root in req.artifact_roots):
        raise RunnerRefused('path-changed')
    with receipt_parent(path, req.artifact_roots) as parent:
        def info(name: str) -> os.stat_result | None:
            try:
                return os.stat(name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                return None

        original = info(path.name)
        if original and (not stat.S_ISREG(original.st_mode) or original.st_uid != os.getuid()
                         or original.st_nlink != 1 or original.st_size):
            raise RunnerRefused('invalid-initial-output')
        while True:
            suffix = suffix_source()
            if '/' in suffix or '\x00' in suffix:
                raise RunnerRefused('invalid-runner-path')
            tmp = '.output-' + suffix
            if path.parent / tmp in members:
                continue
            try:
                fd = os.open(tmp, os.O_WRONLY | os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=parent)
                break
            except FileExistsError:
                continue

        with ExitStack() as cleanup:
            cleanup.callback(os.close, fd)

            def owns_temp() -> bool:
                occupant = info(tmp)
                return occupant is not None and os.path.samestat(occupant, os.fstat(fd))

            def discard() -> None:
                if owns_temp():
                    os.unlink(tmp, dir_fd=parent)

            cleanup.callback(discard)
            stream = cleanup.enter_context(os.fdopen(fd, 'wb', closefd=False))

            def publish() -> bool:
                try:
                    with receipt_parent(path, req.artifact_roots) as current:
                        if (not os.path.samestat(os.fstat(parent), os.fstat(current)) or not owns_temp()
                                or os.fstat(fd).st_nlink != 1):
                            return False
                        if original is None:
                            os.link(tmp, path.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                            os.unlink(tmp, dir_fd=parent)
                        else:
                            target = info(path.name)
                            if (not target or not os.path.samestat(target, original) or target.st_size
                                    or target.st_nlink != 1 or target.st_uid != os.getuid()):
                                return False
                            os.replace(tmp, path.name, src_dir_fd=parent, dst_dir_fd=parent)
                        return True
                except (OSError, tier_receipt.ReceiptError):
                    return False

            yield stream, publish


def launch(req: RunRequest, *, env: Mapping[str, str], stderr: TextIO, home: Path | None = None,
           members: RunMembers | None = None, adapter: Adapter | None = None,
           clock: Callable[[], datetime] = _utc_now, heartbeat_interval: float = 55 * 60,
           suffix_source: Callable[[], str] = lambda: secrets.token_hex(16),
           checked_executable: Callable[[], str] | None = None,
           on_unreported_start: Callable[[], None] | None = None, relay: Relay | None = None,
           combined_log: bool = False) -> RunResult:
    """Supervise one attempt. The caller publishes the terminal exit file."""
    adapter = adapter or ADAPTERS['codex']
    if members is None:
        members = preflight(req, home=home, adapter=adapter)
    if heartbeat_interval <= 0 or not math.isfinite(heartbeat_interval):
        raise RunnerRefused('invalid-heartbeat')
    args = _argv(req, adapter)
    log = attempt_paths(req, members)
    prompt = _prompt(req.prompt_file, members.prompt_identity)
    started, tick = clock(), time.monotonic()
    argv = tuple(tier_receipt.redact_argv(args))
    prompt_sha = hashlib.sha256(prompt).hexdigest()
    template = adapter.argv_template

    def result(outcome: str, code: int | None, child: subprocess.Popen[bytes] | None,
               digest: tuple[str, int] | None = None) -> RunResult:
        return RunResult(outcome, code, child.pid if child else None, child.returncode if child else None,
                         started, int((time.monotonic() - tick) * 1000), argv, template, prompt_sha, len(prompt),
                         digest[0] if digest else None, digest[1] if digest else None)

    child = None
    observed_code: int | None = None
    try:
        # Close log resources without passing the runner exception through generator
        # context managers, which assign __traceback__ even on read-only exceptions.
        with closing(ExitStack()) as resources:
            stdout = None
            publish = None
            if adapter.name == 'claude':
                try:
                    capture = _capture_output(req, members, suffix_source=suffix_source)
                    stdout, publish = resources.enter_context(capture)
                except tier_receipt.ReceiptError as exc:
                    raise RunnerRefused(exc.code) from None
                except OSError:
                    raise RunnerRefused('invalid-runner-path') from None
            open_log = partial(_open_log, unbuffered=True) if combined_log else _open_log
            parent, stream = resources.enter_context(open_log(log, req.artifact_roots))
            created_logs = [(parent, log.name, stream)]
            archive = None
            if relay is not None and relay.keep_archive:
                events_path = Path(str(log) + '.events')
                if events_path not in members:
                    raise RunnerRefused('path-changed')
                directory, archive = resources.enter_context(open_log(events_path, req.artifact_roots, append=True))
                created_logs.append((directory, events_path.name, archive))
            signals = _DeferredInterrupt()
            restore = resources.enter_context(ExitStack())
            signals.install(restore)
            try:
                executable = checked_executable() if checked_executable else None
                separate_stderr = not combined_log and (relay or publish)
                child = subprocess.Popen(args, executable=executable, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE if relay else stdout or stream,
                                         stderr=stream if separate_stderr else subprocess.STDOUT,
                                         env=env, cwd=req.workdir, start_new_session=True, preexec_fn=_parent_hook())
            except (RunnerRefused, OSError, subprocess.SubprocessError) as exc:
                for directory, name, opened in created_logs:
                    with suppress(OSError):
                        occupant = os.stat(name, dir_fd=directory, follow_symlinks=False)
                        if os.path.samestat(occupant, os.fstat(opened.fileno())):
                            os.unlink(name, dir_fd=directory)
                restore.close()
                if signals.pending:
                    raise KeyboardInterrupt from None
                if isinstance(exc, RunnerRefused):
                    raise
                return result('launch_failed', None, None)

            # Popen.__exit__ would wait again without a timeout for a surviving leader.
            assert child.stdin is not None
            if relay is not None and child.stdout is not None:
                resources.enter_context(child.stdout)
            with child.stdin:
                try:
                    restore.close()
                    print(f'launched {req.id} pid {child.pid} dest {req.destination} attempt {req.attempt}',
                          file=stderr, flush=True)
                    if signals.pending:
                        raise KeyboardInterrupt
                    if relay is None:
                        wait_outcome, code = _wait(child, req, prompt, stderr, clock, heartbeat_interval)
                    else:
                        wait_relay = partial(_wait_relay, log=stream) if combined_log else _wait_relay
                        wait_outcome, code, complete = wait_relay(child, req, prompt, stderr, clock,
                                                                  heartbeat_interval, relay, archive)
                        end = relay.seal(exited=wait_outcome == 'exited', code=code, complete=complete)
                        if end and archive is not None:
                            archive.write(end)
                            archive.flush()
                        archived = output_digest(events_path, req.artifact_roots) if archive is not None else None
                        answer = relay.finish(archived, complete=complete)
                        if wait_outcome == 'exited' and relay.mismatch is not None:
                            wait_outcome = 'check_failed'
                        if relay.event_answer and answer is not None and wait_outcome == 'exited':
                            if stdout is None:
                                capture = _capture_output(req, members, suffix_source=suffix_source)
                                with suppress(RunnerRefused, OSError, tier_receipt.ReceiptError):
                                    stdout, publish = resources.enter_context(capture)
                            if stdout is not None:
                                stdout.write(answer)
                                stdout.flush()
                        elif relay.event_answer:
                            publish = None
                    observed_code = code
                    outcome = wait_outcome
                    if wait_outcome == 'exited':
                        outcome = adapter.limits.classify(FinishedAttempt(code, req.log))
                    if outcome != 'interrupted':
                        output_ready = publish is None or (wait_outcome == 'exited' and publish())
                        if relay and relay.event_answer and publish is None:
                            output_ready = False
                        digest = output_digest(req.output, req.artifact_roots) if output_ready else None
                        if digest is None and outcome == 'exited':
                            outcome = 'check_failed'
                        print(f'done {req.id} exit {code}', file=stderr, flush=True)
                        return result(outcome, code, child, digest)
                except KeyboardInterrupt:
                    _stop(child, req.id, stderr)
                print(f'done {req.id} exit 130', file=stderr, flush=True)
                raise RunInterrupted(result('interrupted', 130, child)) from None
    except KeyboardInterrupt:
        raise
    except BaseException as error:
        if child is None:
            raise
        _stop(child, req.id, stderr)
        exit_code = observed_code if observed_code is not None else child.returncode
        failed = result('runner_failed', exit_code, child)
        try:
            error.run_result = failed  # type: ignore[attr-defined]
        except BaseException:
            if on_unreported_start is not None:
                on_unreported_start()
        raise

TYPE_CHECKING = False

if not TYPE_CHECKING:
    from modelrouter import _child_getattr

    __getattr__ = _child_getattr(__name__)

del TYPE_CHECKING
