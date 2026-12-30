"""Exercise the public wrapper, including its exact byte and exit contract."""
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path.cwd()
TEMPLATE = (ROOT / "spec-template.md").read_text()
NARRATIVE = (ROOT / "fixtures/example narrative.md").read_bytes()
PLAN = (ROOT / "fixtures/example-plan.md").read_text()
OK = "SPEC ok clauses=1 decisions=0 uncovered=1"
PLAN_OK = "SPEC-PLAN ok cited=1 deferred=0"
CLAUSE = TEMPLATE.split("## Clauses\n\n")[1].split("\n\n")[0]
PATH = "fixtures/example narrative.md"
SOURCE = "Source: " + PATH + ":3-3"
ACCEPT = CLAUSE.splitlines()[1]
STATUS = TEMPLATE.splitlines()[2]
COUNT = 0


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check(args, expected, code=None, env=None, stderr=b""):
    global COUNT
    code = (1 if expected.startswith("FAIL") else 0) if code is None else code
    want = (expected + "\n").encode() if expected else b""
    result = subprocess.run([ROOT / "spec_check.sh", *args], capture_output=True, env=env)
    assert len(want) <= 160 and (result.returncode, result.stdout, result.stderr) == (code, want, stderr), (
        COUNT + 1, expected, result.returncode, result.stdout[:160], result.stderr[:160])
    COUNT += 1


def run():
    spec = Path("spec file.md")
    narrative = Path("input file.md")
    plan = Path("plan file.md")
    args = [spec, "--narrative", narrative]
    plan_args = [spec, "--plan", plan]

    def narrative_case(content=TEMPLATE, expected=OK, data=NARRATIVE):
        spec.write_bytes(content.encode())
        narrative.write_bytes(data)
        check(args, expected)

    def change(old, new, expected):
        assert old in TEMPLATE
        narrative_case(TEMPLATE.replace(old, new, 1), expected)

    def plan_case(content, expected, source=TEMPLATE):
        spec.write_bytes(source.encode())
        plan.write_bytes(content.replace("@hash", digest(spec.read_bytes())[:12]).encode())
        check(plan_args, expected)

    check([ROOT / "spec-template.md", "--narrative", ROOT / PATH], OK)
    check([ROOT / "spec-template.md", "--plan", ROOT / "fixtures/example-plan.md"], PLAN_OK)
    narrative_case()
    for line in (STATUS, *TEMPLATE.splitlines()[3:6]):
        field = line.split(":")[0]
        change(line, "", "FAIL " + field)
        change(line, line + "\n" + line, "FAIL " + field + " duplicate")
    change("Depth: light\nDeliverable: repo", "Deliverable: repo\nDepth: light", "FAIL Depth")
    for old, new, err in (("cycle-spec", "cycle-plan", "Status"), ("Depth: light", "Depth: wide", "Depth"),
                          ("Deliverable: repo", "Deliverable: x", "Deliverable"),
                          (digest(NARRATIVE), "abc", "Source narrative")):
        change(old, new, "FAIL " + err)
    change("Depth: light", "Depth: full", OK)
    for value in ("cycles", "modelrouter"):
        change("Deliverable: repo", "Deliverable: " + value, OK)
    change(digest(NARRATIVE), digest(NARRATIVE).upper(), OK)
    narrative_case(TEMPLATE.split("## Review and adjudication")[0], "FAIL section Review and adjudication")
    change("## Clauses", "## Open decisions", f"FAIL section Clauses line {TEMPLATE.splitlines().index('## Clauses') + 1}")
    for status in ("reviewed (cycle-spec: 2 rounds, 1/2 sustained); revision 2, awaiting Alex",
                   "unconverged after 2 rounds (cycle-spec); outstanding: F2.1; revision 2, awaiting Alex",
                   "UNREVIEWED (cycle-spec: unavailable); revision 1, awaiting Alex"):
        change(STATUS, "Status: OPEN — " + status, OK)
    change(STATUS, "Status: CLOSED — accepted by Alex (merge 1); was: OPEN — reviewed "
           "(cycle-spec: 2 rounds, 1/2 sustained); revision 2, awaiting Alex", OK)
    for heading in [s for s in TEMPLATE.splitlines() if s.startswith("## ")]:
        n = TEMPLATE.splitlines().index(heading) + 1
        change(heading, "## Extra", f"FAIL section {heading[3:]} line {n}")
        change(heading, heading + "\n" + heading,
               "FAIL section " + (next((s[3:] for s in TEMPLATE.splitlines()[n:] if s.startswith("## ")),
                                        "unexpected")) + f" line {n + 1}")
    change(CLAUSE, CLAUSE + "\n\n" + CLAUSE, "FAIL S-1 duplicate")
    change("S-1", "S-2", "FAIL S-2 sequence")
    for old, new in (("[receipts]", "[]"), ("[receipts]", "[ ]"), ("WHEN", "IF"),
                     ("an order finishes,", ","), ("THE SYSTEM SHALL", "SHALL"),
                     ("display a receipt.", "."), ("a receipt.", "a receipt")):
        change(old, new, "FAIL S-1 clause")
    clause_line = TEMPLATE.splitlines().index(CLAUSE.splitlines()[0]) + 1
    change(CLAUSE, CLAUSE + "\n" + CLAUSE.replace("S-1", "S-3"), "FAIL S-3 sequence")
    change(CLAUSE, CLAUSE.replace("S-1", "S-2") + "\n" + CLAUSE, "FAIL S-2 sequence")
    for prefix in ("- ", "1. ", "#### ", "> "):
        for ident in ("S-3", "**S-3**"):
            change(CLAUSE, CLAUSE + "\n" + prefix + ident, f"FAIL line {clause_line + 3} clause")
    for prefix in ("  ", "- ", "1. ", "#### ", "> "):
        for field in (SOURCE, ACCEPT):
            change(CLAUSE, prefix + field + "\n" + CLAUSE, f"FAIL line {clause_line} clause field")
    change(CLAUSE, "#### Receipts for S-1\nIntroduction to S-1.\n\n" + CLAUSE, OK)
    change("## Definitions", "## Definitions\nDepth: informal", OK)
    for suffix in ("revision 2, awaiting second opinion",
                   "revision 2, rewritten around the sustained round-3 findings, awaiting second opinion"):
        change(STATUS, STATUS.split(";")[0] + "; " + suffix, OK)
    change(STATUS, "Status: OPEN — revised, unreviewed since revision 2 (cycle-spec); revision 3, awaiting Alex", OK)
    change("**S-1**", "**S-x**", f"FAIL line {clause_line} clause")
    for field in (ACCEPT, SOURCE):
        for replacement in ("", field.split(":")[0] + ":"):
            change(field, replacement, "FAIL S-1 " + field.split(":")[0] + ": missing")
        change(field, field + "\n" + field, "FAIL S-1 " + field.split(":")[0] + ": duplicate")
    for bad in (":0-3", ":3-2", ":3-6", ":3", ":3-X"):
        change(SOURCE, "Source: " + PATH + bad, "FAIL S-1 Source")
    change(SOURCE, SOURCE.replace("example", "other"), "FAIL S-1 Source")
    change(SOURCE, SOURCE + "; decision D-ui-1", "FAIL S-1 Source: decision")
    change(SOURCE, SOURCE + ";" + SOURCE[8:], "FAIL S-1 Source")
    ruled = "D-ui-1 — Ratified by Alex in addendum 2."
    narrative_case(TEMPLATE.replace("none", ruled).replace(SOURCE, SOURCE + "; decision D-ui-1"),
                   "SPEC ok clauses=1 decisions=1 uncovered=1")
    provisional = """D-ui-1 — PROVISIONAL (recommended default adopted 2026-12-20; owner Alex)
Question: Which colour?
Why it arose: The narrative leaves colour open.
Options: (a) blue (b) red
Adopted: (a) — Blue is already available.
The plan under this default: Use blue.
If you choose otherwise: Update the colour.
Cost to change later: CHEAP — Update a single value."""
    change("none", provisional, "SPEC ok clauses=1 decisions=1 uncovered=1")
    n = TEMPLATE.splitlines().index("none") + 1
    for i, part in enumerate(provisional.splitlines()):
        if i:
            change("none", provisional.replace(part, part.split(":")[0] + ":"), f"FAIL Open decisions line {n + i}")
    change("none", provisional.replace("; owner Alex", ""), f"FAIL Open decisions line {n}")
    change("none", provisional.replace("CHEAP", "unknown"), f"FAIL Open decisions line {n + 7}")
    change("**S-1** [", "**S-1**\n [", OK)
    change(STATUS, STATUS + " | execution: recorded", OK)
    change(STATUS, STATUS + " | invalid", "FAIL Status")
    change("none", "D-ui-1 invalid", f"FAIL Open decisions line {TEMPLATE.splitlines().index('none') + 1}")
    change("none", "", f"FAIL Open decisions")
    change("none", ruled + "\n" + ruled, f"FAIL Open decisions duplicate line {TEMPLATE.splitlines().index('none') + 2}")
    change(ACCEPT, ACCEPT.replace(" observe", "\n observe"), OK)
    change("WHEN an order", "WHEN\n an order", OK)
    change(SOURCE, SOURCE.replace(" narrative", "\n narrative"), OK)
    change(CLAUSE, "### Receipts\n\nVisibility requirements.\n\n" + CLAUSE, OK)
    retired = "**S-2** RETIRED 2026-12-20 by item 1"
    change(CLAUSE, CLAUSE + "\n" + retired, OK)
    change(CLAUSE, CLAUSE + "\n" + retired + "\n" + CLAUSE.replace("S-1", "S-3"),
           "SPEC ok clauses=2 decisions=0 uncovered=1")
    for orphan in (ACCEPT, SOURCE):
        change(CLAUSE, CLAUSE + "\n" + retired + "\n" + orphan, f"FAIL line {clause_line + 4} clause field")
    for invalid in (retired.replace("12-20", "02-30"), retired.replace(" by item 1", ""),
                    retired.replace("by item 1", "by ")):
        change(CLAUSE, CLAUSE + "\n" + invalid, "FAIL S-2 RETIRED")
    narrative_case(TEMPLATE, "FAIL narrative sha256", NARRATIVE + b"!")
    explanation = "- 5-5: Receipt colour is outside this commission."
    change(explanation, "none", "FAIL uncovered: 5-5")
    change("### Not specified", "### Elsewhere", "FAIL Not specified missing")
    change(explanation, "", "FAIL Not specified missing")
    for bad in ("- 5-5:", "- 1-2: heading", "- 6-6: past end", "- 5-3: reversed", "- 0-1: zero"):
        change(explanation, bad, f"FAIL Not specified line {TEMPLATE.splitlines().index(explanation) + 1}")
    data = ("# Title\n\nParagraph\ncontinues\n- first\n  continuation\n1. second\n"
            "---\n\n| head |\n| :---: |\n| row |\n| next |\n~~~sh\n## body\n~~~\n").encode()
    spans = [(3, 4), (5, 6), (7, 7), (12, 12), (13, 13), (14, 16)]
    reasons = [f"- {b}-{b}: context" for _, b in spans]
    base = TEMPLATE.replace(digest(NARRATIVE), digest(data)).replace("none", ruled).replace(SOURCE, "Source: decision D-ui-1")
    for omit in [None, *range(len(spans))]:
        content = base.replace(explanation, "\n".join(s for j, s in enumerate(reasons) if j != omit))
        expected = "SPEC ok clauses=1 decisions=1 uncovered=6" if omit is None else "FAIL uncovered: %d-%d" % spans[omit]
        narrative_case(content, expected, data)
    for passage, span in ((b"> quoted\n---", "7-7"), (b"> quoted\n===", "7-7"), (b"first\nsecond\n---", "7-8"), (b"first\nsecond\n===", "7-8"),
                          (b"| requirement | extra |\n|---|", "7-8"),
                          (b"###missing space and more text", "7-7"),
                          (b"```\nstill code", "7-8")):
        data = NARRATIVE + b"\n" + passage
        narrative_case(TEMPLATE.replace(digest(NARRATIVE), digest(data)), "FAIL uncovered: " + span, data)
    for passage, covered, missing in (
        (b"> - first\n> - second", 7, "8-8"),
        (b"> first\n>\n> second", 7, "9-9"),
        (b"> | head |\n> |---|\n> | row |", None, "9-9"),
        (b"paragraph\n> quote", 7, "8-8"),
        (b"- outer\n  > > first\n  > >\n  > > second", 9, "10-10"),
    ):
        data = NARRATIVE + b"\n" + passage
        content = TEMPLATE.replace(digest(NARRATIVE), digest(data))
        if covered is not None:
            content = content.replace(SOURCE, SOURCE + f"; {PATH}:7-{covered}")
        narrative_case(content, "FAIL uncovered: " + missing, data)
    data = NARRATIVE + b"\n```\nx\n```\nrequired"
    content = TEMPLATE.replace(digest(NARRATIVE), digest(data)).replace(SOURCE, SOURCE + "; " + PATH + ":7-7")
    narrative_case(content, "FAIL uncovered: 10-10", data)
    fenced = "\n~~~~\nStatus: invalid\n## Extra\n**S-x**\nAcceptance: stray\nSource: stray\nD-bad\n### Not specified\n- invalid\n~~~~"
    for anchor in (CLAUSE, ACCEPT, "none", explanation):
        change(anchor, anchor + fenced, OK)
    mixed = b"Title\n=====\n\n- list item\n\n  longer explanation\n\n---\n"
    content = TEMPLATE.replace(digest(NARRATIVE), digest(mixed)).replace(":3-3", ":6-6").replace(explanation, "none")
    narrative_case(content, "SPEC ok clauses=1 decisions=0 uncovered=0", mixed)
    change(explanation, explanation + "\nnone", f"FAIL Not specified line {TEMPLATE.splitlines().index(explanation) + 2}")
    change(explanation, "- 3-3: Also covered.\n" + explanation, OK)
    change("### Not specified", "### Not specified\n### Not specified", "FAIL Not specified duplicate")
    # A missing forward reference precedes the malformed next clause.
    both = TEMPLATE.replace(CLAUSE, CLAUSE.replace(SOURCE, "Source: decision D-other-1") + "\n" + retired.replace("S-2", "S-7"))
    narrative_case(both, "FAIL S-1 Source: decision")
    data = NARRATIVE.replace(b"\n", b"\r\n")
    narrative_case(TEMPLATE.replace(digest(NARRATIVE), digest(data)).replace("\n", "\r\n"), OK, data)
    header = "Spec: spec file.md @hash\n"
    phase = "## Work\n### Phase 1\n"
    criterion = phase + "#### Acceptance criteria\nDisplay receipts (S-1, S-2).\n"
    original = TEMPLATE.replace(CLAUSE, CLAUSE + "\n\n" + CLAUSE.replace("S-1", "S-2"))
    two_live = "SPEC ok clauses=2 decisions=0 uncovered=1"
    two_cited = "SPEC-PLAN ok cited=2 deferred=0"
    narrative_case(original, two_live)
    plan_case(header + criterion, two_cited, original)
    old_header = header.replace("@hash", digest(spec.read_bytes())[:12])

    changed = CLAUSE.replace("display a receipt", "display an itemized receipt").replace(
        "observe the receipt", "observe the receipt's line items")
    added = CLAUSE.replace("S-1", "S-3").replace("display a receipt", "display a receipt number").replace(
        "observe the receipt", "observe the receipt number")
    patched = TEMPLATE.replace(CLAUSE, "\n\n".join((changed, retired, added)))
    updated_criterion = criterion.replace("S-2", "S-3")
    narrative_case(patched, two_live)
    plan_case(old_header + updated_criterion, "FAIL Spec: sha256", patched)
    plan_case(header + criterion, "FAIL retired: S-2", patched)
    plan_case(header + criterion.replace(", S-2", ""), "FAIL uncited: S-3", patched)
    plan_case(header + updated_criterion, two_cited, patched)
    second_phase = "### Phase 2\n#### Acceptance criteria\nVerify receipts (S-2).\n"
    plan_case(header + criterion + second_phase, two_cited, original)
    plan_case(header + updated_criterion + second_phase, "FAIL retired: S-2", patched)
    plan_case(header + updated_criterion + second_phase.replace("S-2", "S-3"), two_cited, patched)
    plan_case("Spec: none — covered-by S-1\n" + criterion, "FAIL Spec: sha256", patched)

    plan_case("# Legacy plan\nStatus: reviewed\nResearch: none\n\n" + phase +
              "#### Acceptance criteria\nDisplay receipts.\n", "FAIL Spec: missing")
    plan_case(header + phase + "S-1\n", PLAN_OK)
    plan_case(header + phase + "Deferred: other work\nS-1", PLAN_OK)
    for lead, indent in (("> ", "> "), ("- outer\n  - inner\n    ", "    ")):
        block = lead + "```\n" + indent + "S-99\n" + indent + "Deferred: S-1 — later\n" + indent + "```"
        plan_case(header + phase + block + "\nS-1", PLAN_OK)
        change(CLAUSE, block.replace("S-99", "## Bad") + "\n" + CLAUSE, OK)
        data = NARRATIVE + b"\n" + block.encode() + b"\nafter"
        last = len(data.splitlines())
        content = TEMPLATE.replace(digest(NARRATIVE), digest(data)).replace(SOURCE, SOURCE + "; " + PATH + f":7-{last-3}")
        narrative_case(content, f"FAIL uncovered: {last}-{last}", data)
    for series in ("S-1\n#### Checks\nS-1", "#### Checks\nS-1"):
        plan_case(header + phase + series, PLAN_OK)
    for body in ("", "## Work\n" + header, "```\n" + header + "```\n"):
        plan_case(body, "FAIL Spec: missing")
    plan_case(header.replace("@hash", "000000000000"), "FAIL Spec: sha256")
    plan_case(header.replace("spec file", "wrong"), "FAIL Spec: path")
    plan_case(header + header, "FAIL Spec: duplicate")
    for body in ("S-1\n" + phase, phase + "### Other\nS-1", phase + "## Other\nS-1",
                 phase + "# Other\nS-1", phase + "XS-1 S-1x", phase + "````\n```\nS-1\n````"):
        plan_case(header + body, "FAIL uncited: S-1")
    plan_case(header + phase + "S-12", "FAIL unknown: S-12")
    for prefix in (phase, ""):
        plan_case(header + prefix + "Deferred: S-1 — later", "SPEC-PLAN ok cited=0 deferred=1")
    plan_case(header + phase + "Deferred: S-2 — later", "FAIL unknown: S-2")
    plan_case(header + phase + "Deferred: S-1 — ", "FAIL Deferred line 4")
    for prefix, line in ((phase, 4), ("", 2)):
        plan_case(header + prefix + "  - Deferred: S-1 — later", "SPEC-PLAN ok cited=0 deferred=1")
        plan_case(header + prefix + "text Deferred: S-1 — later", f"FAIL Deferred line {line}")
    for body in ("S-1\nDeferred: S-1 — later", "Deferred: S-1 — later\nS-1"):
        plan_case(header + phase + body, "FAIL cited and deferred: S-1")
    for body in ("S-2", "Deferred: S-2 — later"):
        plan_case(header + phase + body, "FAIL retired: S-2", TEMPLATE.replace(CLAUSE, CLAUSE + "\n" + retired))
    large = TEMPLATE.replace(CLAUSE, "\n\n".join(CLAUSE.replace("S-1", f"S-{i}") for i in range(1, 10001)))
    narrative_case(large, "SPEC ok clauses=10000 decisions=0 uncovered=1")
    expected = "FAIL uncited: " + ",".join(f"S-{i}" for i in range(1, 31)) + ",…"
    plan_case(header + phase, expected, large)
    plan_case(header + phase + " ".join(f"S-{i}" for i in range(1, 10001)),
              "SPEC-PLAN ok cited=10000 deferred=0", large)
    twelve = TEMPLATE.replace(CLAUSE, "\n\n".join(CLAUSE.replace("S-1", f"S-{i}") for i in range(1, 13)))
    plan_case(header + phase + " ".join(f"S-{i}" for i in range(2, 13)), "FAIL uncited: S-1", twelve)
    huge_id = "S-" + "9" * 10000
    plan_case(header + phase + huge_id, ("FAIL unknown: " + huge_id)[:156] + "…")
    plan_case(header + phase + "S-1", PLAN_OK, TEMPLATE.replace(CLAUSE, CLAUSE + "\n" + retired))
    plan_case(header + phase + "S-1\n~~~~\nDeferred: S-9 — ignored\n~~~~", PLAN_OK)
    narrative_case()
    snapshot = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in Path(".").iterdir()}
    check(args, OK)
    assert snapshot == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in Path(".").iterdir()}
    check([], "", 2, stderr=b"ERROR arguments\n")
    check([spec, "--other", narrative], "", 2, stderr=b"ERROR arguments\n")
    for env_value in ("", "python3", str(ROOT), str(spec.absolute())):
        check(args, "", 2, dict(os.environ, CYCLE_PYTHON=env_value), b"ERROR interpreter\n")
    narrative_case()
    Path("link").symlink_to(spec)
    Path("invalid").write_bytes(b"\xff")
    Path("large").write_bytes(b" " * (4 * 1024 * 1024 + 1))
    Path("dir link").symlink_to(Path.cwd(), target_is_directory=True)
    check([Path("dir link") / spec, "--narrative", narrative], "", 2, stderr=b"ERROR spec\n")
    nested = Path("repository/docs/plans")
    nested.mkdir(parents=True)
    nested_spec = nested.parent / spec
    nested_spec.write_bytes(spec.read_bytes())
    nested_plan = nested / plan
    for reference, expected in (("docs/" + spec.name, PLAN_OK), (str(nested_spec.absolute()), PLAN_OK),
                                (str(spec.absolute()), "FAIL Spec: path")):
        nested_plan.write_text(f"Spec: {reference} {digest(nested_spec.read_bytes())[:12]}\n" + phase + "S-1")
        check([nested_spec, "--plan", nested_plan], expected)
    external = Path("set/review.md")
    external.parent.mkdir()
    external = external.absolute()
    external.write_text(f"Spec: docs/{spec.name} {digest(nested_spec.read_bytes())[:12]}\n" + phase + "S-1")
    previous = Path.cwd()
    os.chdir("repository")
    try:
        check([Path("docs") / spec, "--plan", external], PLAN_OK)
    finally:
        os.chdir(previous)
    exact_limit = NARRATIVE + b" " * (4 * 1024 * 1024 - len(NARRATIVE))
    narrative_case(TEMPLATE.replace(digest(NARRATIVE), digest(exact_limit)), OK, exact_limit)
    narrative_case()
    for bad in ("link", ".", "missing", "invalid", "large"):
        check([bad, "--plan", plan], "", 2, stderr=b"ERROR spec\n")
        check([spec, "--narrative", bad], "", 2, stderr=b"ERROR narrative\n")
        check([spec, "--plan", bad], "", 2, stderr=b"ERROR plan\n")


skills = ROOT.parents[1]
for skill in ("cycle-plan", "cycle-implement", "cycle-review"):
    assert "../cycle-spec/reference/spec-use.md" in (skills / skill / "SKILL.md").read_text()
lifecycle = (skills / "cycle-plan/reference/branch-pr-lifecycle.md").read_text()
merge_rule, = (paragraph for paragraph in lifecycle.split("\n\n") if "merges it by default" in paragraph)
assert "cycle-spec" not in merge_rule

rules = (ROOT / "spec-use.md").read_text()
stops = rules.split("```text\n", 1)[1].split("```", 1)[0].splitlines()
assert stops == ["spec refused: checker failed", "spec refused: narrative unreadable",
                 "spec refused: status is not reviewed", "spec refused: branch or base differs from the spec PR"]
assert "Use the status stop for UNREVIEWED" in rules
assert "with an unmerged PR, continue that branch and PR." in rules
assert "Spec: none — <track-quick|mechanical|covered-by S-<ids>|approver-waived|no-narrative>" in rules
assert [line.split("`")[1] for line in rules.splitlines() if line.startswith("- `")] == [
    "track-quick", "mechanical", "covered-by S-<ids>", "approver-waived", "no-narrative"]
prose = " ".join(rules.split())
for sentence in (
    "Standard without a narrative records the first applicable reason.",
    "no narrative was supplied and none of the preceding reasons applies.",
    "In implementation and review, if a narrative outside the repository is unreadable, record the narrative check "
    "as not run and name the limit in the item record or review.",
    "With a spec path in the header, the plan check must still pass.",
    "An unreadable narrative inside the repository stops implementation or review.",
    "Use the narrative line for an unreadable narrative (including ERROR narrative).",
    "Under `Spec: none — …`, an item or addendum changing a clause runs only the narrative form on the changed spec. There is no digest to refresh and no plan check.",
    "Every spec edit outside an item requires a numbered addendum of <approver>, including acceptance recorded by that addendum.",
    "When the plan names the spec, a clause-changing item or addendum commit updates only the plan’s Spec: digest for the final spec bytes and the S-IDs of clauses it adds or retires wherever the plan names them, including every phase and Deferred: lines.",
    "Run both checker forms on the item patch before acceptance or on the addendum commit, subject to the narrative limit above.",
    "For `PR: pending — <reason>`, continue the recorded spec branch with delivery pending.",
):
    assert sentence in prose, sentence

if not os.environ.get("CYCLE_PYTHON"):
    os.environ["CYCLE_PYTHON"] = sys.executable
with tempfile.TemporaryDirectory() as work:
    os.chdir(work)
    run()
print(f"SPEC CORPUS OK {COUNT} cases")
