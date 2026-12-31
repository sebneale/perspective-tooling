"""Explicit transport preparation and single submission."""

import hashlib
import io
import json
import os
import subprocess
import sys
from collections.abc import Callable, Collection
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TextIO

from modelrouter.exceptions import ConfigurationError

from .. import checks, contract, runners, tier_paths, tier_run, tier_walk
from .._ids import secret_shaped
from ..tier_paths import RunnerRefused
from ..tier_receipt import Row, _canonical
from . import receipt, result, switches
from .allowance import Guard
from .binding import Binding
from .childenv import child_env
from .claude_events import ClaudeEvents
from .codex_events import CodexEvents

if TYPE_CHECKING:
    from .. import admissions

# P4/P5 proved the Claude web modes on 2.1.336; G-PROVE-339 proved them on
# 2.1.339 (R-DS5-4) and G-PROVE-340 on 2.1.340. G-PROVE-351 gates 2.1.351.
CLAUDE_WEB_PROVED = ('2.1.336', '2.1.339', '2.1.340', '2.1.351', '2.1.354', '2.1.355', '2.1.358')


@dataclass(frozen=True)
class Submission:
    outcome: str
    launch: receipt.Launch | None
    output: Row | None = None
    evidence: Row = field(default_factory=dict)
    check_summary: object = None
    exit_path: Path | None = None
    child_exit: int | None = None


@dataclass(frozen=True)
class Artifacts:
    req: switches.ExplicitRequest
    members: runners.RunMembers
    prompt: bytes
    clock: Callable[[], datetime]


@dataclass(frozen=True)
class Plan:
    version: str | None
    effort: str | None
    endpoint: Row | None
    submit: Callable[[Artifacts, float | None], Submission]
    guard: Callable[[Artifacts], Guard] | None = None
    admission: contract.Admission | None = None


@dataclass(frozen=True)
class Request:
    values: dict[str, str]
    workdir_policy: str
    blocks: tuple[str, ...]
    allowance: Collection[object]
    timeout: float | None

    def switch_plan(self, binding: Binding | None = None) -> switches.SwitchPlan:
        val = self.values
        plan = switches.evaluate_switches(val['--tool'], val['--sandbox'], val['--web'], self.workdir_policy,
                                         self.blocks, val.get('--service-tier'), val.get('--wake'), self.allowance,
                                         binding, model=val['--model'], effort=val.get('--effort'))
        if isinstance(plan, str):
            raise RunnerRefused(plan)
        return plan


@dataclass(frozen=True)
class Preparation:
    """V2 switch decision, V3 path preflight and deferred V5 validation."""

    switch_plan: switches.SwitchPlan
    child_process: bool
    paths: Callable[[switches.ExplicitRequest, Path], runners.RunMembers]
    validate: Callable[[switches.ExplicitRequest], Plan]


class PreparationRefused(RunnerRefused):
    def __init__(self, code: str, effort: str | None, version: str | None = None,
                 admission: contract.Admission | None = None) -> None:
        super().__init__(code)
        self.effort = effort
        self.version = version
        self.admission = admission


class Transport(Protocol):
    name: str

    def prepare(self, request: Request) -> Preparation: ...


def _identity(path: str | int) -> tuple[int, int, int, int]:
    try:
        info = os.stat(path)
    except OSError:
        raise RunnerRefused('path-changed') from None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _check_mcp(path: str, executable: str, argv: list[str], cwd: Path, env: dict[str, str]) -> None:
    if not contract.mcp_excluded(path, argv, cwd, env, executable=executable, preexec_fn=runners._parent_hook()):
        raise RunnerRefused('codex-mcp-configured')


def _check_tool_host(executable: str, cwd: Path, env: dict[str, str]) -> None:
    if not contract.tool_host_ready(executable, cwd, env, preexec_fn=runners._parent_hook()):
        raise RunnerRefused('codex-tool-host-unavailable')


@dataclass
class CLI:
    adapter: runners.Adapter
    lookup: Callable[[str], str | None]
    version_reader: Callable[[str, str], bytes | None] | None = None
    help_reader: Callable[[str, str], bytes | None] | None = None
    name = 'cli'

    def prepare(self, request: Request) -> Preparation:
        return Preparation(request.switch_plan(), True, self.paths, self.validate)

    def paths(self, req: switches.ExplicitRequest, home: Path) -> runners.RunMembers:
        return runners.preflight(req, adapter=self.adapter, home=home)

    def validate(self, req: switches.ExplicitRequest) -> Plan:
        tool = self.adapter.name
        path = self.lookup(tool)
        if not path:
            raise RunnerRefused('not-installed')
        executable = os.path.realpath(path)
        path = os.path.abspath(path)
        identity = _identity(executable)

        def checked_executable() -> str:
            if _identity(executable) != identity:
                raise RunnerRefused('path-changed')
            return executable

        env = child_env(tool)
        version_reader = self.version_reader or partial(tier_walk.read_cli_version, pinned=executable, env=env,
                                                        preexec_fn=runners._parent_hook())
        version_probe = partial(version_reader, tool, path)
        version = version_token(version_probe())
        help_reader = self.help_reader or partial(contract.read_help, pinned=executable, env=env,
                                                  preexec_fn=runners._parent_hook())
        helps = {source: help_reader(source, path) for source in contract.SOURCES[tool]}
        argv = self.adapter.argv(req)

        file: admissions.AdmissionFile | None = None

        def read_file(*, quiet_missing: bool = False) -> admissions.AdmissionFile:
            from .. import admissions

            nonlocal file
            if file is None:
                file = admissions.read_file(quiet_missing=quiet_missing)
            return file

        admission = contract.check(tool, argv, helps, req.web, admissions_reader=read_file)
        proof = _proved_version(tool, version, req.log, req.web)
        rows = () if proof or admission.help_sha256 is None else read_file(quiet_missing=True).versions
        binary_sha = None
        if any(row.tool == tool and row.version == version for row in rows):
            try:
                binary_sha = _binary_sha256(executable, identity)
                checked_executable()
            except RunnerRefused as exc:
                raise PreparationRefused(exc.code, req.effort, version, replace(admission, status='untested')) from exc
        decision = decide_admission(tool, admission, req.web, version, proof == 'release', proof == 'legacy-file',
                                    rows, binary_sha)
        admission = replace(admission, status=decision.status, level=decision.level)
        if decision.refusal:
            raise PreparationRefused(decision.refusal, req.effort, version, admission)
        if decision.row is not None:
            row_digest = hashlib.sha256(_canonical(asdict(decision.row))).hexdigest()
            admission = replace(admission, admissions_sha256=read_file().sha256, version_row_sha256=row_digest)
        if tool == 'codex':
            try:
                _check_mcp(path, checked_executable(), argv, req.workdir, env)
                _check_tool_host(checked_executable(), req.workdir, env)
            except RunnerRefused as exc:
                raise PreparationRefused(exc.code, req.effort, version, admission) from exc
        submit = partial(self.submit, path, checked_executable, version, version_probe, env)
        return Plan(version, req.effort, None, submit, admission=admission)

    def submit(self, executable: str, checked_executable: Callable[[], str], version: str,
               version_probe: Callable[[], bytes | None], env: dict[str, str], artifacts: Artifacts,
               deadline: float | None) -> Submission:
        if self.adapter.name == 'claude':
            req = artifacts.req
            plan = switches._plan('claude', req)
            events = ClaudeEvents(plan.enabled_tools, permission_mode=_permission_mode(plan.tool_tokens),
                                  cwd=str(req.workdir.resolve()), model=req.model, version=version,
                                  web=req.web != 'none')
            return _cli_submit(self.name, req, self.adapter, executable, artifacts.members, artifacts.clock, version,
                               env=env, checked_executable=checked_executable, events=events,
                               version_after=version_probe if events.keep_archive else None)
        return _cli_submit(self.name, artifacts.req, self.adapter, executable, artifacts.members,
                           artifacts.clock, version, env=env, checked_executable=checked_executable)


def _permission_mode(tokens: tuple[str, ...]) -> str:
    return tokens[tokens.index('--permission-mode') + 1] if '--permission-mode' in tokens else 'default'


def version_token(raw: bytes | None) -> str:
    if not raw or len(raw) > 32:
        raise RunnerRefused('version-unknown')
    value = os.fsdecode(raw)
    if not value.isprintable() or secret_shaped(value) or len(json.dumps(value)[1:-1].encode()) > 32:
        raise RunnerRefused('version-unknown')
    return value


def _proved_version(tool: str, version: str, log: Path, web: str) -> str | None:
    if release_version(tool, version, web):
        return 'release'
    return 'legacy-file' if tool == 'codex' and checks._proved(log, os.fsencode(version)) else None


def release_version(tool: str, version: str | None, web: str) -> bool:
    if tool == 'claude' and web != 'none':
        return version in CLAUDE_WEB_PROVED
    return tier_walk.listed_version(tool, version)


def _binary_sha256(path: str, identity: tuple[int, int, int, int]) -> str | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as stream:
            if _identity(fd) != identity:
                raise RunnerRefused('path-changed')
            return hashlib.file_digest(stream, 'sha256').hexdigest()
    except OSError:
        return None


@dataclass(frozen=True)
class Decision:
    status: str | None
    level: str | None
    source: str | None
    refusal: str | None
    row: admissions.VersionRow | None


def decide_admission(tool: str, admission: contract.Admission, web: str, version: str | None, release: bool,
                     legacy: bool, rows: Collection[admissions.VersionRow], binary_sha256: str | None,
                     *, probe_refusal: str | None = None) -> Decision:
    if probe_refusal:
        return Decision(None, None, None, probe_refusal, None)
    source = 'release' if release else 'legacy-file' if legacy and tool == 'codex' else None
    matched = None
    if source is None:
        cell = {'none': 'baseline', 'search': 'web-search', 'search+fetch': 'web-fetch'}[web]
        for row in rows:
            if not row.matches(tool, version, binary_sha256, admission.help_sha256):
                continue
            if row.level == 'live' and cell in row.cells:
                matched = row
                break
            if row.level == 'offline' and web == 'none' and matched is None:
                matched = row
    status = 'proved' if source else 'untested'
    level = source
    if matched:
        source, level = 'version-row', matched.level
    if admission.problems:
        refusal: str | None = 'contract-unreadable' if admission.help_sha256 is None else 'contract-changed'
        return Decision(status, level, source, refusal, matched)
    if matched or admission.admitted:
        status = 'admitted'
        if matched is None:
            source, level = source or 'help-row', 'help'
    refusal = None
    if tool == 'codex' and web != 'none' and source not in ('release', 'legacy-file') and level != 'live':
        refusal = 'version-not-validated'
    return Decision(status, level, source, refusal, matched)


class _Progress(io.StringIO):
    """Forward complete supervision lines and carry cleanup failures into the receipt."""

    def __init__(self, target: TextIO) -> None:
        super().__init__()
        self.target = target
        self.cleanup_failed = False

    def flush(self) -> None:
        # runners prints each progress message with flush=True.
        for line in self.getvalue().splitlines(keepends=True):
            if line.startswith('stop '):
                self.cleanup_failed = True
            else:
                self.target.write(line)
        self.target.flush()
        self.seek(0)
        self.truncate()


def _cli_submit(name: str, req: switches.ExplicitRequest, adapter: runners.Adapter, executable: str,
                members: runners.RunMembers, clock: Callable[[], datetime], version: str, *,
                env: dict[str, str] | None = None, checked_executable: Callable[[], str] | None = None,
                events: result.EventReader | None = None,
                version_after: Callable[[], bytes | None] | None = None) -> Submission:
    body: Row = dict(bwrap=None)
    line: Row = {}
    exit_path = req.exit_file.parent.resolve(strict=True) / req.exit_file.name
    if exit_path not in members:
        raise RunnerRefused('path-changed')
    # Use the same executable as the version probe, including when lookup was injected.
    pinned = replace(adapter, argv=lambda request: [executable, *adapter.argv(request)[1:]])
    progress = _Progress(sys.stderr)
    launch_failed_after_start = False

    def mark_post_launch_failure() -> None:
        nonlocal launch_failed_after_start
        launch_failed_after_start = True
        body['error'] = dict(code='post-launch-failure')

    codex = CodexEvents() if adapter.name == 'codex' and req.web == 'search' else None
    if env is None:
        env = child_env(adapter.name)
    try:
        launch_cli = runners.launch if events is None else partial(runners.launch, relay=events)
        if codex is not None:
            launch_cli = partial(runners.launch, relay=codex, combined_log=True)
        child = launch_cli(req, adapter=pinned, env=env, stderr=progress, members=members,
                           checked_executable=checked_executable, clock=clock,
                           on_unreported_start=mark_post_launch_failure)
    except runners.RunInterrupted as exc:
        child = exc.result
    except BaseException as exc:
        recovered = getattr(exc, 'run_result', None)
        if not isinstance(recovered, runners.RunResult):
            if launch_failed_after_start:
                if adapter.name == 'claude':
                    if events is not None:
                        body['tool_evidence'] = events.evidence()
                    result.assess(adapter.name, version, req, None, body, line, events=events)
                return Submission('runner_failed', None, evidence=body, check_summary=line.get('checks'))
            raise
        child = recovered
        mark_post_launch_failure()
    launch = None
    output: Row | None = None
    try:
        launch = receipt.launch_block(name, child, env)
        body['prompt'] = dict(sha256=child.prompt_sha256, bytes=child.prompt_bytes)
        if child.output_sha256:
            output = dict(path=tier_run._path(req.output), sha256=child.output_sha256, bytes=child.output_bytes)
        if events is not None:
            body['tool_evidence'] = events.evidence()
            if isinstance(events, ClaudeEvents) and events.keep_archive and events.finished and events.archive_matches:
                body['events'] = dict(path=receipt.events_path(req.log), format='claude-web-events/1',
                                      sha256=events.digest.hexdigest(), bytes=events.size,
                                      count=events.event_count, sealed=events.sealed)
            if events.verdict != 'clean' or not events.archive_matches:
                output = None
            if isinstance(events, ClaudeEvents):
                launch['tokens'] = events.tokens
                body['warnings'] = ['events-incomplete'] if events.events_incomplete else []
            if (child.pid is not None and version_after is not None
                    and not (req.allowance_min and child.outcome == 'interrupted')):
                try:
                    body['tool_version_after'] = version_token(version_after())
                except (RunnerRefused, OSError, subprocess.TimeoutExpired):
                    body['tool_version_after'] = None
                except KeyboardInterrupt:
                    if adapter.name == 'claude' and output is not None:
                        _, valid = result.published_output_valid(req, child, events)
                        if not valid:
                            output = None
                    raise
        outcome = result.assess(adapter.name, version, req, child, body, line, events=events, codex=codex)
        summary = line.get('checks')
        if events is not None and isinstance(summary, dict) and 'G2' in summary['failed']:
            output = None
    except KeyboardInterrupt:
        outcome = 'interrupted'
    except Exception:
        mark_post_launch_failure()
        outcome = 'runner_failed'
    reader = codex or events
    if (launch_failed_after_start and outcome not in ('interrupted', 'tool_violation')
            and not (reader and reader.finished and outcome == 'check_failed')):
        outcome = child.outcome if child.outcome in ('interrupted', 'timeout') else 'runner_failed'
    if progress.cleanup_failed:
        error = dict(code='post-launch-failure')
        if events is not None and events.mismatch is not None:
            error['field'] = events.mismatch
        body['error'] = error
    if codex is not None and not body.get('events'):
        output = None
    return Submission(outcome, launch, output, body, line.get('checks'), exit_path, child.exit_code)


def finish(req: switches.ExplicitRequest, members: runners.RunMembers, submitted: Submission,
           body: Row, line: Row) -> int:
    body.update(submitted.evidence)
    body['launch'] = submitted.launch
    body['output'] = line['output'] = submitted.output
    line['checks'] = submitted.check_summary
    code = submitted.launch['exit_code'] if submitted.launch is not None else submitted.child_exit
    line['child_exit'] = code
    outcome = submitted.outcome
    body['outcome'] = line['outcome'] = outcome
    if submitted.exit_path is not None and code is not None:
        try:
            tier_paths.write_exit_file(submitted.exit_path, code,
                                       roots=req.artifact_roots, members=members)
        except KeyboardInterrupt:
            body['outcome'] = line['outcome'] = 'interrupted'
            body['error'] = dict(code='exit-file-unwritable')
            return 130
        except (OSError, ConfigurationError):
            body['error'] = dict(code='exit-file-unwritable')
            return 130 if outcome == 'interrupted' else 1
    return result.CODES[outcome]


def _launch(req: switches.ExplicitRequest, adapter: runners.Adapter, executable: str, members: runners.RunMembers,
            clock: Callable[[], datetime], version: str, body: Row, line: Row) -> int:
    return finish(req, members, _cli_submit('cli', req, adapter, executable, members, clock, version), body, line)
