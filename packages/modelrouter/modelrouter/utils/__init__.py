"""Module modelrouter.utils."""
from __future__ import annotations

from .stopping import StopSeq as StopSeq
from .stopping import truncate_on_stops as truncate_on_stops

TYPE_CHECKING = False

if not TYPE_CHECKING:
    from modelrouter import _child_getattr

    __getattr__ = _child_getattr(__name__)

del TYPE_CHECKING
