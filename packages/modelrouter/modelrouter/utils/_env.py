"""Read modelrouter environment settings."""
import os
from typing import overload


@overload
def getenv(suffix: str, default: str) -> str: ...


@overload
def getenv(suffix: str, default: None = None) -> str | None: ...


def getenv(suffix: str, default: str | None = None) -> str | None:
    return os.environ.get(f"MODELROUTER_{suffix}", default)
