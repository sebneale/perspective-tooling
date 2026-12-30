"""Module modelrouter.utils._argvfile."""
from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager

__all__ = ("argv_free_files",)
@contextmanager
def argv_free_files(payloads: Sequence[tuple[str, str]]) -> Iterator[list[str]]:
    """Yield private UTF-8 files and remove them when the context exits."""
    paths = []
    try:
        for suffix, text in payloads:
            fd, path = tempfile.mkstemp(suffix=suffix)
            paths.append(path)
            with os.fdopen(fd, "wb") as stream:
                stream.write(text.encode("utf-8"))
        yield paths
    finally:
        for path in paths:
            try:
                os.unlink(path)
            except OSError:
                pass
