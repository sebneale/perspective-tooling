"""Offline tier explain and its approval-independent shadow decision."""

import os
import re
import shutil
import signal
import subprocess
import time
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from modelrouter.exceptions import AuthenticationError, ConfigurationError
from modelrouter.utils._env import getenv

from . import approvals as approval_store
from . import cooldown
from . import tier_receipt as receipt
from ._ids import public_id, secret_shaped
from .approvals import Approvals
from .checks import CODEX_CLI_VALIDATED, _proved
from .state import StateRefused, resolve_state_dir
from .tier_paths import receipt_destination, receipt_parent
from .tier_receipt import Row
from .tiers import (
    AgentEntry,
    CallEntry,
    Constraint,
    ConstraintRefused,
    TierPolicy,
    _evaluate_entry,
    evaluate_constraints,
    load_tier_policy,
    packaged_served_names,
    packaged_tier_policy,
)

if TYPE_CHECKING:
    from modelrouter.profiles import ModelProfile, ProfileRegistry

    from .connector import Connector, Target


def load_profiles(path: str | os.PathLike[str] | None = None) -> ProfileRegistry:
    from modelrouter.profiles import load_profiles

    return load_profiles(path)


@dataclass(frozen=True)
class ExplainRequest:
    tier: str
    gate: str | None = None
    effort: str | None = None
    shape: Literal['agent', 'text'] = 'agent'
    sandbox: str = 'read-only'
    data_class: str = 'synthetic'
    author_family: frozenset[str] = frozenset()
    harness: bool = False
    harness_only: bool = False
    exclude_runner: str | None = None
    local: bool = False
    role: str | None = None
    pinned: dict[str, str] | None = None
    artifact_roots: tuple[Path, ...] = ()
    receipt_path: Path | None = None
    probe: bool = False
    wake: bool = False


@dataclass
class ExplainResult:
    receipt: Row
    path: Path | None
    error: str | None
    error_code: str = 'config'


VERSION_TIMEOUT_S = 5.0
CLAUDE_CLI_VALIDATED = (
    '2.1.332', '2.1.335', '2.1.336', '2.1.339', '2.1.340', '2.1.351', '2.1.354', '2.1.355', '2.1.358',
)


def read_cli_version(runner: str, executable: str, pinned: str | None = None, *,
                     env: dict[str, str] | None = None, preexec_fn: Callable[[], None] | None = None) -> bytes | None:
    """Probe the executable and return its raw version token."""
    if env is None:
        env = {'PATH': os.environ.get('PATH', os.defpath)}

    try:
        probe = subprocess.Popen([executable, '--version'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, env=env, executable=pinned,
                                 start_new_session=True, preexec_fn=preexec_fn)
    except (OSError, subprocess.SubprocessError):
        return None
    with probe:
        try:
            output, _ = probe.communicate(timeout=VERSION_TIMEOUT_S)
        except BaseException as exc:
            try:
                os.killpg(probe.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                probe.kill()
            except ProcessLookupError:
                pass
            probe.wait()
            if isinstance(exc, subprocess.TimeoutExpired):
                return None
            raise
    if probe.returncode:
        return None
    lines = output.splitlines()
    if runner == 'codex':
        matches = (re.fullmatch(rb'codex-cli (\S+)', line) for line in lines)
        return next((match[1] for match in matches if match), None)
    tokens = lines[0].split() if lines else []
    return tokens[0] if tokens and re.fullmatch(rb'[0-9]+(?:\.[0-9]+)+', tokens[0]) else None


def _probe_version(runner: str, executable: str, log: Path | None = None,
                   pinned: str | None = None) -> tuple[str | None, str | None]:
    version = read_cli_version(runner, executable, pinned)
    reason = version_reason(runner, version, log)
    return reason, public_id(os.fsdecode(version)) if reason is None and version is not None else None


def listed_version(runner: str, version: str | None) -> bool:
    return version in (CODEX_CLI_VALIDATED if runner == 'codex' else CLAUDE_CLI_VALIDATED)


def version_reason(runner: str, version: bytes | None, log: Path | None) -> str | None:
    if version is None:
        return 'availability: version unknown'
    if not listed_version(runner, os.fsdecode(version)) and not (runner == 'codex' and log and _proved(log, version)):
        return 'availability: version not validated'
    return None


def _version_refusal(runner: str, executable: str) -> str | None:
    return _probe_version(runner, executable)[0]


def _call_detail(entry: CallEntry, data_class: str, models: dict[str, ModelProfile]) -> str | None:
    from .advise import SOFT_REASONS
    from .policy import load_policy
    from .resolution import resolve_route

    try:
        policy = load_policy()
    except ConfigurationError:
        return 'task policy refused'
    except ValueError:
        return 'resolution refused'
    modality = policy.tasks[entry.task_class].modality
    if modality != 'text':
        return 'modality not executable: ' + modality
    try:
        resolution = resolve_route(entry.task_class, data_class=data_class, allow=(entry.profile,),
                                   policy=policy, profiles=models.values())
    except ValueError:
        return 'resolution refused'
    model = models[entry.profile]
    if model.eligibility.remote_authorised:
        return 'remote: information only (CB-7)'
    if not model.eligibility.served_on_host:
        return 'not served on host'
    if not any(row.profile == entry.profile for row in resolution.candidates):
        return next((reason for exclusion in resolution.excluded if exclusion.profile == entry.profile
                     for reason in exclusion.reasons if reason not in SOFT_REASONS), 'not a route candidate')
    if model.endpoint.backend != 'vllm':
        return 'backend not executable: ' + public_id(model.endpoint.backend)
    return None


@dataclass
class _Availability:
    launch: str | None = None
    shadow_launch: str | None = None
    reason: str | None = None
    detail: str | None = None


@dataclass
class _BarrierFailure:
    index: int
    detail: str
    outcome: str


@dataclass
class _Walk:
    request: ExplainRequest
    approvals: Approvals
    cache: cooldown.Cache
    lookup: Callable[[str], str | None]
    connector: Connector
    profiles: Iterable[ModelProfile] | None
    constraints: list[Row]
    skips: list[Row] = field(default_factory=list)
    events: list[cooldown.EventRow] = field(default_factory=list)
    selected: Row | None = None
    would_select: Row | None = None
    shadow_runner: str | None = None
    models: dict[str, ModelProfile] | None = None
    served: dict[str, str] = field(default_factory=dict)
    candidates: dict[int, tuple[Row, Row, _Availability, str | None]] = field(default_factory=dict)
    survivors: dict[int, tuple[ModelProfile, Target]] = field(default_factory=dict)
    now: float = field(default_factory=time.time)

    adapters: Collection[str] | None = None
    log: Path | None = None
    programs: dict[int, str] = field(default_factory=dict)
    versions: dict[int, str | None] = field(default_factory=dict)
    prior_index: int = -1
    stop_reason: str | None = None
    stop_detail: str | None = None

    def binding(self, index: int, entry: CallEntry) -> str | None:
        if self.models is None:
            self.served = packaged_served_names()
            try:
                from modelrouter.profiles._registry import check_legacy_profiles

                profiles = list(load_profiles().values() if self.profiles is None else self.profiles)
                check_legacy_profiles(profiles)
                self.models = {model.name: model for model in profiles}
            except (OSError, ConfigurationError, ValueError):
                self.models = {}
        model = self.models.get(entry.profile)
        expected = self.served.get(entry.profile)
        actual = model.served_name if model else None
        detail = None
        if actual is None or expected is None:
            detail = 'registry unreadable'
        elif actual != expected:
            detail = 'served name differs'
        self.constraints.append(dict(name='served model', result='refused' if detail else 'applied',
                                     inputs=dict(index=index, profile=entry.profile, packaged=expected,
                                                 effective=public_id(actual) if actual else None)))
        return detail

    def agent(self, index: int, entry: AgentEntry) -> _Availability:
        req = self.request
        if entry.runner == req.exclude_runner:
            return _Availability(reason='availability: runner excluded')
        modes = entry.launch or ('cli',)
        if req.harness_only and entry.runner == 'claude':
            if 'harness' not in modes:
                return _Availability(reason='availability: cli launch excluded')
            modes = ('harness',)
        available = _Availability(reason='availability: harness not offered')
        for mode in modes:
            if mode == 'harness':
                if req.harness:
                    return _Availability('harness', available.shadow_launch or 'harness')
                continue
            refusal = self.approvals.match(entry.destination, req.data_class)
            self.constraints.append(dict(name='remote approval', result='refused' if refusal else 'applied',
                                         inputs=dict(index=index, destination=entry.destination,
                                                     data_class=public_id(req.data_class))))
            executable = self.lookup(entry.runner)
            if self.adapters is not None and refusal:
                return _Availability(reason='constraint: remote not approved', detail=refusal)
            unverified = entry.runner == 'gemini'
            if unverified and self.adapters is not None:
                from .runners import _gemini

                unverified = not _gemini.ARGV_VERIFIED
            if unverified:
                available.reason = 'availability: runner unverified'
            elif not executable:
                available.reason = 'availability: not installed'
            elif self.adapters is not None and entry.runner not in self.adapters:
                available.reason = 'availability: runner unverified'
            elif self.adapters is None and req.probe and (reason := _version_refusal(entry.runner, executable)):
                available = _Availability(reason=reason)
                continue
            else:
                if self.adapters is not None:
                    program = self.programs[index] = os.path.realpath(executable)
                    reason, self.versions[index] = _probe_version(entry.runner, executable, self.log, program)
                    if reason:
                        return _Availability(reason=reason)
                available.shadow_launch = 'cli'
                if refusal is None:
                    return _Availability('cli', 'cli')
            if refusal:
                available.reason, available.detail = 'constraint: remote not approved', refusal
        return available

    def call(self, index: int, entry: CallEntry) -> _Availability:
        if not self.request.local:
            return _Availability(reason='availability: local not offered')
        detail = self.binding(index, entry)
        if detail:
            return _Availability(reason='constraint: served model not packaged', detail=detail)
        if self.adapters is not None:
            return _Availability('call', 'call')
        assert self.models is not None
        detail = _call_detail(entry, self.request.data_class, self.models)
        if detail:
            return _Availability(reason='availability: call not executable', detail=detail)
        model = self.models[entry.profile]
        target = self.connector.target(model)
        from .connector import approved

        if not approved(target):
            return _Availability(reason='availability: call not executable', detail='remote: destination not approved')
        if self.request.probe:
            self.survivors[index] = model, target
        return _Availability('call', 'call')

    def entries(self, policy: TierPolicy) -> Iterator[tuple[int, Row, Row, _Availability, str | None]]:
        req = self.request
        terminal = False
        if self.cache.unreadable:
            self.events.append(cooldown.unreadable_row())
        authors = tuple(sorted(req.author_family))
        for index, entry in enumerate(policy.tiers[req.tier].chain):
            skip: Row = dict(index=index, destination=entry.destination, detail=None, until=None)
            if index <= self.prior_index:
                self.skips.append(skip | dict(reason='prior: attempted'))
                continue
            if terminal or self.stop_reason:
                self.skips.append(skip | dict(reason=self.stop_reason or 'not reached: terminal earlier',
                                              detail=self.stop_detail))
                continue
            steps: list[Constraint] = []
            evaluated = _evaluate_entry(entry, index, steps, shape=req.shape, effort=req.effort,
                                        authors=authors, data_class=req.data_class,
                                        locality=policy.data_classes[req.data_class], sandbox=req.sandbox)
            reason = evaluated.skip_reason
            self.constraints.extend(receipt._constraint_row(step, bool(reason and step is steps[-1])) for step in steps)
            if reason:
                self.skips.append(skip | dict(reason=reason))
                continue
            available = self.agent(index, entry) if isinstance(entry, AgentEntry) else self.call(index, entry)
            terminal = available.detail in {'modality not executable: embedding', 'resolution refused',
                                            'task policy refused'}
            if terminal or available.shadow_launch:
                now = self.now if self.adapters is None else time.time()
                hit = self.cache.match(entry.destination, now)
                if hit:
                    self.events.append(cooldown.hit_row(hit))
                    self.survivors.pop(index, None)
                    terminal = False
                    if available.launch:
                        available = _Availability(reason='cooldown: active')
                        skip['until'] = hit[1].until
                    available.shadow_launch = None
            selection: Row = dict(index=index, destination=entry.destination,
                                  model=entry.model if isinstance(entry, AgentEntry) else None, effort=evaluated.effort)
            runner = entry.runner if isinstance(entry, AgentEntry) else None
            yield index, selection, skip, available, runner

    def walk(self, policy: TierPolicy) -> None:
        for index, selection, skip, available, runner in self.entries(policy):
            self.candidates[index] = selection, skip, available, runner

    def finish(self, credentials: Callable[[ModelProfile, Target], str | None] | None) -> _BarrierFailure | None:
        failed = None
        if self.request.local and self.request.probe:
            failed = self.probe_calls(credentials)
        for selection, skip, available, runner in self.candidates.values():
            if failed and available.launch:
                detail = failed.detail if selection['index'] == failed.index else None
                available = _Availability(reason='not reached: barrier failed', detail=detail)
            if not failed and available.shadow_launch and self.would_select is None:
                self.would_select = selection | dict(launch=available.shadow_launch)
                self.shadow_runner = runner
            if available.launch and self.selected is None:
                self.selected = selection | dict(launch=available.launch)
            else:
                self.skips.append(skip | dict(reason=available.reason or 'not reached: selected earlier',
                                              detail=available.detail))

        self.skips.sort(key=lambda row: cast(int, row['index']))
        return failed

    def probe_calls(self, credentials: Callable[[ModelProfile, Target], str | None] | None
                    ) -> _BarrierFailure | None:
        from modelrouter.utils import _transport

        from .execution import PROBE_TIMEOUT_S

        os.environ['MODELROUTER_WAKE'] = 'off'
        prepared: set[Path | None] = set()
        for index, (_, target) in self.survivors.items():
            if target.ca_file not in prepared:
                try:
                    _transport.build_ssl_context(target.ca_file)
                except ConfigurationError:
                    return _BarrierFailure(index, 'ca binding', 'config')
                prepared.add(target.ca_file)
        keys = {}
        for index, (model, target) in self.survivors.items():
            try:
                keys[index] = credentials(model, target) if credentials is not None else model.endpoint.read_key()
            except AuthenticationError:
                return _BarrierFailure(index, 'credential', 'call_failed')
            except ConfigurationError:
                return _BarrierFailure(index, 'credential', 'config')
        for index, (model, target) in self.survivors.items():
            _, _, available, _ = self.candidates[index]
            reason = 'availability: endpoint unhealthy'
            detail = None
            try:
                report = self.connector.probe(model, target, key=keys[index], timeout=PROBE_TIMEOUT_S)
            except Exception:
                pass
            else:
                if report.healthy and model.served_name in report.models:
                    continue
                missing = (report.step == 'models' and report.status_code == 200
                           and model.served_name not in report.models
                           and (report.error or '').startswith('model not served:'))
                if report.healthy or missing:
                    reason = 'availability: model not served'
                elif report.status_code not in (None, 200):
                    detail = f'HTTP {report.status_code}'
            available.launch = available.shadow_launch = None
            available.reason, available.detail = reason, detail
        return None

    def shadow(self) -> Row:
        pinned = self.request.pinned
        actual = (self.would_select or {}) | dict(runner=self.shadow_runner)
        differs = [key for key, value in (pinned or {}).items() if actual.get(key) != value]
        return dict(pinned=pinned, would_select=self.would_select, agrees=None if pinned is None else not differs,
                    differs=differs)


def _secret_path(path: Path) -> bool:
    return secret_shaped(str(path)) or any(secret_shaped(part) for part in path.parts)


def explain(request: ExplainRequest, *, profiles: Iterable[ModelProfile] | None = None,
            connector: Connector | None = None, credentials: Callable[[ModelProfile, Target], str | None] | None = None,
            lookup: Callable[[str], str | None] = shutil.which, home: Path | None = None,
            approvals: Approvals | None = None, approvals_path: Path | None = None,
            base: TierPolicy | None = None) -> ExplainResult:
    from .connector import EndpointConnector

    started = datetime.now(UTC)
    clock = time.monotonic_ns()
    policy = base or packaged_tier_policy()
    approval = (replace(approvals, source='injected') if approvals is not None else
                Approvals(False, None, False, None, 'injected' if home or approvals_path else 'trusted-path'))
    store = None
    chain: list[Row] = []
    constraints: list[Row] = []
    path = reserved = None
    override = getenv('TIER_POLICY')
    error = None
    error_code = 'config'
    walk = None
    try:
        store = resolve_state_dir()
        owner_home = home or approval_store.account_home()
        path, reserved = receipt_destination(
            request.artifact_roots, request.receipt_path, state=store.path,
            approvals=(approvals_path or approval_store.approvals_path(owner_home)).parent,
            home=owner_home, override=Path(override) if override else None)
        if approvals is None:
            approval = approval_store.read_approvals(approvals_path, home=home)
        if override:
            policy = load_tier_policy(override, base=policy)
        if request.tier in policy.tiers:
            chain = receipt.chain_rows(policy, request.tier)
        evaluation = evaluate_constraints(policy, request.tier, gate=request.gate, shape=request.shape,
                                          effort=request.effort, data_class=request.data_class,
                                          author_family=request.author_family, request_only=True)
        constraints.extend(receipt.constraint_rows(evaluation))
        cache = cooldown.read_cache(store)
    except StateRefused as exc:
        path = None
        error = f'{exc.rule}: {exc.detail}'
    except ConstraintRefused as exc:
        constraints.append(receipt.refused_constraint_row(exc))
        error = str(exc)
    except receipt.ReceiptError as exc:
        error = error_code = exc.code
    except (ValueError, ConfigurationError):
        error = 'configuration refused'
    else:
        walk = _Walk(request, approval, cache, lookup, connector or EndpointConnector(), profiles, constraints)
        walk.walk(policy)
        barrier = walk.finish(credentials)
        if barrier:
            error_code, error = barrier.outcome, barrier.detail + ' refused'
    result = receipt.build_route(
        id='explain', mode='explain', tier=public_id(request.tier),
        gate=public_id(request.gate) if request.gate else None,
        role=request.role, policy=policy, started_at=started, finished_at=datetime.now(UTC),
        elapsed_ms=(time.monotonic_ns() - clock) // 1_000_000,
        approvals=approval, state_dir=store, effort_requested=request.effort, shape=request.shape,
        sandbox=request.sandbox, data_class=public_id(request.data_class),
        author_families=map(public_id, request.author_family),
        harness_offered=request.harness, harness_only=request.harness_only, local_offered=request.local,
        wake_requested=request.wake, probe_run=False, exclude_runner=request.exclude_runner,
        artifact_roots=tuple('[redacted]' if _secret_path(root) else str(root) for root in request.artifact_roots),
        chain=chain,
        constraints=constraints, skips=walk.skips if walk else (), selected=walk.selected if walk else None,
        cooldown_events=walk.events if walk else (), shadow=walk.shadow() if walk and not error else None,
        sandbox_enforced_by='caller' if walk and walk.selected and walk.selected['launch'] == 'harness' else 'runner',
        outcome=error_code if walk and error else 'config' if error else 'explained',
        failure_stage=('barrier' if walk else 'pre-chain') if error else None)
    if path is not None:
        try:
            with receipt_parent(path, request.artifact_roots) as parent:
                receipt.write_receipt(path, result, reserved=reserved, parent_fd=parent)
        except receipt.ReceiptError as exc:
            if walk is not None:
                return ExplainResult(result, None, 'could not publish receipt', 'receipt-displaced')
            return ExplainResult(result, None, exc.code, exc.code)
    return ExplainResult(result, path, error, error_code)
