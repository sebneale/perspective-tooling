"""Public run-result projection and post-launch evidence."""

import json
import os
import re
from pathlib import Path
from typing import Protocol

from .. import checks, runners, tier_paths, tier_run, tier_walk
from .._ids import public_id
from ..tier_receipt import Row
from . import receipt
from .claude_events import ClaudeEvents
from .codex_events import CodexEvents
from .switches import ExplicitRequest

CODES = dict(completed=0, refused=2, launch_failed=3, runner_failed=3, usage_limit=3,
             busy=3, call_unavailable=3, call_failed=3, call_rejected=4, call_output_invalid=5,
             tool_violation=5, check_failed=5, interrupted=130, timeout=124, internal=1)


def empty(run_id: str) -> Row:
    return dict(schema=1, schema_version=1, kind='run-result', run_id=run_id, outcome='internal', exit_code=1,
                child_exit=None, refusal=None, tool=None, tool_version=None, model=None, effort=None,
                config_sha256=None, output=None, receipt=None, checks=None, allowance=None)


def render(line: Row, code: int) -> tuple[int, str]:
    line['exit_code'] = code
    return code, json.dumps(line, separators=(',', ':'), allow_nan=False)


def _safe(check: checks.Check, paths: tuple[Path, ...]) -> checks.Check:
    detail = check.detail
    for path in paths:
        if tier_walk._secret_path(path):
            detail = detail.replace(str(path), '[redacted]')
    if check.check_id == 'C8' and detail:
        detail = detail.partition(' not validated for this gate')[0] + ' differs from the probed version'
        version = detail.split()[1]
        if public_id(version) == '[redacted]':
            detail = detail.replace(version, '[redacted]', 1)
    return check._replace(detail=detail)


def output_check(verified: bool) -> tuple[Row, Row]:
    check = checks._check('G2', '' if verified else 'output file missing or empty')
    return (dict(id=check.check_id, status=check.status, detail=check.detail),
            dict(verdict='PASS' if verified else 'FAIL', failed=[] if verified else ['G2'], bwrap=None))


class EventReader(runners.Relay, Protocol):
    finished: bool
    archive_matches: bool
    overlong: bool
    answer: bytes | None

    @property
    def verdict(self) -> str: ...
    def evidence(self) -> Row: ...


def published_output_valid(req: ExplicitRequest, child: runners.RunResult,
                           events: EventReader | None) -> tuple[bytes, bool]:
    data = (tier_run._artifact_bytes(req.output, req.artifact_roots, digest=child.output_sha256)
            if child.output_sha256 else b'')
    valid = bool(data) and len(data) == child.output_bytes
    if events is not None and events.event_answer:
        valid = valid and events.answer == data
    return data, valid


def assess(tool: str, version: str, req: ExplicitRequest, child: runners.RunResult | None,
           body: Row, line: Row, *, events: EventReader | None = None,
           codex: CodexEvents | None = None) -> str:
    rows: list[Row] = []
    outcome = child.outcome if child else 'runner_failed'
    if child is not None and child.exit_code is not None:
        code = child.exit_code
        data, valid = published_output_valid(req, child, events)
        items = [checks.check_exit(code), checks._check('G2', '' if valid else 'output file missing or empty')]
        integrity = bool(child.output_sha256 and child.output_bytes and not valid)
        if events is not None:
            archived = events.keep_archive
            if events.finished and archived:
                items.append(checks._check('E1', '' if events.archive_matches else 'event archive digest mismatch'))
            if archived:
                items.append(checks._check('E2', 'event line exceeds 1 MiB' if events.overlong else ''))
            if isinstance(events, ClaudeEvents) and events.events_incomplete and events.verdict == 'clean':
                rows.append(dict(id='E3', status='not_evaluated', detail='events-incomplete'))
            else:
                items.append(checks._check('E3', '' if events.verdict == 'clean' else events.verdict))
            if archived:
                after = body.get('tool_version_after')
                changed = after is not None and after != version
                detail = 'version differs from preflight' if changed else ''
                items.append(checks._check('V1', 'version not observed' if after is None else detail))
                integrity |= changed
            integrity |= events.finished and (events.overlong or not events.archive_matches)
        if tool == 'codex':
            if codex is not None:
                sha = codex.digest.hexdigest()
                log_matches = tier_paths.output_digest(req.log, req.artifact_roots) == (sha, codex.size)
                log = tier_run._artifact_bytes(req.log, req.artifact_roots, digest=sha)
                log_matches &= len(log) == codex.size
                if codex.finished:
                    archive_error = '' if codex.archive_matches else 'event archive digest mismatch'
                    items.append(checks._check('E1', archive_error or ('' if codex.complete else 'incomplete stream')))
                items.append(checks._check('E4', '' if log_matches else 'event log digest mismatch'))
                if codex.complete and codex.archive_matches and log_matches:
                    body['events'] = dict(path=receipt.events_path(req.log), format='codex-web-log/1',
                                          sha256=sha, bytes=codex.size, count=codex.count, sealed=False,
                                          streams='stdout+stderr')
                else:
                    integrity = True
            else:
                log = tier_run._artifact_bytes(req.log, req.artifact_roots)
            lines = log.split(b'\n')
            end = next((i for i, line in enumerate(lines) if line == b'--------'), len(lines))
            header = re.search(rb'^OpenAI Codex v([0-9][^ \t\n]*)', b'\n'.join(lines[:end]), re.MULTILINE)
            banner = header[1].replace(b'\0', b'') if header else None
            gate = checks.check_codex(log, sandbox=req.sandbox, workdir=str(req.workdir), effort=req.effort,
                                      model=req.model, output=data, exit_file=str(code).encode(), validated=(version,),
                                      exact_banner=True, allow_web_search=req.web == 'search')
            paths = (req.workdir.resolve(), req.workdir, req.output, req.log)
            gate = checks._result([_safe(row, paths) for row in gate.checks], gate.bwrap)
            body.update(check_line=gate.line, bwrap=gate.bwrap)
            items.extend(gate.checks)
            if banner != os.fsencode(version):
                items.append(checks._check('V1', 'version differs from preflight'))
                # Without a banner the version is unobserved. A conflicting observed
                # version is an integrity failure even when the child failed.
                integrity = integrity or banner is not None
        rows.extend(dict(id=c.check_id, status=c.status, detail=c.detail) for c in items)
        if outcome not in ('timeout', 'interrupted', 'launch_failed'):
            if events is not None and events.verdict == 'violation':
                outcome = 'tool_violation'
            elif integrity:
                outcome = 'check_failed'
    if tool == 'claude':
        claude_rows = tier_run._claude_evidence(version)
        for row in claude_rows:
            if row['id'] == 'G5':
                row.update(status='pass', detail='')
        if isinstance(events, ClaudeEvents):
            if events.model_matches is not None or events.mismatch:
                details = {'hermeticity': events.hermeticity_problem or ''}
                if events.model_matches is None:
                    details['hermeticity'] = events.mismatch or 'type'
                else:
                    details['G6'] = '' if events.model_matches else 'model'
                for row in claude_rows:
                    if row['id'] in details:
                        detail = details[row['id']]
                        row.update(status='fail' if detail else 'pass', detail=detail)
                body['plugins'] = events.plugin_names
            if events.mismatch:
                body['error'] = dict(code='self-report-mismatch', field=events.mismatch)
                if outcome not in ('interrupted', 'timeout'):
                    outcome = 'check_failed'
        rows.extend(claude_rows)
        if events is None:
            body['tool_evidence'] = dict(method='argv', verdict='not_observed')
    failed = [row['id'] for row in rows if row['status'] == 'fail']
    if rows:
        line['checks'] = dict(verdict='FAIL' if failed else 'PASS', failed=failed, bwrap=body['bwrap'])
    body['checks'] = rows
    if outcome == 'exited':
        return 'check_failed' if failed else 'completed'
    return outcome
