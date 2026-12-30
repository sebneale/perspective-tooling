"""Serialize a set mutation with checkpoint.sh and check its session owner."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import subprocess
import tempfile
import time


class ClaimError(Exception):
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


@contextmanager
def set_guard(folder):
    folder = Path(folder)
    owner = folder / ".owner"
    lock = folder / ".owner.lock"
    if not owner.is_dir() and not lock.exists():
        yield
        return
    wait = os.environ.get("CYCLE_CLAIM_LOCK_WAIT", "30")
    stale = os.environ.get("CYCLE_CLAIM_STALE", "1800")
    for name, value in (("CYCLE_CLAIM_LOCK_WAIT", wait), ("CYCLE_CLAIM_STALE", stale)):
        if not (value.isascii() and value.isdecimal()):
            raise ClaimError(f"FAIL {name} must be a whole number", 1)
    with lock.open("a") as handle:
        deadline = time.monotonic() + float(wait)
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ClaimError(f"CLAIM busy lock={wait}", 5) from None
                time.sleep(min(.02, remaining))
        if not owner.is_dir():
            yield
            return
        claim = owner / "claim"
        session = os.environ.get("CLAUDE_CODE_SESSION_ID")
        current = claim.read_text().split()[0] if claim.exists() else ""
        if not session or session != current:
            beat = owner / "beat"
            age = int(time.time()) - int(beat.stat().st_mtime) if beat.exists() else 0
            runs = 0
            requests = [*folder.glob("*_run_request.json"),
                        *folder.glob("research/rq*a*/*_run_request.json")]
            for request in requests:
                identifier = request.name.removesuffix("_run_request.json")
                if not request.with_name(f"{identifier}_run_verdict.json").exists():
                    try:
                        research = request.parent != folder
                        if research and request.parent.name != identifier:
                            runs += 1
                            continue
                        result = subprocess.run(
                            [Path(__file__).with_name("explicit_run.sh"), "peek", folder,
                             f"research/{identifier}" if research else identifier],
                            capture_output=True, check=False)
                    except OSError:
                        runs += 1
                        continue
                    fields = result.stdout.split()
                    if (result.returncode or len(fields) < 3 or fields[0] != b"RUN"
                            or fields[2] not in (b"peek/settled", b"peek/gone")):
                        runs += 1
            why = "no-session" if not session else "owner" if current else "released"
            raise ClaimError(f"CLAIM refused owner={current[:12] or '-'} beat={age} runs={runs} why={why}", 4)
        yield
        (owner / "beat").touch()


@contextmanager
def staging_directory(folder):
    with set_guard(folder):
        parent = folder / ".stage"
        parent.mkdir(mode=0o700, exist_ok=True)
        if parent.is_symlink():
            raise ValueError("unsafe staging directory")
        parent.chmod(0o700)
        staging = tempfile.TemporaryDirectory(dir=parent)
    with staging as directory:
        yield Path(directory)
