# Order receipt

Status: OPEN — commissioned by Alex 2026-12-20 (cycle-spec); revision 1, awaiting second opinion
Source narrative: fixtures/example narrative.md 56f63083e6594232f947db5c4947f1afa238c54b3c582985dbfcb2ad2ac8933b
Depth: light
Deliverable: repo

## Plain-English summary

A customer sees a receipt when an order finishes. Replace the example with
the behaviour in the commissioned narrative and hash its exact file bytes.

## Scope and non-goals

Specify receipt visibility. Leave presentation choices to the interface team.

## Definitions

A receipt confirms that an order has finished.

## Clauses

**S-1** [receipts] WHEN an order finishes, THE SYSTEM SHALL display a receipt.
Acceptance: Complete an order and observe the receipt.
Source: fixtures/example narrative.md:3-3

## Open decisions

none

## Traceability

### Not specified

- 5-5: Receipt colour is outside this commission.

## Review and adjudication

Record the review outcome and disposition of each finding here.

### Author guidance

Under Review and adjudication, include the Branch and delivery subsection from [branch-pr-lifecycle.md](../../cycle-plan/reference/branch-pr-lifecycle.md).
Keep the four headers and seven sections in order. Use the narrative path and SHA-256 of its bytes. Choose Depth `light` or `full` and Deliverable `cycles`, `modelrouter` or `repo`.
Use one Status value below. Substitute positive revision and round numbers, an ISO date, and the named approver. Optional receipts follow as ` | field: value`.

```text
OPEN — commissioned by <approver> <date> (cycle-spec); revision <K>, awaiting second opinion
OPEN — commissioned by <approver> <date> (cycle-spec); revision <K>, rewritten around the sustained round-<n> findings, awaiting second opinion
OPEN — revised, unreviewed since revision <K> (cycle-spec); revision <M>, awaiting <approver>
OPEN — reviewed (cycle-spec: <n> rounds, <s>/<total> sustained); revision <K>, awaiting <approver>
OPEN — unconverged after <n> rounds (cycle-spec); outstanding: <finding IDs>; revision <K>, awaiting <approver>
OPEN — UNREVIEWED (cycle-spec: <reason>); revision <K>, awaiting <approver>
CLOSED — accepted by <approver> (<record>); was: <reviewed status>
```

Write each live clause as in the example. Its statement, Acceptance and Source may wrap until the next marker or blank line. Separate sources with `; `, e.g. `Source: story.md:2-3; story.md:7-9; decision D-ui-1`.
Assign permanent IDs in order starting at 1. Preserve withdrawn IDs as `**S-<n>** RETIRED <YYYY-MM-DD> by <addendum or item>`.
Under Open decisions write `none` or a provisional or ruled `D-<slug>-<n> — …` entry. [Decision format](../../cycle-plan/reference/provisional-decisions.md)
Count each paragraph, list item with continuations, table body row and whole fenced block as one unit. Headings, blank lines, rules and table headers and separators contribute no units.
For every unit untouched by live sources, give an inclusive `- <first>-<last>: <reason>` under Not specified. Use `none` if all units have sources.
Run `spec_check.sh <spec> --narrative <path>` and `spec_check.sh <spec> --plan <plan>` with CYCLE_PYTHON set to an absolute executable interpreter.
