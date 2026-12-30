# Checkpoint rationale and evidence limits

Source: the authoring brief's **Verified facts about Claude Code**, fetched by
the commissioning supervisor on 2026-09-14 for Claude Code **2.1.270**. No new
documentation/network lookup was performed. Fact numbers below refer to that
supplied evidence, not independent host verification.

| Brief fact | Consequence |
|---|---|
| 1: `/compact [instructions]` is user-typed; no model tool/API. `opus[1m]` defaults to about 967K auto-compaction tokens. | End an offered boundary with a pasteable line. Do not pretend to invoke compaction or tune global auto-compaction settings. |
| 2: `/compact` reads the whole conversation; focus steers its summary. | Checkpoint the mandatory table boundaries; offer only where remaining substantial turns can repay that request. No measured savings claim. |
| 3: project-root CLAUDE.md can supply `# Compact instructions`. | Propose a short fallback; do not edit project-wide instructions as a skill side effect. |
| 4: system prompt, project-root CLAUDE.md/unscoped rules and auto memory are re-injected; read/edited files are limited to five (over 5,000 tokens becomes a path). Invoked skills: 5,000 tokens each / 25,000 total, oldest dropped first, start retained. | Put resume first and keep this skill below roughly 4,000 tokens / 14 KB. Both larger cycle bodies need an explicit Skill-tool re-invocation. Do not rely on remembered tool output or automatic file reinjection. |
| 5: PreCompact manual/auto JSON; exit 2 blocks. Auto-blocking after a context-limit error can fail the request. SessionStart source `compact` injects stdout; IDs are best-effort. PostCompact cannot control continuation. | Manual-only guard; never block auto. Reinject from an exact per-session pointer, else explicit-set recovery. No unsupported self-compaction or hook-triggered model call. |
| 6: Monitor notifications after manual compaction are unverified. | Snapshot every in-flight task/path/kind; check task first, then `explicit_run.sh peek`. |

Snapshot RESUME verbatim with a fixed stamp rather than maintain a second
summary. Its hash detects even a moved Next action. Keep numbered snapshots
for Claude↔Codex handovers and forensic comparison; handovers still receive
the frozen prompt and actual object, never the supervisor transcript.
The helper reports a set-relative filename to preserve the 160-character
ledger cap even when the absolute scratch path is long. The pointer and the approver's
hand-off block carry the absolute path. The checkpoint operation never advances a stage.

Round/commit boundaries discard superseded drafting context; launch boundaries
discard framing context while idle, retaining the exact future gating inputs.
Tiny stages need no checkpoint; probes/helpers and terminal completion are
checkpoint-only by default. A terminal commit offers only if other already commissioned session
work remains; clear its pointer after final snapshot, so explicit-set recovery
must keep that cycle terminal. `continue` is enough to decline compaction.

Rejected: automatic model-triggered `/compact` (no such interface); hook-based
summarisation (extra model call and authority); automatic newest-set discovery
(cross-session/hub confusion); raw-log reinjection (token cost); full transcript
checkpointing (duplicates persistent sessions); PostCompact summary logging
(not needed for resumption); new settings defaults (outside this write scope).

## Default changed to checkpoint-only (approver decision, 2026-09-14)

The first version offered a paste-and-wait `/compact` at round and launch
boundaries. The approver rejected it: a cycle that stops for the approver idles past the
prompt-cache TTL, so the next turn pays a full uncached re-read before the
compaction request reads everything again — the pause can cost more than it
saves. The default is now checkpoint-only at the mandatory boundaries, with
compaction left to `/autocompact <tokens>` (set once in user settings; the
`opus[1m]` default of ~967K never fires usefully). The hand-off block survives
only for an explicit `/cycle-checkpoint`. The hub `CLAUDE.md`
`# Compact instructions` section is installed as the auto path's steering.

## Next-session hand-offs

Next-session hand-offs (approver decision, 2026-09-14) fill a separate gap: a fresh session
has no session-keyed pointer, and scratch may disappear. The owner therefore
keeps NEXT beside the snapshots and publishes a discoverable working-tree
copy at every terminal/approval stop; commits use existing record boundaries. Explicit cycle/path selection preserves F-9; no
newest-file guessing. The file is input evidence, never a commission or gate
waiver. Both paste forms retain pins and completed work; closed stubs prevent
an already fulfilled follow-on from looking live. This adds no Claude Code
feature claim and changes neither checkpoint-only mode nor hook behaviour.
Publication checks local bytes/paths and latest snapshot hashes; Opus still
verifies authority, preconditions and semantic completeness. A reasoned early
stop may precede the first valid snapshot; before the set exists, the failure
report is the hand-off. Run `checkpoint.sh resume-set "$S" <block-file>` and checkpoint before publishing NEXT
and committing the record; ledger its hash outside RESUME. Post-commit
checkpoints alone do not refresh NEXT. Closing a consumed hub copy uses
`next --close`, without writing historical scratch. Single-line resume leaves
cycle re-entry to checkpoint step 3; decision and gate stops include the continuation command.

## Live smoke tests still required

1. Launch a harmless commissioned probe as a background task, ledger `launched`,
   checkpoint and manually compact. Confirm resume checks the task and uses
   `explicit_run.sh peek`. On `live`, the owning cycle waits for task completion
   or uses `explicit_run.sh wait`. Test a settled run: the owning cycle runs
   status and gates only `done/completed`. Test a missing result: stop for the
   approver on `held`. Do not kill live production workers for this test.
2. Compare Bash `CLAUDE_CODE_SESSION_ID` with hook JSON on ordinary use,
   `--continue`, `--resume` (implicit/explicit ID) and `/clear`. Confirm an ID
   mismatch follows the refreshed alias for the same set; an unknown ID uses
   silent hooks and explicit `set=` recovery, never another set's checkpoint. Session-ID stability is **unverified** here.
3. Install the snippet in a disposable project; verify manual stale exit 2,
   never-block-auto behaviour and actual SessionStart context injection.
   Confirm Skill-tool re-invocation reloads the full cycle body and that model
   and effort remain the pinned supervisor settings across user turns.
4. Measure representative hook latency (<1 s target) and actual full-cycle
   token usage, including the compaction request. Test capacity against a
   dense execution set before adopting the schema there; the 15-line limit
   is deliberate and does not excuse dropping obligations or live task IDs.

Reviewer questions: are the explicit-set fallback and constrained path grammar
acceptable on both installations; can all currently live tasks/obligations be
represented within the inherited cap; should launch offers remain opt-in until
Live smoke test 1 passes? No smoke-test result is claimed by the corpus.
