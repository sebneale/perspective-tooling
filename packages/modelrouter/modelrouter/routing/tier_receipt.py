"""Schema v2 receipt construction and exclusive publication."""

import hashlib
import json
import os
import re
import secrets
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

from modelrouter._version import __version__
from modelrouter.exceptions import ConfigurationError

from . import cooldown
from ._ids import public_id, secret_shaped
from .approvals import Approvals
from .state import StateDir, StateExists
from .tiers import POLICY_SCHEMA_VERSION, AgentEntry, Constraint, ConstraintRefused, Evaluation, TierPolicy

MODES = frozenset(('explain', 'run'))
ROUTE_OUTCOMES = frozenset(('explained', 'decided', 'completed', 'no_candidate', 'config', 'check_failed',
                            'runner_failed', 'exhausted', 'usage_limit', 'timeout', 'interrupted',
                            'call_rejected', 'call_output_invalid', 'call_failed'))
FAILURE_STAGES = frozenset(('pre-chain', 'barrier', 'attempt', None))
SKIP_REASONS = frozenset((
    'constraint: family equals author', 'constraint: data class not local', 'constraint: remote not approved',
    'constraint: effort unsupported', 'constraint: shape', 'constraint: sandbox unsupported',
    'constraint: served model not packaged', 'availability: not installed', 'availability: version unknown',
    'availability: version not validated', 'availability: harness not offered', 'availability: cli launch excluded',
    'availability: mcp servers not excluded',
    'availability: codex tool host unavailable',
    'availability: runner excluded', 'availability: local not offered', 'availability: runner unverified',
    'availability: call not executable', 'availability: endpoint unhealthy', 'availability: model not served',
    'cooldown: active', 'prior: attempted', 'disabled: entry', 'not reached: selected earlier',
    'not reached: decided earlier', 'not reached: terminal earlier', 'not reached: barrier failed',
))
COOLDOWN_ACTIONS = frozenset(('hit', 'set', 'extended', 'unreadable', 'refused'))
CHECK_STATUSES = frozenset(('pass', 'fail', 'not_evaluated'))
ATTEMPT_OUTCOMES = frozenset(('launch_failed', 'completed', 'check_failed', 'usage_limit', 'runner_failed',
                              'timeout', 'interrupted', 'call_unavailable', 'rate_limit', 'call_rejected',
                              'call_output_invalid', 'call_failed'))
COMPLETION_STATUSES = frozenset(('completed', 'failed', 'usage-limit', 'abandoned'))
SANDBOX_ENFORCED_BY = frozenset(('runner', 'caller'))

type Row = dict[str, object]
type Rows = Sequence[Mapping[str, object]]


def _canonical(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
            + '\n').encode('utf-8')


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def serialise(receipt: Row) -> tuple[bytes, str]:
    data = _canonical(receipt)
    return data, _digest(data)


def redact_argv(argv: Sequence[str]) -> list[str]:
    return ['[redacted]' if secret_shaped(arg) else arg for arg in argv]


def argv_sha256(argv: Sequence[str]) -> str:
    return _digest(_canonical(redact_argv(argv)))


def policy_block(policy: TierPolicy) -> Row:
    return dict(source=policy.source, sha256=policy.sha256, schema_version=POLICY_SCHEMA_VERSION)


def chain_rows(policy: TierPolicy, tier: str) -> list[Row]:
    rows: list[Row] = []
    for index, entry in enumerate(policy.tiers[tier].chain):
        agent = entry if isinstance(entry, AgentEntry) else None
        rows.append(dict(index=index, kind=entry.kind, destination=entry.destination, family=entry.family,
                         runner=agent.runner if agent else None, model=agent.model if agent else None,
                         effort=agent.effort if agent else None, launch=list(agent.launch or ('cli',)) if agent else [],
                         locality='remote' if agent else 'local'))
    return rows


def _constraint_row(constraint: Constraint, refused: bool) -> Row:
    inputs = {k: list(v) if isinstance(v, tuple) else v for k, v in constraint.inputs.items()}
    for key in ('data_class', 'author_family'):
        value = inputs.get(key)
        if isinstance(value, str):
            inputs[key] = public_id(value)
        elif isinstance(value, list):
            inputs[key] = [public_id(member) for member in value]
    return dict(name=constraint.name, inputs=dict(inputs, index=constraint.entry_index),
                result='refused' if refused else 'applied')


def constraint_rows(evaluation: Evaluation) -> list[Row]:
    last = {c.entry_index: i for i, c in enumerate(evaluation.constraints)}
    rows = []
    for i, constraint in enumerate(evaluation.constraints):
        index = constraint.entry_index
        refused = (index is not None and i == last[index]
                   and (evaluation.chain[index].skip_reason or '').startswith('constraint:'))
        rows.append(_constraint_row(constraint, refused))
    return rows


def refused_constraint_row(error: ConstraintRefused) -> Row:
    return _constraint_row(error.constraint, True)


def store_block(state_dir: StateDir | None) -> Row | None:
    return None if state_dir is None else dict(state_dir_sha256=state_dir.state_dir_sha256)


def _utc(instant: datetime) -> str:
    if instant.utcoffset() is None:
        raise ValueError('timezone required')
    return instant.astimezone(UTC).isoformat().replace('+00:00', 'Z')


def output_block(path: str, data: bytes) -> Row:
    return dict(path=path, sha256=_digest(data), bytes=len(data))


def _fields(row: Mapping[str, object], names: str) -> Row:
    if row.keys() != set(names.split()):
        raise ValueError('unexpected receipt row fields')
    return dict(row)


def _checks(rows: Rows) -> list[Row]:
    result = [_fields(row, 'id status detail') for row in rows]
    if any(row['status'] not in CHECK_STATUSES for row in result):
        raise ValueError('check status')
    return result


def _events(rows: Rows) -> list[Row]:
    result = [_fields(row, 'destination action reason source until') for row in rows]
    unreadable = False
    for row in result:
        action = row['action']
        if not isinstance(action, str) or action not in COOLDOWN_ACTIONS:
            raise ValueError('cooldown action')
        if action == 'unreadable':
            if unreadable or any(row[k] is not None for k in ('destination', 'reason', 'source', 'until')):
                raise ValueError('invalid unreadable event')
            unreadable = True
        else:
            cooldown._key(row['destination'])
            cooldown._metadata(row['reason'], row['source'], None)
            cooldown._time(row['until'])
    return result


def _public_attempt(row: Mapping[str, object]) -> Row:
    result = _fields(row, 'index destination launch argv argv_sha256 argv_template cli_version pid started_at '
                     'elapsed_ms exit_code signal outcome usage_limit checks check_line bwrap call_receipt')
    if result['outcome'] not in ATTEMPT_OUTCOMES:
        raise ValueError('attempt outcome')
    argv = result['argv']
    if argv is not None:
        if not isinstance(argv, list) or not all(isinstance(arg, str) for arg in argv):
            raise ValueError('attempt argv')
        result['argv'] = redact_argv(argv)
        result['argv_sha256'] = _digest(_canonical(result['argv']))
    elif result['argv_sha256'] is not None:
        raise ValueError('unexpected argv digest')
    return result


def attempt_row(*, index: int, destination: str, launch: str, outcome: str, argv: Sequence[str] | None = None,
                argv_template: str | None = None, cli_version: str | None = None, pid: int | None = None,
                started_at: datetime | None = None, elapsed_ms: int | None = None, exit_code: int | None = None,
                signal: int | None = None, usage_limit: Row | None = None, checks: Rows = (),
                check_line: str | None = None, bwrap: int | None = None, call_receipt: Row | None = None) -> Row:
    if outcome not in ATTEMPT_OUTCOMES:
        raise ValueError('attempt outcome')
    return dict(index=index, destination=destination, launch=launch, outcome=outcome,
                argv=None if argv is None else redact_argv(argv),
                argv_sha256=None if argv is None else argv_sha256(argv),
                argv_template=argv_template, cli_version=cli_version, pid=pid,
                started_at=_utc(started_at) if started_at else None, elapsed_ms=elapsed_ms, exit_code=exit_code,
                signal=signal, usage_limit=usage_limit, checks=_checks(checks), check_line=check_line, bwrap=bwrap,
                call_receipt=call_receipt)


def build_route(*, id: str, mode: str, tier: str, policy: TierPolicy, approvals: Approvals,
                state_dir: StateDir | None, outcome: str, chain: Rows, prompt: bytes = b'',
                gate: str | None = None, role: str | None = None, effort_requested: str | None = None,
                shape: str = 'agent', sandbox: str = 'read-only', data_class: str = 'synthetic',
                author_families: Iterable[str] = (), harness_offered: bool = False, harness_only: bool = False,
                exclude_runner: str | None = None, local_offered: bool = False, wake_requested: bool = False,
                probe_run: bool = False, lifecycle: str | None = None, timeout_s: float | None = None,
                workdir: str | None = None, artifact_roots: Sequence[str] = (), after_route_id: str | None = None,
                after_completion_sha256: str | None = None, output_path: str | None = None, log: str | None = None,
                exit_file: str | None = None, json_output: bool = False, schema_sha256: str | None = None,
                constraints: Rows = (), skips: Rows = (), cooldown_events: Rows = (), attempts: Rows = (),
                selected: Row | None = None, failure_stage: str | None = None, output: Row | None = None,
                sandbox_enforced_by: str = 'runner', shadow: Row | None = None, started_at: datetime | None = None,
                finished_at: datetime | None = None, elapsed_ms: int = 0, deadline_ms: int | None = None,
                route_id: str | None = None, created_at: datetime | None = None) -> Row:
    """Assemble public metadata. Callers supply schema rows from evaluation, checks and attempts."""
    if mode not in MODES or outcome not in ROUTE_OUTCOMES or failure_stage not in FAILURE_STAGES:
        raise ValueError('route classification')
    if sandbox_enforced_by not in SANDBOX_ENFORCED_BY:
        raise ValueError('sandbox_enforced_by')
    if state_dir is None and (outcome, failure_stage) != ('config', 'pre-chain'):
        raise ValueError('missing store')
    route_id = secrets.token_hex(16) if route_id is None else route_id
    if not re.fullmatch('[0-9a-f]{32}', route_id):
        raise ValueError('route_id')
    created = created_at or datetime.now(UTC)
    chain_meta = [_fields(row, 'index kind destination runner model family effort launch locality') for row in chain]
    skip_meta = [_fields(row, 'index destination reason detail until') for row in skips]
    if any(row['reason'] not in SKIP_REASONS for row in skip_meta):
        raise ValueError('skip reason')
    if output is not None:
        output = _fields(output, 'path sha256 bytes')
    if selected is not None:
        selected = _fields(selected, 'index destination model effort launch')
    return dict(schema_version=2, kind='tier-route', modelrouter_version=__version__, route_id=route_id,
                id=public_id(id), mode=mode, tier=tier, policy=policy_block(policy), approvals=approvals.receipt(),
                store=store_block(state_dir), created_at=_utc(created), gate=gate,
                role=public_id(role) if role else role,
                effort_requested=effort_requested, shape=shape, sandbox=sandbox, data_class=data_class,
                author_families=sorted(set(author_families)), harness_offered=harness_offered,
                harness_only=harness_only,
                exclude_runner=exclude_runner, local_offered=local_offered, wake_requested=wake_requested,
                probe_run=probe_run, lifecycle=lifecycle, timeout_s=timeout_s, workdir=workdir,
                artifact_roots=list(artifact_roots), after_route_id=after_route_id,
                after_completion_sha256=after_completion_sha256, prompt=dict(sha256=_digest(prompt), bytes=len(prompt)),
                paths=dict(output=output_path, log=log, exit_file=exit_file),
                validation=dict(json_output=json_output, schema_sha256=schema_sha256), chain=chain_meta,
                constraints=[_fields(row, 'name inputs result') for row in constraints],
                skips=skip_meta, cooldown_events=_events(cooldown_events),
                attempts=[_public_attempt(row) for row in attempts], selected=selected, outcome=outcome,
                failure_stage=failure_stage,
                output=output, sandbox_enforced_by=sandbox_enforced_by, shadow=shadow,
                started_at=_utc(started_at or created), finished_at=_utc(finished_at or created),
                elapsed_ms=elapsed_ms, deadline_ms=deadline_ms)


def build_completion(*, route_id: str, route_receipt_sha256: str, status: str, agent_name: str | None,
                     agent_id: str | None,
                     observed_model: str | None, observed_effort: str | None, brief_sha256: str | None,
                     retry_permitted: bool, decided_at: datetime, completed_at: datetime | None = None,
                     output: Row | None = None, checks: Rows = (), cooldown_events: Rows = ()) -> Row:
    if status not in COMPLETION_STATUSES or not re.fullmatch('[0-9a-f]{32}', route_id):
        raise ValueError('completion classification')
    if status == 'completed' and (observed_model is None or observed_effort is None):
        raise ValueError('missing observed model or effort')
    if output is not None:
        output = _fields(output, 'path sha256 bytes')
    return dict(schema_version=2, kind='tier-completion', modelrouter_version=__version__, route_id=route_id,
                route_receipt_sha256=route_receipt_sha256, status=status,
                attested=dict(agent_name=public_id(agent_name) if agent_name is not None else None,
                              agent_id=public_id(agent_id) if agent_id is not None else None,
                              observed_model=public_id(observed_model) if observed_model else observed_model,
                              observed_effort=observed_effort, brief_sha256=brief_sha256),
                accepted=status == 'completed' and all(check['status'] == 'pass' for check in checks),
                retry_permitted=retry_permitted, output=output, checks=_checks(checks),
                cooldown_events=_events(cooldown_events),
                decided_at=_utc(decided_at), completed_at=_utc(completed_at or datetime.now(UTC)))


class ReceiptError(ConfigurationError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def preflight_receipt(path: Path) -> None:
    """Check the final directory entry without following it or creating a file."""
    if not path.is_absolute():
        raise ReceiptError('receipt-unwritable')
    try:
        path.lstat()
    except FileNotFoundError:
        if path.parent.is_dir() and os.access(path.parent, os.W_OK | os.X_OK):
            return
    except OSError:
        pass
    else:
        raise ReceiptError('receipt-exists')
    raise ReceiptError('receipt-unwritable')


def _remove_temporary(parent: int, name: str) -> None:
    try:
        os.unlink(name, dir_fd=parent)
    except OSError:
        pass  # Preserve the link operation's result.


def write_receipt(path: Path, receipt: Row, *, reserved: Path | None = None,
                  parent_fd: int | None = None, members: frozenset[Path] = frozenset(),
                  suffix_source: Callable[[], str] | None = None) -> None:
    """Publish once, excluding canonical preflight members from temporary names."""
    preflight_receipt(path)
    data, _ = serialise(receipt)
    if reserved is not None:
        members = members.union((reserved,))
    publish_bytes(path, data, '.tier-receipt-', members, suffix_source, parent_fd)


def temporary_name(directory: Path, prefix: str, excluded: frozenset[Path],
                   suffix_source: Callable[[], str] | None = None) -> str:
    while True:
        suffix = secrets.token_hex(16) if suffix_source is None else suffix_source()
        if '/' in suffix or '\x00' in suffix:
            raise ValueError('invalid temporary suffix')
        name = prefix + suffix
        if directory / name not in excluded:
            return name


def publish_bytes(path: Path, data: bytes, prefix: str, members: frozenset[Path],
                   suffix_source: Callable[[], str] | None, parent_fd: int | None, *,
                   marker: Callable[[int, str, int | None], None] | None = None,
                   failed: Callable[[str, int, str | None], None] | None = None) -> None:
    try:
        with ExitStack() as cleanup:
            if parent_fd is None:
                parent = os.open(path.parent, os.O_DIRECTORY | os.O_PATH)
                cleanup.callback(os.close, parent)
            else:
                parent = parent_fd
            directory = path.parent.resolve(strict=True)
            excluded = members.union((directory / path.name,))
            while True:
                tmp = temporary_name(directory, prefix, excluded, suffix_source)
                if marker:
                    marker(parent, tmp, None)
                try:
                    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=parent)
                    break
                except FileExistsError:
                    continue
                except OSError:
                    if failed:
                        failed('create', parent, None)
                    raise
            if marker is None:
                cleanup.callback(_remove_temporary, parent, tmp)
            with os.fdopen(fd, 'wb') as stream:
                if marker:
                    marker(parent, tmp, os.fstat(fd).st_ino)
                os.fchmod(fd, 0o600)
                stream.write(data)
                stream.flush()
                os.fsync(fd)
            try:
                os.link(tmp, path.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            except OSError as exc:
                if failed:
                    failed('link', parent, tmp)
                if isinstance(exc, FileExistsError):
                    raise ReceiptError('receipt-exists') from None
                raise
            if marker:
                try:
                    os.unlink(tmp, dir_fd=parent)
                except OSError:
                    raise ReceiptError('publication-uncertain') from None
    except OSError:
        raise ReceiptError('receipt-unwritable') from None


def write_default_receipt(state_dir: StateDir, receipt: Row) -> Path:
    created = receipt['created_at']
    route_id = receipt['route_id']
    if not isinstance(created, str) or not created.endswith('Z'):
        raise ValueError('created_at')
    if not isinstance(route_id, str) or not re.fullmatch('[0-9a-f]{32}', route_id):
        raise ValueError('route_id')
    day = datetime.fromisoformat(created).strftime('%Y%m%d')
    name = route_id + '.json'
    data, _ = serialise(receipt)
    try:
        state_dir.create(name, data, 'receipts', day)
    except StateExists:
        raise ReceiptError('receipt-exists') from None
    return state_dir.path / 'receipts' / day / name
