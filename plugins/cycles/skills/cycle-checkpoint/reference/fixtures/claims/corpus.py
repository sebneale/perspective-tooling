"""End-to-end claim cases in a disposable scratch root."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
from string import Template

FIX = Path(__file__).resolve().parent
REF = FIX.parents[1]
PLAN = REF.parents[1] / "cycle-plan/reference"
CP = REF / "checkpoint.sh"
HOOK = REF / "hooks/sessionstart_reinject.sh"
FILE = PLAN / "file_round.sh"
OWNER = "fixture-session"
OTHER = "pickup"
STOP = "set owned by another session — stop; do not resume this cycle"
checks = 0
cases = 0


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expect(value, detail):
    global checks
    if not value:
        raise AssertionError(detail)
    checks += 1


def run(args, code=0, match=None, session=OWNER, **kw):
    env = dict(os.environ, CLAUDE_CODE_SESSION_ID=session, **kw.pop("extra", {}))
    if not session:
        del env["CLAUDE_CODE_SESSION_ID"]
    result = subprocess.run(args, env=env, capture_output=True, timeout=12, **kw)
    text = result.stdout.decode()
    expect(result.returncode == code and (match is None or re.search(match, text)),
           (args, code, result.returncode, text, result.stderr))
    return text


def cp(op, *args, **kw):
    return run([CP, op, S, *args], **kw)


def event(session):
    return json.dumps(dict(session_id=session, hook_event_name="SessionStart", source="compact")).encode()


def render(name, **values):
    return Template((FIX / name).read_text()).substitute(T=T, S=S, identity=S.name, **values)


def snapshot():
    return {p: digest(p) for folder in [S, registry] for p in folder.rglob("*") if p.is_file()}


def setup():
    for folder in (S, registry):
        if folder.exists():
            shutil.rmtree(folder)
    S.mkdir(parents=True)
    (S / "commission.md").write_text("fixture\n")
    state.write_text(render("state.md", hash=digest(T / "root/profile.md")))
    block.write_text(state.read_text().partition("## LEDGER")[0])


def offer():
    cp("write")
    latest = Path((registry / (OWNER + ".path")).read_text().strip())
    (S / "NEXT.md").write_text(render("next.md", latest=latest.name, latest_hash=digest(latest)))
    before = state.read_bytes()
    line = cp("next", dest).strip()
    receipt = f"NEXT {digest(dest)} own\n".encode() if (S / ".owner").is_dir() else b""
    expect(state.read_bytes() == before + receipt, line)
    return line


def live():
    (S / "hub_context.md").write_text("## Bindings\n")
    paths = {key: str(S / ("monitor1_" + key)) for key in ("receipt", "exit_file", "log", "output")}
    (S / "monitor1_run_request.json").write_text(json.dumps(dict(
        schema="run-request-1", id="monitor1", paths=dict(paths, artifact_root=str(S)),
        router={"state_dir": str(T / "run-state")}, argv=[], prompt={})))
    fields = Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()
    (S / "monitor1_run_spawn.json").write_text(json.dumps(dict(
        pid=os.getpid(), start_ticks=int(fields[19]),
        boot_id=Path("/proc/sys/kernel/random/boot_id").read_text().strip())))
    run([PLAN / "explicit_run.sh", "peek", S, "monitor1"], match="peek/live ")


def shared():
    global cases
    # Both backends run the same mutation and refusal matrix under the same transitions.
    python_guard = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from set_guard import set_guard, ClaimError
try:
    with set_guard(sys.argv[2]):
        with (Path(sys.argv[2]) / 'state.md').open('a') as f:
            f.write('shared probe\\n')
except ClaimError as exc:
    print(exc)
    sys.exit(exc.code)
"""
    for cmd in ([CP, "ledger", S, "shared probe"], [sys.executable, "-B", "-c", python_guard, PLAN, S]):
        setup()
        cp("write")
        for variable in ("CYCLE_CLAIM_LOCK_WAIT", "CYCLE_CLAIM_STALE"):
            run(cmd, extra={variable: "invalid"})
            before = state.read_bytes()
            run([HOOK], input=event(OWNER), match="## RESUME", extra={variable: "invalid"})
            appended = state.read_bytes()[len(before):]
            expect(re.fullmatch(rb"resumed after compaction [^\n]+: checkpoint 1 CURRENT\n", appended), appended)
            cp("claim", code=1, match=f"FAIL {variable}", extra={variable: "invalid"})
        cp("claim")
        for variable in ("CYCLE_CLAIM_LOCK_WAIT", "CYCLE_CLAIM_STALE"):
            before = snapshot()
            for value in ("", "-1", "0.5", "x+1"):
                out = run(cmd, 1, extra={variable: value})
                expect(out == f"FAIL {variable} must be a whole number\n", out)
                expect(snapshot() == before, variable)
            cases += 1
        setup()
        for phase, session, code, message in [
            ("legacy", "", 0, None), ("first-lock", OWNER, 5, "CLAIM busy lock=0"),
            ("first", OWNER, 0, None), ("held", OWNER, 0, None),
            ("other", OTHER, 4, "why=owner"), ("unset", "", 4, "why=no-session"),
            ("fresh", OTHER, 4, "why=owner"), ("live", OTHER, 4, "runs=1 why=owner"),
            ("refused-peek", OTHER, 4, "runs=1 why=owner"),
            ("stale", OTHER, 0, None), ("busy", OTHER, 5, "CLAIM busy lock=0"),
            ("release", OTHER, 4, "why=released"), ("new", OWNER, 0, None)]:
            cases += 1
            flags = ["--takeover", "--reason", "fixture"]
            if phase == "legacy":
                cp("claim", session="", code=4, match="why=no-session")
                cp("release", code=1, match=r"^FAIL [^\n]+\n$")
            if phase in ("first", "held", "new"):
                cp("claim", match="CLAIM held" if phase == "held" else "CLAIM ok")
            if phase in ("fresh", "other", "live", "refused-peek"):
                if phase == "live":
                    live()
                    os.utime(beat, (1, 1))
                if phase == "refused-peek":
                    (S / "hub_context.md").unlink()
                    run([PLAN / "explicit_run.sh", "peek", S, "monitor1"], 99, "refused/wrapper cmd=peek")
                cp("claim", *(flags if phase != "other" else []), session=OTHER, code=4, match=message)
            if phase == "stale":
                (S / "monitor1_run_verdict.json").write_text("{}")
                cp("claim", *flags, session=OTHER, match="CLAIM ok")
            if phase == "release":
                cp("release", session=OTHER, match="RELEASED")
            if phase == "first-lock":
                cp("write")
                lock.touch()
            before = snapshot()
            if phase in ("first-lock", "busy"):
                with lock.open("r") as f:
                    fcntl.flock(f, fcntl.LOCK_EX)
                    env = {"CYCLE_CLAIM_LOCK_WAIT": "0"}
                    run(cmd, code, message, session, extra=env)
                    if phase == "first-lock":
                        expect(before == snapshot(), phase)
                        out = run([HOOK], input=event(OWNER), extra=env)
                        expect(block.read_text().strip() in out and STOP not in out
                               and "ledger append skipped: lock busy" in out.splitlines(), out)
            else:
                run(cmd, code, message, session)
            if code:
                expect(before == snapshot(), phase)
            else:
                expect(state.read_text().endswith("shared probe\n"), phase)


def pickup():
    setup()
    cp("claim")
    offer()
    old = T / "older"
    old.write_bytes(dest.read_bytes())
    (S / "NEXT.md").write_bytes(old.read_bytes().replace(b"revision 3", b"revision 4"))
    cp("next", dest)
    foreign = dest.with_name("input.md")
    foreign.write_bytes(dest.read_bytes().replace(b"plan-cycle fixture", b"plan-cycle input", 1))
    before = state.read_bytes()
    closed = run([CP, "next", "--close", foreign, S]).strip()
    expect(state.read_bytes() == before, "close appended a receipt")
    cp("ledger", closed)
    original = dest.read_bytes()
    live()
    cp("claim", "--next", old, session=OTHER, code=4, match="why=next-stale")
    cp("claim", "--next", dest, match="CLAIM held")
    markers = S / ".owner/consumed"
    expect(not list(markers.iterdir()), "owner consumed hand-off")
    block.write_text(block.read_text().replace("check monitor1 then exit then gate", "wait on carried monitor1"))
    cp("resume-set", block)
    cp("claim", "--next", dest, session=OTHER, match="CLAIM ok")
    expect((markers / ("next_" + digest(dest)[:12])).read_text().strip() == digest(dest), "marker")
    status = cp("status", session=OTHER, code=1)
    expect(status.startswith("FAIL ") and "\n## RESUME\n" in status and
           "Next: wait on carried monitor1\nowner=pickup" in status and "pointer=fixture-session.path" in status, status)
    cp("claim", "--next", dest, code=4, match="why=next-taken")
    for cmd in ([CP, "write", S], [CP, "ledger", S, "unauthorized"], [CP, "next", S, dest],
                [CP, "next", "--close", dest], [CP, "release", S], [CP, "clear", S],
                [CP, "freeze", S, "commission.md"], [CP, "capture", S, "baseline", "hub"],
                [CP, "resume-set", S, block], [FILE, T / "audit", S / "commission.md", state],
                [HOOK]):
        before = snapshot()
        if cmd == [HOOK]:
            expect(run(cmd, input=event(OWNER)).strip() == STOP, "displaced hook")
        else:
            run(cmd, 4, "why=owner")
        expect(before == snapshot() and dest.read_bytes() == original, cmd)
    # The new owner follows the hook's carried-run instruction against the live fixture.
    cp("claim", session=OTHER, match="CLAIM held")
    shutil.copy2(registry / (OWNER + ".path"), registry / (OTHER + ".path"))
    hook_text = run([HOOK], session=OTHER, input=event(OTHER))
    expect("wait on the existing run and never relaunch" in hook_text and "wait on carried monitor1" in hook_text,
           "carried run omitted")
    run([PLAN / "explicit_run.sh", "peek", S, "monitor1"], match="peek/live ", session=OTHER)
    cp("release", session=OTHER)
    cp("claim", session="third")
    cp("release", session="third")
    cp("claim", "--next", dest, code=4, match="why=next-taken")
    cp("claim", session=OTHER)
    cp("resume-set", "--from-checkpoint", "1", session=OTHER)
    cp("next", dest, code=4, match="why=next-taken", session=OTHER)
    expect(dest.read_bytes() == original, "changed hand-off")
    state.write_text(state.read_text().replace("check monitor1 then exit then gate", "tampered"))
    cp("write", code=1, match="^FAIL RESUME changed outside resume-set\n$", session=OTHER)
    expect(not (S / "checkpoint2.md").exists(), "tampered checkpoint")
    cp("status", session=OTHER, code=1, match="resume=moved")
    cp("resume-set", "--from-checkpoint", "1", session=OTHER)
    cp("write", session=OTHER)
    cp("status", session=OTHER, match="^CURRENT [^\n]+\n## RESUME\n")
    with lock.open("r") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        before = snapshot()
        args = dict(extra={"CYCLE_CLAIM_LOCK_WAIT": "0"})
        run([HOOK], input=event(OTHER), match=r"(?s)## RESUME.*ledger append skipped: lock busy", **args)
        expect(run([HOOK], input=event(OWNER), **args).strip() == STOP, "busy displaced hook")
        expect(before == snapshot(), "busy hook wrote")


def closing():
    setup()
    offer()
    caller = S.parent / "caller"
    caller.mkdir()
    (caller / "state.md").write_bytes(state.read_bytes())
    close = [CP, "next", "--close", dest]
    run(close + [caller], match="NEXT")
    cp("claim")
    run(close, match="NEXT")
    run([CP, "claim", caller], session=OTHER)
    before = dest.read_bytes()
    run(close + [caller], 4, "why=owner", OTHER)
    expect(dest.read_bytes() == before, "closed foreign hand-off")
    cp("release")
    run(close, 4, "why=released")
    caller_beat = caller / ".owner/beat"
    os.utime(caller_beat, (1, 1))
    run(close + [caller], session=OTHER)
    expect(caller_beat.stat().st_mtime > 1, "caller beat")
    run(close, 1, "^FAIL .*set", extra={"CYCLE_SCRATCH_ROOT": str(T / "missing")})


def freezing():
    setup()
    cp("claim")
    stage = S / ".stage/work"
    stage.mkdir(parents=True)
    staged = stage / "capture"
    staged.touch()
    path = S / "commission.md"
    for internal in (state, lock, S / ".owner/claim", staged):
        before = snapshot()
        modes = {f: f.stat().st_mode for f in before}
        cp("freeze", path, internal, code=1, match="^FAIL ")
        expect(snapshot() == before and all(f.stat().st_mode == mode for f, mode in modes.items()), internal)
    line = f"FROZEN commission.md {digest(path)}\n"
    expect(cp("freeze", path) == line, "freeze")
    expect(path.stat().st_mode & 0o777 == 0o444, "mode")
    run(["cp", block, path], 1)
    expect(cp("freeze", path) == line and state.read_text().count(line) == 1, "repeat freeze")
    before = state.read_bytes()
    path.chmod(0o644)
    path.write_bytes(b"changed")
    cp("freeze", path, code=1, match="FAIL frozen file changed: commission.md")
    link = S / "link"
    link.symlink_to(path)
    name = S / ("a" * 90)
    name.touch()
    for bad in (link, name):
        cp("freeze", bad, code=1, match="FAIL")
    expect(before == state.read_bytes() and name.stat().st_mode & 0o200, "invalid freeze")


def captures():
    setup()
    cp("claim")
    offer()
    cp("claim", "--next", dest, session=OTHER)
    a = S / "baseline_hub.txt"
    b = S / "baseline_protected.txt"
    a.write_text("first capture\n")
    b.write_text("second capture\n")
    # Use a sibling test copy to substitute the backend without a production override.
    mock = T / "skills/cycle-checkpoint/reference/checkpoint.sh"
    mock.parent.mkdir(parents=True)
    shutil.copy2(CP, mock)
    stub = T / "skills/cycle-plan/reference/capture.sh"
    stub.parent.mkdir(parents=True)
    stub.write_text(f"#!{sys.executable}\n" + """
import os, sys
from pathlib import Path
Path(os.environ['CYCLE_REPO_MAP']).write_text(' '.join(sorted(os.environ)))
folder, label, *_ = sys.argv[1:]
(Path(folder) / (label + '_hub.txt')).write_text('new capture')
""")
    stub.chmod(0o755)
    envfile = T / "map"
    os.environ.update(CYCLE_REPO_MAP=str(envfile), PROTECTED_ROOTS=str(T / "protected"), CAPTURE_DIFF_LINES="40")
    for args in (["baseline", "hub"], ["--protected", b.name, "hub"],
                 ["--compare", "--diff-out", a.name, a, b]):
        before = snapshot()
        run([mock, "capture", S, *args], 4, "^CAPTURE refused .* why=owner\n$")
        expect(before == snapshot() and not envfile.exists(), "displaced capture")
    run([mock, "capture", S, "baseline", "hub"], 4, "why=exists:baseline_hub.txt", OTHER)
    expect(a.read_text() == "first capture\n" and b.read_text() == "second capture\n", "clobber")
    expect(run([mock, "capture", S, "baseline_r1", "hub"], session=OTHER) == "", "silent capture")
    expect(envfile.read_text().split() == sorted(["PATH", "HOME", "LC_ALL", "CYCLE_REPO_MAP",
                                                "PROTECTED_ROOTS", "CAPTURE_DIFF_LINES"]), "environment")
    expect((S / "baseline_r1_hub.txt").stat().st_mode & 0o777 == 0o444, "published mode")
    del os.environ["PROTECTED_ROOTS"]
    run([mock, "capture", S, "baseline_r2", "hub"], session=OTHER)
    expect("PROTECTED_ROOTS" not in envfile.read_text().split() and (S / "baseline_r2_hub.txt").is_file(),
           "label without protected roots")
    cp("capture", "--protected", "missing.txt", "hub", session=OTHER, code=1, match="absolute protected roots")
    diff = S / "cmp1.txt"
    args = ["--compare", "--diff-out", diff.name, a, b]
    out = cp("capture", *args, session=OTHER, code=1)
    expect(out == f"DIFFERENT {a.name} vs {b.name}:\n{diff}\n", out)
    direct = T / "reference.diff"
    run([PLAN / "capture.sh", "--compare", "--diff-out", direct, a, b], 1)
    expect(diff.is_file() and diff.stat().st_mode & 0o777 == 0o444 and digest(diff) == digest(direct), "diff")
    cp("capture", *args, session=OTHER, code=4, match="^CAPTURE refused .* why=exists:cmp1.txt\n$")
    cp("capture", "--compare", "--diff-out", "cmp2.txt", a, a, session=OTHER, match="^IDENTICAL\n$")
    expect(not (S / "cmp2.txt").exists() and not list((S / ".stage").iterdir()), "capture cleanup")


def arguments():
    setup()
    cp("claim")
    offer()
    before = snapshot()
    for args in (("claim", "--next"), ("claim", "--reason"), ("claim", "--addendum"),
                 ("resume-set",), ("resume-set", "--from-checkpoint"), ("capture",),
                 ("capture", "--protected"), ("capture", "--compare"),
                 ("capture", "--compare", "--diff-out"), ("capture", "--compare", "--expect-head"),
                 ("release", "extra"), ("clear", "extra")):
        out = cp(*args, code=1, extra={"CYCLE_REPO_MAP": "/map", "PROTECTED_ROOTS": "/roots"})
        expect(re.fullmatch(r"FAIL [^\n]+\n", out) and snapshot() == before, args)
    usage = run([CP], 1)
    expect(usage.startswith("FAIL usage:") and len(usage.rstrip().encode()) <= 160 and
           all(op in usage for op in ("claim", "release", "freeze", "capture", "resume-set")), usage)


def reasons():
    setup()
    cp("claim")
    os.utime(beat, (1, 1))
    line = f"CLAIM takeover gen=2 by={OTHER} from={OWNER[:12]} why=stale"
    size = 160 - len(line + " reason=")
    reason = "é" + "a" * (size - 2)
    before = snapshot()
    for invalid in (reason + "x", "two\nlines", "two\rlines"):
        cp("claim", "--takeover", "--reason", invalid, session=OTHER, code=1, match=r"^FAIL [^\n]+\n$")
        expect(snapshot() == before, "invalid takeover reason changed set")
    cp("claim", "--takeover", "--reason", reason, session=OTHER)
    expect((S / ".owner/log").read_text().splitlines()[-1] == line + " reason=" + reason, "reason in log")
    expect(state.read_text().splitlines()[-1] == line, "reason in ledger")


def regressions():
    setup()
    cp("claim")
    offer()
    # The guard must not alter filing's shell options or parent failure messages.
    args = [FILE, T / "filed", "commission.md", "state.md"]
    shim = T / "file-bin"
    shim.mkdir()
    (shim / "ln").write_text("#!/bin/sh\nexit 5\n")
    (shim / "ln").chmod(0o755)
    run(args, 1, "^FAIL publish: hard link refused", cwd=S, extra={"PATH": str(shim) + ":" + os.environ["PATH"]})
    run(args, cwd=S, match="^FILED ")
    run(args, 1, "^FAIL destination exists:", cwd=S)
    expect((S / "commission.md").stat().st_mode & 0o777 == 0o444, "relative filing mode")
    for code in [4, 5]:
        shim = T / "bin"
        shim.mkdir(exist_ok=True)
        (shim / "chmod").write_text(f"#!/bin/sh\nexit {code}\n")
        (shim / "chmod").chmod(0o755)
        cp("freeze", "commission.md", code=1, match="^FAIL checkpoint: I/O error\n$",
           extra={"PATH": str(shim) + ":" + os.environ["PATH"]})
    nodir = T / "no-flock"
    nodir.mkdir()
    for tool in ("dirname", "stat", "wc", "sha256sum", "tail", "date", "sed"):
        (nodir / tool).symlink_to(shutil.which(tool))
    shutil.copy2(registry / (OWNER + ".path"), registry / (OTHER + ".path"))
    before = snapshot()
    missing = {"PATH": str(nodir)}
    owner_out = run(["/bin/bash", HOOK], input=event(OWNER), extra=missing)
    expect(block.read_text() in owner_out and "ledger append failed: claim requires flock\n" in owner_out,
           "missing flock owner hook")
    expect(run(["/bin/bash", HOOK], input=event(OTHER), extra=missing).strip() == STOP, "missing flock displaced hook")
    expect(snapshot() == before, "missing flock hook wrote")
    for tool in ("bash", "realpath"):
        (nodir / tool).symlink_to(shutil.which(tool))
    run(["/bin/bash", CP, "claim", S], 1, "^FAIL claim requires flock\n$", extra={"PATH": str(nodir)})
    # Inject a failed owner-record rename after marker creation.
    (shim / "mv").write_text("#!/bin/sh\nexit 5\n")
    (shim / "mv").chmod(0o755)
    cp("claim", "--next", dest, session=OTHER, code=1, match="^FAIL ",
       extra={"PATH": str(shim) + ":" + os.environ["PATH"]})
    cp("claim", "--next", dest, session=OTHER, code=4, match="why=next-taken")
    expect((S / ".owner/claim").read_text().split()[0] == OWNER, "previous owner")
    fifo = T / "pipe"
    os.mkfifo(fifo)
    # A FIFO must be rejected without ever waiting on a writer.
    script = 'source "$1"; CP_SET=$2; cp_fields full "$3" || { cp_report; exit 1; }'
    run(["bash", "-c", script, "_", CP, S, fifo], 1, "^FAIL ")
    state.unlink()
    os.mkfifo(state)
    run(["bash", "-c", script, "_", CP, S, ""], 1, "^FAIL ")


def race(commands):
    children = []
    with lock.open("r") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        for session, args in commands:
            child = subprocess.Popen([CP, *args], env=dict(os.environ, CLAUDE_CODE_SESSION_ID=session),
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            children.append(child)
        # Both guard processes must have opened the same lock inode before release.
        for child in children:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                fds = Path(f"/proc/{child.pid}/fd")
                try:
                    if any(fd.readlink() == lock for fd in fds.iterdir()):
                        break
                except FileNotFoundError:
                    pass
                if child.poll() is not None:
                    raise AssertionError(child.communicate())
            else:
                raise AssertionError("command did not reach the lock")
            expect(not select.select([child.stdout], [], [], 0)[0], "early lock output")
    results = []
    for child in children:
        out, err = child.communicate(timeout=8)
        results.append((child.returncode, out.decode().strip()))
        expect(not err, err)
    return results


def races():
    global cases
    setup()
    cp("claim")
    offer()
    baseline = state.read_bytes()
    claims = (S / ".owner/claim").read_bytes()
    log = (S / ".owner/log").read_bytes()
    pointer = registry / (OWNER + ".path")
    original = pointer.read_bytes()
    for op in ("resume-set", "write", "clear"):
        for index in range(50):
            cases += 1
            state.write_bytes(baseline)
            (S / ".owner/claim").write_bytes(claims)
            (S / ".owner/log").write_bytes(log)
            for marker in (S / ".owner/consumed").iterdir():
                marker.unlink()
            (S / "checkpoint2.md").unlink(missing_ok=True)
            pointer.write_bytes(original)
            second_pointer = registry / (OTHER + ".path")
            second_pointer.write_bytes(original)
            if op == "resume-set":
                line = f"whole line {index}"
                result = race([(OWNER, [op, S, block]), (OWNER, ["ledger", S, line])])
                expect([rc for rc, _ in result] == [0, 0] and
                       state.read_bytes() == baseline + line.encode() + b"\n", result)
                continue
            (rc, output), (take, _) = race([(OWNER, [op, S]), (OTHER, ["claim", S, "--next", dest])])
            expect(take == 0 and rc in (0, 4), (op, rc, take, output))
            lines = state.read_bytes()[len(baseline):].decode().splitlines()
            expect(state.read_bytes().startswith(baseline), "partial ledger prefix")
            if rc == 4:
                expect(lines == [f"CLAIM takeover gen=2 by={OTHER} from={OWNER[:12]} why=handoff"] and
                       "why=owner" in output and not (S / "checkpoint2.md").exists()
                       and second_pointer.read_bytes() == original, (op, lines))
            elif op == "write":
                expect(len(lines) == 2 and re.fullmatch(re.escape(output) + r" [0-9TZ:-]+", lines[0]) and lines[1] == f"CLAIM takeover gen=2 by={OTHER} from={OWNER[:12]} why=handoff"
                       and output.startswith("CHECKPOINT 2 ") and (S / "checkpoint2.md").exists(), lines)
            else:
                expect(lines == ["CLEARED set-registrations", f"CLAIM release gen=2 by={OWNER[:12]} why=clear", f"CLAIM ok gen=3 by={OTHER} why=handoff"]
                       and not second_pointer.exists(), lines)


def writer_refusals():
    setup()
    cp("claim")
    explicit = PLAN/"explicit_run.sh"
    research = PLAN/"research_lane.sh"
    route = PLAN/"tier_route.sh"
    local = PLAN/"local_lane.sh"
    commands = [
        [explicit, "launch", S, "attempt", "--role", "primary", "--tier", "medium",
         "--sandbox", "read-only", "--workdir", T, "--out", "out.md"],
        [route, "status", S, "attempt"],
        [route, "explain", S, "attempt", "--row", "extract", "--pin", "a/b/high"],
    ]
    for mode in ("status", "chat", "summarise", "embed", "rank", "anchors", "project", "screen"):
        commands.append([local, mode, S, "attempt"])
    for mode in ("run", "status", "wait", "gate", "verify", "build", "merge", "sample-plan",
                 "freeze", "accept-risk", "check-questions"):
        args = [research, mode, S]
        if mode in ("run", "status", "wait", "gate", "verify", "build"):
            args.append("rq1a1")
        if mode == "wait":
            args.extend(["--for", "1"])
        if mode == "accept-risk":
            args.append("commission_addendum_1.md")
        commands.append(args)
    before = snapshot()
    env = {"CYCLE_ROUTER":"shadow", "CYCLE_CLAIM_LOCK_WAIT":"0"}
    for command in commands:
        run(command, code=4, match=r"^CLAIM refused [^\n]+\n\Z", session=OTHER, extra=env)
        with lock.open() as held:
            fcntl.flock(held,fcntl.LOCK_EX)
            run(command, code=5, match=r"^CLAIM busy lock=0\n\Z", extra=env)
        run(command, code=1, match=r"^FAIL CYCLE_CLAIM_STALE must be a whole number\n\Z",
            extra=dict(env,CYCLE_CLAIM_STALE="bad"))
        expect(snapshot() == before, command)


def worktrees():
    """Two sets, one repository: the fixed worktree has one holder at a time."""
    global S, state
    first, second = S, S.with_name("other-set")
    root = S.parent / "wt"
    tree, record = root / "hub", root / ".hub.holder"
    repo = T / "wt-repo"
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    clean.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")

    def git(*args, at=repo):
        subprocess.run(["git", "-C", at, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       env=clean, check=True, capture_output=True, timeout=12)

    def use(folder):
        global S, state
        S, state = folder, folder / "state.md"

    def begin(session):
        if S.exists():
            shutil.rmtree(S)
        S.mkdir(parents=True)
        (S / "commission.md").write_text("fixture\n")
        state.write_text(render("state.md", hash=digest(T / "root/profile.md")))
        (S / "hub_context.md").write_text("## Bindings\n")
        cp("claim", session=session)

    def take(*extra, **kw):
        return cp("worktree", "take", tree, *extra, **kw)

    def refused(why, *extra, **kw):
        before = (record.read_bytes() if record.exists() else None, state.read_bytes(), tree.exists())
        take(*extra, code=4, match=rf"^WORKTREE refused hub holder=\S+ why={why}\n$", **kw)
        expect(before == (record.read_bytes() if record.exists() else None, state.read_bytes(), tree.exists()), why)

    repo.mkdir()
    git("init", "-q")
    (repo / "a").write_text("a\n")
    git("add", "a")
    git("commit", "-q", "-m", "one")
    try:
        setup()
        take(code=1, match="^FAIL worktree requires a claimed set")
        begin(OWNER)
        for bad in (root / "../wt/hub", T / "hub", root / "hub/x", root / ".hub", root):
            cp("worktree", "take", bad, code=1, match="^FAIL worktree must be ")
        take("--addendum", "absent.md", code=1, match="^FAIL worktree addendum")
        outside = S.parent / "addendum.md"
        outside.write_text("outside\n")
        linked = S / "addendum-link"
        linked.symlink_to(S / "commission.md")
        for bad in (linked, outside, S / "commission.md"):
            take("--addendum", bad, code=1, match="^FAIL worktree addendum must be")
        linked.unlink()
        outside.unlink()
        root.symlink_to(repo)
        take(code=1, match="^FAIL worktree root must be canonical")
        root.unlink()
        cp("worktree", "give", tree, code=4, match="why=holder")
        take(match="^WORKTREE ok hub why=free from=-\n$")
        expect(record.read_text() == f"{S}\n", "holder")
        expect("WORKTREE take hub why=free from=-" in state.read_text().splitlines(), "take ledger")
        before = record.read_bytes(), state.read_bytes()
        for action in ("take", "give"):
            cp("worktree", action, tree, code=4, match=r"^CLAIM refused [^\n]+\n\Z", session=OTHER)
            expect(before == (record.read_bytes(), state.read_bytes()), action)
        git("worktree", "add", "-q", "--detach", str(tree))
        (tree / "a").write_text("work of the first set\n")
        take(match="^WORKTREE held hub\n$")
        cp("worktree", "give", tree, code=4, match="why=present")
        # Another set must not get the folder while the first is claimed, stale or only stopped.
        use(second)
        begin(OTHER)
        ruling = S / "addendum1.md"
        ruling.write_text("take it\n")
        for extra in ((), ("--reason", "mine"), ("--addendum", ruling)):
            refused("live", *extra, session=OTHER)
        os.utime(first / ".owner/beat", (1, 1))
        refused("live", session=OTHER)
        use(first)
        cp("release")
        use(second)
        refused("unfinished", session=OTHER)
        # A run of the released set that still writes there outranks a ruling.
        use(first)
        live()
        use(second)
        refused("runs", "--addendum", ruling, session=OTHER)
        for item in first.glob("monitor1_*"):
            item.unlink()
        use(first)
        cp("claim")
        cp("clear")
        use(second)
        refused("dirty", session=OTHER)
        refused("dirty", "--reason", "mine", session=OTHER)
        git("checkout", "-q", "--", "a", at=tree)
        (tree / "new").write_text("untracked\n")
        refused("dirty", session=OTHER, extra={"GIT_DIR": str(repo / ".git"), "GIT_WORK_TREE": str(repo)})
        (tree / "new").unlink()
        take(session=OTHER, match=f"^WORKTREE ok hub why=left from={first.name}\n$")
        expect(record.read_text() == f"{second}\n", "new holder")
        # The first set comes back and finds its folder taken.
        use(first)
        cp("claim")
        refused("live")
        # A ruling opens the folder of a stopped set, dirty or not.
        use(second)
        cp("release", session=OTHER)
        (tree / "a").write_text("work of the second set\n")
        use(first)
        refused("unfinished")
        (S / "addendum2.md").write_text("ruled\n")
        take("--addendum", "addendum2.md", match="^WORKTREE ok hub why=addendum from=other-set\n$")
        expect((tree / "a").read_text() == "work of the second set\n", "take changed the folder")
        git("worktree", "remove", "--force", str(tree))
        cp("worktree", "give", tree, match="^WORKTREE given hub\n$")
        expect(not record.exists(), "record kept after give")
        # A folder from before this record existed.
        git("worktree", "add", "-q", "--detach", str(tree))
        (tree / "a").write_text("work of an unknown set\n")
        refused("dirty")
        refused("dirty", "--reason", "mine")
        git("checkout", "-q", "--", "a", at=tree)
        refused("unrecorded")
        take("--reason", "left by an older release", match="why=reason from=-")
        expect("left by an older release" in (S / ".owner/worktrees").read_text(), "reason kept")
        git("worktree", "remove", "--force", str(tree))
        cp("worktree", "give", tree)
        tree.mkdir()
        refused("not-a-worktree", "--addendum", "addendum2.md")
        tree.rmdir()
        tree.symlink_to(repo)
        refused("not-a-worktree", "--addendum", "addendum2.md")
        tree.unlink()
        target = root / "holder"
        target.write_text(f"{S}\n")
        record.symlink_to(target)
        take(code=1, match="^FAIL worktree holder record is not a file")
        record.unlink()
        target.unlink()
        record.mkdir()
        take(code=1, match="^FAIL worktree holder record is not a file")
        record.rmdir()
        for holder in (S, second):
            record.write_text(f"{holder}\n{holder}\n")
            take(code=1, match="^FAIL worktree holder record is damaged")
        for damaged in (f"{S}\nx\n", "", "/elsewhere/set\n", f"{S.parent}/a/b\n"):
            record.write_text(damaged)
            take(code=1, match="^FAIL worktree holder record is damaged")
        record.unlink()
        with (root / ".hub.lock").open() as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            take(code=5, match="^WORKTREE busy hub\n$", extra={"CYCLE_CLAIM_LOCK_WAIT": "0"})
        # Both sets ask at once: one gets the folder.
        use(second)
        cp("claim", session=OTHER)
        jobs = [subprocess.Popen([CP, "worktree", folder, "take", tree], stdout=subprocess.PIPE,
                                 env=dict(os.environ, CLAUDE_CODE_SESSION_ID=who))
                for folder, who in ((first, OWNER), (second, OTHER))]
        codes = sorted(job.wait(timeout=12) for job in jobs)
        for job in jobs:
            job.stdout.close()
        expect(codes == [0, 4], codes)
        # With no folder, a release suffices once all runs have ended.
        record.write_text(f"{first}\n")
        refused("live", session=OTHER)
        use(first)
        cp("release")
        live()
        use(second)
        refused("runs", session=OTHER)
        for item in first.glob("monitor1_*"):
            item.unlink()
        take(session=OTHER, match=f"^WORKTREE ok hub why=free from={first.name}\n$")
        # A set whose folder is gone holds nothing.
        shutil.rmtree(first)
        record.write_text(f"{first}\n")
        take(session=OTHER, match=f"why=free from={first.name}")
        git("worktree", "add", "-q", "--detach", str(tree))
        for gone in (first, first.with_name("x" * 120)):
            record.write_text(f"{gone}\n")
            (tree / "a").write_text("work of a lost set\n")
            refused("dirty", session=OTHER)
            refused("dirty", "--reason", "mine", session=OTHER)
            git("checkout", "-q", "--", "a", at=tree)
            refused("unrecorded", session=OTHER)
            take("--reason", "creation checked", session=OTHER,
                 match=f"^WORKTREE ok hub why=reason from={gone.name}\n$")
            expect(f"WORKTREE take hub why=reason from={gone.name[:60]}" in state.read_text().splitlines(),
                   "missing holder ledger")
    finally:
        use(first)
        shutil.rmtree(second, ignore_errors=True)
        shutil.rmtree(root, ignore_errors=True)


def scan():
    skills = REF.parents[1]
    texts = list(skills.glob("*/SKILL.md")) + list(skills.glob("*/reference/*.md"))
    texts.extend(skills.glob("*/reference/hooks/*.sh"))
    forbidden = re.compile(r'(?<![\w_])capture\.sh["\x27` ]+(?:(?:--protected|--compare)\s+)?["\x27]?(?:\$\{?S\b|<set>)|'
                           r'(?i:\b(?:edit|rewrite|refresh|update|replace|fix|freeze) (?:the |current |structured )*`?(?:\$S/state\.md`? )?`?(?:## )?RESUME\b)')
    for example in ('capture.sh --protected "$S/file"', 'capture.sh --compare "$S/a" "$S/b"',
                    'fix RESUME', 'freeze RESUME', 'edit `$S/state.md` RESUME', 'fix $S/state.md RESUME'):
        expect(forbidden.search(example), example)
    for path in texts:
        expect(not forbidden.search(path.read_text()), path)


corpus_tmp = os.environ.get("CYCLE_CORPUS_TMP") or os.environ.get("TMPDIR") or "/tmp"
with tempfile.TemporaryDirectory(prefix="cl.", dir=corpus_tmp) as folder:
    T = Path(folder)
    S = T / "plan-cycle/fixture"
    state = S / "state.md"
    block = T / "block"
    registry = T / "registry"
    lock = S / ".owner.lock"
    beat = S / ".owner/beat"
    dest = T / "root/.claude/cycle/next/fixture.md"
    os.environ.update(CYCLE_SCRATCH_ROOT=folder, CYCLE_CHECKPOINT_REGISTRY=str(registry))
    for directory in (T / "root/wt", T / "wt"):
        directory.mkdir(parents=True)
    (T / "root/profile.md").write_text("synthetic profile\n")
    shared()
    for case in (pickup, closing, freezing, captures, arguments, reasons, regressions, writer_refusals, worktrees, scan):
        case()
        cases += 1
    races()
    setup()
    legacy_line = offer()
    # Reconstruct the previously published bytes and their authentic receipt.
    current_hash = digest(dest)
    header, rest = dest.read_text().split("## Decisions\n", 1)
    legacy = header.replace("Stop: decision\n", "") + "## Paste\n" + rest.split("## Paste\n", 1)[1]
    legacy = legacy.replace("## Preconditions", "## Decisions\nD-fixture-1 awaiting ruling\n## Preconditions")
    dest.write_text(legacy)
    legacy_line = legacy_line.replace(current_hash, digest(dest))
    before = state.read_bytes()
    cp("clear", match="^CLEARED set-registrations\n$")
    expect(state.read_bytes() == before, "legacy clear appended a receipt")
    cp("ledger", legacy_line)
    cp("claim")
    cp("claim", "--next", dest, session=OTHER, match="CLAIM ok")
    cases += 1
    S = S.with_name("x" * 80)
    state = S / "state.md"
    dest = dest.with_name(S.name + ".md")
    for release in (True, False):
        setup()
        cp("claim")
        offer()
        if release:
            cp("release")
        cp("claim", "--next", dest, session=OTHER, match="CLAIM ok")
        cases += 1
    cp("clear", session=OTHER)
    expect(state.read_text().splitlines()[-2:] ==
           ["CLEARED set-registrations", f"CLAIM release gen=3 by={OTHER} why=clear"], "clear ledger order")
assert not list(REF.parents[2].rglob("__pycache__"))
print(f"ALL GREEN claim corpus: {cases} cases ({checks} checks)")
