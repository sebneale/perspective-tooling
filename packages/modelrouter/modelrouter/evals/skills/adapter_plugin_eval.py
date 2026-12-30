"""Synthetic stored-result ingestion and bounded plugin launch.

Stored-result functions never resolve or launch an executable. Only launch_plugin_eval
launches, offline-tested with a fake CLI only. Every live run requires
MAINTAINER-GATE-P4-PLUGIN-EVAL-LIVE; the real result schema remains unvalidated (G-5).
"""
from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import pwd
import re
import shutil
import stat
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Literal, NoReturn, cast

from ..manifest import new_run_id
from ..model import JSON, CaseResult, EvalConfigError, Limits, Score, case_identity
from ..security import (
    CHILD_ENV_BASE,
    DEFAULT_ALLOWED_ROOTS,
    PathRefused,
    create_run_directory,
    protected_rule,
    read_validated,
    remove_work_tree,
    run_contained,
    validate_path,
    validate_results_root,
)
from .package import SkillPackage
from .scenarios import ScenarioSuite, load_scenarios, scenario_cases

SCHEMA_ID = 'synthetic-plugin-eval/1'
G5_LABEL = 'synthetic — real schema unvalidated (G-5)'
MAX_RESULT_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class PluginEvalProvenance:
    """Synthetic provenance.

    source_sha256 must be the digest read_plugin_eval_json returned for the same bytes.
    """

    schema: str
    plugin: str
    source_sha256: str
    label: str
    synthetic: bool = field(default=True, init=False)

    def __post_init__(self) -> None:
        if (
            self.schema != SCHEMA_ID or self.label != G5_LABEL
            or not isinstance(self.plugin, str) or not self.plugin.strip()
            or not isinstance(self.source_sha256, str)
            or re.fullmatch('[0-9a-f]{64}', self.source_sha256) is None
        ):
            raise EvalConfigError('invalid synthetic provenance')

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class PluginEvalIngest:
    results: tuple[CaseResult, ...]
    provenance: PluginEvalProvenance

    def to_dict(self) -> dict[str, object]:
        return {'results': [result.to_dict() for result in self.results], 'provenance': self.provenance.to_dict()}


def _constant(value: str) -> NoReturn:
    raise EvalConfigError('non-finite JSON constant')


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise EvalConfigError('duplicate JSON key')
        result[key] = value
    return result


def read_plugin_eval_json(
    path: str | os.PathLike[str], *,
    allowed_roots: Iterable[str | os.PathLike[str]] = DEFAULT_ALLOWED_ROOTS,
) -> tuple[dict[str, object], str]:
    """Read bounded strict JSON and hash the exact bytes, without schema validation."""
    validated = validate_path(path, allowed_roots=allowed_roots)
    try:
        info = os.lstat(path)
    except OSError:
        raise PathRefused('stat') from None
    if stat.S_ISLNK(info.st_mode):
        raise PathRefused('symlink')
    if (info.st_dev, info.st_ino) != (validated.device, validated.inode):
        raise PathRefused('inode-mismatch')
    raw = read_validated(validated, max_bytes=MAX_RESULT_BYTES)
    try:
        data: object = json.loads(raw.decode('utf-8'), parse_constant=_constant, object_pairs_hook=_pairs)
    except (UnicodeError, ValueError, RecursionError):
        raise EvalConfigError('invalid UTF-8 JSON') from None
    if not isinstance(data, dict):
        raise EvalConfigError('JSON object required')
    return data, hashlib.sha256(raw).hexdigest()


def _object(value: object, keys: set[str]) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or set(value) != keys:
        raise EvalConfigError('missing or unknown schema keys')
    return cast(Mapping[str, object], value)


def _string(value: object, *, nonempty: bool = False) -> str:
    if not isinstance(value, str) or (nonempty and not value.strip()):
        raise EvalConfigError('invalid string')
    return value


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise EvalConfigError('score outside [0, 1]')
    return float(value)


def _text_hash(value: object) -> str | None:
    if value is None:
        return None
    text = _string(value)
    try:
        return hashlib.sha256(text.encode('utf-8')).hexdigest()
    except UnicodeError:
        raise EvalConfigError('invalid UTF-8 text') from None


def ingest_plugin_eval(
    data: Mapping[str, object], suite: ScenarioSuite, *, source_sha256: str,
) -> PluginEvalIngest:
    """Convert the explicitly synthetic schema, preserving every declared scenario."""
    if not isinstance(data, Mapping) or data.get('schema') != SCHEMA_ID:
        raise EvalConfigError('unvalidated plugin eval schema')
    _object(data, {'schema', 'label', 'plugin', 'results'})
    if data['label'] != G5_LABEL:
        raise EvalConfigError('invalid synthetic label')
    if not isinstance(source_sha256, str) or re.fullmatch('[0-9a-f]{64}', source_sha256) is None:
        raise EvalConfigError('invalid source SHA-256')
    plugin = _string(data['plugin'], nonempty=True)
    entries = data['results']
    if not isinstance(entries, list):
        raise EvalConfigError('results must be a list')
    scenarios = {scenario.id: scenario for scenario in suite.scenarios}
    grouped: dict[str, dict[int, CaseResult]] = {key: {} for key in scenarios}
    for raw in entries:
        entry = _object(raw, {'scenario_id', 'run', 'status', 'score', 'graders', 'prompt', 'response', 'reason'})
        scenario_id = _string(entry['scenario_id'], nonempty=True)
        if scenario_id not in scenarios:
            raise EvalConfigError('unknown scenario')
        run = entry['run']
        if not isinstance(run, int) or isinstance(run, bool) or run < 1:
            raise EvalConfigError('invalid run')
        if run in grouped[scenario_id]:
            raise EvalConfigError('duplicate scenario/run')
        status = _string(entry['status'])
        if status not in ('passed', 'failed', 'skipped', 'error'):
            raise EvalConfigError('invalid status')
        reason = _string(entry['reason'], nonempty=status in ('skipped', 'error'))
        value = None if entry['score'] is None else _number(entry['score'])
        if (status in ('passed', 'failed')) != (value is not None):
            raise EvalConfigError('invalid status/score')
        raw_graders = entry['graders']
        if not isinstance(raw_graders, list):
            raise EvalConfigError('graders must be a list')
        graders: list[JSON] = []
        names: set[str] = set()
        for raw_grader in raw_graders:
            grader = _object(raw_grader, {'name', 'score', 'passed'})
            name = _string(grader['name'], nonempty=True)
            if name in names:
                raise EvalConfigError('duplicate grader name')
            names.add(name)
            passed = grader['passed']
            if not isinstance(passed, bool):
                raise EvalConfigError('invalid grader passed')
            graders.append({'name': name, 'score': _number(grader['score']), 'passed': passed})
        score = None if value is None else Score(
            value, label='plugin-eval', details={'graders': tuple(graders)}, deterministic=False,
        )
        verdict: Literal['pass', 'fail', 'skipped', 'error']
        if status == 'passed':
            verdict = 'pass'
        elif status == 'failed':
            verdict = 'fail'
        elif status == 'skipped':
            verdict = 'skipped'
        else:
            verdict = 'error'
        grouped[scenario_id][run] = CaseResult(
            case_identity(suite.id, scenario_id, run, scenarios[scenario_id].fixture), verdict, reason,
            output={
                'prompt_sha256': _text_hash(entry['prompt']),
                'response_sha256': _text_hash(entry['response']), 'label': G5_LABEL,
            },
            score=score, error=reason if status == 'error' else None,
        )
    results: list[CaseResult] = []
    for runs in grouped.values():
        if not runs:
            raise EvalConfigError('missing scenario results')
        ordered = sorted(runs)
        if ordered != list(range(1, len(runs) + 1)):
            raise EvalConfigError('scenario run gap')
        results.extend(runs[run] for run in ordered)
    return PluginEvalIngest(tuple(results), PluginEvalProvenance(SCHEMA_ID, plugin, source_sha256, G5_LABEL))


def live_skip_results(suite: ScenarioSuite, *, reason: str) -> tuple[CaseResult, ...]:
    """Label missing-CLI skips with the caller's reason, without resolving a CLI."""
    _string(reason, nonempty=True)
    return tuple(CaseResult(scenario_cases(suite, scenario)[0], 'skipped', reason) for scenario in suite.scenarios)


ALLOWED_FLAGS = frozenset({
    '--eval-dir', '--output-dir', '--json', '--report', '--no-publish', '--max-cost-usd',
    '-j', '--runs', '--threshold', '--mocks', '--trust-plugin',
})
DENIED_FLAGS = frozenset({'--allow-real-servers', '--allow-tools', '--scaffold', '--keep-temp', '--publish-report'})


@dataclass(frozen=True, slots=True)
class PluginLaunchConfig:
    results_root: Path
    suite_dir: Path
    audits_dir: Path
    opt_in_decision: Path | None
    key_env: str | None
    max_cost_usd: float | None
    retain: bool | None
    parallel: int = 1
    runs: int = 1
    threshold: float = 1.0
    executable: str = 'claude'
    search_path: str = CHILD_ENV_BASE['PATH']
    timeout_s: float = 60.0
    limits: Limits = Limits()
    allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS


@dataclass(frozen=True, slots=True)
class PluginLaunchOutcome:
    exit_code: int
    reason: str | None
    ingest: PluginEvalIngest | None
    skipped: tuple[CaseResult, ...]
    retained: Path | None
    decision_sha256: str | None
    run_id: str | None


def _finite(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def launch_plugin_eval(
    package: SkillPackage, suite: ScenarioSuite, config: PluginLaunchConfig, *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> PluginLaunchOutcome:
    """Launch only after ordered gates; live use needs MAINTAINER-GATE-P4-PLUGIN-EVAL-LIVE.

    CLI exit semantics are provisional until the G-15 live preflight.
    """
    decision_sha256: str | None = None
    run_id: str | None = None
    ingest: PluginEvalIngest | None = None
    retained: Path | None = None

    def outcome(code: int, reason: str | None, skipped: tuple[CaseResult, ...] = ()) -> PluginLaunchOutcome:
        return PluginLaunchOutcome(code, reason, ingest, skipped, retained, decision_sha256, run_id)

    try:
        root = validate_results_root(config.results_root, allowed_roots=config.allowed_roots)
    except EvalConfigError:
        return outcome(2, 'plugin-root')
    try:
        if load_scenarios(config.suite_dir, allowed_roots=config.allowed_roots) != suite:
            return outcome(2, 'plugin-suite')
    except (EvalConfigError, OSError, ValueError):
        return outcome(2, 'plugin-suite')
    try:
        if config.opt_in_decision is None:
            return outcome(3, 'plugin-opt-in')
        validate_path(config.audits_dir, allowed_roots=(config.audits_dir,), directory=True)
        raw = read_validated(validate_path(config.opt_in_decision, allowed_roots=(config.audits_dir,)))
        if re.search(r'\bMAINTAINER-GATE-P4-PLUGIN-EVAL-LIVE\b', raw.decode('utf-8')) is None:
            return outcome(3, 'plugin-opt-in')
        decision_sha256 = hashlib.sha256(raw).hexdigest()
    except (EvalConfigError, OSError, UnicodeError):
        return outcome(3, 'plugin-opt-in')
    key_env = config.key_env
    if (
        not isinstance(key_env, str) or re.fullmatch('[A-Z][A-Z0-9_]*', key_env) is None
        or key_env in {'PATH', 'HOME', 'LANG'} or key_env.startswith(('LD_', 'DYLD_'))
    ):
        return outcome(3, 'plugin-key')
    key = os.environ.get(key_env)
    if not key:
        return outcome(3, 'plugin-key')
    if not _finite(config.max_cost_usd) or config.max_cost_usd is None or config.max_cost_usd <= 0:
        return outcome(2, 'plugin-cost-cap-missing')
    if not isinstance(config.retain, bool):
        return outcome(2, 'plugin-retention')
    if (
        type(config.parallel) is not int or not 1 <= config.parallel <= 4
        or type(config.runs) is not int or config.runs < 1
        or not _finite(config.threshold) or not 0 <= config.threshold <= 1
        or not _finite(config.timeout_s) or config.timeout_s <= 0 or config.timeout_s > config.limits.wall_s
        or not isinstance(config.executable, str) or not config.executable
        or '/' in config.executable or '\0' in config.executable or config.executable in ('.', '..')
    ):
        return outcome(2, 'plugin-config')
    if not isinstance(config.search_path, str):
        return outcome(2, 'plugin-search-path')
    home = PurePosixPath(pwd.getpwuid(os.getuid()).pw_dir)
    for entry in config.search_path.split(':'):
        path = Path(entry)
        if (
            not entry or not path.is_absolute() or protected_rule(PurePosixPath(entry), home=home) is not None
            or any(os.path.lexists(parent / '.git') for parent in (path, *path.parents))
        ):
            return outcome(2, 'plugin-search-path')
    resolved = shutil.which(config.executable, path=config.search_path)
    if resolved is None:
        return outcome(2, 'plugin-cli-missing', live_skip_results(suite, reason=G5_LABEL + ': CLI unavailable'))

    run_id = new_run_id(clock())
    temporary = root / '.tmp'
    work = temporary / run_id
    try:
        temporary.mkdir(mode=0o700, exist_ok=True)
        info = temporary.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            return outcome(2, 'plugin-root')
        work.mkdir(mode=0o700, exist_ok=False)
    except OSError:
        return outcome(2, 'plugin-root')
    code = 2
    reason: str | None = 'plugin-launch'
    try:
        try:
            (work / 'plugin').mkdir(mode=0o700)
            for file in package.files:
                relative = PurePosixPath(file.path)
                if relative.is_absolute() or '..' in relative.parts:
                    raise PathRefused('relative-path-required')
                raw = read_validated(validate_path(package.root / file.path, allowed_roots=(package.root,)))
                if hashlib.sha256(raw).hexdigest() != file.sha256:
                    raise EvalConfigError('package digest mismatch')
                target = work / 'plugin' / file.path
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with target.open('xb') as stream:
                    stream.write(raw)
                target.chmod(0o700 if file.executable else 0o600)
        except (EvalConfigError, OSError):
            code, reason = 1, 'plugin-package'
        else:
            out = work / 'out'
            out.mkdir(mode=0o700)
            argv = [
                resolved, 'plugin', 'eval', str(work / 'plugin'), '--eval-dir', 'evals',
                '--output-dir', str(out), '--json', str(out / 'eval.json'), '--report', str(out / 'report.html'),
                '--no-publish', '--max-cost-usd', str(config.max_cost_usd), '-j', str(config.parallel),
                '--runs', str(config.runs), '--threshold', str(config.threshold), '--mocks', 'record',
            ]
            if suite.trusted:
                argv.append('--trust-plugin')
            flags = {token for token in argv if token.startswith('-')}
            assert flags <= ALLOWED_FLAGS and not flags & DENIED_FLAGS
            env = {'PATH': config.search_path, 'HOME': pwd.getpwuid(os.getuid()).pw_dir,
                   'LANG': 'C.UTF-8', key_env: key}
            result = run_contained(argv, cwd=work, limits=config.limits, timeout_s=config.timeout_s, env=env)
            if result.termination is not None or not result.reaped:
                code, reason = 2, 'plugin-launch'
            elif result.exit_code == 2:
                code, reason = 1, 'plugin-cost-cap'
            elif result.exit_code in (0, 1) and (out / 'eval.json').exists():
                try:
                    data, digest = read_plugin_eval_json(out / 'eval.json', allowed_roots=(work,))
                    ingest = ingest_plugin_eval(data, suite, source_sha256=digest)
                except EvalConfigError:
                    code, reason = 1, 'plugin-schema'
                else:
                    code = 0 if result.exit_code == 0 and all(r.verdict == 'pass' for r in ingest.results) else 1
                    reason = None
    except (OSError, EvalConfigError):
        code, reason = 2, 'plugin-launch'
    finally:
        try:
            if config.retain:
                try:
                    out_info = os.lstat(work / 'out')
                except FileNotFoundError:
                    pass
                else:
                    if not stat.S_ISDIR(out_info.st_mode) or out_info.st_uid != os.getuid():
                        raise PathRefused('retention-directory')
                    run_dir = create_run_directory(root, run_id, allowed_roots=config.allowed_roots)
                    try:
                        os.rename(work / 'out', run_dir / 'plugin')
                    except OSError:
                        try:
                            os.rmdir(run_dir)
                        except OSError:
                            pass
                        raise
                    retained = run_dir / 'plugin'
        except (OSError, PathRefused):
            code, reason = 1, 'plugin-cleanup'
        try:
            remove_work_tree(work)
            try:
                os.rmdir(temporary)
            except OSError as error:
                if error.errno != errno.ENOTEMPTY:
                    raise
        except (OSError, PathRefused):
            code, reason = 1, 'plugin-cleanup'
    return outcome(code, reason)
