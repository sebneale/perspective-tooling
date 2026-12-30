"""Exception categories and diagnostic fields for wrapper operations."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from modelrouter.generation.base import GenerationResult, ReasoningKind, Usage

__all__ = (
    "AuthenticationError",
    "BackendError",
    "BackendNotAvailable",
    "BackendTimeout",
    "ConfigurationError",
    "MalformedResponse",
    "ModelWrappersError",
    "OutputTruncatedError",
    "RequestRejected",
    "SchemaValidationError",
    "StructuredOutputError",
)


class ModelWrappersError(Exception):
    """Base exception for wrapper failures."""


class ConfigurationError(ModelWrappersError):
    """The supplied configuration cannot be used."""


class BackendNotAvailable(ModelWrappersError):
    """The requested backend is unavailable."""

    def __init__(
        self, message: str, *, status_code: int | None = None, server_message: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.server_message = server_message


class BackendError(ModelWrappersError):
    """A backend failed to complete an operation."""

    def __init__(
        self, message: str, *, status_code: int | None = None, server_message: str | None = None,
        retry_after_s: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.server_message = server_message
        self.retry_after_s = retry_after_s


class BackendTimeout(BackendError):
    """A backend operation ran out of time."""


class _NonRetriableBackendError(BackendError):
    """A backend failure should be raised without retrying."""


class OutputTruncatedError(_NonRetriableBackendError):
    """Generation ended with incomplete output."""

    def __init__(
        self, message: str, *, partial_text: str = "", max_new_tokens: int | None = None,
        backend: str = "", finish_reason: str = "length",
        partial_reasoning: str | None = None, reasoning_kind: ReasoningKind | None = None,
        usage: Usage | None = None, retry_after_s: float | None = None,
    ) -> None:
        super().__init__(message, retry_after_s=retry_after_s)
        self.partial_text = partial_text
        self.max_new_tokens = max_new_tokens
        self.backend = backend
        self.finish_reason = finish_reason
        self.partial_reasoning = partial_reasoning
        self.reasoning_kind = reasoning_kind
        self.usage = usage

    @property
    def result(self) -> GenerationResult:
        from modelrouter.generation.base import GenerationResult

        return GenerationResult(
            text=self.partial_text, finish_reason="length", reasoning=self.partial_reasoning,
            reasoning_kind=self.reasoning_kind, usage=self.usage,
        )


class SchemaValidationError(BackendError):
    """Generated output does not satisfy its schema."""

    def __init__(self, message: str, *, errors: tuple[str, ...] = (), retry_after_s: float | None = None) -> None:
        super().__init__(message, retry_after_s=retry_after_s)
        self.errors = errors


class AuthenticationError(ConfigurationError):
    """Authentication failed for the configured backend."""

    def __init__(
        self, message: str, *, status_code: int | None = None, server_message: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.server_message = server_message


class RequestRejected(_NonRetriableBackendError):
    """The backend rejected the request."""


class MalformedResponse(_NonRetriableBackendError):
    """The backend returned an unusable response."""

    def __init__(
        self, message: str, *, status_code: int | None = None, server_message: str | None = None,
        retry_after_s: float | None = None,
        raw_text: str | None = None,
    ) -> None:
        super().__init__(message, status_code=status_code, server_message=server_message,
                         retry_after_s=retry_after_s)
        self.raw_text = raw_text


class StructuredOutputError(ModelWrappersError):
    """Output could not be interpreted in the requested structure."""

    def __init__(self, message: str, *, raw_text: str = "") -> None:
        super().__init__(message)
        self.raw_text = raw_text
