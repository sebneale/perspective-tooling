"""Fixture-only reader for the Tier routing profile row."""
import os
from pathlib import Path
import re


KEYS = ('python', 'class', 'state', 'policy', 'timeout')


def permitted_policy(value, roots, permitted_sources):
    # The fixture supplies the paths granted by its synthetic read policy.
    if value not in permitted_sources or any(p in ('', '.', '..') for p in value[1:].split('/')):
        return False
    path = Path(value)
    for root in roots:
        if root in path.parents:
            for component in path.relative_to(root).parts:
                root = root / component
                if root.is_symlink():
                    return False
            return path.is_file()
    return False


def bindings(row, hub, scratch, protected_roots, permitted_sources):
    empty = {'CYCLE_ROUTER': '', **{'CYCLE_ROUTER_' + k.upper(): '' for k in KEYS}}
    words = row.split() if row is not None else []
    if row is None or words == ['off']:
        return empty, None
    if words[:1] == ['off']:
        return empty, words[1]
    if words[:1] != ['shadow']:
        return empty, words[0] if words else ''
    values = {}
    for token in words[1:]:
        key, sep, value = token.partition('=')
        if not sep or key not in KEYS or key in values or not value:
            return empty, token
        if key in ('python', 'state', 'policy') and ('~' in value or not os.path.isabs(value)):
            return empty, token
        if key == 'python' and not (os.path.isfile(value) and os.access(value, os.X_OK)):
            return empty, token
        if key == 'class' and not re.fullmatch('[a-z][a-z0-9-]{0,31}', value):
            return empty, token
        if key == 'timeout' and not re.fullmatch('0*(?:[1-9]|[1-5][0-9]|60)', value):
            return empty, token
        if key == 'policy' and not permitted_policy(value, (hub, scratch), permitted_sources):
            return empty, token
        values[key] = value
    for key in ('python', 'class'):
        if key not in values:
            return empty, key + '='
    values.setdefault('timeout', '10')
    values.setdefault('policy', '')
    values.setdefault('state', str(scratch / 'router-state'))
    store = Path(values['state']).resolve()
    if any(store.is_relative_to(root) or root.is_relative_to(store) for root in protected_roots):
        return empty, 'state=' + values['state']
    return {'CYCLE_ROUTER': 'shadow', **{'CYCLE_ROUTER_' + k.upper(): v
                                        for k, v in values.items()}}, None
