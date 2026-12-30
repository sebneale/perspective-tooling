"""Attest a harness decision and publish its single recorded completion."""

import hashlib
import json
import os
import re
import stat
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePath
from typing import Any, Never

from modelrouter._args import _utf8_args
from modelrouter.cli import Usage

from . import approvals, checks, cooldown, tier_receipt
from ._ids import public_id
from .state import StateDir, StateRefused, resolve_state_dir
from .tier_paths import completion_input, receipt_destination, receipt_parent
from .tier_receipt import COMPLETION_STATUSES, ReceiptError, Row, serialise
from .tier_walk import _secret_path
from .tiers import load_tier_policy

_REQUIRED = {'route-receipt', 'receipt', 'status'}
_OPTIONAL = {'agent-name', 'agent-id', 'observed-model', 'observed-effort', 'brief-sha256', 'output', 'schema'}
_RECORD = set('schema_version route_id route_receipt_sha256 report_sha256 receipt_path state publication '
              'publication_failed receipt receipt_sha256 cooldown_event exit_code'.split())
type Document = dict[str, Any]


def _refuse(code: str) -> Never:
    raise Usage(code, code)


def _parse(args: Sequence[str]) -> tuple[dict[str, str], tuple[Path, ...]]:
    values: dict[str, str] = {}
    roots = []
    tokens = iter(args)
    if not _utf8_args(args):
        raise Usage('arguments must be UTF-8')
    for token in tokens:
        name, sep, value = token.partition('=')
        if not name.startswith('--') or name[2:] not in _REQUIRED | _OPTIONAL | {'artifact-root'}:
            raise Usage('unknown option')
        name = name[2:]
        if not sep:
            value = next(tokens, '')
        if not value or value.startswith('--') or name in values:
            raise Usage('missing or repeated option')
        if name == 'artifact-root':
            roots.append(Path(value))
        else:
            values[name] = value
    if not roots or not _REQUIRED <= values.keys() or values['status'] not in COMPLETION_STATUSES:
        raise Usage('missing option or invalid status')
    if values['status'] == 'completed' and not {'observed-model', 'observed-effort'} <= values.keys():
        raise Usage('completed requires observed model and effort')
    if 'brief-sha256' in values and not re.fullmatch('[0-9a-f]{64}', values['brief-sha256']):
        raise Usage('invalid brief digest')
    return values, tuple(roots)


def _lexical(path: str) -> bool:
    return path.startswith('/') and all(s not in ('', '.', '..') for s in path[1:].split('/')) and '\x00' not in path


def _roots(roots: tuple[Path, ...], store: StateDir, workdir: str) -> None:
    home = approvals.account_home()
    receipt_destination(roots, None, state=store.path, approvals=approvals.approvals_path(home).parent,
                        home=home, override=None)
    # Compare the decision's workdir lexically. Never open a path from its metadata.
    work = PurePath(workdir)
    if not work.is_absolute() or any(root.is_relative_to(work) or work.is_relative_to(root) for root in roots):
        _refuse('overlapping-artifact-root')


@dataclass
class Report:
    options: dict[str, str]
    roots: tuple[Path, ...]
    store: StateDir
    route: Document
    route_hash: str
    path: Path
    inputs: list[tuple[Path, tuple[int, int]]]
    data: bytes | None
    output: Row | None
    schema: bytes | None
    digest: str

    @property
    def name(self) -> str:
        return str(self.route['route_id']) + '.json'

    @property
    def members(self) -> frozenset[Path]:
        return frozenset([self.path, *(p for p, _ in self.inputs)])

    @contextmanager
    def destination(self, *, open_error: Callable[[], None] | None = None) -> Iterator[int]:
        for root in self.roots:
            try:
                _roots((root,), self.store, self.route['workdir'])
            except ReceiptError as exc:
                # A disappeared root may be the receipt directory itself. Obtain
                # the failed open before recording that particular failure.
                if open_error and exc.code == 'invalid-receipt-path' and self.path.parent.is_relative_to(root):
                    try:
                        root.lstat()
                    except FileNotFoundError:
                        with receipt_parent(self.path, self.roots, open_error=open_error):
                            pass
                raise
        if not any(self.path.parent.is_relative_to(root) for root in self.roots):
            _refuse('outside-artifact-root')
        with receipt_parent(self.path, self.roots, open_error=open_error) as parent:
            if self.path.name == '.git':
                _refuse('git-directory')
            if len(self.members) != len(self.inputs) + 1 or len({i for _, i in self.inputs}) != len(self.inputs):
                _refuse('path-alias')
            yield parent


def _prepare(options: dict[str, str], roots: tuple[Path, ...]) -> Report:
    if not _lexical(options['receipt']):
        _refuse('invalid-receipt-path')
    path = Path(options['receipt'])
    route_path, raw, identity = completion_input(Path(options['route-receipt']))
    route = json.loads(raw)
    if (route['kind'], route['mode'], route['outcome']) != ('tier-route', 'run', 'decided'):
        _refuse('invalid-route-receipt')
    if (route['schema_version'] != 2 or not re.fullmatch('[0-9a-f]{32}', route['route_id'])
            or route['sandbox'] not in ('read-only', 'workspace-write') or route['selected']['launch'] != 'harness'):
        _refuse('invalid-route-receipt')
    cooldown._key(route['selected']['destination'])
    if not all(isinstance(route['selected'][key], str) for key in ('model', 'effort')):
        _refuse('invalid-route-receipt')
    if datetime.fromisoformat(route['finished_at']).utcoffset() is None:
        _refuse('invalid-route-receipt')
    store = resolve_state_dir()
    if route['store']['state_dir_sha256'] != store.state_dir_sha256:
        _refuse('state-dir-mismatch')
    completed = options['status'] == 'completed'
    validation = route['validation']
    frozen = validation['schema_sha256']
    if (type(validation['json_output']) is not bool
            or frozen is not None and not re.fullmatch('[0-9a-f]{64}', frozen)):
        _refuse('invalid-route-receipt')
    if (completed and (frozen or validation['json_output']) and 'output' not in options
            or completed and frozen and 'schema' not in options or frozen is None and 'schema' in options):
        _refuse('validation-mismatch')
    inputs = [(route_path, identity)]
    schema = data = output = None
    if 'schema' in options:
        source, schema, identity = completion_input(Path(options['schema']))
        if hashlib.sha256(schema).hexdigest() != frozen:
            _refuse('validation-mismatch')
        inputs.append((source, identity))
    if 'output' in options:
        source = Path(options['output'])
        holders = tuple(root for root in roots if source.parent.resolve().is_relative_to(root))
        _roots(holders, store, route['workdir'])
        source, data, identity = completion_input(source, roots=holders)
        inputs.append((source, identity))
        output = tier_receipt.output_block(str(source), data)
    fields: Row = {key.replace('-', '_'): options.get(key) for key in (_OPTIONAL - {'output', 'schema'}) | {'status'}}
    fields.update(output=output, schema_sha256=frozen if schema is not None else None)
    return Report(options, roots, store, route, hashlib.sha256(raw).hexdigest(), path, inputs, data, output, schema,
                  serialise(fields)[1])


def _check(report: Report) -> list[Row]:
    if report.options['status'] != 'completed':
        return []
    rows = []
    if report.data is not None:
        rows.append(checks.check_output(report.data))
        if report.schema is not None or report.route['validation']['json_output']:
            rows.append(checks.check_json(report.data))
        if report.schema is not None:
            rows.append(checks.check_schema(report.data, report.schema))
    for key, check_id in [('model', 'G6'), ('effort', 'G7')]:
        match = report.options['observed-' + key] == report.route['selected'][key]
        rows.append(checks.Check(check_id, 'pass' if match else 'fail', '' if match else key + ' mismatch'))
    return [dict(id=row.check_id, status=row.status, detail=row.detail) for row in rows]


def _stat(parent: int, name: str) -> os.stat_result | None:
    try:
        return os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _probe(report: Report, parent: int) -> None:
    if _stat(parent, report.path.name) is not None:
        _refuse('receipt-exists')
    try:
        with ExitStack() as cleanup:
            while True:
                first = tier_receipt.temporary_name(report.path.parent, '.tier-probe-', report.members)
                try:
                    fd = os.open(first, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
                    break
                except FileExistsError:
                    continue
            cleanup.callback(os.unlink, first, dir_fd=parent)
            try:
                os.fchmod(fd, 0o600)
            finally:
                os.close(fd)
            while True:
                second = tier_receipt.temporary_name(report.path.parent, '.tier-probe-', report.members)
                try:
                    os.link(first, second, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                    break
                except FileExistsError:
                    continue
            cleanup.callback(os.unlink, second, dir_fd=parent)
    except OSError:
        _refuse('receipt-unwritable')


def _reserve(report: Report) -> Document:
    with report.destination() as parent:
        _probe(report, parent)
    rows = _check(report)
    opt = report.options
    route = report.route
    status = opt['status']
    cache = cooldown.read_cache(report.store)
    events: list[Row] = [dict(cooldown.unreadable_row())] if cache.unreadable else []
    event = None
    if status == 'usage-limit':
        destination = route['selected']['destination']
        now = time.time()
        previous = cache.entries.get(destination)
        event = dict(destination=destination, reason='usage-limit', source='caller',
                     action='extended' if previous and previous.until > now else 'set',
                     until=cooldown.compute_until(now, previous, policy=load_tier_policy()))
        events.append(event)
    retry = status == 'abandoned' or status != 'completed' and route['sandbox'] == 'read-only'
    observed_effort = opt.get('observed-effort')
    output = report.output
    if output and _secret_path(Path(str(output['path']))):
        output = output | {'path': '[redacted]'}
    receipt = tier_receipt.build_completion(
        route_id=route['route_id'], route_receipt_sha256=report.route_hash, status=status,
        agent_name=opt.get('agent-name'), agent_id=opt.get('agent-id'), observed_model=opt.get('observed-model'),
        observed_effort=public_id(observed_effort) if observed_effort else None, brief_sha256=opt.get('brief-sha256'),
        retry_permitted=retry, decided_at=datetime.fromisoformat(route['finished_at']), output=output, checks=rows,
        cooldown_events=events)
    code = (0 if receipt['accepted'] else 5) if status == 'completed' else 3
    record = dict(schema_version=1, route_id=route['route_id'], route_receipt_sha256=report.route_hash,
                  report_sha256=report.digest, receipt_path=str(report.path), state='reserved', publication=None,
                  publication_failed=None, receipt=receipt, receipt_sha256=serialise(receipt)[1],
                  cooldown_event=event, exit_code=code)
    report.store.create(report.name, serialise(record)[0], 'completions')
    return record


@contextmanager
def _recorded_directory(path: Path) -> Iterator[int | None]:
    """Pin the recorded parent without following links or requiring a writable root."""
    with ExitStack() as stack:
        flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
        parent = os.open('/', flags)
        stack.callback(os.close, parent)
        for part in path.parent.parts[1:]:
            try:
                parent = os.open(part, flags, dir_fd=parent)
            except (FileNotFoundError, NotADirectoryError):
                yield None
                return
            stack.callback(os.close, parent)
        yield parent


def _matches(parent: int, name: str, info: os.stat_result | None, digest: str) -> bool:
    if info is None or not stat.S_ISREG(info.st_mode):
        return False
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
    with os.fdopen(fd, 'rb') as stream:
        if not os.path.samestat(info, os.fstat(fd)):
            raise OSError('receipt changed')
        return hashlib.file_digest(stream, 'sha256').hexdigest() == digest


def _cleanup(report: Report, tmp: Path, marker: Document, *, published: bool) -> None:
    for root in report.roots:
        if not tmp.parent.is_relative_to(root):
            continue
        try:
            _roots((root,), report.store, report.route['workdir'])
            with receipt_parent(tmp, (root,)) as parent:
                directory = os.fstat(parent)
                if (directory.st_dev, directory.st_ino) != (marker['dir_device'], marker['dir_inode']):
                    return
                info = _stat(parent, tmp.name)
                if (info and stat.S_ISREG(info.st_mode) and info.st_ino == marker['tmp_inode']
                        and (published or info.st_nlink == 1)):
                    os.unlink(tmp.name, dir_fd=parent)
                return
        except (ReceiptError, Usage, OSError):
            continue


def _reconcile(report: Report, record: Document) -> None:
    path = Path(record['receipt_path'])
    marker = record['publication']
    try:
        with _recorded_directory(path) as parent:
            if parent is None:
                _refuse('publication-uncertain')
            published = _matches(parent, path.name, _stat(parent, path.name), record['receipt_sha256'])
            directory = os.fstat(parent)
            same = (directory.st_dev, directory.st_ino) == (marker['dir_device'], marker['dir_inode'])
            if not published:
                if not same:
                    _refuse('publication-uncertain')
                if marker['tmp_inode'] is not None:
                    tmp = _stat(parent, marker['tmp_name'])
                    if (tmp is None or not stat.S_ISREG(tmp.st_mode) or tmp.st_ino != marker['tmp_inode']
                            or tmp.st_nlink != 1):
                        _refuse('publication-uncertain')
    except OSError:
        _refuse('publication-uncertain')

    if published:
        record.update(state='published', publication_failed=None)
    record['publication'] = None
    _save(report, record)
    if same and marker['tmp_inode'] is not None and marker['tmp_name'] != path.name:
        _cleanup(report, path.with_name(marker['tmp_name']), marker, published=published)


def _repoint(report: Report, record: Document) -> None:
    if record['state'] == 'published':
        _refuse('completion-exists')
    path = Path(record['receipt_path'])
    try:
        with _recorded_directory(path) as parent:
            if parent is not None:
                info = _stat(parent, path.name)
                if info is None and record['publication_failed'] is None:
                    _refuse('completion-exists')
                if _matches(parent, path.name, info, record['receipt_sha256']):
                    _refuse('completion-exists')
    except OSError:
        _refuse('completion-exists')
    with report.destination() as parent:
        _probe(report, parent)
    record.update(receipt_path=str(report.path), publication_failed=None)
    _save(report, record)


def _save(report: Report, record: Document) -> None:
    report.store.replace(report.name, serialise(record)[0], 'completions')


def _valid_publication(record: Document) -> bool:
    marker = record['publication']
    failed = record['publication_failed']
    if marker is None and failed is None:
        return True
    if record['state'] != 'applied':
        return False
    if failed is not None and failed not in ({'step': 'open'}, {'step': 'create'}, {'step': 'link'}):
        return False
    if marker is None:
        return True
    return (marker.keys() == {'dir_device', 'dir_inode', 'tmp_name', 'tmp_inode'}
            and all(type(marker[k]) is int and marker[k] >= 0 for k in ('dir_device', 'dir_inode'))
            and (marker['tmp_inode'] is None or type(marker['tmp_inode']) is int and marker['tmp_inode'] >= 0)
            and isinstance(marker['tmp_name'], str) and marker['tmp_name'].startswith('.tier-receipt-')
            and '/' not in marker['tmp_name'] and '\x00' not in marker['tmp_name'])


def _valid_receipt(record: Document, route: Document) -> bool:
    receipt = record['receipt']
    if receipt.keys() != set('schema_version kind modelrouter_version route_id route_receipt_sha256 status attested '
                             'accepted retry_permitted output checks cooldown_events decided_at completed_at'.split()):
        return False
    status = receipt['status']
    completed = status == 'completed'
    rows = tier_receipt._checks(receipt['checks'])
    accepted = completed and all(row['status'] == 'pass' for row in rows)
    retry = status == 'abandoned' or not completed and route['sandbox'] == 'read-only'
    attested = receipt['attested']
    if (attested.keys() != set('agent_name agent_id observed_model observed_effort brief_sha256'.split())
            or any(v is not None and not isinstance(v, str) for v in attested.values())
            or completed and not (attested['observed_model'] and attested['observed_effort'])):
        return False
    output = receipt['output']
    if output is not None and (output.keys() != {'path', 'sha256', 'bytes'} or not isinstance(output['path'], str)
            or type(output['bytes']) is not int or output['bytes'] < 0
            or not re.fullmatch('[0-9a-f]{64}', output['sha256'])):
        return False
    expected_checks: set[str] = set()
    if completed:
        expected_checks.update(('G6', 'G7'))
        if output is not None:
            expected_checks.add('G2')
        validation = route['validation']
        if validation['json_output'] or validation['schema_sha256'] is not None:
            expected_checks.add('G3')
        if validation['schema_sha256'] is not None:
            expected_checks.add('G4')
    if len(rows) != len(expected_checks) or {row['id'] for row in rows} != expected_checks:
        return False
    events = tier_receipt._events(receipt['cooldown_events'])
    event = record['cooldown_event']
    if event is not None and (event['action'] not in ('set', 'extended') or event['reason'] != 'usage-limit'
            or event['source'] != 'caller' or event['destination'] != route['selected']['destination']):
        return False
    expected_events = [event] if event is not None else []
    expected_code = (0 if accepted else 5) if completed else 3
    return (events in (expected_events, [dict(cooldown.unreadable_row()), *expected_events])
            and (event is not None) == (status == 'usage-limit') and status in COMPLETION_STATUSES
            and receipt['schema_version'] == 2 and receipt['kind'] == 'tier-completion'
            and receipt['accepted'] is accepted and receipt['retry_permitted'] is retry
            and receipt['route_id'] == record['route_id']
            and receipt['route_receipt_sha256'] == record['route_receipt_sha256']
            and all(datetime.fromisoformat(receipt[key]).utcoffset() is not None
                    for key in ('decided_at', 'completed_at'))
            and type(record['exit_code']) is int and record['exit_code'] == expected_code)


def read_record(store: StateDir, route: Document) -> Document | None:
    raw = store.read(route['route_id'] + '.json', 'completions')
    if raw is None:
        return None
    try:
        if not isinstance(raw, bytes):
            raise ValueError
        record: Document = json.loads(raw)
        if (record.keys() != _RECORD or type(record['schema_version']) is not int or record['schema_version'] != 1
                or record['state'] not in ('reserved', 'applied', 'published') or not _lexical(record['receipt_path'])
                or record['route_id'] != route['route_id']
                or not re.fullmatch('[0-9a-f]{64}', record['route_receipt_sha256'])
                or not re.fullmatch('[0-9a-f]{64}', record['report_sha256'])
                or record['receipt_sha256'] != serialise(record['receipt'])[1]
                or not _valid_publication(record) or not _valid_receipt(record, route)):
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
        raise ReceiptError('completion-record-invalid') from None
    return record


def _lookup(report: Report) -> Document | None:
    record = read_record(report.store, report.route)
    if record is None:
        return None
    if record['route_receipt_sha256'] != report.route_hash:
        _refuse('completion-record-invalid')
    if record['report_sha256'] != report.digest:
        _refuse('completion-exists')
    return record


def _publish(report: Report, record: Document, save: Callable[[], None]) -> None:
    path = report.path

    def marker(parent: int, name: str, inode: int | None) -> None:
        info = os.fstat(parent)
        record['publication'] = dict(dir_device=info.st_dev, dir_inode=info.st_ino, tmp_name=name, tmp_inode=inode)
        save()

    def failure(step: str, parent: int, tmp: str | None) -> None:
        try:
            if _stat(parent, path.name) is not None:
                _refuse('receipt-exists')
            info = _stat(parent, tmp) if tmp is not None else None
        except OSError:
            _refuse('publication-uncertain')
        if tmp is not None:
            if (info is None or info.st_nlink != 1 or not stat.S_ISREG(info.st_mode)
                    or info.st_ino != record['publication']['tmp_inode']):
                _refuse('publication-uncertain')
        record.update(publication=None, publication_failed=dict(step=step))
        save()
        if tmp is not None:
            os.unlink(tmp, dir_fd=parent)

    def open_failed() -> None:
        # Only a demonstrably absent final name can settle a failed open.
        try:
            if path.parent.resolve() != path.parent:
                return
            path.lstat()
        except FileNotFoundError:
            record.update(publication=None, publication_failed=dict(step='open'))
            save()
            raise ReceiptError('receipt-unwritable') from None

    with report.destination(open_error=open_failed) as parent:
        info = _stat(parent, path.name)
        if info is not None:
            if stat.S_ISREG(info.st_mode) and (info.st_dev, info.st_ino) not in {i for _, i in report.inputs}:
                fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
                with os.fdopen(fd, 'rb') as stream:
                    if os.path.samestat(info, os.fstat(fd)) and hashlib.file_digest(stream, 'sha256').hexdigest() == (
                            record['receipt_sha256']):
                        return
            _refuse('receipt-exists')
        tier_receipt.publish_bytes(path, serialise(record['receipt'])[0], '.tier-receipt-', report.members,
                                   None, parent, marker=marker, failed=failure)


def command(args: Sequence[str], envelope: Row) -> int:
    options, roots = _parse(args)
    try:
        report = _prepare(options, roots)
        with report.store.lock('completions.lock'):
            report.store.ensure('completions')
            existing = _lookup(report)
            if existing and existing['publication'] is not None:
                _reconcile(report, existing)
            try:
                report.path = report.path.parent.resolve(strict=True) / report.path.name
            except (OSError, RuntimeError):
                pass
            if existing and existing['receipt_path'] != str(report.path):
                _repoint(report, existing)
            record = existing or _reserve(report)

            def save() -> None:
                _save(report, record)

            if record['state'] == 'reserved':
                event = record['cooldown_event']
                if event:
                    try:
                        cooldown.record_event(report.store, event['destination'], event['until'], event['reason'],
                                              event['source'], report.route['route_id'])
                    except StateRefused as exc:
                        # Damaged content must not block the completion. The receipt has the unreadable row.
                        if exc.rule != 'cooldown':
                            raise
                record['state'] = 'applied'
                save()
            if record['state'] == 'applied':
                _publish(report, record, save)
                record.update(state='published', publication=None, publication_failed=None)
                save()
            receipt = record['receipt']
            envelope.update(receipt=receipt, receipt_sha256=record['receipt_sha256'], output=receipt['output'],
                            receipt_path='[redacted]' if _secret_path(report.path) else str(report.path),
                            outcome='check_failed' if record['exit_code'] == 5 else receipt['status'])
            return int(record['exit_code'])
    except Usage:
        raise
    except ReceiptError as exc:
        _refuse(exc.code)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError):
        _refuse('invalid-completion-input')
