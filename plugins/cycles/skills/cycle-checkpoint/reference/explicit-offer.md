## Boundaries and cost

**Default mode is checkpoint-only: never stop the cycle to wait for a
`/compact`** (approver decision, 2026-09-14). Waiting for the approver idles the
session past the prompt-cache TTL, so the next turn re-reads the whole context
uncached and the pause costs more than it saves. Compaction is left to the
harness: the approver sets `/autocompact <tokens>` (e.g. `400k`) once, and auto-compaction
fires mid-cycle with nobody waiting. Set the autocompaction threshold above the
session-budget hand-off cap (`CYCLE_BUDGET_CONTEXT`, default 300000 from
1.15.2), or lower `CYCLE_BUDGET_CONTEXT` below the autocompaction threshold.
The hooks make that safe: the guard never
blocks `auto`, and the SessionStart hook injects the current RESUME plus the
re-entry lines after every compaction, so an arbitrary cut point costs only a
messier summary — the state on disk is never more than one stage old. The hub
`CLAUDE.md` `# Compact instructions` section (text in install.md) and the automatic PreCompact hook both steer the summary; keep it installed.

Before the first complete identity/profile/role record exists, preserve the
cycle's RESUME boundary updates; there is nothing valid to register yet. Do
not invent hashes to checkpoint a failed early preflight. `preflight` denotes
only a ledgered preflight boundary, never a successful probe by implication.
Other stage labels are the cycles' existing vocabulary, retained literally.

The paste-and-wait hand-off below runs **only** when the approver types
`/cycle-checkpoint` (or asks for a clean cut in their own words): it
checkpoints current state and offers compaction unless already terminal. It
is never assumed at a boundary. No automatic compaction tool exists. At a
substantial launch boundary the drafting context can go: gating, assessment
and adjudication read their actual objects fresh from disk. On the first such offer, the supervisor discloses that recovery across manual compaction
(check the run task, then use `explicit_run.sh peek`) is unverified until Live smoke test 1 in rationale.md passes.
Do not compact in the middle of a non-atomic application, gate or adjudication.

## Explicit `/cycle-checkpoint` only — end that turn with this fixed block

Not used at ordinary boundaries (checkpoint-only default above). Substitute
concrete paths/hash/IDs and the named cycle, no placeholders:

```text
Checkpoint: <absolute checkpoint path>
SHA256: <checkpoint sha256>
Paste: /compact Keep cycle <name>, identity <B/C>, pinned roles/effort, checkpoint <absolute path> sha256 <hash>, and in-flight IDs <all IDs or none>. Drop tool outputs, raw logs, captures and review/patch bodies; they are on disk. Resume from current RESUME, re-invoke the cycle skill.
Then send: /cycle-checkpoint resume set=<absolute S>
Or send continue to proceed without compacting.
If the run finishes before you reply, the offer lapses.
```

Stop the supervisor turn here. `continue` without compaction proceeds through
the same identity/task checks, retaining the checkpoint; it does not offer
again at the same boundary. No heartbeat acknowledgements or tools while waiting for the approver. If a `done` notification arrives first, the offer lapses: say so in one line and continue the owning cycle (gate next); the checkpoint stays valid and the guard will refuse a later `/compact` until the next boundary's checkpoint.
On their next message check task/exit status from disk before advancing. Do not
kill or disarm Monitors while waiting. Evidence-driven rereads still apply:
`Skip:` means no bulk replay, not permission to skip a complete review, patch,
or bounded failure excerpt required by the owning cycle's next gate.
