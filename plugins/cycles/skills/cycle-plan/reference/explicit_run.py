"""Explicit-run request construction, supervision and offline verification."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
from set_guard import ClaimError, set_guard
import run_log


HERE = Path(__file__).resolve().parent
SET_KINDS = {'plan-cycle', 'implementation-cycle', 'review-cycle', 'spec-cycle'}
RESEARCH_KINDS = {'plan-cycle', 'implementation-cycle', 'review-cycle'}
WORKTREE_KINDS = {'implementation-cycle', 'review-cycle'}
EXIT = dict(completed=0, refused=2, failed=3, invalid=4, drift=4, untrusted=5)


def router_version_key(version):
    if not isinstance(version, str):
        return None
    match = re.fullmatch(r'([0-9]+)\.([0-9]+)\.([0-9]+)(?:(a|b|rc)([0-9]+))?', version)
    if not match:
        return None

    def number(digits):
        # Compare arbitrary-length decimal components without an int conversion limit.
        digits = digits.lstrip('0')
        return len(digits), digits

    major, minor, patch, phase, serial = match.groups()
    return (number(major), number(minor), number(patch),
            ('a', 'b', 'rc', None).index(phase), number(serial or '0'))


def router_banner(stdout):
    version = stdout.strip().removeprefix(b'modelrouter ').decode('ascii', errors='replace')
    return version if router_version_key(version) is not None else '-'


class RouterVersions:
    def __init__(self, floor, legacy=()):
        self.floor = router_version_key(floor)
        self.legacy = legacy

    def __contains__(self, version):
        key = router_version_key(version)
        return key is not None and self.floor is not None and (key >= self.floor or version in self.legacy)


class Refusal(ValueError):
    pass


class StateLocationRefusal(Refusal):
    pass


def need(condition, reason):
    if not condition:
        raise Refusal(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                       allow_nan=False) + '\n').encode()


def field(value, missing='-', limit=32):
    if value is None:
        return missing
    value = str(value)
    return value if len(value) <= limit and re.fullmatch(r'[A-Za-z0-9._-]+', value) else 'long'


def read_json(path):
    try:
        if path.is_symlink() or not path.is_file():
            return {}
        obj = json.loads(path.read_bytes())
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def publish(path, obj, replace=False, on_published=None):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(canonical(obj))
            f.flush()
            os.fsync(f.fileno())
            if replace:
                os.replace(tmp, path)
            else:
                os.link(tmp, path)
            if on_published is not None:
                on_published()
            fd = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)


def safe_dir(path, mask):
    s = path.lstat()
    return stat.S_ISDIR(s.st_mode) and s.st_uid == os.getuid() and not s.st_mode & mask


# Research callers retain their three supported set kinds.
def environment(folder, spelling, kinds=RESEARCH_KINDS):
    try:
        resolved = str(folder.resolve(strict=True))
        need(spelling in (resolved, resolved + '/') and folder.parent.name in kinds, 'set')
        root = folder.parent.parent
        need(all(safe_dir(p, 0o002) for p in (folder, folder.parent, root)), 'set')
        envroot = os.getenv('CYCLE_SCRATCH_ROOT')
        if envroot:
            need(os.path.isabs(envroot) and Path(envroot).resolve() == root, 'set')
        context = folder / 'hub_context.md'
        need(context.is_file() and not context.is_symlink(), 'set')
        lines = context.read_text().splitlines()
        need(lines.count('## Bindings') == 1, 'set')
        values = {}
        for line in lines[lines.index('## Bindings') + 1:]:
            if line.startswith('## '):
                break
            key, sep, val = line.partition('=')
            if sep:
                values[key] = val if key not in values else None
        frozen = values.get('CYCLE_SCRATCH_ROOT')
        if 'CYCLE_SCRATCH_ROOT' in values:
            need(frozen and os.path.isabs(frozen) and Path(frozen).resolve() == root, 'set')
        need(envroot or frozen, 'set')
        return values
    except (OSError, RuntimeError, UnicodeError):
        raise Refusal('set') from None


def options(argv):
    pairs = iter(argv[1:])
    return {key[2:].replace('-', '_'): val for key, val in zip(pairs, pairs)}


def cell_name(req):
    parts = (req['tool'], req['model'], req['effort'], req['sandbox'],
             'caller' if req['workdir'] else 'throwaway', req['web'], req['service_tier'])
    return '/'.join(str(value or 'none') for value in parts)


def build_request(argv, prompt, router, role, identifier=None):
    """Build from the logical argv and prompt bytes, including partial refusal argv."""
    opt = options(argv)
    req = {k: opt.get(k) for k in ('tool', 'model', 'effort', 'sandbox', 'workdir',
                                    'service_tier', 'data_class', 'lifecycle', 'timeout')}
    req.update(schema='run-request-1', id=opt.get('id', identifier or '').split('/')[-1],
               role=role, web=opt.get('web', 'none'), router=router, argv=list(argv))
    req['paths'] = {k: opt.get(k) for k in ('artifact_root', 'output', 'receipt', 'exit_file', 'log')}
    req['prompt'] = dict(path=opt.get('prompt'), bytes=len(prompt), sha256=digest(prompt))
    req['cell'] = cell_name(req)
    return req


def research_argv(destination, timeout, tail):
    need(destination in {'codex-search', 'claude-search', 'claude-fetch'}, 'role')
    keys = tail[::2]
    need(len(tail) % 2 == 0 and len(set(keys)) == len(keys) and
         set(keys) <= {'--id','--prompt','--output','--receipt','--exit-file','--log','--artifact-root'}, 'path')
    tool = destination.split('-')[0]
    model, effort = ('gpt-6.2-sol', 'medium') if tool == 'codex' else ('claude-haiku-5-5', 'low')
    return ['run', '--tool', tool, '--model', model, '--effort', effort, '--sandbox', 'read-only',
            '--web', 'search+fetch' if destination == 'claude-fetch' else 'search', '--data-class',
            'public', '--lifecycle', 'background', '--timeout', str(timeout), *tail]


def role_model(role, tier, sandbox, wait):
    cells = {'primary': ('gpt-6.3-astra', {'medium','high','xhigh','max'}, {'read-only','workspace-write'}),
             'helper-read': ('gpt-6.2-sol', {'medium'}, {'read-only'}),
             'plan-helper': ('gpt-6.2-sol', {'high'}, {'read-only'}),
             'pr-review': ('gpt-6.2-sol', {'high'}, {'read-only'}),
             'docs-helper': ('gpt-6.2-sol', {'medium'}, {'workspace-write'})}
    need(role in cells, 'role')
    model, efforts, sandboxes = cells[role]
    need(tier in efforts and sandbox in sandboxes, 'role')
    need(wait in {'foreground','background'} and
         (wait != 'foreground' or role == 'helper-read'), 'wait')
    return model


def identity(pid):
    data = Path(f'/proc/{pid}/stat').read_text()
    return dict(pid=pid, start_ticks=int(data.rsplit(')', 1)[1].split()[19]),
                boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip())


def alive(record):
    try:
        pid = record['pid']
        return type(pid) is int and all(record.get(k) == v for k,v in identity(pid).items())
    except (OSError, IndexError, KeyError, ValueError, TypeError):
        return False


class Accessor:
    def __init__(self, versions=None, configurations=None,
                 variants=(('0.26.0','codex-run/2'),)):
        self.versions = versions if versions is not None else RouterVersions('0.26.0')
        self.variants = [(router_version_key(start)[:3], name) for start, name in variants]
        config = configurations if configurations is not None else json.loads((HERE/'run_configs.json').read_bytes())
        self.cells = {c['cell']:c for c in config['cells']}

    def admission(self, req, receipt):
        record = receipt_admission(receipt)
        if admission_status(record) in ADMISSION_STATES:
            return record
        return None

    def path(self, logical):
        return Path(logical)


def file_evidence(logical, access, numeric=False):
    entry = dict(path=logical, state='absent')
    if not logical:
        return entry
    path = access.path(logical)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return entry
    except OSError:
        return dict(path=logical, state='present', unreadable=True)
    try:
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                return dict(path=logical, state='present', unreadable=True)
            entry.update(state='present', bytes=info.st_size,
                         sha256=hashlib.file_digest(stream, 'sha256').hexdigest())
            if numeric:
                stream.seek(0)
                raw = stream.read(32)
                entry['number'] = (int(raw) if len(raw) == info.st_size and
                                   re.fullmatch(rb'[0-9]+\n?', raw) else None)
    except OSError:
        return dict(path=logical, state='present', unreadable=True)
    finally:
        os.close(fd)
    return entry


def evidence(req, access):
    paths = req['paths']
    logical = dict(output=paths['output'], receipt=paths['receipt'], exit=paths['exit_file'],
                   log=paths['log'], events=paths['log'] + '.events' if paths['log'] else None)
    return {key:file_evidence(path, access, key == 'exit') for key,path in logical.items()}


def parse_line(line):
    if not (len(line) <= 2048 and line.endswith(b'\n') and line.count(b'\n') == 1):
        return {}
    try:
        data = json.loads(line)
        if (data['kind'] == 'run-result' and all(type(data[k]) is int and data[k] == 1
                for k in ['schema','schema_version'])):
            return data
    except (ValueError, KeyError, TypeError, RecursionError):
        pass
    return {}


def proc_matches(proc, data):
    return (proc.get('source') in ('capture-kit','wrapper') and proc.get('schema') == 'run-procexit-1'
            and proc.get('signal') is None and type(proc.get('exit')) is int
            and type(data.get('exit_code')) is int and proc['exit'] == data['exit_code'])


def receipt_admission(receipt):
    record = receipt.get('tool_admission')
    return record | {'source':'receipt'} if isinstance(record,dict) else None


def trust(req, receipt, accessor, cfg):
    cell = accessor.cells.get(req['cell'])
    if not cell or req['cell'] != cell_name(req):
        return None
    router = receipt['modelrouter_version']
    release = router_version_key(router)[:3]
    variant = next((name for start,name in accessor.variants if release >= start), None)
    if variant is None:
        return None
    entry = cell['variants'].get(variant if req['tool'] == 'codex' else req['tool'])
    version = receipt['tool_version']
    fields = canonical(receipt['config']['fields'])
    if (not entry or not isinstance(version,str) or not version
            or canonical(entry['fields'] | {'tool_version':version}) != fields
            or digest(fields) != cfg
            or (version == entry['fields']['tool_version'] and cfg != entry['sha256'])):
        return None
    return accessor.admission(req, receipt)


ADMISSION_STATES = ('proved', 'untested', 'admitted')


def admission_status(record):
    status = record.get('status') if isinstance(record, dict) else None
    return status if status in ADMISSION_STATES else '-'


def warning_code(code):
    return code if code.isprintable() and not any(c.isspace() or c == ',' for c in code) else 'long'


def admission_line(printed, verdict, admission, warnings, *, unreadable=False):
    status = admission_status(admission) if verdict != 'invalid' else '-'
    if unreadable:
        status = 'unreadable'
    printed += f" adm={status} warn="
    codes = ','.join(map(warning_code, warnings)) or '-'
    printed += codes if not warnings or len(printed.encode()) + len(codes.encode()) < 159 else f'+{len(warnings)}'
    while len(printed.encode()) >= 159:
        values = re.finditer(r'(?<=RUN )[\w.-]{2,}|(?<=out=)[\w.-]{2,}|(?<=rcpt=)[\w.-]{2,}', printed)
        longest = max(values, key=lambda m: len(m[0]), default=None)
        if longest is None:
            break
        printed = printed[:longest.start()] + ('long' if len(longest[0]) > 4 else '-') + printed[longest.end():]
    return printed


def verify_capture(request, line, accessor):
    """Verify supplied logical paths. All captured path strings are comparison-only."""
    req = request
    paths = req['paths']
    root = Path(paths['artifact_root'])
    id_ = req['id']
    proc = read_json(accessor.path(str(root/f'{id_}_run_procexit.json')))
    data = parse_line(line)
    checks = data.get('checks') or {}
    step = 1
    verdict = 'invalid'
    ms = None
    ev = None
    admission = None
    warnings = []
    try:
        need(data, 'invalid')
        step = 2
        need(proc_matches(proc, data), 'held')
        step = 3
        refused = data['outcome'] == 'refused'
        need(not refused or data['exit_code'] == 2, 'held')
        if not refused or data.get('receipt') is not None:
            step = 4
            receipt_path = accessor.path(paths['receipt'])
            need(not receipt_path.is_symlink() and receipt_path.is_file(), 'invalid')
            raw = receipt_path.read_bytes()
            receipt = json.loads(raw)
            need(digest(raw) == data['receipt']['sha256'] and receipt['kind'] == 'run' and
                 type(receipt['schema_version']) is int and receipt['schema_version'] == 1
                 and receipt['run_id'] == data['run_id'], 'invalid')
            step = 5
            opt = options(req['argv'])
            need(receipt['modelrouter_version'] == req['router']['version'] in accessor.versions, 'drift')
            need(all(receipt[k] == req[k] for k in ('tool','model','effort','sandbox','data_class','lifecycle'))
                 and all(data[k] == receipt[k] for k in ('tool','model','effort','tool_version'))
                 and receipt['tool_version_after'] in (None, receipt['tool_version'])
                 and receipt['destination'] == req['tool']+'/'+req['model']
                 and receipt['workdir']['policy'] == ('caller' if req['workdir'] else 'throwaway')
                 and receipt['id'] == opt['id']
                 and all(receipt['prompt'][k] == req['prompt'][k] for k in ('bytes','sha256'))
                 and all(receipt['switches'][k] == v for k,v in
                         dict(web=req['web'],service_tier=req['service_tier'],blocked_tools=[],
                              wake=None,allowance_min={}).items()), 'invalid')
            receipt_warnings = receipt.get('warnings',[])
            need(isinstance(receipt_warnings,list) and
                 all(isinstance(code,str) and code for code in receipt_warnings), 'invalid')
            ms = receipt.get('elapsed_ms')
        if refused:
            need(isinstance(data.get('refusal'),str) and data['refusal'], 'invalid')
            if data.get('receipt') is not None:
                need(receipt['outcome'] == 'refused' and receipt['refusal']['code'] == data['refusal'], 'invalid')
                admission = receipt_admission(receipt)
                warnings = receipt_warnings
            verdict = 'refused'
        else:
            need(receipt['outcome'] == data['outcome'], 'invalid')
            step = 6
            expected = dict(output=paths['output'], log=paths['log'], exit_file=paths['exit_file'],
                            run_record=paths['receipt']+'.run')
            if req['web'] == 'none' and receipt['paths']['events'] is not None:
                expected['events'] = paths['log']+'.events'
            if data['output'] is None:
                need(receipt['output'] is None, 'invalid')
                del expected['output']
            comparisons = [(receipt['paths'][k],v) for k,v in expected.items()]
            comparisons.append((data['receipt']['path'],paths['receipt']))
            if data['output'] is not None:
                comparisons.extend((obj['path'],paths['output']) for obj in (data['output'],receipt['output']))
            need(len(receipt['artifact_roots']) == 1, 'invalid')
            comparisons.extend((x,str(root)) for x in receipt['artifact_roots'])
            if req['workdir']:
                comparisons.append((receipt['workdir']['path'],req['workdir']))
            need(all(x in (v,'[redacted]') for x,v in comparisons), 'invalid')
        if not refused or (data.get('receipt') is not None and req['web'] != 'none'):
            step = 7
            ev = evidence(req, accessor)
            need(ev['receipt']['sha256'] == digest(raw), 'invalid')
            if req['web'] != 'none':
                formats = {('claude','search'):'claude-web-events/1',
                           ('claude','search+fetch'):'claude-web-events/1',
                           ('codex','search'):'codex-web-log/1'}
                required = formats[req['tool'],req['web']]
                events = receipt['events']
                path = receipt['paths']['events']
                if events is not None or path is not None:
                    need(path in (ev['events']['path'],'[redacted]'), 'invalid')
                if events is None:
                    need(receipt['outcome'] != 'completed', 'invalid')
                else:
                    need(events['format'] == required and type(events['bytes']) is int, 'invalid')
                    artifacts = ('events','log') if req['tool'] == 'codex' else ('events',)
                    need(all(ev[name][key] == events[key] for name in artifacts
                             for key in ('bytes','sha256')), 'invalid')
        if not refused:
            output = ev['output']
            checked = (entry for key,entry in ev.items() if key != 'output' or data['output'] is not None)
            need(all(not e.get('unreadable') for e in checked) and
                 type(data.get('child_exit')) in (int,type(None)) and ev['exit']['number'] is not None and
                 (data['output'] is None or all(output[k] == obj[k] for obj in (data['output'],receipt['output']) for k in ('bytes','sha256')))
                 and ev['exit']['number'] == (data['exit_code'] if data['child_exit'] is None else data['child_exit']), 'invalid')
            step = 8
            cfg = digest(canonical(receipt['config']['fields']))
            need(cfg == receipt['config']['sha256'] == data['config_sha256'] and
                 receipt['config']['fields']['tool_version'] == receipt['tool_version'], 'invalid')
            step = 9
            warnings = receipt_warnings
            admission = trust(req, receipt, accessor, cfg)
            need(admission, 'untrusted')
            step = 10
            verdict = 'failed' if data['exit_code'] else 'completed'
    except Refusal as exc:
        verdict = str(exc)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        verdict = 'invalid'
    if verdict == 'held':
        return dict(verdict=verdict,step=step)
    def prefix(obj):
        value = obj.get('sha256') if isinstance(obj,dict) else None
        return value[:12] if isinstance(value,str) and re.fullmatch('[0-9a-f]{64}',value) else '-'
    if not isinstance(checks,dict):
        checks = {}
    details = (f"exit={field(data.get('exit_code'),limit=3)} ref={field(data.get('refusal'))} "
               f"out={prefix(data.get('output'))} rcpt={prefix(data.get('receipt'))} "
               f"cfg={prefix({'sha256':data.get('config_sha256')})} chk={field(checks.get('verdict'),limit=5)} "
               f"bw={field(checks.get('bwrap'),limit=5)} ms={field(ms,'?',limit=9)}")
    printed = f'RUN {field(id_)} done/{verdict} {details}'
    printed = admission_line(printed, verdict, admission, warnings)
    return dict(verdict=verdict, step=step, line=printed, exit=EXIT[verdict], outcome=data.get('outcome'),
                child_exit=data.get('child_exit'), checks_failed=checks.get('failed'), checks_verdict=checks.get('verdict'), bwrap=checks.get('bwrap'), process_exit=proc.get('exit'),
                source=proc.get('source'), admission=admission, warnings=warnings, evidence=ev or evidence(req,accessor))


def in_repository(root):
    for parent in (root,*root.parents):
        marker = parent/'.git'
        if (marker/'HEAD').is_file() or (marker.is_file() and marker.stat().st_size):
            return True
    return False


def safe_artifact_root(root):
    home = Path.home()
    protected = [home/name for name in ('.ssh','.gnupg','.codex','.claude','.config/modelrouter')]
    return (safe_dir(root,0o002) and root.resolve() == root and not in_repository(root)
            and all(disjoint(root,p) for p in protected))


def disjoint(a, b):
    return not (a.is_relative_to(b) or b.is_relative_to(a))


def read_request(artifact, identifier):
    req = read_json(artifact/f'{identifier}_run_request.json')
    try:
        paths = req['paths']
        if (req['schema'] != 'run-request-1' or req['id'] != identifier
                or paths['artifact_root'] != str(artifact)):
            return {}
        if (not isinstance(req['router']['state_dir'], str) or not isinstance(req['argv'],list)
                or not isinstance(req['prompt'],dict)):
            return {}
        for k in ('receipt','exit_file','log','output'):
            p = Path(paths[k])
            if p.parent.resolve() != p.parent or artifact not in p.parents:
                return {}
        return req
    except (TypeError,KeyError,ValueError,OSError,RuntimeError):
        return {}


def read_identities(folder, artifact, identifier, req):
    base = artifact/f'{identifier}_receipt.json'
    receipt = Path(req['paths']['receipt']) if req else base
    record = Path(str(receipt)+'.run')
    rec = read_json(record)
    spawn = read_json(artifact/f'{identifier}_run_spawn.json')
    live = alive(spawn) or alive(rec.get('supervisor',{}))
    run_id = rec.get('run_id')
    prefix = field(run_id[:12] if isinstance(run_id,str) else None)
    return live, prefix, receipt, rec


def confirm_failure(folder, artifact, identifier, live, prefix, deadline=None, read_at=None):
    def read_live():
        req = read_request(artifact,identifier)
        return read_identities(folder,artifact,identifier,req)[:2]

    if live is None:
        live, prefix = read_live()
        read_at = time.monotonic()
    while True:
        if live:
            if deadline is None or time.monotonic() >= deadline:
                return live, prefix
            time.sleep(max(0, min(read_at + 1, deadline) - time.monotonic()))
        else:
            time.sleep(2)
        was_live = live
        live, prefix = read_live()
        read_at = time.monotonic()
        if not live and not was_live:
            return live, prefix


def failure_result(live, prefix, observer_exit, refusal):
    if live:
        return f'running obs=- run={prefix}',20
    return f'held obs={observer_exit} run={prefix} ref={field(refusal)} adm=- warn=-',23


class Client:
    def __init__(self, folder, identifier, bindings, versions, accessor=None, pause=None, configurations=None):
        self.folder = folder
        self.artifact = folder
        self.id = identifier
        self.root = folder.parent.parent
        self.state = self.root/'run-state'
        self.bindings = bindings
        self.versions = versions
        self.access = accessor or Accessor(versions, configurations)
        self.pause = pause
        self.launch_holds_on_failure = False
        self.version_exit = '-'
        self.observer_exit = '-'
        self.snapshot_live = None
        self.snapshot_time = None
        self.run_prefix = '-'
        self.refusal = None

    def report_failure(self):
        self.log_held(self.snapshot_live)
        return self.print(*failure_result(self.snapshot_live,self.run_prefix,self.observer_exit,self.refusal))

    def log_run(self, req, outcome, why='-', suffix='verdict.json'):
        identifier = self.id if self.artifact == self.folder else 'research/' + self.id
        # The hash of the prompt tells a set apart from an older one of the same name, unless the prompt is the same too.
        run = dict(req, set=f'{self.folder.parent.name}/{self.folder.name}', id=identifier, prompt=req['prompt']['sha256'])
        try:
            finished = datetime.datetime.fromtimestamp(self.file('verdict.json').stat().st_mtime, datetime.UTC)
        except FileNotFoundError:
            finished = None
        run_log.record(self.state, run, outcome, why, self.file(suffix), finished)

    def note_run(self, *args):
        # The log never changes the result of a run.
        try:
            self.log_run(*args)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            try:
                print('RUNLOG unavailable', file=sys.stderr, flush=True)
            except OSError:
                pass

    def log_held(self, live):
        try:
            req = None if live else self.load_request()
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return
        if req and not os.path.lexists(self.file('verdict.json')):
            self.note_run(req, 'held', field(self.refusal), 'request.json')

    def reject(self, why):
        need(why in run_log.REASONS, 'reason')
        req = self.load_request()
        verdict = read_json(self.file('verdict.json'))
        need(req and verdict.get('verdict') == 'completed'
             and not os.path.lexists(self.file('quarantine.json')), 'verdict')
        with set_guard(self.folder):
            try:
                # The verdict first: a later status must not put it after the judgment.
                self.log_run(req, 'completed')
                self.log_run(req, 'rejected', why)
            except OSError:
                raise Refusal('log') from None
        return self.print(f'rejected why={why}', 0)

    def file(self, suffix):
        return self.artifact/f'{self.id}_run_{suffix}'

    def print(self, status, code):
        print(f'RUN {field(self.id)} {status}', flush=True)
        return code

    def mapped_roots(self):
        repos, fixed = set(), set()
        for line in (self.folder/'repos.tsv').read_text().splitlines():
            if not line.strip() or line.startswith('#'):
                continue
            key, sep, name = line.partition('\t')
            need(sep and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*',key) and
                 os.path.isabs(name) and '\t' not in name, 'state')
            repos.add(Path(name).resolve())
            fixed.update((self.root/k/'wt'/key).resolve() for k in WORKTREE_KINDS)
        return repos, fixed

    def router(self, argv, request=None):
        interpreter = self.bindings.get('CYCLE_RUN_PYTHON') or ''
        need(os.path.isabs(interpreter) and os.path.isfile(interpreter) and os.access(interpreter, os.X_OK), 'bindings')
        repos, fixed = self.mapped_roots()
        hub = self.bindings.get('CYCLE_HUB_ROOT') or ''
        need(os.path.isabs(hub), 'bindings')
        roots = {self.folder,Path(hub).resolve()} | repos | fixed
        state_dir = request['router']['state_dir'] if request else str(self.state)
        if state_dir != str(self.state):
            raise StateLocationRefusal('state')
        if request and request['workdir']:
            roots.add(Path(request['workdir']).resolve())
        try:
            need(not self.state.is_symlink() and self.state.resolve() == self.state
                 and all(disjoint(self.state,p) for p in roots), 'state')
            self.state.mkdir(mode=0o700,exist_ok=True)
            need(safe_dir(self.state,0o022),'state')
        except (Refusal,OSError,RuntimeError):
            raise StateLocationRefusal('state') from None
        env = os.environ.copy()
        env['MODELROUTER_STATE_DIR'] = state_dir
        env.pop('MODELROUTER_TIER_POLICY', None)
        return [interpreter,'-P','-m','modelrouter',*argv], env

    def invoke(self, argv, request=None):
        cmd, env = self.router(argv,request)
        return subprocess.run(cmd,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)

    def check_admissions(self, version):
        failure = None, 'admissions', set()
        try:
            result = self.invoke(['admissions','--json','--proof-dir',str(self.folder)])
        except OSError:
            return failure
        raw = result.stdout
        with set_guard(self.folder):
            with os.fdopen(os.open(self.file('admissions.json'), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as f:
                f.write(raw)
        if result.returncode:
            return failure
        try:
            report = json.loads(raw)
            if report['schema'] != 'cli-admissions-report/1' or report['router_version'] != version:
                raise ValueError()
            claude_counts = (self.bindings.get('CYCLE_RESEARCH_MODE') == 'on' and
                             self.bindings.get('CYCLE_RESEARCH_DEST') in ('claude-search','claude-fetch'))
            predictions = {}
            holds = set()
            for tool, shape, directory in [('claude','ro','fresh_dir'), ('codex','caller-ro','proof_dir'),
                                           ('codex','web-search','fresh_dir')]:
                data = report['tools'][tool]
                contract = data['contract_full']['status']
                cell = data['entry_points']['run'][shape][directory]
                decision = cell['decision']
                values = [data['version'], cell['status'], cell['level']]
                if (not isinstance(contract, str) or decision not in ('run','refuse')
                        or any(v is not None and not isinstance(v,str) for v in values)):
                    raise ValueError()
                if contract != 'ok' and (tool == 'codex' or claude_counts):
                    holds.add(tool)
                if shape == 'web-search':
                    web = field('yes' if decision == 'run' else 'no')
                else:
                    predictions[tool] = values if values[2] is not None else values[:2]

            def line(limit):
                parts = [tool + '=' + ':'.join(field(v, limit=limit) for v in values)
                         for tool, values in predictions.items()]
                return 'ADMIT ' + ' '.join(parts) + f' codexweb={web} ref=' + field(digest(raw)[:12])

            summary = line(32)
            return summary if len(summary) < 160 else line(16), 'contract' if holds else None, holds
        except (KeyError, ValueError, TypeError, RecursionError):
            return failure

    def check(self):
        b = self.bindings
        need(all((self.folder/n).is_file() for n in ('state.md','repos.tsv')), 'set')
        need(b.get('CYCLE_RUN_PYTHON') and b.get('CYCLE_RUN_CLASS') and b.get('CYCLE_RUN_LAUNCH') == 'run','bindings')
        path = self.folder/'run_status.json'
        need(not os.path.lexists(self.file('admissions.json')), 'path')
        fresh = not path.exists()
        admit_line = None
        holds = set()
        begin = time.monotonic()
        result = self.invoke(['--version'])
        self.version_exit = result.returncode
        version = router_banner(result.stdout)
        why = None
        if not fresh:
            saved = read_json(path)
            if saved.get('modelrouter_version') != version or saved.get('interpreter') != b['CYCLE_RUN_PYTHON']:
                why = 'drift'
        if why is None and (result.returncode or version not in self.versions):
            why = 'version'
        if why is None and fresh:
            result = self.invoke(['run'])
            d = parse_line(result.stdout)
            if (result.returncode != 2 or d.get('outcome') != 'refused' or d.get('refusal') != 'usage'
                    or d.get('exit_code') != 2):
                why = 'usage'
        if why is None:
            admit_line, why, holds = self.check_admissions(version)
        if why is None and fresh:
            with set_guard(self.folder):
                publish(path,dict(modelrouter_version=version,interpreter=b['CYCLE_RUN_PYTHON'],
                                      utc=datetime.datetime.now(datetime.UTC).isoformat()))
        ms = int(1000*(time.monotonic()-begin))
        code = self.print(f"check/{'unavailable' if why else 'ok'} ver={field(version)} exit={self.version_exit} ms={ms}"
                          + (f' why={why}' if why else '')
                          + (' tool=' + ','.join(sorted(holds)) if holds else ''),99 if why else 0)
        if admit_line:
            print(admit_line)
        return code

    def admit(self, req):
        need(req['cell'] == cell_name(req) and req['cell'] in self.access.cells,'trust')
        if req['tool'] == 'codex' and req['web'] != 'none':
            proof = read_json(self.folder/'research/codex_risk.ok')
            name = proof.get('file','')
            need(re.fullmatch(r'commission_addendum_[0-9]+\.md',name), 'risk')
            add = self.folder/name
            need(not (self.folder/'research/codex_risk.ok').is_symlink() and add.is_file() and not add.is_symlink() and digest(add.read_bytes()) == proof.get('sha256'),'risk')

    def launch(self, args):
        existing = self.load_request()
        if existing and (self.file('verdict.json').exists() or self.file('quarantine.json').exists()):
            self.launch_holds_on_failure = True
            return self.reconcile(launch=True)
        need(not os.path.lexists(self.file('request.json')), 'path')
        b = self.bindings
        for key in ('CYCLE_RUN_PYTHON','CYCLE_HUB_ROOT'):
            need(os.path.isabs(b.get(key) or ''), 'bindings')
        model = role_model(args.role,args.tier,args.sandbox,args.wait)
        root = self.folder
        p = root/f'{self.id}_prompt.md'
        need(p.is_file() and not p.is_symlink() and p.stat().st_size,'prompt')
        data_class = b.get('CYCLE_RUN_CLASS') or ''
        need(re.fullmatch(r'[a-z][a-z0-9_.-]{0,63}', data_class) and data_class not in ('public','synthetic'),'class')
        checked = read_json(root/'run_status.json')
        version = checked.get('modelrouter_version')
        need(version in self.versions and checked.get('interpreter') == b.get('CYCLE_RUN_PYTHON')
             and b.get('CYCLE_RUN_LAUNCH') == 'run','version')
        where = Path(args.workdir)
        repos,fixed = self.mapped_roots()
        item_roots = frozenset(fixed)
        hub = Path(b['CYCLE_HUB_ROOT']).resolve()
        allowed = repos if args.role == 'pr-review' else {hub}
        if args.sandbox == 'workspace-write':
            allowed = fixed
            probes = root/'probes.tsv'
            if args.role == 'primary' and probes.is_file():
                allowed.update(Path(v) for k, sep, v in (l.partition('\t') for l in probes.read_text().splitlines())
                               if sep and k in ('writeprobe','writeprobe2') and os.path.isabs(v))
        need(str(where.resolve()) == args.workdir and where.is_dir() and where in allowed
             and disjoint(where,root) and safe_artifact_root(root), 'path')
        if where in item_roots:
            holder = where.parent/f'.{where.name}.holder'
            if os.path.lexists(holder):
                need(not holder.is_symlink() and holder.is_file() and holder.read_text().rstrip('\n') == str(root), 'holder')
        need(args.out and args.out == Path(args.out).name and args.out not in ('.','..'), 'path')
        tail = dict(id=f'{root.parent.name}/{self.id}',prompt=p,output=root/args.out,
                    receipt=root/f'{self.id}_receipt.json',exit_file=root/f'{self.id}_exit',
                    log=root/f'{self.id}_stdout.log',artifact_root=root)
        switches = dict(tool='codex',model=model,effort=args.tier,sandbox=args.sandbox,workdir=where,
                        service_tier='priority',
                        data_class=data_class,lifecycle='blocking' if args.wait=='foreground' else 'background',**tail)
        argv = ['run']
        for k,v in switches.items():
            argv.extend(['--'+k.replace('_','-'),str(v)])
        req = build_request(argv,p.read_bytes(),dict(python=b['CYCLE_RUN_PYTHON'],version=version,state_dir=str(self.state)),args.role)
        self.admit(req)
        targets = [tail[k] for k in ('output','receipt','exit_file','log')]
        targets += [Path(str(tail[k])+suffix) for k,suffix in [('output','.a1'),('receipt','.run'),
                    ('receipt','.usage0'),('receipt','.usage1'),('log','.a1'),('log','.events')]]
        if (self.folder/'.owner').is_dir():
            targets.append(self.file('launch.json'))
        targets += [self.file(k) for k in ('request.json','spawn.json','procexit.json','result.json','err.log',
                                           'observed.json','quarantine.json','verdict.json')]
        need(len(set(targets)) == len(targets) and all(not os.path.lexists(f) for f in targets)
             and all(len(json.dumps(str(f))[1:-1].encode()) <= 256 for f in [*targets,p,root,where]),'path')
        need('SENSITIVE_POLICY' not in b or b['SENSITIVE_POLICY'] is not None, 'bindings')
        if os.getenv('SENSITIVE_POLICY') or b.get('SENSITIVE_POLICY'):
            result = subprocess.run(['bash',HERE/'screen_verify.sh','verify',p],capture_output=True)
            if result.returncode:
                with set_guard(self.folder):
                    with (root/f'{self.id}_screen_verify.txt').open('xb') as f:
                        f.write(result.stderr)
                raise Refusal('screen')
        return self.dispatch(req)

    def launch_research(self, destination, timeout):
        base = self.folder/'research'
        attempt = base/self.id
        prompt = base/(self.id+'_prompt.md')
        need(base.resolve() == base and base.is_dir() and safe_dir(base,0o002), 'path')
        need(prompt.is_file() and not prompt.is_symlink() and prompt.stat().st_size, 'prompt')
        checked = read_json(self.folder/'run_status.json')
        version = checked.get('modelrouter_version')
        need(version in self.versions and checked.get('interpreter') == self.bindings.get('CYCLE_RUN_PYTHON')
             and self.bindings.get('CYCLE_RUN_LAUNCH') == 'run', 'version')
        tail = dict(id=self.folder.parent.name+'/'+self.id, prompt=prompt, artifact_root=attempt,
                    output=attempt/(self.id+'_out.md'), receipt=attempt/(self.id+'_receipt.json'),
                    exit_file=attempt/(self.id+'_exit'), log=attempt/(self.id+'_log.txt'))
        args = [word for k,v in tail.items() for word in ('--'+k.replace('_','-'),str(v))]
        argv = research_argv(destination,timeout,args)
        req = build_request(argv,prompt.read_bytes(),dict(python=self.bindings['CYCLE_RUN_PYTHON'],
                            version=version,state_dir=str(self.state)), 'research')
        self.admit(req)
        need(safe_artifact_root(base) and not os.path.lexists(attempt) and
             all(len(json.dumps(str(v))[1:-1].encode()) <= 256 for v in tail.values()), 'path')
        self.router(argv,req)
        self.artifact = attempt
        return self.dispatch(req)

    def dispatch(self, req):
        cmd, env = self.router(req['argv'],req)
        def mark_dispatched():
            self.launch_holds_on_failure = True
        with set_guard(self.folder):
            if self.artifact != self.folder:
                self.artifact.mkdir(mode=0o700)
            claim = self.folder/'.owner/claim'
            self.registered_claim = claim.is_file()
            if self.registered_claim:
                fields = claim.read_text().split()
                need(not os.path.lexists(self.file('request.json')), 'path')
                publish(self.file('launch.json'), dict(identity(os.getpid()), owner=fields[0],
                                                       generation=int(fields[4])))
            try:
                publish(self.file('request.json'),req,on_published=mark_dispatched)
            except OSError:
                if self.registered_claim and not self.file('request.json').exists():
                    self.file('launch.json').unlink()
                raise
        self.spawn(cmd,env,req['paths']['receipt'])
        return self.reconcile(launch=True)

    def spawn(self,cmd,env,receipt):
        with self.file('result.json').open('xb') as out, self.file('err.log').open('xb') as err:
            rd,wr = os.pipe()
            # Keep draining stderr even when the process supervising the router is lost.
            drain = os.fork()
            if not drain:
                try:
                    os.setsid()
                    os.close(wr)
                    out.close()
                    with open(os.devnull, 'r+b') as null:
                        for fd in (0,1,2):
                            os.dup2(null.fileno(),fd)
                    with os.fdopen(rd,'rb',buffering=0) as source:
                        remaining = 65536
                        while chunk := source.read(65536):
                            if remaining:
                                saved = chunk[:remaining]
                                err.write(saved)
                                err.flush()
                                remaining -= len(saved)
                finally:
                    os._exit(0)
            os.close(rd)
            pid = os.fork()
            if not pid:
                try:
                    os.setsid()
                    with open(os.devnull,'rb') as null:
                        os.dup2(null.fileno(),0)
                    os.dup2(out.fileno(),1)
                    os.dup2(wr,2)
                    os.close(wr)
                    if self.pause:
                        self.pause()
                    publish(self.file('spawn.json'),identity(os.getpid()))
                    os.execve(cmd[0],cmd,env)
                finally:
                    os._exit(126)
            os.close(wr)
            announced = False
            try:
                while True:
                    status = os.waitid(os.P_PID,pid,os.WEXITED|os.WNOWAIT|os.WNOHANG)
                    if not announced:
                        try:
                            rec = read_json(Path(str(receipt)+'.run'))
                            if rec.get('run_id') and rec.get('supervisor',{}).get('pid'):
                                self.print(f"started run={field(rec['run_id'][:12])} pid={field(rec['supervisor']['pid'])}",0)
                                announced = True
                        except Exception:
                            # Announcing is optional. Always collect the child's exit.
                            announced = True
                    if status:
                        break
                    time.sleep(0.03)
                normal = status.si_code == os.CLD_EXITED
                self.publish_procexit(status.si_status if normal else None,
                                      None if normal else status.si_status)
            finally:
                os.waitpid(pid,0)
                os.waitpid(drain,os.WNOHANG)

    def publish_procexit(self, exit_code, signal):
        if getattr(self,'registered_claim',(self.folder/'.owner').is_dir()):
            record = read_json(self.file('launch.json'))
            need(all(record.get(k) == v for k,v in identity(os.getpid()).items()), 'identity')
        publish(self.file('procexit.json'), dict(schema='run-procexit-1', source='wrapper',
                                                exit=exit_code, signal=signal))

    def load_request(self):
        return read_request(self.artifact,self.id)

    def snapshot(self):
        req = self.load_request()
        live, self.run_prefix, receipt, rec = read_identities(self.folder,self.artifact,self.id,req)
        self.snapshot_live = live
        self.snapshot_time = time.monotonic()
        record = Path(str(receipt)+'.run')
        exitfile = Path(req['paths']['exit_file']) if req else receipt.with_name(self.id+'_exit')
        proc = read_json(self.file('procexit.json'))
        try:
            with self.file('result.json').open('rb') as f:
                line = f.read(2049)
                f.seek(-1,2)
                complete = f.read(1) == b'\n'
        except OSError:
            line,complete = b'',False
        members = dict(process_exit=bool(proc), line=complete,record=record.is_file(),
                       receipt=receipt.is_file(),exit=exitfile.is_file())
        return req, live, rec, members, proc, line

    def peek(self):
        req, live, rec, m, proc, line = self.snapshot()
        if req and not live and not proc and (self.folder/'.owner').is_dir():
            live = alive(read_json(self.file('launch.json')))
        pub = self.file('verdict.json').is_file()
        settled = pub or m['line'] or m['receipt']
        task = 'alive' if live else ('gone' if self.file('spawn.json').exists() or rec else '-')
        bits = ' '.join(f"{k}={'y' if val else 'n'}" for k,val in zip(
            ['line','rec','rcpt','exit','pub'],[m['line'],m['record'],m['receipt'],m['exit'],pub]))
        return self.print(f"peek/{'live' if live else 'settled' if settled else 'gone'} task={task} {bits}",0)

    def replay(self, req):
        q = self.file('quarantine.json')
        if not q.exists():
            v = read_json(self.file('verdict.json'))
            try:
                current = evidence(req,self.access)
                why = next((k for k in current if current[k] != v['evidence'][k]),None)
            except (OSError,ValueError,KeyError):
                why = 'output'
            if not why:
                untrusted = v['verdict'] == 'completed' and not trusted_completion(v, req, self.access)
                # Adds the line when the log could not be written before.
                self.note_run(req, 'untrusted' if untrusted else v['verdict'], field(self.refusal))
                line = v['line']
                if untrusted:
                    base = line.partition(' adm=')[0].replace(' done/completed ', ' done/untrusted ', 1)
                    print(admission_line(base, 'untrusted', None, v.get('warnings', []), unreadable=True), flush=True)
                    return EXIT['untrusted']
                if v['verdict'] != 'completed' and ' adm=' not in line:
                    line = admission_line(line, v['verdict'], v.get('admission'), v.get('warnings', []))
                print(line,flush=True)
                return v['exit']
            try:
                publish(q,dict(why=why,was=v['verdict']))
            except FileExistsError:
                pass
        marker = read_json(q)
        self.note_run(req, 'quarantined', field(marker['why']), 'quarantine.json')
        return self.print(f"quarantined why={field(marker['why'])} was={field(marker['was'])}",4)

    def reconcile(self, seconds=None, launch=False):
        with set_guard(self.folder):
            pass
        deadline = time.monotonic() + (seconds or 0)
        confirmed = False
        answer = b''
        self.observer_exit = '-'
        while True:
            begin = time.monotonic()
            self.snapshot_live = None
            req,live,rec,m,proc,line = self.snapshot()
            snapshot_time = time.monotonic()
            d = parse_line(line) if m['line'] else {}
            refusal = d.get('outcome') == 'refused'
            self.refusal = d.get('refusal') if refusal else None
            if req:
                if req['router']['state_dir'] != str(self.state):
                    if launch:
                        live, prefix = confirm_failure(self.folder,self.artifact,self.id,live,self.run_prefix)
                        self.log_held(live)
                        return self.print(*failure_result(live,prefix,'-',None))
                    raise StateLocationRefusal('state')
                if self.file('verdict.json').exists() or self.file('quarantine.json').exists():
                    with set_guard(self.folder):
                        return self.replay(req)
            if req and not live and (all(m.values()) or (refusal and proc_matches(proc,d))):
                v = verify_capture(req,line,self.access)
                if v['verdict'] != 'held':
                    with set_guard(self.folder):
                        try:
                            publish(self.file('verdict.json'),v)
                        except FileExistsError:
                            return self.replay(req)
                        self.note_run(req, v['verdict'], field(self.refusal))
                        print(v['line'],flush=True)
                        return v['exit']
            if req and not confirmed:
                argv = ['run','status' if seconds is None else 'wait','--receipt',req['paths']['receipt'],
                        '--artifact-root',req['paths']['artifact_root']]
                if seconds is not None:
                    argv += ['--for',str(max(0,round(deadline-time.monotonic())))]
                self.observer_exit = '-'
                try:
                    res = self.invoke(argv,req)
                except (OSError,ValueError,KeyError,RuntimeError) as exc:
                    if isinstance(exc,StateLocationRefusal) and not launch:
                        raise
                    answer = None
                else:
                    self.observer_exit = res.returncode
                    answer = res.stdout
            if not req:
                self.observer_exit = '-'
                if not confirmed or answer is not None:
                    answer = b''
            if live:
                if seconds is None or time.monotonic() >= deadline:
                    with set_guard(self.folder):
                        return self.print(f'running obs={self.observer_exit} run={self.run_prefix}',20)
                time.sleep(max(0,min(deadline,begin+1)-time.monotonic()))
                confirmed = False
            elif confirmed:
                with set_guard(self.folder):
                    publish(self.file('observed.json'),dict(observer=answer.decode(errors='replace') if answer is not None else None,
                            members=m,refusal=self.refusal),replace=True)
                    return self.report_failure()
            else:
                time.sleep(max(0,snapshot_time+2-time.monotonic()))
                confirmed = True


def trusted_completion(verdict, req, access):
    record = verdict.get('admission')
    if admission_status(record) not in ADMISSION_STATES or record.get('source') != 'receipt':
        return False
    try:
        version = req['router']['version']
        receipt = verdict['evidence']['receipt']
        if version not in access.versions or receipt['path'] != req['paths']['receipt']:
            return False
        # Parse the version from the same bytes that match the stored evidence.
        fd = os.open(access.path(receipt['path']), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                raw = stream.read()
                return digest(raw) == receipt['sha256'] and json.loads(raw).get('modelrouter_version') == version
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        pass
    return False


def report_admission(directory, identifier, access):
    if os.path.lexists(directory/(identifier + '_run_quarantine.json')):
        return 'quarantined', [], ''
    path = directory/(identifier + '_run_verdict.json')
    if not os.path.lexists(path):
        return 'pending', [], ''
    verdict = read_json(path)
    record = verdict.get('admission')
    warnings = verdict.get('warnings', [])
    if (verdict.get('verdict') not in tuple(EXIT) or not isinstance(warnings, list)
            or not all(isinstance(c, str) and c for c in warnings)
            or (record is not None and (not isinstance(record, dict)
                or not isinstance(record.get('status'), str)
                or record.get('source') != 'receipt'))):
        return 'unreadable', [], ''
    if verdict['verdict'] == 'completed' and not trusted_completion(verdict, read_request(directory, identifier), access):
        return 'unreadable', [], ''
    status = admission_status(record)
    suffix = ' verdict=refused' if verdict['verdict'] == 'refused' else ''
    if status == 'admitted' and isinstance(record.get('level'), str):
        suffix = ' level=' + field(record['level']) + suffix
    return (status if status != '-' else 'other'), list(map(warning_code, warnings)), suffix


def not_proved_line(identifier, status, warnings, suffix):
    label = identifier if re.fullmatch(r'[A-Za-z0-9_-]{1,40}', identifier) else 'long'
    prefix = f'NOT-PROVED {label} {status} '
    line = prefix + (','.join(warnings) or '-') + suffix
    if len(line.encode()) < 160:
        return line
    selected = []
    for i, code in enumerate(warnings):
        rest = len(warnings) - i - 1
        if len((prefix + ','.join([*selected, code, f'+{rest}']) + suffix).encode()) >= 160:
            selected.append(f'+{rest + 1}')
            break
        selected.append(code)
    return prefix + ','.join(selected) + suffix


def admissions(folder, access):
    directories = [folder]
    parent = folder/'research'
    if not parent.is_symlink() and parent.is_dir():
        directories.extend(sorted(d for d in parent.iterdir() if not d.is_symlink() and d.is_dir()))
    counts = dict.fromkeys((*ADMISSION_STATES, 'other'), 0)
    lines = []
    for directory in directories:
        ids = sorted({p.name[:-len(suffix)] for suffix in
                      ('_run_request.json','_run_verdict.json','_run_quarantine.json')
                      for p in directory.glob('*' + suffix)})
        for identifier in ids:
            status, warnings, suffix = report_admission(directory, identifier, access)
            counts[status if status in ADMISSION_STATES else 'other'] += 1
            if status != 'proved':
                lines.append(not_proved_line(identifier, status, warnings, suffix))
    print('ADMISSIONS', f'runs={sum(counts.values())}', *(f'{k}={v}' for k,v in counts.items()))
    for line in lines:
        print(line)
    return 0


def parser():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument('floor',help=argparse.SUPPRESS)
    subs = p.add_subparsers(dest='command',required=True)
    subs.add_parser('admissions',allow_abbrev=False).add_argument('folder')
    report = subs.add_parser('failures',allow_abbrev=False)
    report.add_argument('folder')
    report.add_argument('--since')
    report.add_argument('--list',action='store_true')
    for name in ('check','launch','wait','status','peek','reject'):
        sub = subs.add_parser(name,allow_abbrev=False)
        sub.add_argument('folder')
        sub.add_argument('id')
        if name == 'launch':
            for option in ('role','tier','sandbox','workdir','out'):
                sub.add_argument('--'+option,required=True)
            sub.add_argument('--wait',default='background')
        if name == 'reject':
            sub.add_argument('--why',required=True)
        if name == 'wait':
            sub.add_argument('--for',dest='seconds',type=int,required=True)
    return p


def main():
    started = time.monotonic()
    a = parser().parse_args()
    c = None
    request_path = None
    try:
        folder = Path(a.folder)
        if a.command not in ('peek','admissions','failures'):
            with set_guard(folder):
                pass
        b = environment(folder,a.folder,SET_KINDS)
        if a.command == 'admissions':
            return admissions(folder, Accessor(RouterVersions(a.floor)))
        if a.command == 'failures':
            need(a.since is None or run_log.valid_month(a.since), 'since')
            return run_log.report(folder.parent.parent/'run-state', a.since, a.list)
        research = a.command in ('peek','reject') and a.id.startswith('research/') and (folder/'.owner').is_dir()
        if research:
            a.id = a.id.removeprefix('research/')
        need(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,39}',a.id) and
             not any(t in a.id for t in ('_run_','_route_','_renv_','_rerr_')), 'path')
        need(getattr(a,'seconds',0) >= 0,'wait')
        request_path = folder/f'{a.id}_run_request.json'
        c = Client(folder,a.id,b,RouterVersions(a.floor))
        if a.command == 'launch':
            return c.launch(a)
        if a.command == 'check':
            return c.check()
        if research:
            c.artifact = folder/'research'/a.id
            need(c.artifact.is_dir() and c.artifact.resolve() == c.artifact, 'path')
        if a.command == 'reject':
            return c.reject(a.why)
        if a.command == 'peek':
            return c.peek()
        return c.reconcile(getattr(a,'seconds',None))
    except ClaimError as exc:
        print(exc)
        return exc.code
    except (OSError,ValueError,KeyError,TypeError,AttributeError,RuntimeError,IndexError) as exc:
        if a.command == 'admissions':
            print('ADMISSIONS unavailable')
            return 99
        if a.command == 'failures':
            print('FAILURES unavailable' + (f' why={exc}' if isinstance(exc,Refusal) else ''))
            return 99
        observer_holds = (a.command in ('wait','status') and request_path is not None
                          and os.path.lexists(request_path) and not isinstance(exc,StateLocationRefusal))
        if observer_holds or (c and c.launch_holds_on_failure):
            deadline = started + a.seconds if a.command == 'wait' else None
            live, prefix = confirm_failure(folder,c.artifact if c else folder,a.id,
                                           c.snapshot_live if c else None,c.run_prefix if c else '-',
                                           deadline,c.snapshot_time if c else None)
            if c:
                c.log_held(live)
            status, code = failure_result(live,prefix,c.observer_exit if c else '-',c.refusal if c else None)
            try:
                print(f'RUN {field(a.id)} {status}',flush=True)
            except OSError:
                # A closed output pipe also fails the interpreter's final flush.
                with open(os.devnull,'wb') as sink:
                    os.dup2(sink.fileno(),sys.stdout.fileno())
            return code
        why = str(exc) if isinstance(exc,Refusal) else 'path'
        version_exit = c.version_exit if c else '-'
        status = (f'check/unavailable ver=- exit={version_exit} ms=?'
                  if a.command == 'check' and (why != 'state' or version_exit != '-')
                  else 'reject/unavailable' if a.command == 'reject' else 'refused/wrapper')
        if status == 'refused/wrapper':
            command = a.command if a.command in ('launch','wait','status','peek','check') else '-'
            status += f' cmd={command}'
        print(f'RUN {field(a.id)} {status} why={why}')
        return 99


if __name__ == '__main__':
    sys.exit(main())
