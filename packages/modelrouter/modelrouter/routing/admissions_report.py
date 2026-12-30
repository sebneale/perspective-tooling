"""Read-only predictions for the public CLI entry points."""

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Literal, NamedTuple

from modelrouter import __version__

from . import admissions, checks, contract, tier_walk
from .admit import InstalledCLI, report_path
from .explicit import switches, transport
from .explicit.childenv import child_env
from .tier_paths import RunnerRefused
from .tier_receipt import Row, argv_sha256


class Shape(NamedTuple):
    name: str
    sandbox: str
    workdir: Literal['caller', 'throwaway']
    web: Literal['none', 'search', 'search+fetch']
    tier: str | None = None

    def argv(self, tool: str) -> list[str]:
        model = 'gpt-6.2-sol' if tool == 'codex' else 'claude-sonnet-5-6'
        req = switches.ExplicitRequest(
            id='report', destination=f'{tool}/{model}', model=model, effort='low', sandbox=self.sandbox,
            workdir_policy=self.workdir, workdir=Path('<workdir>'), web=self.web, service_tier=self.tier,
            artifact_roots=(Path('<artifacts>'),), prompt_file=Path('<prompt>'), output=Path('<output>'),
            log=Path('<log>'), exit_file=Path('<exit>'), approvals_dir=Path('<approvals>'),
            state_dir=None)  # type: ignore[arg-type] # argv construction does not access state
        return (switches.codex_argv if tool == 'codex' else switches.claude_argv)(req)


SHAPES = {
    'codex': (Shape('caller-ro', 'read-only', 'caller', 'none', 'priority'),
              Shape('caller-ww', 'workspace-write', 'caller', 'none', 'priority'),
              Shape('throwaway-ro', 'read-only', 'throwaway', 'none'),
              Shape('web-search', 'read-only', 'throwaway', 'search')),
    'claude': (Shape('ro', 'read-only', 'throwaway', 'none'), Shape('ww', 'workspace-write', 'caller', 'none'),
               Shape('web-search', 'read-only', 'throwaway', 'search'),
               Shape('web-fetch', 'read-only', 'throwaway', 'search+fetch')),
}


def _tool(tool: str, file: admissions.AdmissionFile, directory: Path | None) -> Row:
    installed = InstalledCLI.lookup(tool)
    raw: bytes | None = None
    version: str | None = None
    binary: str | None = None
    helps: dict[str, bytes | None] = {}
    refusal: str | None = 'not-installed'
    if installed:
        try:
            identity = transport._identity(installed.pinned)
            env = child_env(tool)
            raw = installed.version(env)
            binary, helps = installed.contract_inputs(env, identity, require_digest=False)
            version = transport.version_token(raw)
            if transport._identity(installed.path) != identity:
                raise RunnerRefused('path-changed')
            refusal = None
        except RunnerRefused as exc:
            refusal = exc.code
        except (KeyError, OSError):
            refusal = 'version-unknown'

    def read_file() -> admissions.AdmissionFile:
        return file

    full = contract.check(tool, None, helps, admissions_reader=read_file)
    rows = [r for r in file.versions if r.matches(tool, version, binary, full.help_sha256)]
    directories: dict[str, Path | None] = {'fresh_dir': None}
    legacy = None
    if directory is not None and tool == 'codex':
        directories['proof_dir'] = directory / 'log'
        legacy = bool(raw and checks._proved(directory / 'log', raw))

    run: Row = {}
    for shape in SHAPES[tool]:
        argv = shape.argv(tool)
        result = contract.check(tool, argv, helps, shape.web, admissions_reader=read_file)
        predictions: Row = dict(argv_sha256=argv_sha256(argv))
        for name, log in directories.items():
            decision = transport.decide_admission(tool, result, shape.web, version,
                                                  transport.release_version(tool, version, shape.web),
                                                  bool(log and legacy), rows, binary, probe_refusal=refusal)
            predictions[name] = dict(decision='refuse' if decision.refusal else 'run', status=decision.status,
                                     level=decision.level, source=decision.source, refusal=decision.refusal)
        run[shape.name] = predictions

    # Tier commands probe with PATH alone, independently of the explicit child environment.
    tier_version = tier_walk.read_cli_version(tool, installed.path) if installed else None
    tier = {}
    for name, log in directories.items():
        reason = tier_walk.version_reason(tool, tier_version, log) if installed else 'availability: not installed'
        tier[name] = dict(decision='skipped' if reason else 'available', reason=reason)
    status = 'unreadable' if full.help_sha256 is None else 'changed' if full.problems else 'ok'
    return dict(lookup_path=report_path(installed.path) if installed else None, version=version,
                binary_sha256_prefix=binary[:12] if binary else None,
                sources=dict(release=transport.release_version(tool, version, 'none'), legacy_file=legacy,
                             version_row=[dict(level=r.level, cells=r.cells) for r in rows], help_rows=full.admitted),
                contract_full=dict(status=status, problems=full.problems),
                entry_points=dict(run=run, tier_probe=tier['fresh_dir'], tier_run=tier))


def command(args: Sequence[str]) -> int:
    opts = list(args)
    if opts[:1] == ['--json']:
        opts = opts[1:]
    elif opts[-1:] == ['--json']:
        opts = opts[:-1]
    else:
        return _usage()
    directory = None
    if opts:
        if len(opts) != 2 or opts[0] != '--proof-dir' or not opts[1] or opts[1].startswith('-'):
            return _usage()
        try:
            directory = Path(opts[1]).resolve(strict=True)
            if not directory.is_dir():
                return _usage()
        except (OSError, RuntimeError, ValueError):
            return _usage()
    file = admissions.read_file(quiet_missing=True)
    report: Row = dict(schema='cli-admissions-report/1', router_version=__version__,
                       tools={tool: _tool(tool, file, directory) for tool in SHAPES})
    if directory is not None:
        report['proof_dir'] = report_path(str(directory))
    print(json.dumps(report, sort_keys=True), flush=True)
    return 0


def _usage() -> int:
    print('usage: modelrouter admissions --json [--proof-dir <dir>]', file=sys.stderr)
    return 2
