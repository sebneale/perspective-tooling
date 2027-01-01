---
name: cycle-checkpoint
description: >-
  Persist bounded, hashed RESUME checkpoints for cycle-plan, cycle-implement, cycle-review and cycle-spec at round boundaries and handovers, and recover their state after compaction. Never wait for /compact at ordinary boundaries or change the owning cycle's authority or acceptance gates.
argument-hint: "[resume|status|clear] [set=<$S>]"
model: inherit
when_to_use: Resume after compaction with set=<absolute S>, checkpoint a cycle boundary, or respond to an explicit checkpoint request.
disable-model-invocation: false
allowed-tools:
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/explicit_run.sh peek *)"
  - "Bash(${CLAUDE_SKILL_DIR}/reference/checkpoint.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/reference/check_bundle.sh *)"
metadata:
  bundle: cycles
  version: "2.11.1"
---

# Cycle checkpoint

## Resume first — keep this protocol near the start

```bash
export PLAN_REF="${CLAUDE_SKILL_DIR}/../cycle-plan/reference" CHECKPOINT_REF="${CLAUDE_SKILL_DIR}/reference"
```

1. Resolve the registered checkpoint for `CLAUDE_CODE_SESSION_ID` in
   `${CYCLE_CHECKPOINT_REGISTRY:-$HOME/.claude/cycle-checkpoints}/<id>.path`.
   An explicit `set=<absolute S>` takes precedence. Without a valid pointer,
   use the exact set path from the approver's hand-off or the compact summary; if absent
   or ambiguous and a cycle is named, ask for `set=`. With no pointer and no
   cycle named in the summary, report 'no active cycle' and stop; do not ask
   for `set=`. Never select the newest file across sessions,
   search a sibling hub, or infer identity from cwd. Session IDs are best-effort.
   A fresh session without a pointer may read `<root>/.claude/cycle/next/` only when the approver names the cycle or path; never auto-select the newest.
2. First run `checkpoint.sh claim "$S"`, adding `--next <hub-path>` only to resume the set that published the offered hand-off. Stop on refusal. For `resume=moved`, restore the newest valid checkpoint with `checkpoint.sh resume-set "$S" --from-checkpoint <n>`. Keep the current RESUME when the snapshot is stale. Verify its identity and ledgered hashes as below. Run `checkpoint.sh write "$S"` to register this session and refresh the snapshot, then require `checkpoint.sh status "$S"` to report `CURRENT`. Then ask all listed decisions together under stops.md before other work.
   The result line precedes the current RESUME even when stale. `--check` tests structure only.
   For one field use `checkpoint.sh get "$S" Cursor` (or another exact key).
   For one ledger fact use `checkpoint.sh last "$S" '<literal prefix>'`. Neither query checks freshness.
   Follow [install.md](reference/install.md#resume-evidence) for the resume receipt check and `(hook absent)` fallback; never duplicate the hook line.
   Then read its checkpoint. Compare the snapshot's full
   SHA256 with the ledger/hand-off before trusting it. A stale snapshot is historical:
   use current RESUME, verify its identity and ledgered hashes under the cycle's
   rules, and refresh the checkpoint before any further cycle work.
   A missing pointer or changed session ID uses the same explicit-set path;
   it never resets a stage or recommissions work. A legacy/unstructured RESUME
   is read as-is with `sed -n '/^## RESUME$/,/^## /p' "$S/state.md"`.
   Never open `state.md` whole. The owner normalises legacy state only after verification.
3. **Re-invoke the named cycle skill with the Skill tool before continuing**,
   passing resume intent and this exact `$S`, not a new commission.
   Its body may have been truncated on compaction. Check the loaded supervisor model
   and `echo "$CLAUDE_EFFORT"` against `Pins:`; check every worker pin against
   the frozen commission. On mismatch hold and state the required session
   `/model` and `/effort` settings. Never change pins or settings here.
   Map `Cycle: plan-cycle` → `/cycle-plan`, `implementation-cycle` → `/cycle-implement`,
   `review-cycle` → `/cycle-review`, `spec-cycle` → `/cycle-spec` (the cycle kind, not the command name).
4. Resolve the same profile via
   [hub-context.md](../cycle-plan/reference/hub-context.md); `SPEC_REF`/`IMPL_REF`/`REVIEW_REF` are re-exported when the owning cycle skill is re-invoked (item 3). Verify frozen
   profile, map, commission/addenda and script hashes per [verification directories](reference/install.md#resume-evidence); preserve every binding
   ruling, open finding, worktree HEAD/chain and canonical-clean obligation.
   Reconcile unapplied worktree commits under cycle-implement before
   another item. Initially use only the files in `Read:` (at most five).
   Skip the notes reads unless `Read:` lists `@S/notes.md` and the file exists. List headings with `grep -n '^## ' "$S/notes.md"`. With no headings, read the legacy notes whole.
   Otherwise read any lines before the first heading with `sed -n "1,$((first-1))p" "$S/notes.md"` when `first > 1`.
   Select the newest section. For every decision, finding, deviation, risk and item ID cited in RESUME, expand ranges such as `DEV-1..7` into individual IDs.
   If any IDs are cited, use one lookup over all cited IDs, `grep -n -F -e "$id1" -e "$id2" … "$S/notes.md" | cut -d: -f1` (one `-e` per ID), and select every section containing a returned line number.
   Read each selected section once with `sed -n "${start},${end}p" "$S/notes.md"`, from its heading to just before the next (use `end='$'` for EOF).
   The checkpoint and skill instructions are bootstrap context. Expand only for
   a specific identity/authority/gate check, never replay the entire ledger.
5. Check **every** listed task first, even if the cursor is later than `launched`.
   For each `codex` task, read `explicit_run.sh peek "$S" <id>`.
   On `live`, the owning cycle waits on the existing run. Never relaunch.
   On `settled` or `gone`, hand back to the owning cycle for `explicit_run.sh status`.
   It follows the status line, waits on `running`, ledgers a `done/…` verdict
   and gates only `done/completed`. On `held` it stops for the approver.
   Neither `settled` nor `gone` invalidates an attempt or permits replacement.
   Checkpoint never runs `launch`, `wait` or `status`, writes no run file
   and declares no attempt invalid.
   Other background task IDs/log or exit paths belong in `Monitors:` too; apply
   their own completion contract, never mislabel a verification task a Codex attempt.
6. Hand control back to that cycle at the **last completed ledger stage** and
   its exact `Next:` action. A checkpoint is not approval, a gate result, or
   a new stage. Terminal sets remain stopped; resume needs the owning cycle's
   existing authority. On a verified active explicit-set recovery, the owner
   runs `checkpoint.sh resume-set "$S" <block-file>` and calls this skill to register the current session.

## Authority and write surface

After initializing its ledger, claim a new set with `checkpoint.sh claim "$S"` without `--next`, even when the commission carries `next=` as input evidence. Leave the producing set unclaimed by this session and close its fulfilled hand-off with `checkpoint.sh next --close <dest> "$S"`. A repeat claim by the same session returns `held`. Stop on refusal. A stale owner with no live runs permits `claim "$S" --takeover --reason <text>`. A fresh beat or live run also requires `--addendum "$S/addendum…"` naming the approver's ruling.

A set holds the fixed worktree of its kind with `checkpoint.sh worktree "$S" take <path>` and ends that with `give <path>` ([fixed worktree holder](../cycle-implement/reference/boundaries.md#fixed-worktree-holder)).

Freeze snapshots, prompts, briefs and patches with `checkpoint.sh freeze "$S" <files…>`. A repeat checks the ledgered digest. Keep an active adjudication writable. Publish captures with `checkpoint.sh capture "$S" <label> <repos…>`. Use the lowest unused `<label>_r<n>` for a repeat.

Inherit the caller; never adjudicate, launch Codex, edit deliverables, change
pins, commit, or commission more work. Guarded operations maintain `$S/.owner.lock`, claim history, beat, consumed markers and the RESUME hash. They do not cover `exact_capture.sh` output or a receipt written by hand: check the claim yourself first. Checkpoint publication writes `$S/checkpoint<n>.md`,
checkpoint-prefixed transient files, session pointer files (and their atomic
temporaries) in the per-user registry, and checkpoint/status lines in the
existing ledger, plus validation/publication of the owner's `$S/NEXT.md` to its exact hub hand-off path (and atomic temporary), or closing a consumed hub hand-off via `checkpoint.sh next --close <dest> "$S"`. This invocation grants the owning cycle that named pointer
side effect. The **owning supervisor**, under its cycle, runs `checkpoint.sh resume-set "$S" <block-file>` and updates
any existing notes/addenda before calling this skill; this skill does not
rewrite state content or invent missing decisions. No settings or CLAUDE.md
edits. Hook installation is a separate supervisor action described in
[reference/install.md](reference/install.md).

`status` reports owner, beat age and other session pointers after the block. Print the pointer/checkpoint identity and whether its
RESUME hash is current, then the current RESUME block. `clear` releases the claim and removes this completed set's registrations, retaining
immutable snapshots and the ledger. It neither completes nor cancels work.

## Boundaries and cost

| Boundary, after ledger + RESUME are current | Checkpoint |
|---|---|
| Every other stage boundary in the owning cycle | Optional |
| Plan Step 4, `FILED`, summary/corrections complete | Mandatory |
| Plan Step 6, frozen terminal RESUME before commit | Mandatory final snapshot, after commit checks clear completed work or release for an approver hand-off |
| Implementation Step 2.8, `item<k> commit`, application/post-checks complete | Mandatory (`stage=committed`) |
| Implementation phase close and record commit, checks complete | Mandatory (`stage=record committed`), uncited; terminal snapshot precedes commit |
| Review result filed, and immediately before a merge request | Mandatory; preserve PR/head/base/action and whether the request needs read-back |
| Every Claude→Codex handover, immediately after `launched`, frozen prompt + run task launched | Mandatory, including probes, helpers and REWORK attempts |
| Terminal stop/completion (including UNREVIEWED/ESCALATE close-out) | Mandatory final snapshot if state exists, then clear completed work or release for a hand-off |

After each mandatory checkpoint, run `"$CHECKPOINT_REF/session_budget.sh" "$S"` (one ledgered line, always exit 0). Follow [stops.md](reference/stops.md) for command output, pickup and text limits. At `BUDGET handoff`, checkpoint at the next safe boundary, publish NEXT with `Stop: offer`, give its one Paste line and continue this turn without notifying. At a genuine stop publish NEXT, call PushNotification (ledger `NOTIFY unavailable` if missing), print Decisions and Paste, then release last. Ignore `unknown`.

See [explicit-offer.md](reference/explicit-offer.md) for checkpoint-only cost and explicit-offer rules; never wait for `/compact` at ordinary boundaries or compact during a non-atomic application, gate or adjudication.

## Write the checkpoint

Use [reference/checkpoint-template.md](reference/checkpoint-template.md) to
normalise the owner's RESUME **without losing information**. Required keys appear once each; extra `Key: value` lines are allowed. It has
≤15 lines including the heading, ≤160 bytes per line, no blank padding or
`{{` placeholders. The snapshot adds five fixed stamp lines: ≤20 lines,
≤160 bytes each. Bytes are a conservative character cap. `@S/` means this
set; `@R/` means the recorded selected root. No shell evaluation. All paths
are explicit absolute paths or these aliases; typed path tokens have no
whitespace, `#`, `..` or punctuation suffix. If a path cannot be represented,
hold checkpointing and report the format limitation; do not rename live paths.

Keep all in-flight IDs and log/exit paths with kind suffixes inline; preserve HEADs, prohibitions,
decision/addendum numbers, open finding IDs and the next action. Dense
supporting detail may stay in existing, hash-ledgered notes/commission files
listed in `Read:`; inline obligations must still state their operative effect.
If five reads or the line caps cannot preserve the required state, stop the
checkpoint offer and have the owner consolidate its existing records. Never
truncate a ruling, collapse multiple tasks to “running”, or invent a second
authoritative summary. The live 2026-09-12 example needs normalisation; do not
retrofit an active set merely by installing this skill.

Follow the [joined rewrite/validation/write step](reference/checkpoint-template.md#validation-and-ledger): `status --check` before `write`, then `status` must report CURRENT.
See that reference for `ledger`, `--expect` and `--assert-frozen`.
Run after the successful rewrite and validation:

```bash
"$CHECKPOINT_REF/checkpoint.sh" write "$S"
```

Success: `CHECKPOINT <n> <sha256> checkpoint<n>.md` (exit 0); failure:
`FAIL <reason>` (exit 1). The result's path is **relative to `$S`**, deliberately:
long absolute scratch paths plus SHA256 exceed the 160-byte ledger cap (LC_ALL=C; a conservative character cap).
`write` appends its own result line (outside RESUME); never tee it a second time — append it manually only when the result reports the append failed.
Resolve the absolute path for the hand-off; the append does not advance the cursor.
Failure blocks any explicit compaction offer. Success snapshots RESUME bytes once with a UTC
stamp and hashes; do not edit a published snapshot. RESUME stays the single
authority, and a moved RESUME invalidates the snapshot. No parallel writer to
one `$S`; pointer publication is atomic. One active set per session; switching
sets updates that session's pointer and retains the prior snapshots. Every
existing pointer for this exact set also follows its newest snapshot.

On a legacy set without a claim or session ID, `write` still makes a snapshot stamped `unregistered`;
tell the approver that hooks cannot discover it, use explicit `set=` in both hand-off
and resume. Do not invent a session key or fall back to another session's
pointer. After completing the work, call `checkpoint.sh clear "$S"` last. With `.owner/`, it records `CLEARED set-registrations` before releasing the claim. Without `.owner/`, the owner ledgers the printed result. This removes registrations for this set, not its forensic files.

## Next-session hand-off — owner writes, helper validates

At every terminal state and every stop for the approver, the owner writes `$S/NEXT.md`
using [next-session-template.md](reference/next-session-template.md), then runs
`"$CHECKPOINT_REF/checkpoint.sh" next "$S" "$CYCLE_HUB_ROOT/.claude/cycle/next/${S##*/}.md"`.
It returns `NEXT <sha256> <hub-relative path>` or `FAIL <field>: <reason>`;
in a claimed set, publication records `NEXT <sha256> own`. Append that receipt manually only if publication reports an append failure. Without `.owner/`, ledger the printed result (over 160: split into numbered lines or a `notes.md` pointer via `ledger`).
If work remains and the session stops with this hand-off, run `checkpoint.sh release "$S"` as the final action. If continuing, retain the claim and refresh NEXT at each later safe boundary. Refresh whenever the described state changes; a post-commit checkpoint alone does not. Cover reviewed/unconverged/UNREVIEWED, complete/stopped/
incomplete, R-1 holds, pending plan gates, ESCALATE dispositions, awaited
addenda and approval-gate stops (`$CYCLE_GATE_NAME`). Before `$S` exists the failure report is the hand-off;
transient `/effort` or `/model` holds need none. Before a valid snapshot, state why.

The owning cycle includes the exact hub path in its terminal/record commit
(including a stable PR receipt under
[branch-pr-lifecycle.md](../cycle-plan/reference/branch-pr-lifecycle.md));
[install.md](reference/install.md#record-publication) defines ordering
and cross-repo filing. No bare staging. Close a fulfilled follow-on with the
`checkpoint.sh next --close <dest> "$S"` two-line stub. Publish a fresh hand-off for further work.
`next=` is input evidence: preserve already-done work and frozen pins, but
never replace the approver's verbatim commission or reserved authority.

## Explicit `/cycle-checkpoint` only — end that turn with this fixed block

See [explicit-offer.md](reference/explicit-offer.md) for the fixed offer block and wait protocol; use this block only on an explicit request and never skip the owning cycle's complete review or patch.
