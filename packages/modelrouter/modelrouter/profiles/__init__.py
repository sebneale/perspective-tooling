"""Explicit profiles; importing this surface does not select or load a backend."""

from ._registry import ProfileRegistry, load_declarations, load_profiles, resolve_profile
from ._schema import (
    AudioBehaviour,
    Behaviour,
    Capabilities,
    Eligibility,
    EmbeddingBehaviour,
    GenerationBehaviour,
    ModelProfile,
    Provenance,
    VerificationRecord,
    validate_remote_authorised,
)
from ._verify import VerificationReport, verify_profile
from .resolve import backend_params, call_params

__all__ = (
    "AudioBehaviour", "Behaviour", "Capabilities", "Eligibility", "EmbeddingBehaviour", "GenerationBehaviour",
    "ModelProfile", "ProfileRegistry", "Provenance", "VerificationRecord", "backend_params", "call_params",
    "load_declarations", "load_profiles", "resolve_profile", "validate_remote_authorised",
    "verify_profile", "VerificationReport",
)

TYPE_CHECKING = False

if not TYPE_CHECKING:
    from modelrouter import _child_getattr

    __getattr__ = _child_getattr(__name__)

del TYPE_CHECKING
