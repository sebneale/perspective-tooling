"""Pure approval decisions for inference and wake."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from modelrouter.endpoint import _LOCALAI

from .approvals import Approvals
from .data_classes import OrdinaryClasses, valid_class
from .origins import is_local, is_loopback, parse_origin


class ClassError(ValueError):
    pass


def canonical_classes(values: Sequence[str]) -> tuple[str, ...]:
    if isinstance(values, str):
        values = (values,)
    if not values:
        raise ClassError('data class missing')
    if not isinstance(values, Sequence) or not all(valid_class(value) for value in values):
        raise ClassError('data class invalid')
    return tuple(sorted(set(values)))


@dataclass(frozen=True, slots=True)
class Decision:
    allowed: bool
    basis: Literal['loopback-ordinary', 'file'] | None
    reason: str | None
    classes: tuple[str, ...]
    protected: tuple[str, ...]
    origin: str | None
    loopback: bool
    local: bool


def decide(
    *, destination: str, base_url: str, classes: Sequence[str], approvals: Approvals, ordinary: OrdinaryClasses,
) -> Decision:
    try:
        names = canonical_classes(classes)
    except ClassError as exc:
        return Decision(False, None, str(exc), (), (), None, False, False)
    origin = parse_origin(base_url)
    if origin is None:
        return Decision(False, None, 'origin not valid', names, (), None, False, False)
    protected = tuple(c for c in names if c == 'unscreened' or c not in ordinary.classes)
    loopback = is_loopback(origin)
    if loopback and not protected:
        return Decision(True, 'loopback-ordinary', None, names, protected, origin.text, True, True)
    reason = approvals.cover(destination, origin, names)
    return Decision(reason is None, 'file' if reason is None else None, reason, names, protected,
                    origin.text, loopback, is_local(origin))


def wake_decision(
    service: str, *, classes: Sequence[str], approvals: Approvals, ordinary: OrdinaryClasses,
) -> Decision:
    target = decide(destination=f'http/localai/{service}', base_url=_LOCALAI.get(service, ('', ''))[0],
                    classes=classes, approvals=approvals, ordinary=ordinary)

    def cleared(url: str) -> bool:
        origin = parse_origin(url)
        if origin is None:
            return False
        if is_loopback(origin) and not target.protected:
            return True
        return approvals.covers_origin(origin, target.classes)

    if not target.allowed or all(cleared(url) for peer, (url, _) in _LOCALAI.items() if peer != service):
        return target
    return replace(target, allowed=False, basis=None, reason='wake origin not covered')
