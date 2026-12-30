"""Scorer versions, pure dispatch, verdict policy and per-class offline replay."""
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Literal, get_args

from modelrouter.evals.model import JSON, EvalConfigError, Expected, Score, ScorerKind, ScorerSpec, Suite
from modelrouter.evals.scorers import regex, retrieval, schema, text, wer
from modelrouter.evals.scorers.judge import parse_judge_reply

SCORER_VERSIONS: Mapping[str, str] = MappingProxyType(dict.fromkeys(get_args(ScorerKind), '1'))
_PURE: Mapping[str, Callable[[Expected, object], Score]] = MappingProxyType({
    'exact': text.exact, 'normalised': text.normalised, 'contains': text.contains,
    'not_contains': text.not_contains, 'regex': regex.regex, 'json_schema': schema.json_schema,
    'wer': wer.wer, 'recall_at_k': retrieval.recall_at_k,
})


def scorer_versions_for(suite: Suite) -> dict[str, str]:
    return {task.scorer.kind: SCORER_VERSIONS[task.scorer.kind] for task in suite.tasks
            if task.kind == 'prompt' and task.scorer is not None}


def score(spec: ScorerSpec, expected: Expected, output: object) -> Score:
    if spec.kind not in _PURE:
        raise ValueError('judge uses the judge module; unit_tests requires containment')
    return _PURE[spec.kind](expected, output)


def case_verdict(score: Score | None) -> Literal['pass', 'fail', 'skipped', 'error']:
    if score is None or score.status == 'error':
        return 'error'
    if score.status == 'skipped':
        return 'skipped'
    return 'pass' if score.value == 1.0 else 'fail'


def gates(spec: ScorerSpec, *, judge_gates: bool) -> bool:
    return spec.replay_class != 'judge' or judge_gates


def agreement(scores: Iterable[Score]) -> float | None:
    counts = Counter(score.value for score in scores if score.status == 'scored')
    return max(counts.values()) / counts.total() if counts else None


@dataclass(frozen=True, slots=True)
class Recorded:
    score: Score | None
    output: JSON = None
    output_retained: bool = False
    judge_reply: str | None = None


def replay_score(spec: ScorerSpec, expected: Expected, recorded: Recorded) -> Score:
    if not recorded.output_retained:
        raise EvalConfigError('retained response missing')
    if spec.replay_class == 'pure':
        return score(spec, expected, recorded.output)
    if spec.replay_class == 'judge':
        if isinstance(recorded.judge_reply, str):
            return parse_judge_reply(recorded.judge_reply)
        if recorded.judge_reply is None and recorded.score is not None and recorded.score.status != 'scored':
            return recorded.score
        if recorded.judge_reply is None and not isinstance(recorded.output, str):
            return Score(0.0, 'fail', deterministic=False, reason='output_type')
        raise EvalConfigError('retained judge reply missing')
    if recorded.score is None:
        raise EvalConfigError('recorded executed-code score missing')
    return replace(recorded.score, details={**recorded.score.details, 'scorer_replay': 'recorded'})

TYPE_CHECKING = False

if not TYPE_CHECKING:
    from modelrouter import _child_getattr

    __getattr__ = _child_getattr(__name__)

del TYPE_CHECKING
