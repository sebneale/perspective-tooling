"""Case-sensitive text checks and the fixed Unicode normalisation rule."""
import unicodedata

from modelrouter.evals.model import Expected, Score


def result(passed: bool, *, reason: str = '') -> Score:
    return Score(float(passed), 'pass' if passed else 'fail', reason=reason)


def normalise(text: str) -> str:
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


def exact(expected: Expected, output: object) -> Score:
    if not isinstance(output, str):
        return result(False, reason='output_type')
    assert expected.text is not None
    return result(output == expected.text)


def normalised(expected: Expected, output: object) -> Score:
    if not isinstance(output, str):
        return result(False, reason='output_type')
    assert expected.text is not None
    return result(normalise(output) == normalise(expected.text))


def contains(expected: Expected, output: object) -> Score:
    if not isinstance(output, str):
        return result(False, reason='output_type')
    assert expected.text is not None
    return result(expected.text in output)


def not_contains(expected: Expected, output: object) -> Score:
    if not isinstance(output, str):
        return result(False, reason='output_type')
    assert expected.text is not None
    return result(expected.text not in output)
