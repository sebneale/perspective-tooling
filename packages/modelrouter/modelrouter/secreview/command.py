"""Run one review and publish both local records."""

import io
import json
import os
import re
import secrets
import signal
import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import cast

from .._args import _utf8_args
from .._reserved_env import RESERVED_AGENT_AUTH_ENV
from ..exceptions import ConfigurationError
from ..routing._ids import secret_shaped
from ..routing.data_classes import valid_class
from ..routing.gate import canonical_classes
from ..routing.state import StateDir, resolve_state_dir
from ..routing.tier_paths import _outside_git, receipt_parent
from ..routing.tier_receipt import _canonical, preflight_receipt, publish_bytes
from .eligibility import ReviewRefused
from .gate import SendGate, SendRefused, parse_limits
from .gitread import RepositoryRefused, open_repository
from .hiding import Hider, find_forms
from .loop import build_outcome, run_review
from .material import build_material
from .model import Outcome, ReviewConfig, Transmission
from .receipt import build_receipt
from .report import REASONS, render_report, show_path

DEFAULT_MODEL = "claude-fable-5-2"
DEFAULT_MAX_COST = Decimal("10")
DEFAULT_MAX_CALLS = 60

_SINGLE = {"--repo", "--base", "--head", "--model", "--takeover-model", "--max-cost", "--max-calls", "--out-dir"}
_REPEATABLE = {"--data-class", "--deny"}
_INPUT = {"argument", "data-class", "output-place", "repository-path", "commit", "empty-change"}


class _Invalid(Exception):
    def __init__(self, option: str = "", code: str = "argument"):
        self.option = option
        self.code = code


def _parse(args: Sequence[str], run_id: str) -> tuple[ReviewConfig, str | None]:
    values: dict[str, str] = {}
    classes: list[str] = []
    denied: list[str] = []
    maximum, count = DEFAULT_MAX_COST, DEFAULT_MAX_CALLS
    tokens = iter(args)
    for token in tokens:
        name, equals, value = token.partition("=")
        if name not in _SINGLE | _REPEATABLE:
            raise _Invalid()
        if not equals:
            value = next(tokens, "")
        if name in values or not value or value.startswith("--") or "\0" in value or not _utf8_args([value]):
            raise _Invalid(name)
        if find_forms(value, suffix="", api_key=None):
            raise _Invalid(name, "output-place" if name == "--out-dir" else "argument")
        if name == "--deny":
            path = value.removesuffix("/")
            if any(part in ("", ".", "..") for part in path.split("/")):
                raise _Invalid(name)
            denied.append(path)
            continue
        if name == "--data-class":
            if not valid_class(value):
                raise _Invalid(name, "data-class")
            classes.append(value)
            continue
        try:
            if name == "--max-cost":
                maximum, _ = parse_limits(value, None)
            elif name == "--max-calls":
                _, count = parse_limits(None, value)
        except SendRefused:
            raise _Invalid(name) from None
        if name in ("--model", "--takeover-model"):
            if secret_shaped(value) or not re.fullmatch(r"claude-[a-z0-9][a-z0-9_.-]{0,56}", value):
                raise _Invalid(name)
        values[name] = value
    if "--base" not in values:
        raise _Invalid("--base")
    if not classes:
        raise _Invalid("--data-class", "data-class")
    names = canonical_classes((*classes, "unscreened"))
    model = values.get("--model", DEFAULT_MODEL)
    takeover = values.get("--takeover-model")
    if model == takeover:
        raise _Invalid("--takeover-model")
    config = ReviewConfig(run_id, Path(values.get("--repo", ".")), values["--base"], values.get("--head", "HEAD"),
                          "--head" not in values, names, tuple(denied), model, takeover,
                          maximum, count, "--max-cost" not in values, "--max-calls" not in values)
    return config, values.get("--out-dir")


def _unsafe(path: Path, key: str | None) -> bool:
    text = str(path)
    return (not _utf8_args([text]) or bool(re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", text))
            or bool(find_forms(text, suffix="", api_key=key)))


@dataclass(frozen=True)
class _Place:
    folder: Path
    state: StateDir | None
    date: str

    def paths(self, run_id: str) -> tuple[Path, Path]:
        return self.folder / f"{run_id}.report.md", self.folder / f"{run_id}.receipt.json"

    def write(self, path: Path, data: bytes, reserved: frozenset[Path]) -> str | None:
        try:
            if self.state:
                self.state.create(path.name, data, "security-reviews", self.date)
            else:
                with receipt_parent(path, (self.folder,)) as fd:
                    if os.fstat(fd).st_mode & 0o020:
                        return None
                    publish_bytes(path, data, ".review-", reserved, None, fd)
            return str(path)
        except (OSError, ConfigurationError):
            return None


def _place(custom: str | None, date: str, key: str | None = None) -> _Place | None:
    try:
        if custom is None:
            state = replace(resolve_state_dir(), _private=True)
            folder = state.path / "security-reviews" / date
            if _unsafe(folder, key):
                return None
            state.ensure("security-reviews", date)
            return _Place(folder, state, date)
        path = Path(custom)
        if not path.is_absolute() or _unsafe(path, key):
            return None
        folder = path.resolve(strict=True)
        _outside_git(folder)
        info = folder.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o022 or _unsafe(folder, key):
            return None
        return _Place(folder, None, date)
    except (ConfigurationError, OSError):
        return None


def _publish(outcome: Outcome | None, hider: Hider, compared: bool, run_id: str, date: str, place: _Place | None,
             option: str, explanation: str, missing_extra: bool, calls: Sequence[Transmission]) -> int:
    first = second = None
    report = None
    reasons: tuple[str, ...]
    if outcome is None:
        result, reasons = "not-reviewed", ("internal",)
    else:
        result, reasons = outcome.result, outcome.reasons
        try:
            report = render_report(outcome, hider, compared=compared)
        except Exception:
            report = None
        if place:
            markdown, record = place.paths(run_id)
            reserved = frozenset((markdown, record))
            if report is not None:
                first = place.write(markdown, report.encode(), reserved)
            try:
                receipt = build_receipt(outcome, hider, run_id=run_id, compared=compared)
                data = _canonical(receipt)
            except Exception:
                pass
            else:
                second = place.write(record, data, reserved)
    complete = bool(first and second)
    # With stderr closed at startup, print(file=None) would write to stdout.
    stderr = sys.stderr or io.StringIO()
    if missing_extra:
        print("Security review requires the modelrouter[anthropic] extra.", file=stderr)
    else:
        for reason in reasons:
            print(f"{option} {REASONS[reason]}".lstrip(), file=stderr)
        if explanation not in ("", *reasons):
            print(explanation, file=stderr)
    total = Decimal(0)
    for call in calls:
        amount = "unknown"
        if call.cost_usd is not None:
            total += call.cost_usd
            amount = format(total, "f")
        print(f"Call {call.seq} {hider.hide(call.model).text} USD {amount}", file=stderr)
    if not complete and report is not None:
        print(report, file=stderr)
    if compared:
        for path in (first, second):
            if path:
                print(show_path(path, hider), file=stderr)
    elif first or second:
        first = second = None
        print(f"The records are in the folder security-reviews/{date} of the modelrouter state folder "
              "or in the folder given with --out-dir, under the run ID.", file=stderr)
    if not complete or "internal" in reasons:
        code = 1
    elif not reasons:
        code = 0
    elif reasons[0] in _INPUT:
        code = 2
    elif reasons[0] == "interrupted":
        code = 130
    else:
        code = 3
    print(json.dumps(dict(schema_version=1, kind="security-review-result", result=result, reasons=reasons,
                          exit_code=code, run_id=run_id, records="complete" if complete else "incomplete",
                          report=first, receipt=second)), flush=True)
    return code


# SDK logs and traces can contain conversation content.
_ENVIRONMENT = RESERVED_AGENT_AUTH_ENV | {"ANTHROPIC_BASE_URL", "ANTHROPIC_LOG", "ANTHROPIC_OPEN_TELEMETRY"}


class _Interrupted(BaseException):
    pass


def command(args: Sequence[str]) -> int:
    ending = None

    def interrupt(signum: int, frame: object) -> None:
        nonlocal ending
        if ending is None:
            ending = "interrupted"
            if gate:
                # A finalizer can swallow the exception. Block further sends even then.
                gate.finished = True
            raise _Interrupted

    started = datetime.now(UTC)
    date = started.strftime("%Y%m%d")
    run_id = secrets.token_hex(16)
    config = gate = material = classification = uncommitted = outcome = place = None
    compared = False
    fallback = True
    missing_extra = False
    option = ""
    reason = "internal"
    explanation = ""
    environment = {name: os.environ.get(name) for name in _ENVIRONMENT}
    try:
        try:
            for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                # nohup ignores SIGHUP so that the run outlives its terminal.
                if sig != signal.SIGHUP or signal.getsignal(sig) != signal.SIG_IGN:
                    signal.signal(sig, interrupt)
            for name in _ENVIRONMENT:
                os.environ.pop(name, None)
            os.environ["ANTHROPIC_OPEN_TELEMETRY"] = "false"
            try:
                import anthropic  # noqa: F401
            except ImportError:
                missing_extra = True
                raise _Invalid(code="internal") from None
            config, custom = _parse(args, run_id)
            place = _place(custom, date)
            fallback = custom is not None
            if place is None:
                raise _Invalid("--out-dir" if custom else "", "output-place")
            try:
                for target in place.paths(run_id):
                    preflight_receipt(target)
            except ConfigurationError:
                place = None
                raise _Invalid("--out-dir" if custom else "", "output-place") from None
            option = "--repo"
            repo = open_repository(config.repo)
            option = "--base"
            base = repo.resolve(config.base)
            option = "--head"
            head = repo.resolve(config.head)
            option = ""
            config = replace(config, repo=repo.top, base=base, head=head)
            gate = SendGate(config)
            if custom and gate.key in custom:
                place = None
                raise _Invalid("--out-dir")
            if _unsafe(place.folder, gate.key):
                place = None
                raise _Invalid("--out-dir" if custom else "", "output-place")
            for index, arg in enumerate(args):
                if gate.key in arg:
                    name = arg.partition("=")[0] if arg.startswith("--") else args[index - 1]
                    raise _Invalid(name if gate.key not in name else "")
            compared = True
            uncommitted = repo.uncommitted()
            material = build_material(repo, (base, head), denied=config.denied, api_key=gate.key)
            outcome = run_review(config, material, gate)
        except _Invalid as invalid:
            option, reason = invalid.option, invalid.code
        except RepositoryRefused as refusal:
            reason = refusal.code
            explanation = str(refusal)
            if isinstance(refusal, ReviewRefused):
                classification = refusal.classification
                if refusal.path is not None:
                    hider = Hider(cast(SendGate, gate).key, {})
                    explanation = f"The reader stopped at {show_path(refusal.path, hider)}."
        except SendRefused as refused:
            reason = refused.codes[0]
        except Exception:
            option = ""
        if ending == "interrupted":
            raise _Interrupted
        ending = "settled"
    except _Interrupted:
        reason, option, explanation, outcome = "interrupted", "", "", None
        missing_extra = False
    try:
        if outcome is None:
            if material:
                active = cast(SendGate, gate)
                try:
                    outcome = build_outcome(active.config, material, active, started, (reason,))
                except Exception:
                    outcome = None
            else:
                outcome = Outcome(config, "not-reviewed", (reason,), None, started, datetime.now(UTC), None, None,
                                  None, (), (), (), (), classification, None, (), {}, {}, False)
        if outcome is not None:
            outcome = replace(outcome, started_at=started, uncommitted=uncommitted)
        key = gate.key if gate else None
        hider = material.hider if material else Hider(key, {})
        if place is None and fallback:
            place = _place(None, date, key)
        return _publish(outcome, hider, compared, run_id, date, place, option, explanation, missing_extra,
                        gate.transmissions if gate else ())
    finally:
        for name, value in environment.items():
            os.environ.pop(name, None)
            if value is not None:
                os.environ[name] = value
