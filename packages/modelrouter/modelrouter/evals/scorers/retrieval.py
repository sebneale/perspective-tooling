"""Set recall over the first k retrieved identifiers."""
from modelrouter.evals.model import Expected, Score
from modelrouter.evals.scorers.text import result


def recall_at_k(expected: Expected, output: object) -> Score:
    if not isinstance(output, (list, tuple)) or any(not isinstance(v, str) for v in output):
        return result(False, reason='output_type')
    assert expected.items is not None and expected.k is not None
    relevant = set(expected.items)
    hits = len(relevant.intersection(output[:expected.k]))
    # No relevant items leaves no retrieval obligation.
    value = hits / len(relevant) if relevant else 1.0
    return Score(value, 'pass' if value == 1.0 else 'fail', {
        'hits': hits, 'relevant': len(relevant), 'k': expected.k})
