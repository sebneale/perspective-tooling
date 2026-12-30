"""Deterministic input estimates before inference."""

import json
from collections.abc import Iterable

ESTIMATOR = 'utf8-bytes-div-3/1'


def _size(text: str) -> int:
    return len(text.encode('utf-8', errors='surrogatepass'))


def estimate_text(system: str | None, user: str, schema: object | None = None) -> int:
    tool = '' if schema is None else json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return (_size(system or '') + _size(user) + _size(tool) + 2) // 3


def estimate_embeddings(inputs: Iterable[str]) -> int:
    """Count each input after the caller has applied any model prefix."""
    return sum((_size(text) + 2) // 3 for text in inputs)
