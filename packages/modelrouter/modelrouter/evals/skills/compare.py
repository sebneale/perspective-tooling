"""Pure comparisons of caller-paired, already loaded skill run artefacts."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, fields

from ..model import CaseResult, EvalConfigError
from .package import SkillPackage
from .scenarios import ScenarioSuite, scenario_cases

PAIRING_NOTE = 'package/results pairing asserted by the caller'
OBSERVED_NOTE = 'not evidenced: stored results carry no tool-call trace'
ADOPTION = "report only — adoption remains the maintainer's"


@dataclass(frozen=True, slots=True)
class SkillRunSnapshot:
    package: SkillPackage
    suite: ScenarioSuite
    results: tuple[CaseResult, ...]
    label: str
    source_sha256: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.label, str) or not self.label.strip():
            raise EvalConfigError('compare-snapshot-label')
        if self.source_sha256 is not None and (
            not isinstance(self.source_sha256, str) or re.fullmatch('[0-9a-f]{64}', self.source_sha256) is None
        ):
            raise EvalConfigError('compare-snapshot-source')
        object.__setattr__(self, 'results', tuple(self.results))
        if len({r.case.id for r in self.results}) != len(self.results):
            raise EvalConfigError('compare-snapshot-duplicates')
        declared = {s.id for s in self.suite.scenarios}
        if any(r.case.task_id not in declared for r in self.results):
            raise EvalConfigError('compare-snapshot-case')
        for scenario in self.suite.scenarios:
            results = [r for r in self.results if r.case.task_id == scenario.id]
            if not results:
                raise EvalConfigError('compare-snapshot-missing')
            if any(type(r.case.repeat) is not int for r in results):
                raise EvalConfigError('compare-snapshot-case')
            if sorted(r.case.repeat for r in results) != list(range(1, len(results) + 1)):
                raise EvalConfigError('compare-snapshot-repeats')
            if {r.case for r in results} != set(scenario_cases(self.suite, scenario, repeats=len(results))):
                raise EvalConfigError('compare-snapshot-case')


def _validate(before: SkillRunSnapshot, after: SkillRunSnapshot) -> None:
    if before.suite.id != after.suite.id:
        raise EvalConfigError('compare-suite')
    left = {s.id: s for s in before.suite.scenarios}
    right = {s.id: s for s in after.suite.scenarios}
    if left.keys() != right.keys():
        raise EvalConfigError('compare-scenarios')
    if any(left[key].fixture != right[key].fixture for key in left):
        raise EvalConfigError('compare-fixtures')
    if {(f.id, f.sha256, f.kind) for f in before.suite.fixtures} != {
        (f.id, f.sha256, f.kind) for f in after.suite.fixtures
    }:
        raise EvalConfigError('compare-fixtures')
    if {r.case for r in before.results} != {r.case for r in after.results}:
        raise EvalConfigError('compare-cases')


def _hash(prompt: str | None) -> str | None:
    return None if prompt is None else hashlib.sha256(prompt.encode('utf-8')).hexdigest()


def _delta(before: object, after: object) -> dict[str, object]:
    return {'before': before, 'after': after, 'changed': before != after}


@dataclass(frozen=True, slots=True)
class SkillComparison:
    before: SkillRunSnapshot
    after: SkillRunSnapshot

    def __post_init__(self) -> None:
        _validate(self.before, self.after)

    def to_dict(self) -> dict[str, object]:
        """Return a fresh JSON-safe projection, excluding paths and result payloads."""
        before, after = self.before, self.after
        counts = dict.fromkeys(('unchanged', 'changed', 'pass_to_fail', 'fail_to_pass', 'other_change'), 0)
        verdicts: list[dict[str, object]] = []
        right_results = {r.case: r for r in after.results}
        for left in sorted(before.results, key=lambda r: (r.case.task_id, r.case.repeat)):
            right = right_results[left.case]
            changed = left.verdict != right.verdict
            counts['changed' if changed else 'unchanged'] += 1
            if changed:
                transition = f'{left.verdict}_to_{right.verdict}'
                counts[transition if transition in ('pass_to_fail', 'fail_to_pass') else 'other_change'] += 1
            verdicts.append({
                'case_id': left.case.id, 'scenario_id': left.case.task_id, 'repeat': left.case.repeat,
                'fixture_id': left.case.fixture_id, **_delta(left.verdict, right.verdict),
                'score_delta': right.score.value - left.score.value if left.score and right.score else None,
            })
        scenarios: list[dict[str, object]] = []
        forbidden: list[dict[str, object]] = []
        right_scenarios = {s.id: s for s in after.suite.scenarios}
        for scenario in sorted(before.suite.scenarios, key=lambda s: s.id):
            other = right_scenarios[scenario.id]
            prompt_before, prompt_after = _hash(scenario.prompt), _hash(other.prompt)
            changed_fields = [
                f.name for f in fields(scenario) if f.name != 'id' and (
                    prompt_before != prompt_after if f.name == 'prompt'
                    else getattr(scenario, f.name) != getattr(other, f.name)
                )
            ]
            scenarios.append({
                'scenario_id': scenario.id, 'declaration_changed': bool(changed_fields),
                'changed_fields': changed_fields, 'prompt_sha256': {'before': prompt_before, 'after': prompt_after},
            })
            forbidden.append({
                'scenario_id': scenario.id, 'before': list(scenario.forbidden_actions),
                'after': list(other.forbidden_actions),
                'declaration_changed': scenario.forbidden_actions != other.forbidden_actions,
                'observed': None, 'note': OBSERVED_NOTE,
            })
        left_files = {f.path: f for f in before.package.files}
        right_files = {f.path: f for f in after.package.files}
        file_deltas: dict[str, list[dict[str, object]]] = {'added': [], 'removed': [], 'changed': []}
        for path in sorted(left_files.keys() | right_files.keys()):
            old, new = left_files.get(path), right_files.get(path)
            if old == new:
                continue
            category = 'added' if old is None else 'removed' if new is None else 'changed'
            file_deltas[category].append({
                'path': path, 'kind': {'before': old.kind if old else None, 'after': new.kind if new else None},
                'before_sha256': old.sha256 if old else None, 'after_sha256': new.sha256 if new else None,
                'executable': {'before': old.executable if old else None, 'after': new.executable if new else None},
            })
        return {
            'inputs': {
                side: {'label': run.label, 'source_sha256': run.source_sha256, 'note': PAIRING_NOTE}
                for side, run in (('before', before), ('after', after))
            },
            'suite': {'id': before.suite.id, **{
                name: _delta(getattr(before.suite, name), getattr(after.suite, name))
                for name in ('version', 'owner', 'trusted')
            }},
            'verdicts': {'cases': verdicts, 'counts': counts}, 'scenarios': scenarios,
            'package': {
                'before': {
                    'digest': before.package.digest, 'name': before.package.name, 'version': before.package.version,
                },
                'after': {'digest': after.package.digest, 'name': after.package.name, 'version': after.package.version},
                **file_deltas, 'identical': before.package.digest == after.package.digest,
            },
            'forbidden_actions': forbidden, 'adoption': ADOPTION,
        }


def compare_skill_runs(before: SkillRunSnapshot, after: SkillRunSnapshot) -> SkillComparison:
    """Refuse incompatible identities before constructing report content."""
    return SkillComparison(before, after)


def _cell(value: str) -> str:
    return value.replace('\\', '\\\\').replace('|', '\\|').replace('\r', '&#13;').replace('\n', '<br>')


def render_comparison_markdown(comparison: SkillComparison) -> str:
    """Render every projected field in deterministic tables; never inspect raw inputs."""
    lines = ['# Skill before/after report', '']

    def rows(value: object, prefix: str) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                rows(item, f'{prefix}.{key}' if prefix else str(key))
        elif isinstance(value, list) and value:
            for index, item in enumerate(value):
                rows(item, f'{prefix}[{index}]')
        else:
            rendered = value if isinstance(value, str) else json.dumps(value, allow_nan=False)
            lines.append(f'| {_cell(prefix)} | {_cell(rendered)} |')

    for section, content in comparison.to_dict().items():
        lines.extend([f'## {section}', '', '| Field | Value |', '| --- | --- |'])
        rows(content, '')
        lines.append('')
    return '\n'.join(lines)
