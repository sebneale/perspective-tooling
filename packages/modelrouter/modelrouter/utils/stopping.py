"""Module modelrouter.utils.stopping."""
from __future__ import annotations

StopSeq = tuple[str, ...]
__all__ = ("truncate_on_stops",)
def truncate_on_stops(text: str, stops: StopSeq) -> str:
    """Return the text preceding the earliest nonempty stop."""
    end = len(text)
    for stop in stops:
        if stop and (index := text.find(stop)) >= 0:
            end = min(end, index)
    return text[:end]
