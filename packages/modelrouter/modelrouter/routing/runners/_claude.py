"""Restricted Claude print-mode arguments."""

import math
import re
from dataclasses import dataclass
from decimal import Decimal

from .._ids import secret_shaped
from ..tier_paths import RunnerRefused
from ._request import RunRequest

USAGE_LIMIT_SOURCE = None
USAGE_LIMIT_RULES: tuple[bytes, ...] = ()


@dataclass(frozen=True, kw_only=True)
class TierRunRequest(RunRequest):
    budget_usd: int | float | None = None


def argv(req: RunRequest) -> list[str]:
    if req.sandbox not in ('read-only', 'workspace-write'):
        raise RunnerRefused('invalid-sandbox')
    if not re.fullmatch('[a-z0-9][a-z0-9_.-]{0,63}', req.model) or secret_shaped(req.model) or req.effort not in (
        'low', 'medium', 'high', 'xhigh', 'max'
    ):
        raise RunnerRefused('invalid-runner-path')
    tools = 'Read,Glob,Grep'
    args = ['claude', '-p', '--restricted', '--strict-mcp-config', '--disable-slash-commands',
            '--model', req.model, '--effort', req.effort, '--tools']
    if req.sandbox == 'workspace-write':
        args.extend((tools + ',Edit,Write', '--permission-mode', 'acceptEdits'))
    else:
        args.append(tools)
    args.extend(('--permission-prompts', 'none', '--output-format', 'text', '--no-session-persistence'))
    if isinstance(req, TierRunRequest) and req.budget_usd is not None:
        budget = req.budget_usd
        if (isinstance(budget, bool) or not isinstance(budget, (int, float)) or budget <= 0
                or isinstance(budget, float) and not math.isfinite(budget)):
            raise RunnerRefused('invalid-runner-path')
        amount = format(Decimal(str(budget)), 'f')
        if '.' in amount:
            amount = amount.rstrip('0').rstrip('.')
        args.extend(('--max-budget-usd', amount))
    return args
