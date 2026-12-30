"""Word-level Levenshtein scoring with Unicode punctuation removal."""
import unicodedata

from modelrouter.evals.model import Expected, Score
from modelrouter.evals.scorers.text import result


def _words(text: str) -> list[str]:
    return ''.join(c for c in unicodedata.normalize('NFKC', text).casefold()
                   if not unicodedata.category(c).startswith('P')).split()


def wer(expected: Expected, output: object) -> Score:
    if not isinstance(output, str):
        return result(False, reason='output_type')
    assert expected.text is not None
    reference, hypothesis = _words(expected.text), _words(output)
    row = list(range(len(hypothesis) + 1))
    for i, word in enumerate(reference, 1):
        next_row = [i]
        for j, other in enumerate(hypothesis, 1):
            next_row.append(min(next_row[-1] + 1, row[j] + 1, row[j - 1] + (word != other)))
        row = next_row
    edits = row[-1]
    rate = edits / len(reference) if reference else float(bool(hypothesis))
    value = max(0.0, 1.0 - rate)
    return Score(value, 'pass' if value == 1.0 else 'fail', {
        'wer': rate, 'edits': edits, 'reference_words': len(reference), 'hypothesis_words': len(hypothesis)})
