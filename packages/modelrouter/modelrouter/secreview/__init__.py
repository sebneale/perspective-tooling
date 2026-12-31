"""Shared contracts for security review."""

TYPE_CHECKING = False

if not TYPE_CHECKING:
    from modelrouter import _child_getattr

    __getattr__ = _child_getattr(__name__)

del TYPE_CHECKING
