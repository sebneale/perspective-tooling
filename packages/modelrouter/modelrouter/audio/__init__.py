"""Optional speech transcription and long-audio splitting."""

from modelrouter.audio._split import split_available
from modelrouter.audio.transcribe import Segment, Transcriber, Transcription

__all__ = ("Transcriber", "Transcription", "Segment", "split_available")

TYPE_CHECKING = False

if not TYPE_CHECKING:
    from modelrouter import _child_getattr

    __getattr__ = _child_getattr(__name__)

del TYPE_CHECKING
