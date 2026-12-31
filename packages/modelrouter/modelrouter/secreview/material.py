"""Committed, hidden differences and the read-only operations of one conversation."""

from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import replace
from difflib import SequenceMatcher
from time import monotonic
from typing import Literal

from . import eligibility
from .answer import Unreadable, parse_finding
from .gitread import Repository, RepositoryRefused
from .hiding import _MARK, Hider, find_forms
from .model import (
    DiffLine,
    Entry,
    FileDifference,
    Hidden,
    HiddenPlace,
    Part,
    PathState,
    Piece,
    ToolResult,
)
from .model import Material as Material
from .remit import SEARCH_TEXT_MAX as SEARCH_TEXT_MAX

PART_BYTES = 100_000
TURN_RESULT_BYTES = 262_144
READ_MAX_LINES = 2000
READ_RESULT_BYTES = 131_072
LIST_MAX_ENTRIES = 1000
SEARCH_MAX_MATCHES = 200
SEARCH_RESULT_BYTES = 65_536
SEARCH_SECONDS = 20
DIFF_CONTEXT = 3
DIFF_MATCH_LINES = 5000
_CONTINUE = "<line continues>"


def _lines(text: str) -> list[str]:
    rows = text.split("\n")
    return rows[:-1] if not rows[-1] else rows


def _display(path: str, hidden: Hidden, commit: str) -> list[DiffLine]:
    places = defaultdict(list)
    for number, kind in hidden.places:
        places[number].append(HiddenPlace(path, commit, number, kind))
    return [DiffLine(row, tuple(places.get(i, ()))) for i, row in enumerate(_lines(hidden.text), 1)]


type _Change = tuple[int, int, int, int]


def _changes(a: list[str], b: list[str]) -> Iterator[_Change]:
    start, left, right = 0, len(a), len(b)
    while start < min(left, right) and a[start] == b[start]:
        start += 1
    while min(left, right) > start and a[left - 1] == b[right - 1]:
        left -= 1
        right -= 1
    if max(left, right) - start > DIFF_MATCH_LINES:
        yield start, left, start, right
        return
    matcher = SequenceMatcher(None, a[start:left], b[start:right], autojunk=False)
    for op, i, j, k, end in matcher.get_opcodes():
        if op != "equal":
            yield start + i, start + j, start + k, start + end


def _range(start: int, end: int) -> str:
    return f"{start + (end > start)},{end - start}"


def _status(state: PathState) -> Literal["added", "deleted", "mode", "edited"]:
    if not state.base:
        return "added"
    if not state.head:
        return "deleted"
    return "mode" if state.base.oid == state.head.oid else "edited"


def render_difference(
    state: PathState, base_text: str | None, head_text: str | None, *, commits: tuple[str, str], hider: Hider,
) -> FileDifference:
    if state.held or state.unreadable or not state.changed:
        raise RepositoryRefused("repository")
    old = state.base.mode if state.base else None
    new = state.head.mode if state.head else None
    path = state.path
    lines = [DiffLine(f"diff {path}\n", ())]
    if old and new and old != new:
        lines.extend([DiffLine(f"old mode {old}\n", ()), DiffLine(f"new mode {new}\n", ())])
    before, after = base_text or "", head_text or ""
    if before == after:
        return FileDifference(path, _status(state), old, new, tuple(lines))

    def original_lines(text: str) -> list[str]:
        # Only LF ends a line and its absence is itself a change.
        *rows, last = text.split("\n")
        return [row + "\n" for row in rows] + ([last] if last else [])

    a, b = original_lines(before), original_lines(after)
    suffix = eligibility.file_suffix(path)
    left = _display(path, hider.hide(before, suffix=suffix), commits[0])
    right = _display(path, hider.hide(after, suffix=suffix), commits[1])

    def emit(prefix: str, rows: list[DiffLine], original: list[str], start: int, end: int,
             base_start: int | None = None) -> None:
        for i in range(start, end):
            row = rows[i]
            if base_start is not None:
                base_row = left[base_start + i - start]
                if base_row.text != row.text:
                    # A supplied key inside a block gives the whole block its kind.
                    place = next(p for p in (*row.places, *base_row.places)
                                 if p.kind in ("api-key", "private-key"))
                    row = DiffLine(f"<hidden:{place.kind}>", (place,))
            lines.append(DiffLine(prefix + row.text + "\n", row.places))
            if not original[i].endswith("\n"):
                lines.append(DiffLine("\\ No newline at end of file\n", ()))

    groups: list[list[_Change]] = []
    for change in _changes(a, b):
        if not groups or change[0] - groups[-1][-1][1] > 2 * DIFF_CONTEXT:
            groups.append([])
        groups[-1].append(change)
    for group in groups:
        x = max(0, group[0][0] - DIFF_CONTEXT)
        y = max(0, group[0][2] - DIFF_CONTEXT)
        u = min(len(a), group[-1][1] + DIFF_CONTEXT)
        v = min(len(b), group[-1][3] + DIFF_CONTEXT)
        lines.append(DiffLine(f"@@ -{_range(x, u)} +{_range(y, v)} @@\n", ()))
        for i, j, k, end in group:
            emit(" ", right, b, y, k, x)
            emit("-", left, a, i, j)
            emit("+", right, b, k, end)
            x, y = j, end
        emit(" ", right, b, y, v, x)
    return FileDifference(path, _status(state), old, new, tuple(lines))


def _pieces(diff: FileDifference, limit: int) -> Iterator[DiffLine]:
    rows: list[str] = []
    places: list[HiddenPlace] = []
    size = 0
    for line in diff.lines:
        data = line.text.encode()
        if rows and size + len(data) > limit:
            yield DiffLine("".join(rows), tuple(places))
            rows, places, size = [_CONTINUE], [], len(_CONTINUE)
        if size + len(data) <= limit:
            rows.append(line.text)
            places.extend(line.places)
            size += len(data)
            continue

        start = offset = 0
        marks = iter(_MARK.finditer(line.text))
        mark = next(marks, None)
        pending = iter(line.places)
        place = next(pending, None)
        while start < len(line.text):
            chunk = data[offset:offset + limit - size].decode(errors="ignore") if limit > size else ""
            stop = start + len(chunk)
            while mark and mark.start() < stop:
                if mark.end() > stop:
                    stop = mark.start()
                    break
                if place and mark.group() == f"<hidden:{place.kind}>":
                    places.append(place)
                    place = next(pending, None)
                mark = next(marks, None)
            if stop == start:
                raise ValueError("part too small for a character or mark")
            fragment = line.text[start:stop]
            rows.append(fragment)
            size += len(fragment.encode())
            start = stop
            if start < len(line.text):
                yield DiffLine("".join(rows), tuple(places))
                rows, places, size = [_CONTINUE], [], len(_CONTINUE)
                offset += len(fragment.encode())
    if rows:
        yield DiffLine("".join(rows), tuple(places))


def split_parts(differences: Iterable[FileDifference], part_bytes: int = PART_BYTES) -> tuple[Part, ...]:
    parts: list[Part] = []
    rows: list[str] = []
    pieces: list[Piece] = []
    size = 0
    for diff in sorted(differences, key=lambda d: d.path):
        units = list(_pieces(diff, part_bytes))
        for index, unit in enumerate(units, 1):
            length = len(unit.text.encode())
            if rows and (len(units) > 1 or size + length > part_bytes):
                parts.append(Part(len(parts) + 1, "".join(rows), tuple(pieces)))
                rows, pieces, size = [], [], 0
            rows.append(unit.text)
            pieces.append(Piece(diff.path, index, len(units), unit.places))
            size += length
    if rows:
        parts.append(Part(len(parts) + 1, "".join(rows), tuple(pieces)))
    return tuple(parts)


def build_material(
    repo: Repository, commits: tuple[str, str], *, denied: Iterable[str] = (), api_key: str | None = None,
    part_bytes: int = PART_BYTES,
) -> Material:
    base, head = map(repo.tree, commits)
    paths = base.keys() | head.keys()
    ignored = repo.ignored(commits[0], paths) | repo.ignored(commits[1], paths)
    texts: dict[str, str] = {}
    with repo.text_reader(max_text=eligibility.MAX_SCAN_BYTES, max_read=eligibility.MAX_READ_BYTES) as read:
        selection = eligibility.classify(
            base, head, denied=denied, ignored=ignored, text_of=read,
            key_in_path=lambda path: bool(find_forms(path, suffix="", api_key=api_key)),
        )

        def remember(entry: Entry) -> str | None:
            if entry.oid in texts:
                return texts[entry.oid]
            text = read(entry)
            if text is not None:
                texts[entry.oid] = text
            return text

        hider = Hider(api_key, eligibility.find_values(selection, text_of=remember, api_key=api_key))

    def differences() -> Iterator[FileDifference]:
        for path in selection.eligible_changed:
            state = selection.paths[path]
            yield render_difference(state, texts[state.base.oid] if state.base else None,
                                    texts[state.head.oid] if state.head else None, commits=commits, hider=hider)

    parts = split_parts(differences(), part_bytes)
    content = {p: texts[head[p].oid] for p in (*selection.context, *selection.eligible_changed) if p in head}
    return Material(selection, parts, hider, content.__getitem__, commits)


def _wrap(kind: str, text: str) -> str:
    return f"<material {kind}>\n{text}\n</material>"


def first_message(material: Material) -> str:
    selection = material.classification
    numbers = defaultdict(list)
    for part in material.parts:
        for piece in part.pieces:
            numbers[piece.path].append(str(part.number))
    withheld = sum(s.changed and bool(s.held or s.unreadable) for s in selection.paths.values())
    rows = [f"base {material.commits[0]}", f"head {material.commits[1]}",
            f"eligible changed files {len(selection.eligible_changed)}", f"parts {len(material.parts)}",
            f"withheld changed files {withheld}"]
    for path in selection.eligible_changed:
        state = selection.paths[path]
        rows.append(f"{_status(state)} {path} parts {','.join(numbers[path])}")
    return _wrap("change", "\n".join(rows)) + "\n" + _wrap("part=1", material.parts[0].text)


def _error(code: str) -> ToolResult:
    return ToolResult(f"refused: {code}", True, (), None, (), ())


def _result(text: str, *, part: int | None = None, places: tuple[HiddenPlace, ...] = ()) -> ToolResult:
    return ToolResult(text, False, (), part, places, ())


_FIELDS = {
    "list_files": {"path", "offset"},
    "read_file": {"path", "start_line"},
    "search_files": {"text", "path", "ignore_case"},
    "next_change_part": set(),
}


class Tools:
    def __init__(self, material: Material, *, first_finding: int = 1) -> None:
        self.material = material
        self.next_finding = first_finding
        self.next_part = 2
        self._hidden: dict[str, Hidden] = {}
        selection = material.classification
        self.paths = sorted(p for p in selection.context.union(selection.eligible_changed) if selection.paths[p].head)
        self.begin_turn()

    def begin_turn(self) -> None:
        self.remaining = TURN_RESULT_BYTES

    def call(self, name: object, input: object) -> ToolResult:
        prefix = ""
        findings = []
        if not isinstance(name, str) or name not in _FIELDS:
            result = _error("unknown-operation")
        elif not isinstance(input, dict) or not isinstance(input.get("findings", []), list):
            result = _error("invalid-input")
        else:
            messages = []
            for i, item in enumerate(input.get("findings", []), 1):
                try:
                    findings.append(parse_finding(item))
                except Unreadable:
                    messages.append(f"finding {i} not recorded\n")
                else:
                    messages.append(f"finding {i} recorded as E{self.next_finding + len(findings) - 1}\n")
            prefix = "".join(messages)
            try:
                fits = len(prefix) + len(_wrap("file", "")) <= self.remaining
                result = self._run(name, input) if fits else _error("turn-budget")
            except (RepositoryRefused, OSError, KeyError):
                result = _error("not-text")
        text = prefix + result.text
        size = len(text.encode())
        if size > self.remaining:
            result = _error("turn-budget")
            text = prefix + result.text
            size = len(text.encode())
        self.remaining = max(0, self.remaining - size)
        self.next_finding += len(findings)
        if result.part is not None:
            self.next_part += 1
        return replace(result, text=text, findings=tuple(findings))

    def _run(self, name: str, args: dict[str, object]) -> ToolResult:
        if args.keys() - _FIELDS[name] - {"findings"}:
            return _error("invalid-input")
        if name == "next_change_part":
            if self.next_part > len(self.material.parts):
                return _error("no-part-left")
            part = self.material.parts[self.next_part - 1]
            return _result(_wrap(f"part={part.number}", part.text), part=part.number,
                           places=tuple(p for piece in part.pieces for p in piece.places))

        path = args.get("path", "" if name == "search_files" else None)
        if not isinstance(path, str):
            return _error("invalid-input")
        if name == "read_file":
            start = args.get("start_line", 1)
            if type(start) is not int or start < 1 or not path:
                return _error("invalid-input")
            if path not in self.paths:
                state = self.material.classification.paths.get(path)
                if state and state.head and not state.held and state.unreadable == "not-text":
                    return _error("not-text")
                return _error("not-available")
            return self._read(path, start)

        prefix = path.removesuffix("/") + "/" if path else ""
        paths = [p for p in self.paths if p.startswith(prefix)]
        if prefix and not paths:
            return _error("not-available")
        if name == "list_files":
            offset = args.get("offset", 0)
            if type(offset) is not int or offset < 0:
                return _error("invalid-input")
            children = {}
            for p in paths:
                child, slash, _ = p[len(prefix):].partition("/")
                entry = self.material.classification.paths[p].head
                assert entry
                children[child + slash] = child + slash if slash else f"{child}\t{entry.size}"
            rows: list[str] = []
            size = len(_wrap("listing", ""))
            end = offset
            for child in sorted(children)[offset:offset + LIST_MAX_ENTRIES]:
                row = children[child]
                size += len(row.encode()) + bool(rows)
                footer = f"\nmore: offset={end + 1}" if end + 1 < len(children) else ""
                if size + len(footer) > READ_RESULT_BYTES:
                    break
                rows.append(row)
                end += 1
            if end < len(children):
                rows.append(f"more: offset={end}")
            return _result(_wrap("listing", "\n".join(rows)))

        text, ignore = args.get("text"), args.get("ignore_case", False)
        if (not isinstance(text, str) or not 1 <= len(text) <= SEARCH_TEXT_MAX or "\n" in text or "\r" in text
                or not isinstance(ignore, bool) or any(0xD800 <= ord(c) <= 0xDFFF for c in text)):
            return _error("invalid-input")
        return self._search(paths, text, ignore)

    def _rows(self, path: str) -> list[DiffLine]:
        m = self.material
        if path not in self._hidden:
            self._hidden[path] = m.hider.hide(m.head_text(path), suffix=eligibility.file_suffix(path))
        return _display(path, self._hidden[path], m.commits[1])

    def _read(self, path: str, start: int) -> ToolResult:
        rows = self._rows(path)
        if start > max(1, len(rows)):
            return _error("invalid-input")
        lines = []
        places: list[HiddenPlace] = []
        size = 0
        end = start - 1
        for i in range(start, min(len(rows) + 1, start + READ_MAX_LINES)):
            row = rows[i - 1]
            line = f"\n{i}\t{row.text}"
            size += len(line.encode())
            if size + len(_wrap("file", f"lines {start}-{i} of {len(rows)}")) > READ_RESULT_BYTES:
                break
            lines.append(line)
            places.extend(row.places)
            end = i
        header = f"lines {start}-{end} of {len(rows)}" if lines else f"lines 0-0 of {len(rows)}"
        files = (path,) if lines and path in self.material.classification.context else ()
        return ToolResult(_wrap("file", header + "".join(lines)), False, files, None, tuple(places), ())

    def _search(self, paths: list[str], text: str, ignore: bool) -> ToolResult:
        deadline = monotonic() + SEARCH_SECONDS
        query = text.casefold() if ignore else text
        hits: list[tuple[str, str, tuple[HiddenPlace, ...]]] = []
        size = len(_wrap("search", ""))

        def finish(early: bool) -> ToolResult:
            notice = "search stopped early\n" if early else ""
            used = size
            while hits and used + len(notice) > SEARCH_RESULT_BYTES:
                used -= len(hits.pop()[1].encode())
            files = dict.fromkeys(p for p, _, _ in hits if p in self.material.classification.context)
            return ToolResult(_wrap("search", "".join(line for _, line, _ in hits) + notice), False,
                              tuple(files), None, tuple(place for _, _, marks in hits for place in marks), ())

        for path in paths:
            if monotonic() >= deadline:
                return finish(True)
            for i, row in enumerate(self._rows(path), 1):
                if monotonic() >= deadline:
                    return finish(True)
                if query in (row.text.casefold() if ignore else row.text):
                    line = f"{path}:{i}:\t{row.text}\n"
                    length = len(line.encode())
                    if size + length > SEARCH_RESULT_BYTES:
                        return finish(True)
                    hits.append((path, line, row.places))
                    size += length
                    if len(hits) == SEARCH_MAX_MATCHES:
                        return finish(True)
        return finish(False)
