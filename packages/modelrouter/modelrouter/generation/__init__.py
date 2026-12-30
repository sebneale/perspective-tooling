"""Public generation facade, response types, and backend protocol."""
from __future__ import annotations

from .._version import __version__
from .base import (
    LLM,
    GenerationResponse,
    RawLLMBackend,
    StreamingLLMBackend,
    ThinkingConfig,
    Usage,
    load_generation_backend,
)
from .streaming import StreamDelta

__all__ = (
    "GenerationResponse",
    "LLM",
    "RawLLMBackend",
    "StreamDelta",
    "StreamingLLMBackend",
    "ThinkingConfig",
    "Usage",
    "__version__",
    "load_generation_backend",
)

TYPE_CHECKING = False

if not TYPE_CHECKING:
    from modelrouter import _child_getattr

    __getattr__ = _child_getattr(__name__)

del TYPE_CHECKING
