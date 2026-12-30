"""Closed task vocabulary and explicit offline routing policy."""

import os
import pwd
import re
import stat
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, fields
from importlib.resources import files
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Final, cast

from modelrouter._protected import protected_rule
from modelrouter.exceptions import ConfigurationError
from modelrouter.utils._env import getenv

from ._ids import secret_shaped

TASK_CLASSES: Final[tuple[str, ...]] = (
    'code.review', 'code.generate', 'code.test', 'docs.draft', 'docs.summarise',
    'json.extract', 'embed.search', 'audio.transcribe', 'judge.score',
)


@dataclass(frozen=True, slots=True)
class TaskPolicy:
    task_class: str
    modality: str
    capabilities: tuple[str, ...]
    data_classes: frozenset[str]
    max_context_needed: int
    suites: tuple[str, ...]
    fallback: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RoutingPolicy:
    min_runs: int
    min_agreement: float
    max_evidence_age_days: int
    pass_threshold: float
    max_runs: int
    tasks: Mapping[str, TaskPolicy]
    source: str

    def __post_init__(self) -> None:
        object.__setattr__(self, 'tasks', MappingProxyType(dict(self.tasks)))


def _table(value: object, keys: set[str], prefix: str = '', *, optional: tuple[str, ...] = ()) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise ValueError(prefix or 'policy')
    for key in sorted((value.keys() ^ keys).difference(optional)):
        raise ValueError(prefix + key)
    return cast(Mapping[str, object], value)


def _integer(value: object, key: str, minimum: int) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(key)
    return value


def _days(value: object, key: str) -> int:
    days = _integer(value, key, 1)
    if days > 36500:  # A larger age leaves the range of dates.
        raise ValueError(key)
    return days


def _fraction(value: object, key: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not 0 <= value <= 1:
        raise ValueError(key)
    return float(value)


def _strings(value: object, key: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(v, str) or not v for v in value):
        raise ValueError(key)
    return tuple(value)


def _fallback(value: object, key: str) -> tuple[str, ...]:
    chain = _strings(value, key)
    grammar = r'[a-z0-9][a-z0-9_.-]{0,63}/[a-z0-9][a-z0-9_.-]{0,63}'
    if len(set(chain)) != len(chain) or any(re.fullmatch(grammar, name) is None for name in chain):
        raise ValueError(key)
    if any(secret_shaped(name) for name in chain):
        raise ConfigurationError(key + ' contains a secret-shaped identifier')
    return chain


def _read_override(path: Path) -> bytes:
    try:
        home = PurePosixPath(pwd.getpwuid(os.getuid()).pw_dir)
        if not path.is_absolute() or protected_rule(PurePosixPath(path), home=home):
            raise ValueError('policy-path')
        resolved = path.resolve(strict=True)
        if protected_rule(PurePosixPath(resolved), home=home):
            raise ValueError('policy-path')
        # The type and the size are checked on the opened file, not on its name.
        fd = os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > 1024 * 1024:
                raise ValueError('policy-path')
            with open(fd, 'rb', closefd=False) as stream:
                raw = stream.read(1024 * 1024 + 1)
        finally:
            os.close(fd)
        if len(raw) > 1024 * 1024:
            raise ValueError('policy-path')
        return raw
    except (OSError, RuntimeError, KeyError):
        raise ValueError('policy-path') from None


def load_policy(path: str | os.PathLike[str] | None = None) -> RoutingPolicy:
    """Load the packaged or override routing policy.

    A malformed policy field raises ValueError with its dotted field name as the message.
    A secret-shaped fallback identifier raises modelrouter.exceptions.ConfigurationError
    instead of ValueError. Its message never contains the identifier's value.
    """
    from modelrouter.profiles import Capabilities

    selected = path if path is not None else getenv('ROUTING_POLICY') or None
    source = os.fspath(selected) if selected is not None else 'packaged'
    raw = (_read_override(Path(selected)) if selected is not None
           else files(__package__).joinpath('policy.toml').read_bytes())
    data = _table(tomllib.loads(raw.decode()), {
        'min_runs', 'min_agreement', 'max_evidence_age_days', 'pass_threshold', 'tasks',
    })
    tasks = _table(data['tasks'], set(TASK_CLASSES), 'tasks.')
    parsed = {}
    for name, value in tasks.items():
        prefix = 'tasks.' + name + '.'
        task = _table(value, {'modality', 'capabilities', 'data_classes', 'max_context_needed', 'suites'},
                      prefix, optional=('fallback',))
        modality = task['modality']
        if not isinstance(modality, str) or modality not in {'text', 'image', 'audio', 'embedding'}:
            raise ValueError(prefix + 'modality')
        capabilities = _strings(task['capabilities'], prefix + 'capabilities')
        if set(capabilities) - {f.name for f in fields(Capabilities)}:
            raise ValueError(prefix + 'capabilities')
        classes = frozenset(_strings(task['data_classes'], prefix + 'data_classes'))
        if not classes:
            raise ValueError(prefix + 'data_classes')
        suites = _strings(task['suites'], prefix + 'suites')
        if len(set(suites)) != len(suites) or any(re.fullmatch(r'[A-Za-z0-9_-]+/[A-Za-z0-9_-]+', s) is None
                                               for s in suites):
            raise ValueError(prefix + 'suites')
        parsed[name] = TaskPolicy(name, modality, capabilities, classes,
                                  _integer(task['max_context_needed'], prefix + 'max_context_needed', 0), suites,
                                  _fallback(task.get('fallback', []), prefix + 'fallback'))
    return RoutingPolicy(_integer(data['min_runs'], 'min_runs', 1),
                         _fraction(data['min_agreement'], 'min_agreement'),
                         _days(data['max_evidence_age_days'], 'max_evidence_age_days'),
                         _fraction(data['pass_threshold'], 'pass_threshold'), 10, parsed, source)
