"""Single-destination run. Validation stages are ordered before supervision."""

import json
import logging
import math
import os
import re
import secrets
import shutil
import tempfile
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from modelrouter._args import _utf8_args

from .. import approvals as store
from .. import state
from .._ids import public_id, secret_shaped
from ..state import StateDir, StateRefused, resolve_state_dir

if TYPE_CHECKING:
    from modelrouter.profiles import ModelProfile

    from .. import runners
    from ..connector import Connector, Target
    from ..data_classes import OrdinaryClasses
    from . import switches, transport
    from .transport import _launch as _launch
    from .transport import _Progress as _Progress


if not TYPE_CHECKING:
    def __getattr__(name: str) -> object:
        if name in ('_launch', '_Progress'):
            from . import transport

            return getattr(transport, name)
        raise AttributeError(name)


_NULL_HANDLER = logging.NullHandler()
_REQUIRED = {'--tool', '--model', '--id', '--prompt', '--output', '--receipt', '--exit-file', '--log'}
_MULTI = {'--data-class', '--artifact-root', '--block-tool', '--allowance-min', '--input'}
_CHAT = {'--schema', '--temperature', '--max-tokens'}
_HTTP = _CHAT | {'--request', '--embed-kind', '--top'}
_SINGLE = _REQUIRED | {'--effort', '--workdir', '--sandbox', '--web', '--service-tier', '--lifecycle',
                       '--timeout', '--wake'} | _HTTP
_SEGMENT = r'[a-z0-9][a-z0-9_.-]{0,63}'


@dataclass(frozen=True)
class Options:
    values: dict[str, str]
    roots: tuple[Path, ...]
    blocks: tuple[str, ...]
    allowance: dict[str, Decimal]
    timeout: float | None
    classes: tuple[str, ...]
    max_tokens: int | None
    inputs: tuple[Path, ...]


def parse(args: Sequence[str]) -> Options:
    from ..gate import canonical_classes
    from ..tier_paths import RunnerRefused
    from . import allowance

    if not _utf8_args(args):
        raise RunnerRefused('usage')
    values: dict[str, str] = {}
    repeated: dict[str, list[str]] = {name: [] for name in _MULTI}
    bare_wake = False
    tokens = iter(range(len(args)))
    for index in tokens:
        token = args[index]
        name, equals, value = token.partition('=')
        if name not in _SINGLE | _MULTI or name in values:
            raise RunnerRefused('usage')
        if name == '--wake' and not equals and (index + 1 == len(args) or args[index + 1].startswith('--')):
            bare_wake = True
            value = 'on'
        elif not equals:
            value = args[next(tokens)] if index + 1 < len(args) else ''
        if not value or value.startswith('--') or '\0' in value:
            raise RunnerRefused('usage')
        if name in repeated:
            repeated[name].append(value)
        else:
            values[name] = value
    if not _REQUIRED <= values.keys() or not repeated['--artifact-root']:
        raise RunnerRefused('usage')
    tool, model = values['--tool'], values['--model']
    inputs = tuple(map(Path, repeated['--input']))
    shape = values.get('--request', 'chat')
    if (tool != 'http' and (inputs or _HTTP.intersection(values))
            or shape not in ('chat', 'screen', 'embed', 'rank')
            or shape in ('embed', 'rank') and (inputs or _CHAT.intersection(values))
            or '--embed-kind' in values and (shape != 'embed' or values['--embed-kind'] not in ('query', 'document'))
            or '--top' in values and shape != 'rank'):
        raise RunnerRefused('usage')
    if bare_wake and tool not in ('http', 'agy'):
        raise RunnerRefused('usage')
    if tool not in ('codex', 'claude', 'agy', 'http') or len(model.encode()) > 64:
        raise RunnerRefused('usage')
    if tool == 'claude' and model in ('opus', 'sonnet', 'haiku', 'opusplan', 'fable', 'default'):
        raise RunnerRefused('model-alias')
    grammar = {'claude': 'claude-[a-z0-9][a-z0-9_.-]{0,56}', 'http': f'{_SEGMENT}/{_SEGMENT}'}.get(tool, _SEGMENT)
    if not re.fullmatch(grammar, model) or secret_shaped(model):
        raise RunnerRefused('usage')
    if tool in ('claude', 'codex') and values.get('--effort') not in ('low', 'medium', 'high', 'xhigh', 'max'):
        raise RunnerRefused('usage')
    if public_id(values['--id']) == '[redacted]':
        raise RunnerRefused('usage')
    try:
        classes = canonical_classes(repeated['--data-class'])
        if shape == 'screen':
            classes = canonical_classes((*classes, 'unscreened'))
        if '--temperature' in values and not 0 <= float(values['--temperature']) <= 2:
            raise RunnerRefused('usage')
        if '--top' in values and (not re.fullmatch('[1-9][0-9]*', values['--top']) or int(values['--top']) < 1):
            raise RunnerRefused('usage')
        max_tokens = None
        if '--max-tokens' in values:
            if tool != 'http' or not re.fullmatch('[1-9][0-9]*', values['--max-tokens']):
                raise RunnerRefused('usage')
            max_tokens = int(values['--max-tokens'])
    except ValueError:
        raise RunnerRefused('usage') from None
    if tier := values.get('--service-tier'):
        if not re.fullmatch('[a-z][a-z0-9-]*', tier) or secret_shaped(tier):
            raise RunnerRefused('usage')
    if (values.setdefault('--sandbox', 'read-only') not in ('workspace-write', 'read-only')
            or values.setdefault('--web', 'none') not in ('none', 'search', 'search+fetch')
            or values.setdefault('--lifecycle', 'blocking') not in ('blocking', 'background')):
        raise RunnerRefused('usage')
    if values['--sandbox'] == 'workspace-write' and '--workdir' not in values:
        raise RunnerRefused('workdir-required')
    try:
        timeout = float(values['--timeout']) if '--timeout' in values else None
    except ValueError:
        raise RunnerRefused('usage') from None
    if timeout is not None and (not math.isfinite(timeout) or timeout <= 0):
        raise RunnerRefused('usage')
    return Options(values, tuple(map(Path, repeated['--artifact-root'])), tuple(repeated['--block-tool']),
                   allowance.thresholds(repeated['--allowance-min']), timeout, classes, max_tokens, inputs)


def preflight(req: switches.ExplicitRequest, path: Path, home: Path,
              paths_check: Callable[[switches.ExplicitRequest, Path], runners.RunMembers] | None = None,
              extra: tuple[Path, ...] = (),
              ) -> runners.RunMembers:
    from .. import runners, tier_paths, tier_receipt
    from ..tier_paths import RunnerRefused

    derived = [Path(str(path) + suffix) for suffix in ('.run', '.usage0', '.usage1')]
    derived.append(Path(str(req.log) + '.events'))
    paths = [req.workdir, *req.artifact_roots, req.output, req.prompt_file, req.exit_file, req.log, path, *derived]
    paths.extend(extra)
    if any(len(json.dumps(str(p))[1:-1].encode()) > 256 for p in paths):
        raise RunnerRefused('path-too-long')
    canonical = [p.resolve() for p in paths]
    if len(set(canonical)) != len(paths):
        raise RunnerRefused('path-alias')
    members = (tier_paths.runner_paths if paths_check is None else paths_check)(req, home)
    reserved = {p.resolve() for p in derived}
    if members.intersection(reserved):
        raise RunnerRefused('path-alias')
    if any(tier_paths._entry(p) is not None for p in derived):
        raise RunnerRefused('target-exists')
    with tier_paths.receipt_parent(path, req.artifact_roots):
        tier_receipt.preflight_receipt(path)
    return runners.RunMembers(set(members) | reserved, members.prompt_identity)


def _temporary(inference: Path, factory: Callable[[], str | Path] | None) -> Path:
    from ..tier_paths import RunnerRefused, _inference_overlap

    if factory is not None:
        # A library factory owns creation. Never clean up a rejected directory.
        candidate = Path(factory())
        if _inference_overlap(candidate, inference):
            raise RunnerRefused('invalid-workdir')
        return candidate
    # gettempdir() can write probe files before we check for overlap.
    parents = [tempfile.tempdir] if tempfile.tempdir else tempfile._candidate_tempdir_list()  # type: ignore[attr-defined]
    for parent in parents:
        candidate = Path(os.fsdecode(parent)).absolute() / ('mr-' + secrets.token_hex(8))
        if _inference_overlap(candidate, inference):
            raise RunnerRefused('invalid-workdir')
        try:
            candidate.mkdir(mode=0o700)
        except OSError:
            continue
        return candidate
    raise RunnerRefused('invalid-workdir')


def command(args: Sequence[str], *, adapters: Mapping[str, runners.Adapter] | None = None,
            lookup: Callable[[str], str | None] = shutil.which,
            version_reader: Callable[[str, str], bytes | None] | None = None,
            help_reader: Callable[[str, str], bytes | None] | None = None,
            approvals: store.Approvals | None = None, home: Path | None = None,
            clock: Callable[[], datetime] | None = None,
            transports: Mapping[str, transport.Transport] | None = None,
            profiles: Iterable[ModelProfile] | None = None, connector: Connector | None = None,
            credentials: Callable[[ModelProfile, Target], str | None] | None = None,
            ordinary: OrdinaryClasses | None = None, inference_state: StateDir | None = None,
            tempdir_factory: Callable[[], str | Path] | None = None) -> tuple[int, str]:
    from .. import runners, tier_paths, tier_receipt, tier_run
    from ..tier_paths import RunnerRefused
    from . import receipt, result, switches, transport

    if clock is None:
        clock = runners._utc_now
    run_id = secrets.token_hex(16)
    line = result.empty(run_id)
    started = clock()
    temporary = None
    guard = None
    body = None
    stage = 'V1'
    code = 1
    # addHandler installs this instance only once, even across concurrent runs.
    logging.getLogger('modelrouter').addHandler(_NULL_HANDLER)
    try:
        options = parse(args)
        val = options.values
        tool, model, effort = val['--tool'], val['--model'], val.get('--effort', '')
        policy: Literal['caller', 'throwaway'] = 'caller' if '--workdir' in val else 'throwaway'
        report_effort = tool != 'http' and len(effort.encode()) <= 16 and public_id(effort) == effort
        line.update(tool=tool, model=model, effort=effort if report_effort else None)
        stage = 'V2'
        lane = None
        implementation = transports.get(tool) if transports is not None else None
        if tool == 'http':
            from . import http

            if implementation is None:
                lane = http.HTTP(profiles, connector, credentials)
                implementation = lane
            elif isinstance(implementation, http.HTTP):
                lane = replace(implementation)
                implementation = lane
        if implementation is None:
            if tool == 'agy':
                from .agy import Agy, _version

                implementation = Agy(lookup, version_reader or _version)
            else:
                registry = adapters if adapters is not None else {'codex': switches.CODEX, 'claude': switches.CLAUDE}
                adapter = registry.get(tool)
                if adapter is None:
                    raise RunnerRefused('switch-unsupported')
                implementation = transport.CLI(adapter, lookup, version_reader, help_reader)
        request = transport.Request(val, policy, options.blocks, options.allowance, options.timeout)
        prep = implementation.prepare(request)
        plan = prep.switch_plan
        if val['--web'] != 'none' and any(c not in ('public', 'synthetic') for c in options.classes):
            raise RunnerRefused('web-data-class')
        stage = 'V3'
        if inference_state is not None:
            inference = inference_state.path
        else:
            try:
                inference = state.inference_root(state._inference_home(os.getuid()))
            except (OSError, KeyError, RuntimeError):
                raise StateRefused('S2', 'account home unavailable') from None
        if any(tier_paths._inference_overlap(root, inference) for root in options.roots):
            raise RunnerRefused('overlapping-artifact-root')
        if policy == 'throwaway':
            temporary = _temporary(inference, tempdir_factory)
        elif tier_paths._inference_overlap(Path(val['--workdir']), inference):
            raise RunnerRefused('invalid-workdir')
        owner = home or store.account_home()
        path = Path(val['--receipt'])
        req = switches.ExplicitRequest(
            id=val['--id'], destination=f'{tool}/{model}', model=model, effort=effort, sandbox=val['--sandbox'],
            web=cast(Literal['none', 'search', 'search+fetch'], val['--web']), blocked_tools=plan.blocked_tools,
            workdir_policy=policy, workdir=temporary if temporary is not None else Path(val['--workdir']),
            artifact_roots=options.roots, prompt_file=Path(val['--prompt']), output=Path(val['--output']),
            exit_file=Path(val['--exit-file']), receipt=path, log=Path(val['--log']), state_dir=resolve_state_dir(),
            approvals_dir=store.run_approvals_path(owner).parent, lifecycle=val['--lifecycle'], timeout=options.timeout,
            service_tier=val.get('--service-tier'), allowance_min=options.allowance)
        paths = prep.paths
        if paths is tier_paths.runner_paths:
            paths = partial(tier_paths.runner_paths, inference=inference)
        extra = options.inputs
        if '--schema' in val:
            extra += (Path(val['--schema']),)
        members = preflight(req, path, owner, paths, extra)
        prompt = runners._prompt(req.prompt_file, members.prompt_identity)
        contents: list[str] = []
        identities = {members.prompt_identity}
        for source in extra:
            checked = paths(replace(req, prompt_file=source), owner)
            if checked.prompt_identity in identities or source.resolve() in members:
                raise RunnerRefused('path-alias')
            identities.add(checked.prompt_identity)
            members = runners.RunMembers(set(members) | {source.resolve()}, members.prompt_identity)
            try:
                contents.append(runners._prompt(source, checked.prompt_identity).decode())
            except UnicodeDecodeError:
                raise RunnerRefused('invalid-prompt') from None
        text = ''
        if not prep.child_process:
            try:
                text = prompt.decode()
                if lane is not None:
                    schema = contents.pop() if '--schema' in val else None
                    text += ''.join(f'\n\n<file name="{source.name}">\n{content}\n</file>'
                                    for source, content in zip(options.inputs, contents, strict=True))
                    prompt = text.encode()
                    lane.read_input(text, schema)
            except UnicodeDecodeError:
                raise RunnerRefused('invalid-prompt') from None
        record = Path(str(path) + '.run')
        pending = receipt.new(run_id, started, req, tool, options.classes, plan, prompt, record,
                              wake='--wake' in val, child_process=prep.child_process)
        if not prep.child_process or (tool == 'agy' and not effort):
            pending['effort'] = line['effort'] = None
        exit_file = req.exit_file if prep.child_process else None
        receipt.publish(record, receipt.run_record(pending, path, exit_file), options.roots, members)
        body = pending
        stage = 'V4'
        approval = replace(approvals, source='injected') if approvals else store.read_run_approvals(home=home)
        body['approvals'] = approval.receipt()
        if lane is not None:
            from ..data_classes import read_ordinary
            from ..estimate import estimate_text
            from ..inference_admission import Admission

            lane.state = inference_state
            lane.admission = Admission(options.classes, approval, ordinary or read_ordinary(home=home),
                                       estimate_text(None, text, lane.schema), options.max_tokens, body)
        else:
            detail = approval.match_all(req.destination, options.classes)
            body['approval'] = dict(checked=True, result='refused' if detail else 'approved', detail=detail)
            if detail:
                raise RunnerRefused('not-approved')
        stage = 'V5'
        try:
            prepared = prep.validate(req)
        except transport.PreparationRefused as exc:
            body['effort'] = line['effort'] = exc.effort
            body['tool_version'] = line['tool_version'] = exc.version
            if exc.admission is not None:
                receipt.record_admission(body, exc.admission)
            raise
        body['effort'] = line['effort'] = prepared.effort
        body['tool_version'] = line['tool_version'] = prepared.version
        config = receipt.config(tool, prepared.version, req, plan, transport=implementation.name,
                                endpoint=prepared.endpoint, effort=prepared.effort)
        if prepared.admission is not None:
            receipt.record_admission(body, prepared.admission)
        body['config'] = config
        line['config_sha256'] = config['sha256']
        artifacts = transport.Artifacts(req, members, prompt, clock)
        if prepared.guard is not None:
            stage = 'V6'
            guard = prepared.guard(artifacts)
            guard.admit()
        stage = 'launch'
        timeout = req.effective_timeout
        deadline = None if timeout is None else time.monotonic() + timeout
        try:
            submitted = prepared.submit(artifacts, deadline)
        except KeyboardInterrupt:
            if guard is not None:
                guard.after_error = 'interrupted'
            raise
        except Exception:
            if guard is not None:
                guard.finish()
            raise
        try:
            if guard is not None:
                if submitted.outcome == 'interrupted':
                    guard.after_error = 'interrupted'
                else:
                    guard.finish()
        finally:
            code = transport.finish(req, members, submitted, body, line)
    except (RunnerRefused, StateRefused, tier_receipt.ReceiptError) as exc:
        refusal = exc.rule if isinstance(exc, StateRefused) else exc.code
        line.update(outcome='refused', refusal=refusal)
        if body is not None:
            body.update(outcome='refused', refusal=dict(code=refusal, stage=stage))
        code = 2
    except BrokenPipeError:
        raise
    except KeyboardInterrupt:
        line['outcome'] = 'interrupted'
        if body is not None:
            body['outcome'] = 'interrupted'
        code = 130
    except (OSError, RuntimeError, ValueError):
        if stage == 'V3' and body is None:
            line.update(outcome='refused', refusal='invalid-runner-path')
            code = 2
    except Exception:
        # The public envelope must never include exception or tool text.
        if stage == 'launch' and body is not None:
            body['error'] = dict(code='post-launch-failure')
    finally:
        residue = False
        if temporary is not None:
            try:
                temporary.rmdir()
            except FileNotFoundError:
                pass
            except OSError:
                residue = True
    if body is not None:
        receipt.report_warnings(body, line)
        if guard is not None:
            body['allowance'] = guard.receipt()
            line['allowance'] = guard.compact()
        finished = clock()
        elapsed_ms = int((finished - started).total_seconds() * 1000)
        body.update(finished_at=tier_receipt._utc(finished), elapsed_ms=elapsed_ms,
                    workdir=dict(policy=req.workdir_policy, path=tier_run._path(req.workdir), residue=residue))
        try:
            digest = receipt.publish(path, body, options.roots, members)
            line['receipt'] = dict(path=tier_run._path(path), sha256=digest)
        except KeyboardInterrupt:
            line.update(receipt=None, outcome='interrupted', refusal=None)
            code = 130
        except Exception:
            line['refusal'] = None
            code = 1
    return result.render(line, code)
