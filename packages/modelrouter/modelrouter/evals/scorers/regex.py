"""Unflagged regex search; inline flags belong to the authored pattern."""
import re

from modelrouter.evals.model import Expected, Score
from modelrouter.evals.scorers.text import result


def regex(expected: Expected, output: object) -> Score:
    if not isinstance(output, str):
        return result(False, reason='output_type')
    assert expected.regex is not None
    return result(re.search(expected.regex, output) is not None)
