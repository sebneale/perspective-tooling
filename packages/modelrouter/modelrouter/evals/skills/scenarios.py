"""Strict scenario declarations and identity-only conversion to runner cases."""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

from ..model import Case, EvalConfigError, Fixture, case_identity, positive, regex
from ..security import DEFAULT_ALLOWED_ROOTS, PathRefused, suite_path, validate_suite_directory
from ..suite import _identifier, _load_fixtures, _model, _toml


def _string(value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise EvalConfigError('strings must be non-empty')


@dataclass(frozen=True, slots=True)
class Scenario:
    id: str
    description: str
    fixture: str | None = None
    prompt: str | None = None
    expected_exit: int | None = None
    expected_output_regex: str | None = None
    expected_files: tuple[str, ...] = ()
    expected_tool_calls: tuple[str, ...] = ()
    forbidden_actions: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _identifier({'id': self.id})
        for value in (self.id, self.description):
            _string(value)
        for optional_value in (self.fixture, self.prompt, self.expected_output_regex):
            if optional_value is not None:
                _string(optional_value)
        if self.expected_exit is not None and type(self.expected_exit) is not int:
            raise EvalConfigError('expected_exit must be an integer')
        regex(self.expected_output_regex)
        for name in ('expected_files', 'expected_tool_calls', 'forbidden_actions'):
            values = getattr(self, name)
            if not isinstance(values, (tuple, list)):
                raise EvalConfigError('expected a sequence of strings')
            for value in values:
                _string(value)
            if len(set(values)) != len(values):
                raise EvalConfigError('duplicate tuple entry')
            object.__setattr__(self, name, tuple(values))
        for value in self.expected_files:
            suite_path(Path('.'), value)
            if PurePosixPath(value).is_absolute():
                raise PathRefused('relative-path-required')
            if '\\' in value or '\0' in value or not PurePosixPath(value).parts:
                raise PathRefused('relative-path-required')


@dataclass(frozen=True, slots=True)
class ScenarioSuite:
    id: str
    owner: str
    version: str
    scenarios: tuple[Scenario, ...]
    fixtures: tuple[Fixture, ...] = ()
    trusted: bool = False

    def __post_init__(self) -> None:
        _identifier({'id': self.id})
        if not isinstance(self.trusted, bool):
            raise EvalConfigError('trusted must be a boolean')
        for value in (self.id, self.owner, self.version):
            _string(value)
        for name in ('scenarios', 'fixtures'):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not self.scenarios:
            raise EvalConfigError('suite requires scenarios')
        for entries in (self.scenarios, self.fixtures):
            if len({entry.id for entry in entries}) != len(entries):
                raise EvalConfigError('duplicate declared id')
        for scenario in self.scenarios:
            if scenario.fixture is not None and scenario.fixture not in {f.id for f in self.fixtures}:
                raise EvalConfigError('scenario names undeclared fixture')


def load_scenarios(
    suite_dir: str | os.PathLike[str], *, allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS,
) -> ScenarioSuite:
    """Load declarations using the suite parser; never read fixture bytes."""
    directory = validate_suite_directory(suite_dir)
    data = _toml(directory / 'suite.toml', directory)
    _identifier(data)
    names = data.get('scenarios')
    if not isinstance(names, list) or not names or any(not isinstance(p, str) or not p for p in names):
        raise EvalConfigError('scenarios must be a non-empty array of relative paths')
    fixtures = _load_fixtures(directory, allowed_roots)
    scenarios = []
    for name in names:
        if Path(name).is_absolute():
            raise PathRefused('relative-task-required')
        raw = _toml(suite_path(directory, name), directory)
        _identifier(raw)
        scenarios.append(raw)
    if 'fixtures' in data:
        raise EvalConfigError('fixtures must be declared in fixtures.toml')
    return _model(ScenarioSuite, {**data, 'scenarios': scenarios, 'fixtures': [asdict(f) for f in fixtures]})


def scenario_cases(suite: ScenarioSuite, scenario: Scenario, *, repeats: int = 1) -> tuple[Case, ...]:
    """Preserve declared identities with the runner's shared repeat convention."""
    positive(repeats, 'repeats', integer=True)
    return tuple(case_identity(suite.id, scenario.id, repeat, scenario.fixture) for repeat in range(1, repeats + 1))
