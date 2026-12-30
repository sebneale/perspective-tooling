"""Inspect installed CLI help and produce admission evidence."""

import hashlib
import json
import os
import pwd
import re
import secrets
import shutil
import sys
import unicodedata
from collections.abc import Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from modelrouter import __version__

from . import approvals, contract, runners
from .explicit.childenv import child_env
from .tier_paths import RunnerRefused, _outside_git, completion_input, receipt_parent
from .tier_receipt import ReceiptError, Row, _canonical, _digest, redact_argv

_WORDING_ONLY = {'--restricted', '--permission-prompts', '--no-session-persistence', '-c', '--strict-config'}


def _helps(tool: str, path: str, pinned: str, env: dict[str, str]) -> dict[str, bytes | None]:
    return {s: contract.read_help(s, path, pinned, env=env, preexec_fn=runners._parent_hook())
            for s in contract.SOURCES[tool]}


def _review(tool: str) -> int:
    if tool == 'codex':
        print('Codex web cells honour no help row.')
    path = shutil.which(tool)
    if not path:
        print(f'{tool}: not installed', file=sys.stderr)
        return 2
    path = os.path.abspath(path)
    pinned = os.path.realpath(path)
    try:
        env = child_env(tool)
    except (OSError, KeyError):
        print('admit: account name unavailable', file=sys.stderr)
        return 2
    helps = _helps(tool, path, pinned, env)
    result = contract.check(tool, None, helps)
    if tool == 'codex':
        index = contract._help_index(contract.EXEC, helps[contract.EXEC])
        config = index.get('-c') if index else None
        if config and config.block == contract.CODEX_CONFIG_PIN_0_178_0:
            print('-c: help matches the deprecated wording pinned for Codex 0.178.0; settings still pass through -c')
    if any(flag not in result.admitted for flag, _ in result.changed):
        try:
            account_name = pwd.getpwuid(os.getuid()).pw_name
        except (OSError, KeyError):
            print('admit: account name unavailable', file=sys.stderr)
            return 2
    for flag, block in result.changed:
        print(flag)
        for pin in contract.ROWS[tool][flag].pins:
            print(f'Pinned: {pin}')
        print(f'Installed: {block}')
        if flag in _WORDING_ONLY:
            print('Admission rests on the wording alone.')
        if flag in result.admitted:
            print(f'{flag}: already admitted')
            continue
        print('[[admitted]]')
        for key, value in [('tool', tool), ('flag', flag), ('help_sha256', contract.block_sha256(block)),
                           ('admitted_by', account_name)]:
            print(f'{key} = {json.dumps(value, ensure_ascii=False)}')
        print(f'admitted_on = {datetime.now(UTC).date()}\n')
    for item, kind in result.problems:
        if kind != 'changed':
            print(f'{item}: {kind}, needs a release')
    return 2 if result.problems else 0


@dataclass(frozen=True)
class Probe:
    account: str
    path: str
    identity: tuple[int, int, int, int]

    def unchanged(self, digest: object) -> bool:
        from .explicit.transport import _binary_sha256, _identity

        try:
            pinned = os.path.realpath(self.path)
            return _identity(self.path) == self.identity and _binary_sha256(pinned, self.identity) == digest
        except RunnerRefused:
            return False


@dataclass(frozen=True)
class InstalledCLI:
    tool: str
    path: str
    pinned: str

    @classmethod
    def lookup(cls, tool: str) -> InstalledCLI | None:
        found = shutil.which(tool)
        return cls(tool, os.path.abspath(found), os.path.realpath(found)) if found else None

    def version(self, env: dict[str, str]) -> bytes | None:
        from . import tier_walk

        return tier_walk.read_cli_version(self.tool, self.path, self.pinned, env=env, preexec_fn=runners._parent_hook())

    def contract_inputs(self, env: dict[str, str], identity: tuple[int, int, int, int], *,
                        require_digest: bool) -> tuple[str | None, dict[str, bytes | None]]:
        from .explicit.transport import _binary_sha256

        digest = _binary_sha256(self.pinned, identity)
        if digest is None and require_digest:
            raise RunnerRefused('binary-unreadable')
        return digest, _helps(self.tool, self.path, self.pinned, env)


def report_path(path: str) -> str:
    try:
        path.encode('utf-8')
    except UnicodeEncodeError:
        return '[redacted]'
    return redact_argv([path])[0]


def _probe(tool: str, evidence: Row, checks: list[Row]) -> Probe | None:
    from .explicit import switches, transport

    step = 'lookup'
    try:
        installed = InstalledCLI.lookup(tool)
        if not installed:
            raise RunnerRefused('not-installed')
        path, pinned = installed.path, installed.pinned
        for key, value in (('lookup_path', path), ('resolved_path', pinned)):
            evidence[key] = report_path(value)
        try:
            (path + pinned).encode('utf-8')
        except UnicodeEncodeError:
            raise RunnerRefused('path-not-utf8') from None
        identity = transport._identity(pinned)
        checks.append(dict(id=step, status='ok', detail=None))
        step = 'child-environment'
        env = child_env(tool)
        checks.append(dict(id=step, status='ok', detail=None))
        step = 'version'
        raw = installed.version(env)
        evidence['version'] = transport.version_token(raw)
        checks.append(dict(id=step, status='ok', detail=None))
        step = 'binary-sha256'
        digest, helps = installed.contract_inputs(env, identity, require_digest=True)
        evidence['binary_sha256'] = digest
        checks.append(dict(id=step, status='ok', detail=None))
        step = 'contract'
        evidence['help_sources'] = {s: hashlib.sha256(b).hexdigest() if b is not None else None
                                    for s, b in helps.items()}
        result = contract.check(tool, None, helps)
        evidence.update(help_sha256=result.help_sha256,
                        contract=dict(problems=result.problems, admitted=result.admitted))
        if result.problems:
            raise RunnerRefused('contract-unreadable' if result.help_sha256 is None else 'contract-changed')
        checks.append(dict(id=step, status='ok', detail=None))
        if tool == 'codex':
            step = 'mcp-list'
            cwd = Path.cwd()
            req = switches.ExplicitRequest(id='canary', destination='codex/gpt-6.2-sol', model='gpt-6.2-sol',
                                           effort='low', sandbox='read-only', workdir=cwd, artifact_roots=(),
                                           prompt_file=cwd, output=Path('output'), exit_file=cwd, log=cwd,
                                           state_dir=None, approvals_dir=cwd)  # type: ignore[arg-type] # argv only
            transport._check_mcp(path, pinned, switches.codex_argv(req), cwd, env)
            checks.append(dict(id=step, status='ok', detail=None))
            step = 'tool-host'
            transport._check_tool_host(pinned, cwd, env)
            checks.append(dict(id=step, status='ok', detail=None))
        step = 'identity'
        if transport._identity(path) != identity or transport._identity(pinned) != identity:
            raise RunnerRefused('path-changed')
        checks.append(dict(id=step, status='ok', detail=None))
        return Probe(env['USER'], path, identity)
    except (RunnerRefused, OSError, KeyError) as exc:
        reason = exc.code if isinstance(exc, RunnerRefused) else 'unavailable'
        checks.append(dict(id=step, status='failed', detail=reason))
        print(f'admit: {step}: {reason}', file=sys.stderr)
        return None


def _directory(custom: str | None, stack: ExitStack, *, live: bool = False) -> tuple[Path, int]:
    uid = os.getuid()

    def open_dir(path: Path | str, parent: int | None = None) -> int:
        fd = os.open(path, approvals._DIR, dir_fd=parent)
        stack.callback(os.close, fd)
        return fd

    if custom is not None:
        path = Path(custom).absolute()
        str(path).encode('utf-8')
        fd = open_dir(path)
        approvals._trusted(os.fstat(fd), uid, 'directory')
        return path, fd
    home = approvals.account_home()
    str(home).encode('utf-8')
    fd = open_dir('/')
    for part in home.parts[1:]:
        fd = open_dir(part, fd)
    approvals._trusted(os.fstat(fd), uid, 'directory')
    path = home
    # An explicit run's artifact root must be outside the approvals directory.
    prefix = ('.local', 'share') if live else ('.config',)
    for part in (*prefix, 'modelrouter', 'admissions'):
        path /= part
        try:
            os.mkdir(part, 0o700, dir_fd=fd)
        except FileExistsError:
            pass
        fd = open_dir(part, fd)
        approvals._trusted(os.fstat(fd), uid, 'directory')
    return path, fd


_WEB = {'baseline': 'none', 'web-search': 'search', 'web-fetch': 'search+fetch'}


@dataclass(frozen=True)
class Live:
    cells: list[str]
    model: str
    effort: str
    url: str | None


def _url_valid(url: str) -> bool:
    try:
        if redact_argv([url])[0] != url:
            return False
        if len(url.encode()) > 256 or any(c.isspace() or unicodedata.category(c) == 'Cc' for c in url):
            return False
        parts = urlsplit(url)
        _ = parts.port  # Reject malformed ports.
        return parts.scheme == 'https' and bool(parts.hostname) and parts.username is None and '\\' not in parts.netloc
    except ValueError:
        return False


def _sealed(archive: bytes) -> bool:
    if not archive.endswith(b'\n'):
        return False
    child, separator, last = archive[:-1].rpartition(b'\n')
    if not separator:
        return False
    child += separator
    try:
        end: object = json.loads(last)
    except ValueError:
        return False
    return end == dict(type='modelrouter_end', format='claude-web-events/1', child_sha256=_digest(child),
                       child_bytes=len(child), event_count=child.count(b'\n') + 1)


def _fetched(archive: bytes, url: str | None) -> bool:
    pending: set[str] = set()
    for line in archive.splitlines():
        row = json.loads(line)
        if row.get('type') not in ('assistant', 'user'):
            continue
        message = row.get('message')
        if not isinstance(message, dict):
            continue
        for block in message.get('content', []):
            if not isinstance(block, dict):
                continue
            if (row['type'] == 'assistant' and block.get('type') == 'tool_use' and block.get('name') == 'WebFetch'
                    and (block.get('input') or {}).get('url') == url):
                pending.add(block['id'])
            if (row['type'] == 'user' and block.get('type') == 'tool_result' and block.get('tool_use_id') in pending
                    and not block.get('is_error')):
                return True
    return False


def _predicates(tool: str, cell: str, root: Path, version: str, live: Live, record: Row,
                passed: dict[str, bool], line: Row) -> None:
    _, data, _ = completion_input(root / 'receipt', roots=(root,))
    digest = _digest(data)
    reference = line.get('receipt')
    passed['receipt_sha256'] = isinstance(reference, dict) and reference.get('sha256') == digest
    if not passed['receipt_sha256']:
        return
    body = json.loads(data)
    admission = body.get('tool_admission') or {}
    record.update(receipt_sha256=digest, admission_status=admission.get('status'),
                  admission_level=admission.get('level'))
    passed.update(outcome=line.get('outcome') == body.get('outcome') == 'completed',
                  error='error' in body and body['error'] is None, tool_version=body.get('tool_version') == version)
    if cell == 'baseline':
        return
    if tool == 'codex':
        passed['web_search'] = any(r.get('id') == 'C9' and r.get('status') == 'pass'
                                   and re.fullmatch(r'web search events: [1-9][0-9]*', r.get('detail', ''))
                                   for r in body['checks'])
        return
    events = body.get('events') or {}
    passed['tool_version_after'] = body.get('tool_version_after') == version
    action = 'WebFetch' if cell == 'web-fetch' else 'WebSearch'
    passed[action] = ((body.get('tool_evidence') or {}).get('web') or {}).get(action, {}).get('ok', 0) > 0
    _, archive, _ = completion_input(root / 'log.events', roots=(root,))
    passed['events_sha256'] = events.get('sha256') == _digest(archive)
    passed['events_bytes'] = events.get('bytes') == len(archive)
    passed['sealed'] = events.get('sealed') is True and _sealed(archive)
    if cell == 'web-fetch':
        passed['fetch_url'] = passed['events_sha256'] and _fetched(archive, live.url)


def _cell(tool: str, cell: str, root: Path, directory_fd: int, version: str, live: Live, record: Row) -> int:
    from .checks import CODEX_CLI_VALIDATED
    from .explicit.command import command as run

    passed: dict[str, bool] = {}
    record['predicates'] = passed
    code = 2
    try:
        os.mkdir(root.name, 0o700, dir_fd=directory_fd)
        prompt = {'baseline': 'Reply with one word.',
                  'web-search': 'Make one web search for the capital of France.',
                  'web-fetch': f'Fetch exactly this URL: {live.url}'}[cell]
        inputs = {'prompt': prompt}
        if tool == 'codex' and cell == 'web-search' and version not in CODEX_CLI_VALIDATED:
            inputs['codex_cli_validated'] = version + '\n'
        with receipt_parent(root / 'prompt', (root,)) as parent:
            if not os.path.samestat(os.stat(root.name, dir_fd=directory_fd, follow_symlinks=False), os.fstat(parent)):
                raise ReceiptError('invalid-artifact-root')
            for name, content in inputs.items():
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent)
                with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                    os.fchmod(fd, 0o600)
                    stream.write(content)
        code, raw = run(['--tool', tool, '--model', live.model, '--effort', live.effort, '--id', cell,
                         '--web', _WEB[cell], '--sandbox', 'read-only', '--data-class', 'synthetic', '--timeout', '600',
                         '--artifact-root', str(root), '--prompt', str(root / 'prompt'), '--log', str(root / 'log'),
                         '--output', str(root / 'output'), '--receipt', str(root / 'receipt'),
                         '--exit-file', str(root / 'exit')])
        line = json.loads(raw)
        record.update(config_sha256=line['config_sha256'], outcome=line['outcome'])
        passed.update(exit_code=code == line['exit_code'] == 0,
                      check_line=(line.get('checks') or {}).get('verdict') == 'PASS')
        if refusal := line.get('refusal'):
            print(f'admit: {cell}: {refusal}', file=sys.stderr)
        _predicates(tool, cell, root, version, live, record, passed, line)
    except KeyboardInterrupt:
        code = 130
        passed['interrupted'] = False
    except (OSError, ReceiptError, ValueError, KeyError, TypeError, AttributeError):
        passed['artifact-read-write'] = False
    failed = [name for name, ok in passed.items() if not ok]
    if failed:
        print(f'admit: {cell}: {", ".join(failed)}', file=sys.stderr)
        return code if code == 130 else 2
    return 0


def _save_evidence(fd: int, name: str, evidence: Row, *, first: bool = False) -> bytes:
    data = _canonical(evidence)
    target = name if first else f'.{name}.{secrets.token_hex(8)}.tmp'
    out = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=fd)
    try:
        with os.fdopen(out, 'wb') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
        if not first:
            os.replace(target, name, src_dir_fd=fd, dst_dir_fd=fd)
    except BaseException:
        os.unlink(target, dir_fd=fd)
        raise
    return data


def _canary(tool: str, custom: str | None, live: Live | None = None) -> int:
    now = datetime.now(UTC)
    checks: list[Row] = []
    level = 'live' if live else 'offline'
    records: list[Row] = []
    evidence: Row = dict(schema='admission-evidence/1', level=level, tool=tool, lookup_path=None,
                         resolved_path=None, version=None, binary_sha256=None, help_sha256=None, help_sources={},
                         contract=dict(problems=[], admitted=[]), router_version=__version__,
                         created_at=now.isoformat(), cells=live.cells if live else [], checks=checks)
    if live:
        evidence.update(fetch_url=live.url, cell_results=records)
    code = 0
    saved_path = None
    step = 'evidence-directory'
    try:
        with ExitStack() as stack:
            directory, fd = _directory(custom, stack, live=bool(live))
            if live:
                directory = directory.resolve(strict=True)
                str(directory).encode('utf-8')
                _outside_git(directory)
            probe = _probe(tool, evidence, checks)
            step = 'evidence-write'
            version = re.sub(r'[^A-Za-z0-9_.-]', '_', str(evidence['version'] or 'unknown'))
            name = f'{tool}.{version}.{level}.{secrets.token_hex(8)}.json'
            data = _save_evidence(fd, name, evidence, first=True)
            saved_path = redact_argv([str(directory / name)])[0]
            if live and probe:
                model, effort = redact_argv([live.model, live.effort])
                for cell in live.cells:
                    root = directory / f'{secrets.token_hex(8)}-{cell}'
                    record: Row = dict(id=cell, model=model, effort=effort, artifact_dir=root.name, predicates={},
                                       receipt_sha256=None, config_sha256=None, outcome=None, admission_status=None,
                                       admission_level=None)
                    records.append(record)
                    _save_evidence(fd, name, evidence)
                    code = _cell(tool, cell, root, fd, str(evidence['version']), live, record)
                    data = _save_evidence(fd, name, evidence)
                    if code:
                        break
                if not code and not probe.unchanged(evidence['binary_sha256']):
                    checks.append(dict(id='final-identity', status='failed', detail='path-changed'))
                    print('admit: final-identity: path-changed', file=sys.stderr)
                    code = 2
                    data = _save_evidence(fd, name, evidence)
    except (KeyError, OSError, ReceiptError, ValueError):
        print(f'admit: {step} failed', file=sys.stderr)
        if saved_path is not None:
            print(saved_path)
        return 2
    print(saved_path)
    if probe is None or code:
        return code or 2
    print('# Requires schema_version = 2')
    print('[[version]]')
    for key in ('tool', 'version', 'binary_sha256', 'help_sha256', 'level', 'cells', 'router_version'):
        print(f'{key} = {json.dumps(evidence[key], ensure_ascii=False)}')
    print(f'evidence_sha256 = "{hashlib.sha256(data).hexdigest()}"')
    print(f'admitted_by = {json.dumps(probe.account, ensure_ascii=False)}')
    print(f'admitted_on = {now.date()}')
    return 0


def command(args: Sequence[str]) -> int:
    if args and args[0] in contract.ROWS:
        if len(args) == 1:
            return _review(args[0])
        options = dict(zip(args[1::2], args[2::2], strict=False))
        directory = options.get('--evidence-dir')
        if len(args) == 1 + 2 * len(options) and all(v and not v.startswith('-') for v in options.values()):
            if options.get('--level') == 'offline' and options.keys() <= {'--level', '--evidence-dir'}:
                return _canary(args[0], directory)
            required = {'--level', '--cells', '--model', '--effort'}
            if (options.get('--level') == 'live'
                    and required <= options.keys() <= required | {'--evidence-dir', '--fetch-url'}):
                cells = options['--cells'].split(',')
                url = options.get('--fetch-url')
                if (set(cells) <= _WEB.keys() and len(cells) == len(set(cells))
                        and ('web-fetch' in cells) == (url is not None)
                        and (url is None or (args[0] == 'claude' and _url_valid(url)))):
                    return _canary(args[0], directory, Live(cells, options['--model'], options['--effort'], url))
    print('usage: modelrouter admit claude|codex [--level offline|live [--evidence-dir <dir>] '
          '[--cells <list> --model <id> --effort <e> [--fetch-url <url>]]]', file=sys.stderr)
    return 2
