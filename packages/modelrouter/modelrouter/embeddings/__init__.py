"""Module modelrouter.embeddings."""

from __future__ import annotations

from .._version import __version__
from .base import ChunkedEmbeddingBackend, Embedder, load_embedding_backend
from .prefixes import EmbeddingTask, PrefixFamily, resolve_prefix

__all__ = (
    "Embedder", "load_embedding_backend", "__version__", "EmbeddingTask", "PrefixFamily",
    "resolve_prefix", "ChunkedEmbeddingBackend",
)

TYPE_CHECKING = False

if not TYPE_CHECKING:
    from modelrouter import _child_getattr

    __getattr__ = _child_getattr(__name__)

del TYPE_CHECKING
