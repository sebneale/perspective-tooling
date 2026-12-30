# Required implementation close-out

Run at each phase close and every terminal outcome, including a stopped or
incomplete cycle. The cycle is not complete until its records and affected
existing documentation agree with the verified result. This is part of the
commissioned implementation workflow, not an optional extra review round.

## Reconcile the actual result

Use the manifest, accepted changes, verification evidence, review findings
and governing plan. Keep one canonical entry for each issue/task; update or
link an existing entry before creating a duplicate. Follow the hub profile's
schemas, destinations, authority and append-only rules. Where local policy
has no tracker, board or coordination document, record findings and follow-ups
in the execution record; do not create a new tracking system as a side effect.

1. **Tasks completed and incomplete.** Reconcile every commissioned item
   and existing task ID with its evidence/commit. Mark complete only when
   its acceptance and required review gates passed. State blocked, deferred
   and partially completed items accurately, including the next unmet gate.
   Keep implementation acceptance separate from branch publication, CI and
   merge/release/deploy states under
   [branch-pr-lifecycle.md](../../cycle-plan/reference/branch-pr-lifecycle.md).
   Passed implementation with a pending required push/PR is unfinished delivery.
2. **Issues.** File discovered defects at the hub/repo's canonical tracker;
   update existing issues actually resolved by this work, with verification
   and resolution references. Distinguish an existing defect from a proposed
   enhancement. Do not mark a defect resolved merely because a patch exists.
   For categories 2 and 4 at each phase close and terminal close-out, apply
   [autonomy §4 — Backlog filing](../../cycle-plan/reference/autonomy.md#4-backlog-filing),
   including its pending fallback.
3. **Risks.** Record residual risks, evidence limitations and unresolved
   decisions, with mitigation/next check and owner when known. Preserve
   relevant risks from the plan until evidence closes them. Do not invent a
   risk or assign an owner to populate a section.
   At each phase close and terminal close-out: for each cycle PR, run
   `pr-list` on its base. If that cycle PR is absent from its own receipt,
   record `open-PR check: unavailable — cycle PR not listed`. Otherwise, for
   every other open PR, intersect its `files[]` with that cycle PR's changed
   paths from its own `files[]` entry in the same receipt. Record each
   overlap as `open PR #<n> (<title>) also changes <paths>`, naming version,
   manifest and changelog surfaces first. No overlap → `open-PR check: none`.
   Listing unavailable, or no cycle PR yet →
   `open-PR check: unavailable — <reason>`; never a stop and never a false
   `none`.
4. **Possible further work.** Record useful follow-ups, missing capabilities
   and deferred improvements, their reason/dependencies and links to existing
   tasks. Use the hub's task board when its policy calls for a row. These are
   proposals or backlog updates; never execute them or launch another cycle
   as a side effect of close-out. Apply the same
   [autonomy §4 filing rule](../../cycle-plan/reference/autonomy.md#4-backlog-filing).
5. **Existing documentation and trackers.** Inspect documents affected by the
   final behavior and reconcile them: relevant README/usage/reference text,
   architecture/operations notes, changelog, task statuses and coordination
   records as applicable. Update facts, examples, links and status claims to
   match the verified implementation; record the exact paths changed and
   those checked with no change needed. Preserve released entries and dated
   snapshots; correct append-only documents forward. Do not fabricate a
   release, deployment, published version or test result.
   This is the **only** place delivered work's documentation is brought
   current (D-CSC-5, 2026-09-18): no doc-cycle instruction file is written and
   no cycle-docs run is scheduled. Run a drift check before the record commit —
   grep the touched symbols, commands, versions and paths across the owning
   repo's docs and the hub summaries — and list every hit as updated or
   checked-no-change; cycle-review re-checks the same surfaces as a gate.
   Reconcile the plan/record's per-repo branch and PR table. Publish accepted
   work under existing authority, refresh the PR's promised scope and body,
   and leave partial or blocked work draft. The PR body cites each final-head
   check record by its absolute evidence directory and full 64-hex SHA-256
   values, never shortened hashes. At `complete`, after the terminal
   record push and body refresh, check condition 4 and make the ready transition
   of [terminal-states.md](terminal-states.md); retain the result in the ledger,
   PR body and final output without another commit. Stable PR receipts use the shared
   exact-path commit/checkpoint procedure; changing CI state stays in the
   ledger/PR body with its checked SHA.
6. **Next-session hand-off.** At every terminal/approval stop, publish `$S/NEXT.md` (write, validate, copy to the working tree) under cycle-checkpoint; include the exact hub path only in existing record/terminal commits and permitted delivery receipts, refresh it when state changes, and close a fulfilled follow-on with `next --close <dest> "$S"`; otherwise state why none is needed at this phase boundary. Carry the branch-map pointer, PR URLs, publication/CI state and next unmet check; missing CI is never a pass or an implicit implementation commission.

Each category must have explicit results or a reasoned `none identified` /
`no change needed`; omitting a category is not a clean close-out. Link source
records instead of duplicating entire issue/task lists across documents.

## Authoring and scope

At framing, freeze the affected bookkeeping paths and canonical destinations
in the manifest. Opus owns factual reconciliation and cycle records; Sol `medium` may
collect a useful bounded batch or propose settled prose, checked by Opus.
New contract, architecture, behavior or acceptance design is a deliverable
and must go through an independently authored item and its existing gates.
Do not call a substantive change bookkeeping to bypass review.

A newly discovered documentation dependency inside the commissioned envelope
is recorded as a scope refinement before editing, with the applicable
captures and measured paths. Wider work or new authority uses the normal
deviation gate. A stop permits accurate records of the partial state, not
continuing blocked implementation. An unavailable external tracker is logged
as pending with the prepared update; it is not falsely marked updated.

Run relevant consistency/link/status checks and verify that the record, task
statuses and changed docs agree with the accepted patch. Tests remain governed
by source provenance and evidence-reuse rules. Commit the measured local
bookkeeping paths with the phase/terminal record under the skill's normal
commit rules. No extra reviewer call for filing or a second phase ceremony.

## Record shape

When the execution record is created, write this header line above the plain-English summary:

- Governing plan: [<root-relative plan path>](<path relative to the record>)

cycle-review's closeout.md derives the governing plan from this link.

Append a close-out entry to the existing execution record:

- Plain-English summary block at the top of the record ([autonomy.md](../../cycle-plan/reference/autonomy.md#5-plain-english-summaries)), replaced at this commit.
- Outcome and scope: complete / stopped / incomplete; phases and item IDs.
- Delivery: per-repo base/branch/PR identity; pending/open publication and
  reason; draft/ready state and linked-PR dependencies. At `complete`, decide
  conditions 1–3 of terminal-states.md before the terminal record commit is pushed;
  include `PR ready eligibility: yes — conditions 1–3 met` or
  `PR ready eligibility: no — <unmet condition>`. Pushed and tested SHAs,
  CI contexts/status/run URLs are recorded in ledger/PR evidence, separate
  from any verified merged/released/deployed state.
- Tasks: accepted/completed and incomplete IDs, evidence and commit links.
- Issues: created, updated, resolved or still open, with canonical links.
- Risks/limitations: residual items and next checks, or explicit none.
- Further work: existing/new task links and proposed disposition, or none.
- Decisions: the two-group digest under
  [provisional-decisions.md](../../cycle-plan/reference/provisional-decisions.md):
  `Decisions that need your ruling (expensive to change later): <n>` — full
  unruled EXPENSIVE entries in ID order with
  `D-<slug>-<n>: ratify | (letter) | other: <text>`; `<n>` counts unruled entries
  only; if none, `None — nothing here needs your ruling.` EXPENSIVE entries
  ruled in-cycle follow the unruled ones with their addendum number and
  without the `ratify | (letter) | other` answer form.
  `Defaults adopted for you (cheap to change later; no answer needed): <m>` —
  each ID, question, brief adopted option, how to change it, full-entry section
  and rollback commits. The full entries, in the provisional-decisions.md
  entry format, follow the two groups in the same section. The section reads
  `none` when no entry was carried.
  Record a commissioned plan's listed CHEAP default as
  `stands by the approver's commission of <date>; not separately ruled`.
- Documentation: updated paths and changes; checked paths needing no change.
- Next-session hand-off: published path and next step (commit at the existing record boundary), a fulfilled follow-on's closed stub, or reasoned none at a continuing phase boundary.
- Verification: commands/results, each with its capture path and SHA-256
  (preflight and plan-level checks included). Cite item checks only after both tested-bytes lines report
  `match` and both frozen hashes equal the ledgered change-set hash (see [throughput.md](throughput.md)).
  Include review references, consistency checks, available usage metrics and unresolved documentation/tracker actions.
  At phase close, place the latest [per-phase estimate](throughput.md#per-phase-estimate) line beside the usage metrics.

When a bundle edit retires an argument, the vocabulary check in
[forge.md](../../cycle-plan/reference/forge.md#pr-always-d-csr-3) is a standard consistency check.

Final user-facing output opens with that same summary, then gives the result, tests, material limitations and a
link to this record, the branch/PR URLs and actual CI/publication state.
Print all lines from `explicit_run.sh admissions "$S"`, including any `level=` after the warning codes on admitted lines. If `ADMISSIONS unavailable` appears, print it verbatim and state that admissions could not be reported for this set.
Include the post-push result `PR ready: yes — read back draft=false at <sha>`
or `PR: draft — ready transition failed: <reason>` from terminal-states.md.
Clearly identify any remaining implementation or
documentation work; a pending required update means close-out is incomplete.
Every terminal outcome — complete, stopped or incomplete — ends with the
**Next command** block of
[next-command.md](../../cycle-plan/reference/next-command.md): for a ready
PR, `/cycle-review <PR URL> action=merge root=<root> next=<hand-off>` (`action=`
always explicit; `action=review` only when the approver wants it left open),
otherwise the resume command, every token filled, then the literal
`Recommended: /clear before running it.` (D-CSC-9, D-QT-1). The record keeps the full digest. Final output prints EXPENSIVE entries in full and the CHEAP count with a record pointer.

## Phase close, record, terminal stops, resume

Before every record/bookkeeping commit below, verify each owning checkout's
recorded branch and expected HEAD. Recheck branch identity after application.

- **Phase close**: every item ACCEPTED or dispositioned by the approver after
  ESCALATE; phase verification green (red tests keep the phase open); the
  phase bug check run and its fix items ACCEPTED, or recorded as skipped or
  not run with the reason (worker-routing.md, D-FIR-3); perform
  the close-out categories above, including existing docs and
  trackers; append the phase entry to the record (counts derived,
  never typed; checkpoint counts and snapshot numbers qualified "as of the record commit"
  / "after receipt"); when NEXT is required, `checkpoint.sh resume-set "$S" <block-file>` → `checkpoint.sh write` → write NEXT citing that snapshot → `checkpoint.sh next`; `git commit --only -- <record> <filed audits> <measured bookkeeping paths> <exact hand-off paths owned by this repo>` in the record
  repo; `checkpoint.sh capture "$S" --compare` every touched repository against the cycle
  baseline — the differences must be exactly the cycle's commits.
  After phase close/record commit checks, ledger the
  hash outside RESUME (paired root record commit for member-repo records).
  Publish accepted branch commits and update/create linked PRs under
  branch-pr-lifecycle.md; record CI for the resulting head and any stable PR
  receipt commits. At a continuing boundary, run `checkpoint.sh resume-set "$S" <block-file>` and invoke
  `cycle-checkpoint`; this post-commit snapshot is uncited. At terminal, retain
  the last pre-commit snapshot and finish after delivery evidence. Clear completed work to release its claim, or release the claim for a hand-off when stopped or awaiting approval.
