"""Pure capability evaluation and argument tables for explicit CLI runs."""

import re
from collections.abc import Collection
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from .._ids import secret_shaped
from ..runners import _claude, _codex, build_adapter
from ..runners._request import RunRequest
from ..tier_paths import RunnerRefused
from .binding import HELPER_PARSERS, Binding


@dataclass(frozen=True, kw_only=True)
class ExplicitRequest(RunRequest):
    web: Literal['none', 'search', 'search+fetch'] = 'none'
    blocked_tools: tuple[str, ...] = ()
    allowance_min: dict[str, Decimal] = field(default_factory=dict)
    workdir_policy: Literal['throwaway', 'caller'] = 'throwaway'


@dataclass(frozen=True, kw_only=True)
class SwitchPlan:
    """Argument groups in template order, with <dir> bound by the argv builder."""

    argv_template: str
    blocked_tools: tuple[str, ...]
    tool_tokens: tuple[str, ...]
    workdir_tokens: tuple[str, ...] = ()
    sandbox_tokens: tuple[str, ...] = ()
    tier_tokens: tuple[str, ...] = ()
    binding_sha256: str | None = None
    enabled_tools: tuple[str, ...] = ()


type Refusal = Literal['switch-unsupported', 'switch-conflict', 'unknown-tool', 'agy-unbound',
                       'agy-events-unbound', 'allowance-unbound']

_CODEX = 'codex-run/2'
_CLAUDE = 'claude-run-events/1'
_EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
_READ = ('Read', 'Glob', 'Grep')
_WRITE = ('Edit', 'Write')
_WEB = {'none': (), 'search': ('WebSearch',), 'search+fetch': ('WebSearch', 'WebFetch')}
_KNOWN = frozenset((*_READ, *_WRITE, 'WebSearch', 'WebFetch', 'Bash'))


def _agy_plan(binding: Binding, model: str, effort: str | None, sandbox: str, web: str,
              blocks: tuple[str, ...], service_tier: str | None, wake: str | None,
              allowance_min: Collection[object] | None) -> SwitchPlan | Refusal:
    if binding['events'] == 'unbound':
        return 'agy-events-unbound'
    usage = binding['usage']
    if allowance_min and (usage == 'unsupported' or usage['parser'] not in HELPER_PARSERS['usage'] or any(
            usage['windows'].get(k, {}).get('display_step', 'unsupported') == 'unsupported' for k in allowance_min)):
        return 'allowance-unbound'
    argv = binding['argv']
    workdir = argv['workdir']
    modes = binding['web']
    web_tokens = modes.get(web, 'unsupported') if isinstance(modes, dict) else 'unsupported'
    if (sandbox != 'read-only' or service_tier is not None or wake is not None
            or workdir == 'unsupported' or web_tokens == 'unsupported'):
        return 'switch-unsupported'

    effort_tokens: list[str] = []
    if effort is not None:
        efforts = argv['effort']
        levels = efforts.get(model) if isinstance(efforts, dict) else None
        if not isinstance(levels, dict) or effort not in levels:
            return 'switch-unsupported'
        effort_tokens = levels[effort]

    tools = binding['tools']
    blocked = set(blocks)
    if blocked - tools.keys():
        return 'unknown-tool'
    prohibited = {'browser'}
    if web in ('none', 'search'):
        prohibited.add('web_fetch')
    if web == 'none':
        prohibited.add('web_search')
    enabled_web = {'web_search', 'web_fetch'} - prohibited
    if any(tools[name] in enabled_web for name in blocked):
        return 'switch-conflict'
    blocked.update(name for name, kind in tools.items() if kind in prohibited)
    ordered = tuple(sorted(blocked))
    tokens = [token.replace('{model}', model) for token in argv['tokens']]
    tokens.extend((*effort_tokens, *web_tokens))
    mechanisms = binding['blocks']
    for name in ordered:
        mechanism = mechanisms.get(name) if isinstance(mechanisms, dict) else None
        if not isinstance(mechanism, list):
            return 'switch-unsupported'
        tokens.extend(mechanism)
    return SwitchPlan(argv_template=argv['template'], blocked_tools=ordered, workdir_tokens=tuple(workdir),
                      tool_tokens=tuple(tokens))


def evaluate_switches(tool: str, sandbox: str, web: str, workdir_policy: str, blocked_tools: tuple[str, ...],
                      service_tier: str | None, wake: str | None, allowance_min: Collection[object] | None,
                      binding: Binding | None = None, *, model: str = '', effort: str | None = None,
                      ) -> SwitchPlan | Refusal:
    if sandbox not in ('read-only', 'workspace-write') or workdir_policy not in ('throwaway', 'caller'):
        return 'switch-unsupported'
    if tool in ('codex', 'claude') and (wake is not None or allowance_min):
        return 'switch-unsupported'

    if tool == 'agy':
        if binding is None:
            return 'agy-unbound'
        return _agy_plan(binding, model, effort, sandbox, web, blocked_tools, service_tier, wake, allowance_min)

    if tool == 'http':
        if (sandbox != 'read-only' or web != 'none' or workdir_policy != 'throwaway' or blocked_tools
                or service_tier is not None or allowance_min or wake not in (None, 'on')):
            return 'switch-unsupported'
        return SwitchPlan(argv_template='http-chat/1', blocked_tools=(), tool_tokens=())

    plan = _cli_switch_table(tool, sandbox, web, workdir_policy, blocked_tools, service_tier)
    if isinstance(plan, str):
        return plan
    # R-DS5-6: Codex ships its caller baseline and P1/P2. Claude ships P3,
    # tier-equal baselines, the read-only throwaway P4/P5 rows and tool narrowings.
    if tool == 'codex':
        ships = ((workdir_policy == 'caller' and web == 'none')
                 or (workdir_policy == 'throwaway' and sandbox == 'read-only' and service_tier is None
                     and web in ('none', 'search')))
    else:
        ships = web == 'none' or (workdir_policy == 'throwaway' and sandbox == 'read-only'
                                  and web in ('search', 'search+fetch'))
    if not ships:
        return 'switch-unsupported'
    return plan


def _cli_switch_table(tool: str, sandbox: str, web: str, workdir_policy: str, blocked_tools: tuple[str, ...],
                      service_tier: str | None) -> SwitchPlan | Refusal:
    if tool == 'codex':
        if blocked_tools or web not in ('none', 'search'):
            return 'switch-unsupported'
        if service_tier is not None and (not re.fullmatch('[a-z][a-z0-9-]*', service_tier)
                                         or secret_shaped(service_tier)):
            return 'switch-unsupported'
        skip = ('--skip-git-repo-check',) if workdir_policy == 'throwaway' else ()
        search = (('-c', 'tools.web_search=true') if web == 'search' else
                  ('-c', 'tools.web_search=false', '-c', 'web_search="disabled"'))
        return SwitchPlan(argv_template=_CODEX, blocked_tools=(), workdir_tokens=(*skip, '-C', '<dir>'),
                          sandbox_tokens=('-s', sandbox), tool_tokens=search,
                          tier_tokens=('-c', f'service_tier="{service_tier}"') if service_tier is not None else ())

    if tool == 'claude':
        if service_tier is not None or web not in _WEB:
            return 'switch-unsupported'
        blocked = set(blocked_tools)
        if blocked - _KNOWN:
            return 'unknown-tool'
        required = _WEB[web]
        if blocked.intersection(required):
            return 'switch-conflict'
        writable = sandbox == 'workspace-write'
        base = _READ + _WRITE if writable else _READ
        enabled = tuple(name for name in (*base, *required) if name not in blocked)
        tokens = ['--tools', ','.join(enabled)]
        if required:
            tokens.extend(('--allowedTools', ','.join(required)))
        if writable:
            tokens.extend(('--permission-mode', 'acceptEdits'))
        return SwitchPlan(argv_template=_CLAUDE, blocked_tools=tuple(sorted(blocked)), tool_tokens=tuple(tokens),
                          enabled_tools=enabled)

    return 'switch-unsupported'


def _plan(tool: str, req: RunRequest) -> SwitchPlan:
    if not isinstance(req, ExplicitRequest):
        raise RunnerRefused('switch-unsupported')
    result = evaluate_switches(tool, req.sandbox, req.web, req.workdir_policy, req.blocked_tools,
                               req.service_tier, None, ())
    if isinstance(result, str):
        raise RunnerRefused(result)
    return result


def codex_argv(req: RunRequest) -> list[str]:
    if (not re.fullmatch('[a-z0-9][a-z0-9_.-]{0,63}', req.model) or secret_shaped(req.model)
            or req.effort not in _EFFORTS):
        raise RunnerRefused('invalid-codex-option')
    plan = _plan('codex', req)
    workdir = [str(req.workdir) if token == '<dir>' else token  # noqa: S105 (a program argument)
               for token in plan.workdir_tokens]
    return ['codex', '-a', 'never', 'exec', '--strict-config', *workdir, *plan.sandbox_tokens, '-m', req.model,
            '-c', f'model_reasoning_effort="{req.effort}"', *plan.tier_tokens, '-c', 'approval_policy="never"',
            *plan.tool_tokens, '-c', 'mcp_servers={}', '-o', str(req.output), '--color', 'never', '-']


def claude_argv(req: RunRequest) -> list[str]:
    if not req.model.startswith('claude-'):
        raise RunnerRefused('model-alias')
    if (not re.fullmatch('claude-[a-z0-9][a-z0-9_.-]{0,56}', req.model) or secret_shaped(req.model)
            or req.effort not in _EFFORTS):
        raise RunnerRefused('invalid-runner-path')
    plan = _plan('claude', req)
    return ['claude', '-p', '--restricted', '--strict-mcp-config', '--disable-slash-commands', '--model', req.model,
            '--effort', req.effort, *plan.tool_tokens, '--permission-prompts', 'none',
            '--output-format', 'stream-json', '--verbose', '--no-session-persistence']


CODEX = build_adapter('codex', _CODEX, codex_argv, _codex.USAGE_LIMIT_SOURCE, _codex.USAGE_LIMIT_RULES)
CLAUDE = build_adapter('claude', _CLAUDE, claude_argv, _claude.USAGE_LIMIT_SOURCE, _claude.USAGE_LIMIT_RULES)
