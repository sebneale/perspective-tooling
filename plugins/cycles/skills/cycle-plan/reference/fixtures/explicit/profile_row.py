"""Fixture-only reader for the Explicit run profile row."""
import os
import re


def bindings(row):
    keys = ('python', 'launch', 'class')
    empty = {'CYCLE_RUN_' + key.upper(): '' for key in keys}
    tokens = row.split() if row is not None else []
    if row is None or tokens[:1] == ['off']:
        return empty, 'Explicit run'
    values = {}
    for token in tokens:
        key, sep, value = token.partition('=')
        if not sep or key not in keys or key in values or not value:
            return empty, token
        if key == 'python' and not (os.path.isabs(value) and '~' not in value
                                    and os.path.isfile(value) and os.access(value, os.X_OK)):
            return empty, token
        if key == 'class' and (not re.fullmatch('[a-z][a-z0-9_.-]{0,63}', value)
                               or value in ('public', 'synthetic')):
            return empty, token
        if key == 'launch' and value != 'run':
            return empty, token
        values[key] = value
    for key in ('python', 'class'):
        if key not in values:
            return empty, key + '='
    values.setdefault('launch', 'run')
    return {'CYCLE_RUN_' + key.upper(): values[key] for key in keys}, None
