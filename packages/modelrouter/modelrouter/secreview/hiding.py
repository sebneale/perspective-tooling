"""Locate recognizable values and replace them without changing line numbers."""

import re
import secrets
from collections.abc import Iterator, Mapping

from .model import Hidden, Span

_KINDS = ("api-key", "private-key", "provider-key", "jwt", "address-password", "password")
_CONFIG = {".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".properties"}
_PRIVATE_LINE = re.compile(r"[A-Za-z0-9+/=]{8,}+")
_PROVIDER = re.compile(
    r"(?<![A-Za-z0-9_-])(?:github_pat_|sk_live_|sk_test_|rk_live_|rk_test_|glpat-|"
    r"xoxa-|xoxb-|xoxp-|xoxr-|xoxs-|AKIA|ASIA|ghp_|gho_|ghu_|ghs_|ghr_|AIza|sk-)"
    r"(?:[A-Za-z0-9_-]|\.(?=[A-Za-z0-9_-])){16,}+"
)
_JWT = re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{7,}+\.eyJ[A-Za-z0-9_-]{7,}+\.[A-Za-z0-9_-]{10,}+")
_SCHEME = re.compile(r"[A-Za-z0-9+.-]://")
_DELIMITER = re.compile(r"""[/\s"']""")
_NAME = re.compile(r"password|passwd|secret|token|api_key|apikey|access_key|private_key", re.I | re.ASCII)
_TAIL = re.compile(r"[A-Za-z0-9_.-]*+")
_ASSIGN = re.compile(r"""["']?[ \t]*+(?::=|=>|=|:)[ \t]*+""")
_YAML_PREFIX = re.compile(r"(?:[ \t]|[-?](?=[ \t]))*+")
_QUOTES = re.compile(r"""\\.|["']""")
_SPACE = re.compile(r"\s")
_PLACEHOLDERS = "${<%"
_MARK = re.compile(r"<hidden:(?:" + "|".join(_KINDS) + r")>")


class _Prefixes:
    """A compressed trie keeps long, unique tails in a single string."""

    def __init__(self, label: str = "", kind: str = "") -> None:
        self.label = label
        self.kind = kind
        self.children: dict[str, _Prefixes] = {}

    def add(self, value: str, kind: str) -> None:
        node = self
        pos = 0
        while pos < len(value):
            first = value[pos]
            child = node.children.get(first)
            if child is None:
                node.children[first] = _Prefixes(value[pos:], kind)
                return
            if not value.startswith(child.label, pos):
                common = 1
                while pos + common < len(value) and value[pos + common] == child.label[common]:
                    common += 1
                branch = _Prefixes(child.label[:common])
                child.label = child.label[common:]
                branch.children[child.label[0]] = child
                node.children[first] = child = branch
            pos += len(child.label)
            node = child
        node.kind = kind

    def matches(self, text: str, pos: int) -> Iterator[tuple[int, str]]:
        node = self
        while pos < len(text):
            child = node.children.get(text[pos])
            if child is None or not text.startswith(child.label, pos):
                break
            pos += len(child.label)
            if child.kind:
                yield pos, child.kind
            node = child


_MODULUS = (1 << 127) - 1
_HASH_WINDOW = 65536
_SUBSTRING_KINDS = ("api-key", "provider-key", "jwt")


class _Substrings:
    """Index only the prefixes needed for binary search over value lengths."""

    def __init__(self, values: Mapping[str, str]) -> None:
        self.first = {value[0] for value in values}
        self.starts = {value[:8] for value in values}
        self.base = secrets.randbelow(_MODULUS - 3) + 2
        self.lengths = sorted(set(map(len, values)))
        self.powers = [pow(self.base, size, _MODULUS) for size in self.lengths]
        self.tables: list[dict[int, tuple[int, ...]]] = [{} for _ in self.lengths]
        complete: dict[tuple[int, int], int] = {}
        for value in sorted(values, key=len):
            # Every longer value must leave a hit wherever its search turns right.
            probes = {}
            low, high = 0, len(self.lengths)
            while low < high:
                mid = (low + high) // 2
                size = self.lengths[mid]
                if size > len(value):
                    high = mid
                else:
                    probes[size] = mid
                    low = mid + 1

            # A hit skips shorter lengths. Save their longest match per kind
            # so we can discard matches contained in an existing mark.
            best = [0] * len(_SUBSTRING_KINDS)
            digest = 0
            for size, char in enumerate(value, 1):
                digest = (digest * self.base + ord(char)) % _MODULUS
                if size == len(value):
                    complete[size, digest] = _SUBSTRING_KINDS.index(values[value])
                rank = complete.get((size, digest))
                if rank is not None:
                    best[rank] = size
                if size in probes:
                    self.tables[probes[size]][digest] = tuple(best)

    def substrings(self, text: str) -> Iterator[Span]:
        if not self.first:
            return
        longest = self.lengths[-1]
        # A window at least this long hashes each character at most twice with lookahead.
        width = max(_HASH_WINDOW, longest)
        origin = limit = 0
        hashes: list[int] = []
        marks = _MARK.finditer(text)
        mark = next(marks, None)
        for start, char in enumerate(text):
            if char not in self.first or text[start:start + 8] not in self.starts:
                continue
            if start >= limit:
                origin = start
                limit = start + width
                hashes = [0]
                for letter in text[origin:limit + longest]:
                    hashes.append((hashes[-1] * self.base + ord(letter)) % _MODULUS)
            low, high = 0, len(self.lengths)
            best: tuple[int, ...] = ()
            while low < high:
                mid = (low + high) // 2
                end = start + self.lengths[mid]
                if end > len(text):
                    high = mid
                    continue
                digest = (hashes[end - origin] - hashes[start - origin] * self.powers[mid]) % _MODULUS
                match = self.tables[mid].get(digest)
                if match is None:
                    high = mid
                else:
                    best = match
                    low = mid + 1
            while mark and mark.end() <= start:
                mark = next(marks, None)
            covered = mark.end() - start if mark and mark.start() <= start else 0
            for rank, length in enumerate(best):
                if length > covered:
                    yield Span(start, start + max(best), _SUBSTRING_KINDS[rank])
                    break


def _exact(text: str, value: str, kind: str) -> Iterator[Span]:
    marks = _MARK.finditer(text) if any(value in f"<hidden:{name}>" for name in _KINDS) else iter(())
    mark = next(marks, None)
    start = text.find(value)
    while start >= 0:
        while mark and mark.end() <= start:
            mark = next(marks, None)
        if not mark or start < mark.start() or start + len(value) > mark.end():
            yield Span(start, start + len(value), kind)
        start = text.find(value, start + 1)


def _blocks(text: str) -> Iterator[Span]:
    pos = end = 0
    while (start := text.find("-----BEGIN", pos)) >= 0:
        if start >= end:
            end = text.find("\n", start)
            if end < 0:
                end = len(text)
        closing = text.find("-----", start + 10, end)
        if closing < 0:
            pos = end + 1
            continue
        if not text.endswith(("PRIVATE KEY", "PRIVATE KEY BLOCK"), start + 10, closing):
            pos = closing
            continue
        marker = "-----END" + text[start + 10:closing + 5]
        stop = text.find(marker, closing + 5)
        pos = len(text) if stop < 0 else stop + len(marker)
        yield Span(start, pos, "private-key")


def _addresses(text: str) -> Iterator[Span]:
    for scheme in _SCHEME.finditer(text):
        pos = scheme.end()
        colon = last_at = -1
        while pos < len(text):
            limit = min(pos + 8192, len(text))
            delimiter = _DELIMITER.search(text, pos, limit)
            end = delimiter.start() if delimiter else limit
            if colon < 0:
                colon = text.find(":", pos, end)
                # A hidden user name can contain the mark's own colon.
                while colon >= 7 and _MARK.match(text, colon - 7):
                    colon = text.find(":", colon + 1, end)
            last_at = max(last_at, text.rfind("@", pos, end))
            if delimiter:
                break
            pos = limit
        if colon >= 0 and colon + 1 < last_at and text[colon + 1] not in _PLACEHOLDERS:
            yield Span(colon + 1, last_at, "address-password")


def _quoted(line: str) -> Iterator[tuple[int, int]]:
    # Each unescaped quote can close one value and open another.
    previous: dict[str, int] = {}
    for match in _QUOTES.finditer(line):
        quote = match[0]
        if len(quote) == 1:
            if quote in previous:
                yield previous[quote] + 1, match.start()
            previous[quote] = match.start()


def _passwords(line: str, config: bool, repeats: Mapping[str, str]) -> Iterator[Span]:
    openings = set()
    pos = 0
    last_space = -1
    if config:
        for space in _SPACE.finditer(line):
            last_space = space.start()
    while hit := _NAME.search(line, pos):
        tail = _TAIL.match(line, hit.end())
        assert tail is not None
        pos = tail.end()
        assignment = _ASSIGN.match(line, pos)
        if not assignment or assignment.end() == len(line):
            continue
        start = assignment.end()
        if line[start] in "\"'":
            openings.add(start + 1)
        elif config and start > last_space and len(line) - start >= 8 and line[start] not in _PLACEHOLDERS + "`":
            yield Span(start, len(line), "password")

    if openings or repeats:
        for start, end in _quoted(line):
            if end - start < 8:
                continue
            if start in openings and line[start] not in _PLACEHOLDERS and not _SPACE.search(line, start, end):
                yield Span(start, end, "password")
            if kind := repeats.get(line[start:end]):
                yield Span(start, end, kind)


def _yaml_start(line: str, start: int, prefix_end: int) -> bool:
    # The lookahead after a list marker needs whitespace inside the prefix.
    return start <= prefix_end and (start == 0 or line[start - 1] not in "-?")


def _lines(
    text: str, suffix: str, repeats: Mapping[str, str], endings: _Prefixes, private_lines: set[str]
) -> Iterator[Span]:
    config = suffix in _CONFIG
    pos = 0
    while pos < len(text):
        end = text.find("\n", pos)
        if end < 0:
            end = len(text)
        line = text[pos:end].removesuffix("\r")
        body = line.strip(" \t")
        if body in private_lines:
            start = pos + line.index(body)
            yield Span(start, start + len(body), "private-key")
        for span in _passwords(line, config, repeats):
            yield Span(pos + span.start, pos + span.end, span.kind)
        prefix_end = None
        for length, kind in endings.matches(line[::-1], 0) if config and repeats else ():
            if prefix_end is None:
                prefix = _YAML_PREFIX.match(line)
                assert prefix is not None
                prefix_end = prefix.end()
            start = boundary = len(line) - length
            while boundary and line[boundary - 1] in " \t":
                boundary -= 1
            if line.endswith(("=", ":", "=>"), 0, boundary) or _yaml_start(line, start, prefix_end):
                yield Span(pos + start, pos + len(line), kind)
        pos = end + 1


def find_forms(text: str, *, suffix: str, api_key: str | None) -> list[Span]:
    return _forms(text, suffix, api_key, {}, _Prefixes(), set())


def _forms(
    text: str, suffix: str, api_key: str | None, repeats: Mapping[str, str], endings: _Prefixes,
    private_lines: set[str],
) -> list[Span]:
    """Keep individual matches for collecting values before merging overlaps."""
    spans = list(_exact(text, api_key, "api-key")) if api_key else []
    spans.extend(_blocks(text))
    for pattern, kind in ((_PROVIDER, "provider-key"), (_JWT, "jwt")):
        spans.extend(Span(m.start(), m.end(), kind) for m in pattern.finditer(text))
    spans.extend(_addresses(text))
    spans.extend(_lines(text, suffix, repeats, endings, private_lines))
    return spans


def _merged(spans: list[Span]) -> Iterator[Span]:
    spans.sort(key=lambda span: span.start)
    current = spans[0]
    for span in spans[1:]:
        if span.start >= current.end:
            yield current
            current = span
        else:
            kind = min(current.kind, span.kind, key=_KINDS.index)
            current = Span(current.start, max(current.end, span.end), kind)
    yield current


class Hider:
    def __init__(self, api_key: str | None, values: Mapping[str, str]) -> None:
        self._api_key = api_key
        substrings = {}
        self._endings = _Prefixes()
        self._passwords: dict[str, str] = {}
        self._private_lines: set[str] = set()
        for value, kind in values.items():
            if len(value) < 8:
                continue
            if kind in _SUBSTRING_KINDS:
                substrings[value] = kind
            elif kind == "private-key":
                for line in value.split("\n"):
                    body = line.removesuffix("\r").strip(" \t")
                    if _PRIVATE_LINE.fullmatch(body) and not body.isalpha() and any(map(str.isalpha, body)):
                        self._private_lines.add(body)
            elif kind in ("address-password", "password"):
                self._passwords[value] = kind
        for value in sorted(self._passwords, key=len, reverse=True):
            self._endings.add(value[::-1], self._passwords[value])
        self._substrings = _Substrings(substrings)

    def _matches(self, text: str, suffix: str) -> list[Span]:
        spans = _forms(text, suffix, self._api_key, self._passwords, self._endings, self._private_lines)
        spans.extend(self._substrings.substrings(text))
        return spans

    def hide(self, text: str, *, suffix: str = "") -> Hidden:
        hidden = Hidden(text, ())
        marks: list[Span] = []
        # Removing whitespace or quotes can expose another assignment.
        while spans := self._matches(hidden.text, suffix):
            spans.extend(marks)
            updated, marks = _render(hidden.text, spans)
            if updated.text == hidden.text:
                break
            hidden = updated
        return hidden


def _render(text: str, spans: list[Span]) -> tuple[Hidden, list[Span]]:
    marks = []
    offset = 0
    parts = []
    places = []
    line = 1
    pos = 0
    for span in _merged(spans):
        parts.append(text[pos:span.start])
        offset += span.start - pos
        line += text.count("\n", pos, span.start)
        mark = f"<hidden:{span.kind}>"
        pos = span.start
        while pos < span.end:
            marks.append(Span(offset, offset + len(mark), span.kind))
            offset += len(mark)
            parts.append(mark)
            places.append((line, span.kind))
            newline = text.find("\n", pos, span.end)
            if newline < 0:
                pos = span.end
            else:
                parts.append("\r\n" if text.startswith("\r\n", newline - 1) else "\n")
                offset += len(parts[-1])
                line += 1
                pos = newline + 1
    parts.append(text[pos:])
    return Hidden("".join(parts), tuple(places)), marks
