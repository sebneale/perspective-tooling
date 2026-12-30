"""Deterministic summaries of bounded, validated run evidence."""
from __future__ import annotations

import math
import stat
import tomllib
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from os import PathLike
from pathlib import Path
from typing import Any

from modelrouter.evals.manifest import canonical_json, validate_manifest
from modelrouter.evals.model import Case, CaseResult, EvalConfigError, Score, Suite, timing_summary
from modelrouter.evals.runner import (
    RunConfig,
    _inputs,
    _object,
    _read,
    _ReplayLimits,
    _sha,
    _source_json,
    _source_read,
    _table,
)
from modelrouter.evals.security import DEFAULT_ALLOWED_ROOTS, suite_path, validate_path, validate_results_root
from modelrouter.evals.suite import load_suite

EXECUTED_CODE_CLAIM = (
    'containment of accidental leakage and runaway resource use, and best-effort evidence of file access '
    '— not prevention of hostile behaviour.'
)
SUBPROCESS_CODE_CLAIM = (
    'containment of accidental leakage and runaway resource use '
    '— not prevention of hostile behaviour.'
)


TIMING_LABEL = 'end-to-end TTFT, runner clock; includes rendering, connection, prefill and queueing'
LATENCY_WINDOWS = {
    'streamed': 'runner clock, per attempt: from immediately before the first stream iteration '
                'to finish or raise',
    'non_streamed': 'runner clock, per case: from case start to result, including retries, '
                    'retry delays and scoring',
}


def _case_result(record: Mapping[str, Any]) -> CaseResult:
    score = record.get('score')
    return CaseResult(case=Case(**record['case']), verdict=record['verdict'],
                      reason=record['reason'], latency_ms=record.get('latency_ms'),
                      score=Score(**score) if score is not None else None,
                      **{key: record[key] for key in (
                          'streamed', 'ttft_ms', 'ttft_reason', 'ttfr_ms',
                          'n_text_deltas', 'n_reasoning_deltas') if key in record})


def _nearest_rank(values: Sequence[float], q: float) -> float | None:
    return values[math.ceil(q * len(values)) - 1] if values else None


def build_report(manifest: Mapping[str, Any], records: Sequence[Mapping[str, Any]], suite: Suite,
                 *, threshold: float) -> dict[str, Any]:
    """Project only report fields; never copy responses or score details."""
    if isinstance(threshold, bool) or not 0 <= threshold <= 1:
        raise EvalConfigError('threshold')
    if manifest['status'] != 'error':
        expected = {f'{task.id}.{i}': (task.id, i, task.fixture)
                    for task in suite.tasks for i in range(1, task.repeats + 1)}
        seen: set[str] = set()
        for record in records:
            case = record['case']
            identifier = case['id']
            if (identifier in seen or identifier not in expected
                    or isinstance(case['repeat'], bool) or not isinstance(case['repeat'], int)
                    or expected[identifier] != (case['task_id'], case['repeat'], case['fixture_id'])
                    or case['suite_id'] != suite.id or record['verdict'] not in ('pass', 'fail', 'skipped', 'error')):
                raise EvalConfigError('report-source')
            seen.add(identifier)
        if manifest['status'] == 'completed' and seen != set(expected):
            raise EvalConfigError('report-source')
    results = [_case_result(record) for record in records]
    table = _table(suite, results)
    sections: dict[str, dict[str, Any]] = {'deterministic': {}, 'judged': {}}
    for task in suite.tasks:
        kind = task.scorer.kind if task.scorer is not None else 'subprocess'
        cases = [c for c in results if c.case.task_id == task.id]
        values = [c.score.value for c in cases if c.score is not None and c.score.status == 'scored']
        times = sorted(c.latency_ms for c in cases if c.latency_ms is not None)
        statuses = Counter(c.score.status if c.score is not None else 'none' for c in cases)
        row = dict(asdict(table[task.id]), scorer=kind,
                   mean_score=sum(values) / len(values) if values else None,
                   score_status={s: statuses[s] for s in ('scored', 'skipped', 'error', 'none')},
                   reasons=dict(sorted(Counter(c.reason for c in cases if c.verdict != 'pass').items())),
                   latency_ms={'p50': _nearest_rank(times, .5),
                               'p95': _nearest_rank(times, .95),
                               'n': len(times), 'null_n': len(cases) - len(times)})
        row['timing'] = timing_summary(cases)
        by_mode = {}
        for mode, streamed in (('streamed', True), ('non_streamed', False)):
            latencies = sorted(c.latency_ms for c in cases
                               if c.latency_ms is not None and c.streamed is streamed)
            by_mode[mode] = dict(p50=_nearest_rank(latencies, .5),
                                 p95=_nearest_rank(latencies, .95),
                                 n=len(latencies))
        row['latency_ms_by_mode'] = by_mode
        row['latency_mode'] = {mode + '_n': values['n'] for mode, values in by_mode.items()}
        if kind == 'unit_tests':
            row['audit_overflow'] = sum(c.score is not None and c.score.details.get('audit_overflow') is True
                                        for c in cases)
        sections['judged' if kind == 'judge' else 'deterministic'][task.id] = row
    passed = (manifest['status'] != 'aborted' and not manifest.get('aborted_reason')
              and (manifest.get('source') or {}).get('status') != 'aborted' and all(
        t.rate >= threshold and not t.skipped and not t.errors for t in table.values() if t.gated))
    remote = manifest.get('remote')
    guard = ({'authority': 'CB-3', **{k: remote[k] for k in (
        'decision_sha256', 'max_requests', 'max_output_tokens', 'requests_used', 'output_tokens_used', 'cap_breached')}}
        if remote is not None else {'eligibility': 'none', 'model': None} if manifest.get('profile') is None
        else {'eligibility': 'CB-2', **{k: manifest['freeze'][k] for k in (
            'cb2_profile_eligible', 'task_class', 'agentic', 'synthetic_fixtures')}})
    profile = manifest.get('profile') or {}
    return dict(timing_label=TIMING_LABEL, latency_windows=dict(LATENCY_WINDOWS),
                report_schema_version='1.0', run_id=manifest['run_id'], kind=manifest['kind'],
                status=manifest['status'], aborted_reason=manifest.get('aborted_reason'),
                verdict=None if manifest['status'] == 'error' else 'PASS' if passed else 'FAIL',
                threshold=threshold, source=manifest.get('source'),
                profile={k: profile.get(k) for k in ('name', 'served_name', 'endpoint_label', 'backend')},
                suite={'id': suite.id, 'version': suite.version}, guard=guard, requests=manifest['requests'],
                executed_code_claim=EXECUTED_CODE_CLAIM if any(
                    t.scorer is not None and t.scorer.kind == 'unit_tests'
                    for t in suite.tasks) else SUBPROCESS_CODE_CLAIM if any(
                    t.kind == 'subprocess' for t in suite.tasks) else None,
                **sections)


def render_markdown(report: Mapping[str, Any]) -> str:
    """Render stable values with escaped table cells and explicit judge gating."""
    def cell(value: object) -> str:
        return canonical_json(value).decode().replace('|', '&#124;').replace('<', '&lt;').replace('>', '&gt;')

    lines = ['# Evaluation report', '', f"Verdict: {report['verdict']}",
             f"Threshold: {report['threshold']}", '', f"Guard: {cell(report['guard'])}", '']
    has_timing = any(row.get('timing', {}).get('ttft_n', 0)
                     + row.get('timing', {}).get('ttft_null_n', 0) > 0
                     or row.get('latency_mode', {}).get('streamed_n', 0) > 0
                     for key in ('deterministic', 'judged') for row in report[key].values())
    if has_timing:
        lines[-1:] = [f"Timing: {report['timing_label']}",
                      *(f'{mode}: {window}' for mode, window in report['latency_windows'].items()), '']
    if report['executed_code_claim'] is not None:
        lines.extend([report['executed_code_claim'], ''])
    for key in ('deterministic', 'judged'):
        lines.extend([f'## {key.title()}', '', '| Task | Gating | Values |', '| --- | --- | --- |'])
        for name, row in sorted(report[key].items()):
            gating = 'gating' if row['gated'] else 'non-gating'
            if not has_timing:
                row = {k: v for k, v in row.items() if k not in ('timing', 'latency_mode', 'latency_ms_by_mode')}
            lines.append(f'| {cell(name)} | {gating} | {cell(row)} |')
        lines.append('')
    return '\n'.join(lines)


def _validate_utf8(value: Any) -> None:
    """Reject unpaired surrogates anywhere in decoded JSON, including keys."""
    if isinstance(value, str):
        value.encode('utf-8')
    elif isinstance(value, dict):
        for key, item in value.items():
            _validate_utf8(key)
            _validate_utf8(item)
    elif isinstance(value, list):
        for item in value:
            _validate_utf8(item)


def _read_run_source(run_dir: Path, root: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not stat.S_ISDIR(run_dir.lstat().st_mode):
        raise ValueError
    resolved = validate_path(run_dir, allowed_roots=(root,), directory=True).path
    if resolved == root or resolved != run_dir:
        raise ValueError
    manifest = _source_json(_source_read(resolved / 'manifest.json', root))
    validate_manifest(manifest)
    if manifest['status'] == 'running':
        raise ValueError
    try:
        data = _source_read(resolved / 'cases.jsonl', root)
    except FileNotFoundError:
        if manifest['status'] != 'error':
            raise
        data = b''
    records = [_source_json(line) for line in data.splitlines()]
    _validate_utf8(records)
    return manifest, records


def read_report(run_dir: Path, *, suite_dir: Path, results_root: Path, threshold: float,
                allowed_roots: tuple[str | PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS) -> dict[str, Any]:
    """Read only manifest/cases from a run and bind the supplied suite's bytes."""
    if isinstance(threshold, bool) or not 0 <= threshold <= 1:
        raise EvalConfigError('threshold')
    try:
        root = validate_results_root(results_root, allowed_roots=allowed_roots)
    except (EvalConfigError, OSError, ValueError):
        raise EvalConfigError('results-root') from None
    try:
        manifest, records = _read_run_source(run_dir, root)
    except Exception:
        raise EvalConfigError('report-source') from None
    try:
        suite = load_suite(suite_dir, allowed_roots=allowed_roots)
        config = RunConfig(suite_dir, root, 'report', allowed_roots=allowed_roots)
        suite_bytes = _read(suite_dir / 'suite.toml', suite_dir)
        declared = tomllib.loads(suite_bytes.decode())
        inputs = _inputs(suite, config, _ReplayLimits())
        actual = dict(suite_toml_sha256=_sha(suite_bytes),
                      task_file_sha256=sorted(_sha(_read(suite_path(suite_dir, n), suite_dir))
                                              for n in declared['tasks']),
                      fixture_index_sha256=_sha(_read(suite_dir / 'fixtures.toml', suite_dir)),
                      fixture_sha256={f.id: f.sha256 for f in suite.fixtures},
                      prompt_sha256={k: _sha(v.prompt.encode()) for k, v in inputs.items()})
        recorded = _object(manifest['suite'])
        if any(recorded[k] != value for k, value in actual.items()):
            raise ValueError
    except Exception:
        raise EvalConfigError('suite-mismatch') from None
    try:
        report = build_report(manifest, records, suite, threshold=threshold)
        canonical_json(report)
        render_markdown(report)
        return report
    except Exception:
        raise EvalConfigError('report-source') from None
