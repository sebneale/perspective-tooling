# Commands, boundaries and stops

## Command output

Use `bounded.sh "$S" <label> -- <command> [args…]` for commands expected to print
more than about 40 lines, including tests, corpora, git log, git diff and searches.
Cite the evidence file under @S/out/ in captures and hashes. Read the full text
when it is the object of the work, such as a patch under assessment.
Call gate.sh, file_round.sh and other one-line scripts directly. Before the set
exists, call commands directly. Output from a wrapped command goes to a pipe.
After normal exit, bounded.sh neither waits for nor ends background processes
left by the command. Their later writes are outside the evidence. Never wrap
a Codex run, monitor or other process that must outlive the call. An interrupt
ends everything the command started.

## Budget

At `CYCLE BUDGET soft …` (CYCLE_BUDGET_SOFT, default 250,000), bring RESUME
current and write a checkpoint at the next boundary. Continue.
`BUDGET handoff` means context exceeds CYCLE_BUDGET_CONTEXT (default 300,000)
or active hours exceed CYCLE_BUDGET_HOURS (default 6). Use the next safe boundary.
Never interrupt an application, gate or adjudication. Run
`checkpoint.sh resume-set`, then `checkpoint.sh write`. Publish NEXT with
`checkpoint.sh next` and `Stop: offer`. Give the approver its one Paste line
in the next status line. Continue in the same turn. Keep the claim and refresh
NEXT at each later safe boundary. The approver chooses when to /clear.
Never end a turn just to offer a hand-off. Automatic compaction is the safety
net. An explicit request for a clean cut follows [explicit-offer.md](explicit-offer.md).
The PreCompact and SessionStart hooks preserve state across it.

## Genuine stop

Finish all work independent of the answer. Bring RESUME current and write the
final checkpoint. Publish NEXT with one Stop kind and Decisions first. Choose the first applicable kind:

- `gate` for a reserved gate owed inside the commissioned work.
- `decision` for any ruling owed on the commissioned work, including an unruled EXPENSIVE entry on finished work.
  This includes a sustained BLOCKER choice (D-QT-5), review MAJOR ask, required ruling or addendum, STALL, cap extension or ESCALATE with a choice. An adopted CHEAP default needs no decision stop.
- `unreviewed` for UNREVIEWED.
- `hold` for blocked work awaiting repair, blocker acknowledgement,
  reserved-effect release or filing, or a passed cycle-review whose login may not merge.
- `failure` for a failed check ending the run or ESCALATE with nothing to choose.
- `complete` when the commissioned work is done and no ruling is owed, including a reviewed spec or plan, finished implementation, filed merge or finished review-only verdict.
  The next command carries any subsequent approval, commission or merge.

List questions for decision and gate. For other kinds put literal `none` in
Decisions. Before the set exists give the failure report. A transient model or
effort correction needs neither NEXT nor notification.

After publication call PushNotification once per decision, gate, hold,
unreviewed or failure stop. Send at most 200 characters:
`<repository> <cycle kind> stopped: <reason, one line> — <hub-relative NEXT path>`.
Exclude finding text, paths outside the repository, secrets and personal data.
Ledger `NOTIFY sent` or `NOTIFY not-sent <reason>` according to the reply.
If the tool is missing, ledger `NOTIFY unavailable`. Finish the stop in every
case. Never change settings for delivery. Complete and offer send nothing.
A question answered in a live dialog needs no notification.

Print the Decisions block and Paste line. Run `checkpoint.sh release "$S"`
or, only for a complete stop, `checkpoint.sh clear "$S"` as the last action on the set.
A Git step explicitly placed after it by the cycle may follow. End the turn.
No polling or heartbeat follows.

## Pickup

To resume with `next=<path>` or `cycle-checkpoint resume set=…`, claim first. Restore from checkpoint only for `resume=moved`. Keep the current RESUME if the snapshot is stale.
Verify the current RESUME under the cycle's rules. Run `checkpoint.sh write` to register the session and refresh the snapshot, then require `checkpoint.sh status` to report CURRENT.
When `next=<path>` commissions a new cycle, create and claim the new set. Leave the producing set unclaimed.
Ask all decisions from the input hand-off together before other work, with recommended options first.
Record the answers verbatim in a numbered addendum of the claimed set and ledger its hash.
Use the default only for an unanswered CHEAP choice that [provisional-decisions.md](../../cycle-plan/reference/provisional-decisions.md) allows to be carried. Wait for an answer on every other choice, including gates and rulings reserved by [reserved-authority.md](../../cycle-implement/reference/reserved-authority.md) or [autonomy.md](../../cycle-plan/reference/autonomy.md).

## Approver text

Open in at most 12 lines with pins, track and estimate. Keep progress in the
ledger. At a wait that ends the turn, give at most one status line of 160 bytes.
Limit Decisions to nine entries and 60 lines including its heading. Group
questions that share one answer. Keep each EXPENSIVE entry in full. Count CHEAP
defaults and point to their record. The record keeps every entry. Allow at most 40 lines total for the autonomy.md §5 summary (at most 25 lines), result lines and next command.
Decisions has its own limit above. Print every line from `explicit_run.sh admissions` verbatim outside the 40-line count.

## Text cases

- Budget hand-off: checkpoint, publish offer, show Paste and keep working.
- Reviewed plan with an unruled EXPENSIVE entry: finish independent work, checkpoint, publish decision with its question in Decisions, notify, print Decisions and Paste, release and end.
- Tool missing at a gate: ledger NOTIFY unavailable and finish the stop.
- Two pickup decisions: claim, restore only if moved, keep newer RESUME if the snapshot is stale, verify RESUME, write, require CURRENT, ask both together, record both answers and hash.
- Standard with supervisor=medium: refuse before framing. Medium requires quick.
- Quick raised with medium pinned: hold for “set /effort high, then continue”.
  Update Pins and continue without hand-off or notification.
