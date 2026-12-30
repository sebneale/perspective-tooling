"""Phase 2 evaluation CLI: parsing, adapters and rule-only diagnostics."""
from __future__ import annotations

import argparse
import json
import os
import pwd
import sys
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any, Never

from modelrouter._protected import protected_rule
from modelrouter.evals.compare import compare_runs
from modelrouter.evals.compare import render_markdown as render_comparison
from modelrouter.evals.manifest import canonical_json
from modelrouter.evals.model import EvalConfigError
from modelrouter.evals.report import read_report, render_markdown
from modelrouter.evals.runner import (
    RunConfig,
    cleanup_aborted_work_trees,
    profile_target,
    read_suite_preflight,
    replay_run,
    rescore_run,
    run,
)
from modelrouter.evals.security import DEFAULT_ALLOWED_ROOTS, validate_results_root
from modelrouter.exceptions import ConfigurationError
from modelrouter.profiles import ModelProfile, load_profiles, resolve_profile
from modelrouter.profiles._verify import bootstrap_profile, verify_profile
from modelrouter.routing import TASK_CLASSES, Candidate, RoutingAdvice, advise, load_policy

ALLOWED_ROOTS = DEFAULT_ALLOWED_ROOTS


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        self.exit(2, 'error: arguments\n')


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog='python -m modelrouter.evals')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('run', 'verify', 'replay', 'rescore', 'compare', 'report'):
        command = commands.add_parser(name)
        if name == 'verify':
            command.add_argument('name')
            command.add_argument('--bootstrap', action='store_true')
            command.add_argument('--results-root', type=Path)
            continue
        if name == 'compare':
            command.add_argument('--results-root', type=Path, required=True)
            command.add_argument('--allow-mismatch', action='store_true')
            command.add_argument('--format', choices=('markdown', 'json'), default='markdown')
            command.add_argument('run_a', type=Path)
            command.add_argument('run_b', type=Path)
            continue
        command.add_argument('--suite', type=Path, required=True)
        command.add_argument('--results-root', type=Path, required=True)
        command.add_argument('--threshold', type=float, default=argparse.SUPPRESS)
        command.add_argument('--format', choices=('markdown', 'json'), default='markdown')
        if name == 'report':
            command.add_argument('run_dir', type=Path)
            continue
        command.add_argument('--profile', required=name != 'run')
        command.add_argument('--run-name', required=True)
        if name in ('replay', 'rescore'):
            command.add_argument('--source', type=Path, required=True)
            if name == 'rescore':
                command.add_argument('--execute', action='store_true', required=True)
            continue
        command.add_argument('--judge-profile')
        for option, kind in (('retries', int), ('parallel', int), ('case-timeout', float),
                             ('commit', str), ('hub', Path), ('recorded-decision', Path),
                             ('remote-decision', Path), ('max-remote-requests', int),
                             ('max-remote-output-tokens', int)):
            command.add_argument('--' + option, type=kind, default=argparse.SUPPRESS)
    command = commands.add_parser('route')
    command.add_argument('--task', required=True)
    command.add_argument('--data-class', required=True)
    command.add_argument('--results-root', type=Path, required=True)
    for option in ('suites-root', 'policy', 'profiles'):
        command.add_argument('--' + option, type=Path)
    command.add_argument('--context-needed', type=int)
    command.add_argument('--format', choices=('markdown', 'json'), default='markdown')
    return parser


def _routing_markdown(advice: RoutingAdvice) -> str:
    def cell(value: object) -> str:
        text = ('-' if value is None else str(value)).replace('\\', '\\\\').replace('|', '\\|')
        return text.replace('\n', ' ').replace('\r', ' ')

    def table(candidates: tuple[Candidate, ...]) -> list[str]:
        lines = ['| rank | profile | eligible | reasons | pass rate | agreement | p50 ms | p95 ms | runs |'
                 ' ttft p50 ms | ttft p95 ms | ttft n |',
                 '| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |']
        for candidate in sorted(candidates, key=lambda c: (c.rank if c.rank is not None else float('inf'), c.profile)):
            values = [cell(candidate.rank), cell(candidate.profile), str(candidate.eligible).lower(),
                      cell('; '.join(candidate.reasons) or '-')]
            for key in ('pass_rate', 'agreement', 'latency_p50_ms', 'latency_p95_ms', 'runs'):
                values.append('/'.join(cell(len(e.runs) if key == 'runs' else getattr(e, key))
                                       for e in candidate.evidence) or '-')
            values.extend(cell(value) for value in (candidate.pooled_ttft_p50_ms,
                                                    candidate.pooled_ttft_p95_ms, candidate.pooled_ttft_n))
            lines.append('| ' + ' | '.join(values) + ' |')
        return lines

    lines = [f'# Routing: {cell(advice.task_class)} / {cell(advice.data_class)}',
             'Recommended: ' + cell(advice.recommended or 'none'), '', *table(advice.candidates)]
    if advice.information_only:
        lines.extend(['', 'Information only', *table(advice.information_only)])
    lines.extend(['', 'Policy: ' + ', '.join(f'{key}={cell(advice.policy[key])}' for key in (
        'min_runs', 'min_agreement', 'max_evidence_age_days', 'pass_threshold', 'max_runs', 'source')),
        '', f'Timing: {advice.timing_label} (information only; not used for ranking)', advice.note])
    return '\n'.join(lines) + '\n'


def _route(args: argparse.Namespace) -> int:
    from modelrouter.evals.security import validate_suite_directory
    from modelrouter.routing.evidence import _root as evidence_root

    try:
        evidence_root(args.results_root, ALLOWED_ROOTS)
    except (ValueError, EvalConfigError, ConfigurationError):
        raise EvalConfigError('results-root') from None
    if args.suites_root is not None:
        try:
            if not args.suites_root.is_absolute():
                raise ValueError('suites-root')
            validate_suite_directory(args.suites_root)
        except (ValueError, EvalConfigError, ConfigurationError, OSError):
            raise EvalConfigError('suites-root') from None
    try:
        policy = load_policy(args.policy)
    except (ValueError, EvalConfigError, ConfigurationError, OSError, RecursionError) as exc:
        rules = {'policy', 'policy-path', 'min_runs', 'min_agreement', 'max_evidence_age_days', 'pass_threshold'}
        rules.update('tasks.' + task + '.' + key for task in TASK_CLASSES for key in (
            'modality', 'capabilities', 'data_classes', 'max_context_needed', 'suites'))
        raise EvalConfigError(str(exc) if str(exc) in rules else 'policy') from None
    try:
        if args.profiles is not None:
            home = PurePosixPath(pwd.getpwuid(os.getuid()).pw_dir)
            if (not args.profiles.is_absolute() or '~' in str(args.profiles)
                    or protected_rule(PurePosixPath(args.profiles), home=home)
                    or protected_rule(PurePosixPath(args.profiles.resolve(strict=True)), home=home)):
                raise EvalConfigError('profiles')
        profiles = load_profiles(args.profiles).values()
    except (ValueError, EvalConfigError, ConfigurationError, OSError, RecursionError, KeyError):
        raise EvalConfigError('profiles') from None
    try:
        advice = advise(args.task, data_class=args.data_class, results_root=args.results_root,
                        suites_root=args.suites_root, policy=policy, profiles=profiles,
                        context_needed=args.context_needed, allowed_roots=ALLOWED_ROOTS)
    except OSError:
        raise EvalConfigError('results-root') from None
    except (ValueError, EvalConfigError, ConfigurationError, RecursionError) as exc:
        reason = str(exc)
        raise EvalConfigError(reason if reason in ('task-class', 'context-needed', 'results-root', 'suites-root')
                              else 'suites-root') from None
    sys.stdout.write(canonical_json(advice.to_json()).decode() + '\n' if args.format == 'json'
                     else _routing_markdown(advice))
    return 0


def _profile(name: str, rule: str) -> ModelProfile:
    try:
        profile = resolve_profile(name)
        if profile.provenance.source == 'heuristic':
            raise ConfigurationError('unresolved')
        return profile
    except ConfigurationError:
        raise EvalConfigError(rule) from None


def _root(path: Path) -> None:
    try:
        validate_results_root(path, allowed_roots=ALLOWED_ROOTS)
    except (EvalConfigError, OSError, ValueError):
        raise EvalConfigError('results-root') from None


def _print_report(args: argparse.Namespace, directory: Path, threshold: float) -> dict[str, Any]:
    report = read_report(directory, suite_dir=args.suite, results_root=args.results_root,
                         threshold=threshold, allowed_roots=ALLOWED_ROOTS)
    sys.stdout.write((canonical_json(report).decode() + '\n') if args.format == 'json' else render_markdown(report))
    return report


def _verify(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.bootstrap != (args.results_root is not None):
        parser.error('bootstrap requires results-root')
    if args.bootstrap:
        _root(args.results_root)
    try:
        if not args.bootstrap:
            report = verify_profile(args.name)
            sys.stdout.write(report.to_json().decode())
            return 0 if report.ok else 1
        result = bootstrap_profile(args.name, results_root=args.results_root)
        sys.stdout.write(result.report.to_json().decode())
        if result.report_path is None or result.fragment_path is None:
            return 1
        for path in (result.report_path, result.fragment_path):
            print(path.relative_to(args.results_root.resolve()))
        return 0
    except ConfigurationError:
        raise EvalConfigError('bootstrap' if args.bootstrap else 'verify') from None


def main(argv: Sequence[str] | None = None) -> int:
    """Return runner exits unchanged; argparse handles malformed command lines."""
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == 'compare':
            comparison = compare_runs(args.run_a, args.run_b, results_root=args.results_root,
                                      allow_mismatch=args.allow_mismatch, allowed_roots=ALLOWED_ROOTS)
            sys.stdout.write(canonical_json(comparison).decode() + '\n' if args.format == 'json'
                             else render_comparison(comparison))
            return 0
        if args.command == 'route':
            return _route(args)
        if args.command == 'verify':
            return _verify(args, parser)
        threshold = getattr(args, 'threshold', 1.0)
        if args.command == 'report':
            report = _print_report(args, args.run_dir, threshold)
            return 0 if report['verdict'] == 'PASS' else 1
        if args.command == 'run':
            hub = getattr(args, 'hub', None)
            if (hub is not None and not hub.is_absolute()) or (hub is None and any(
                    hasattr(args, key) for key in ('recorded_decision', 'remote_decision'))):
                raise EvalConfigError('hub')
        profile = _profile(args.profile, 'profile') if args.profile is not None else None
        judge = _profile(args.judge_profile, 'judge-profile') if getattr(args, 'judge_profile', None) else None
        if args.command == 'run':
            if args.profile is None:
                try:
                    requires_model = read_suite_preflight(args.suite).requires_model
                except (EvalConfigError, OSError, ValueError, TypeError, AttributeError):
                    pass
                else:
                    if requires_model:
                        raise EvalConfigError('profile')
            options = {key: getattr(args, key) for key in (
                'retries', 'parallel', 'threshold', 'commit', 'recorded_decision', 'remote_decision',
                'max_remote_requests', 'max_remote_output_tokens') if hasattr(args, key)}
            if hasattr(args, 'case_timeout'):
                options['case_timeout_s'] = args.case_timeout
            config = RunConfig(args.suite, args.results_root, args.run_name, allowed_roots=ALLOWED_ROOTS,
                               audits_dir=hub / 'docs' / 'audits' if hub is not None else None, **options)
            target = (profile_target(profile, timeout_s=config.case_timeout_s, parallel=config.parallel)
                      if profile is not None else None)
            judge_target = None
            try:
                judge_target = (profile_target(judge, timeout_s=config.case_timeout_s, parallel=config.parallel)
                                if judge is not None else None)
                for path, reason in cleanup_aborted_work_trees(args.results_root, allowed_roots=ALLOWED_ROOTS).items():
                    print(f'cleanup: {json.dumps(path)}: {reason}', file=sys.stderr)
                outcome = run(config, profile=profile, target=target, judge_profile=judge, judge_target=judge_target)
            finally:
                for owned in (target, judge_target):
                    if owned is not None:
                        try:
                            owned.close()
                        except Exception as exc:
                            print(f'warning: target-close {type(exc).__name__}', file=sys.stderr)
            threshold = config.threshold
        else:
            assert profile is not None
            function = replay_run if args.command == 'replay' else rescore_run
            outcome = function(args.source, suite_dir=args.suite, profile=profile, results_root=args.results_root,
                               run_name=args.run_name, allowed_roots=ALLOWED_ROOTS, threshold=threshold)
        if outcome.message:
            print(f'error: {outcome.message}', file=sys.stderr)
        if outcome.run_dir is not None and (outcome.run_dir / 'manifest.json').exists():
            try:
                _print_report(args, outcome.run_dir, threshold)
            except EvalConfigError as exc:
                print(f'error: {exc}', file=sys.stderr)
        return outcome.exit_code
    except EvalConfigError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
