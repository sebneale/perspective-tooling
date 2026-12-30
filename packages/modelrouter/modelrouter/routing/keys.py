"""Check the destination before consulting any credential source."""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from modelrouter.exceptions import ConfigurationError

from .origins import Origin, covers, is_loopback, parse_origin

if TYPE_CHECKING:
    from modelrouter.profiles import ModelProfile

    from .connector import Target


def restriction(origin: Origin | None, coverage: tuple[str, ...]) -> str | None:
    if origin is None or (origin.scheme != "https" and not is_loopback(origin)):
        return "key requires https"
    if not any(covers(entry, origin) for entry in coverage):
        return "key origin not covered"
    return None


def check(profile: ModelProfile, origin: Origin | str, *, injected: bool) -> str | None:
    endpoint = profile.endpoint
    if injected or endpoint.key_file is not None or endpoint.key_env is not None:
        return restriction(parse_origin(origin) if isinstance(origin, str) else origin, endpoint.key_origins)
    return None


def read(profile: ModelProfile, target: Target,
         credentials: Callable[[ModelProfile, Target], str | None] | None = None) -> str | None:
    origin = parse_origin(target.base_url)
    if origin is None or origin != parse_origin(target.origin) or origin != parse_origin(profile.endpoint.base_url):
        raise ConfigurationError("key origin not covered")
    reason = check(profile, origin, injected=credentials is not None)
    if reason:
        raise ConfigurationError(reason)
    return credentials(profile, target) if credentials is not None else profile.endpoint.read_key()
