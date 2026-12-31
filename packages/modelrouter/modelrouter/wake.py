"""Read-only observations and guarded, single-flight wake coordination.

No third-party imports.
Private dependency seams exist for offline tests and the receiving transport.
"""
from __future__ import annotations

import asyncio
import contextlib
import fcntl
import hashlib
import http.client
import ipaddress
import json
import logging
import math
import os
import re
import secrets
import socket
import ssl
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Never, Protocol
from urllib.parse import urlsplit

from modelrouter.endpoint import _LOCALAI, _validate_timeout
from modelrouter.exceptions import AuthenticationError, BackendNotAvailable, ConfigurationError
from modelrouter.utils._env import getenv
from modelrouter.utils._secrets import validate_api_key
from modelrouter.utils._transport import build_ssl_context

if TYPE_CHECKING:
    from modelrouter.routing.trust import TrustResolver

__all__ = ("configured", "status", "ensure_up", "aensure_up", "test_run_reason",
           "WakeStatus", "WakeReport", "WakeError", "WakeRefused", "WakeTimeout")

PROBE_TIMEOUT = 1.0  # Implementation value: M1 awake <=22 ms; failure timing of these 1 s probes is not measured.
PROBE_GRACE = 0.25  # Implementation value: bounds observations when a connect thread returns late.
PLUG_READ_S = 5.0
PLUG_BODY_LIMIT = 64 * 1024  # Implementation value: a status reply is below 1 KiB.
OFF_SECONDS = 8  # M1: timer restored mains at +8.07 s.
P_FLOOR = 3.0  # M1: transient 0.0-0.4 W; S5 minimum 4.0 W.
P_OFF = 8.0  # M1: S5 maximum 5.2 W.
P_ON = 60.0  # M1: running minimum 115.0 W.
GUARD_MIN_SPACING = 3.0  # M1: sample-only power-rise upper bound 2.9 s.
GUARD_MAX_SPAN = 5.0  # M1: below the measured eight-second off interval.
SEND_WITHIN = 2.0  # M1: retained row-7 final-read freshness bound.
SETTLING_DWELL = 30.0  # M1: first S5 band 14.3 s after last SSH.
NO_BOOT_WINDOW = 30.0  # M1: eight-second off + 2.9 s rise + margin.
G = 120.0  # M1: largest health gap 46.2 s + 73.8 s margin.
B = 330.0  # Set 2026-11-04 after Phase 5: slowest readiness 195.2 s + 120 s margin = 315.2 s, raised to 330 s.
COORDINATOR_DEADLINE = B + 60.0  # B plus the M1 coordinator margin.
DEFAULT_TIMEOUT = 480.0  # M1: waiter deadline retained above B and COORDINATOR_DEADLINE.
PROGRESS = 30.0  # M1: retained progress interval.
T_POLL = 3.0  # M1: TCP and pre-signal plug polling interval.
P_POLL = 15.0  # M1: post-signal plug polling interval.
WAITER_POLL = 3.0  # M1: per-caller readiness polling interval.

_LOG = logging.getLogger("modelrouter.wake")
_OFF = {"0", "off", "false", "no"}


class WakeError(BackendNotAvailable):
    def __init__(self, reason: str, *, port: int | None = None, elapsed: float = 0,
                 detail: str = "") -> None:
        self.reason = reason
        message = ("ai-server plug is switched off; a person must turn it on."
                   if reason == "plug-off" else
                   f"ai-server wake: {reason}; port={port}; elapsed={elapsed:.1f}s"
                   + (f"; {detail}" if detail else ""))
        super().__init__(message)


class WakeRefused(WakeError):
    """Physical state does not authorize a signal."""


class WakeTimeout(WakeError):
    """Coordinator or caller deadline expired."""


@dataclass(frozen=True)
class WakeStatus:
    health: int | None
    ssh: bool
    plug_output: bool | None
    plug_power_w: float | None
    timer_active: bool | None
    configured: bool
    plug_error: str | None = None


@dataclass(frozen=True)
class WakeReport:
    signalled: bool
    waited_seconds: float
    rows: tuple[int, ...]
    readiness: Literal["health", "models"]


@dataclass(frozen=True)
class _Power:
    output: bool
    watts: float
    timer: bool = False

    def low(self) -> bool:
        return self.output and not self.timer and P_FLOOR <= self.watts <= P_OFF


class _Clock:
    monotonic = staticmethod(time.monotonic)
    wall = staticmethod(time.time)
    sleep = staticmethod(time.sleep)


class _Time(Protocol):
    def monotonic(self) -> float: ...
    def wall(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...


@dataclass(frozen=True)
class _Binding:
    host: str
    password: str | None = field(default=None, repr=False)
    enabled: bool = field(default=True, compare=False)


@dataclass(frozen=True)
class _Snapshot:
    plug: object
    password: str | None = field(repr=False)
    enabled: bool


_config_lock = threading.Lock()
_config_cache: tuple[Path, float, _Snapshot] | None = None
_inert_logged = False


def _disabled() -> bool:
    return getenv("WAKE", "").lower() in _OFF


def _config_path() -> Path:
    from modelrouter.routing import approvals

    return approvals.account_home() / ".config/ai-server-wake.json"


def _holds_password(raw: bytes) -> bool:
    try:
        data = json.loads(raw.decode())
    except (ValueError, RecursionError):
        return False  # The caller reports the file as unreadable.
    return isinstance(data, dict) and bool(data.get("password"))


def _configuration(*, observe_disabled: bool = False) -> _Binding | None:
    global _config_cache, _inert_logged
    if not observe_disabled and _disabled():
        return None
    from modelrouter.routing import approvals

    try:
        path = _config_path()
    except KeyError:
        raise ConfigurationError("wake account home unavailable") from None
    with _config_lock:
        now = _Clock().monotonic()
        if _config_cache is None or _config_cache[0] != path or now - _config_cache[1] >= 60:
            try:
                raw = approvals.read_trusted_file(path, os.getuid(), private=_holds_password)
            except FileNotFoundError:
                data = {}
            except ValueError as exc:
                raise ConfigurationError(f"wake configuration is untrusted: {exc}") from None
            except OSError:
                raise ConfigurationError("wake configuration is unreadable") from None
            else:
                try:
                    data = json.loads(raw.decode())
                except (ValueError, RecursionError):
                    raise ConfigurationError("wake configuration is unreadable") from None
            if not isinstance(data, dict):
                raise ConfigurationError("wake configuration must be an object")
            password = data.get("password")
            if password is not None and not isinstance(password, str):
                raise ConfigurationError("wake password must be a string")
            enabled = data.get("enabled", True)
            if type(enabled) is not bool:
                raise ConfigurationError("wake enabled must be a boolean")
            _config_cache = (path, now, _Snapshot(data.get("plug"), password or None, enabled))
        snapshot = _config_cache[2]
        if not observe_disabled and not snapshot.enabled:
            return None
        host = os.environ.get("AI_SERVER_PLUG", snapshot.plug)
        if host is None:
            if not _inert_logged:
                _LOG.debug("wake inert: not-configured")
                _inert_logged = True
            return None
        if not isinstance(host, str) or len(host) > 253 or not re.fullmatch(
            r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", host
        ) or any(not label or len(label) > 63 or label.startswith("-") or label.endswith("-")
                 for label in host.split(".")):
            raise ConfigurationError("plug must be a bare host or IPv4 address")
        if re.fullmatch(r"[0-9.]+", host):
            try:
                ipaddress.IPv4Address(host)
            except ValueError:
                raise ConfigurationError("plug must be a bare host or IPv4 address") from None
        return _Binding(host, snapshot.password if host == snapshot.plug else None, snapshot.enabled)


def configured() -> bool:
    return _configuration() is not None


def test_run_reason(*, proc_root: Path = Path("/proc"), pid: int | None = None) -> str | None:
    """Public fail-closed guard for client construction and the final send.

    There is no production override. proc_root is a synthetic-filesystem seam.
    """
    for name in ("PYTEST_VERSION", "PYTEST_CURRENT_TEST"):
        if name in os.environ:
            return name
    if "pytest" in sys.modules:
        return "pytest loaded"
    if not proc_root.is_dir():
        return f"missing {proc_root}"
    current = os.getpid() if pid is None else pid
    visited: set[int] = set()
    while current > 0:
        if current in visited:
            return "unreadable /proc ancestry"
        visited.add(current)
        directory = proc_root / str(current)
        try:
            stat = (directory / "stat").read_text()
            args = (directory / "cmdline").read_bytes().decode(errors="replace").split("\0")
            parent = int(stat[stat.rindex(")") + 1:].split()[1])
        except FileNotFoundError:
            if not directory.exists():
                return None  # Exited ancestor.
            return f"unreadable {directory}"
        except (OSError, ValueError, IndexError):
            return f"unreadable {directory}"
        for i, arg in enumerate(args):
            if Path(arg).name in {"pytest", "py.test"}:
                return "pytest ancestor"
            if arg == "-m" and i + 1 < len(args) and args[i + 1] == "pytest":
                return "pytest ancestor"
            if arg == "-c" and i + 1 < len(args) and "pytest" in args[i + 1]:
                return "pytest ancestor"
        if current == 1:
            break
        current = parent
    return None


test_run_reason.__test__ = False  # type: ignore[attr-defined]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> None:
        return None


def _opener(*handlers: urllib.request.BaseHandler,
            context: ssl.SSLContext | None = None) -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect(),
                                       urllib.request.HTTPSHandler(context=context), *handlers)


def _context(ca_file: str | os.PathLike[str] | None) -> ssl.SSLContext | None:
    path = ca_file if ca_file is not None else os.environ.get(
        "LOCALAI_CA_FILE", str(Path.home() / ".config/ai-keys/ai-server-ca.crt"))
    return build_ssl_context(path)


def _service(service: str) -> tuple[str, int]:
    if service not in _LOCALAI:
        raise ConfigurationError("unknown localai service")
    url = _LOCALAI[service][0]
    port = urlsplit(url).port
    assert port is not None
    return url, port


def _tcp(port: int, timeout: float = 1.0) -> bool:
    host = urlsplit(next(iter(_LOCALAI.values()))[0]).hostname
    assert host is not None
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class _Observer:
    """Physical observations only: no TLS context or credentials."""
    def physical(self) -> tuple[bool, bool]:
        ports = [_service(service)[1] for service in _LOCALAI] + [8999]
        results = [False] * len(ports)
        deadline = time.monotonic() + PROBE_TIMEOUT + PROBE_GRACE

        def probe(index: int, port: int) -> None:
            answering = _tcp(port, PROBE_TIMEOUT)
            if time.monotonic() <= deadline:
                results[index] = answering

        threads = [threading.Thread(target=probe, args=(i, port), daemon=True)
                   for i, port in enumerate(ports)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(max(0, deadline - time.monotonic()))
        return any(results[:-1]), results[-1]

    def ssh(self) -> bool:
        return _tcp(8999)


# Parse the whole challenge, including quoted commas and escaped quotes.
_TOKEN = r"[!#$%&'*+.^_`|~0-9A-Za-z-]+"  # noqa: S105 (a pattern)
_PARAM = re.compile(rf' *({_TOKEN}) *= *(?:"((?:[^"\\]|\\.)*)"|({_TOKEN})) *')


class _Digest:
    count: int
    cnonce: str

    def __init__(self, header: str, previous: _Digest | None) -> None:
        scheme, _, params = header.partition(" ")
        fields: dict[str, str] = {}
        if scheme.lower() != "digest" or not params.isascii() or not params.isprintable():
            raise WakeError("plug-auth-failed")
        while params:
            match = _PARAM.match(params)
            if not match or match[1].lower() in fields:
                raise WakeError("plug-auth-failed")
            fields[match[1].lower()] = (match[3] if match[2] is None else
                                        re.sub(r"\\(.)", r"\1", match[2]))
            params = params[match.end():]
            if params:
                if not params.startswith(",") or not params[1:].strip():
                    raise WakeError("plug-auth-failed")
                params = params[1:]
        if (fields.get("algorithm", "").lower() != "sha-256"
                or "auth" not in [q.strip() for q in fields.get("qop", "").split(",")]
                or not fields.get("realm") or not fields.get("nonce")):
            raise WakeError("plug-auth-failed")
        self.realm, self.nonce = fields["realm"], fields["nonce"]
        self.opaque = fields.get("opaque")
        if previous and (self.realm, self.nonce) == (previous.realm, previous.nonce):
            self.count, self.cnonce = previous.count, previous.cnonce
        else:
            self.count, self.cnonce = 0, secrets.token_hex(16)

    def request(self, url: str, password: str) -> urllib.request.Request:
        def digest(text: str) -> str:
            return hashlib.sha256(text.encode()).hexdigest()

        def quote(text: str) -> str:
            return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

        req = urllib.request.Request(url)  # noqa: S310 (the plug address of the wake file)
        self.count += 1
        nc = f"{self.count:08x}"
        ha1 = digest(f"admin:{self.realm}:{password}")
        ha2 = digest(f"GET:{req.selector}")
        response = digest(f"{ha1}:{self.nonce}:{nc}:{self.cnonce}:auth:{ha2}")
        header = (f'Digest username="admin", realm={quote(self.realm)}, nonce={quote(self.nonce)}, '
                  f'uri={quote(req.selector)}, algorithm=SHA-256, qop=auth, nc={nc}, '
                  f'cnonce="{self.cnonce}", response="{response}"')
        if self.opaque is not None:
            header += f", opaque={quote(self.opaque)}"
        req.add_unredirected_header("Authorization", header)
        return req


class _Access:
    def __init__(self, binding: _Binding) -> None:
        self.host = binding.host
        self.binding: _Binding | None = binding
        self.challenge: _Digest | None = None
        self.attempted = False

    def current(self) -> _Binding | None:
        if self.binding is None:
            return None
        try:
            current = _configuration(observe_disabled=True)
        except ConfigurationError:
            current = None
        if current != self.binding:
            self.binding = None
            self.challenge = None
            if not self.attempted:
                raise WakeError("disabled" if _disabled() else "not-configured")
            return None
        return current


def _bounded(response: Any, clock: _Time, deadline: float) -> bytes | None:
    """Read a small body. A slow or endless reply must not hold the machine lock."""
    body = b""
    while clock.monotonic() < deadline:
        part = response.read1(PLUG_BODY_LIMIT + 1 - len(body))
        if not part:
            return body if clock.monotonic() < deadline else None
        body += part
        if len(body) > PLUG_BODY_LIMIT:
            return None
    return None


class _Cutoff(urllib.request.HTTPHandler):
    """Shut the sockets of one exchange at its deadline.

    A socket timeout starts again with each byte, so a trickling reply never reaches it.
    """
    def __init__(self) -> None:
        super().__init__()
        self._sockets: list[socket.socket] = []
        self._over = threading.Event()

    def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        def connection(host: str, **options: Any) -> http.client.HTTPConnection:
            made = http.client.HTTPConnection(host, **options)
            connect = made.connect

            def tracked() -> None:
                connect()
                self._sockets.append(made.sock)
                if self._over.is_set():
                    raise TimeoutError
            made.connect = tracked  # type: ignore[method-assign]
            return made
        return self.do_open(connection, req)

    def _cut(self) -> None:
        self._over.set()
        for sock in self._sockets:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

    @contextlib.contextmanager
    def limit(self, seconds: float) -> Iterator[None]:
        self._sockets, self._over = [], threading.Event()
        timer = threading.Timer(seconds, self._cut)
        timer.daemon = True
        timer.start()
        try:
            yield
        finally:
            timer.cancel()


class _Plug:
    def __init__(self, access: _Access) -> None:
        self.access = access
        self.cutoff = _Cutoff()
        self.opener = _opener(self.cutoff)

    def read(self) -> _Power | None:
        with self.cutoff.limit(PLUG_READ_S):
            return self._read()

    def _read(self) -> _Power | None:
        access = self.access
        url = f"http://{access.host}/rpc/Switch.GetStatus?id=0"
        clock = _Clock()
        previous = access.challenge
        access.challenge = None
        if access.binding and access.binding.password:
            access.current()
        deadline = clock.monotonic() + PLUG_READ_S
        try:
            try:
                reply = self.opener.open(url, timeout=PLUG_READ_S)
            except urllib.error.HTTPError as exc:
                with exc:
                    if exc.code != 401:
                        return None
                    header = exc.headers.get("WWW-Authenticate", "")
                if clock.monotonic() >= deadline:
                    return None
                current = access.current()
                if current is None or current.password is None:
                    raise WakeError("plug-auth-failed") from None
                challenge = _Digest(header, previous)
                req = challenge.request(url, current.password)
                remaining = deadline - clock.monotonic()
                if remaining <= 0:
                    return None
                reply = self.opener.open(req, timeout=remaining)
                access.challenge = challenge
            with reply as response:
                body = _bounded(response, clock, deadline)
            if body is None:
                return None
            data = json.loads(body)
            watts = data["apower"]
            if (type(data["output"]) is not bool or type(watts) not in (int, float)
                    or not math.isfinite(watts) or watts < 0):
                return None
            return _Power(data["output"], float(watts),
                          "timer_started_at" in data or "timer_duration" in data)
        except urllib.error.HTTPError as exc:
            with exc:
                if exc.code == 401 and not access.attempted and clock.monotonic() < deadline:
                    raise WakeError("plug-auth-failed") from None
            return None
        except WakeError as exc:
            if access.attempted and exc.reason == "plug-auth-failed":
                return None
            raise
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            return None

    def signal(self) -> None:
        access = self.access
        url = f"http://{access.host}/rpc/Switch.Set?id=0&on=false&toggle_after={OFF_SECONDS}"
        request: str | urllib.request.Request = url
        if access.binding and access.binding.password and access.challenge:
            request = access.challenge.request(url, access.binding.password)
        access.attempted = True
        try:
            with self.opener.open(request, timeout=5):
                pass
        except urllib.error.HTTPError as exc:
            with exc:
                if exc.code == 401:
                    raise WakeError("plug-auth-failed") from None
                raise


class _PlugLike(Protocol):
    def read(self) -> _Power | None: ...
    def signal(self) -> None: ...


class _Physical(Protocol):
    def physical(self) -> tuple[bool, bool]: ...


class _Epoch:
    def __init__(self, clock: _Time) -> None:
        self.clock = clock
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "pbawrapper"
        self.path = base / "ai-server-wake.epoch"
        self.lock_path = base / "ai-server-wake.lock"

    def recent(self) -> bool:
        try:
            value = float(self.path.read_text())
        except FileNotFoundError:
            return False
        except (OSError, ValueError):
            return True
        age = self.clock.wall() - value
        return not math.isfinite(value) or value < 0 or age < B

    @contextlib.contextmanager
    def lock(self) -> Iterator[bool]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a") as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            try:
                yield True
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)

    def record(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".wake-epoch-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as stream:
                stream.write(str(self.clock.wall()))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)


class _Coordinator:
    def __init__(self, plug: _PlugLike, observer: _Physical, clock: _Time, epoch: _Epoch,
                 permitted: Callable[[], None]) -> None:
        self.plug, self.observer, self.clock, self.epoch = plug, observer, clock, epoch
        self.permitted = permitted
        self.started = clock.monotonic()
        self.done = threading.Event()
        self.mutex = threading.Lock()
        self.rows: list[int] = []
        self.error: WakeError | None = None
        self.outcome: Literal["sent", "pending", "uncertain", "rejected"] | None = None
        self.sent_at: float | None = None
        self.settled: float | None = None
        self.state: tuple[int, float] | None = None
        self.last_power = -math.inf
        self.risen = False
        self.power_completed = self.started
        self.ambiguous_kind: str | None = None

    def _row(self, row: int) -> float:
        now = self.clock.monotonic()
        self._record_row(row)
        if self.state is None or self.state[0] != row:
            self.state = (row, now)
        return now - self.state[1]

    def _record_row(self, row: int) -> None:
        with self.mutex:
            if not self.rows or self.rows[-1] != row:
                self.rows.append(row)

    def _read_low(self) -> bool:
        # Record plug completion before the separate physical observation.
        power = self.plug.read()
        self.power_completed = self.clock.monotonic()
        if power is None or not power.low():
            self.settled = None
            return False
        return True

    def _guard(self) -> None:
        if self.sent_at is not None:
            return
        with self.epoch.lock() as acquired:
            if not acquired or self.epoch.recent():
                return
            start = self.clock.monotonic()
            if not self._read_low():
                return
            p1_completed = self.power_completed
            if any(self.observer.physical()):
                self.settled = None
                return
            remainder = max(0, GUARD_MIN_SPACING - (self.clock.monotonic() - p1_completed))
            if remainder:
                self.clock.sleep(remainder)
            if not self._read_low():
                return
            final = self.power_completed
            if final - start > GUARD_MAX_SPAN:
                return
            if any(self.observer.physical()):
                self.settled = None
                return
            self.permitted()
            if final >= self.started + COORDINATOR_DEADLINE:
                return
            # Record before attempting the RPC; a crash or uncertain RPC counts.
            self.epoch.record()
            self.permitted()  # Recheck kill switch and all four test signs at send.
            now = self.clock.monotonic()
            if now - final > SEND_WITHIN or now >= self.started + COORDINATOR_DEADLINE:
                return
            with self.mutex:
                now = self.clock.monotonic()
                if now - final > SEND_WITHIN or now >= self.started + COORDINATOR_DEADLINE:
                    return
                self.sent_at = now
                self.outcome = "pending"
            try:
                self.plug.signal()
            except WakeError:
                with self.mutex:
                    self.outcome = "rejected"
                raise
            except Exception:
                with self.mutex:
                    self.outcome = "uncertain"
            else:
                with self.mutex:
                    self.outcome = "sent"
            _LOG.info("wake signal sent")

    def step(self) -> bool:
        now = self.clock.monotonic()
        if now - self.started >= COORDINATOR_DEADLINE:
            raise WakeTimeout("timeout", elapsed=now - self.started,
                              detail=f"coordinator deadline; epoch {self.epoch.path}")
        if self.sent_at is None:
            self.permitted()
        listening, ssh = self.observer.physical()
        if listening:
            return True
        if self.sent_at is not None:
            if now - self.last_power >= P_POLL:
                self.last_power = now
                power = self.plug.read()
                if power is not None:
                    self._record_row(6 if not power.output else 5 if power.watts > P_ON
                                     else 9 if power.watts > P_OFF else 7)
                    self.risen |= power.watts > P_OFF
                    observed = self.clock.monotonic()
                    if observed - self.sent_at >= NO_BOOT_WINDOW and not self.risen and power.watts <= P_OFF:
                        raise WakeError("no-boot", elapsed=now - self.started)
            if ssh:
                self._row(3)
            return False
        if ssh:
            self.settled = None
            self._row(3)
            return False
        if self.state is not None and self.state[0] == 5 and now - self.last_power < P_POLL:
            return False
        power = self.plug.read()
        self.last_power = self.clock.monotonic()
        if power is None or power.low() or not power.output or power.watts > P_ON:
            self.ambiguous_kind = None
        if power is None:
            self.settled = None
            if self._row(4) >= 30:
                raise WakeError("plug-unreachable", elapsed=now - self.started)
            return False
        if not power.low():
            self.settled = None
        if not power.output:
            row = 6 if power.timer else 8
            if self._row(row) >= 30 and row == 8:
                raise WakeRefused("plug-off")
        elif power.watts > P_ON:
            self._row(5)
        elif power.low():
            self._row(7)
            if self.settled is None:
                self.settled = self.clock.monotonic()
            if self.clock.monotonic() - self.settled >= SETTLING_DWELL:
                self._guard()
        else:
            # Timer with output true is undefined: withhold and refuse as ambiguous.
            kind = "floor" if power.watts < P_FLOOR else "band" if not power.timer else "timer"
            if self.ambiguous_kind != kind:
                self.state = None
                self.ambiguous_kind = kind
            if self._row(9) >= 30:
                raise WakeRefused("ambiguous-power")
        return False

    def run(self) -> None:
        try:
            while not self.step():
                self.clock.sleep(T_POLL)
        except WakeError as exc:
            self.error = exc
            _LOG.info("wake refused: %s", exc.reason)
        except ConfigurationError:
            self.error = WakeError("not-configured")
        except Exception as exc:
            # Unexpected observation/lock/storage failures are never permission.
            self.error = WakeError("plug-unreachable", elapsed=self.clock.monotonic() - self.started,
                                   detail=type(exc).__name__)
        finally:
            self.done.set()


_runtime_lock = threading.Lock()
_flight: _Coordinator | None = None
_last_signal: float | None = None


def _permission(access: _Access) -> None:
    if _disabled():
        raise WakeError("disabled")
    current = access.current()
    if current is None or not current.enabled:
        raise WakeError("not-configured")
    reason = test_run_reason()
    if reason is not None:
        raise WakeError("disabled", detail=reason)


def _join(*, start: bool = True) -> tuple[_Coordinator | None, int]:
    global _flight, _last_signal
    clock = _Clock()
    with _runtime_lock:
        if _flight is not None:
            if _flight.sent_at is not None:
                _last_signal = _flight.sent_at
            if not _flight.done.is_set():
                with _flight.mutex:
                    return _flight, max(0, len(_flight.rows) - 1)
        if ((_last_signal is not None and clock.monotonic() - _last_signal < B)
                or _Epoch(clock).recent() or not start):
            return None, 0
        binding = _configuration()
        if binding is None:
            raise WakeError("disabled" if _disabled() else "not-configured")
        access = _Access(binding)
        _permission(access)
        flight = _Coordinator(_Plug(access), _Observer(), clock, _Epoch(clock), lambda: _permission(access))
        _flight = flight
        threading.Thread(target=flight.run, name="modelrouter-wake", daemon=True).start()
        return flight, 0


def _gate_active() -> bool:
    """Lock-free disk epoch read; no machine lock or coordinator creation."""
    with _runtime_lock:
        flight = _flight
        last = flight.sent_at if flight is not None and flight.sent_at is not None else _last_signal
        active = flight is not None and not flight.done.is_set()
    return active or (last is not None and _Clock().monotonic() - last < B) or _Epoch(_Clock()).recent()


class _HTTPObservation:
    def __init__(self, context: ssl.SSLContext | None, timeout: float = 3.0) -> None:
        self.opener = _opener(context=context)
        self.timeout = timeout

    def __call__(self, service: str, path: str, bearer: str | None) -> int | None:
        url = _service(service)[0] + path
        headers = {"Authorization": f"Bearer {bearer}"} if bearer and urlsplit(url).scheme == "https" else {}
        try:
            request = urllib.request.Request(url, headers=headers)  # noqa: S310 (a fixed service address)
            with self.opener.open(request, timeout=self.timeout) as response:
                return int(response.status)
        except urllib.error.HTTPError as exc:
            try:
                return exc.code
            finally:
                exc.close()
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, ssl.SSLError):
                raise WakeError("tls", port=_service(service)[1]) from None
            return None
        except ssl.SSLError:
            raise WakeError("tls", port=_service(service)[1]) from None
        except (OSError, http.client.HTTPException, ValueError):
            return None


Observe = Callable[[str, str, str | None], int | None]


class _Waiter:
    """Receiving seam: observe uses the caller's inner transport/TLS/bearer.

    Automatic callers handle AuthenticationError by making their one send;
    authentication failure is never a successful WakeReport.
    """
    def __init__(self, service: str, timeout: float, observe: Observe, *, key: str | None = None,
                 clock: _Time | None = None, ssh: Callable[[], bool] | None = None,
                 join: Callable[[], tuple[_Coordinator | None, int]] = _join,
                 progress: Callable[[str], None] | None = None) -> None:
        self.port = _service(service)[1]
        _validate_timeout(timeout, "timeout")
        self.service, self.timeout, self.observe, self.key = service, timeout, observe, key
        self.clock = clock or _Clock()
        self.ssh = ssh or _Observer().ssh
        self.join = join
        self.progress = progress
        self.started = self.clock.monotonic()
        self.next_progress = self.started + PROGRESS
        self.grace: float | None = None
        self.flight: _Coordinator | None = None
        self.offset = 0
        self.joined = False
        self.signalled = False
        self.pending_at_ready = False
        self.coordinator_rows: list[int] = []
        self.rows: list[int] = []
        self.closed = False
        # Route callers can abandon an in-flight poll. Only the CLI stops
        # between observations within that poll.
        self.check_between_observations = False
        _LOG.debug("wake checking port=%s", self.port)

    def _row(self, row: int) -> None:
        if not self.rows or self.rows[-1] != row:
            self.rows.append(row)

    def _other_healthy(self, service: str) -> bool:
        if self.check_between_observations:
            self._check_deadline()
        try:
            return self.observe(service, "/health", None) == 200
        except WakeError as exc:
            if exc.reason != "tls":
                raise
            return False

    def _check_deadline(self) -> float:
        elapsed = self.clock.monotonic() - self.started
        if elapsed >= self.timeout:
            raise WakeTimeout("timeout", port=self.port, elapsed=elapsed,
                              detail=f"waiter deadline; epoch {_Epoch(self.clock).path}")
        return elapsed

    def poll(self) -> WakeReport | None:
        elapsed = self._check_deadline()
        if self.flight is not None and self.flight.done.is_set() and self.flight.error is not None:
            error = self.flight.error
            raise type(error)(error.reason, port=self.port, elapsed=elapsed, detail=str(error))
        health = self.observe(self.service, "/health", None)
        if self.check_between_observations:
            self._check_deadline()
        if health == 200:
            self.grace = None
            self._row(1)
            readiness: Literal["health", "models"] = "health"
            ready = self.key is None
            if self.key is not None:
                models = self.observe(self.service, "/v1/models", self.key)
                if self.check_between_observations:
                    self._check_deadline()
                if models in (401, 403):
                    raise AuthenticationError(f"ai-server authentication failed on port {self.port}")
                ready = models == 200
                readiness = "models"
            if ready:
                if not self.check_between_observations and self.clock.monotonic() - self.started >= self.timeout:
                    raise WakeTimeout("timeout", port=self.port,
                                      elapsed=self.clock.monotonic() - self.started,
                                      detail="waiter deadline")
                rows = tuple(self.coordinator_rows)
                sent = self.signalled
                if self.flight is not None:
                    with self.flight.mutex:
                        rows += tuple(self.flight.rows[self.offset:])
                        sent |= self.flight.sent_at is not None and self.flight.outcome != "rejected"
                        self.pending_at_ready = self.flight.sent_at is not None and self.flight.outcome == "pending"
                _LOG.info("wake up port=%s", self.port)
                return WakeReport(sent, self.clock.monotonic() - self.started, rows + tuple(self.rows), readiness)
        else:
            if self.ssh() and any(self._other_healthy(other)
                                  for other in _LOCALAI if other != self.service):
                self._row(10)
                now = self.clock.monotonic()
                if self.grace is None:
                    self.grace = now
                if now - self.grace >= G:
                    raise WakeError("service-down", port=self.port, elapsed=elapsed)
            else:
                self.grace = None
            if not self.closed and (self.flight is None or
                                    (self.flight.done.is_set() and self.flight.error is None)):
                if self.check_between_observations:
                    self._check_deadline()
                flight, offset = self.join()
                self.joined = True
                if flight is not self.flight:
                    if self.flight is not None:
                        with self.flight.mutex:
                            self.coordinator_rows.extend(self.flight.rows[self.offset:])
                            self.signalled |= self.flight.sent_at is not None and self.flight.outcome != "rejected"
                    self.flight, self.offset = flight, offset
        if self.clock.monotonic() >= self.next_progress:
            message = f"wake waiting port={self.port}; elapsed={elapsed:.1f}s"
            _LOG.info(message)
            if self.progress is not None:
                self.progress(message)
            self.next_progress = self.clock.monotonic() + PROGRESS
        return None

    def wait(self) -> WakeReport:
        event = threading.Event()
        while True:
            result = self.poll()
            if result is not None:
                return result
            for _ in range(int(WAITER_POLL)):
                event.wait(1)

    async def await_ready(self) -> WakeReport:
        try:
            while True:
                result = await asyncio.to_thread(self.poll)
                if result is not None:
                    return result
                for _ in range(int(WAITER_POLL)):
                    await asyncio.sleep(1)
        finally:
            self.closed = True


def _read_key(key_file: str | os.PathLike[str] | None) -> str | None:
    if key_file is None:
        return None
    try:
        value = Path(key_file).read_text().removesuffix("\n").removesuffix("\r")
    except (OSError, UnicodeError):
        raise ConfigurationError("wake key file is unreadable") from None
    key = validate_api_key(value)
    if key is None:
        raise ConfigurationError("wake key file is empty")
    return key


def _explicit(service: str, timeout: float, progress: Callable[[str], None] | None,
              key_file: str | os.PathLike[str] | None,
              ca_file: str | os.PathLike[str] | None, trust: TrustResolver | None = None) -> _Waiter:
    started = _Clock().monotonic()
    _service(service)
    if trust is None:
        waiter = _Waiter(service, timeout, _HTTPObservation(_context(ca_file)),
                         key=_read_key(key_file), progress=progress)
    else:
        if key_file is not None or ca_file is not None:
            raise ConfigurationError("trust cannot be combined with key_file or ca_file")
        target = trust.for_service(service)
        observers: dict[str, Observe] = {service: _HTTPObservation(_context(target.ca_file))}

        def observe(name: str, path: str, bearer: str | None) -> int | None:
            if name != service and (bearer is not None or path != "/health"):
                raise ConfigurationError("peer observation requires unauthenticated health")
            if name not in observers:
                try:
                    observers[name] = _HTTPObservation(_context(trust.ca_file(name)))
                except ConfigurationError:
                    raise WakeError("tls", port=_service(name)[1]) from None
            return observers[name](name, path, bearer)

        waiter = _Waiter(service, timeout, observe, key=trust.read_key(service), progress=progress)
    waiter.started = started
    waiter.next_progress = started + PROGRESS
    return waiter


def ensure_up(service: str = "gemma", *, timeout: float = DEFAULT_TIMEOUT,
              progress: Callable[[str], None] | None = None,
              key_file: str | os.PathLike[str] | None = None,
              ca_file: str | os.PathLike[str] | None = None,
              trust: TrustResolver | None = None) -> WakeReport:
    return _explicit(service, timeout, progress, key_file, ca_file, trust).wait()


async def aensure_up(service: str = "gemma", *, timeout: float = DEFAULT_TIMEOUT,
                     progress: Callable[[str], None] | None = None,
                     key_file: str | os.PathLike[str] | None = None,
                     ca_file: str | os.PathLike[str] | None = None,
                     trust: TrustResolver | None = None) -> WakeReport:
    waiter = await asyncio.to_thread(_explicit, service, timeout, progress, key_file, ca_file, trust)
    return await waiter.await_ready()


def status(service: str = "gemma", *, timeout: float = 3.0,
           ca_file: str | os.PathLike[str] | None = None) -> WakeStatus:
    _service(service)
    _validate_timeout(timeout, "timeout")
    observe = _HTTPObservation(_context(ca_file), timeout)
    return _observe_status(service, observe, timeout)


def _observe_status(service: str, observe: Observe, timeout: float) -> WakeStatus:
    binding = _configuration()
    plug_error = None
    try:
        power = _Plug(_Access(binding)).read() if binding is not None else None
    except WakeError as exc:
        if exc.reason != "plug-auth-failed":
            raise
        power = None
        plug_error = exc.reason
    return WakeStatus(observe(service, "/health", None), _tcp(8999, timeout),
                      power.output if power else None, power.watts if power else None,
                      power.timer if power else None, binding is not None, plug_error)


class _CLIInvocation:
    """Keep CLI flight history separate from the library's per-waiter policy."""

    def __init__(self) -> None:
        self.flights: list[_Coordinator] = []
        self.error: WakeError | None = None
        self.outcome: str | None = None

    def refresh(self) -> None:
        for flight in self.flights:
            with flight.mutex:
                if flight.outcome is not None:
                    self.outcome = flight.outcome
                if self.error is None and flight.done.is_set() and flight.error is not None:
                    self.error = flight.error

    def join(self) -> tuple[_Coordinator | None, int]:
        self.refresh()
        try:
            joined = _join(start=False) if self.outcome is not None or self.error is not None else _join()
        except WakeError as error:
            self.error = error
            raise
        flight, _ = joined
        if flight is not None and flight not in self.flights:
            self.flights.append(flight)
        self.refresh()
        return joined


def _cli_failure(error: Exception) -> str:
    # Never echo exception details, filenames, credentials or configuration values.
    if isinstance(error, AuthenticationError):
        return "authentication-failed"
    if isinstance(error, ConfigurationError):
        return "configuration-error"
    if isinstance(error, WakeTimeout):
        return "timeout"
    if isinstance(error, WakeError) and error.reason in {
        "tls", "plug-auth-failed", "plug-unreachable", "no-boot", "disabled", "not-configured",
        "service-down", "plug-off", "ambiguous-power", "test-run",
    }:
        return error.reason
    return "wake-error"


def _cli_observe(service: str, *, status_mode: bool, trust: TrustResolver, result: dict[str, Any]) -> None:
    ca_file = trust.ca_file(service)
    observe = _HTTPObservation(_context(ca_file), 3.0)
    key = trust.read_key(service)
    if status_mode:
        observed = _observe_status(service, observe, 3.0)
        for name in ("health", "ssh", "plug_output", "plug_power_w", "timer_active", "configured", "plug_error"):
            result[name] = getattr(observed, name)
    else:
        result["configured"] = configured()
        result["health"] = observe(service, "/health", None)
    if result["health"] != 200:
        result.update(failure="health-down", exit=1)
        return
    if key is None:
        result["readiness"] = "health"
        return
    models = observe(service, "/v1/models", key)
    result["authentication_checked"] = models in (200, 401, 403)
    if models == 200:
        result["readiness"] = "models"
    elif models in (401, 403):
        result.update(failure="authentication-failed", exit=2)
    else:
        result.update(failure="models-down", exit=1)


def _cli_trust(services: list[str], args: Any) -> TrustResolver:
    from modelrouter.profiles import load_declarations
    from modelrouter.routing.approvals import read_run_approvals
    from modelrouter.routing.data_classes import read_ordinary
    from modelrouter.routing.gate import decide, wake_decision
    from modelrouter.routing.trust import build_resolver

    if args.service == "all" and (args.key_file is not None or args.ca_file is not None):
        raise ConfigurationError("wake-override-uncovered")
    approvals, ordinary = read_run_approvals(), read_ordinary()
    for service in services:
        if args.check or args.status:
            decision = decide(destination=f"http/localai/{service}", base_url=_service(service)[0],
                              classes=args.data_class, approvals=approvals, ordinary=ordinary)
        else:
            decision = wake_decision(service, classes=args.data_class, approvals=approvals, ordinary=ordinary)
        if not decision.allowed:
            raise ConfigurationError(decision.reason)
    try:
        declarations = load_declarations()
    except ConfigurationError:
        raise ConfigurationError("declarations-unreadable") from None
    trust = build_resolver(declarations, authenticate=True)
    if args.key_file is not None:
        trust = trust.with_key_file(args.service, args.key_file)
    if args.ca_file is not None:
        trust = trust.with_ca_file(args.service, args.ca_file)
    for service in services:
        trust.checked_target(service)
    return trust


def main(argv: Sequence[str] | None = None, *, prog: str = "python -m modelrouter.wake") -> int:
    """Run the wake CLI; read-only modes never enter the coordinator."""
    import argparse

    class Parser(argparse.ArgumentParser):
        def error(self, message: str) -> Never:
            # argparse's default errors echo arbitrary user-supplied values.
            self.print_usage(sys.stderr)
            self.exit(2, "wake: invalid arguments\n")

    parser = Parser(prog=prog, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--status", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--service", choices=[*_LOCALAI, "all"], default="gemma")
    parser.add_argument("--data-class", action="append", default=[], help="required, repeat for every class")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--key-file")
    parser.add_argument("--ca-file")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    if args.json and not args.status:
        parser.error("json requires status")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("timeout must be finite and positive")
    services = list(_LOCALAI) if args.service == "all" else [args.service]
    results: list[dict[str, Any]] = []
    deadline = _Clock().monotonic() + args.timeout
    invocation = _CLIInvocation()
    try:
        try:
            trust = _cli_trust(services, args)
        except ConfigurationError as error:
            # Preflight exposes only fixed gate and resolver reasons.
            if args.json:
                print(json.dumps(dict(services=[], failure="configuration-error", reason=str(error), exit=2)))
            else:
                print(f"{args.service}: configuration-error: {error}")
            return 2
        for service in services:
            port = _service(service)[1]
            result: dict[str, Any] = dict(
                service=service, port=port, health=None, ssh=None, plug_output=None,
                plug_power_w=None, timer_active=None, plug_error=None, configured=None, readiness=None,
                authentication_checked=False, failure=None, exit=0,
            )
            pending_at_ready = False
            try:
                if args.check or args.status:
                    _cli_observe(service, status_mode=args.status, trust=trust, result=result)
                else:
                    invocation.refresh()
                    if invocation.error is not None:
                        raise invocation.error
                    remaining = deadline - _Clock().monotonic() if args.service == "all" else args.timeout
                    if remaining <= 0:
                        raise WakeTimeout("timeout", port=port)
                    waiter = _explicit(
                        service, timeout=remaining, key_file=None, ca_file=None, trust=trust,
                        progress=None if args.quiet else lambda message: print(message, file=sys.stderr),
                    )
                    waiter.join = invocation.join
                    waiter.check_between_observations = True
                    report = waiter.wait()
                    pending_at_ready = waiter.pending_at_ready
                    result["readiness"] = report.readiness
            except (WakeError, ConfigurationError, AuthenticationError) as error:
                result.update(failure=_cli_failure(error), exit=1 if isinstance(error, WakeTimeout) else 2)
            results.append(result)
            invocation.refresh()
            if not args.json:
                outcome = result["failure"] or f"up; readiness={result['readiness']}"
                if result["exit"] == 0 and result["readiness"] != "models":
                    outcome += "; authentication not checked"
                if result["plug_error"]:
                    outcome += "; plug auth failed"
                if pending_at_ready or invocation.outcome == "pending":
                    outcome += "; signal sent (outcome pending)"
                elif invocation.outcome == "rejected":
                    outcome += "; signal rejected (plug-auth-failed)"
                elif invocation.outcome is not None:
                    outcome += "; signal sent"
                print(f"{service} port={port}: {outcome}")
    except KeyboardInterrupt:
        print("wake interrupted", file=sys.stderr)
        return 130
    code = max(result["exit"] for result in results)
    if args.json:
        print(json.dumps({"services": results, "exit": code}))
    return int(code)


if __name__ == "__main__":
    from modelrouter.wake import main

    raise SystemExit(main())
