"""Read committed objects and report working-copy changes separately."""

import codecs
import hashlib
import io
import os
import re
import resource
import select
import shutil
import stat
import subprocess
import tempfile
import time
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Generator, Iterable, Iterator
from contextlib import ExitStack, closing, contextmanager
from contextvars import ContextVar
from pathlib import Path

from .model import ChangeFlag, Entry, Uncommitted

MAX_TREE_ENTRIES = 200_000
MAX_HASH_BYTES = 1_073_741_824
GIT_SECONDS = 120
MIN_GIT = (2, 34)
LINE_ENDING_WARNING = "Line-ending conversion or filters can make an unchanged file appear to have unstaged changes."
INCOMPLETE_WARNING = "The check for uncommitted changes is not complete. The review covers committed content only."

_GIT = shutil.which("git", path="/usr/local/bin:/usr/bin:/bin")
_OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_FILE = ("100644", "100755")
_RULE_LIMIT = 1 << 20
_MAX_LIST_BYTES = 64 << 20
_INDEX_DATA = 512 << 20
_INDEX_SECONDS = 20
_MAX_PATH_BYTES = 4096
_MAX_RULE_BYTES = 64 << 20
_MAX_SINGLE_RUNS = 1000
_MAX_SINGLE_PAIRS = 1_000_000
_ignore_deadline = ContextVar("_ignore_deadline", default=float("inf"))
_DIR = os.O_DIRECTORY | os.O_NOFOLLOW
_CONFIG = re.compile(r"GIT_CONFIG_(?:GLOBAL|SYSTEM|NOSYSTEM|PARAMETERS|COUNT|(?:KEY|VALUE)_[0-9]+)")


class RepositoryRefused(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        super().__init__(message or code)


def bad_path(path: str) -> bool:
    try:
        if len(path.encode()) > _MAX_PATH_BYTES:
            return True
    except UnicodeError:
        return True
    return (
        "\\" in path or ":$" in path or any(unicodedata.category(c) == "Cc" for c in path)
        # Windows ignores dots and spaces at the end of a name.
        or any(len(part) <= 12 and re.fullmatch(r"[^/]{1,7}~[0-9]{1,6}[^/]{0,4}", part)
               for part in (name.rstrip(". ") for name in path.split("/")))
    )


def _lookup_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or _CONFIG.fullmatch(k)}


def _timeout() -> float:
    remaining = _ignore_deadline.get() - time.monotonic()
    if remaining <= 0:
        raise RepositoryRefused("ignore-rules")
    return min(GIT_SECONDS, remaining)


def _run(args: list[str], env: dict[str, str], data: bytes = b"", codes: tuple[int, ...] = (0,),
         code: str = "repository") -> subprocess.CompletedProcess[bytes]:
    if not _GIT:
        raise RepositoryRefused("repository")
    try:
        result = subprocess.run([_GIT, *args], env=env, input=data, capture_output=True,
                                timeout=_timeout(), check=False)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        raise RepositoryRefused(code) from None
    if result.returncode not in codes or result.stderr:
        if code == "repository-path" and b"safe.directory" in result.stderr:
            raise RepositoryRefused(code, "Check ownership before adding this repository to safe.directory.")
        if code == "repository-path":
            raise RepositoryRefused(code, "repository-path: Check the Git folder or run git worktree repair.")
        raise RepositoryRefused(code)
    return result


def _closed(top: Path, home: Path, args: list[str]) -> tuple[list[str], dict[str, str]]:
    env = dict(PATH="/usr/bin:/bin", HOME=str(home), LC_ALL="C", GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL="/dev/null", GIT_ATTR_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="",
               GIT_NO_REPLACE_OBJECTS="1", GIT_PAGER="cat")
    options = ["--no-pager", "--no-optional-locks", "--no-replace-objects"]
    if "check-ignore" not in args:
        options.append("--literal-pathspecs")
        env["GIT_LITERAL_PATHSPECS"] = "1"
    for setting in ("core.fsmonitor=false", "core.untrackedCache=false", "core.hooksPath=/dev/null",
                    "protocol.allow=never", "core.sshCommand=false", "credential.helper=",
                    "core.attributesFile=/dev/null", f"safe.directory={top}"):
        options.extend(["-c", setting])
    return [*options, "-C", str(top), *args], env


@contextmanager
def _temporary(top: Path, code: str = "repository") -> Iterator[Path]:
    try:
        if Path(tempfile.gettempdir()).resolve().is_relative_to(top):
            raise RepositoryRefused(code)
        with tempfile.TemporaryDirectory() as name:
            yield Path(name)
    except (OSError, ValueError, RuntimeError):
        raise RepositoryRefused(code) from None


def _git(top: Path, *args: str, data: bytes = b"", codes: tuple[int, ...] = (0,)) -> bytes:
    with _temporary(top) as home:
        return _run(*_closed(top, home, list(args)), data, codes).stdout


def _optional_stat(path: Path) -> os.stat_result | None:
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _check_objects(common: Path) -> None:
    objects = common / "objects"
    message = "repository-path: Restore a local object store without symbolic links."
    if not stat.S_ISDIR(objects.lstat().st_mode):
        raise RepositoryRefused("repository-path", message)
    with os.scandir(objects) as entries:
        for entry in entries:
            if entry.is_symlink():
                raise RepositoryRefused("repository-path", message)
            if entry.is_dir(follow_symlinks=False):
                with os.scandir(entry.path) as files:
                    if any(file.is_symlink() for file in files):
                        raise RepositoryRefused("repository-path", message)
    for name in ("alternates", "http-alternates"):
        info = _optional_stat(objects / "info" / name)
        if info and (not stat.S_ISREG(info.st_mode) or info.st_size):
            raise RepositoryRefused("repository-path",
                                    "repository-path: Run git repack -a -d and remove the alternates file.")


def _module_worktree(top: Path, git: Path, home: Path) -> bytes:
    def get(path: Path, key: str, *options: str) -> bytes:
        args = ["config", "--file", str(path), "--no-includes", "-z", *options, "--get", key]
        return _run(*_closed(top, home, args), codes=(0, 1), code="repository-path").stdout

    config = git / "config"
    info = _optional_stat(config)
    if not info or not stat.S_ISREG(info.st_mode):
        return b""
    value = get(config, "core.worktree")
    if not value and get(config, "extensions.worktreeConfig", "--bool") == b"true\0":
        local = git / "config.worktree"
        info = _optional_stat(local)
        if info and stat.S_ISREG(info.st_mode):
            value = get(local, "core.worktree")
    return value[:-1]


def _points_to(git: Path, target: bytes, expected: Path) -> bool:
    try:
        return bool(target) and (git / os.fsdecode(target)).resolve(strict=True) == expected
    except (OSError, ValueError, RuntimeError):
        return False


def _check_layout(top: Path, git: Path, common: Path, home: Path) -> None:
    marker = top / ".git"
    mode = marker.lstat().st_mode
    repair = "repository-path: Check the .git location or run git worktree repair."
    if stat.S_ISREG(mode):
        repair = ("repository-path: The Git folder must be inside the top folder or belong to "
                  "a linked worktree or a submodule. For a moved worktree, run git worktree repair.")
    shared = _optional_stat(git / "commondir")
    if stat.S_ISDIR(mode):
        valid = marker == git == common and shared is None
    elif not stat.S_ISREG(mode):
        valid = False
    elif shared is not None:
        back = git / "gitdir"
        valid = (stat.S_ISREG(shared.st_mode) and git.parent == common / "worktrees"
                 and stat.S_ISREG(back.lstat().st_mode))
        if valid:
            with back.open("rb") as stream:
                raw = stream.read(4097)
            target = raw.removesuffix(b"\n").removesuffix(b"\r")
            valid = len(raw) <= 4096 and _points_to(git, target, marker)
    else:
        value = _module_worktree(top, git, home) if git == common else b""
        valid = _points_to(git, value, top)
    if not valid:
        raise RepositoryRefused("repository-path", repair)
    _check_objects(common)


def open_repository(path: str | Path) -> Repository:
    try:
        return _open_repository(path)
    except (OSError, ValueError, RuntimeError):
        raise RepositoryRefused("repository-path", "repository-path: Check the worktree paths.") from None


def _open_repository(path: str | Path) -> Repository:
    if not str(path):
        raise RepositoryRefused("repository-path")
    version = _run(["--version"], _lookup_env()).stdout
    match = re.match(rb"git version (\d+)\.(\d+)", version)
    if not match or tuple(map(int, match.groups())) < MIN_GIT:
        raise RepositoryRefused("repository")
    info = _run(["-C", str(path), "rev-parse", "--show-toplevel", "--absolute-git-dir",
                 "--is-bare-repository"], _lookup_env(), code="repository-path").stdout.split(b"\n")
    if len(info) != 4 or info[2:] != [b"false", b""] or not all(map(os.path.isabs, info[:2])):
        raise RepositoryRefused("repository-path")
    top = Path(os.fsdecode(info[0])).resolve(strict=True)
    if not Path(path).resolve(strict=True).is_relative_to(top):
        raise RepositoryRefused("repository-path", "repository-path: Select a folder inside the worktree.")
    with _temporary(top, "repository-path") as home:
        check = _closed(top, home, ["rev-parse", "--absolute-git-dir", "--path-format=absolute", "--git-common-dir"])
        result = _run(*check, code="repository-path").stdout.split(b"\n")
        if len(result) != 3 or result[0] != info[1] or result[2] or not os.path.isabs(result[1]):
            raise RepositoryRefused("repository-path")
        git, common = (Path(os.fsdecode(p)).resolve(strict=True) for p in result[:2])
        _check_layout(top, git, common, home)
    return Repository(top)


def _records(data: bytes) -> list[bytes]:
    if not data:
        return []
    if not data.endswith(b"\0"):
        raise RepositoryRefused("repository")
    return data[:-1].split(b"\0")


def _check_oid(oid: str) -> None:
    if not _OID.fullmatch(oid):
        raise RepositoryRefused("repository")


@contextmanager
def _process(top: Path, *args: str, stderr: int = subprocess.DEVNULL) -> Iterator[subprocess.Popen[bytes]]:
    if not _GIT:
        raise RepositoryRefused("repository")
    with _temporary(top) as home:
        options, env = _closed(top, home, list(args))
        try:
            with subprocess.Popen([_GIT, *options], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=stderr, bufsize=0) as proc:
                try:
                    if args[0] in ("diff-index", "ls-files"):
                        # Git can expand sparse directories before writing any output.
                        try:
                            resource.prlimit(proc.pid, resource.RLIMIT_DATA, (_INDEX_DATA, _INDEX_DATA))
                        except ProcessLookupError:
                            pass
                    yield proc
                finally:
                    if proc.poll() is None:
                        proc.kill()
        except (OSError, subprocess.TimeoutExpired, ValueError, RuntimeError):
            raise RepositoryRefused("repository") from None


def _read(fd: int, size: int, deadline: float) -> bytes:
    remaining = deadline - time.monotonic()
    poller = select.poll()
    poller.register(fd, select.POLLIN)
    if remaining <= 0 or not poller.poll(remaining * 1000):
        raise RepositoryRefused("repository")
    return os.read(fd, size)


def _listing(top: Path, *args: str) -> Generator[bytes]:
    deadline = time.monotonic() + (_INDEX_SECONDS if args[0] == "ls-files" else _timeout())
    with _temporary(top) as scratch, tempfile.TemporaryFile(dir=scratch) as errors, \
            _process(top, *args, stderr=errors.fileno()) as proc:
        assert proc.stdout
        pending = bytearray()
        count = total = 0
        while chunk := _read(proc.stdout.fileno(), min(65536, _MAX_LIST_BYTES + 1 - total), deadline):
            total += len(chunk)
            if total > _MAX_LIST_BYTES:
                raise RepositoryRefused("repository")
            *rows, tail = chunk.split(b"\0")
            for row in rows:
                count += 1
                if count > MAX_TREE_ENTRIES:
                    raise RepositoryRefused("repository")
                if pending:
                    pending.extend(row)
                    row = bytes(pending)
                    pending.clear()
                yield row
            pending.extend(tail)
        if pending or proc.wait(timeout=deadline - time.monotonic()) or errors.tell():
            raise RepositoryRefused("repository")


def _blob(fd: int, oid: str) -> bytes:
    deadline = time.monotonic() + _timeout()
    buffer = bytearray()
    while b"\n" not in buffer:
        part = _read(fd, 4096, deadline)
        if not part:
            raise RepositoryRefused("repository")
        buffer.extend(part)
        if len(buffer) >= 100 and b"\n" not in buffer[:100]:
            raise RepositoryRefused("repository")
    header, _, body = buffer.partition(b"\n")
    match = re.fullmatch(oid.encode() + rb" blob ([0-9]+)", header)
    if not match:
        raise RepositoryRefused("repository")
    size = int(match[1]) + 1
    while len(body) < size:
        chunk = _read(fd, min(size - len(body), 65536), deadline)
        if not chunk:
            raise RepositoryRefused("repository")
        body.extend(chunk)
    if len(body) != size or not body.endswith(b"\n"):
        raise RepositoryRefused("repository")
    body.pop()
    return bytes(body)


_TEXT_CHUNK = 65536
_DRAIN_LIMIT = 8 << 20


class Repository:
    def __init__(self, top: Path) -> None:
        self.top = top

    def resolve(self, rev: str) -> str:
        if not rev or ".." in rev or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}([~^][0-9]{0,4})*", rev):
            raise RepositoryRefused("commit")
        with _temporary(self.top) as home:
            args = ["-c", "core.warnAmbiguousRefs=true", "rev-parse", "--verify", "--end-of-options", rev + "^{commit}"]
            out = _run(*_closed(self.top, home, args), code="commit").stdout
        if not out.endswith(b"\n") or not _OID.fullmatch(os.fsdecode(out[:-1])):
            raise RepositoryRefused("commit")
        return out[:-1].decode()

    def tree(self, oid: str) -> dict[str, Entry]:
        _check_oid(oid)
        with closing(_listing(self.top, "ls-tree", "-r", "-z", "-l", "--full-tree", oid)) as rows:
            return self._parse_tree(rows)

    @staticmethod
    def _parse_tree(rows: Iterator[bytes]) -> dict[str, Entry]:
        entries = {}
        for row in rows:
            meta, _, raw = row.partition(b"\t")
            fields = os.fsdecode(meta).split()
            if len(fields) != 4 or not raw:
                raise RepositoryRefused("repository")
            mode, kind, obj, size = fields
            _check_oid(obj)
            path = raw.decode("utf8", "surrogateescape")
            if mode == "160000":
                valid = kind == "commit" and size == "-"
            else:
                valid = mode in (*_FILE, "120000") and kind == "blob" and size.isdecimal() and len(size) <= 20
            if not valid or path in entries:
                raise RepositoryRefused("repository")
            entries[path] = Entry(path, mode, obj, None if size == "-" else int(size))
        return entries

    @contextmanager
    def text_reader(self, *, max_text: int, max_read: int) -> Iterator[Callable[[Entry], str | None]]:
        """Bound text per object and actual blob bytes across the batch."""
        stack = ExitStack()
        proc: subprocess.Popen[bytes] | None = None
        budget = max_read
        closed = False

        def read(entry: Entry) -> str | None:
            nonlocal proc, budget
            _check_oid(entry.oid)
            deadline = time.monotonic() + _timeout()
            if proc is None:
                proc = stack.enter_context(_process(self.top, "cat-file", "--batch"))
            assert proc.stdin and proc.stdout
            fd = proc.stdout.fileno()
            proc.stdin.write(entry.oid.encode() + b"\n")
            header = bytearray()
            while b"\n" not in header:
                if len(header) >= 100:
                    raise RepositoryRefused("repository")
                part = _read(fd, min(4096, budget + 1, max_text + 1), deadline)
                if not part:
                    raise RepositoryRefused("repository")
                header.extend(part)
            line, _, pending = header.partition(b"\n")
            match = re.fullmatch(entry.oid.encode() + rb" blob ([0-9]+)", line)
            if len(line) >= 100 or not match:
                raise RepositoryRefused("repository")
            size = int(match[1])
            if entry.size is not None and entry.size != size:
                raise RepositoryRefused("repository")

            decoder = codecs.getincrementaldecoder("utf-8")()
            output = io.StringIO()
            remaining = size
            binary = False
            while remaining:
                count = min(remaining, _TEXT_CHUNK, budget + 1)
                if not binary:
                    count = min(count, max_text - (size - remaining) + 1)
                if pending:
                    chunk = bytes(pending[:count])
                    del pending[:count]
                else:
                    chunk = _read(fd, count, deadline)
                budget -= len(chunk)
                if not chunk or budget < 0:
                    raise RepositoryRefused("repository")
                remaining -= len(chunk)
                if binary:
                    continue
                try:
                    decoded = None if b"\0" in chunk else decoder.decode(chunk, final=not remaining)
                except UnicodeDecodeError:
                    decoded = None
                if decoded is None:
                    binary = True
                    output.close()
                    if remaining > _DRAIN_LIMIT:
                        stack.close()
                        proc = None
                        return None
                elif size - remaining > max_text:
                    raise RepositoryRefused("repository")
                else:
                    output.write(decoded)
            if (pending or _read(fd, 1, deadline)) != b"\n":
                raise RepositoryRefused("repository")
            return None if binary else output.getvalue()

        def checked(entry: Entry) -> str | None:
            nonlocal closed
            if closed:
                raise RepositoryRefused("repository")
            try:
                closed = True
                value = read(entry)
                closed = False
                return value
            except OSError:
                raise RepositoryRefused("repository") from None
            finally:
                if closed:
                    stack.close()

        try:
            yield checked
        finally:
            closed = True
            stack.close()

    def blobs(self, oids: Iterable[str]) -> Iterator[tuple[str, bytes | None]]:
        with _process(self.top, "cat-file", "--batch") as proc:
            assert proc.stdin and proc.stdout
            for oid in oids:
                _check_oid(oid)
                proc.stdin.write(oid.encode() + b"\n")
                yield oid, _blob(proc.stdout.fileno(), oid)
            proc.stdin.close()
            if _read(proc.stdout.fileno(), 1, time.monotonic() + _timeout()) or proc.wait(timeout=_timeout()):
                raise RepositoryRefused("repository")

    def ignored(self, commit_oid: str, paths: Iterable[str]) -> frozenset[str]:
        try:
            with _ignore_deadline.set(time.monotonic() + GIT_SECONDS):
                selected = set()
                for path in paths:
                    _timeout()
                    if not bad_path(path):
                        selected.add(path)
                result = _ignored(self, commit_oid, sorted(selected))
                _timeout()
                return result
        except (OSError, ValueError, RuntimeError, RepositoryRefused) as exc:
            if isinstance(exc, RepositoryRefused) and exc.code == "ignore-rules":
                raise
            raise RepositoryRefused("ignore-rules") from None

    def uncommitted(self) -> Uncommitted:
        try:
            # Raw diff-index can queue the entire diff before emitting its first record.
            args = ("diff-index", "--cached", "--quiet", "--no-ext-diff", "--no-renames",
                    "--ignore-submodules=none", "HEAD", "--")
            with _process(self.top, *args, stderr=subprocess.PIPE) as proc:
                _, errors = proc.communicate(timeout=_INDEX_SECONDS)
                if errors or proc.returncode not in (0, 1):
                    raise RepositoryRefused("repository")
                staged: ChangeFlag = "yes" if proc.returncode else "no"
        except (RepositoryRefused, OSError, ValueError, RuntimeError):
            staged = "unknown"
        try:
            unstaged = _unstaged(self.top)
        except (RepositoryRefused, OSError, ValueError, RuntimeError):
            unstaged = "unknown"
        try:
            untracked = _untracked(self.top)
        except (RepositoryRefused, OSError, ValueError, RuntimeError):
            untracked = "unknown"
        return Uncommitted(staged, unstaged, untracked)


def _form(part: str) -> str:
    part = part.upper()
    for _ in range(2):
        part = unicodedata.normalize("NFKD", part.casefold())
    return "".join(c for c in part if unicodedata.category(c) not in {"Mn", "Me", "Cf", "Cn"}
                   and c not in "\u115f\u1160").rstrip(". ")


def _safe_parts(path: str) -> tuple[str, ...]:
    parts = tuple(path.split("/"))
    for p in parts:
        _timeout()
        if p in ("", ".", "..") or _form(p) == ".git":
            raise RepositoryRefused("ignore-rules")
    return parts


@contextmanager
def _scratch(top: Path) -> Iterator[Path]:
    with _temporary(top) as root:
        probe = root / "case-probe"
        try:
            probe.mkdir()
            try:
                (root / "CASE-PROBE").lstat()
            except FileNotFoundError:
                probe.rmdir()
            else:
                raise FileExistsError
        except OSError:
            raise RepositoryRefused("ignore-rules",
                                    "TMPDIR must name a folder on a drive that keeps case apart.") from None
        _git(root, "init", "--quiet", "--template=")
        yield root


def _local_sources(top: Path) -> tuple[list[Path], str]:
    env = _lookup_env()
    config = ["-C", str(top), "config"]
    answer = _run([*config, "--show-scope", "--includes", "--type=path", "-z", "--get-all",
                   "core.excludesFile"], env, codes=(0, 1))
    pairs = _records(answer.stdout)
    if len(pairs) % 2 or bool(pairs) != (answer.returncode == 0):
        raise RepositoryRefused("ignore-rules")
    exclude = _git(top, "rev-parse", "--git-path", "info/exclude").removesuffix(b"\n")
    sources = [top / os.fsdecode(exclude)]
    for scope, path in zip(pairs[::2], pairs[1::2], strict=True):
        _timeout()
        if scope not in (b"system", b"global", b"local", b"worktree", b"command"):
            raise RepositoryRefused("ignore-rules")
        if path:
            sources.append(top / os.fsdecode(path))
    if not {b"system", b"global"}.intersection(pairs[::2]):
        base = Path(env.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        sources.append(top / base / "git/ignore")
    case = _run([*config, "--includes", "--type=bool", "--get", "core.ignoreCase"], env, codes=(0, 1))
    if case.returncode == 1 and not case.stdout:
        return list(dict.fromkeys(sources)), "false"
    if case.returncode or case.stdout not in (b"true\n", b"false\n"):
        raise RepositoryRefused("ignore-rules")
    return list(dict.fromkeys(sources)), case.stdout.strip().decode()


def _check_ignore(root: Path, case: str, paths: list[str], local: bytes = b"") -> set[str]:
    rules = root / ".git/review-excludes"
    rules.write_bytes(local)
    data = bytearray()
    for path in paths:
        _timeout()
        data.extend(b"./" + path.encode() + b"\0")
    out = _git(root, "-c", f"core.ignoreCase={case}", "-c", f"core.excludesFile={rules}",
               "check-ignore", "--no-index", "-z", "--stdin", data=bytes(data), codes=(0, 1))
    matches = set()
    for raw in _records(out):
        _timeout()
        if not raw.startswith(b"./"):
            raise RepositoryRefused("ignore-rules")
        matches.add(raw[2:].decode())
    if not matches.issubset(paths):
        raise RepositoryRefused("ignore-rules")
    return matches


def _write_rule(root: Path, folder: tuple[str, ...], content: bytes) -> None:
    directory = root.joinpath(*folder)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".gitignore").open("xb") as stream:
        stream.write(content)


def _ignored(repo: Repository, oid: str, paths: list[str]) -> frozenset[str]:
    remaining = _MAX_RULE_BYTES

    def charge(content: bytes) -> None:
        nonlocal remaining
        _timeout()
        remaining -= len(content)
        if remaining < 0 or len(content) > _RULE_LIMIT:
            raise RepositoryRefused("ignore-rules")

    sources, case = _local_sources(repo.top)
    places: dict[tuple[str, ...], list[str]] = defaultdict(list)
    rules = {}
    for name, entry in repo.tree(oid).items():
        _timeout()
        part = name[name.rfind("/") + 1:]
        if len(part) > _MAX_PATH_BYTES or len(part.encode("utf8", "surrogateescape")) > _MAX_PATH_BYTES:
            continue
        if _form(part) != ".gitignore":
            continue
        if bad_path(name) or entry.mode not in _FILE or entry.size is None or entry.size > _RULE_LIMIT:
            raise RepositoryRefused("ignore-rules")
        folder = _safe_parts(name)[:-1]
        places[tuple(map(_form, folder))].append(name)
        rules[name] = entry.oid

    # Include exact ancestors too when any ancestor has another spelling.
    singles: dict[str, dict[str, tuple[str, ...]]] = defaultdict(dict)
    pairs = 0
    for path in paths:
        parts = _safe_parts(path)
        forms = tuple(map(_form, parts))
        parents = {}
        ambiguous = False
        for i in range(len(parts)):
            _timeout()
            matches = places.get(forms[:i])
            if not matches:
                continue
            folder = parts[:i]
            exact = "/".join((*folder, ".gitignore"))
            for rule in matches:
                _timeout()
                parents[rule] = folder
                ambiguous |= rule != exact
                if ambiguous and len(parents) > _MAX_SINGLE_RUNS:
                    raise RepositoryRefused("ignore-rules")
        if ambiguous:
            pairs += len(parents)
            if pairs > _MAX_SINGLE_PAIRS:
                raise RepositoryRefused("ignore-rules")
            for rule, folder in parents.items():
                _timeout()
                singles[rule][path] = folder
                if len(singles) > _MAX_SINGLE_RUNS:
                    raise RepositoryRefused("ignore-rules")

    with _scratch(repo.top) as root:
        for name, (_, content) in zip(rules, repo.blobs(rules.values()), strict=True):
            if content is None or len(content) > _RULE_LIMIT:
                raise RepositoryRefused("ignore-rules")
            if name.split("/")[-1] == ".gitignore":
                charge(content)
                _write_rule(root, _safe_parts(name)[:-1], content)
        ignored = _check_ignore(root, case, paths)

    for name, (_, content) in zip(singles, repo.blobs(rules[n] for n in singles), strict=True):
        if content is None or len(content) > _RULE_LIMIT:
            raise RepositoryRefused("ignore-rules")
        with _scratch(repo.top) as root:
            for folder in set(singles[name].values()):
                charge(content)
                _write_rule(root, folder, content)
            ignored.update(_check_ignore(root, case, list(singles[name])))

    with _scratch(repo.top) as root:
        for source in sources:
            _timeout()
            try:
                fd = os.open(source, os.O_RDONLY | os.O_NONBLOCK)
            except (FileNotFoundError, NotADirectoryError):
                continue
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if stat.S_ISCHR(info.st_mode) and info.st_rdev == os.stat(os.devnull).st_rdev:
                    continue
                if not stat.S_ISREG(info.st_mode):
                    raise RepositoryRefused("ignore-rules")
                content = stream.read(_RULE_LIMIT + 1)
                charge(content)
                ignored.update(_check_ignore(root, case, paths, content))
    return frozenset(ignored)


def _untracked(top: Path) -> ChangeFlag:
    args = ("ls-files", "--others", "--exclude-standard", "-z", "--directory", "--no-empty-directory")
    with tempfile.TemporaryFile() as errors, _process(top, *args, stderr=errors.fileno()) as proc:
        assert proc.stdout
        deadline = time.monotonic() + GIT_SECONDS
        chunk = _read(proc.stdout.fileno(), 4096, deadline)
        if not chunk:
            return "unknown" if proc.wait(timeout=GIT_SECONDS) or errors.tell() else "no"
        while b"\0" not in chunk:
            chunk = _read(proc.stdout.fileno(), 4096, deadline)
            if not chunk:
                return "unknown"
        return "yes"


def _compare(root: int, path: bytes, tag: bytes, mode: bytes, oid: bytes,
             file_mode: bool, remaining: int) -> tuple[ChangeFlag, int]:
    parts = path.split(b"/")
    if any(p in (b"", b".", b"..") for p in parts):
        raise ValueError
    with ExitStack() as stack:
        parent = root
        try:
            for part in parts[:-1]:
                parent = os.open(part, os.O_PATH | _DIR, dir_fd=parent)
                stack.callback(os.close, parent)
            name = parts[-1]
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except NotADirectoryError:
            return "yes", remaining
        except FileNotFoundError:
            return ("no" if tag == b"S" or mode == b"160000" else "yes"), remaining
        if mode == b"160000":
            if not stat.S_ISDIR(info.st_mode):
                return "unknown", remaining
            directory = os.open(name, _DIR, dir_fd=parent)
            stack.callback(os.close, directory)
            with os.scandir(directory) as children:
                return ("unknown" if next(children, None) else "no"), remaining

        digest = hashlib.new("sha1" if len(oid) == 40 else "sha256", usedforsecurity=False)
        if mode == b"120000":
            if not stat.S_ISLNK(info.st_mode):
                return "yes", remaining
            target = os.readlink(name, dir_fd=parent)
            if len(target) > remaining:
                return "unknown", -1
            digest.update(f"blob {len(target)}\0".encode() + target)
            remaining -= len(target)
        else:
            if not stat.S_ISREG(info.st_mode):
                return "yes", remaining
            if file_mode and bool(info.st_mode & stat.S_IXUSR) != (mode == b"100755"):
                return "yes", remaining
            fd = os.open(name, os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            stack.callback(os.close, fd)
            current = os.fstat(fd)
            if not stat.S_ISREG(current.st_mode) or not os.path.samestat(info, current):
                return "unknown", remaining
            size = current.st_size
            if size > remaining:
                return "unknown", -1
            digest.update(f"blob {size}\0".encode())
            remaining -= size
            while size:
                chunk = os.read(fd, min(size, 65536))
                if not chunk:
                    return "unknown", remaining
                digest.update(chunk)
                size -= len(chunk)
            if os.read(fd, 1):
                return "unknown", remaining
        return ("no" if digest.hexdigest().encode() == oid else "yes"), remaining


def _unstaged(top: Path) -> ChangeFlag:
    entries = list(_listing(top, "ls-files", "-s", "-t", "-z"))
    file_mode = _git(top, "config", "--type=bool", "--get", "core.fileMode", codes=(0, 1)) != b"false\n"
    root = os.open(top, os.O_PATH | _DIR)
    remaining = MAX_HASH_BYTES
    result: ChangeFlag = "no"
    with ExitStack() as stack:
        stack.callback(os.close, root)
        for record in entries:
            if result == "yes" or remaining < 0:
                break
            meta, path = record.split(b"\t", 1)
            tag, mode, oid, stage = meta.split()
            if stage != b"0":
                result = "yes"
                continue
            flag, remaining = _compare(root, path, tag, mode, oid, file_mode, remaining)
            if flag != "no":
                result = flag
        return result
