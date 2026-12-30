"""Resolve wake trust from effective declarations without opening credentials."""
from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from modelrouter.endpoint import _LOCALAI, Endpoint
from modelrouter.exceptions import ConfigurationError

from .keys import restriction
from .origins import parse_origin

if TYPE_CHECKING:
    from modelrouter.profiles import ModelProfile


@dataclass(frozen=True, slots=True)
class OriginTrust:
    origin: str
    profile: str | None = None
    ca_file: Path | None = None
    key_file: Path | None = None
    key_env: str | None = None
    key_origins: tuple[str, ...] = ()


def _canonical(url: str) -> str:
    origin = parse_origin(url)
    if origin is None:
        raise ConfigurationError("invalid trust origin")
    return origin.text


def _service_origin(service: str) -> str:
    if service not in _LOCALAI:
        raise ConfigurationError("wake-override-uncovered")
    return _canonical(_LOCALAI[service][0])


@dataclass(frozen=True, slots=True)
class TrustResolver:
    authenticate: bool
    _entries: Mapping[str, tuple[OriginTrust, ...]]
    _overrides: Mapping[str, OriginTrust] = field(default_factory=dict)

    def for_origin(self, origin: str, *, selected_profile: str | None = None) -> OriginTrust:
        origin = _canonical(origin)
        if origin in self._overrides:
            return self._overrides[origin]
        entries = self._entries.get(origin, ())
        if not entries:
            return OriginTrust(origin)
        for entry in entries:
            if entry.profile == selected_profile:
                return entry
        if self.authenticate and len({(e.key_file, e.key_env, frozenset(e.key_origins)) for e in entries}) > 1:
            raise ConfigurationError("origin-key-ambiguous")
        return entries[0]

    def for_service(self, service: str) -> OriginTrust:
        return self.for_origin(_service_origin(service), selected_profile=f"localai/{service}")

    def ca_file(self, service: str) -> Path | None:
        # A peer only needs TLS. Its key selection cannot affect a health observation.
        origin = _service_origin(service)
        if origin in self._overrides:
            return self._overrides[origin].ca_file
        entries = self._entries.get(origin)
        return entries[0].ca_file if entries else None

    def checked_target(self, service: str) -> OriginTrust:
        """Resolve and check key coverage without opening any credentials."""
        entry = self.for_service(service)
        if self.authenticate and (entry.key_file is not None or entry.key_env is not None):
            reason = restriction(parse_origin(entry.origin), entry.key_origins)
            if reason:
                raise ConfigurationError(reason)
        return entry

    def read_key(self, service: str) -> str | None:
        if not self.authenticate:
            return None
        entry = self.checked_target(service)
        if entry.key_file is None and entry.key_env is None:
            return None
        return Endpoint(entry.origin, service, "vllm", key_file=entry.key_file, key_env=entry.key_env).read_key()

    def _override(self, entry: OriginTrust) -> TrustResolver:
        return replace(self, _overrides={**self._overrides, entry.origin: entry})

    def with_ca_file(self, service: str, path: str | Path) -> TrustResolver:
        return self._override(replace(self.for_service(service), ca_file=Path(path)))

    def with_key_file(self, service: str, path: str | Path) -> TrustResolver:
        target = self.for_service(service)
        resolved = Path(os.path.realpath(path))
        for entries in self._entries.values():
            for entry in entries:
                if (entry.key_file is not None and os.path.realpath(entry.key_file) == str(resolved)
                        and restriction(parse_origin(target.origin), entry.key_origins) is None):
                    return self._override(replace(target, profile=entry.profile, key_file=resolved,
                                                  key_env=None, key_origins=entry.key_origins))
        raise ConfigurationError("wake-override-uncovered")


def build_resolver(profiles: Iterable[ModelProfile] | Mapping[str, ModelProfile], *,
                   authenticate: bool = False) -> TrustResolver:
    effective = profiles.values() if isinstance(profiles, Mapping) else profiles
    groups: dict[str, tuple[OriginTrust, ...]] = {}
    for profile in effective:
        endpoint = profile.endpoint
        parsed = parse_origin(endpoint.base_url)
        if parsed is None:
            continue
        origin = parsed.text
        entries = groups.get(origin, ())
        if entries and entries[0].ca_file != endpoint.ca_file:
            raise ConfigurationError("origin-ca-conflict")
        groups[origin] = (*entries, OriginTrust(origin, profile.name, endpoint.ca_file,
                                              endpoint.key_file, endpoint.key_env, endpoint.key_origins))
    return TrustResolver(authenticate, groups)
