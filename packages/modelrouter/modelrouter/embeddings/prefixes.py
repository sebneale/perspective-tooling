"""Explicit task prefixes for embedding families, registry version 1."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, Literal, get_args

from modelrouter.exceptions import ConfigurationError

__all__ = ("REGISTRY_VERSION", "EmbeddingTask", "PrefixFamily", "FAMILIES", "resolve_prefix")

REGISTRY_VERSION: Final = 1
EmbeddingTask = Literal[
    "query", "document", "similarity", "classification", "clustering", "code", "summarization", "raw",
]
_TASKS = get_args(EmbeddingTask)


def _snapshot_prefixes(prefixes: Mapping[str, str]) -> dict[str, str]:
    if not isinstance(prefixes, Mapping):
        raise ConfigurationError("prefixes must be a mapping")
    snapshot = dict(prefixes)
    for task, prefix in snapshot.items():
        if not isinstance(task, str) or task not in _TASKS:
            raise ConfigurationError("Unknown prefix task")
        if not isinstance(prefix, str):
            raise ConfigurationError("Prefix values must be strings")
    return snapshot


@dataclass(frozen=True)
class PrefixFamily:
    """A named, validated snapshot of task prefixes."""

    name: str
    prefixes: Mapping[str, str]

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise ConfigurationError("Family name must be a non-empty string")
        snapshot = _snapshot_prefixes(self.prefixes)
        object.__setattr__(self, "prefixes", MappingProxyType(snapshot))


FAMILIES: Mapping[str, PrefixFamily] = MappingProxyType({
    "embeddinggemma": PrefixFamily("embeddinggemma", {
        "query": "task: search result | query: ",
        "document": "title: none | text: ",
        "similarity": "task: sentence similarity | query: ",
        "classification": "task: classification | query: ",
        "clustering": "task: clustering | query: ",
        "code": "task: code retrieval | query: ",
        "summarization": "task: summarization | query: ",
        "raw": "",
    }),
})


def resolve_prefix(task: str, *, family: str | None, prefixes: Mapping[str, str] | None) -> str:
    """Resolve explicit overrides before family defaults; raw always stays raw."""
    if not isinstance(task, str) or task not in _TASKS:
        raise ConfigurationError("Unknown embedding task")
    if family is not None and (not isinstance(family, str) or family not in FAMILIES):
        raise ConfigurationError("Unknown prefix family")
    if prefixes is not None:
        prefixes = _snapshot_prefixes(prefixes)
    if task == "raw":
        return ""
    if prefixes is not None and task in prefixes:
        return prefixes[task]
    if family is not None and task in FAMILIES[family].prefixes:
        return FAMILIES[family].prefixes[task]
    raise ConfigurationError("No prefix configured for embedding task")
