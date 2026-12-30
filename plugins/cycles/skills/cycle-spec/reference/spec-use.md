# Using a specification

## Plan preflight

Accept one optional `spec=<absolute path>`. Before creating a branch or working set,
resolve the selected profile’s `Cycle interpreter` (look up a bare name on PATH) to the absolute path of an executable file and export it as CYCLE_PYTHON. Read the spec header. Resolve its Source narrative path from the owning repository,
omitting the trailing digest. Run this reference directory's `spec_check.sh <spec> --narrative <narrative>` and require the `SPEC ok` line.
If resolution fails or the checker returns ERROR interpreter, use the checker failed stop line.
On checker failure report its diagnostic and stop. Use these exact stop lines:

```text
spec refused: checker failed
spec refused: narrative unreadable
spec refused: status is not reviewed
spec refused: branch or base differs from the spec PR
```

Use the narrative line for an unreadable narrative (including ERROR narrative).
After a successful check require OPEN reviewed or CLOSED accepted with reviewed history.
Use the status stop for UNREVIEWED, unconverged, awaiting second opinion or revised since review.
Only for UNREVIEWED or unconverged may an explicit exception in <approver>'s commission
pass the status gate. Quote that commission verbatim in the set when created. No exception overrides a checker failure.

For a reviewed or admitted spec with an unmerged PR, continue that branch and PR.
For `PR: pending — <reason>`, continue the recorded spec branch with delivery pending.
Read branch, base and PR from Branch and delivery under Review and adjudication,
and use the branch or base stop before anything starts if the commission’s branch= or base= differs.
Verify branch and head as on resume and copy the table into the plan. If a PR exists, verify and retitle it for the plan. This is the sole fresh-branch exception for a new plan.
Use ordinary branch preparation only when the spec is on the base branch or no branch is recorded.

## Plan header and review

Every new plan is incomplete without one of these lines directly under Research:
in the header before the first level-2 heading. With a spec, record its path
and the first 12 hex digits of the SHA-256 of its bytes. Use a repo-relative path
in the committed plan. Run the checker from the owning checkout root, including
for snapshots outside that checkout, so the same bytes resolve at review and commit.

```text
Spec: <path> <sha12>
Spec: none — <track-quick|mechanical|covered-by S-<ids>|approver-waived|no-narrative>
```

Specs are optional this release. When skipping, use the first applicable reason in this order:
- `track-quick` — the plan runs on quick.
- `mechanical` — the change alters no behaviour.
- `covered-by S-<ids>` — existing clauses describe the behaviour and the plan's context names their spec file.
- `approver-waived` — a narrative was supplied and <approver> waived the spec. Quote the waiver from the commission.
- `no-narrative` — no narrative was supplied and none of the preceding reasons applies.

Standard without a narrative records the first applicable reason. With a narrative,
standard calls for light and full calls for full, or light when it fits 25 clauses.
When the track calls for a spec and only a narrative was supplied, state the choice
and carry it as an ordinary decision. Cycle-plan never launches cycle-spec.
In each phase's acceptance criteria cite the delivered clauses as S-<n>.
For each omitted live clause record `Deferred: S-<n> — <reason>` on its own line.
Before freezing each review snapshot and before commit run
`spec_check.sh <spec> --plan <snapshot>` on the exact candidate and require and ledger
its SPEC-PLAN ok line. Give the reviewer the spec as a read input and the line.
Without spec= write the Spec: none line with the applicable reason and skip this check.
Implementation and review treat a missing header as none and skip the checker.
In implementation and review, if a narrative outside the repository is unreadable, record the narrative check
as not run and name the limit in the item record or review. With a spec path in the header, the plan check must still pass.
An unreadable narrative inside the repository stops implementation or review.

## Implementation items

At framing, if the header names a spec, run `spec_check.sh <spec> --plan <plan>` from the owning checkout root.
Stop before the first item unless it prints the SPEC-PLAN ok line.
Record `spec clauses: S-<n>,…|none` for each manifest item. An item changing
behaviour described by an existing clause updates it in the same patch, including
on standard. Declare the spec in its write scope and include the plan when its header names the spec. Keep changed IDs,
mark a removed clause `**S-<n>** RETIRED YYYY-MM-DD by <item>`, and allocate the
next number for a new clause. A clause for behaviour that neither the plan nor the commission asks for
is a deviation governed by [reserved-authority.md](../../cycle-implement/reference/reserved-authority.md).
Give the reviewer both changes and the behaviour patch. Every spec edit outside an item requires a numbered addendum of <approver>, including acceptance recorded by that addendum.
When the plan names the spec, a clause-changing item or addendum commit updates only the plan’s Spec: digest for the final spec bytes and the S-IDs of clauses it adds or retires wherever the plan names them, including every phase and Deferred: lines.
Run both checker forms on the item patch before acceptance or on the addendum commit, subject to the narrative limit above.
Under `Spec: none — …`, an item or addendum changing a clause runs only the narrative form on the changed spec. There is no digest to refresh and no plan check.

The spec governs behaviour. The plan governs order, route and authority. If the plan needs different behaviour request a spec change. A conflict stops for <approver>.

## PR criteria

For a plan header naming a spec, map every clause claimed by the delivered items
to a review criterion with the clause's Acceptance and its evidence. Run both
checker forms at the reviewed head subject to the narrative limit above. A claimed clause missing from delivery is a
finding. With no spec path use ordinary review. Review a spec-only PR and merge
it only on a commission with `action=merge`.
