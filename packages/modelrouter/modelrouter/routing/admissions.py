"""Read local CLI admissions."""

import hashlib
import os
import re
import sys
import tomllib
from dataclasses import dataclass, fields
from datetime import date

from . import approvals

_KEYS = {'tool', 'flag', 'help_sha256', 'admitted_by', 'admitted_on'}


@dataclass(frozen=True)
class VersionRow:
    tool: str
    version: str
    binary_sha256: str
    help_sha256: str
    level: str
    cells: tuple[str, ...]
    evidence_sha256: str
    router_version: str
    admitted_by: str
    admitted_on: str

    def matches(self, tool: str, version: str | None, binary: str | None, help_sha: str | None) -> bool:
        return (self.tool, self.version, self.binary_sha256, self.help_sha256) == (tool, version, binary, help_sha)


@dataclass(frozen=True)
class AdmissionFile:
    help_rows: set[tuple[str, str, str]]
    versions: tuple[VersionRow, ...]
    sha256: str | None


def _day(value: object) -> str:
    if isinstance(value, str):
        value = date.fromisoformat(value)
    if type(value) is not date:
        raise approvals._Invalid('admission date')
    return value.isoformat()


def _version_row(row: object) -> VersionRow:
    keys = {f.name for f in fields(VersionRow)}
    if not isinstance(row, dict) or row.keys() != keys:
        raise approvals._Invalid('version row keys')
    if not all(isinstance(row[k], str) for k in keys - {'admitted_on', 'cells'}):
        raise approvals._Invalid('version row fields')
    if (row['tool'] not in ('claude', 'codex') or not row['version'].isprintable()
            or not 0 < len(row['version'].encode()) <= 32
            or not row['router_version'].strip() or not row['admitted_by'].strip()):
        raise approvals._Invalid('version row fields')
    if not all(re.fullmatch('[0-9a-f]{64}', row[k]) for k in ('binary_sha256', 'help_sha256', 'evidence_sha256')):
        raise approvals._Invalid('digest')
    allowed = ('baseline', 'web-search', 'web-fetch') if row['tool'] == 'claude' else ('baseline', 'web-search')
    cells = row['cells']
    if (not isinstance(cells, list) or any(cell not in allowed for cell in cells) or len(set(cells)) != len(cells)
            or row['level'] != ('live' if cells else 'offline')):
        raise approvals._Invalid('version row cells or level')
    return VersionRow(**{**row, 'cells': tuple(cells), 'admitted_on': _day(row['admitted_on'])})


def read_file(uid: int | None = None, *, quiet_missing: bool = False) -> AdmissionFile:
    try:
        home = approvals.account_home(uid)
        path = home / '.config' / 'modelrouter' / 'cli-admissions.toml'
        data = approvals.read_trusted_file(path, os.getuid() if uid is None else uid, directory_depth=3)
        doc = tomllib.loads(data.decode())
        schema = doc.get('schema_version')
        keys = doc.keys() - {'schema_version'}
        if type(schema) is int and schema == 2:
            if not keys or not keys <= {'admitted', 'version'}:
                raise approvals._Invalid('document keys')
        else:
            if doc.keys() != {'schema_version', 'admitted'}:
                raise approvals._Invalid('document keys')
            if type(schema) is not int or schema != 1:
                raise approvals._Invalid('schema version')
        for key in keys:
            if not isinstance(doc[key], list):
                raise approvals._Invalid(f'{key} rows')
        versions = tuple(_version_row(row) for row in doc.get('version', ()))
        rows = set()
        for row in doc.get('admitted', ()):
            if not isinstance(row, dict) or row.keys() != _KEYS:
                raise approvals._Invalid('row keys')
            if not all(isinstance(row[k], str) and row[k].strip() for k in _KEYS - {'admitted_on'}):
                raise approvals._Invalid('row fields')
            if not re.fullmatch('[0-9a-f]{64}', row['help_sha256']):
                raise approvals._Invalid('digest')
            _day(row['admitted_on'])
            rows.add((row['tool'], row['flag'], row['help_sha256']))
        return AdmissionFile(rows, versions, hashlib.sha256(data).hexdigest())
    except approvals._Invalid as exc:
        reason = str(exc)
    except FileNotFoundError:
        if quiet_missing:
            return AdmissionFile(set(), (), None)
        reason = 'file missing'
    except (ValueError, RecursionError):
        reason = 'parse error'
    except (OSError, KeyError):
        reason = 'path unreadable'
    print(f'cli-admissions.toml unusable: {reason}', file=sys.stderr)
    return AdmissionFile(set(), (), None)
