"""Module modelrouter.generation.streaming."""
from __future__ import annotations

from collections.abc import Iterable as _Iterable
from dataclasses import dataclass as _dataclass
from typing import Any as _Any
from typing import Literal as _Literal

from modelrouter.exceptions import BackendError as _BackendError
from modelrouter.exceptions import ConfigurationError as _ConfigurationError
from modelrouter.generation.base import _REASONING_KINDS, GenerationResult, ReasoningKind, Usage, _finish_results

__all__ = ("StreamDelta", "collect", "finish_stream")


@_dataclass(frozen=True, slots=True)
class StreamDelta:
    kind: _Literal["text", "reasoning", "usage", "finish"]
    sequence: int
    text: str = ""
    reasoning_kind: ReasoningKind | None = None
    usage: Usage | None = None
    result: GenerationResult | None = None

    def __post_init__(self) -> None:
        if self.kind not in ("text", "reasoning", "usage", "finish"):
            raise _ConfigurationError("Invalid stream delta kind")
        if isinstance(self.sequence, bool) or not isinstance(self.sequence, int) or self.sequence < 0:
            raise _ConfigurationError("Stream delta sequence must be a non-negative int")
        if not isinstance(self.text, str):
            raise _ConfigurationError("Stream delta text must be a str")
        if self.kind == "text":
            valid = bool(self.text) and self.reasoning_kind is None and self.usage is None and self.result is None
        elif self.kind == "reasoning":
            valid = (
                bool(self.text) and isinstance(self.reasoning_kind, str) and self.reasoning_kind in _REASONING_KINDS
                and self.usage is None and self.result is None
            )
        elif self.kind == "usage":
            valid = (
                isinstance(self.usage, Usage) and self.text == ""
                and self.reasoning_kind is None and self.result is None
            )
        else:
            valid = (
                isinstance(self.result, GenerationResult) and self.text == ""
                and self.reasoning_kind is None and self.usage is None
            )
        if not valid:
            raise _ConfigurationError(f"Invalid {self.kind} stream delta payload")


def finish_stream(result: GenerationResult, options: dict[str, _Any]) -> GenerationResult:
    """Apply the shared terminal finishing rules for one prompt."""
    if not isinstance(result, GenerationResult):
        raise _ConfigurationError("Stream result must be a GenerationResult")
    return _finish_results([result], options)[0]


def collect(stream: _Iterable[StreamDelta]) -> GenerationResult:
    """Validate and consume a synchronous stream, closing its iterator on exit."""
    iterator = iter(stream)
    result = None
    usage = None
    position = 0
    try:
        # Use next directly so even an iterator with an observable __iter__ is
        # asked for its iterator only once.
        while True:
            try:
                delta = next(iterator)
            except StopIteration:
                break
            if not isinstance(delta, StreamDelta):
                raise _BackendError("Stream item must be a StreamDelta")
            if delta.sequence != position:
                raise _BackendError("Stream delta sequence must match its zero-based position")
            position += 1
            if result is not None:
                raise _BackendError("Stream delta follows finish")
            if usage is not None and delta.kind != "finish":
                raise _BackendError("Stream usage must be immediately followed by finish")
            if delta.kind == "usage":
                usage = delta.usage
            elif delta.kind == "finish":
                result = delta.result
                assert result is not None  # Guaranteed by StreamDelta validation.
                if usage != result.usage:
                    raise _BackendError("Stream usage must equal finish result usage")
        if result is None:
            raise _BackendError("Stream ended without finish")
        return result
    finally:
        close = getattr(iterator, "close", None)
        if close is not None:
            close()
