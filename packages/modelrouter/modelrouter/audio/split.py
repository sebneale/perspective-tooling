"""Public splitter identities; optional audio imports wait until first iteration.

Chunk duration validation remains eager at the split_pcm16 call.
"""

from modelrouter.audio._split import MAX_CHUNK_SECONDS, split_pcm16, validate_chunk_seconds

__all__ = ("split_pcm16", "validate_chunk_seconds", "MAX_CHUNK_SECONDS")
