"""Read the account's ordinary classes."""

import datetime
import hashlib
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from . import approvals
from ._ids import secret_shaped


@dataclass(frozen=True, slots=True)
class OrdinaryClasses:
    classes: frozenset[str]
    source: Literal['packaged', 'file']
    sha256: str | None
    usable: bool
    reason: str | None

    def receipt(self) -> dict[str, object]:
        return {k: getattr(self, k) for k in ('source', 'sha256', 'usable', 'reason')}


def data_classes_path(home: Path) -> Path:
    return approvals.approvals_path(home).with_name('data-classes.toml')


def valid_class(value: object) -> bool:
    return isinstance(value, str) and bool(approvals._RUN_CLASS.fullmatch(value)) and not secret_shaped(value)


def _parse(data: bytes) -> frozenset[str]:
    doc = tomllib.loads(data.decode())
    if doc.keys() != {'schema_version', 'ordinary', 'recorded_by', 'recorded_on'}:
        raise approvals._Invalid('document keys')
    if type(doc['schema_version']) is not int or doc['schema_version'] != 1:
        raise approvals._Invalid('schema version')
    values = doc['ordinary']
    if not isinstance(values, list) or not all(valid_class(value) for value in values):
        raise approvals._Invalid('ordinary')
    if 'unscreened' in values or len(set(values)) != len(values):
        raise approvals._Invalid('ordinary')
    if not isinstance(doc['recorded_by'], str) or not doc['recorded_by'].strip():
        raise approvals._Invalid('recorded by')
    date = doc['recorded_on']
    if type(date) is not datetime.date and not (isinstance(date, str) and date.strip()):
        raise approvals._Invalid('recorded on')
    return frozenset(values)


def read_ordinary(path: Path | None = None, *, home: Path | None = None, uid: int | None = None) -> OrdinaryClasses:
    digest = None
    try:
        if path is None:
            path = data_classes_path(home if home is not None else approvals.account_home(uid))
        data = approvals.read_trusted_file(path, os.getuid() if uid is None else uid)
        digest = hashlib.sha256(data).hexdigest()
        return OrdinaryClasses(_parse(data), 'file', digest, True, None)
    except FileNotFoundError:
        return OrdinaryClasses(frozenset({'synthetic'}), 'packaged', None, True, None)
    except approvals._Invalid as exc:
        reason = str(exc)
    except (ValueError, RecursionError):
        reason = 'parse error'
    except (OSError, KeyError):
        reason = 'path unreadable'
    return OrdinaryClasses(frozenset(), 'file', digest, False, reason)
