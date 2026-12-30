"""Stdlib TOML loading with explicit packaged and override namespaces."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import MISSING
from datetime import date
from importlib.resources import files
from pathlib import Path
from types import MappingProxyType
from typing import Any

from modelrouter.endpoint import _LOCALAI_ORIGINS, Endpoint
from modelrouter.exceptions import ConfigurationError
from modelrouter.utils._env import getenv

from ._schema import (
    _IDENTIFIERS,
    AudioBehaviour,
    Behaviour,
    Capabilities,
    Eligibility,
    EmbeddingBehaviour,
    GenerationBehaviour,
    ModelProfile,
    Provenance,
    VerificationRecord,
    _explicit_secret,
    _fail,
    _safe,
    _secret,
    _with_profile,
)


class ProfileRegistry(Mapping[str, ModelProfile]):
    """Read-only effective entries retaining names belonging to the packaged layer."""

    __slots__ = ("_entries", "_packaged_names")

    def __init__(self, packaged: Mapping[str, ModelProfile], overrides: Mapping[str, ModelProfile]) -> None:
        for argument, layer in (("packaged", packaged), ("overrides", overrides)):
            if not isinstance(layer, Mapping):
                raise TypeError(f"{argument} must be a Mapping; received {type(layer).__name__}")
            for key, profile in layer.items():
                if not isinstance(key, str) or not isinstance(profile, ModelProfile) or key != profile.name:
                    _fail("registry", "key must be a string equal to ModelProfile.name")
                if layer is packaged and profile.eligibility.remote_authorised:
                    _fail("eligibility.remote_authorised", "forbidden in packaged registry", key, validated_name=True)
        self._entries = MappingProxyType({**packaged, **overrides})
        self._packaged_names = frozenset(packaged)

    @property
    def packaged_names(self) -> frozenset[str]:
        return self._packaged_names

    def __getitem__(self, key: str) -> ModelProfile:
        return self._entries[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._entries)

    def __len__(self) -> int:
        return len(self._entries)


def _table(value: object, key: str) -> dict[str, Any]:
    if not isinstance(value, dict) or any(not isinstance(k, str) for k in value):
        _fail(key, "expected table")
    assert isinstance(value, dict)
    return value


def _keys(table: Mapping[str, Any], allowed: set[str], required: set[str], key: str) -> None:
    for name in table.keys() - allowed:
        _fail(key + "." + _safe(name), "unknown key")
    for name in required - table.keys():
        _fail(key + "." + name, "missing required key")


def _block[T](cls: type[T], value: object, key: str) -> T:
    table = _table(value, key)
    declarations = cls.__dataclass_fields__  # type: ignore[attr-defined]
    required = {name for name, item in declarations.items()
                if item.default is MISSING and item.default_factory is MISSING}
    _keys(table, set(declarations), required, key)
    invalid = False
    try:
        return cls(**table)
    except TypeError:
        invalid = True
    if invalid:
        _fail(key, "missing or invalid required fields")
    raise AssertionError("unreachable")


def _scan(value: object, key: str = "", *, digest: bool = False) -> None:
    secret = _explicit_secret if key in _IDENTIFIERS else _secret
    if isinstance(value, str) and secret(value) and not digest:
        _fail(key, "secret-shaped value")
    if isinstance(value, dict):
        for name, child in value.items():
            if _secret(name):
                _fail(key + ".<redacted>", "secret-shaped key")
            path = key + "." + name if key else name
            _scan(child, path, digest=path in ("verified.models_reply_sha256", "verified.report_sha256"))
    elif isinstance(value, list):
        for child in value:
            _scan(child, key)


def check_legacy_profiles(profiles: Iterable[ModelProfile]) -> None:
    """Reject new credentials and destination controls before legacy routing."""
    for profile in profiles:
        endpoint = profile.endpoint
        if endpoint.key_env is not None:
            field = "key_env"
        elif endpoint.key_origins and endpoint.key_origins not in _LOCALAI_ORIGINS.values():
            field = "key_origins"
        elif endpoint.short_lived:
            field = "short_lived"
        else:
            continue
        _fail("endpoint." + field, "unsupported by legacy routing", profile.name, validated_name=True)


def _profile(table: dict[str, Any], *, packaged: bool, legacy: bool = False) -> ModelProfile:
    name = _safe(table.get("name", "<unnamed>"))
    try:
        source = table.get("endpoint")
        if legacy and isinstance(source, dict):
            for field in ("key_env", "key_origins", "short_lived"):
                if field in source:
                    _fail("endpoint." + field, "unsupported by legacy routing")
        _scan(table)
        required = {"name", "served_name", "endpoint", "modalities", "capabilities",
                    "thinking", "provenance", "eligibility"}
        _keys(table, required | {"behaviour", "verified", "context_window"}, required, "profile")
        endpoint_table = dict(_table(table["endpoint"], "endpoint"))
        if "localai" in endpoint_table:
            identity = endpoint_table.pop("localai")
            if not isinstance(identity, str):
                _fail("endpoint.localai", "expected identity string")
            endpoint = Endpoint.localai(identity, **endpoint_table)
        else:
            endpoint = Endpoint.from_mapping(endpoint_table)
        behaviour_table = _table(table.get("behaviour", {}), "behaviour")
        _keys(behaviour_table, {"generation", "embedding", "audio"}, set(), "behaviour")
        behaviour = Behaviour(
            _block(GenerationBehaviour, behaviour_table.get("generation", {}), "behaviour.generation"),
            _block(EmbeddingBehaviour, behaviour_table.get("embedding", {}), "behaviour.embedding"),
            _block(AudioBehaviour, behaviour_table.get("audio", {}), "behaviour.audio"),
        )
        provenance = _block(Provenance, table["provenance"], "provenance")
        if provenance.source == "heuristic":
            _fail("provenance.source", "heuristic provenance cannot be loaded from a file")
        eligibility = _block(Eligibility, table["eligibility"], "eligibility")
        if packaged and eligibility.remote_authorised:
            _fail("eligibility.remote_authorised", "forbidden in packaged registry")
        return ModelProfile(
            name=table["name"], served_name=table["served_name"], endpoint=endpoint,
            modalities=table["modalities"], capabilities=_block(Capabilities, table["capabilities"], "capabilities"),
            context_window=table.get("context_window"), max_request_tokens=behaviour.generation.max_request_tokens,
            thinking=table["thinking"], stop_markers=behaviour.generation.stop_markers,
            embedding_prefix_family=behaviour.embedding.family, embedding_dim=behaviour.embedding.dim,
            behaviour=behaviour, provenance=provenance, eligibility=eligibility,
            verified=_block(VerificationRecord, table["verified"], "verified") if "verified" in table else None,
        )
    except ConfigurationError as exc:
        raise _with_profile(exc, name) from None


def _read(content: bytes, *, packaged: bool, legacy: bool = False) -> dict[str, ModelProfile]:
    invalid = False
    try:
        document = tomllib.loads(content.decode("utf-8"))
    except (ValueError, UnicodeError):
        invalid = True
    if invalid:
        _fail("registry", "invalid UTF-8 TOML")
    _keys(document, {"profiles"}, {"profiles"}, "registry")
    entries = document["profiles"]
    if not isinstance(entries, list):
        _fail("profiles", "expected array of tables")
    result: dict[str, ModelProfile] = {}
    for entry in entries:
        profile = _profile(_table(entry, "profiles"), packaged=packaged, legacy=legacy)
        if profile.name in result:
            _fail("name", "duplicate registry name", profile.name, validated_name=True)
        result[profile.name] = profile
    return result


def load_profiles(path: str | os.PathLike[str] | None = None) -> ProfileRegistry:
    """Load packaged entries and optional name-shadowing overrides, without key reads."""
    packaged = _read(files(__package__).joinpath("registry.toml").read_bytes(), packaged=True, legacy=True)
    selected = path if path is not None else (getenv("PROFILES") or None)
    overrides = {} if selected is None else _override(Path(selected), legacy=True)
    return ProfileRegistry(packaged, overrides)


_DEFAULT_HOST = Path("/etc/modelrouter/profiles.toml")


def _default_user_path() -> Path:
    from modelrouter.routing.approvals import account_home

    try:
        return account_home() / ".config/modelrouter/profiles.toml"
    except (KeyError, OSError):
        raise ConfigurationError("registry: user account home unavailable") from None


def _override(path: Path, *, legacy: bool = False) -> dict[str, ModelProfile]:
    try:
        content = path.read_bytes()
    except OSError:
        content = None
    if content is None:
        _fail("registry", "override file not readable")
    assert content is not None
    return _read(content, packaged=False, legacy=legacy)


def _trusted_layer(path: Path, *, host: bool, optional: bool) -> dict[str, ModelProfile]:
    from modelrouter.routing.approvals import read_trusted_file

    try:
        uid = os.getuid()
        content = read_trusted_file(path.absolute(), (0, uid) if host else uid)
    except (OSError, ValueError) as exc:
        if optional and isinstance(exc, FileNotFoundError):
            return {}
        layer = "host" if host else "user"
        raise ConfigurationError(f"registry: {layer} file untrusted or unreadable") from None
    return _read(content, packaged=False)


def load_declarations(
    path: str | os.PathLike[str] | None = None, *, host_path: str | os.PathLike[str] | None = None,
) -> ProfileRegistry:
    """Load packaged, host and user declarations, replacing whole entries by name."""
    packaged = _read(files(__package__).joinpath("registry.toml").read_bytes(), packaged=True)
    overrides: dict[str, ModelProfile] = {}
    if host_path is not None or path is None:
        host = host_path if host_path is not None else (getenv("HOST_PROFILES") or None)
        overrides = _trusted_layer(_DEFAULT_HOST if host is None else Path(host), host=True, optional=host is None)
    selected = path if path is not None else (getenv("PROFILES") or None)
    if selected is not None:
        overrides.update(_trusted_layer(Path(selected), host=False, optional=False))
    else:
        overrides.update(_trusted_layer(_default_user_path(), host=False, optional=True))
    return ProfileRegistry(packaged, overrides)


def _thinking_mode(model: str) -> str:
    from modelrouter.generation import _model_capabilities as heuristics

    if heuristics.is_qwen3_text_model(model) and heuristics.qwen3_prefills_thinking(model):
        return "prefilled"
    if heuristics.is_gpt_oss_model(model):
        return "effort"
    limits = heuristics.gemini_thinking_limits(model)
    if limits is not None:
        return "effort" if limits.levels is not None else "toggle"
    if (heuristics.is_deepseek_r1_model(model) or heuristics.is_gemma4_model(model)
            or heuristics.is_qwen3_text_model(model)):
        return "toggle"
    return "none"


def resolve_profile(
    ref: str | ModelProfile, *, profiles: ProfileRegistry | None = None, endpoint: Endpoint | None = None,
) -> ModelProfile:
    """Resolve explicit object, effective name, packaged served name, then heuristics."""
    if isinstance(ref, ModelProfile):
        return ref
    if not isinstance(ref, str) or not ref.strip() or _explicit_secret(ref):
        _fail("ref", "expected non-empty non-secret reference")
    registry = load_profiles() if profiles is None else profiles
    if not isinstance(registry, ProfileRegistry):
        _fail("profiles", "expected load_profiles() registry retaining namespace metadata")
    if ref in registry:
        return registry[ref]
    matches = [registry[name] for name in registry.packaged_names if registry[name].served_name == ref]
    if len(matches) > 1:
        _fail("served_name", "ambiguous packaged served name", ref)
    if matches:
        return matches[0]
    if endpoint is None:
        _fail("endpoint", "unresolved reference requires endpoint", ref)
    assert endpoint is not None
    if endpoint.model != ref:
        _fail("served_name", "served_name must equal endpoint.model", ref)
    return ModelProfile(
        ref, ref, endpoint, frozenset({"text"}), Capabilities(), None, None, _thinking_mode(ref), (), None, None,
        Behaviour(), Provenance(ref, endpoint.backend, date.today().isoformat(), "heuristic"),
        Eligibility(False, "unknown", frozenset(), True),
    )
