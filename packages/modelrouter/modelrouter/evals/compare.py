"""Pure comparisons of two bounded, recorded evaluation runs."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from os import PathLike
from pathlib import Path
from typing import Any

from modelrouter.evals.manifest import canonical_json, schema_major
from modelrouter.evals.model import CaseResult, EvalConfigError, timing_summary
from modelrouter.evals.report import LATENCY_WINDOWS, TIMING_LABEL, _case_result, _nearest_rank, _read_run_source
from modelrouter.evals.security import DEFAULT_ALLOWED_ROOTS, validate_results_root


def _source(path: Path, root: Path) -> tuple[dict[str, Any], dict[str, list[CaseResult]]]:
    try:
        manifest, records = _read_run_source(path, root)
        if manifest['status'] in ('running', 'error') or manifest['suite'] is None:
            raise ValueError
        grouped: dict[str, list[CaseResult]] = defaultdict(list)
        seen = set()
        repeats = manifest['repeats']
        for record in records:
            result = _case_result(record)
            task, repeat = result.case.task_id, result.case.repeat
            if (task not in repeats or isinstance(repeat, bool) or not isinstance(repeat, int)
                    or not 1 <= repeat <= repeats[task] or result.case.id != f'{task}.{repeat}'
                    or result.verdict not in ('pass', 'fail', 'skipped', 'error')
                    or result.case.id in seen or result.case.suite_id != manifest['suite']['id']):
                raise ValueError
            seen.add(result.case.id)
            grouped[result.case.task_id].append(result)
        if manifest['status'] == 'completed' and seen != {
                f'{task}.{repeat}' for task, count in repeats.items() for repeat in range(1, count + 1)}:
            raise ValueError
        # Validate aggregate arithmetic before schema/mismatch checks, including non-finite inputs.
        for cases in grouped.values():
            canonical_json(_side(cases))
        return manifest, grouped
    except Exception:
        raise EvalConfigError('compare-source') from None


def _side(cases: Sequence[CaseResult]) -> dict[str, Any]:
    scores = [c.score.value for c in cases if c.score is not None and c.score.status == 'scored']
    times = sorted(c.latency_ms for c in cases if c.latency_ms is not None)
    verdicts = Counter(c.verdict for c in cases)
    streamed_n = sum(c.streamed is True for c in cases)
    timing = timing_summary(cases)
    return dict(cases_n=len(cases), verdicts={k: verdicts[k] for k in ('pass', 'fail', 'skipped', 'error')},
                mean_score=sum(scores) / len(scores) if scores else None,
                latency_ms=dict(p50=_nearest_rank(times, .5), p95=_nearest_rank(times, .95), n=len(times)),
                streamed_n=streamed_n,
                ttft={k: timing['ttft_' + k] for k in ('p50_ms', 'p95_ms', 'n', 'null_n')}
                if streamed_n else 'n/a (not streamed)')


def _delta(a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    def difference(x: Any, y: Any) -> Any:
        return y - x if x is not None and y is not None else None

    result = {'mean_score': difference(a['mean_score'], b['mean_score'])}
    for q in ('p50', 'p95'):
        result['latency_' + q + '_ms'] = difference(a['latency_ms'][q], b['latency_ms'][q])
        x, y = a['ttft'], b['ttft']
        result['ttft_' + q + '_ms'] = (difference(x[q + '_ms'], y[q + '_ms'])
                                     if isinstance(x, dict) and isinstance(y, dict) and x['n'] > 0 and y['n'] > 0
                                     else None)
    return result


def _meta(manifest: Mapping[str, Any]) -> dict[str, Any]:
    profile = manifest.get('profile') or {}
    return {**{k: manifest.get(k) for k in ('run_id', 'kind', 'status', 'aborted_reason', 'runner_schema_version')},
            'profile': {k: profile.get(k) for k in ('name', 'served_name', 'endpoint_label', 'backend')},
            'streaming': manifest.get('streaming')}


def compare_runs(run_a: Path, run_b: Path, *, results_root: Path, allow_mismatch: bool = False,
                 allowed_roots: tuple[str | PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS) -> dict[str, Any]:
    """Join recorded task ids, refusing incompatible evidence unless explicitly allowed."""
    try:
        root = validate_results_root(results_root, allowed_roots=allowed_roots)
    except (EvalConfigError, OSError, ValueError):
        raise EvalConfigError('results-root') from None
    a, cases_a = _source(run_a, root)
    b, cases_b = _source(run_b, root)
    if schema_major(a['runner_schema_version']) != schema_major(b['runner_schema_version']):
        raise EvalConfigError('compare-schema')
    sa, sb = a['suite'], b['suite']
    if sa['suite_toml_sha256'] != sb['suite_toml_sha256']:
        raise EvalConfigError('compare-suite')
    joined = sorted(cases_a.keys() & cases_b.keys())
    mismatches: list[dict[str, Any]] = []
    if any(sa[k] != sb[k] for k in ('fixture_index_sha256', 'fixture_sha256')):
        mismatches.append(dict(kind='fixture', task_id=None))
    for task in joined:
        if (task not in a['sampling'] or task not in b['sampling']
                or a['sampling'][task] != b['sampling'][task]):
            mismatches.append(dict(kind='sampling', task_id=task))
        if sa['prompt_sha256'].get(task) != sb['prompt_sha256'].get(task):
            mismatches.append(dict(kind='prompt', task_id=task))
    mismatches.sort(key=lambda m: (m['kind'], m['task_id'] is not None, m['task_id'] or ''))
    if mismatches and not allow_mismatch:
        raise EvalConfigError('compare-mismatch:' + ','.join(sorted({m['kind'] for m in mismatches})))
    try:
        tasks = {}
        streaming_differs = (a.get('streaming') is not None and b.get('streaming') is not None
                             and a['streaming']['requested'] != b['streaming']['requested'])
        for task in joined:
            left, right = _side(cases_a[task]), _side(cases_b[task])
            tasks[task] = dict(a=left, b=right, delta=_delta(left, right))
            streaming_differs |= (left['streamed_n'] > 0) != (right['streamed_n'] > 0)
        result = dict(compare_schema_version='1.0', timing_label=TIMING_LABEL, latency_windows=dict(LATENCY_WINDOWS),
                      runs=dict(a=_meta(a), b=_meta(b)),
                      suite={k: sa[k] for k in ('id', 'version', 'suite_toml_sha256')},
                      allow_mismatch=allow_mismatch, mismatches=mismatches,
                      unjoined=dict(a_only=sorted(cases_a.keys() - cases_b.keys()),
                                    b_only=sorted(cases_b.keys() - cases_a.keys())),
                      streaming_differs=streaming_differs, tasks=tasks)
        canonical_json(result)
        return result
    except EvalConfigError:
        raise
    except Exception:
        raise EvalConfigError('compare-source') from None


def render_markdown(comparison: Mapping[str, Any]) -> str:
    """Render deterministic, escaped metadata and side/delta rows."""
    def cell(value: object) -> str:
        return canonical_json(value).decode().replace('|', '&#124;').replace('<', '&lt;').replace('>', '&gt;')

    lines = ['# Evaluation comparison', '',
             f"Run A: {cell(comparison['runs']['a'])}", f"Run B: {cell(comparison['runs']['b'])}",
             f"Suite: {cell(comparison['suite'])}", f"Allow mismatch: {cell(comparison['allow_mismatch'])}",
             f"Mismatches: {cell(comparison['mismatches'])}",
             f"Streaming differs: {cell(comparison['streaming_differs'])}",
             f"Timing: {comparison['timing_label']}",
             *(f'{mode}: {window}' for mode, window in comparison['latency_windows'].items()),
             f"Unjoined: {cell(comparison['unjoined'])}", '', '| Task | Side | Values |', '| --- | --- | --- |']
    for task, row in sorted(comparison['tasks'].items()):
        for side in ('a', 'b', 'delta'):
            lines.append(f'| {cell(task)} | {side} | {cell(row[side])} |')
    return '\n'.join([*lines, ''])
