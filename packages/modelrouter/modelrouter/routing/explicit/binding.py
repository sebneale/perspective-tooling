"""Offline schema for a capture-backed agy binding."""

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal, TypedDict, cast

from .._ids import public_id
from ..tier_paths import RunnerRefused

PACKAGED = Path(__file__).resolve().parents[1] / 'runners' / 'agy-binding.json'

MODELS_TSV = 'agy-models-tsv/1'
USAGE_TSV = 'agy-usage-tsv/1'
HELPER_PARSERS = {'models': ('synthetic', MODELS_TSV), 'usage': ('synthetic', USAGE_TSV)}


type Tokens = list[str] | Literal['unsupported']
type Efforts = dict[str, dict[str, list[str]] | Literal['unsupported']] | Literal['unsupported']


class Argv(TypedDict):
    template: str
    tokens: list[str]
    effort: Efforts
    workdir: Tokens


class Binding(TypedDict):
    schema_version: Literal[1]
    agy_version: list[str]
    captures: dict[str, str]
    argv: Argv
    prompt_delivery: Literal['stdin', 'file']
    answer: Literal['event', 'output-flag']
    events: dict[str, str] | Literal['unbound']
    tools: dict[str, str]
    web: dict[str, Tokens] | Literal['unsupported']
    blocks: dict[str, Tokens] | Literal['unsupported']
    models: dict[str, Any] | Literal['unsupported']
    usage: dict[str, Any] | Literal['unsupported']
    measured: dict[str, Any]


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value) and value.isprintable()


def _tokens(value: object) -> bool:
    return isinstance(value, list) and all(_text(token) for token in value)


def _option(value: object) -> bool:
    return value == 'unsupported' or _tokens(value)


def _model_slot(tokens: list[str]) -> bool:
    if sum(token.count('{model}') for token in tokens) != 1:
        return False
    flags = [i for i, token in enumerate(tokens)
             if token == '--model' or token.startswith('--model=')]  # noqa: S105 (a program argument)
    if len(flags) != 1:
        return False
    index = flags[0]
    return tokens[index] == '--model={model}' or tokens[index:index + 2] == ['--model', '{model}']


def _efforts(value: Any) -> bool:
    if value == 'unsupported':
        return True
    if not isinstance(value, dict):
        return False
    for model, levels in value.items():
        if not _text(model):
            return False
        if levels == 'unsupported':
            continue
        if not isinstance(levels, dict) or not all(
                public_id(level) == level and level != '[redacted]' and len(level) <= 16 and _tokens(tokens) and tokens
                for level, tokens in levels.items()):
            return False
    return True


def _argv(argv: Any) -> bool:
    if not isinstance(argv, dict) or not {'template', 'tokens', 'effort', 'workdir'} <= argv.keys():
        return False
    template, tokens = argv['template'], argv['tokens']
    return (isinstance(template, str) and re.fullmatch(r'agy-plan/[1-9][0-9]*', template) is not None
            and _tokens(tokens) and _model_slot(tokens) and _option(argv['workdir']) and _efforts(argv['effort']))


def _events(value: Any) -> bool:
    fields = {'reader', 'invocation', 'tool_name', 'final_answer', 'terminal'}
    return value == 'unbound' or (isinstance(value, dict) and value.get('stream') == 'stdout'
                                  and fields <= value.keys() and all(_text(v) for v in value.values()))


def _helper(value: Any, usage: bool) -> bool:
    if value == 'unsupported':
        return True
    if not isinstance(value, dict) or not _tokens(value.get('argv')) or not value['argv'] or not _text(
            value.get('parser')):
        return False
    if not usage:
        return True
    windows = value.get('windows')
    if not isinstance(windows, dict) or not windows:
        return False
    if value['parser'] == USAGE_TSV:
        pairs = set()
        for info in windows.values():
            if not isinstance(info, dict) or not _text(info.get('group')) or not _text(info.get('label')):
                return False
            pairs.add((info['group'], info['label']))
        if len(pairs) != len(windows):
            return False
    return all(
        _text(name) and len(name.encode()) <= 32 and isinstance(info, dict)
        and _text(info.get('unit')) and len(info['unit'].encode()) <= 16
        and (info.get('display_step') == 'unsupported' or isinstance(info.get('display_step'), str)
             and re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,4})?', info['display_step']))
        and _text(info.get('rounding')) for name, info in windows.items())


def _readings(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    for window, reading in value.items():
        if not _text(window) or not isinstance(reading, dict):
            return False
        precision, raw = reading.get('precision'), reading.get('raw')
        if type(precision) is not int or precision < 0 or not _tokens(raw):
            return False
    return True


def _measured(value: Any, captures: dict[str, str]) -> bool:
    if not isinstance(value, dict) or not {'models', 'usage'} <= value.keys():
        return False
    for helper in ('models', 'usage'):
        row = value[helper]
        if (not isinstance(row, dict) or row.get('model_start') not in ('observed', 'indeterminate')
                or type(row.get('elapsed_ms')) is not int or row['elapsed_ms'] < 0
                or not _readings(row.get('readings'))
                or not _tokens(row.get('captures')) or not row['captures'] or set(row['captures']) - captures.keys()
                or not isinstance(row.get('allowance'), dict) or not all(
                    _text(name) and cost in ('none-observed', 'charged', 'indeterminate')
                    for name, cost in row['allowance'].items())):
            return False
    return True


def _capabilities(tools: Any, web: Any, blocks: Any) -> bool:
    classes = ('write', 'exec', 'browser', 'web_search', 'web_fetch', 'other')
    if not isinstance(tools, dict) or not all(_text(name) and kind in classes for name, kind in tools.items()):
        return False
    if web != 'unsupported' and not (isinstance(web, dict) and web.keys() == {'none', 'search', 'search+fetch'}
                                     and all(_option(v) for v in web.values())):
        return False
    return blocks == 'unsupported' or (isinstance(blocks, dict) and blocks.keys() <= tools.keys()
                                       and all(v == 'unsupported' or _tokens(v) and v for v in blocks.values()))


def _valid(record: Any) -> bool:
    if not isinstance(record, dict) or not Binding.__required_keys__ <= record.keys():
        return False
    if type(record['schema_version']) is not int or record['schema_version'] != 1:
        return False
    versions, captures = record['agy_version'], record['captures']
    if not _tokens(versions) or not versions:
        return False
    if not isinstance(captures, dict) or not captures or not all(
            _text(name) and isinstance(sha, str) and re.fullmatch('[0-9a-f]{64}', sha)
            for name, sha in captures.items()):
        return False
    return (_argv(record['argv']) and record['prompt_delivery'] in ('stdin', 'file')
            and record['answer'] in ('event', 'output-flag') and _events(record['events'])
            and _capabilities(record['tools'], record['web'], record['blocks'])
            and _helper(record['models'], False) and _helper(record['usage'], True)
            and _measured(record['measured'], captures))


def load_binding(path: Path = PACKAGED) -> tuple[Binding, str]:
    try:
        raw = path.read_bytes()
        record = json.loads(raw)
        if _valid(record):
            return cast(Binding, record), hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError, RecursionError):
        pass
    raise RunnerRefused('agy-unbound')
