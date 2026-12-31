"""Run evidence and exclusive publication."""

import hashlib
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, NotRequired, TypedDict

from modelrouter import __version__

from .. import runners, tier_paths, tier_receipt
from ..tier_receipt import Row, _utc
from ..tier_run import _path
from .switches import ExplicitRequest, SwitchPlan

if TYPE_CHECKING:
    from ..contract import Admission


def config(tool: str, version: str | None, req: ExplicitRequest, plan: SwitchPlan, *,
           transport: str = 'cli', endpoint: Row | None = None, effort: str | None = None) -> Row:
    fields = dict(v=1, tool=tool, transport=transport, tool_version=version, model=req.model,
                  effort=req.effort if transport == 'cli' and tool != 'agy' else effort,
                  sandbox=req.sandbox, web=req.web, workdir_policy=req.workdir_policy, service_tier=req.service_tier,
                  blocked_tools=list(plan.blocked_tools),
                  # Keep the v1 request fingerprint stable across the Claude stream migration.
                  argv_template='claude-run/1' if tool == 'claude' and req.web == 'none' else plan.argv_template,
                  binding_sha256=plan.binding_sha256, endpoint=endpoint)
    return dict(fields=fields, sha256=hashlib.sha256(tier_receipt._canonical(fields)).hexdigest())


def record_admission(body: Row, admission: Admission) -> None:
    record: Row = dict(status=admission.status, level=admission.level, help_sha256=admission.help_sha256,
                       problems=admission.problems)
    if admission.status == 'admitted':
        record.update(admitted=admission.admitted, admissions_sha256=admission.admissions_sha256)
    if admission.version_row_sha256 is not None:
        record['version_row_sha256'] = admission.version_row_sha256
    body['tool_admission'] = record
    for item, kind in admission.problems:
        print(f'contract {item} {kind}', file=sys.stderr)


def report_warnings(body: Row, line: Row) -> None:
    admission = body.get('tool_admission')
    warnings = body.get('warnings', [])
    assert isinstance(warnings, list)
    if isinstance(admission, dict):
        codes = {'untested': 'tool-version-untested', 'admitted': 'contract-admitted-locally'}
        if code := codes.get(admission['status']):
            warnings = body['warnings'] = [code, *warnings]
    if warnings:
        line['warnings'] = warnings
        try:
            for warning in warnings:
                print(f'warning {warning}', file=sys.stderr)
        except BrokenPipeError:
            raise
        except (OSError, ValueError):
            pass


def events_path(log: Path) -> str:
    return _path(Path(str(log) + '.events'))


def new(run_id: str, started: datetime, req: ExplicitRequest, tool: str, classes: tuple[str, ...],
        plan: SwitchPlan, prompt: bytes, record: Path, *, wake: bool = False, child_process: bool = True) -> Row:
    data_class = classes[0] if len(classes) == 1 else None
    extra = dict(data_classes=list(classes)) if tool == 'http' or data_class is None else {}
    return dict(**extra, schema_version=1, kind='run', modelrouter_version=__version__, run_id=run_id, id=req.id,
                started_at=_utc(started), finished_at=None, elapsed_ms=None, tool=tool, model=req.model,
                effort=req.effort, destination=req.destination, tool_version=None, tool_version_after=None,
                config=None, data_class=data_class, sandbox=req.sandbox,
                switches=dict(web=req.web, blocked_tools=list(plan.blocked_tools), service_tier=req.service_tier,
                              wake=None if child_process else wake,
                              allowance_min={k: format(v, 'f') for k, v in req.allowance_min.items()}),
                lifecycle=req.lifecycle, timeout_s=req.effective_timeout, workdir=None,
                artifact_roots=[_path(p) for p in req.artifact_roots],
                prompt=dict(sha256=hashlib.sha256(prompt).hexdigest(), bytes=len(prompt)),
                paths=dict(output=_path(req.output), log=_path(req.log) if child_process else None,
                           exit_file=_path(req.exit_file) if child_process else None,
                           events=(events_path(req.log)
                                   if tool == 'agy' or (tool == 'claude' and req.web != 'none')
                                   or (tool == 'codex' and req.web == 'search') else None),
                           run_record=_path(record)), approval=None, approvals=None,
                launch=None, outcome='internal', refusal=None, error=None, checks=[], check_line=None,
                bwrap=None, tool_evidence=None, allowance=None, output=None, events=None)


def run_record(body: Row, receipt: Path, exit_file: Path | None) -> Row:
    fields = Path('/proc/self/stat').read_bytes().rsplit(b')', 1)[1].split()
    return dict(schema_version=1, kind='run-record', run_id=body['run_id'], id=body['id'],
                started_at=body['started_at'], receipt=_path(receipt),
                exit_file=_path(exit_file) if exit_file else None,
                supervisor=dict(pid=os.getpid(), start_ticks=int(fields[19]),
                                boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip()))


class Launch(TypedDict):
    transport: str
    argv: list[str] | None
    argv_sha256: str | None
    argv_template: str
    env_names: NotRequired[list[str]]
    pid: int | None
    exit_code: int | None
    signal: int | None
    started_at: str
    elapsed_ms: int
    call: Row | None
    tokens: NotRequired[dict[str, int | None] | None]
    transmissions: NotRequired[list[Row]]


def launch_block(transport: str, child: runners.RunResult, env: dict[str, str]) -> Launch:
    status = child.child_exit_code
    return Launch(transport=transport, argv=tier_receipt.redact_argv(child.argv), argv_sha256=tier_receipt.argv_sha256(
        child.argv), argv_template=child.argv_template, pid=child.pid, exit_code=child.exit_code,
        signal=-status if status is not None and status < 0 else None, started_at=_utc(child.started_at),
        elapsed_ms=child.elapsed_ms, call=None, env_names=sorted(env))


def publish(path: Path, body: Row, roots: tuple[Path, ...], members: frozenset[Path]) -> str:
    with tier_paths.receipt_parent(path, roots) as parent:
        tier_receipt.write_receipt(path, body, parent_fd=parent, members=members)
    return tier_receipt.serialise(body)[1]
