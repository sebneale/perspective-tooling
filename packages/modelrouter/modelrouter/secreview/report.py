"""Local Markdown rendering for a settled review."""

import re
from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal

from .gate import PRICES, PRICES_AS_OF
from .hiding import Hider
from .model import Finding, Outcome, Transmission
from .remit import REMIT_VERSION, SEVERITIES

REASONS = {
    "argument": "An argument was invalid.",
    "data-class": "The data class was refused.",
    "output-place": "The output location was refused.",
    "repository-path": "The repository path was refused.",
    "commit": "A commit could not be resolved.",
    "empty-change": "The commits have no differences.",
    "repository": "The repository could not be read within the safeguards.",
    "ignore-rules": "The ignore rules could not be checked.",
    "declaration": "The required declaration was missing or invalid.",
    "nothing-eligible": "No changed file was eligible for review.",
    "key": "The API key was unavailable.",
    "no-output-maximum": "The request lacked an output maximum.",
    "price": "The price or token allowance was unavailable.",
    "approval": "The required approval was unavailable.",
    "call-limit": "Another call would exceed the call limit.",
    "cost-limit": "Another call would exceed the cost limit.",
    "usage-missing": "Missing usage prevented another call.",
    "call-failed": "A call failed.",
    "timeout": "A call timed out.",
    "refusal": "The reviewer refused the request.",
    "cut-off": "The reviewer stopped early.",
    "unreadable-answer": "The answer could not be read.",
    "early-answer": "The reviewer answered before receiving the whole eligible change.",
    "input-overcount": "Reported input exceeded the calculated maximum.",
    "interrupted": "The review was interrupted.",
    "internal": "An internal error stopped the review.",
}


def _escape(match: re.Match[str]) -> str:
    return f"\\u{ord(match[0]):04x}"


def show_path(path: str, hider: Hider) -> str:
    text = hider.hide(path).text.replace("\\", "\\\\")
    text = text.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", _escape, text)


def _span(value: str, hider: Hider) -> str:
    text = show_path(value, hider)
    width = max(map(len, re.findall(r"`+", text)), default=0) + 1
    fence = "`" * width
    if text.startswith(("`", " ")) or text.endswith(("`", " ")):
        text = f" {text} "
    return fence + text + fence


def _model(name: str, hider: Hider) -> str:
    return name if name in PRICES else _span(name, hider)


def _block(label: str, value: str, hider: Hider) -> list[str]:
    text = hider.hide(value).text.replace("\r\n", "\n")
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]", _escape, text)
    return [label, "", *("    " + line for line in text.split("\n")), ""]


def omissions(outcome: Outcome) -> Iterator[tuple[str, bool, tuple[str, ...]]]:
    if outcome.classification:
        for state in outcome.classification.paths.values():
            if state.changed:
                if state.held:
                    yield state.path, True, state.held
                elif state.unreadable:
                    yield state.path, True, (state.unreadable,)
            elif "key-in-path" in state.held:
                yield state.path, False, state.held


def usage(calls: tuple[Transmission, ...]) -> tuple[dict[str, int | None], str | None]:
    tokens: dict[str, int | None] = {}
    for name in ("input", "output", "cache_creation", "cache_read"):
        total = 0
        for call in calls:
            count = call.tokens.get(name)
            if count is None:
                tokens[name] = None
                break
            total += count
        else:
            tokens[name] = total
    cost = Decimal(0)
    for call in calls:
        if call.cost_usd is None:
            return tokens, None
        cost += call.cost_usd
    return tokens, format(cost, "f")


def models(outcome: Outcome, compared: bool) -> list[str | None]:
    config = outcome.config
    if not config:
        return []
    names = [config.model]
    if config.takeover_model:
        names.append(config.takeover_model)
    return [name if compared or name in PRICES else None for name in names]


def limits(outcome: Outcome, compared: bool) -> tuple[str | None, int | None]:
    config = outcome.config
    if not config:
        return None, None
    return (format(config.max_cost, "f") if compared or config.cost_defaulted else None,
            config.max_calls if compared or config.calls_defaulted else None)


def _finding(f: Finding, hider: Hider) -> list[str]:
    end = f"-{f.end_line}" if f.end_line else ""
    lines = ["", f"Place: {_span(f.path, hider)}:{f.line}{end}", f"Area: {f.area}", f"Severity: {f.severity}"]
    if f.cwe:
        lines.append(f"CWE: {f.cwe}")
    return [*lines, *_block("Exploit:", f.exploit, hider), *_block("Evidence:", f.evidence, hider),
            *_block("Fix:", f.fix, hider)]


def _findings(o: Outcome, hider: Hider) -> list[str]:
    lines = ["", "## Findings"]
    final = o.answer if o.result == "reviewed" else None
    if final:
        for f in sorted(final.findings, key=lambda f: (SEVERITIES.index(f.severity), f.path, f.line)):
            lines.extend(_finding(f, hider))
        if not (final.findings or o.earlier or o.places):
            lines.append("No findings.")
            for area, statement in final.areas:
                if statement == "not examined":
                    lines.append(f"Not examined: {area}")
    earlier = [e for e in o.earlier if not final or not e.confirmed]
    early = o.answer.findings if not final and o.answer else ()
    if earlier or early:
        lines.extend(["", "## Findings not confirmed by the final answer" if final else "## Incomplete findings"])
        for e in earlier:
            lines.append(f"{e.number} ({_model(e.model, hider)})")
            lines.extend(_finding(e.finding, hider))
        for f in early:
            lines.extend(_finding(f, hider))
    if o.places:
        lines.extend(["", "## Possible keys"])
        for p in o.places:
            lines.append(f"- {_span(p.path, hider)} at {_span(p.commit, hider)}, line {p.line} ({p.kind})")
    if final:
        lines.extend(["", "## Areas", "This is the reviewer's own account."])
        for area, statement in final.areas:
            lines.append(f"- {area}: {statement}")
            if statement != "examined" and any(f.area == area for f in final.findings):
                lines.append("The statement does not fit a finding.")
    return lines


def _coverage(o: Outcome, hider: Hider) -> list[str]:
    lines = ["", "## Not reviewed"]

    def paragraph(text: str) -> None:
        if lines[-1].startswith("- "):
            lines.append("")
        lines.append(text)

    unchanged = []
    for path, changed, reasons in omissions(o):
        name = _span(path, hider)
        if changed:
            lines.append(f"- {name}: {', '.join(reasons)}")
        else:
            unchanged.append(f"- {name}")
    covered = set()
    reviewer = (o.answering_model or o.transmissions[-1].model) if o.transmissions else None
    for c in o.coverage:
        relevant = c.model == reviewer
        if relevant:
            covered.add(c.path)
        name = _span(c.path, hider)
        model = _model(c.model, hider)
        for part in range(1, c.total + 1):
            if part in c.received:
                continue
            if part in c.unknown:
                state = "delivery unknown"
            elif relevant:
                state = "outstanding"
            else:
                continue
            lines.append(f"- {name}: part {part} of {c.total} ({model}, {state})")
    if o.classification:
        for entry in o.classification.paths.values():
            if entry.changed and not entry.held and not entry.unreadable and entry.path not in covered:
                lines.append(f"- {_span(entry.path, hider)}: not sent")
    if unchanged:
        paragraph("These unchanged files were not available to the reviewer "
                  "because their path holds a possible key.")
        lines.extend(unchanged)
    lines.extend(["", "## Context files"])
    confirmed = {(d.path, d.model) for d in o.context if d.state == "confirmed"}
    unknown = {(d.path, d.model) for d in o.context} - confirmed
    lines.extend(f"- {_span(p, hider)} ({_model(m, hider)})" for p, m in sorted(confirmed))
    if unknown:
        paragraph("It is not known whether these files reached the reviewer.")
        lines.extend(f"- {_span(p, hider)} ({_model(m, hider)})" for p, m in sorted(unknown))
    if o.classification:
        count = sum(not s.changed for s in o.classification.paths.values())
        paragraph(f"Other unchanged files in head: {count - len({d.path for d in o.context})}")
    return lines


def shown(outcome: Outcome, compared: bool) -> Outcome:
    if compared:
        return outcome
    if outcome.transmissions:
        raise ValueError("a call was made before the comparison")
    return replace(outcome, classification=None, coverage=(), context=(), places=(), earlier=(), answer=None)


def render_report(outcome: Outcome, hider: Hider, *, compared: bool) -> str:
    """Before key comparison (compared=False), omit Git and reviewer text and reject any transmissions."""
    o = shown(outcome, compared)
    config = o.config
    visible = config if compared else None
    lines = ["# Security review", f"Result: {o.result.replace('-', ' ')}"]
    lines.extend(f"Reason: {REASONS[r]}" for r in o.reasons)
    if visible and o.failure_text:
        lines.extend(_block("Details:", o.failure_text, hider))
    names = [_model(m, hider) if m else "not shown" for m in models(o, compared)]
    lines.extend(["", "## Change", "Repository: " + (_span(str(visible.repo), hider) if visible else "not shown"),
                  "Base: " + (_span(visible.base, hider) if visible else "not shown"),
                  "Head: " + (_span(visible.head, hider) if visible else "not shown"),
                  "Models: " + (", ".join(names) or "not shown"),
                  "Takeover: " + (f"after call {o.takeover_after}" if o.takeover_after else "none"),
                  f"Remit version: {REMIT_VERSION}", "", "## Warnings",
                  "Text in code can cause wrong or missing findings, more reading and cost within the limits, "
                  "or an unfinished review. A report without findings gives no proof of safe code."])
    if u := o.uncommitted:
        for label, flag in (("staged", u.staged), ("unstaged", u.unstaged), ("untracked", u.untracked)):
            if flag == "yes":
                lines.append(f"The review excluded {label} changes.")
        if u.unstaged == "yes":
            lines.append("Line-ending conversion or filters can make an unchanged file "
                         "appear to have unstaged changes.")
        if "unknown" in (u.staged, u.unstaged, u.untracked):
            lines.append("The check for uncommitted changes is not complete. The review covers committed content only.")
    if o.places or any("key-in-path" in reasons for _, _, reasons in omissions(o)):
        lines.append("Possible keys were hidden. Change these keys.")
    if o.input_overcount:
        lines.append(REASONS["input-overcount"])
    if any(t.cost_usd is None for t in o.transmissions):
        lines.append("Usage is incomplete. The total cost is unknown.")
    if any(t.stop_reason == "refusal" for t in o.transmissions):
        lines.append("The calculation counts every refusal as billed. The actual bill can be lower.")
    lines.extend(_findings(o, hider))
    lines.extend(_coverage(o, hider))
    cost, calls = limits(o, compared)
    lines.extend(["", "## Cost and calls", f"Calls: {len(o.transmissions)}",
                  f"Call limit: {calls if calls is not None else 'not shown'}",
                  f"Cost limit (USD): {cost or 'not shown'}", f"Prices as of: {PRICES_AS_OF}"])
    if not o.transmissions:
        lines.extend(["Tokens: 0", "Cost (USD): 0"])
    for model in dict.fromkeys(t.model for t in o.transmissions):
        group = tuple(t for t in o.transmissions if t.model == model)
        tokens, amount = usage(group)
        lines.append(f"Model: {_model(model, hider)} (calls: {len(group)})")
        for name, count in tokens.items():
            lines.append(f"{name}: {count if count is not None else 'unknown'}")
        lines.append(f"Cost (USD): {amount or 'unknown'}")
    lines.append("The limit is a calculation. The bill can differ.")
    return "\n".join(lines) + "\n"
