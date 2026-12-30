"""Module modelrouter."""
from __future__ import annotations

from ._version import __version__

TYPE_CHECKING = False

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

    from .audio import Segment, Transcriber, Transcription
    from .audio.split import MAX_CHUNK_SECONDS, split_pcm16, validate_chunk_seconds
    from .embeddings import Embedder, EmbeddingTask, PrefixFamily, resolve_prefix
    from .endpoint import Endpoint, embedder_for, llm_for, probe, transcriber_for, wait_for
    from .exceptions import (
        AuthenticationError,
        BackendError,
        BackendNotAvailable,
        BackendTimeout,
        ConfigurationError,
        MalformedResponse,
        ModelWrappersError,
        OutputTruncatedError,
        RequestRejected,
        SchemaValidationError,
        StructuredOutputError,
    )
    from .generation import LLM, GenerationResponse, StreamDelta, StreamingLLMBackend, ThinkingConfig, Usage
    from .generation.base import BackendCapabilities, GenerationResult
    from .generation.strict_json import parse_strict_json
    from .profiles import ModelProfile, VerificationReport, resolve_profile, verify_profile
    from .profiles.resolve import backend_params, call_params
    from .utils.health import HealthReport, probe_health
    from .utils.media import Attachment

__all__ = (
    "Attachment",
    "AuthenticationError",
    "BackendCapabilities",
    "BackendError",
    "BackendNotAvailable",
    "BackendTimeout",
    "ConfigurationError",
    "Embedder",
    "EmbeddingTask",
    "GenerationResponse",
    "GenerationResult",
    "HealthReport",
    "LLM",
    "MalformedResponse",
    "ModelWrappersError",
    "OutputTruncatedError",
    "PrefixFamily",
    "RequestRejected",
    "SchemaValidationError",
    "Segment",
    "StreamDelta",
    "StreamingLLMBackend",
    "StructuredOutputError",
    "ThinkingConfig",
    "Transcriber",
    "Transcription",
    "Usage",
    "__version__",
    "parse_strict_json",
    "probe_health",
    "resolve_prefix",
    "Endpoint",
    "llm_for",
    "embedder_for",
    "transcriber_for",
    "probe",
    "wait_for",
    "ModelProfile",
    "resolve_profile",
    "backend_params",
    "call_params",
    "verify_profile",
    "VerificationReport",
    "split_pcm16",
    "validate_chunk_seconds",
    "MAX_CHUNK_SECONDS",
)

_EXPORTS = {
    'audio': 'Segment Transcriber Transcription',
    'audio.split': 'MAX_CHUNK_SECONDS split_pcm16 validate_chunk_seconds',
    'embeddings': 'Embedder EmbeddingTask PrefixFamily resolve_prefix',
    'endpoint': 'Endpoint embedder_for llm_for probe transcriber_for wait_for',
    'exceptions': ('AuthenticationError BackendError BackendNotAvailable BackendTimeout ConfigurationError '
                   'MalformedResponse ModelWrappersError OutputTruncatedError RequestRejected SchemaValidationError '
                   'StructuredOutputError'),
    'generation': 'LLM GenerationResponse StreamDelta StreamingLLMBackend ThinkingConfig Usage',
    'generation.base': 'BackendCapabilities GenerationResult',
    'generation.strict_json': 'parse_strict_json',
    'profiles': 'ModelProfile VerificationReport resolve_profile verify_profile',
    'profiles.resolve': 'backend_params call_params',
    'utils.health': 'HealthReport probe_health',
    'utils.media': 'Attachment',
}

_SUBMODULES = ('audio', 'embeddings', 'endpoint', 'exceptions', 'generation', 'profiles', 'utils')


def _child_getattr(package: str) -> Callable[[str], ModuleType]:
    def load(name: str) -> ModuleType:
        if name.isidentifier() and not (name.startswith('__') and name.endswith('__')):
            from importlib import import_module

            child = f'{package}.{name}'
            try:
                return import_module(child)
            except ModuleNotFoundError as exc:
                if exc.name != child:
                    raise
        raise AttributeError(f'module {package!r} has no attribute {name!r}')

    return load


if not TYPE_CHECKING:
    def __getattr__(name: str) -> object:
        for module, names in _EXPORTS.items():
            if name in names.split():
                from importlib import import_module

                value = getattr(import_module('.' + module, __name__), name)
                globals()[name] = value
                return value
        return _child_getattr(__name__)(name)


def __dir__() -> list[str]:
    return sorted(set(globals()).union(__all__, _SUBMODULES))


del TYPE_CHECKING
