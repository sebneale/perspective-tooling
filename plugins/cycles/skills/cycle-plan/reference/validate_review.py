#!/usr/bin/env python3
"""Structural gate for cycle-plan second-opinion reviews.

Usage:
  validate_review.py REVIEW_FILE --round N --mode raw|filed
                     --object LABEL [--object ...] [--prior F1.1,...]
                     [--cite-backing]

Exit 0 iff the review is structurally valid. Prints one PASS/FAIL line
per check and, on success, the new-finding ID list. --prior is omitted
for round 1 and required, duplicate-free, for rounds >= 2 (use the literal none for an empty list). Objects are
declared with repeated --object flags — the literal labels the round
prompt pins — and must form a bijection with the verdict lines: every
label matches exactly one line, every line is matched by exactly one
label. There is no count-only mode.

Input modes are explicit and mutually exclusive: `--mode raw` (the
Step-3 gate on the run's output file (--out)) rejects any verbatim delimiter line;
`--mode filed` (audit revalidation) requires exactly one and parses
only the bytes below it. Auto-detection existed once and allowed a
malformed prefix to be silently discarded — never again.

--cite-backing (versioned strictness; mandatory in the skill's Step-3
gate, absent for the pre-F8.1 historical corpus) additionally requires
every non-CONCUR object reason to cite a current finding ID or a
failed closure ID, checked per objection.

Permanent corpus (run `reference/run_validator_corpus.sh`): thirty
outcomes — PASS for the eight filed round-1..8 audits (--mode filed)
and their eight delimiter-derived raw bodies (--mode raw); FAIL for
the round-2 refusal and the thirteen embedded malformed
constructions.

Enforced document order (an ordered parse, not fragment counting):
  1. rounds >= 2 with open IDs: the closure table — a CLOSURE TABLE title, a
     `| Finding ID |`-style header row and a `|---|` separator, then
     contiguous rows
     `| F<r>.<k> | PRESENT-AND-SOUND|NOT-LANDED|REGRESSED | <evidence> |`
     — all before ANY other content;
  2. the declared object-verdict lines
     `<object> — CONCUR|CONCUR-WITH-CHANGES|OBJECT — <reason>`;
  3. findings in source order F<N>.1..F<N>.n, each heading
     `[**]F<N>.<k> — BLOCKER|MAJOR|MINOR — <section>` followed by
     Claim:, Evidence:, Recommended change: in that order, exactly
     once each, non-empty;
  4. one closing `Overall verdict: ...` as the last non-empty line.
     CONCUR is legal only with zero findings, every closure row
     PRESENT-AND-SOUND and every object verdict CONCUR; otherwise the
     verdict must be CHANGES-REQUIRED or OBJECT.
"""
import argparse
import re
import sys

CLOSURE_ROW = re.compile(
    r"^\|\s*(F\d+\.\d+)\s*\|\s*(PRESENT-AND-SOUND|NOT-LANDED|REGRESSED)\s*\|\s*(.*?)\s*\|?\s*$"
)
TITLE_RE = re.compile(r"^\**\s*CLOSURE TABLE\s*\**\s*$", re.I)
HEADER_RE = re.compile(
    r"^\|\s*Finding ID\s*\|\s*Verdict\s*\|\s*Evidence\s*\|\s*$", re.I)
SEP_RE = re.compile(r"^\|\s*:?-+:?\s*\|\s*:?-+:?\s*\|\s*:?-+:?\s*\|?\s*$")
OBJECT_LINE = re.compile(
    r"^(?P<obj>[^|#].*?\S)\s*[—–]\s*(?P<v>CONCUR-WITH-CHANGES|CONCUR|OBJECT)\s*[—–]\s*(?P<reason>\S.*)$"
)
HEADING = re.compile(
    r"^\**F(\d+)\.(\d+)\s*[—–-]+\s*\(?(BLOCKER|MAJOR|MINOR)\)?\**\s*[—–-]*\s*(?P<rest>.*)$"
)
FIELD = re.compile(
    r"^\**\s*(?P<name>Claim|Evidence|Recommended change)\s*[:*]+\s*(?P<inline>.*)$"
)
OVERALL = re.compile(
    r"^\**\s*(?:Closing\s+)?Overall verdict\s*[:*]*\s*\**\s*"
    r"(CONCUR|CHANGES-REQUIRED|OBJECT)\b[.*\s]*$",
    re.I,
)
FIELD_ORDER = ("Claim", "Evidence", "Recommended change")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("review")
    ap.add_argument("--round", type=int, required=True, dest="round_n")
    ap.add_argument("--mode", choices=("raw", "filed"), required=True)
    ap.add_argument("--object", action="append", required=True,
                    dest="object_labels",
                    help="declared object label (repeat; the literal labels "
                         "the round prompt pins)")
    ap.add_argument("--prior", default="")
    ap.add_argument("--cite-backing", action="store_true",
                    help="require every non-CONCUR object reason to cite a "
                         "current finding ID or a failed closure ID")
    args = ap.parse_args()

    raw = open(args.review, encoding="utf-8").read()
    delim = "--- verbatim second opinion below ---"
    delim_count = raw.count("\n" + delim + "\n") + raw.startswith(delim + "\n")
    ok = True
    errors = []
    if args.mode == "raw" and delim_count != 0:
        print("FAIL  raw mode forbids the verbatim delimiter — found",
              delim_count)
        print("INVALID")
        return 1
    if args.mode == "filed":
        if delim_count != 1:
            print("FAIL  filed mode requires exactly one verbatim delimiter "
                  "— found", delim_count)
            print("INVALID")
            return 1
        raw = (raw.split(delim + "\n", 1)[1] if raw.startswith(delim + "\n")
               else raw.split("\n" + delim + "\n", 1)[1])
    lines = raw.splitlines()

    def check(name, cond, detail=""):
        nonlocal ok
        print(("PASS  " if cond else "FAIL  ") + name
              + (f" — {detail}" if detail else ""))
        ok = ok and cond

    prior = [p.strip() for p in args.prior.split(",") if p.strip()]
    no_open = args.round_n >= 2 and args.prior == "none"
    needs_table = args.round_n >= 2 and not no_open
    if needs_table:
        check("prior ID list supplied", bool(prior))
        check("prior ID list duplicate-free", len(prior) == len(set(prior)))
    elif not no_open:
        check("round 1 takes no --prior", not prior)

    # Ordered parse.
    state = "closure" if needs_table else "objects"
    n_title = n_header = n_sep = 0
    closure = []
    objects = []
    findings = []
    overall = []
    cur = None
    cur_field = None

    def close_field():
        nonlocal cur_field
        cur_field = None

    for i, rawln in enumerate(lines):
        ln = rawln.rstrip()
        if not ln.strip():
            continue
        m_row = CLOSURE_ROW.match(ln)
        m_head = HEADING.match(ln)
        m_over = OVERALL.match(ln.strip())
        m_field = FIELD.match(ln)
        m_obj = OBJECT_LINE.match(ln)

        if m_over:
            overall.append((i, m_over.group(1).upper()))
            close_field()
            state = "done"
            continue

        if state == "closure":
            if TITLE_RE.match(ln):
                n_title += 1
                if n_header or n_sep or closure:
                    errors.append(f"line {i+1}: closure title out of order")
                continue
            if HEADER_RE.match(ln):
                n_header += 1
                if not n_title or n_sep or closure:
                    errors.append(f"line {i+1}: closure header out of order")
                continue
            if SEP_RE.match(ln) and not m_row:
                n_sep += 1
                if not (n_title and n_header) or closure:
                    errors.append(f"line {i+1}: closure separator out of "
                                  f"order")
                continue
            if m_row:
                if not (n_title == 1 and n_header == 1 and n_sep == 1):
                    errors.append(f"line {i+1}: closure row without exactly "
                                  f"one title, header and separator before "
                                  f"it")
                closure.append((m_row.group(1), m_row.group(2),
                                m_row.group(3)))
                continue
            state = "objects"

        if m_row and state != "closure":
            errors.append(f"line {i+1}: closure row outside the leading "
                          f"closure table")
            continue

        if state == "objects":
            if m_head or m_field:
                state = "findings"
            elif m_obj:
                objects.append((m_obj.group("obj"), m_obj.group("v"),
                                m_obj.group("reason")))
                continue
            else:
                errors.append(f"line {i+1}: unexpected content in the "
                              f"object-verdict section: {ln[:60]!r}")
                continue

        if state == "findings":
            if m_head:
                cur = {"round": int(m_head.group(1)),
                       "k": int(m_head.group(2)),
                       "sev": m_head.group(3),
                       "section": m_head.group("rest").strip().strip("*"),
                       "fields": {}, "order": []}
                findings.append(cur)
                close_field()
                continue
            if m_field and cur is not None:
                name = m_field.group("name")
                if name in cur["fields"]:
                    errors.append(f"line {i+1}: duplicate field {name} "
                                  f"in F{cur['round']}.{cur['k']}")
                cur["fields"][name] = m_field.group("inline").strip().strip("*")
                cur["order"].append(name)
                cur_field = name
                continue
            if cur is not None and cur_field is not None:
                if m_obj:
                    errors.append(f"line {i+1}: verdict-form line inside a "
                                  f"finding: {ln[:60]!r}")
                    continue
                if (TITLE_RE.match(ln) or HEADER_RE.match(ln)
                        or SEP_RE.match(ln)):
                    errors.append(f"line {i+1}: closure-table furniture "
                                  f"inside a finding: {ln[:60]!r}")
                    continue
                cur["fields"][cur_field] = (cur["fields"][cur_field] + " "
                                            + ln.strip()).strip()
                continue
            errors.append(f"line {i+1}: prose outside any finding field: "
                          f"{ln[:60]!r}")
            continue

        if state == "done":
            errors.append(f"line {i+1}: content after the overall verdict")

    check("no structural placement errors", not errors,
          "; ".join(errors[:4]))

    if needs_table:
        got = [cid for cid, _, _ in closure]
        check("closure table present and first", bool(closure))
        check("closure table has exactly one title, header and separator",
              n_title == 1 and n_header == 1 and n_sep == 1,
              f"title={n_title} header={n_header} sep={n_sep}")
        check("closure IDs unique", len(got) == len(set(got)))
        check("closure ID set equals prior set", set(got) == set(prior),
              f"missing={sorted(set(prior) - set(got))} "
              f"extra={sorted(set(got) - set(prior))}")
        check("every closure row has evidence",
              all(ev.strip() for _, _, ev in closure))
    elif not no_open:
        check("no closure rows in round 1", not closure)

    # Object bijection.
    labels = args.object_labels
    check("object labels duplicate-free", len(labels) == len(set(labels)))
    matrix = [[lab in obj for obj, _, _ in objects] for lab in labels]
    for li, lab in enumerate(labels):
        deg = sum(matrix[li])
        check(f"object {lab!r} matches exactly one verdict line", deg == 1,
              f"matched {deg}")
    for oi, (obj, _, _) in enumerate(objects):
        deg = sum(matrix[li][oi] for li in range(len(labels)))
        check(f"verdict line {oi+1} ({obj[:40]!r}) matched by exactly one "
              f"label", deg == 1, f"matched by {deg}")
    check("verdict line count equals label count",
          len(objects) == len(labels),
          f"{len(objects)} lines, {len(labels)} labels")
    if len(objects) == len(labels) and all(sum(m) == 1 for m in matrix):
        order = [next(oi for oi in range(len(objects)) if matrix[li][oi])
                 for li in range(len(labels))]
        check("object lines follow the declared label order",
              order == sorted(order), f"line order {order}")
    check("every object line has object and reason",
          all(o.strip() and r.strip() for o, _, r in objects))

    ids = [f["k"] for f in findings]
    check("finding rounds match --round",
          all(f["round"] == args.round_n for f in findings))
    check("findings in source order 1..n",
          ids == list(range(1, len(ids) + 1)), f"got {ids}")
    for f in findings:
        fid = f"F{args.round_n}.{f['k']}"
        check(f"{fid} heading names a section", bool(f["section"]))
        check(f"{fid} fields in order Claim, Evidence, Recommended change",
              f["order"] == list(FIELD_ORDER), f"got {f['order']}")
        for name in FIELD_ORDER:
            check(f"{fid} {name} non-empty",
                  bool(f["fields"].get(name, "").strip()))

    check("exactly one overall verdict line", len(overall) == 1,
          f"found {len(overall)}")
    if len(overall) == 1:
        verdict = overall[0][1]
        clean_closure = all(v == "PRESENT-AND-SOUND" for _, v, _ in closure)
        clean_objects = all(v == "CONCUR" for _, v, _ in objects)
        if verdict == "CONCUR":
            check("CONCUR requires zero findings", not findings)
            check("CONCUR requires every closure row PRESENT-AND-SOUND",
                  clean_closure)
            check("CONCUR requires every object verdict CONCUR",
                  clean_objects)
        else:
            check("non-CONCUR verdict is justified",
                  bool(findings) or not clean_closure or not clean_objects)
        if not clean_objects:
            check("object objection is backed by a finding or a failed "
                  "closure row", bool(findings) or not clean_closure)
        if args.cite_backing:
            valid_ids = {f"F{args.round_n}.{f['k']}" for f in findings}
            valid_ids |= {cid for cid, v, _ in closure
                          if v != "PRESENT-AND-SOUND"}
            for obj, v, reason in objects:
                if v == "CONCUR":
                    continue
                cited = set(re.findall(r"F\d+\.\d+", reason))
                check(f"non-CONCUR object {obj[:30]!r} cites a backing ID",
                      bool(cited & valid_ids),
                      f"cited {sorted(cited)}")

    if ok:
        print("VALID  new-finding IDs: "
              + ",".join(f"F{args.round_n}.{k}" for k in ids))
    else:
        print("INVALID")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
