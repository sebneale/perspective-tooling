"""Run a command and publish a bounded preview of its immutable output."""
from array import array
from collections import defaultdict, deque
from contextlib import ExitStack
import ctypes
import errno
import fcntl
import hashlib
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import tempfile
import termios
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'cycle-plan/reference'))
from set_guard import ClaimError, set_guard

SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
PR_SET_CHILD_SUBREAPER = 36
SIGNAL_GRACE_SECONDS = 10
SIGNAL_KILL_SECONDS = 3


class Failure(Exception):
    def __init__(self, reason, code=1):
        super().__init__('FAIL ' + reason)
        self.code = code


class PreflightComplete(Exception):
    """Exit the read-only guard without recording a mutation."""


class Interrupt:
    received = None
    published = False
    entering_guard = False
    finished_child = None

    def record(self, number, frame):
        if not self.published and self.received is None:
            self.received = signal.Signals(number)
            if self.entering_guard:
                self.check()

    def check(self):
        if self.received is not None and not self.published:
            raise Failure('interrupted by ' + self.received.name, 128 + self.received)


def resolve_set(supplied):
    folder = Path(supplied)
    if not folder.is_absolute() or not folder.is_dir():
        raise Failure('set missing or not absolute', 2)
    folder = folder.resolve(strict=True)
    if str(folder) != supplied.removesuffix('/') or re.search(r'[\s#]', supplied, re.ASCII):
        raise Failure('set must be canonical without whitespace or #', 2)
    return folder


def directory_fd(folder, stack, create=False):
    out = folder / 'out'
    if create:
        try:
            out.mkdir()
        except FileExistsError:
            pass
    try:
        fd = os.open(out, os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        if create:
            raise
        return None
    except OSError as exc:
        if exc.errno in (errno.ENOTDIR, errno.ELOOP):
            raise Failure('invalid output directory', 2) from exc
        raise
    stack.callback(os.close, fd)
    return fd


def check_label(folder, label):
    try:
        with set_guard(folder), ExitStack() as stack:
            fd = directory_fd(folder, stack)
            if fd is not None:
                try:
                    os.stat(label + '.log', dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise Failure('label exists: ' + label, 3)
            raise PreflightComplete
    except PreflightComplete:
        pass


def become_subreaper():
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) < 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def reap_children(child):
    """Return True once the subreaper has no children (and thus no descendants)."""
    # Limit each batch so even a busy command cannot starve pipe reads or deadlines.
    for _ in range(64):
        try:
            event = os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:
            return True
        if event is None:
            break
        if event.si_pid == child.pid:
            child.poll()
        else:
            os.waitpid(event.si_pid, 0)
    return False


def descendants(pid):
    children = defaultdict(list)
    for path in Path('/proc').iterdir():
        if path.name.isdecimal():
            try:
                # comm may contain spaces and parentheses.
                fields = (path / 'stat').read_bytes().rsplit(b')', 1)[1].split()
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                continue
            # A thread-group leader can be a zombie while other threads still run.
            children[int(fields[1])].append((int(path.name), int(fields[2])))
    found = []
    pending = children[pid]
    while pending:
        member = pending.pop()
        found.append(member)
        pending.extend(children[member[0]])
    return found


def stop_group(child, sig):
    deadline = time.monotonic() + SIGNAL_GRACE_SECONDS
    poller = select.poll()
    if not child.stdout.closed:
        pipe = child.stdout.fileno()
        poller.register(pipe, select.POLLIN)
    # Once the leader is reaped, its group number may have been reused.
    if child.returncode is None or any(group == child.pid for _, group in descendants(os.getpid())):
        try:
            os.killpg(child.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass  # Adopted descendants may still be running outside this group.
    while time.monotonic() < deadline:
        if reap_children(child):
            return
        if poller.poll(20) and not os.read(pipe, 65536):
            poller.unregister(pipe)
    deadline = time.monotonic() + SIGNAL_KILL_SECONDS
    while time.monotonic() < deadline:
        if reap_children(child):
            return
        for pid, _ in reversed(descendants(os.getpid())):
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(.01)


def collect(child, capture, interrupt):
    pipe = child.stdout.fileno()
    poller = select.poll()
    poller.register(pipe, select.POLLIN)
    # A background writer may keep the pipe open past the command's exit.
    pidfd = os.pidfd_open(child.pid)
    try:
        poller.register(pidfd, select.POLLIN)
        while child.poll() is None:
            interrupt.check()
            reap_children(child)
            for fd, _ in poller.poll(50):
                if fd == pipe:
                    chunk = os.read(pipe, 65536)
                    if chunk:
                        capture.write(chunk)
                    else:
                        poller.unregister(pipe)
        interrupt.check()
        pending = array('i', [0])
        fcntl.ioctl(pipe, termios.FIONREAD, pending, True)
        remaining = pending[0]
        while remaining:
            chunk = os.read(pipe, min(remaining, 65536))
            capture.write(chunk)
            remaining -= len(chunk)
    finally:
        os.close(pidfd)


def execute(command, capture, interrupt):
    interrupt.check()
    initial_env = dict(entry.split(b'=', 1) for entry in
                       Path('/proc/self/environ').read_bytes().split(b'\0') if b'=' in entry)
    become_subreaper()
    try:
        child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 start_new_session=True, close_fds=False, env=initial_env)
    except OSError as exc:
        if exc.errno not in (errno.ENOENT, errno.ENOTDIR, errno.EACCES, errno.ENOEXEC,
                             errno.EPERM, errno.EISDIR, errno.E2BIG, errno.ETXTBSY):
            raise
        capture.write((str(exc) + '\n').encode(errors='backslashreplace'))
        return 127 if exc.errno in (errno.ENOENT, errno.ENOTDIR) else 126
    with child.stdout:
        try:
            collect(child, capture, interrupt)
        except BaseException:
            stop_group(child, interrupt.received or signal.SIGTERM)
            raise
    interrupt.finished_child = child
    rc = child.returncode
    return 128 - rc if rc < 0 else rc


def summary(snapshot, label, rc, interrupt):
    digest = hashlib.sha256()
    first, last = [], deque(maxlen=5)
    size = count = 0
    snapshot.seek(0)
    while chunk := snapshot.readline(65536):
        prefix = chunk[:164].removesuffix(b'\n')
        while True:
            interrupt.check()
            digest.update(chunk)
            size += len(chunk)
            if chunk.endswith(b'\n') or not (chunk := snapshot.readline(65536)):
                break
        chars = prefix.decode('utf-8', 'backslashreplace')
        safe = ''.join(c if c.isprintable() or c == '\t' else ascii(c)[1:-1] for c in chars)
        (first if count < 5 else last).append(safe.encode()[:160].decode('utf-8', 'ignore'))
        count += 1
    header = (f'OUT {label} exit={rc} lines={count} bytes={size} '
              f'sha={digest.hexdigest()[:12]} path=@S/out/{label}.log')
    return '\n'.join([header, *first, *(['…'] if count > 10 else []), *last]) + '\n'


def run(args, interrupt):
    if len(args) < 4 or args[2] != '--':
        raise Failure('usage: bounded.sh <set> <label> -- <command> [args...]', 2)
    label = args[1]
    if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,63}', label):
        raise Failure('invalid label', 2)
    folder = resolve_set(args[0])
    check_label(folder, label)
    with tempfile.TemporaryFile(dir=folder) as capture:
        rc = execute(args[3:], capture, interrupt)
        interrupt.check()
        with tempfile.NamedTemporaryFile(dir=folder, prefix='.bounded.') as snapshot:
            # Stage the private capture for create-once publication.
            capture.flush()
            remaining = os.fstat(capture.fileno()).st_size
            offset = 0
            while remaining:
                interrupt.check()
                block = os.pread(capture.fileno(), min(remaining, 65536), offset)
                if not block:
                    break
                snapshot.write(block)
                offset += len(block)
                remaining -= len(block)
            snapshot.flush()
            os.fchmod(snapshot.fileno(), 0o444)
            preview = summary(snapshot, label, rc, interrupt)
            with ExitStack() as stack:
                interrupt.entering_guard = True
                try:
                    interrupt.check()
                    stack.enter_context(set_guard(folder))
                finally:
                    interrupt.entering_guard = False
                fd = directory_fd(folder, stack, create=True)
                mask = signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
                try:
                    interrupt.check()
                    try:
                        os.link(snapshot.name, label + '.log', dst_dir_fd=fd)
                    except FileExistsError:
                        raise Failure('label exists: ' + label, 3) from None
                    # Keep the published result through interpreter shutdown.
                    for sig in SIGNALS:
                        signal.signal(sig, signal.SIG_IGN)
                    interrupt.published = True
                finally:
                    signal.pthread_sigmask(signal.SIG_SETMASK, mask)
    sys.stdout.buffer.write(preview.encode())
    sys.stdout.buffer.flush()
    return rc


def main(args):
    try:
        return supervise(args)
    except (Failure, ClaimError) as exc:
        print(exc)
        return exc.code
    except Exception as exc:
        reason = exc.strerror if isinstance(exc, OSError) else str(exc)
        print('FAIL', ' '.join(str(reason).splitlines()))
        return 1


def supervise(args):
    try:
        os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        return run_main(args)

    # Keep the subreaper in a sibling branch. Release it only after signal
    # forwarding is ready, so setup failure cannot leave a command running.
    with ExitStack() as stack:
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
        stack.callback(signal.pthread_sigmask, signal.SIG_SETMASK, mask)
        reader, writer = os.pipe()
        with os.fdopen(reader, 'rb', buffering=0) as gate, os.fdopen(writer, 'wb', buffering=0) as release:
            worker = os.fork()
            if worker == 0:
                release.close()
                if not gate.read(1):
                    return 1
                gate.close()
                return run_main(args, mask)

            gate.close()
            try:
                fd = os.pidfd_open(worker)
                stack.callback(os.close, fd)

                def forward(number, frame):
                    try:
                        signal.pidfd_send_signal(fd, number)
                    except ProcessLookupError:
                        pass

                for sig in SIGNALS:
                    signal.signal(sig, forward)
                    stack.callback(signal.signal, sig, signal.SIG_IGN)
                signal.pthread_sigmask(signal.SIG_SETMASK, mask)
                release.write(b'1')
            except BaseException:
                release.close()
                os.waitpid(worker, 0)
                raise

        while True:
            pid, status = os.wait()
            if pid == worker:
                code = os.waitstatus_to_exitcode(status)
                return code if code >= 0 else 128 - code


def run_main(args, mask=None):
    interrupt = Interrupt()
    for sig in SIGNALS:
        signal.signal(sig, interrupt.record)
    if mask is not None:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
    try:
        return run(args, interrupt)
    finally:
        try:
            interrupt.check()
        except Failure:
            if interrupt.finished_child is not None:
                stop_group(interrupt.finished_child, interrupt.received)
            raise


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
