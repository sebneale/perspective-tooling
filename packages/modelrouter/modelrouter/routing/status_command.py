"""Standalone readiness checks. Authorize the entire selection before probing."""
import argparse
import json
import math
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from functools import partial
from time import monotonic
from typing import Any, Never

from modelrouter import profiles
from modelrouter.endpoint import _LOCALAI
from modelrouter.exceptions import ConfigurationError
from modelrouter.utils._transport import build_ssl_context

from . import approvals, data_classes, keys
from ._ids import secret_shaped
from .connector import EndpointConnector, load_client
from .gate import decide
from .inference_admission import missing_api_key
from .trust import build_resolver


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        self.print_usage(sys.stderr)
        self.exit(2, "status: invalid arguments\n")


class _Expired(BaseException):
    """Escape SDK and transport exception handlers without starting another request."""


def _limited[T](operation: Callable[[], T], timeout: float) -> T:
    # Socket timeouts alone bound neither an import nor a multi-request health/models check.
    def expired(*_: object) -> Never:
        raise _Expired

    timer = (threading.current_thread() is threading.main_thread() and hasattr(signal, "setitimer")
             and not signal.getitimer(signal.ITIMER_REAL)[0])
    if timer:
        previous = signal.signal(signal.SIGALRM, expired)
    try:
        if timer:
            signal.setitimer(signal.ITIMER_REAL, min(timeout, threading.TIMEOUT_MAX))
        return operation()
    finally:
        if timer:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)


def _check(destinations: Sequence[str], classes: Sequence[str], timeout: float,
           rows: list[dict[str, Any]]) -> int:
    deadline = monotonic() + timeout
    registry = profiles.load_declarations()
    build_resolver(registry)  # Reject conflicting origin CAs even across aliases.
    file, ordinary = approvals.read_run_approvals(), data_classes.read_ordinary()
    connection = EndpointConnector()
    checks = []
    for dest in dict.fromkeys(destinations):
        name = dest.removeprefix("http/")
        profile = registry.get(name)
        row: dict[str, Any] = dict(endpoint=name.split("/")[-1], destination=dest, profile=name,
                                   origin=None, model=None, approved=False, basis=None, healthy=False, error=None)
        rows.append(row)
        if profile is None:
            row["error"] = "unknown-profile"
            continue
        endpoint = profile.endpoint
        decision = decide(destination=dest, base_url=endpoint.base_url, classes=classes,
                          approvals=file, ordinary=ordinary)
        row.update(origin=decision.origin, model=profile.served_name, approved=decision.allowed,
                   basis=decision.basis, error=decision.reason)
        if not decision.allowed:
            continue
        if endpoint.backend not in ("vllm", "openai", "anthropic"):
            row["error"] = "backend-unsupported"
        elif missing_api_key(profile, injected=False):
            row["error"] = "configuration-error"
        else:
            row["error"] = keys.check(profile, endpoint.base_url, injected=False)
        checks.append((row, profile, connection.target(profile)))
    if any(row["error"] for row in rows):
        return 2
    for row, _profile, target in checks:
        try:
            build_ssl_context(target.ca_file)
        except ConfigurationError:
            row["error"] = "configuration-error"
            return 2
    code = 0
    for row, profile, target in checks:
        try:
            if monotonic() >= deadline:
                raise TimeoutError
            key = connection.read_key(profile, target)
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            _limited(partial(load_client, profile), remaining)
            started = monotonic()
            budget = min(deadline - started, profile.endpoint.readiness_timeout_seconds)
            if budget <= 0:
                raise TimeoutError
            report = _limited(partial(connection.probe, profile, target, key=key, timeout=budget), budget)
            if monotonic() - started >= budget:
                raise TimeoutError
            row.update(healthy=report.healthy, error=report.error)
        except (TimeoutError, _Expired):
            row["error"] = "timeout"
        except ConfigurationError:
            row["error"] = "configuration-error"
            code = 2
        if not row["healthy"] and code == 0:
            code = 3
    return code


def command(argv: Sequence[str]) -> int:
    parser = _Parser(prog="modelrouter status", allow_abbrev=False)
    parser.add_argument("--data-class", action="append", required=True)
    parser.add_argument("--destination", action="append", metavar="http/NS/NAME")
    parser.add_argument("--timeout", type=float, default=10)
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
        destinations = args.destination or [f"http/localai/{service}" for service in _LOCALAI]
        if not math.isfinite(args.timeout) or args.timeout <= 0 or any(
            not dest.startswith("http/") or not approvals._RUN_DESTINATION.fullmatch(dest) or secret_shaped(dest)
            for dest in destinations
        ):
            parser.error("invalid arguments")
    except SystemExit as exc:
        return int(exc.code or 0)
    rows: list[dict[str, Any]] = []
    try:
        code = _check(destinations, args.data_class, args.timeout, rows)
    except ConfigurationError:
        print("status: configuration-error", file=sys.stderr)
        code = 2
    except KeyboardInterrupt:
        return 130
    if args.json:
        print(json.dumps(rows))
    else:
        for row in rows:
            outcome = row["error"] or ("ready" if row["healthy"] else "not checked")
            print(f"{row['destination']} {row['model']}: {outcome}")
    return code
