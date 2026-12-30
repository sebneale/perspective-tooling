# Next-session hand-off format

The owning Opus writes `$S/NEXT.md`; replace angle-bracket prose with facts.
Decisions (including its heading) and the rest each have ≤60 lines. Keep these headings, including reasoned `none`.
Copy the literal current `Status:`; name every owed D-id/addendum and default.
On republish only `Stop:`, `Status:`, `Checkpoint:` and `## Next` are refreshed in place;
replace every other section whole or leave it unchanged. Cite headings, never
line numbers. A precondition refresh replaces that captured line only.
At framing, commission.md records `Answer stamp: <ISO>` from the approver's
transcript tool-result time, or `~<ISO>` when hand-typed. NEXT cites that field,
never a newly typed time.
Paste only when the next step is a cycle invocation; commands start with `/` and use the bare skill name (`/cycle-…`, never `/cycles:cycle-…`).
For a set with frozen `CYCLE_TRACK_MIN`, a command that continues the same set or re-invokes the same cycle for the same object, even in a new set, repeats `track=<effective>` without a `Track:` line. Only a command for a different cycle type carries `track=<recommended>` with a `Track:` line listing the alternatives as the first line under `## Next` in `NEXT.md`, as specified in cycle-plan/reference/tracks.md.
Resume is one line: `/cycle-checkpoint resume set=<S>`; checkpoint step 3
re-invokes the owner. Original arguments belong under Pins/Next as evidence.
A new commission names scope and resolved effort/helper/profile arguments;
the commission line never raises a cap, tier or helper policy beyond the pins in force unless a listed D- decision says so.
Pins names every model/role; the approver still commissions verbatim.
For decision or gate, Paste the resume line unless a new commission is needed. Pickup claims first, then asks the listed questions together, recommended options first.
For other stop kinds use `none — <reason>` when no command can continue.
Older publications still support `claim --next` and `next --close`; the owner adds Stop on republication.
For decision or gate give at most nine entries, grouping rulings with one answer; otherwise Decisions contains only `none`.
Paths are absolute tokens (also `key=/path`), without whitespace, Markdown
links or shell expansion; every typed path must exist. Prose punctuation is allowed.
First publication may use `next=<absolute S>/NEXT.md`, then the hub copy on republish.
Read lists ≤5 files, one bare path per line; never the whole state ledger.
For example `/workspace/commission.md` is a bare Read line, without a label or bullet.
Do not read names excluded classes or existing paths. Explain vanished scratch.

```text
# Next session — <plan-cycle, implementation-cycle, review-cycle or spec-cycle> <B, C or V>
Status: <literal status from the plan, execution, review or spec record>
Stop: <decision|gate|hold|unreviewed|failure|complete|offer>
Root: <absolute selected root>
Set: <absolute S>
Checkpoint: <latest checkpoint filename> <sha256>
## Decisions
### <D-id or gate name>
Question: <one line>
Options: <one line>
Recommended: <one line>
Cost: <CHEAP|EXPENSIVE> — <what a later change costs>
Blocks: <what cannot go on>
## Paste
/cycle-checkpoint resume set=<absolute S>
/<owning-cycle with explicit scope arguments, see below> <resolved pins> next=<absolute hub hand-off>
## Next
<Next action, paste form, required approval/addendum, number of adopted defaults and record location.>
## Preconditions
<Host checks and cleanliness to rerun; reconcile unapplied commits first.>
<Only if `## Paste` holds a cycle command and the approver has recorded the absolute paths of both lean-launch files in the current set's commission or a numbered addendum after checking them with the one-turn probe (cycle-skills README “Lean launch”), add one sentence telling the approver to exit and start the new session from the project directory with `claude --strict-mcp-config --mcp-config <recorded MCP file path> --settings <recorded settings file path>` before pasting, or to `/clear` and then paste if their session was already started with that command. Omit the sentence at a `none — …` stop, when either path is recorded only in a prior hand-off (a `next=` file or an earlier set's record), or when either recorded path equals the selected root or any repository path named in Preconditions, or starts with any of those paths followed by `/`. Otherwise omit this line. The recorded paths stand as the check. Do not run or assess the probe. Substitute exactly the two recorded paths for the placeholders. Never choose, guess or create a path. Include both flag pairs because `--settings` alone keeps account connectors. `/clear` alone does not apply launch flags. If `checkpoint.sh next` rejects the sentence (for example, with `Preconditions: expected path branch HEAD as of UTC stamp` or a `Paths:` error), omit it and report the omission to the approver.>
<absolute repo path> <branch|detached@sha12> <HEAD40> as of <stamp>
<In flight: list each background run by attempt ID, exit and log paths, and expected completion time. Leave its run= prefix in the ledgered launched line without copying it here. Background-task and Monitor IDs do not survive a new session. The attempt ID and these paths do.>
## Already done
<Accepted item IDs, filed review paths/IDs and released versions; do not repeat.>
## Read
<Up to five existing absolute file paths, one per line, or none.>
## Do not read
<Raw logs, captures, superseded drafts, filed review bodies unless a gate needs them.>
## Pins
Answer stamp: <ISO|~ISO> (commission.md)
<Supervisor, author, designer, reviewer, helper: exact models/tiers and helper policy.>
<Original cycle arguments, as evidence only.>
```

Capture each repository precondition using this one command invocation in that
repository; record the command name with the preconditions (outside its output line):

```bash
printf '%s %s %s as of %s\n' "$PWD" "$(b=$(git rev-parse --abbrev-ref HEAD); [ "$b" = HEAD ] && echo detached@$(git rev-parse --short=12 HEAD) || echo "$b")" "$(git rev-parse HEAD)" "$(date -u +%FT%TZ)"
```

Never type path/branch/HEAD or `as of <stamp>` from memory. Before the publishing
commit rerun that same command, compare its path/branch/HEAD fields with the
captured line, and ledger the comparison. Detached HEAD uses `detached@<sha12>`.
`next` validates the stamped shape of every precondition naming a HEAD (a 40- or
12-hex run, or the word HEAD/head/detached, outside a path component); it does
not run Git or establish cleanliness. Refresh only that captured line.

Preconditions: in the selected root, find the containing commit with
`git log -1 --format=%H -- .claude/cycle/next/<B, C or V>.md`.
Before a snapshot is possible, `Checkpoint: none — <specific early-stop reason>`
is valid only with no numbered snapshot; an early hold is never a passed preflight.
Close the consumed `next=` file only after its stated follow-on is fulfilled:
Supply your own set when closing another set's hand-off. A different active owner blocks the close.
`checkpoint.sh next --close <dest> "$S"` validates the original identity against the
basename and atomically writes this hub stub, without writing consumed scratch:

```text
# Next session — <owning cycle> <B, C or V>
Status: closed
```

Owning-cycle scope forms: `/cycle-spec <absolute-narrative> [depth=light|full] root=...`,
`/cycle-plan <scope> root=... rounds=... [spec=<absolute-path>]`,
`/cycle-implement <absolute-plan> phases=... root=...`, or
`/cycle-review <HTTPS PR URL> action=review|merge root=...`. The review form
requires exactly one explicit action matching its frozen commission; record
head/base and pending merge read-back in Preconditions/Next. A generated
`action=merge` suggestion is never a substitute for the user's commission.
