"""Bounded shadow routing against the frozen bindings of a cycle set."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import time

sys.dont_write_bytecode = True
from set_guard import set_guard, staging_directory, ClaimError
from explicit_run import RouterVersions, router_banner, router_version_key


@dataclass(frozen=True)
class Row:
    tier: str
    default_pin_effort: str
    effort: str = ''
    offer: str = ''
    gate: str = ''
    sandbox: str = 'read-only'
    shadow_only: bool = False


ASTRA_MODELS = ('gpt-6.2-astra', 'gpt-6.3-astra')
# Accept 5.5 receipts alongside 5.6 for this release only.
SONNET_MODELS = ('claude-sonnet-5-6', 'claude-sonnet-5-5')
MID = 'synthesise-mid'
WRITE = 'workspace-write'
HARNESS = '--harness'
ONLY = '--harness --harness-only'
ROWS = {
    'extract': Row(MID, 'medium', 'medium'),
    'source-reader': Row('extract-cheap', 'low', offer=HARNESS),
    'evidence': Row('extract-cheap', 'medium', 'medium', HARNESS),
    'synth': Row(MID, 'medium'),
    'plan-helper': Row(MID, 'high', 'high', '--exclude-runner claude'),
    'plan-worker': Row(MID, 'high', 'high', HARNESS),
    'plan-excluded': Row(MID, 'high', 'high', HARNESS + ' --exclude-runner codex'),
    'docs-restricted': Row(MID, 'medium', 'medium', sandbox=WRITE),
    'docs-eligible': Row(MID, 'medium', offer=ONLY, sandbox=WRITE),
    'docs-excluded': Row(MID, 'high', offer=ONLY + ' --exclude-runner codex', sandbox=WRITE),
    'impl-worker': Row(MID, 'high', offer=ONLY, sandbox=WRITE),
    'impl-primary': Row('implement-agentic', 'medium', sandbox=WRITE),
    'plan-drafter': Row('design-frontier', 'high', offer=ONLY + ' --exclude-runner codex'),
    'plan-review': Row('review-frontier', 'high', gate='plan-review'),
    'review-fable': Row('review-frontier', 'high', offer=HARNESS, gate='implementation-review'),
    'review-opus': Row('review-frontier', 'high', offer=HARNESS, gate='implementation-review'),
    'review-sonnet': Row(MID, 'high', 'high', HARNESS, 'routine-review'),
    'pr-review': Row(MID, 'high', 'high', gate='routine-review'),
    'plan-review-d': Row('review-frontier', 'high', gate='plan-review', shadow_only=True),
}
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
LIMIT = 1024 * 1024
DIRECTORY = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
FAULTS = (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, subprocess.TimeoutExpired)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def components(path):
    require(path.startswith('/'), 'absolute path required')
    parts = path[1:].split('/') if path != '/' else []
    for part in parts:
        require(part not in ('', '.', '..'), f'invalid path component {part!r}')
    return parts


def relative_parts(root, path):
    base, parts = components(root), components(path)
    require(parts[:len(base)] == base and len(parts) > len(base), f'outside root: {path!r}')
    return parts[len(base):]


@contextmanager
def directory(root, parts):
    fd = os.open(root, DIRECTORY)
    try:
        for part in parts:
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def policy_file(root, path):
    parts = relative_parts(root, path)
    with directory(root, parts[:-1]) as parent:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(parts[-1], flags, dir_fd=parent)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_size <= LIMIT, parts[-1])
            data = stream.read(LIMIT + 1)
            require(len(data) <= LIMIT, parts[-1])
            stream.seek(0)
            yield fd, data


def copy_policy(args, source):
    scratch = os.environ['CYCLE_SCRATCH_ROOT']
    set_parts = relative_parts(scratch, args.set_dir)
    roots = (os.environ['CYCLE_HUB_ROOT'], scratch)
    parts = components(source)
    for root in roots:
        base = components(root)
        if parts[:len(base)] == base and len(parts) > len(base):
            break
    else:
        raise ValueError(f'policy outside roots: {source!r}')
    records = (args.folder / 'state.md').read_text().splitlines()
    require(any(line.split()[:5] == ['route', 'policy', 'source:', 'permitted', source] for line in records), 'missing policy permission')
    with set_guard(args.folder), policy_file(root, source) as (_, data), directory(scratch, set_parts) as parent:
        os.mkdir('route_policy', 0o700, dir_fd=parent)
        dest = os.open('route_policy', DIRECTORY, dir_fd=parent)
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            with os.fdopen(os.open('tiers.toml', flags, 0o600, dir_fd=dest), 'wb') as out:
                out.write(data)
                out.flush()
                os.fchmod(out.fileno(), 0o400)
            os.fchmod(dest, 0o500)
        finally:
            os.close(dest)
    return sha256(data).hexdigest()


@contextmanager
def checked_copy(args, digest):
    path = args.set_dir + '/route_policy/tiers.toml'
    with policy_file(os.environ['CYCLE_SCRATCH_ROOT'], path) as (fd, data):
        require(sha256(data).hexdigest() == digest, 'tiers.toml digest')
        yield fd


def bindings(args):
    env = os.environ
    python = env['CYCLE_ROUTER_PYTHON']
    require(os.path.isabs(python) and os.path.isfile(python) and os.access(python, os.X_OK),
            'invalid interpreter')
    state = Path(env['CYCLE_ROUTER_STATE'])
    require(state.is_absolute(), 'relative state')
    state = state.resolve()
    roots = [args.folder, Path(env['CYCLE_HUB_ROOT'])]
    scratch = Path(env['CYCLE_SCRATCH_ROOT'])
    for line in (args.folder / 'repos.tsv').read_text().splitlines():
        trimmed = line.strip('\t')
        if not trimmed or trimmed.startswith('#'):
            continue
        key, repo = line.split('\t')
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', key) and os.path.isabs(repo),
                'invalid repository map')
        roots.append(Path(repo))
        roots.extend(scratch / kind / 'wt' / key for kind in ('implementation-cycle', 'review-cycle'))
    for root in roots:
        resolved = root.resolve()
        require(not (state.is_relative_to(resolved) or resolved.is_relative_to(state)),
                'overlapping state')
    require(re.fullmatch(r'[a-z][a-z0-9-]{0,31}', env['CYCLE_ROUTER_CLASS']), 'invalid class')
    timeout = env.get('CYCLE_ROUTER_TIMEOUT') or '10'
    require(re.fullmatch(r'[0-9]+', timeout) and 1 <= int(timeout) <= 60, 'invalid timeout')
    return python, int(timeout)


def end_group(child):
    """Stop the child's whole group. It can already be gone."""
    with suppress(ProcessLookupError):
        os.killpg(child.pid, signal.SIGKILL)


@contextmanager
def stop_signals():
    """Stop the router's group on the first stop signal, then leave with an exception.

    The caller passes the child to the yielded function. A signal that came before that is handled
    there. A later signal is ignored, so it cannot interrupt the stop.
    """
    came, children = [], []

    def leave():
        end_group(children[0])
        raise KeyboardInterrupt if came[0] == signal.SIGINT else SystemExit(128 + came[0])

    def stop(number, frame):
        came.append(number)
        if children and len(came) == 1:
            leave()

    def started(child):
        children.append(child)
        if came:
            leave()

    before = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)}
    try:
        for number, handler in before.items():
            if handler in (signal.SIG_DFL, signal.default_int_handler):  # nohup sets SIG_IGN. Keep it.
                signal.signal(number, stop)
        yield started
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def invoke(args, argv, digest, log):
    python, timeout = bindings(args)
    env = os.environ.copy()
    env['MODELROUTER_STATE_DIR'] = env['CYCLE_ROUTER_STATE']
    # Scrub both PBAWRAPPER names for the legacy tier routers in TIER_LEGACY.
    for name in ('MODELROUTER_TIER_POLICY', 'CYCLE_ROUTER_POLICY',
                 'PBAWRAPPER_TIER_POLICY', 'PBAWRAPPER_STATE_DIR'):
        env.pop(name, None)
    with checked_copy(args, digest) if digest is not None else nullcontext() as fd:
        if fd is not None:
            env['MODELROUTER_TIER_POLICY'] = f'/proc/self/fd/{fd}'
        with stop_signals() as started, subprocess.Popen([python, '-P', '-m', 'modelrouter', *argv], env=env,
                                                         pass_fds=() if fd is None else (fd,), stdin=subprocess.DEVNULL,
                                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                                         process_group=0) as child:
            try:
                started(child)
                out, err = child.communicate(timeout=timeout)
            except BaseException as exc:
                end_group(child)
                if isinstance(exc, subprocess.TimeoutExpired):
                    log.extend(exc.stderr or b'')
                raise
        result = subprocess.CompletedProcess(child.args, child.returncode, out, err)
        log.extend(result.stderr)
        if not 0 <= result.returncode <= 255:
            result.returncode = 99
        return result


def save_log(path, data):
    limit = 64 * 1024
    marker = b'\n[truncated]\n'
    if len(data) > limit:
        data = data[:limit-len(marker)] + marker
    with set_guard(path.parent), path.open('xb') as stream:
        stream.write(data)


def envelope(data):
    obj = json.loads(data)
    require(isinstance(obj, dict) and type(obj.get('schema_version')) is int and obj['schema_version'] == 1,
            'invalid envelope')
    return obj


def elapsed(start):
    return (time.monotonic_ns() - start) // 1_000_000


def status(args):
    record = args.folder / 'route_status.json'
    version = policy = code = '-'
    verdict = 'unavailable'
    start = time.monotonic_ns()
    log = bytearray()
    log_path = args.folder / f'{args.id}_rerr_status.log'
    try:
        if os.path.lexists(record):
            saved = json.loads(record.read_bytes())
            version = saved['modelrouter_version']
            digest = saved.get('copy_sha256')
            require(digest is not None or not os.getenv('CYCLE_ROUTER_POLICY'), 'missing copy')
            if digest is not None:
                with checked_copy(args, digest):
                    pass
            require(version in args.versions, 'unlisted version')
            policy = saved['policy']['sha256']
            require(re.fullmatch('[0-9a-f]{64}', policy), 'invalid policy digest')
            code = 0
        else:
            bindings(args)
            require(not os.path.lexists(log_path), 'existing status log')
            source = os.getenv('CYCLE_ROUTER_POLICY')
            digest = copy_policy(args, source) if source else None
            try:
                result = invoke(args, ['--version'], digest, log)
                code = result.returncode
                version = router_banner(result.stdout)
                require(code == 0 and version in args.versions, 'unvalidated version')
                code = '-'
                result = invoke(args, ['tier', 'explain', '--tier', 'extract-cheap',
                                       '--data-class', os.environ['CYCLE_ROUTER_CLASS']], digest, log)
                code = result.returncode
                receipt = envelope(result.stdout)['receipt']
                block = receipt['policy']
                require(code == 0 and receipt['modelrouter_version'] == version and
                        re.fullmatch('[0-9a-f]{64}', block['sha256']) and
                        (digest is None or block['source'] == 'override'), 'invalid preflight receipt')
                saved = {'modelrouter_version': version, 'policy': block}
                if digest is not None:
                    saved['copy_sha256'] = digest
            finally:
                save_log(log_path, log)
            with set_guard(args.folder), record.open('x') as stream:
                json.dump(saved, stream)
            policy = block['sha256']
        verdict = 'ok'
    except FAULTS as exc:
        print(str(exc), file=sys.stderr)
    prefix = f'ROUTE {args.id} status/{verdict} exit={code} ms={elapsed(start)}'
    if router_version_key(version) is None:
        version = '-'
    suffix = f' pol={policy[:12] if isinstance(policy, str) and re.fullmatch("[0-9a-f]{64}", policy) else "-"}'
    if len(prefix + ' ver=' + version + suffix) >= 159:
        version = '-'
    print(f'{prefix} ver={version}{suffix}')
    return 0


def effective_request(spec, pin_runner, pin_effort):
    require(pin_effort in EFFORTS, 'invalid pinned effort')
    flags = spec.offer.split()
    requested = spec.effort
    if EFFORTS.index(pin_effort) > EFFORTS.index(spec.default_pin_effort):
        requested = pin_effort
        if pin_runner == 'claude' and '--exclude-runner' not in flags:
            flags += ['--exclude-runner', 'codex']
    return requested or None, flags


def request(args, row, receipt):
    runner, model, effort = args.pin.split('/')
    requested, flags = effective_request(row, runner, effort)
    argv = ['tier', 'explain', '--tier', row.tier, '--role', args.row, '--data-class',
            os.environ['CYCLE_ROUTER_CLASS'], '--shape', 'agent', '--sandbox', row.sandbox]
    if requested:
        argv += ['--effort', requested]
    if row.gate:
        argv += ['--gate', row.gate]
    for family in args.author_family or ():
        argv += ['--author-family', family]
    return argv + flags + ['--pinned-runner', runner, '--pinned-model', model,
                           '--pinned-effort', effort, '--receipt', str(receipt),
                           '--artifact-root', str(args.folder)]


def selection_runner(selection):
    destination = selection.get('destination') if isinstance(selection, dict) else None
    require(isinstance(destination, str) and re.fullmatch(r'[^/\s]+/[^/\s]+', destination),
            'invalid selection destination')
    return destination.split('/', 1)[0]


def explain(args):
    row = ROWS[args.row]
    if row.gate and not (args.author_family or args.no_family):
        return 2
    if not re.fullmatch(r'[^/\s]+/[^/\s]+/(low|medium|high|xhigh|max)', args.pin):
        return 2
    receipt, output, log_path = (args.folder / f'{args.id}_{kind}_{args.row}.{ext}' for
                                 kind, ext in [('route', 'json'), ('renv', 'json'), ('rerr', 'log')])
    if any(os.path.lexists(p) for p in (receipt, output, log_path)):
        return 2
    prefix = f'ROUTE {args.id} {args.row}'
    if args.no_family:
        if not row.gate:
            return 2
        print(f'{prefix}/nofamily exit=- ms=? would=- sha=-')
        return 0
    would = digest = code = '-'
    verdict = 'error'
    start = time.monotonic_ns()
    try:
        saved = json.loads((args.folder / 'route_status.json').read_bytes())
        require(isinstance(saved, dict), 'invalid status record')
        copy_hash = saved.get('copy_sha256')
        require(copy_hash is not None or not os.getenv('CYCLE_ROUTER_POLICY'), 'missing copy')
        log = bytearray()
        try:
            if (args.folder/'.owner').is_dir():
                with staging_directory(args.folder) as staging:
                    staged = Path(staging)/receipt.name
                    result = invoke(args, request(args, row, staged), copy_hash, log)
                    if staged.exists():
                        with set_guard(args.folder):
                            os.link(staged, receipt)
            else:
                result = invoke(args, request(args, row, receipt), copy_hash, log)
        except subprocess.TimeoutExpired as exc:
            save_log(log_path, log)
            with set_guard(args.folder), output.open('xb') as stream:
                stream.write(exc.stdout or b'')
            raise
        code = result.returncode
        save_log(log_path, log)
        with set_guard(args.folder), output.open('xb') as stream:
            stream.write(result.stdout)
        body = envelope(result.stdout)
        if code:
            verdict = 'refused'
        else:
            data = receipt.read_bytes()
            full = sha256(data).hexdigest()
            require(full == body['receipt_sha256'], 'receipt digest')
            obj = json.loads(data)
            digest = full[:12]
            if (obj['modelrouter_version'] != saved['modelrouter_version'] or
                    obj['modelrouter_version'] not in args.versions or
                    obj['policy'] != saved['policy']):
                verdict = 'drift'
            else:
                shadow = obj['shadow']
                selection = shadow['would_select']
                if selection is None:
                    verdict = 'none'
                else:
                    triple = '/'.join((selection_runner(selection), selection['model'], selection['effort']))
                    require(re.fullmatch(r'[^/\s]+/[^/\s]+/[^/\s]+', triple), 'invalid selection')
                    would = triple if (triple.isascii() and triple.isprintable() and
                                       len(triple) <= 40 and '{{' not in triple) else 'long'
                    require(type(shadow['agrees']) is bool, 'invalid comparison')
                    verdict = 'agree' if shadow['agrees'] else 'differ'
    except subprocess.TimeoutExpired:
        verdict = 'timeout'
    except FAULTS as exc:
        print(str(exc), file=sys.stderr)
    line = f'{prefix}/{verdict} exit={code} ms={elapsed(start)}'
    if len(f'{line} would={would} sha={digest}') >= 159:
        would = 'long'
    print(f'{line} would={would} sha={digest}')
    return 0


# The operational readings for pinned-effort, X7 and X8 live with the
# other expected results. Order resolves overlapping differences.
def classify(row, receipt, *, historical=False):
    shadow = receipt['shadow']
    if shadow['agrees'] is True:
        return 'agree'
    would = shadow['would_select']
    choice = would or {}
    runner = selection_runner(would) if would is not None else None
    model = choice.get('model')
    families = receipt.get('author_families', [])
    effort = receipt.get('effort_requested')
    if historical and row == 'source-reader' and (runner, model) == ('codex', 'gpt-6-luna'):
        return 'X2'
    rules = (
        ('pinned-effort', would is None and effort in EFFORTS and
         EFFORTS.index(effort) > EFFORTS.index(ROWS[row].default_pin_effort)),
        ('none', would is None and ROWS[row].gate and {'anthropic', 'openai'}.issubset(families)),
        ('X1', row in ('plan-worker', 'impl-worker') and (runner, model) == ('codex', 'gpt-6.2-sol')
         and set(shadow['differs']) == ({'runner', 'model', 'effort'} if row == 'impl-worker'
                                        else {'runner', 'model'})),
        ('X3', row == 'review-opus' and families == ['openai'] and
         (runner, model) == ('claude', 'claude-fable-5-2')),
        ('X4', row in ('review-fable', 'review-opus', 'review-sonnet') and families == ['anthropic']
         and runner == 'codex' and (model in ASTRA_MODELS or model == 'gpt-6.2-sol')),
        ('X5', row == 'pr-review' and runner == 'claude' and model in SONNET_MODELS),
        ('X6', row == 'impl-primary' and runner == 'claude' and model in SONNET_MODELS),
        ('X7', row in ('extract', 'source-reader', 'evidence') and choice.get('launch') == 'call'),
        ('X8', shadow.get('differs') == ['model'] and choice.get('index', 0) > 0),
    )
    return next((name for name, matches in rules if matches), 'unnamed')


# Contract T6: selected/shadow.would_select supply destination (runner prefix), effort and launch;
# skips[] supplies destination and reason.
def within_row(row, obj, classification, *, historical=False):
    spec = Row('extract-cheap', 'low') if historical and row == 'extract' else ROWS[row]
    recorded = obj.get('effort_requested')
    require(recorded is None or recorded in EFFORTS, 'invalid effort_requested')
    choices = [(choice, selection_runner(choice)) for choice in (obj['selected'], obj['shadow']['would_select'])
               if choice is not None]
    if obj['sandbox'] != spec.sandbox:
        return False
    pinned = obj['shadow']['pinned']
    pin_runner, pin_effort = (pinned[field] for field in ('runner', 'effort'))
    requested, flags = effective_request(spec, pin_runner, pin_effort)
    effort = requested or pin_effort
    named_effort_change = (requested is None
                           and (classification in ('X1', 'X3', 'X4', 'X5', 'X6', 'X7', 'X8')
                                or historical and classification == 'X2')
                           and 'effort' in obj['shadow']['differs'])
    for choice, runner in choices:
        launch = choice['launch']
        if ((choice['effort'] != effort and not named_effort_change) or
                (launch == 'harness' and '--harness' not in flags) or
                (launch == 'cli' and runner == 'claude' and '--harness-only' in flags) or
                ('--exclude-runner' in flags and runner == flags[flags.index('--exclude-runner') + 1])):
            return False
    if row in ('docs-eligible', 'docs-excluded') and obj['harness_only'] is not True:
        return False
    if row == 'docs-restricted':
        return any(s['destination'] in {f'claude/{model}' for model in SONNET_MODELS}
                   and s['reason'] == 'constraint: effort unsupported' for s in obj['skips'])
    if row == 'docs-excluded':
        return obj['exclude_runner'] == 'codex' and any(
            (s['destination'], s['reason']) == ('codex/gpt-6.2-sol', 'availability: runner excluded')
            for s in obj['skips'])
    return True


def regular_stream(path, *, dir_fd=None):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(path, flags, dir_fd=dir_fd)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise ValueError('expected regular file')
    return os.fdopen(fd, 'rb')


def banner_fields(path):
    fields = {}
    inside = False
    try:
        with regular_stream(path) as stream:
            for raw in stream:
                line = raw.rstrip(b'\r\n')
                if line == b'--------':
                    if inside:
                        break
                    inside = True
                elif inside:
                    key, _, value = line.partition(b': ')
                    if key in (b'model', b'sandbox', b'reasoning effort', b'workdir'):
                        fields[key.decode()] = value.decode()
        fields['sandbox'] = fields['sandbox'].split()[0]
        if all(fields.get(k) for k in ('model', 'workdir', 'reasoning effort')):
            return fields
    except (OSError, ValueError, KeyError, IndexError):
        pass
    return {}


def launch_rows(attempt, agent, banner, cycle, session, probes, routes, has_drafter):
    if re.fullmatch(r'(?:preflight[0-9]+|clicheck[0-9]+(?:[ab](?:_screen[0-9]+)?)?)', attempt) or banner.get('workdir') in probes:
        return (), 'excluded'
    model, sandbox = banner.get('model'), banner.get('sandbox')
    effort = banner.get('reasoning effort')
    agents = {'implementation-reviewer': 'review-fable',
              'implementation-reviewer-opus': 'review-opus',
              'implementation-reviewer-sonnet': 'review-sonnet',
              'source-reader': 'source-reader', 'evidence-collector': 'evidence',
              'plan-drafter': 'plan-drafter'}
    if agent in agents:
        return [agents[agent]], ''
    alternatives = {'plan-worker': ('plan-worker', 'plan-excluded'),
                    'implementation-worker': ('impl-worker', 'docs-excluded')}
    if agent in alternatives:
        rows = [row for row in routes if row in alternatives[agent]]
        return rows, 'conflicting ROUTE rows' if len(rows) > 1 else ''
    if sandbox == 'read-only':
        if model in ASTRA_MODELS:
            return ['plan-review', 'plan-review-d'] if has_drafter else ['plan-review'], ''
        if model == 'gpt-6.2-sol' and effort == 'high' and cycle == 'review-cycle':
            return ['pr-review'], ''
        if model == 'gpt-6-luna' and effort == 'low':
            return ['extract'], ''
        if model == 'gpt-6.2-sol':
            if effort == 'medium':
                rows = [row for row in routes if row in ('extract', 'synth')]
                return rows, 'conflicting ROUTE rows' if len(rows) > 1 else ''
            if effort == 'high' and cycle == 'plan-cycle':
                return ['plan-helper'], ''
    if sandbox == WRITE:
        if model in ASTRA_MODELS:
            return ['impl-primary'], ''
        if model == 'gpt-6.2-sol':
            if session is None or session != 'none' and session == banner['workdir']:
                return ['docs-restricted', 'docs-eligible'], ''
            return ['docs-restricted'], ''
    return list(routes), 'unreadable launch class'


HEX = r'[0-9a-f]{64}'
COMMIT = r'[0-9a-f]{40}'
RANGE = rf'{COMMIT}\.\.{COMMIT}'
FIX = r'fix\d+a\d+'


def ledger_section(state):
    return state[state.index('## LEDGER') + 1:] if '## LEDGER' in state else state


def one(values, fault):
    require(len(values) == 1, fault)
    return values[0]


def evidence_bytes(path, fault):
    try:
        with regular_stream(path) as stream:
            return stream.read()
    except (OSError, ValueError) as exc:
        raise ValueError(fault) from exc


def launch_role(fields):
    if len(fields) >= 2 and fields[0] == 'launched':
        return 'codex'
    if (len(fields) == 5 and fields[0] == 'AGENT' and
            re.fullmatch(r'tokens=(?:\d+|\?) ms=(?:\d+|\?)', ' '.join(fields[3:]))):
        return fields[2].removeprefix('cycles:')
    return None


def worker_lines(lines):
    for index, line in enumerate(lines):
        fields = line.split()
        role = launch_role(fields)
        if role and (fields[0] == 'launched' or role != 'codex'):
            yield index, fields[1], role


def producing(lines, item, patch=None):
    launches = [(pos, attempt, role) for pos, attempt, role in worker_lines(lines)
                if re.fullmatch(item + r'a\d+', attempt) and role in ('implementation-worker', 'codex')]
    require(launches, 'item worker launch missing')
    if patch is None:
        patch = launches[-1][1]
    end = one([pos for pos, attempt, _ in launches if attempt == patch], 'route-patch worker launch')
    voided = {line.removeprefix('route-void ') for line in lines[:end + 1] if line.startswith('route-void ')}
    require('route-void ' + patch not in lines[end + 1:],
            'voided patch')
    cutoff = max((pos for pos, attempt, _ in launches if attempt in voided), default=-1)
    return {attempt + '/' + role for pos, attempt, role in launches if cutoff < pos <= end}


def committed(lines, item, commit=COMMIT):
    index = one([i for i, line in enumerate(lines) if re.fullmatch(f'{item} commit {commit}', line)],
                'item commit missing or ambiguous')
    marker = next((line for line in reversed(lines[:index])
                   if line.startswith(('route-patch', item + ' commit'))), '')
    match = re.fullmatch(rf'route-patch ({item}a\d+) sha=({HEX})', marker)
    require(match, 'route-patch missing or wrong item')
    require(f'{match[1]} changeset sha256 {match[2]}' in lines[:index], 'route-patch frozen sha')
    return producing(lines[:index], item, match[1])


def fix_author(lines, fix, *, delta):
    launch = one([(i, role) for i, attempt, role in worker_lines(lines)
                  if attempt == fix and role in ('codex', 'implementation-worker')], 'fix worker launch')
    identity = fix + '/' + launch[1]
    if not delta:
        return identity
    freezes = set()
    for line in lines[launch[0] + 1:]:
        freeze = re.fullmatch(rf'{fix} changeset sha256 ({HEX})', line)
        if freeze:
            freezes.add(freeze[1])
        applied = re.fullmatch(rf'{fix} patch-applied sha256 ({HEX})', line)
        if applied and applied[1] in freezes:
            return identity
    raise ValueError('fix freeze or patch-applied missing')


def external_ledger(folder, lines, source, digest, entries):
    # Validate every entry before touching the record's source path.
    require(all(path == source for path, _, _, _ in entries), 'source set differs from record')
    path = source + '/state.md'
    components(path)
    context = evidence_bytes(folder / 'hub_context.md', 'missing bindings').decode().splitlines()
    require('## Bindings' in context, 'missing bindings')
    require(context.count('## Bindings') == 1, 'ambiguous bindings')
    block = []
    for line in context[context.index('## Bindings') + 1:]:
        if line.startswith('## '):
            break
        block.append(line)
    bindings = {}
    for key in ('CYCLE_SCRATCH_ROOT', 'CYCLE_HUB_ROOT', 'READ_POLICY'):
        value = one([s[len(key)+1:] for s in block if s.startswith(key + '=')], 'missing binding ' + key)
        components(value)
        bindings[key] = value
    scratch = bindings['CYCLE_SCRATCH_ROOT']
    set_parts = relative_parts(scratch, source)
    rel = '/'.join([*set_parts, 'state.md'])
    policy = bindings['READ_POLICY']
    roots = [r for r in (scratch, bindings['CYCLE_HUB_ROOT']) if policy.startswith(r.rstrip('/') + '/')]
    require(roots, 'read policy outside roots')
    from local_lane import glob_re  # ReadSurface's component-wise policy matcher.

    with policy_file(max(roots, key=len), policy) as (_, data):
        expected = one([s.removeprefix('route policy read-policy: ') for s in lines
                        if s.startswith('route policy read-policy: ')], 'read policy digest missing')
        require(sha256(data).hexdigest() == expected, 'read policy digest mismatch')
        for line in data.decode().splitlines():
            if not line.lstrip().startswith('|'):
                continue
            cell = line.strip().split('|')[1]
            if '`' not in cell or re.search(r'\bexcept\b', re.sub(r'`[^`]*`', '', cell)):
                continue
            tokens = re.findall(r'`([^`]+)`', cell)
            require(tokens and cell.count('`') == 2 * len(tokens), 'malformed read policy')
            for token in tokens:
                require(token.strip('/') and not any(c.isspace() for c in token), 'malformed read policy')
                token = os.path.expanduser(token)
                candidate = path if token.startswith('/') else rel
                pattern = token if token.startswith('/') else '**/' + token
                require(not glob_re(pattern).fullmatch(candidate), 'state.md denied by read policy')
    with directory(scratch, set_parts) as parent, regular_stream('state.md', dir_fd=parent) as stream:
        data = stream.read()
    actual = sha256(data).hexdigest()
    require(actual == digest and all(h == actual for _, h, _, _ in entries), 'source state hash mismatch')
    return ledger_section(data.decode().splitlines())


def launch_family(launches, identity):
    role = one(launches.get(identity, []), 'launch missing or ambiguous')
    return 'openai' if role == 'codex' else 'anthropic'


def launch_index(lines):
    launches = {}
    for _, attempt, role in worker_lines(lines):
        launches.setdefault(attempt + '/' + role, []).append(role)
    return launches


def applied_authors(folder, lines):
    positions = {attempt + '/' + role: pos for pos, attempt, role in worker_lines(lines)}
    result = set()
    for index, line in enumerate(lines):
        if not line.startswith('applied '):
            continue
        match = re.fullmatch(rf'applied draft\d+a\d+ launch=(draft\d+a\d+)/(plan-drafter|plan-worker|codex) sha=({HEX})', line)
        require(match, 'invalid applied line')
        draft, role, digest = match.groups()
        kind = 'design' if role == 'plan-drafter' else 'document'
        identity = draft + '/' + role
        require(positions.get(identity, index) < index, 'applied launch missing')
        if role == 'codex':
            banner = banner_fields(folder / f'{draft}_stdout.log')
            require((banner.get('model'), banner.get('sandbox'), banner.get('reasoning effort')) ==
                    ('gpt-6.2-sol', 'read-only', 'high'), 'applied launch is not a plan assembler')
        data = evidence_bytes(folder / f'{draft}_{kind}.md', 'applied staged file unreadable')
        require(sha256(data).hexdigest() == digest, 'applied staged sha mismatch')
        result.add(identity)
    return result


def full_authors(folder, attempt, span, lines, entries, authors, sources):
    snap = re.fullmatch(r'(snapshot\d+)a(\d+)', attempt)
    require(snap, 'invalid full scope or snapshot')
    prefix = b'- Frozen head, target and merge-base SHAs: '
    with directory(folder, [snap[1]]) as parent, regular_stream(f'briefa{snap[2]}.md', dir_fd=parent) as brief:
        coord = next((line.rstrip(b'\r\n').decode() for line in brief if line.startswith(prefix)), '')
    coords = re.fullmatch(prefix.decode() + rf'head=({COMMIT}) target={COMMIT} merge-base=({COMMIT})', coord)
    require(coords and span == coords[2] + '..' + coords[1], 'full scope differs from frozen brief')
    prefix = f'route-record {snap[1]} '
    rows = [s for s in lines if s.startswith(prefix)]
    require(all(len(s.encode()) <= 160 for s in rows), 'record line exceeds ledger limit')
    record = [s[len(prefix):] for s in rows]
    require([s for s in record if s.startswith('range ')] == ['range ' + span], 'missing range record')
    source = one([s[4:] for s in record if s.startswith('set ')], 'record set missing or duplicate')
    digest = one([s[6:] for s in record if s.startswith('state ')], 'record state missing or duplicate')
    require(re.fullmatch(HEX, digest) and source != str(folder), 'invalid implementation record')
    foreign = [entry for entry in entries if entry[1] != '-']
    items = [s for s in record if s.startswith('item ')]
    if items:
        require(foreign, 'expected implementation launch missing')
    if items or foreign:
        other = external_ledger(folder, lines, source, digest, foreign)
        sources[source] = launch_index(other)
        authors[source] = set()
        for item in items:
            match = re.fullmatch(rf'item (item\d+) ({COMMIT})', item)
            require(match, 'invalid record item')
            authors[source].update(committed(other, *match.groups()))
    for s in record:
        if s.startswith('fix '):
            match = re.fullmatch(rf'fix ({FIX}) {COMMIT}', s)
            require(match, 'invalid record fix')
            authors[str(folder)].add(fix_author(lines, match[1], delta=False))


def listed_phase_items(index):
    assessment = r'(item\d+)(?:a\d+)?_assessment\.md'
    for line in index.splitlines():
        line = line.strip()
        if row := re.match(r'\|?\s*(item\d+)\s*\|', line):
            if row[1] in re.findall(r'\b' + assessment + r'\b', line):
                yield row[1]
        elif bullet := re.match(r'- \s*(?:\S*/)?' + assessment + r'(?=\s|$)', line):
            yield bullet[1]


def expected_authors(pair, ledger, index, order, cycle, entries):
    """Derive source-qualified launch IDs and families for every gated site."""
    folder, attempt = pair.folder, pair.attempt
    local = str(folder)
    lines = ledger[:index]
    sources = {local: launch_index(ledger)}
    authors = {local: set()}
    own = authors[local]
    if pair.row in ('plan-review', 'plan-review-d'):
        own.update(applied_authors(folder, lines))
    elif cycle == 'review-cycle':
        scope_index = one([i for i, s in enumerate(ledger) if s.startswith(f'route-scope {attempt} ')],
                          'route-scope missing or duplicate')
        require(scope_index < index, 'route-scope after author evidence')
        scope = ledger[scope_index]
        delta = re.fullmatch(rf'route-scope {attempt} delta ({FIX})', scope)
        if delta:
            own.add(fix_author(lines, delta[1], delta=True))
        else:
            full = re.fullmatch(rf'route-scope {attempt} full ({RANGE})', scope)
            require(full, 'invalid full scope')
            full_authors(folder, attempt, full[1], lines, entries, authors, sources)
    elif match := re.fullmatch(r'(item\d+)_xrev\d+a\d+', attempt):
        own.update(producing(ledger[:order], match[1]))
    else:
        phase = re.fullmatch(r'(phase\d+)_xrev1a\d+', attempt)
        require(phase, 'unknown review unit')
        index = evidence_bytes(folder / (phase[1] + '_assessment.md'), 'phase index unreadable')
        for item in set(listed_phase_items(index.decode())):
            if any(line.startswith(item + ' commit ') for line in lines):
                own.update(committed(lines, item))
    result = {}
    for source, ids in authors.items():
        for identity in ids:
            family = launch_family(sources[source], identity)
            if pair.row != 'plan-review-d' or identity.endswith('/plan-drafter'):
                result[source, identity] = family
    return result


def check_authors(pair, ledger, cycle, order, receipt, start):
    prefix = f'route-authors {pair.attempt} {pair.row} '
    index = one([i for i, s in enumerate(ledger) if s.startswith(prefix)], 'route-authors missing or duplicate')
    match = re.fullmatch(rf'sha=({HEX})', ledger[index][len(prefix):])
    require(match and index < min(order, pair.line.order - start), 'invalid route-authors evidence')
    path = pair.folder / f'{pair.attempt}_authors_{pair.row}.txt'
    data = evidence_bytes(path, 'author file missing or unreadable')
    require(sha256(data).hexdigest() == match[1], 'author file sha mismatch')
    entries = []
    supplied = {}
    for line in data.decode().splitlines():
        parts = line.rsplit(' ', 3)
        require(len(parts) == 4, 'invalid author entry')
        source, digest, identity, family = parts
        require((digest == '-') == (source == str(pair.folder)), 'wrong source for local author')
        require(digest == '-' or re.fullmatch(HEX, digest), 'invalid source digest')
        require((source, identity) not in supplied, 'duplicate author entry')
        entries.append(parts)
        supplied[source, identity] = family
    expected = expected_authors(pair, ledger, index, order, cycle, entries)
    require(expected and supplied.keys() == expected.keys(), 'expected launch set mismatch')
    require(supplied == expected, 'launch family mismatch')
    families = receipt.get('author_families')
    require(isinstance(families, list) and all(isinstance(f, str) for f in families)
            and len(set(families)) == len(families) and set(families) == set(supplied.values()),
            'receipt author_families mismatch')


@dataclass
class RouteLine:
    order: int
    verdict: str
    fields: dict


def historical_binding(obj, retained, frozen_version, expected_pin):
    # The pair already passed the policy digest, receipt hash and router admission checks.
    if (obj['modelrouter_version'] != frozen_version or
            router_version_key(frozen_version)[:3] >= router_version_key('0.27.0')[:3]):
        return False
    chain = obj.get('chain')
    if not isinstance(chain, list) or not chain:
        return False
    first = chain[0]
    pinned = obj['shadow']['pinned']
    return (retained.get('receipt') == obj and obj['tier'] == 'extract-cheap'
            and obj['sandbox'] == 'read-only' and obj['effort_requested'] is None
            and first.get('index') == 0 and first.get('destination') == 'codex/gpt-6-luna'
            and (first.get('runner'), first.get('model'), first.get('effort')) == ('codex', 'gpt-6-luna', 'low')
            and (pinned['runner'], pinned['model'], pinned['effort']) == expected_pin)


@dataclass
class Pair:
    folder: Path
    attempt: str
    launch_id: str
    row: str
    line: RouteLine | None
    banner: dict
    fault: str
    digest: str = ''
    classification: str = ''
    outside: bool = False
    modelrouter_version: str = ''

    @property
    def receipt(self):
        return self.folder / f'{self.attempt}_route_{self.row}.json'

    def judge(self, policy, versions, seen, ledger, cycle, order, start, frozen_version):
        if self.line is None:
            self.fault = self.fault or 'missing ROUTE line'
        elif self.line.verdict not in ('agree', 'differ', 'none'):
            self.fault = self.fault or self.line.verdict or 'missing verdict'
        try:
            with regular_stream(self.receipt) as stream:
                data = stream.read()
            obj = json.loads(data)
            identity = obj['route_id']
            require(re.fullmatch('[0-9a-f]{32}', identity), 'invalid route_id')
            require(identity not in seen, 'duplicate route_id')
            # The first pair owns this call even if another check holds it.
            seen.add(identity)
            if self.fault:
                return
            require(policy != 'unknown', 'unknown preflight digest')
            with regular_stream(self.folder / f'{self.attempt}_renv_{self.row}.json') as stream:
                retained = envelope(stream.read())
            self.digest = sha256(data).hexdigest()
            prefix = self.line.fields.get('sha')
            require(prefix and self.digest.startswith(prefix) and self.digest == retained['receipt_sha256'],
                    'receipt digest mismatch')
            require(obj['schema_version'] == 2 and obj['kind'] == 'tier-route' and obj['mode'] == 'explain'
                    and obj['role'] == self.row, 'receipt schema, mode or role mismatch')
            self.modelrouter_version = obj['modelrouter_version']
            require(self.modelrouter_version in versions, 'unvalidated router version')
            require(obj['policy']['sha256'] == policy, 'policy digest mismatch')
            if self.banner:
                pinned = obj['shadow']['pinned']
                require((pinned['model'], pinned['effort']) ==
                        (self.banner['model'], self.banner['reasoning effort']), 'banner pin mismatch')
            if ROWS[self.row].gate:
                check_authors(self, ledger, cycle, order, obj, start)
            historical = False
            if self.row == 'extract' and self.banner.get('model') == 'gpt-6-luna':
                historical = historical_binding(obj, retained, frozen_version, ('codex', 'gpt-6-luna', 'low'))
                require(historical, 'invalid historical extraction')
            elif self.row == 'source-reader' and (obj['shadow']['would_select'] or {}).get('model') == 'gpt-6-luna':
                historical = historical_binding(obj, retained, frozen_version, ('claude', 'claude-haiku-5-5', 'low'))
            self.classification = classify(self.row, obj, historical=historical)
            self.outside = not within_row(self.row, obj, self.classification, historical=historical)
        except OSError as exc:
            self.fault = self.fault or f'{Path(exc.filename).name}: {exc.strerror}'
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            self.fault = self.fault or str(exc)


def local_marker_exists(folder, attempt):
    for suffix in ('cmd.txt', 'meta.json', 'error.json'):
        try:
            if stat.S_ISREG((folder / f'{attempt}_local_{suffix}').lstat().st_mode):
                return True
        except FileNotFoundError:
            continue
    return False


def read_set(folder, versions, seen, groups, report):
    with regular_stream(folder / 'state.md') as stream:
        state = stream.read().decode().splitlines()
    section = None
    cycle, session = 'unknown', None
    launches, routes = {}, {}
    preflight = None
    # A bare ledger is also readable (checkpoint ledger appends to state.md).
    has_sections = '## LEDGER' in state
    for index, line in enumerate(state):
        if section != '## LEDGER' and line.startswith('## '):
            section = line
        if line.startswith('Cycle: ') and (section == '## RESUME' or not has_sections):
            cycle = line.removeprefix('Cycle: ')
        if line.startswith('route session worktree: ') and session is None:
            session = line.removeprefix('route session worktree: ')
        if has_sections and section != '## LEDGER':
            continue
        parts = line.split()
        if len(parts) < 2 or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]*', parts[1]):
            continue
        kind, attempt = parts[:2]
        role = launch_role(parts)
        if role:
            launches.setdefault((attempt, role), (index, role if kind == 'AGENT' else None))
        elif kind == 'ROUTE' and len(parts) >= 3:
            row, _, verdict = parts[2].partition('/')
            fields = dict(part.split('=', 1) for part in parts[3:] if '=' in part)
            record = RouteLine(index, verdict, fields)
            if row == 'status':
                if preflight is None:
                    preflight = record
            elif re.fullmatch('[a-z][a-z0-9-]{0,15}', row):
                routes.setdefault(attempt, {}).setdefault(row, record)

    shadowed = preflight is not None and preflight.verdict == 'ok'
    policy = 'unknown'
    frozen_version = None
    if shadowed:
        try:
            with regular_stream(folder / 'route_status.json') as stream:
                saved = json.load(stream)
                digest = saved['policy']['sha256']
                if saved.get('modelrouter_version') == preflight.fields.get('ver'):
                    frozen_version = saved.get('modelrouter_version')
            prefix = preflight.fields.get('pol')
            if re.fullmatch('[0-9a-f]{64}', digest) and prefix and digest.startswith(prefix):
                policy = digest
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            pass
    report.append(f"- {folder} | {'shadowed' if shadowed else 'unshadowed'} | digest={policy} | "
                  f"cycle={cycle} | session-worktree={session or 'unrecorded'}")
    if not shadowed:
        return 0
    if policy == 'unknown':
        report.append('  - Preflight fault: missing, unreadable or inconsistent policy digest')
    ledger = ledger_section(state)
    start = len(state) - len(ledger)
    local_calls = {m[1] for line in ledger if (m := re.match(r'(?:LOCAL|SCREEN|ANCHORS) (\S+) ', line))}
    for path in sorted(folder.glob('*_exit')):
        attempt = path.name[:-5]
        if re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]*', attempt) and stat.S_ISREG(path.lstat().st_mode):
            if attempt in local_calls or local_marker_exists(folder, attempt):
                report.append(f'  - {attempt}/codex excluded')
                continue
            launches.setdefault((attempt, 'codex'), (len(state), None))
    probes = set()
    probe_map = folder / 'probes.tsv'
    probe_fault = ''
    try:
        with regular_stream(probe_map) as stream:
            probe_lines = stream.read().decode().splitlines()
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) else str(exc)
        probe_fault = f'probes.tsv: {reason}'
        report.append(f'  - Preflight fault: {probe_fault}')
    else:
        for line in probe_lines:
            key, _, root = line.partition('\t')
            if key in ('writeprobe', 'writeprobe2'):
                probes.add(root)
    pairs = []
    unattributed = 0
    first_drafter = min((pos for pos, role in launches.values() if role == 'plan-drafter'),
                        default=len(state) + 1)
    for (attempt, name), (order, agent) in launches.items():
        launch_id = f'{attempt}/{name}'
        banner = banner_fields(folder / f'{attempt}_stdout.log') if agent is None else {}
        lines = routes.get(attempt, {})
        has_drafter = first_drafter < order
        rows, reason = launch_rows(attempt, agent, banner, cycle, session, probes, lines, has_drafter)
        if 'plan-review' in rows and not has_drafter:
            report.append(f'  - {launch_id} no design-only comparison')
        if not rows:
            if reason != 'excluded':
                reason = 'unattributed'
                unattributed += 1
            report.append(f'  - {launch_id} {reason}')
        for row in rows:
            line = lines.get(row)
            pair = Pair(folder, attempt, launch_id, row, line, banner, probe_fault or reason)
            pairs.append((line.order if line else order, pair, order - start))
    for _, pair, order in sorted(pairs, key=lambda entry: entry[0]):
        pair.judge(policy, versions, seen, ledger, cycle, order, start, frozen_version)
        groups.setdefault((pair.row, policy), []).append(pair)
    return unattributed


def version_order(version):
    key = router_version_key(version)
    return (key is None, key, version)


def summary(sets, versions):
    groups, seen = {}, set()
    report = ['# Route summary', '', 'No count is a decision. The approver records Accept, Hold or Rollback.',
              '', '## Sets', '', 'Launch evidence excludes local-lane calls and synthetic probes. '
              'In every set, it excludes attempts by name, namely `preflight<n>` probes and historical CLI-check IDs '
              'from sets created before the 0.24.1 drop (`clicheck<n>`, `clicheck<n>a`, or `clicheck<n>b`, '
              'with an optional `_screen<m>` suffix on the `a` and `b` forms).', '']
    try:
        folders = [folder.resolve(strict=True) for folder in sets]
        if len(folders) != len(set(folders)):
            return 2
        unattributed = sum(read_set(folder, versions, seen, groups, report) for folder in folders)
    except (OSError, ValueError, RuntimeError):
        return 2
    totals = dict.fromkeys(('complete', 'hold', 'ruling', 'short'), 0)
    report.extend(('', '## Evidence groups', ''))
    for (row, digest), pairs in groups.items():
        qualified = [p for p in pairs if not p.fault]
        contributors = {p.folder for p in qualified}
        sets_count = len(contributors)
        if (len(qualified) < len(pairs) or any(p.classification == 'unnamed' for p in qualified)
                or any(p.outside for p in qualified)):
            result = 'hold'
        elif len(qualified) < 3 or sets_count < 2:
            result = 'short'
        elif any(p.classification != 'agree' for p in qualified):
            result = 'ruling'
        else:
            result = 'complete'
        totals[result] += 1
        report.append(f'- {row} {digest} {result} receipts={len(qualified)} sets={sets_count}')
        counted_versions = sorted({p.modelrouter_version for p in qualified}, key=version_order)
        report.append('  - versions: ' + (', '.join(counted_versions) or 'none'))
        report.extend(f'  - contributing set: {folder}' for folder in folders if folder in contributors)
        if row in ROWS and ROWS[row].shadow_only:
            report.append('  - shadow-only comparison that supports no Accept')
        for p in pairs:
            if p.fault:
                report.append(f'  - {p.folder}/{p.launch_id}: {p.fault}')
                continue
            if p.classification != 'agree':
                label = 'unnamed difference' if p.classification == 'unnamed' else p.classification
                report.append(f'  - {label}: {p.receipt} sha256={p.digest}')
            if p.outside:
                report.append(f'  - {p.receipt}: selection outside the row')
    counts = ' '.join(f'{key}={value}' for key, value in totals.items())
    report.extend(('', f'ROUTE-SUMMARY groups={len(groups)} {counts} unattributed={unattributed}'))
    print(*report, sep='\n')
    return 0


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('rows')
    commands.add_parser('summary').add_argument('sets', nargs='+', type=Path)
    for command in ('status', 'explain'):
        sub = commands.add_parser(command)
        sub.add_argument('set_dir')
        sub.add_argument('id')
        if command == 'explain':
            sub.add_argument('--row', required=True, choices=ROWS)
            sub.add_argument('--pin', required=True)
            group = sub.add_mutually_exclusive_group()
            group.add_argument('--author-family', action='append', choices=('openai', 'anthropic', 'google'))
            group.add_argument('--no-family', action='store_true')
    args = parser.parse_args(sys.argv[3:])
    args.versions = RouterVersions(sys.argv[1], sys.argv[2].split())
    if args.command == 'rows':
        for row, spec in ROWS.items():
            print(row + ' (shadow-only)' if spec.shadow_only else row)
        return 0
    if args.command == 'summary':
        return summary(args.sets, args.versions)
    if os.getenv('CYCLE_ROUTER') != 'shadow' or Path(args.set_dir).parent.name == 'spec-cycle':
        return 99
    if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,39}', args.id) or any(
            mark in args.id for mark in ('_route_', '_renv_', '_rerr_')):
        return 2
    args.set_dir = args.set_dir.rstrip('/') or '/'
    args.folder = Path(args.set_dir)
    with set_guard(args.folder):
        pass
    if args.command == 'status':
        if not all((args.folder / name).is_file() for name in ('state.md', 'repos.tsv')):
            return 2
        return status(args)
    return explain(args)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except ClaimError as exc:
        print(exc)
        sys.exit(exc.code)
