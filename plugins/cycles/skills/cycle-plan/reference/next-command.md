# Next command — the last block of every cycle's final output (D-QT-1, 2026-09-23)

Every terminal or approval stop of cycle-spec, cycle-plan, cycle-implement and
cycle-review reached after framing (`$S` exists) ends its user-facing output
with this block after the result, verdict, record/PR lines and decision digest.
Apply the close-out limit in [stops.md](../../cycle-checkpoint/reference/stops.md). It is never omitted, shortened with `…`, or replaced by "see the
hand-off": the approver copies the command line as printed. A stop before
framing (the retired-argument rejection, a failed preflight) keeps its
existing fixed message unchanged; this block is not appended there, and
generated paths that do not yet exist are never invented.

```text
## Next command
<precondition — one sentence, or `ready now`>
/<cycle> <arguments, every token filled>
Recommended: /clear before running it.
```

- **Precondition** states what must be true before the line is pasted:
  `after you accept the plan` if no expensive or cost-less entry remains,
  otherwise
  `after you accept the plan and rule on D-… (addendum n)`.
  Other preconditions include `after the D-… rulings land as addendum n`,
  `after CI on <sha> is green`,
  or `ready now`. Acceptance and every ruling stay reserved to the approver;
  printing the command grants nothing.
- **Tokens** come from the ledger — the same values the hand-off's Paste line
  carries, or would carry once the precondition holds: absolute plan path,
  `root=<selected root>`, `phases=<every phase of the plan, comma-separated>`
  (the approver trims), `next=<absolute hub hand-off path>`. A **resume**
  command repeats every argument the ledger recorded for this cycle
  (`profile=`, `primary=`, `supervisor=`, `codex=`, `reviewer=`, `helper=`,
  `rounds=`, `tier=`, `action=`). A **next-stage** command carries none of
  this cycle's pins — each stage has its own defaults and `codex=` scales
  differ — only an override the plan or approver authorised for that stage.
  The command name is always the bare skill name (`/cycle-spec`, `/cycle-plan`,
  `/cycle-implement`, `/cycle-review`); never the `cycles:` launch prefix. The
  harness resolves the bare name under plugin delivery (1.7.2), and
  `checkpoint.sh` accepts only that form in Paste.
- With frozen `CYCLE_TRACK_MIN`, use `track=<effective>` in the hand-off and final command when continuing the same set or re-invoking the same cycle for the same object, even in a new set. For a next-stage command starting a different cycle type, use `track=<recommended>` under [tracks.md](tracks.md). Only for that different follow-on cycle, insert `Track: <recommended> recommended (<reason>); alternatives: <track> (<trade-off>), …` directly after the precondition line in `## Next command`. Keep `Recommended: /clear before running it.` literal and last. For a VERIFIED reserved-effect stop, the precondition names the held paths and the release required by [tracks.md](tracks.md).
- **Which command**:
  - cycle-spec: `/cycle-plan <what to plan> spec=<absolute spec path> rounds=5 root=<root> next=<this hand-off>`. Fill the planning request from the commission. State any owed rulings and the precondition for using an unconverged or UNREVIEWED spec. The new plan takes its own track.
  - cycle-plan, at reviewed, unconverged or UNREVIEWED: the
    `/cycle-implement <plan> root=… phases=… next=…` line. Unconverged or
    UNREVIEWED adds a second line, the `/cycle-plan … rounds=<N+k>` or resume
    command that continues the review, above the implement line.
  - cycle-implement, at `complete` with a published PR: `/cycle-review
    <PR URL> action=merge root=… next=…` — `action=` is always explicit
    (checkpoint.sh rejects a review Paste line without exactly one);
    `action=review` only when the approver wants it left open. Only an attempted ready
    transition that is unsupported, refused or still draft after update uses precondition `after the draft flag is removed from PR #<n> (<reason>)`.
    At `complete` with `PR: pending — <reason>`: the cycle-checkpoint resume
    command with publication as the precondition. At `stopped at <gate>` or
    `incomplete — escalated`: the resume command, then the review command
    when a PR already carries accepted work.
  - cycle-review: With frozen `CYCLE_TRACK_MIN`, use the Paste command and precondition in [closeout.md](../../cycle-review/reference/closeout.md) for the owed receipt when its audit-presence check stops filing. For a reserved-effect hold, include the release precondition in tracks.md alongside any other unmet precondition. `MERGED`, filed (`Merged: <M>` on the fetched hub default, no owed manifest and no unrepresented `close` after push/read-back, per closeout.md) → `none — cycle closed`. `MERGED`, pending filing → `/cycle-review <PR URL> action=<commissioned action> root=… next=<this run's $S>/NEXT.md` with precondition `after Delivery user= names an account that can push <default> (approver's profile edit), or you file by hand from <$S1>/filing_pending/[, <$S2>/filing_pending/ …] per closeout.md`, naming every owed manifest oldest first. A filing-only run uses `<V1>_filing<k>` per [closeout](../../cycle-review/reference/closeout.md): discharged and receipt read back → `none — cycle closed`; still owed → the same re-invocation and precondition, with `next=<this run's $S>/NEXT.md` naming the filing-only run's own hand-off; conflict → no Paste command, name the path, producing set and the choice a person must make. `VERIFIED` under
    `action=review` → `/cycle-review <PR URL> action=merge root=… next=…`
    with precondition `when you want it merged`; `VERIFIED` because the login cannot merge → `/cycle-review <PR URL> action=merge root=… next=…` with precondition `after a human with merge rights merges PR #<n> at head <sha>`; that run follows the already-merged path, verifies in external mode and files the receipt the login may file — the PR comment always, the hub-default append subject to the activated audit-presence check and only with `user_can_push=true`, otherwise [closeout](../../cycle-review/reference/closeout.md) pending filing. `VERIFIED` with unknown merge permission → `/cycle-review <PR URL> action=merge root=… next=…` with precondition `after user_can_merge for <base> is readable for <login>`. `VERIFIED` with `merge: pending — blocker acknowledgement (<ids>)` → `/cycle-review <PR URL> action=merge root=… next=…` with precondition `after you have read the blocker summary for <ids>`; that invocation is acknowledgement under the existing set rules ([autonomy.md](autonomy.md)). `CHANGES-REQUIRED`,
    `BLOCKED` or `UNREVIEWED` → the same re-invocation with the commissioned
    `action=` kept and the precondition naming the unmet gate.
- The hand-off's `## Paste` section keeps its own contract
  (next-session-template.md): decision and gate stops give the continuation command there. This block is the approver's copy line,
  not the checkpoint's; the two agree on every token whenever Paste holds a
  command.
- The `Recommended: /clear before running it.` line is literal and always
  last (D-CSC-9).

Only if `## Next command` holds a cycle command and the approver has recorded
the absolute paths of both lean-launch files in the current set's commission
or a numbered addendum after checking them with the one-turn probe (cycle-skills
README “Lean launch”), add one sentence in the prose before the block telling
the approver to exit and start the new session from the project
directory with `claude --strict-mcp-config --mcp-config <recorded MCP file path> --settings <recorded settings file path>`
before pasting, or to `/clear` and then paste if their session was already
started with that command. Omit the launch guidance at a `none — …` stop, when
either path is recorded only in a prior hand-off (a `next=` file or an earlier set's record),
or when either recorded path equals the selected root or any repository path
named in Preconditions, or starts with any of those paths followed by `/`.
Otherwise omit the launch guidance.
The recorded paths stand as the check. Do not run or assess the probe.
Substitute exactly the two recorded paths for the placeholders. Never choose,
guess or create a path. Include both flag pairs because `--settings` alone
keeps account connectors. `/clear` alone does not apply launch flags. If
`checkpoint.sh next` rejects the hand-off's lean-launch sentence (for example,
with `Preconditions: expected path branch HEAD as of UTC stamp` or a `Paths:`
error), the hand-off omits it. Omit this guidance too and report the omission
to the approver.
