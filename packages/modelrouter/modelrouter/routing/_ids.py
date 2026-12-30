"""Shared checks for routing identifiers."""

import re

from modelrouter._secret import _secret


def secret_shaped(value: str) -> bool:
    return any(_secret(part) for part in re.split(r'[/.:]', value))


def public_id(value: str) -> str:
    grammar = r'(?![A-Za-z]:)[A-Za-z0-9][A-Za-z0-9._:-]*(/[A-Za-z0-9][A-Za-z0-9._:-]*)*'
    if len(value) <= 128 and re.fullmatch(grammar, value) and not secret_shaped(value):
        return value
    return '[redacted]'
