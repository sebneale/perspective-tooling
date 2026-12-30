"""Decode a complete generated JSON value without extracting snippets."""

from modelrouter.exceptions import StructuredOutputError
from modelrouter.utils._transport import loads_strict_json

__all__ = ("parse_strict_json",)


def parse_strict_json(text: str) -> object:
    """Parse one whole JSON value, retaining the original text on failure."""
    try:
        if not isinstance(text, str):
            raise TypeError("JSON text must be a string")
        return loads_strict_json(text.strip())
    except (ValueError, TypeError, RecursionError) as exc:
        raise StructuredOutputError(
            "Invalid structured JSON output", raw_text=text if isinstance(text, str) else "",
        ) from exc
