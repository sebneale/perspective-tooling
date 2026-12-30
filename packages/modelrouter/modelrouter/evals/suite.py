"""Strict TOML suite loading, with fixture reads deferred until runner preflight.

Layout: suite.toml holds Suite keys, a relative ``tasks = ["task.toml"]``
list, and optional [retention], [limits], [judge] tables. Each task file holds
Task keys with [scorer], [expected], [sampling], or [subprocess] and
[subprocess.expect] tables. fixtures.toml holds [[fixture]] entries, including
id, path, sha256, kind, unprotected, synthetic and source_note.

Expected fields: text for exact/normalised/contains/not_contains/wer, regex for
regex, json_schema for json_schema, items plus k for recall_at_k, unit_tests
(string declarations) for unit_tests, rubric for judge. Schema tables remain
opaque JSON for a later scorer; no optional schema package is imported.

Runner ordering: validate_results_root -> load_suite (all fixture paths) ->
create_run_directory -> read_fixture. Loading never reads fixture bytes.
"""
from __future__ import annotations

import hashlib
import os
import re
import tomllib
import types
from collections.abc import Mapping
from dataclasses import MISSING, fields, is_dataclass, replace
from pathlib import Path
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

from .model import JSON, EvalConfigError, Fixture, Suite, Task, freeze
from .security import (
    DEFAULT_ALLOWED_ROOTS,
    PathRefused,
    read_validated,
    suite_path,
    validate_path,
    validate_suite_directory,
)


def _value(value: object, annotation: object) -> object:
    if annotation == JSON:
        try:
            return freeze(value)
        except RecursionError:
            raise EvalConfigError('invalid JSON schema') from None
    origin, args = get_origin(annotation), get_args(annotation)
    if origin in (Union, types.UnionType):
        for option in args:
            try:
                return _value(value, option)
            except EvalConfigError:
                pass
        raise EvalConfigError('wrong field type')
    if origin is Literal:
        if any(type(value) is type(option) and value == option for option in args):
            return value
    elif origin is tuple:
        if isinstance(value, list):
            return tuple(_value(v, args[0]) for v in value)
    elif origin is Mapping:
        if isinstance(value, dict):
            return {_value(k, args[0]): _value(v, args[1]) for k, v in value.items()}
    elif isinstance(annotation, type) and is_dataclass(annotation):
        return _model(annotation, value)
    elif annotation is float:
        if type(value) in (float, int):
            return value
    elif annotation is Path:
        if isinstance(value, Path):
            return value
    elif annotation is type(None):
        if value is None:
            return None
    elif annotation in (str, int, bool) and type(value) is annotation:
        return value
    raise EvalConfigError('wrong field type')


def _model[T](cls: type[T], data: object) -> T:
    if not isinstance(data, dict):
        raise EvalConfigError('expected TOML table')
    hints = get_type_hints(cls)
    if set(data) - set(hints):
        raise EvalConfigError('unknown configuration key')
    kwargs: dict[str, Any] = {}
    for field in fields(cls):  # type: ignore[arg-type]
        if field.name in data:
            kwargs[field.name] = _value(data[field.name], hints[field.name])
        elif field.default is MISSING and field.default_factory is MISSING:
            raise EvalConfigError('missing required configuration key')
    return cls(**kwargs)


def _toml(path: Path, suite_dir: Path) -> dict[str, Any]:
    data = read_validated(validate_path(path, suite_dir=suite_dir, allowed_roots=()))
    try:
        return tomllib.loads(data.decode('utf-8'))
    except (tomllib.TOMLDecodeError, UnicodeError, RecursionError):
        raise EvalConfigError('invalid TOML') from None


def _identifier(data: Mapping[str, object]) -> str:
    value = data.get('id')
    if not isinstance(value, str) or re.fullmatch('[A-Za-z0-9_-]+', value) is None:
        raise EvalConfigError('invalid declared id')
    return value


def _load_fixtures(
    directory: Path, allowed_roots: tuple[str | os.PathLike[str], ...],
) -> tuple[Fixture, ...]:
    """Parse fixture declarations and validate paths without reading their bytes."""
    fixtures_data = _toml(directory / 'fixtures.toml', directory)
    if set(fixtures_data) - {'fixture'} or not isinstance(fixtures_data.get('fixture', []), list):
        raise EvalConfigError('invalid fixtures table')
    fixtures = []
    for raw in fixtures_data.get('fixture', []):
        if not isinstance(raw, dict):
            raise EvalConfigError('invalid fixture table')
        declared_id = _identifier(raw)
        if not isinstance(raw.get('path'), str):
            raise EvalConfigError('invalid fixture path')
        candidate = suite_path(directory, raw['path'], declared_id=declared_id)
        validated = validate_path(
            candidate, suite_dir=None if Path(raw['path']).is_absolute() else directory,
            allowed_roots=allowed_roots, declared_id=declared_id,
        )
        try:
            fixtures.append(_model(Fixture, {**raw, 'path': validated.path}))
        except EvalConfigError as exc:
            raise EvalConfigError(f'fixture {declared_id}: {exc}') from None
    return tuple(fixtures)


def load_suite(
    suite_dir: str | os.PathLike[str], *, allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS,
) -> Suite:
    """Load declarations and validate all paths, without reading fixture bytes."""
    directory = validate_suite_directory(suite_dir)
    data = _toml(directory / 'suite.toml', directory)
    _identifier(data)
    task_files = data.get('tasks')
    if not isinstance(task_files, list) or not task_files or any(not isinstance(p, str) for p in task_files):
        raise EvalConfigError('tasks must be a non-empty array of relative paths')
    fixtures = _load_fixtures(directory, allowed_roots)
    tasks = []
    for name in task_files:
        if Path(name).is_absolute():
            raise PathRefused('relative-task-required')
        raw = _toml(suite_path(directory, name), directory)
        declared_id = _identifier(raw)
        try:
            task = _model(Task, raw)
            if task.subprocess is not None:
                executable = suite_path(directory, task.subprocess.argv[0], declared_id=declared_id)
                validated = validate_path(executable, suite_dir=directory, allowed_roots=(), declared_id=declared_id)
                task = replace(task, subprocess=replace(
                    task.subprocess, argv=(str(validated.path), *task.subprocess.argv[1:])))
            tasks.append(task)
        except PathRefused:
            raise
        except EvalConfigError as exc:
            raise EvalConfigError(f'task {declared_id}: {exc}') from None
    # Models already parsed above are supplied after parsing the remaining suite keys.
    suite_fields = {k: v for k, v in data.items() if k != 'tasks'}
    if 'fixtures' in suite_fields:
        raise EvalConfigError('fixtures must be declared in fixtures.toml')
    # Keep the strict generic parser for all suite scalar and nested-table keys.
    hints = get_type_hints(Suite)
    if set(suite_fields) - set(hints):
        raise EvalConfigError('unknown suite key')
    kwargs = {k: _value(v, hints[k]) for k, v in suite_fields.items()}
    for field in fields(Suite):
        if field.name != 'tasks' and field.default is MISSING and field.default_factory is MISSING:
            if field.name not in kwargs:
                raise EvalConfigError('missing required suite key')
    return Suite(**kwargs, tasks=tuple(tasks), fixtures=tuple(fixtures))  # type: ignore[arg-type]


def read_fixture(
    fixture: Fixture, *, suite_dir: str | os.PathLike[str],
    allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS,
) -> bytes:
    """Re-validate path policy and pin identity at read time, then verify SHA-256.

    Loading proves path policy but retains only the resolved path. This read
    pins identity afresh; the declared SHA-256 binds the fixture content.
    """
    directory = validate_suite_directory(suite_dir)
    validated = validate_path(fixture.path, suite_dir=directory, allowed_roots=allowed_roots, declared_id=fixture.id)
    data = read_validated(validated)
    if hashlib.sha256(data).hexdigest() != fixture.sha256:
        raise EvalConfigError(f'fixture {fixture.id}: SHA-256 mismatch')
    return data
