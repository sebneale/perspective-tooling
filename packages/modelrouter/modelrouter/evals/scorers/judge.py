"""Judge prompt/reply handling; transport and accounting belong to the caller."""
import json
import re
from collections.abc import Callable
from typing import Literal

from modelrouter.evals.budget import EvalAbort
from modelrouter.evals.model import EvalConfigError, JudgeSpec, Score


def check_judge_config(spec: JudgeSpec) -> None:
    if '{output}' not in spec.prompt_template:
        raise EvalConfigError('judge prompt_template requires {output}')


def render_judge_prompt(spec: JudgeSpec, *, output: str, rubric: str, prompt: str | None) -> str:
    check_judge_config(spec)
    values = {'output': output, 'rubric': rubric, 'prompt': prompt or ''}
    return re.sub(r'\{(output|rubric|prompt)\}', lambda match: values[match[1]], spec.prompt_template)


def _failed() -> Score:
    return Score(0.0, 'error', deterministic=False, status='error', reason='judge_failed')


def parse_judge_reply(text: str) -> Score:
    if not isinstance(text, str):
        return _failed()
    try:
        reply = json.loads(text.strip())
    except (ValueError, RecursionError):
        return _failed()
    if (not isinstance(reply, dict) or reply.get('verdict') not in ('pass', 'fail')
            or ('reason' in reply and not isinstance(reply['reason'], str))):
        return _failed()
    passed = reply['verdict'] == 'pass'
    return Score(float(passed), 'pass' if passed else 'fail', deterministic=False)


def judge_score(call: Callable[[str], str], spec: JudgeSpec, *, output: str,
                rubric: str, prompt: str | None) -> Score:
    if not isinstance(output, str):
        return Score(0.0, 'fail', deterministic=False, reason='output_type')
    rendered = render_judge_prompt(spec, output=output, rubric=rubric, prompt=prompt)
    try:
        return parse_judge_reply(call(rendered))
    except EvalAbort:
        raise
    except Exception:
        return _failed()


def judge_skipped(reason: Literal['judge_unavailable', 'budget']) -> Score:
    return Score(0.0, 'skipped', deterministic=False, status='skipped', reason=reason)
