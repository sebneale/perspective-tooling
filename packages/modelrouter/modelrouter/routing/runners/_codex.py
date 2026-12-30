"""Pinned codex-exec/2 argument table."""

import re

from .._ids import secret_shaped
from ..tier_paths import RunnerRefused
from ._request import RunRequest
from ._usage import UsageLimits

USAGE_LIMIT_SOURCE = None
USAGE_LIMIT_RULES: tuple[bytes, ...] = ()
LIMITS = UsageLimits(USAGE_LIMIT_SOURCE, USAGE_LIMIT_RULES)


def argv(req: RunRequest) -> list[str]:
    if req.sandbox not in ('read-only', 'workspace-write'):
        raise RunnerRefused('invalid-sandbox')
    if (not re.fullmatch('[a-z0-9][a-z0-9_.-]{0,63}', req.model)
            or req.effort not in ('low', 'medium', 'high', 'xhigh', 'max')
            or req.service_tier is not None and (
                not re.fullmatch('[a-z][a-z0-9-]*', req.service_tier) or secret_shaped(req.service_tier))):
        raise RunnerRefused('invalid-codex-option')
    args = ['codex', '-a', 'never', 'exec', '--strict-config', '-C', str(req.workdir),
            '-s', req.sandbox, '-m', req.model, '-c', f'model_reasoning_effort="{req.effort}"']
    if req.service_tier is not None:
        args.extend(('-c', f'service_tier="{req.service_tier}"'))
    return [*args, '-c', 'approval_policy="never"', '-c', 'tools.web_search=false',
            '-c', 'web_search="disabled"', '-c', 'mcp_servers={}', '-o', str(req.output), '--color', 'never', '-']
