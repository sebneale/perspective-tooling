"""Lazy JSON Schema scoring with bounded, schema-only diagnostics."""
from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from itertools import islice
from typing import TYPE_CHECKING, cast

from modelrouter.evals.model import JSON, EvalConfigError, Expected, Score, json_safe
from modelrouter.evals.scorers.text import result

if TYPE_CHECKING:
    from jsonschema.protocols import Validator


def _reject_constant(value: str) -> None:
    raise ValueError('non-finite JSON constant')


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('non-finite JSON number')
    return number


def _finite_output(value: object) -> bool:
    stack = [value]
    seen: set[int] = set()
    while stack:
        item = stack.pop()
        if isinstance(item, float) and not math.isfinite(item):
            return False
        if isinstance(item, Mapping):
            if id(item) not in seen:
                seen.add(id(item))
                stack.extend(item.values())
        elif isinstance(item, Sequence) and not isinstance(item, (str, bytes, bytearray)):
            if id(item) not in seen:
                seen.add(id(item))
                stack.extend(item)
    return True


def check_schema_config(expected: Expected) -> Validator:
    """Validate authored configuration and construct an offline validator."""
    try:
        import jsonschema
        from referencing import Registry
    except ImportError:
        raise EvalConfigError('JSON Schema scoring requires modelrouter[schema] (the schema extra)') from None
    assert expected.json_schema is not None
    try:
        schema = cast(dict[str, object], json_safe(expected.json_schema))
        validator = jsonschema.validators.validator_for(schema)
        validator.check_schema(schema)
    except (jsonschema.exceptions.SchemaError, RecursionError):
        raise EvalConfigError('invalid JSON schema') from None
    # An empty registry refuses external retrieval while allowing local refs.
    registry: Registry[bool | Mapping[str, object]] = Registry()
    return validator(schema, registry=registry)


def json_schema(expected: Expected, output: object) -> Score:
    validator = check_schema_config(expected)
    from referencing.exceptions import Unresolvable

    if isinstance(output, str):
        try:
            instance = json.loads(output, parse_constant=_reject_constant, parse_float=_finite_float)
        except (ValueError, RecursionError):
            return result(False, reason='invalid_json')
    elif isinstance(output, (Mapping, Sequence)) and not isinstance(output, (bytes, bytearray)):
        try:
            instance = json_safe(output)
        except RecursionError:
            return result(False, reason='too_deep')
        if not _finite_output(instance):
            return result(False, reason='invalid_json')
    else:
        return result(False, reason='output_type')
    details: dict[str, JSON] = {}
    try:
        errors = validator.iter_errors(instance)
        for i, error in enumerate(islice(errors, 5)):
            details[str(i)] = {'schema_path': '/'.join(str(p) for p in error.schema_path),
                               'validator': error.validator if isinstance(error.validator, str) else 'false'}
    except RecursionError:
        return result(False, reason='too_deep')
    except OverflowError:
        return result(False, reason='too_large')
    except Unresolvable:
        raise EvalConfigError('unresolvable schema reference in offline scoring') from None
    return Score(0.0 if details else 1.0, 'fail' if details else 'pass', details)
