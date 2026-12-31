"""Select committed text for review before building any material."""

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Set
from dataclasses import replace

from .gitread import RepositoryRefused, bad_path
from .hiding import _KINDS, find_forms
from .model import Classification, Entry, PathState, Reason, Unreadable

MAX_SCAN_BYTES = 1_073_741_824
MAX_READ_BYTES = 16 * MAX_SCAN_BYTES
_NAMES = {".env", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials", "credentials.json", ".netrc"}
# None means non-text content. Failure to obtain content raises RepositoryRefused.
type TextOf = Callable[[Entry], str | None]
type _Group = dict[str, tuple[Entry, ...]]


class ReviewRefused(RepositoryRefused):
    """Keep omissions available for the report even when no material can be sent."""

    def __init__(self, code: str, classification: Classification, path: str | None = None) -> None:
        super().__init__(code)
        self.classification = classification
        self.path = path


def _reasons(path: str, denied: set[str], ignored: Set[str], key_in_path: Callable[[str], bool]) -> tuple[Reason, ...]:
    if bad_path(path):
        return ("bad-path", "key-in-path") if key_in_path(path) else ("bad-path",)
    reasons: list[Reason] = []
    *folders, name = path.casefold().split("/")
    if name in _NAMES or name.startswith(".env.") or name.endswith((".key", ".p12", ".pfx", ".pem")):
        reasons.append("secret-name")
    if ".ssh" in folders or ".aws" in folders:
        reasons.append("secret-folder")
    if path in denied or any(path[:i] in denied for i, char in enumerate(path) if char == "/"):
        reasons.append("denied")
    if path in ignored:
        reasons.append("ignored")
    if key_in_path(path):
        reasons.append("key-in-path")
    return tuple(reasons)


def _special(entries: tuple[Entry, ...]) -> Unreadable | None:
    for entry in entries:
        if entry.mode == "120000":
            return "link"
        if entry.mode == "160000":
            return "submodule"
    return None


def _scan(
    edits: _Group, unchanged: _Group, text_of: TextOf, sizes: dict[str, int | None],
    result: Callable[[], Classification],
) -> tuple[list[str], list[str]]:
    scan_bytes = 0
    changed: list[str] = []
    context: list[str] = []
    for group, accepted in ((edits, changed), (unchanged, context)):
        for path, entries in group.items():
            path_bytes = 0
            for entry in entries:
                if entry.oid not in sizes:
                    try:
                        text = text_of(entry)
                    except RepositoryRefused as error:
                        raise ReviewRefused("repository", result(), path) from error
                    sizes[entry.oid] = None if text is None else entry.size
                    del text
                size = sizes[entry.oid]
                if size is None:
                    break
                path_bytes += size
            else:
                scan_bytes += path_bytes
                if scan_bytes > MAX_SCAN_BYTES:
                    raise ReviewRefused("repository", result(), path)
                accepted.append(path)
        if not changed:
            raise ReviewRefused("nothing-eligible", result())
    return changed, context


def classify(
    base: Mapping[str, Entry], head: Mapping[str, Entry], *, denied: Iterable[str], ignored: Set[str],
    key_in_path: Callable[[str], bool], text_of: TextOf,
) -> Classification:
    """Use the union of both commits' ignore matches. Read blobs by entry."""
    denials = {name.removesuffix("/") for name in denied}
    held: dict[str, tuple[Reason, ...]] = {}
    by_blob: dict[str, list[str]] = defaultdict(list)
    versions = {}
    for path in sorted(base.keys() | head.keys()):
        reasons = _reasons(path, denials, ignored, key_in_path)
        if reasons:
            held[path] = reasons
        versions[path] = tuple(e for e in (base.get(path), head.get(path)) if e is not None)
        for entry in versions[path]:
            if entry.size:
                by_blob[entry.oid].append(path)

    # Consume each blob's neighbours once, even for long chains of edits.
    pending = list(held)
    while pending:
        for entry in versions[pending.pop()]:
            if entry.mode == "160000":
                continue
            for other in by_blob.pop(entry.oid, ()):
                if other not in held:
                    held[other] = ("same-bytes",)
                    pending.append(other)

    states = {}
    edits: _Group = {}
    unchanged: _Group = {}
    for path, entries in versions.items():
        old, new = base.get(path), head.get(path)
        changed = old is None or new is None or (old.mode, old.oid) != (new.mode, new.oid)
        scan = entries if changed else entries[-1:]
        unreadable = _special(scan)
        if path not in held and unreadable is None:
            group = edits if changed else unchanged
            group[path] = scan
        states[path] = PathState(path, old, new, changed, held.get(path, ()), unreadable)

    sizes: dict[str, int | None] = {}

    def result(eligible: Iterable[str] = (), context: Iterable[str] = ()) -> Classification:
        for path, entries in versions.items():
            state = states[path]
            if state.unreadable is None and any(sizes.get(e.oid, 0) is None for e in entries):
                states[path] = replace(state, unreadable="not-text")
        return Classification(states, tuple(eligible), frozenset(context), len(head))

    if not any(s.changed for s in states.values()):
        raise ReviewRefused("empty-change", result())
    eligible, context = _scan(edits, unchanged, text_of, sizes, result)
    return result(eligible, context)


def file_suffix(path: str) -> str:
    """Return the final name's lowercase ending, including the dot."""
    _, dot, extension = path.rpartition("/")[2].rpartition(".")
    return dot + extension.lower() if dot else ""


def find_values(classification: Classification, *, text_of: TextOf, api_key: str | None) -> Mapping[str, str]:
    values: dict[str, str] = {}
    for path, state in classification.paths.items():
        if state.held or state.unreadable:
            continue
        suffix = file_suffix(path)
        for entry in (state.base if state.changed else None, state.head):
            if entry is None:
                continue
            text = text_of(entry)
            if text is None:
                raise RepositoryRefused("repository")
            for span in find_forms(text, suffix=suffix, api_key=api_key):
                value = text[span.start:span.end]
                if value not in values or _KINDS.index(span.kind) < _KINDS.index(values[value]):
                    values[value] = span.kind
    return values
