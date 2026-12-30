"""Execute an approved tier route and publish its checked result."""

import hashlib
import json
import math
import os
import re
import secrets
import shutil
import stat
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, cast

from modelrouter._args import _utf8_args
from modelrouter.exceptions import ConfigurationError
from modelrouter.utils._env import getenv

from . import approvals as approval_store
from . import checks, contract, cooldown, runners, tier_paths, tier_receipt, tier_walk
from ._ids import public_id
from .approvals import Approvals
from .explicit.childenv import child_env
from .runners._claude import TierRunRequest
from .state import StateDir, StateRefused, resolve_state_dir
from .tier_receipt import Row
from .tiers import (
    AgentEntry,
    CallEntry,
    ConstraintRefused,
    TierPolicy,
    evaluate_constraints,
    load_tier_policy,
    packaged_tier_policy,
)

if TYPE_CHECKING:
    from modelrouter.profiles import ModelProfile

    from .connector import Connector, Target

_REQUIRED = {'--id', '--workdir', '--prompt', '--output', '--exit-file', '--log'}
_VALUES = _REQUIRED | {'--timeout', '--lifecycle', '--schema', '--after', '--after-completion'}
_SELECTORS = {'--tier', '--gate', '--effort', '--shape', '--sandbox', '--data-class', '--author-family',
              '--role', '--artifact-root', '--receipt', '--exclude-runner'}
_CODES = dict(completed=0, decided=10, config=2, no_candidate=2, exhausted=3, runner_failed=3, usage_limit=3,
              call_failed=3, call_rejected=4, call_output_invalid=5, check_failed=5, timeout=124, interrupted=130)


@dataclass(frozen=True)
class Options:
    selectors: tier_walk.ExplainRequest
    id: str
    workdir: Path
    prompt: Path
    output: Path
    log: Path
    exit_file: Path
    receipt: Path
    lifecycle: str
    timeout: float | None
    schema: Path | None
    json_output: bool
    probe_run: bool
    after: Path | None
    after_completion: Path | None


def parse(args: Sequence[str]) -> Options:
    from modelrouter.cli import Usage, _request

    if not _utf8_args(args):
        raise Usage('arguments must be UTF-8')
    values = {}
    flags = set()
    selectors: list[str] = []
    tokens = iter(args)
    for token in tokens:
        name, equals, value = token.partition('=')
        if name in ('--harness', '--harness-only', '--local', '--wake') and not equals:
            selectors.append(name)
            continue
        if name in ('--probe-run', '--json-output') and not equals:
            flags.add(name)
            continue
        if name not in _VALUES and name not in _SELECTORS:
            raise Usage('unknown option')
        if not equals:
            value = next(tokens, '')
        if not value or value.startswith('--'):
            raise Usage('missing option value')
        if name in _SELECTORS:
            selectors.extend((name, value))
        else:
            values[name] = value
    if ('--after' in values) != ('--after-completion' in values):
        raise Usage('both continuation files required')
    request = _request(selectors)
    if not _REQUIRED <= values.keys() or request.receipt_path is None or not request.artifact_roots:
        raise Usage('missing required run option')
    lifecycle = values.get('--lifecycle', 'blocking')
    try:
        timeout = float(values['--timeout']) if '--timeout' in values else None
    except ValueError:
        raise Usage('invalid timeout') from None
    if timeout is not None and (not math.isfinite(timeout) or timeout <= 0):
        raise Usage('invalid timeout')
    if lifecycle not in ('blocking', 'background'):
        raise Usage('invalid lifecycle')
    if public_id(values['--id']) == '[redacted]' or request.role and public_id(request.role) == '[redacted]':
        raise Usage('invalid id or role')
    workdir = Path(values['--workdir'])
    if (request.harness or '--after' in values) and tier_walk._secret_path(workdir):
        raise Usage('invalid workdir')
    return Options(request, values['--id'], workdir, Path(values['--prompt']),
                   Path(values['--output']), Path(values['--log']), Path(values['--exit-file']),
                   request.receipt_path, lifecycle, timeout, Path(values['--schema']) if '--schema' in values else None,
                   '--json-output' in flags, '--probe-run' in flags,
                   Path(values['--after']) if '--after' in values else None,
                   Path(values['--after-completion']) if '--after-completion' in values else None)


def _path(path: Path) -> str:
    return '[redacted]' if tier_walk._secret_path(path) else str(path)


def _schema_bytes(path: Path, members: runners.RunMembers) -> bytes:
    path = path.resolve(strict=True)
    if path not in members:
        raise runners.RunnerRefused('path-changed')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ConfigurationError('schema file required')
        return stream.read()


def _artifact_bytes(path: Path, roots: tuple[Path, ...], *, digest: str | None = None) -> bytes:
    """Read a regular artifact and, for output, verify the P9 digest."""
    try:
        directory = path.parent.resolve(strict=True)
        if not any(directory.is_relative_to(root) for root in roots):
            return b''
        with tier_paths.receipt_parent(directory / path.name, roots) as parent:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(fd)
                if stat.S_ISREG(info.st_mode) and (digest is None or info.st_nlink == 1):
                    data = stream.read()
                    if digest is None or hashlib.sha256(data).hexdigest() == digest:
                        return data
    except (OSError, ValueError, RuntimeError, tier_receipt.ReceiptError):
        pass
    return b''


def _claude_evidence(version: object) -> list[Row]:
    verified = version in tier_walk.CLAUDE_CLI_VALIDATED
    rows: list[Row] = [dict(id='G5', status='pass' if verified else 'fail',
                            detail='' if verified else 'version not validated')]
    for name in ('G6', 'G7', 'hermeticity'):
        rows.append(dict(id=name, status='not_evaluated', detail='no evidenced marker'))
    return rows


def _output_checks(output_ok: bool, data: bytes, options: Options, schema: bytes | None) -> list[checks.Check]:
    rows = [checks.Check('G2', 'pass' if output_ok else 'fail', '' if output_ok else 'output file missing or empty')]
    if options.json_output or schema is not None:
        rows.append(checks.check_json(data))
        if schema is not None:
            try:
                rows.append(checks.check_schema(data, schema))
            except ConfigurationError:
                rows.append(checks.Check('G4', 'fail', 'schema check unavailable'))
    return rows


def _checked(req: runners.RunRequest, result: runners.RunResult, row: Row, options: Options,
             schema: bytes | None, runner: str) -> None:
    evidence = _claude_evidence(row['cli_version']) if runner == 'claude' else []
    if result.exit_code is None:
        row['checks'] = evidence
        return
    data = b''
    if result.output_sha256 and (runner == 'codex' or options.json_output or schema is not None):
        data = _artifact_bytes(req.output, options.selectors.artifact_roots, digest=result.output_sha256)
    rows = [checks.check_exit(result.exit_code), *_output_checks(bool(result.output_bytes), data, options, schema)]
    codex = None
    if runner == 'codex':
        log = _artifact_bytes(req.log, options.selectors.artifact_roots)
        validated: tuple[str, ...] = checks.CODEX_CLI_VALIDATED
        if row['cli_version'] is not None:
            lines = log.split(b'\n')
            first = next((i for i, line in enumerate(lines) if line == b'--------'), len(lines))
            header = re.search(rb'^OpenAI Codex v([0-9][^ \t\n]*)', b'\n'.join(lines[:first]), re.MULTILINE)
            if header:
                raw = header[1].replace(b'\0', b'')
                version = os.fsdecode(raw)
                if version not in validated and checks._proved(req.log, raw):
                    validated = (*validated, version)
        codex = checks.check_codex(log, sandbox=req.sandbox, workdir=str(req.workdir), model=req.model,
                                   effort=req.effort, exit_file=str(result.exit_code).encode(), output=data,
                                   validated=validated, probe=options.probe_run)
        safe_checks = []
        for check in codex.checks:
            detail = check.detail
            for path in (req.workdir, req.log, req.output):
                if tier_walk._secret_path(path):
                    detail = detail.replace(str(path), '[redacted]')
            if check.check_id == 'C8' and detail:
                version = detail.split()[1]
                if public_id(version) == '[redacted]':
                    detail = detail.replace(version, '[redacted]', 1)
            safe_checks.append(check._replace(detail=detail))
        codex = checks._result(safe_checks, codex.bwrap)
        rows.extend(codex.checks)
    outcome = result.outcome
    if outcome == 'exited':
        passed = all(c.status == 'pass' for c in rows) and all(c['status'] != 'fail' for c in evidence)
        outcome = 'completed' if passed else 'check_failed'
    if codex:
        row.update(check_line=codex.line, bwrap=codex.bwrap)
    row['checks'] = [dict(id=c.check_id, status=c.status, detail=c.detail) for c in rows] + evidence
    row['outcome'] = outcome


def _input(path: Path) -> tuple[object, str]:
    try:
        _, raw, _ = tier_paths.completion_input(path)
        return json.loads(raw), hashlib.sha256(raw).hexdigest()
    except (tier_receipt.ReceiptError, OSError, ValueError, RecursionError):
        raise runners.RunnerRefused('invalid-completion-input') from None


@dataclass(frozen=True)
class Continuation:
    route_id: str
    digest: str
    index: int

    def update_claim(self, store: StateDir, claimant: str, *, release: bool = False) -> None:
        name = self.route_id + '.claim.json'
        claim: Row = dict(schema_version=1, route_id=self.route_id, completion_receipt_sha256=self.digest,
                          claimant_id=claimant, state='released' if release else 'claimed')
        with store.lock('completions.lock'):
            raw = store.read(name, 'completions')
            if raw is None and not release:
                store.create(name, tier_receipt.serialise(claim)[0], 'completions')
                return
            try:
                previous = json.loads(raw) if isinstance(raw, bytes) else None
                if (not isinstance(previous, dict) or previous.keys() != claim.keys()
                        or type(previous['schema_version']) is not int or previous['schema_version'] != 1
                        or previous['route_id'] != self.route_id or previous['completion_receipt_sha256'] != self.digest
                        or not isinstance(previous['claimant_id'], str)
                        or public_id(previous['claimant_id']) == '[redacted]'
                        or previous['state'] not in ('released', 'claimed')
                        or release and (previous['claimant_id'] != claimant or previous['state'] != 'claimed')):
                    raise ValueError
            except (ValueError, RecursionError):
                raise runners.RunnerRefused('completion-record-invalid') from None
            if not release and previous['state'] == 'claimed':
                raise runners.RunnerRefused('continuation-claimed')
            store.replace(name, tier_receipt.serialise(claim)[0], 'completions')


def _bind(options: Options, store: StateDir, policy: TierPolicy, prompt: bytes, schema_hash: str | None
          ) -> Continuation:
    assert options.after is not None and options.after_completion is not None
    route, route_hash = _input(options.after)
    completion, digest = _input(options.after_completion)
    try:
        if (not isinstance(route, dict) or route['schema_version'] != 2 or route['kind'] != 'tier-route'
                or route['mode'] != 'run' or route['outcome'] != 'decided'
                or not re.fullmatch('[0-9a-f]{32}', route['route_id']) or route['selected']['launch'] != 'harness'
                or route['sandbox'] not in ('workspace-write', 'read-only')):
            raise ValueError
        index = route['selected']['index']
        if (type(index) is not int or not 0 <= index < len(route['chain'])
                or route['selected']['destination'] != route['chain'][index]['destination']):
            raise ValueError
        selected = route['selected']
        cooldown._key(selected['destination'])
        if (not all(isinstance(selected[key], str) for key in ('model', 'effort'))
                or datetime.fromisoformat(route['finished_at']).utcoffset() is None
                or type(route['validation']['json_output']) is not bool):
            raise ValueError
        frozen_schema = route['validation']['schema_sha256']
        if frozen_schema is not None and not re.fullmatch('[0-9a-f]{64}', frozen_schema):
            raise ValueError
        store_hash = route['store']['state_dir_sha256']
        if not re.fullmatch('[0-9a-f]{64}', store_hash):
            raise ValueError
    except (TypeError, ValueError, KeyError, IndexError):
        raise runners.RunnerRefused('invalid-route-receipt') from None
    if (not isinstance(completion, dict) or completion.get('route_id') != route['route_id']
            or completion.get('route_receipt_sha256') != route_hash):
        raise runners.RunnerRefused('completion-mismatch')
    if store_hash != store.state_dir_sha256:
        raise runners.RunnerRefused('state-dir-mismatch')
    from . import tier_complete

    record = tier_complete.read_record(store, route)
    if record is None or record['state'] != 'published':
        raise runners.RunnerRefused('completion-not-published')
    if record['route_receipt_sha256'] != route_hash or record['receipt_sha256'] != digest:
        raise runners.RunnerRefused('completion-mismatch')
    if not record['receipt']['retry_permitted']:
        raise runners.RunnerRefused('retry-not-permitted')
    req = options.selectors
    frozen = dict(tier=public_id(req.tier), gate=public_id(req.gate) if req.gate else None, role=req.role,
                  effort_requested=req.effort, shape=req.shape,
                  sandbox=req.sandbox, data_class=public_id(req.data_class),
                  author_families=sorted(set(map(public_id, req.author_family))),
                  harness_offered=req.harness, harness_only=req.harness_only, exclude_runner=req.exclude_runner,
                  local_offered=req.local, wake_requested=req.wake, probe_run=options.probe_run,
                  workdir=str(options.workdir),
                  validation=dict(json_output=options.json_output, schema_sha256=schema_hash),
                  prompt=dict(sha256=hashlib.sha256(prompt).hexdigest(), bytes=len(prompt)))
    if any(key not in route or route[key] != value for key, value in frozen.items()):
        raise runners.RunnerRefused('request-mismatch')
    previous = route.get('policy')
    if (not isinstance(previous, dict) or previous.get('sha256') != policy.sha256
            or previous.get('source') != policy.source):
        raise runners.RunnerRefused('policy-mismatch')
    return Continuation(route['route_id'], digest, index)


def can_release(outcome: str, attempts: Sequence[Row]) -> bool:
    if outcome in ('decided', 'interrupted'):
        return False
    for attempt in attempts:
        if attempt['launch'] == 'cli' and attempt['outcome'] == 'launch_failed':
            continue
        if attempt['launch'] != 'call' or attempt['outcome'] not in ('call_unavailable', 'rate_limit'):
            return False
        embedded = attempt['call_receipt']
        if not isinstance(embedded, dict) or not isinstance(embedded.get('attempts'), list):
            return False
        if any(row['call_ms'] is not None and row['status_code'] != 429 for row in embedded['attempts']):
            return False
    return True


@dataclass
class Execution:
    outcome: str = 'no_candidate'
    attempts: list[Row] = field(default_factory=list)
    last: runners.RunResult | None = None
    output: Row | None = None
    post_launch_failure: bool = False
    in_call: bool = False

    def mark_post_launch_failure(self) -> None:
        self.post_launch_failure = True

    def route_outcome(self, sandbox: str) -> str:
        outcome = cast(str, self.attempts[-1]['outcome'])
        if outcome in ('launch_failed', 'call_unavailable', 'rate_limit') or (
                outcome == 'usage_limit' and sandbox == 'read-only'):
            return 'exhausted'
        return outcome

    def call(self, walk: tier_walk._Walk, entry: CallEntry, index: int, selection: Row, req: TierRunRequest,
             members: runners.RunMembers, options: Options, schema: bytes | None, prompt: bytes,
             credentials: Callable[[ModelProfile, Target], str | None] | None, deadline: float | None,
             policy: TierPolicy, route_id: str) -> None:
        from . import execution

        assert walk.models is not None
        route = execution.route if deadline is None else partial(
            execution.route, deadline_s=max(1e-9, deadline - time.monotonic()))
        reply = None
        request = execution.TextRequest(prompt.decode())
        try:
            result = route(entry.task_class, request, allow=(entry.profile,),
                           data_class=walk.request.data_class, profiles=walk.models.values(),
                           connector=walk.connector, credentials=credentials, wake=walk.request.wake)
        except (execution.NoRouteCandidate, execution.RouteFailed) as exc:
            embedded: Row | None = exc.receipt
        except (ValueError, ConfigurationError):
            embedded = None
        else:
            embedded = result.receipt
            reply = result.output

        version_outcome = str(embedded['outcome']) if embedded is not None else 'config'
        outcome = {'ok': 'completed', 'no_candidate': 'call_unavailable', 'unavailable': 'call_unavailable',
                   'rejected': 'call_rejected', 'deadline': 'timeout', 'invalid_output': 'call_output_invalid',
                   'truncated': 'call_output_invalid', 'auth': 'call_failed', 'redirect': 'call_failed',
                   'malformed': 'call_failed', 'config': 'call_failed'}[version_outcome]
        row = tier_receipt.attempt_row(index=index, destination=entry.destination, launch='call',
                                       outcome=outcome, call_receipt=embedded)
        self.attempts.append(row)
        self.output = None
        if outcome == 'completed':
            assert isinstance(reply, str)
            try:
                data = reply.encode()
            except UnicodeEncodeError:
                data = b''
                published = False
            else:
                try:
                    with runners._capture_output(req, members) as (stream, publish):
                        stream.write(data)
                        stream.flush()
                        published = publish()
                except (OSError, runners.RunnerRefused, tier_receipt.ReceiptError):
                    published = False
            digest = tier_paths.output_digest(req.output, req.artifact_roots) if published else None
            verified = digest == (hashlib.sha256(data).hexdigest(), len(data))
            if verified:
                self.output = tier_receipt.output_block(_path(req.output), data)
            rows = _output_checks(verified and bool(data), data if verified else b'', options, schema)
            row['checks'] = [dict(id=c.check_id, status=c.status, detail=c.detail) for c in rows]
            if any(c.status != 'pass' for c in rows):
                outcome = 'check_failed'
        elif version_outcome == 'rejected' and embedded is not None:
            if any(r['status_code'] == 429 for r in cast(list[Row], embedded['attempts'])):
                outcome = 'rate_limit'
                now = time.time()
                until = cooldown.compute_until(now, walk.cache.entries.get(entry.destination), policy=policy)
                event = cooldown.try_record_event(req.state_dir, entry.destination, until, 'rate-limit', 'http-429',
                                                  route_id, now=now)
                walk.events.append(event)
                if event['action'] != 'refused':
                    walk.cache = cooldown.read_cache(req.state_dir)
        row['outcome'] = outcome
        self.outcome = 'config' if version_outcome == 'config' else self.route_outcome(req.sandbox)
        if outcome == 'completed':
            walk.selected = selection | dict(launch='call')
            walk.stop_reason = 'not reached: selected earlier'
        elif self.outcome != 'exhausted':
            walk.stop_reason = 'not reached: terminal earlier'

    def execute(self, walk: tier_walk._Walk, policy: TierPolicy, template: TierRunRequest,
                members: runners.RunMembers, options: Options, schema: bytes | None, route_id: str,
                adapters: Mapping[str, runners.Adapter], prompt: bytes = b'',
                credentials: Callable[[ModelProfile, Target], str | None] | None = None,
                deadline: float | None = None) -> None:
        for index, selection, skip, available, runner in walk.entries(policy):
            if not available.launch:
                walk.skips.append(skip | dict(reason=available.reason, detail=available.detail))
                continue
            if available.launch == 'harness':
                walk.selected = selection | dict(launch='harness')
                self.outcome = 'decided'
                self.output = None
                walk.stop_reason = 'not reached: decided earlier'
                continue
            entry = policy.tiers[walk.request.tier].chain[index]
            env: Mapping[str, str] = {}
            if isinstance(entry, AgentEntry):
                assert runner is not None
                env = child_env(runner)  # A fixed list of names, so no key of the caller is passed on.
                req = replace(template, attempt=len(self.attempts) + 1, destination=entry.destination,
                              model=entry.model, effort=cast(str, selection['effort']), service_tier=entry.service_tier,
                              budget_usd=entry.budget_usd)
                if runner == 'codex':
                    program = walk.programs[index]
                    argv = adapters[runner].argv(req)
                    if not contract.mcp_excluded(argv[0], argv, req.workdir, env, executable=program,
                                                 preexec_fn=runners._parent_hook()):
                        walk.skips.append(skip | dict(reason='availability: mcp servers not excluded', detail=None))
                        continue
                    if not contract.tool_host_ready(program, req.workdir, env, preexec_fn=runners._parent_hook()):
                        walk.skips.append(skip | dict(reason='availability: codex tool host unavailable', detail=None))
                        continue
            if self.attempts:
                for path in (template.log, template.output):
                    detail = tier_paths.archive_artifact(path, len(self.attempts), template.artifact_roots, members)
                    if detail:
                        walk.stop_detail = detail
                        walk.stop_reason = 'not reached: terminal earlier'
                        break
                    if path == template.output:
                        self.output = None
                if walk.stop_reason:
                    walk.skips.append(skip | dict(reason=walk.stop_reason, detail=walk.stop_detail))
                    continue
            if isinstance(entry, CallEntry):
                self.last = None  # The terminal call has no child exit code to publish.
                self.in_call = True
                try:
                    self.call(walk, entry, index, selection, template, members, options, schema, prompt, credentials,
                              deadline, policy, route_id)
                except KeyboardInterrupt:
                    if not self.attempts or self.attempts[-1]['index'] != index:
                        self.attempts.append(tier_receipt.attempt_row(index=index, destination=entry.destination,
                                                                    launch='call', outcome='interrupted'))
                    self.attempts[-1]['outcome'] = self.outcome = 'interrupted'
                    walk.selected = None
                    walk.stop_reason = 'not reached: terminal earlier'
                self.in_call = False
                continue
            assert isinstance(entry, AgentEntry) and runner is not None
            try:
                result = runners.launch(req, adapter=adapters[runner], members=members, env=env, stderr=sys.stderr,
                                        checked_executable=partial(str, program) if runner == 'codex' else None,
                                        on_unreported_start=self.mark_post_launch_failure)
            except runners.RunInterrupted as exc:
                result = exc.result
            except BaseException as exc:
                failed = getattr(exc, 'run_result', None)
                if isinstance(failed, runners.RunResult):
                    self.last = failed
                    row = failed.attempt_row(index, req.destination)
                elif self.post_launch_failure:
                    self.last = None
                    row = tier_receipt.attempt_row(index=index, destination=req.destination, launch='cli',
                                                   outcome='runner_failed')
                else:
                    raise
                row['cli_version'] = walk.versions[index]
                if runner == 'claude':
                    row['checks'] = _claude_evidence(row['cli_version'])
                self.attempts.append(row)
                self.output = None
                self.post_launch_failure = True
                self.outcome = 'runner_failed'
                walk.stop_reason = 'not reached: terminal earlier'
                continue
            self.last = result
            # An exited child needs verified checks before the attempt can be marked completed.
            outcome = 'check_failed' if result.outcome == 'exited' else result.outcome
            row = result.attempt_row(index, req.destination, outcome=outcome)
            row['cli_version'] = walk.versions[index]
            self.attempts.append(row)
            self.output = None
            if result.output_sha256:
                self.output = dict(path=_path(req.output), sha256=result.output_sha256, bytes=result.output_bytes)
            _checked(req, result, row, options, schema, runner)
            self.outcome = self.route_outcome(req.sandbox)
            if row['outcome'] == 'usage_limit':
                now = time.time()
                until = cooldown.compute_until(now, walk.cache.entries.get(entry.destination), policy=policy)
                source = 'pattern:' + adapters[runner].name
                event = cooldown.try_record_event(req.state_dir, entry.destination, until, 'usage-limit', source,
                                                  route_id, now=now)
                walk.events.append(event)
                row['usage_limit'] = dict(source=source, until=until)
                if event['action'] != 'refused':
                    walk.cache = cooldown.read_cache(req.state_dir)
            if self.outcome == 'completed':
                walk.selected = selection | dict(launch='cli')
                walk.stop_reason = 'not reached: selected earlier'
            elif self.outcome != 'exhausted':
                walk.stop_reason = 'not reached: terminal earlier'


def command(args: Sequence[str], envelope: Row, *, adapters: Mapping[str, runners.Adapter] | None = None,
            lookup: Callable[[str], str | None] = shutil.which, base: TierPolicy | None = None,
            approvals: Approvals | None = None, home: Path | None = None,
            profiles: Iterable[ModelProfile] | None = None,
            connector: Connector | None = None, credentials: Callable[[ModelProfile, Target], str | None] | None = None
            ) -> int:
    from .connector import EndpointConnector

    options = parse(args)
    req = options.selectors
    started = datetime.now(UTC)
    tick = time.monotonic_ns()
    if req.local and not req.wake:
        os.environ['MODELROUTER_WAKE'] = 'off'
    deadline = None if options.timeout is None else tick / 1e9 + options.timeout
    registry = runners.ADAPTERS if adapters is None else adapters
    policy = base or packaged_tier_policy()
    override = getenv('TIER_POLICY')
    store = None
    approval = Approvals(False, None, False, None, 'injected' if approvals or home else 'trusted-path')
    route_id = secrets.token_hex(16)
    constraints: list[Row] = []
    chain: list[Row] = []
    run = Execution()
    walk = None
    schema = None
    schema_hash = None
    continuation = None
    release = False
    prompt = b''
    error = None
    timeout = options.timeout
    try:
        if override:
            policy = load_tier_policy(override, base=policy)
        if req.tier in policy.tiers:
            chain = tier_receipt.chain_rows(policy, req.tier)
        evaluation = evaluate_constraints(policy, req.tier, gate=req.gate, shape=req.shape, effort=req.effort,
                                          data_class=req.data_class, author_family=req.author_family, request_only=True)
        constraints.extend(tier_receipt.constraint_rows(evaluation))
        store = resolve_state_dir()
        owner_home = home or approval_store.account_home()
        template = TierRunRequest(id=options.id, destination='', model='', effort='', workdir=options.workdir,
                                  sandbox=req.sandbox, artifact_roots=req.artifact_roots,
                                  prompt_file=options.prompt,
                                  output=options.output, exit_file=options.exit_file, log=options.log,
                                  state_dir=store, approvals_dir=approval_store.approvals_path(owner_home).parent,
                                  receipt=options.receipt, schema=options.schema, chain_length=len(chain),
                                  after=options.after, after_completion=options.after_completion,
                                  lifecycle=options.lifecycle, timeout=options.timeout,
                                  policy_override=Path(override) if override else None)
        timeout = template.effective_timeout
        members = tier_paths.runner_paths(template, owner_home)
        exit_path = options.exit_file.parent.resolve(strict=True) / options.exit_file.name
        if exit_path not in members:
            raise runners.RunnerRefused('path-changed')
        with tier_paths.receipt_parent(options.receipt, req.artifact_roots):
            tier_receipt.preflight_receipt(options.receipt)
        if options.schema:
            schema = _schema_bytes(options.schema, members)
            schema_hash = hashlib.sha256(schema).hexdigest()
            checks.check_schema(b'', schema)
        prompt = runners._prompt(options.prompt, members.prompt_identity)
        if req.local:
            try:
                prompt.decode()
            except UnicodeDecodeError:
                raise runners.RunnerRefused('invalid-prompt') from None
        approval = replace(approvals, source='injected') if approvals else approval_store.read_approvals(home=home)
        if options.after is not None:
            continuation = _bind(options, store, policy, prompt, schema_hash)
        walk = tier_walk._Walk(req, approval, cooldown.read_cache(store), lookup,
                               connector if connector is not None else EndpointConnector(), profiles,
                               constraints, adapters=registry, log=options.log)
        if continuation:
            walk.prior_index = continuation.index
            if req.sandbox == 'workspace-write':
                continuation.update_claim(store, options.id)
        try:
            run.execute(walk, policy, template, members, options, schema, route_id, registry,
                        prompt, credentials, deadline)
            release = bool(continuation and req.sandbox == 'workspace-write' and can_release(run.outcome, run.attempts))
        except (KeyboardInterrupt, Exception) as exc:
            if run.in_call or not run.attempts:
                raise
            if isinstance(exc, KeyboardInterrupt):
                run.outcome = 'interrupted'
                walk.selected = None
            else:
                run.outcome = run.route_outcome(req.sandbox)
                error = dict(code='post-launch-failure', message='route execution failed after launch')
            covered = {row['index'] for row in (*run.attempts, *walk.skips)}
            for entry in chain:
                if entry['index'] not in covered:
                    walk.skips.append(dict(index=entry['index'], destination=entry['destination'],
                                           reason='not reached: terminal earlier', detail=None, until=None))
    except (ConfigurationError, ValueError, OSError) as exc:
        if run.in_call:
            raise RuntimeError('call execution failed') from None
        if isinstance(exc, ConstraintRefused):
            constraints.append(tier_receipt.refused_constraint_row(exc))
        code = exc.code if isinstance(exc, (runners.RunnerRefused, tier_receipt.ReceiptError)) else 'config'
        error = dict(code=code, message='configuration refused')
        run.outcome = 'config'
        walk = None
    if walk and run.outcome == 'config':
        error = dict(code='config', message='call configuration refused')
    if run.post_launch_failure:
        error = dict(code='post-launch-failure', message='route execution failed after launch')
    last = run.last
    exit_code = _CODES[run.outcome]
    if run.outcome != 'decided' and walk is not None and last and last.exit_code is not None:
        try:
            tier_paths.write_exit_file(exit_path, last.exit_code, roots=req.artifact_roots, members=members)
        except KeyboardInterrupt:
            run.outcome = 'interrupted'
            walk.selected = None
            exit_code = 130
            error = dict(code='exit-file-unwritable', message='could not publish exit file')
        except (ConfigurationError, OSError):
            error = dict(code='exit-file-unwritable', message='could not publish exit file')
            if run.outcome != 'interrupted':
                exit_code = 1
    route = tier_receipt.build_route(
        route_id=route_id, mode='run', id=options.id, tier=public_id(req.tier), data_class=public_id(req.data_class),
        policy=policy, approvals=approval, state_dir=store, chain=chain, constraints=constraints, prompt=prompt,
        gate=public_id(req.gate) if req.gate else None, role=req.role, sandbox=req.sandbox, shape=req.shape,
        effort_requested=req.effort, author_families=map(public_id, req.author_family), probe_run=options.probe_run,
        harness_offered=req.harness, harness_only=req.harness_only, exclude_runner=req.exclude_runner,
        local_offered=req.local, wake_requested=req.wake,
        sandbox_enforced_by='caller' if run.outcome == 'decided' else 'runner',
        lifecycle=options.lifecycle, timeout_s=timeout, workdir=_path(options.workdir),
        artifact_roots=[_path(p) for p in req.artifact_roots], output_path=_path(options.output),
        log=_path(options.log),
        exit_file=_path(options.exit_file), json_output=options.json_output,
        schema_sha256=schema_hash, after_route_id=continuation.route_id if continuation else None,
        after_completion_sha256=continuation.digest if continuation else None,
        outcome=run.outcome, failure_stage=('attempt' if walk else 'pre-chain') if run.outcome == 'config' else None,
        selected=walk.selected if walk else None,
        skips=walk.skips if walk else (), cooldown_events=walk.events if walk else (), attempts=run.attempts,
        output=run.output, started_at=started, finished_at=datetime.now(UTC),
        elapsed_ms=(time.monotonic_ns() - tick) // 1_000_000)
    if last is not None:
        route['prompt'] = dict(sha256=last.prompt_sha256, bytes=last.prompt_bytes)
    published: str | None = None
    if walk is not None:
        try:
            try:
                with tier_paths.receipt_parent(options.receipt, req.artifact_roots) as parent:
                    tier_receipt.write_receipt(options.receipt, route, members=members, parent_fd=parent)
                published = _path(options.receipt)
            except (tier_receipt.ReceiptError, OSError):
                assert store is not None
                error = dict(code='receipt-displaced', message='could not publish receipt')
                exit_code = 1
                with suppress(StateRefused, tier_receipt.ReceiptError, OSError):
                    published = str(tier_receipt.write_default_receipt(store, route))
        except KeyboardInterrupt:
            published = None
            error = dict(code='receipt-displaced', message='could not publish receipt')
            exit_code = 130
    if run.outcome == 'no_candidate' and error is None:
        error = dict(code='no-candidate', message='no eligible candidate')
    envelope.update(receipt=route, receipt_sha256=tier_receipt.serialise(route)[1], outcome=run.outcome,
                    receipt_path=published, output=run.output, selected=route['selected'],
                    check_line=run.attempts[-1]['check_line'] if run.attempts and run.outcome != 'decided' else None,
                    error=error)
    if run.outcome == 'decided' and exit_code == 10:
        assert walk is not None and walk.selected is not None
        envelope['next'] = dict(action='launch-harness', model=walk.selected['model'],
                                effort=walk.selected['effort'], route_id=route_id)
    if release:
        assert continuation is not None and store is not None
        with suppress(StateRefused, runners.RunnerRefused):
            continuation.update_claim(store, options.id, release=True)
    return exit_code
