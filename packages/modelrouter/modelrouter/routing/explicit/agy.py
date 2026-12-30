"""Binding-backed agy plan-mode transport for explicit runs."""

import hashlib
import json
import os
import re
import selectors
import shutil
import signal
import subprocess
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any, BinaryIO, Literal, cast

from modelrouter import __version__
from modelrouter._args import _utf8_args

from .. import approvals, runners, tier_paths, tier_receipt, tier_run, tier_walk
from ..state import StateRefused, resolve_state_dir
from ..tier_paths import RunnerRefused
from ..tier_receipt import Row
from . import allowance, binding, receipt, transport
from .childenv import child_env
from .events import Events, _unique_fields
from .switches import ExplicitRequest, SwitchPlan


def _version(tool: str, executable: str) -> bytes | None:
    return tier_walk.read_cli_version(tool, executable, env=child_env(tool), preexec_fn=runners._parent_hook())


@dataclass
class Agy:
    lookup: Callable[[str], str | None]
    version_reader: Callable[[str, str], bytes | None] = _version
    binding_path: Path = binding.PACKAGED
    name = 'cli'

    def prepare(self, request: transport.Request) -> transport.Preparation:
        record, digest = binding.load_binding(self.binding_path)
        plan = replace(request.switch_plan(record), binding_sha256=digest)
        fields = record['events']
        if not isinstance(fields, dict) or fields['reader'] != 'synthetic':
            raise RunnerRefused('agy-events-unbound')
        tokens = (*plan.tool_tokens, *plan.workdir_tokens)
        if ((record['prompt_delivery'] == 'file' and not any('{prompt}' in token for token in tokens))
                or (record['answer'] == 'output-flag' and not any('{output}' in token for token in tokens))):
            raise RunnerRefused('agy-unbound')
        return transport.Preparation(plan, True, tier_paths.runner_paths,
                                     partial(self.validate, versions=record['agy_version'], context=(record, plan),
                                             guarded=bool(request.allowance)))

    def validate(self, req: ExplicitRequest, versions: list[str], *,
                 context: tuple[binding.Binding, SwitchPlan] | None = None, guarded: bool = False) -> transport.Plan:
        executable = self.lookup('agy')
        if not executable:
            raise RunnerRefused('not-installed')
        version = transport.version_token(self.version_reader('agy', executable))
        if version not in versions:
            raise transport.PreparationRefused('agy-version-mismatch', req.effort or None, version)
        submit = partial(self.submit, os.path.abspath(executable))
        if context is not None:
            submit = partial(submit, context=context, version=version)
        guard = None
        if context is not None and guarded:
            guard = partial(_guard, os.path.abspath(executable), context[0])
        return transport.Plan(version, req.effort or None, None, submit, guard)

    def submit(self, executable: str, artifacts: transport.Artifacts, deadline: float | None, *,
               context: tuple[binding.Binding, SwitchPlan] | None = None, version: str | None = None,
               ) -> transport.Submission:
        if context is None or version is None:
            raise RunnerRefused('agy-unbound')
        record, plan = context
        req = artifacts.req
        slots = {'workdir': req.workdir, 'prompt': req.prompt_file, 'output': req.output}
        args = [re.sub(r'\{(workdir|prompt|output)\}', lambda m: str(slots[m[1]]), token)
                for token in (*plan.tool_tokens, *plan.workdir_tokens)]
        adapter = runners.build_adapter('agy', plan.argv_template, lambda _: [executable, *args], None, ())
        return transport._cli_submit('cli', req, adapter, executable, artifacts.members, artifacts.clock, version,
                                     events=Events(record, plan.blocked_tools),
                                     version_after=partial(self.version_reader, 'agy', executable))


type Helper = Literal['models', 'usage']
_HELPER_TIMEOUT = 60


@dataclass
class Capture:
    taken_at: str
    elapsed_ms: int
    exit_code: int | None
    sha256: str
    size: int
    parsed: dict[str, list[dict[str, Any]]] | None


def _relay(argv: list[str], stream: BinaryIO, consume: Callable[[bytes], None]) -> int | None:
    deadline = time.monotonic() + _HELPER_TIMEOUT
    try:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env=child_env('agy'), start_new_session=True, preexec_fn=runners._parent_hook())
    except (OSError, subprocess.SubprocessError):
        return None
    with process as child:
        assert child.stdout is not None
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(child.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise subprocess.TimeoutExpired(argv, _HELPER_TIMEOUT)
                    chunk = os.read(child.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    consume(chunk)
                    stream.write(chunk)
            return child.wait(timeout=max(0, deadline - time.monotonic()))
        except BaseException as exc:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            if isinstance(exc, subprocess.TimeoutExpired):
                return None
            raise


def _encoded(text: str) -> int:
    return len(json.dumps(text)[1:-1].encode())


@dataclass(frozen=True)
class _Number:
    text: str


def _tsv(data: bytearray, width: int) -> Iterator[list[str]]:
    if not data.endswith(b'\n'):
        raise ValueError
    for line in data.decode()[:-1].split('\n'):
        fields = line.split('\t')
        if len(fields) != width or not all(field and field.isprintable() for field in fields):
            raise ValueError
        yield fields


def _window(name: str, info: dict[str, Any], amount: Decimal) -> dict[str, Any]:
    if _encoded(name) > 32 or _encoded(info['unit']) > 16:
        raise ValueError
    step = info['display_step']
    return dict(name=name, remaining=format(amount, 'f'), unit=info['unit'],
                display_step=step if step == 'unsupported' else format(allowance.decimal(step), 'f'))


def _models_tsv(data: bytearray) -> list[dict[str, Any]]:
    models = []
    seen = set()
    for name, label in _tsv(data, 2):
        if name in seen:
            raise ValueError
        seen.add(name)
        match = re.search(r' \((low|medium|high|xhigh|max)\)$', label.lower())
        models.append(dict(name=name, efforts=[match[1]] if match else []))
    return models


def _usage_tsv(windows: dict[str, Any], data: bytearray) -> list[dict[str, Any]]:
    names = {(info['group'], info['label']): name for name, info in windows.items()}
    rows = []
    seen = set()
    for group, label, percent, _ in _tsv(data, 4):
        if not percent.endswith('%'):
            raise ValueError
        amount = allowance.decimal(percent[:-1])
        name = names.get((group, label))
        if name is None:
            continue
        if name in seen:
            raise ValueError
        seen.add(name)
        rows.append(_window(name, windows[name], amount))
    if seen != windows.keys():
        raise ValueError
    return rows


def _parsed(kind: Helper, spec: dict[str, Any], data: bytearray) -> dict[str, list[dict[str, Any]]]:
    if spec.get('parser') == binding.MODELS_TSV:
        return {'models': _models_tsv(data)}
    if spec.get('parser') == binding.USAGE_TSV:
        return {'windows': _usage_tsv(spec['windows'], data)}
    # The synthetic binding displays JSON. Preserve numeric tokens before any float conversion.
    doc = json.loads(data.decode(), object_pairs_hook=_unique_fields, parse_float=_Number, parse_int=_Number)
    key = 'windows' if kind == 'usage' else 'models'
    if not isinstance(doc, dict) or not isinstance(doc.get(key), list):
        raise ValueError
    rows = []
    seen = set()
    for row in doc[key]:
        if not isinstance(row, dict):
            raise ValueError
        name = row.get('name')
        if kind == 'usage' and isinstance(name, str) and name not in spec['windows']:
            continue
        if not isinstance(name, str) or not name or not name.isprintable() or name in seen:
            raise ValueError
        name.encode()
        seen.add(name)
        if kind == 'models':
            efforts = row.get('efforts')
            if not isinstance(efforts, list) or not all(isinstance(e, str) and e.isprintable() and e.encode()
                                                        for e in efforts):
                raise ValueError
            rows.append(dict(name=name, efforts=efforts))
        else:
            amount = row.get('remaining')
            amount = allowance.decimal(amount.text if isinstance(amount, _Number) else amount)
            rows.append(_window(name, spec['windows'][name], amount))
    if kind == 'usage' and seen != spec['windows'].keys():
        raise ValueError
    return {key: rows}


def _capture(executable: str, kind: Helper, spec: dict[str, Any], path: Path, roots: tuple[Path, ...],
             clock: Callable[[], datetime]) -> Capture:
    digest = hashlib.sha256()
    data = bytearray()

    def consume(chunk: bytes) -> None:
        digest.update(chunk)
        data.extend(chunk)

    with tier_paths.receipt_parent(path, roots) as parent:
        fd = os.open(path.name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        with os.fdopen(fd, 'wb') as stream:
            taken = tier_receipt._utc(clock())
            start = time.monotonic()
            code = _relay([executable, *spec['argv']], stream, consume)
            elapsed = int((time.monotonic() - start) * 1000)
    parsed = None
    if code == 0:
        try:
            parsed = _parsed(kind, spec, data)
        except (ValueError, RecursionError):
            pass
    return Capture(taken, elapsed, code, digest.hexdigest(), len(data), parsed)


def _guard(executable: str, record: binding.Binding, artifacts: transport.Artifacts) -> allowance.Guard:
    req = artifacts.req
    usage = record['usage']
    assert isinstance(usage, dict)
    steps = {k: allowance.decimal(usage['windows'][k]['display_step']) for k in req.allowance_min}
    measured = record['measured']['usage']
    cost: object = 'indeterminate'
    if any(v != 'indeterminate' for v in measured['allowance'].values()):
        cost = dict(allowance=measured['allowance'], captures=measured['captures'])

    def read(index: int) -> allowance.Reading:
        path = Path(f'{req.receipt}.usage{index}')
        try:
            if path not in artifacts.members:
                raise ValueError
            sample = _capture(executable, 'usage', usage, path, req.artifact_roots, artifacts.clock)
            if sample.parsed is None:
                raise ValueError
            amounts = {w['name']: w['remaining'] for w in sample.parsed['windows']}
            return allowance.Reading(windows={k: amounts[k] for k in req.allowance_min},
                                     raw_sha256=sample.sha256, taken_at=sample.taken_at)
        except (KeyError, ValueError, OSError, tier_receipt.ReceiptError):
            raise RunnerRefused('allowance-unreadable') from None

    return allowance.Guard(req.allowance_min, steps, cost, read)


def _helper_args(args: Sequence[str]) -> tuple[str, tuple[str, ...]]:
    if not _utf8_args(args):
        raise RunnerRefused('usage')
    record = None
    roots = []
    tokens = iter(args)
    for token in tokens:
        name, equals, value = token.partition('=')
        if not equals:
            value = next(tokens, '')
        if not value or '\0' in value or value.startswith('--'):
            raise RunnerRefused('usage')
        if name == '--record' and record is None:
            record = value
        elif name == '--artifact-root':
            roots.append(value)
        else:
            raise RunnerRefused('usage')
    if record is None or not roots:
        raise RunnerRefused('usage')
    return record, tuple(roots)


def _helper_paths(path: Path, raw: Path, roots: tuple[Path, ...], home: Path) -> frozenset[Path]:
    paths = (path, raw, *roots)
    members = frozenset(p.resolve() for p in paths)
    if len(members) != len(paths):
        raise RunnerRefused('path-alias')
    state = resolve_state_dir()
    approval_dir = approvals.run_approvals_path(home).parent
    if tier_paths._overlaps(state.path, approval_dir.resolve()):
        raise RunnerRefused('state-approvals-overlap')
    tier_paths.receipt_destination(roots, None, state=state.path, approvals=approval_dir, home=home, override=None)
    for p in (path, raw):
        tier_paths._contained(p, roots)
        with tier_paths.receipt_parent(p, roots):
            if tier_paths._entry(p) is not None:
                raise RunnerRefused('target-exists')
            tier_receipt.preflight_receipt(p)
    return members


def helper(name: str, args: Sequence[str], *, implementation: Agy | None = None,
           home: Path | None = None) -> tuple[int, str]:
    line: Row = dict(schema=1, schema_version=1, kind=f'agy-{name}', outcome='refused', record=None, raw=None)
    try:
        target, directories = _helper_args(args)
        impl = implementation or Agy(shutil.which)
        record, digest = binding.load_binding(impl.binding_path)
        kind = cast(Helper, name)
        spec = record[kind]
        if not isinstance(spec, dict) or spec['parser'] not in binding.HELPER_PARSERS[kind]:
            raise RunnerRefused('agy-unbound')
        path, roots = Path(target), tuple(map(Path, directories))
        raw = Path(str(path) + '.raw')
        if any(_encoded(p) > 256 for p in (target, str(raw), *directories)):
            raise RunnerRefused('path-too-long')
        members = _helper_paths(path, raw, roots, home or approvals.account_home())
        executable = impl.lookup('agy')
        if not executable:
            raise RunnerRefused('not-installed')
        version = transport.version_token(impl.version_reader('agy', executable))
        if version not in record['agy_version']:
            raise RunnerRefused('agy-version-mismatch')
        sample = _capture(executable, kind, spec, raw, roots, runners._utc_now)
        summary = dict(sha256=sample.sha256, bytes=sample.size)
        body: Row = dict(schema_version=1, kind=line['kind'], modelrouter_version=__version__, agy_version=version,
                         binding_sha256=digest, argv_template=spec['argv'], taken_at=sample.taken_at,
                         elapsed_ms=sample.elapsed_ms, exit_code=sample.exit_code,
                         raw=dict(path=tier_run._path(raw), **summary), parse_ok=sample.parsed is not None,
                         parsed=sample.parsed, measured=record['measured'][kind])
        if sample.exit_code != 0:
            outcome, code = 'call_failed', 3
        elif sample.parsed is None:
            outcome, code = 'parse_failed', 5
        else:
            outcome, code = 'completed', 0
        line.update(outcome=outcome, raw=summary)
        if sample.parsed is not None:
            if kind == 'models':
                line['count'] = len(sample.parsed['models'])
            elif len(sample.parsed['windows']) <= 8:
                line['windows'] = sample.parsed['windows']
            else:
                line['windows_omitted'] = True
        try:
            sha = receipt.publish(path, body, roots, members)
        except Exception:
            line['refusal'] = None
            code = 1
        else:
            line['record'] = dict(path=tier_run._path(path), sha256=sha)
    except (RunnerRefused, tier_receipt.ReceiptError, StateRefused) as exc:
        line['refusal'] = exc.rule if isinstance(exc, StateRefused) else exc.code
        code = 2
    except (OSError, RuntimeError, ValueError):
        line['refusal'] = 'invalid-runner-path'
        code = 2
    return code, json.dumps(line, separators=(',', ':'))
