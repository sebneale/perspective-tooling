"""Validate a cycle spec against one explicit, read-only input."""
import hashlib
import os
import re
import stat
import sys
from bisect import bisect_left
from datetime import date
from pathlib import Path

LIMIT = 4 * 1024 * 1024
SECTIONS = ("Plain-English summary", "Scope and non-goals", "Definitions", "Clauses",
            "Open decisions", "Traceability", "Review and adjudication")
NUMBER = r"[1-9][0-9]*"
DECISION = rf"D-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*-{NUMBER}"
DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
REVISION = rf"; revision {NUMBER}, awaiting \S.*"
REVIEWED = rf"reviewed \(cycle-spec: {NUMBER} rounds, [0-9]+/[0-9]+ sustained\){REVISION}"
STATUSES = (
    rf"OPEN — commissioned by .+ {DATE} \(cycle-spec\); revision {NUMBER}, (?:rewritten around the sustained round-{NUMBER} findings, )?awaiting second opinion",
    rf"OPEN — revised, unreviewed since revision {NUMBER} \(cycle-spec\){REVISION}",
    rf"OPEN — {REVIEWED}",
    rf"OPEN — unconverged after {NUMBER} rounds \(cycle-spec\); outstanding: F[0-9]+(?:\.[0-9]+)?(?:, ?F[0-9]+(?:\.[0-9]+)?)*{REVISION}",
    rf"OPEN — UNREVIEWED \(cycle-spec: .+\){REVISION}",
    rf"CLOSED — accepted by .+ \(.+\); was: (?:OPEN — )?{REVIEWED}",
)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?)\s*|$)$")
LIST = re.compile(r"^\s*(?:[-+*]|[0-9]+[.)])[ \t]+")
RULE = re.compile(r"^ {0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$")
CLAUSE_START = re.compile(r"^\s*(?:(?:\*{1,2})?S-|\*\*S(?=[0-9*\s]))")
ID = re.compile(r"(?<![\w-])S-[0-9]+(?![\w-])")


def read_file(name):
    path = Path(name)
    if any(parent.is_symlink() for parent in path.parents):
        raise OSError
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
            raise OSError
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise OSError
    lines = data.decode("utf-8").replace("\r\n", "\n").split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines, hashlib.sha256(data).hexdigest()


class Problems:
    """Forward references must not displace an earlier error in the document."""
    def __init__(self):
        self.first = None

    def add(self, line, message):
        if self.first is None or line < self.first[0]:
            self.first = line, message


QUOTE = re.compile(r"^ {0,3}>[ \t]?")
MARKERS = re.compile(r"^\s*(?:(?:>|(?:[-+*]|[0-9]+[.)]|#{1,6})(?=\s))\s*)*")


def fence_ranges(lines, quote_lines=None, boundaries=None):
    """Map each opening line to the exclusive end in its list/quote container."""
    ranges = {}
    containers = []  # None means a quote marker, an integer is list indentation.
    closer = None
    for i, raw in enumerate(lines):
        line = raw.expandtabs(4)
        inner = raw
        for index, width in enumerate(containers):
            if width is None:
                marker = QUOTE.match(line)
                if marker:
                    line = line[marker.end():]
                    inner = line
                    continue
            elif not line.strip() or line.startswith(" " * width):
                line = line[width:]
                continue
            if boundaries is not None and None in containers[index:]:
                boundaries.add(i)
            del containers[index:]
            if closer:
                ranges[start] = i
                closer = None
            break
        if closer:
            if quote_lines is not None:
                quote_lines.append(inner)
            if closer.fullmatch(line):
                ranges[start] = i + 1
                closer = None
            continue
        while True:
            if marker := QUOTE.match(line):
                containers.append(None)
                inner = line[marker.end():]
                if boundaries is not None:
                    boundaries.add(i)
            elif marker := re.match(r" {0,3}(?:[-+*]|[0-9]+[.)]) +", line):
                containers.append(marker.end())
            else:
                break
            line = line[marker.end():]
        if quote_lines is not None:
            quote_lines.append(inner)
        match = FENCE.match(line)
        if match and not (match[1][0] == "`" and "`" in match[2]):
            start = i
            closer = re.compile(r" {0,3}" + match[1][0] + "{" + str(len(match[1])) + r",}[ \t]*")
    if closer:
        ranges[start] = len(lines)
    return ranges


def table_start(lines, i, limit):
    if i + 1 >= limit or "|" not in lines[i]:
        return False
    def cells_of(line):
        return line.strip().removeprefix("|").removesuffix("|").split("|")

    cells = cells_of(lines[i + 1])
    if "|" not in lines[i + 1] or len(cells) != len(cells_of(lines[i])):
        return False
    return all(re.fullmatch(r"\s*:?-+:?\s*", cell) for cell in cells)


SETEXT = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")


def units(lines):
    content = []
    boundaries = {len(lines)}
    fences = fence_ranges(lines, content, boundaries)
    lines = content
    ends = iter(sorted(boundaries - {0}))
    limit = 0
    i = 0
    while i < len(lines):
        if i == limit:
            limit = next(ends)
        first = i
        end = fences.get(i, i)
        if end > i:
            i = end
        elif not lines[i].strip() or HEADING.match(lines[i]) or RULE.fullmatch(lines[i]):
            i += 1
            continue
        elif table_start(lines, i, limit):
            i += 2
            while i < limit and "|" in lines[i] and not HEADING.match(lines[i]) and i not in fences:
                yield i + 1, i + 1
                i += 1
            continue
        else:
            item = LIST.match(lines[i])
            i += 1
            while i < limit:
                if not lines[i].strip():
                    # A loose list item may contain another indented paragraph.
                    following = i + 1
                    if item:
                        while following < limit and not lines[following].strip():
                            following += 1
                        if (following < limit and not LIST.match(lines[following])
                                and len(lines[following]) - len(lines[following].lstrip()) >= item.end()):
                            i = following
                            continue
                    break
                if (HEADING.match(lines[i]) or i in fences or RULE.fullmatch(lines[i])
                        or LIST.match(lines[i]) or table_start(lines, i, limit) or SETEXT.fullmatch(lines[i])):
                    break
                i += 1
            if not item and i < limit and SETEXT.fullmatch(lines[i]):
                if i > first + 1 or lines[first].startswith(("    ", "\t")):
                    yield first + 1, i
                i += 1
                continue
        yield first + 1, i


def parse_range(value, limit):
    match = re.fullmatch(r"([0-9]+)-([0-9]+)", value)
    if not match:
        return None
    # Even a four-MiB file cannot have an eight-digit line number.
    digits = [part.lstrip("0") for part in match.groups()]
    if any(not part or len(part) > 7 for part in digits):
        return None
    first, last = map(int, digits)
    if 1 <= first <= last <= limit:
        return first, last
    return None


def live_clause(text):
    area = re.match(r"^\[([^\]]+)\] WHEN ", text)
    if not area or not area[1].strip():
        return False
    condition, delimiter, behaviour = text[area.end():].partition(", THE SYSTEM SHALL ")
    return bool(condition.strip() and delimiter and behaviour.endswith(".") and behaviour[:-1].strip())


def clauses(rows, narrative, limit, problems):
    ids, ranges, references = {}, [], []
    i = 0
    while i < len(rows):
        line, value = rows[i]
        i += 1
        bare = value[MARKERS.match(value).end():]
        if not CLAUSE_START.match(bare):
            if bare.startswith(("Acceptance:", "Source:")):
                problems.add(line, f"line {line} clause field")
            continue
        match = re.fullmatch(rf"\*\*(S-{NUMBER})\*\*(?: (.*))?", value)
        if not match:
            problems.add(line, f"line {line} clause")
            continue
        ident, body = match.groups()
        if ident in ids:
            problems.add(line, f"{ident} duplicate")
        elif ident != f"S-{len(ids) + 1}":
            problems.add(line, f"{ident} sequence")
        body = body or ""
        retired = body.startswith("RETIRED")
        ids[ident] = not retired
        if retired:
            m = re.fullmatch(rf"RETIRED ({DATE}) by \S.*", body)
            try:
                date.fromisoformat(m[1] if m else "")
            except ValueError:
                problems.add(line, f"{ident} RETIRED")
            continue

        fields = [(line, "clause", [body])]
        while i < len(rows):
            n, text = rows[i]
            bare = text[MARKERS.match(text).end():]
            if (not text.strip() or CLAUSE_START.match(bare)
                    or (bare != text and bare.startswith(("Acceptance:", "Source:")))):
                break
            marker = re.match(r"^(Acceptance|Source):(.*)", text)
            if marker:
                fields.append((n, marker[1], [marker[2]]))
            else:
                fields[-1][2].append(text)
            i += 1
        expected = ("clause", "Acceptance", "Source")
        for pos, (n, key, parts) in enumerate(fields):
            if pos >= len(expected) or key in expected[:pos]:
                problems.add(n, f"{ident} {key}: duplicate")
                break
            if key != expected[pos]:
                problems.add(n, f"{ident} {expected[pos]}: missing")
                break
            text = " ".join(s.strip() for s in parts if s.strip())
            if not text:
                problems.add(n, f"{ident} {key}: missing")
            elif key == "clause" and not live_clause(text):
                problems.add(n, f"{ident} clause")
            elif key == "Source":
                for source in text.split("; "):
                    if source.startswith("decision ") and re.fullmatch(DECISION, source[9:]):
                        references.append((n, ident, source[9:]))
                        continue
                    path, sep, span = source.rpartition(":")
                    interval = parse_range(span, limit)
                    if not sep or path != narrative or not interval:
                        problems.add(n, f"{ident} Source")
                    else:
                        ranges.append(interval)
        else:
            if len(fields) < 3:
                problems.add(fields[-1][0], f"{ident} {expected[len(fields)]}: missing")
    return ids, ranges, references


def provisional(rows, index, end, problems):
    line, title = rows[index]
    if not re.fullmatch(rf"PROVISIONAL \(recommended default adopted {DATE}; owner \S.*\)",
                        title.split(" — ", 1)[1]):
        problems.add(line, f"Open decisions line {line}")
    labels = ("Question", "Why it arose", "Options", "Adopted", "The plan under this default",
              "If you choose otherwise", "Cost to change later")
    position = 0
    for i in range(index + 1, len(rows)):
        line, value = rows[i]
        if value.startswith("D-"):
            end = line
            break
        key, sep, body = value.partition(":")
        if key in labels:
            if (position >= len(labels) or key != labels[position] or not sep or not body.strip()
                    or (key == labels[-1] and not re.fullmatch(r" (CHEAP|EXPENSIVE) — \S.*", body))):
                problems.add(line, f"Open decisions line {line}")
            position += 1
    if position < len(labels):
        problems.add(end, f"Open decisions line {end}")


def decisions(rows, end, problems):
    entries = set()
    content = [(n, s.strip()) for n, s in rows if s.strip()]
    if len(content) == 1 and content[0][1] == "none":
        return entries
    if not content:
        problems.add(end, "Open decisions")
    for index, (n, s) in enumerate(content):
        m = re.fullmatch(rf"({DECISION}) — (\S.*)", s)
        if m:
            if m[1] in entries:
                problems.add(n, f"Open decisions duplicate line {n}")
            entries.add(m[1])
            if m[2].startswith("PROVISIONAL"):
                provisional(content, index, end, problems)
        elif not entries or s.startswith("D-") or s == "none":
            problems.add(n, f"Open decisions line {n}")
    return entries


def traceability(rows, end, intervals, limit, problems):
    starts = [n for n, _ in intervals]
    ends = [n for _, n in intervals]
    spans = []
    inside = seen = False
    items = 0
    for n, line in rows:
        h = HEADING.match(line)
        if h and len(h[1]) <= 3:
            inside = line == "### Not specified"
            if inside and seen:
                problems.add(n, "Not specified duplicate")
            seen |= inside
            continue
        if not inside or not line.strip():
            continue
        items += 1
        if line == "none" and items == 1:
            spans.append(None)
            continue
        m = re.fullmatch(r"- ([0-9]+-[0-9]+):\s+(\S.*)", line)
        span = parse_range(m[1], limit) if m else None
        if not span or (spans and spans[0] is None):
            problems.add(n, f"Not specified line {n}")
        else:
            index = bisect_left(ends, span[0])
            if limit != LIMIT + 1 and (index == len(starts) or starts[index] > span[1]):
                problems.add(n, f"Not specified line {n}")
            spans.append(span)
    if not seen or not items:
        problems.add(end, "Not specified missing")
    return [s for s in spans if s]


def covered_units(intervals, ranges):
    ranges.sort()
    cursor = last = 0
    for first, end in intervals:
        while cursor < len(ranges) and ranges[cursor][0] <= end:
            last = max(last, ranges[cursor][1])
            cursor += 1
        yield last >= first


def spec(lines, companion):
    problems = Problems()
    headers = ("Status", "Source narrative", "Depth", "Deliverable")
    header_index = section_index = 0
    source = ""
    sections = {name: [] for name in SECTIONS}
    boundaries = {}
    current = None
    fences = fence_ranges(lines)
    fenced_until = 0
    for n, line in enumerate(lines, 1):
        if n > fenced_until:
            fenced_until = fences.get(n - 1, n - 1)
        if n <= fenced_until:
            continue
        key = line.partition(":")[0]
        if current is None and ":" in line and key in headers:
            if key in headers[:header_index]:
                problems.add(n, f"{key} duplicate")
            elif key != headers[header_index]:
                problems.add(n, headers[header_index])
            header_index = max(header_index, headers.index(key) + 1)
            value = line[len(key) + 2:] if line.startswith(key + ": ") else ""
            if key == "Status":
                base, *receipts = value.split(" | ")
                if (not any(re.fullmatch(pattern, base) for pattern in STATUSES)
                        or not all(re.fullmatch(r"[^:|]+: \S.*", r) for r in receipts)):
                    problems.add(n, key)
            elif key == "Source narrative":
                m = re.fullmatch(r"(\S(?:.*\S)?) ([a-fA-F0-9]{64})", value)
                if not m:
                    problems.add(n, key)
                else:
                    source = m[1]
                    if companion and companion[1] != m[2].lower():
                        problems.add(n, "narrative sha256")
            elif value not in (("light", "full") if key == "Depth" else ("cycles", "modelrouter", "repo")):
                problems.add(n, key)
        elif (heading := HEADING.match(line)) and heading[1] == "##":
            if header_index < len(headers):
                problems.add(n, headers[header_index])
            name = heading[2]
            if section_index >= len(SECTIONS) or name != SECTIONS[section_index]:
                field = SECTIONS[section_index] if section_index < len(SECTIONS) else "unexpected"
                problems.add(n, f"section {field} line {n}")
            boundaries[current] = n
            current = name
            section_index += 1
        elif current in sections:
            sections[current].append((n, line))
    end = len(lines) + 1
    if header_index < len(headers):
        problems.add(end, headers[header_index])
    if section_index < len(SECTIONS):
        problems.add(end, "section " + SECTIONS[section_index])
    limit = len(companion[0]) if companion else LIMIT + 1
    intervals = list(units(companion[0])) if companion else []
    ids, ranges, refs = clauses(sections["Clauses"], source, limit, problems)
    entries = decisions(sections["Open decisions"], boundaries.get("Open decisions", end), problems)
    for n, ident, decision in refs:
        if decision not in entries:
            problems.add(n, f"{ident} Source: decision")
    explained = traceability(sections["Traceability"], boundaries.get("Traceability", end),
                            intervals, limit, problems)
    uncovered = 0
    for (first, last), covered, reason in zip(intervals, covered_units(intervals, ranges),
                                             covered_units(intervals, explained)):
        if not covered:
            if not reason:
                problems.add(end + 1, f"uncovered: {first}-{last}")
                break
            uncovered += 1
    return ids, problems.first, f"SPEC ok clauses={sum(ids.values())} decisions={len(entries)} uncovered={uncovered}"


def plan(lines, name, spec_name, digest, ids):
    fences = fence_ranges(lines)
    cited, deferred = set(), set()
    preamble, seen, phase = True, False, False
    i = 0
    while i < len(lines):
        end = fences.get(i, i)
        if end > i:
            i = end
            continue
        line = lines[i]
        i += 1
        h = HEADING.match(line)
        if h and h[1] == "##":
            preamble = False
            if not seen:
                return "FAIL Spec: missing"
        if line.startswith("Spec:") and preamble:
            if seen:
                return "FAIL Spec: duplicate"
            seen = True
            m = re.fullmatch(r"Spec: (.+) ([0-9a-fA-F]{12})", line)
            if not m or m[2].lower() != digest[:12]:
                return "FAIL Spec: sha256"
            if not any(os.path.abspath(parent / m[1]) == os.path.abspath(spec_name)
                       for parent in (Path.cwd(), *Path(os.path.abspath(name)).parents)):
                return "FAIL Spec: path"
        if h and len(h[1]) <= 3:
            phase = h[1] == "###" and bool(re.match(r"Phase\s+\S", h[2] or ""))
        if "Deferred:" in line and ID.search(line):
            m = re.fullmatch(r"[ \t]*(?:(?:[-+*]|[0-9]+[.)])[ \t]+)?Deferred: (S-[0-9]+) — (\S.*)", line)
            if not m:
                return f"FAIL Deferred line {i}"
            targets, group, other = [m[1]], deferred, cited
        elif phase:
            targets, group, other = ID.findall(line), cited, deferred
        else:
            continue
        for ident in targets:
            if ident not in ids:
                return f"FAIL unknown: {ident}"
            if not ids[ident]:
                return f"FAIL retired: {ident}"
            if ident in other:
                return f"FAIL cited and deferred: {ident}"
            group.add(ident)
    if not seen:
        return "FAIL Spec: missing"
    missing = [ident for ident, live in ids.items() if live and ident not in cited and ident not in deferred]
    if missing:
        return "FAIL uncited: " + ",".join(missing)
    return f"SPEC-PLAN ok cited={len(cited)} deferred={len(deferred)}"


def main(args):
    if len(args) != 3 or args[1] not in ("--narrative", "--plan"):
        print("ERROR arguments", file=sys.stderr)
        return 2
    name, mode, other = args
    try:
        lines, digest = read_file(name)
    except (OSError, ValueError):
        print("ERROR spec", file=sys.stderr)
        return 2
    try:
        companion = read_file(other)
    except (OSError, ValueError):
        print("ERROR " + mode[2:], file=sys.stderr)
        return 2
    ids, error, result = spec(lines, companion if mode == "--narrative" else None)
    if error:
        result = "FAIL " + error[1]
    elif mode == "--plan":
        result = plan(companion[0], other, name, digest, ids)
    if len(result) > 159:
        prefix = result[:156]
        if result.startswith("FAIL uncited: ") and "," in prefix:
            prefix = prefix.rsplit(",", 1)[0] + ","
        result = prefix + "…"
    sys.stdout.buffer.write((result + "\n").encode("utf-8"))
    return int(result.startswith("FAIL "))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
