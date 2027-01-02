---
name: cycle-implement
description: >-
  Execute explicitly commissioned phases of an approved plan on its recorded branch with Opus supervision, isolated implementation and independent review. Close out tasks, issues, risks, further work, existing docs and trackers, and publish or record pending PR delivery with CI evidence; never expand into follow-up work automatically.
model: claude-opus-5-6
argument-hint: "<governing plan> [root=<git-root>] [profile=<path>] [branch=<recorded-name>] [phases=...] [supervisor=medium|high|xhigh|max] [codex=medium|high|xhigh|max] [reviewer=high|xhigh|max] [helper=auto|off] [next=<path>] [track=quick|standard|full]"
when_to_use: User explicitly commissions execution of named phases of an approved plan.
disable-model-invocation: false
allowed-tools:
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-spec/reference/spec_check.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/explicit_run.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/local_lane.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/tier_route.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/capture.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/exact_capture.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/gate.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/file_round.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/validate_review.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/reference/reset_probes.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/reference/tested_bytes.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-checkpoint/reference/checkpoint.sh *)"
metadata:
  bundle: cycles
  version: "2.12.0"
---

# Implementation cycle — execution, independent review and close-out
Before preflight, stop on an unknown track value with exactly `track must be quick, standard or full. Nothing was started.` With no `track=` on a fresh commission, recommend and ask under tracks.md before framing. With frozen `CYCLE_TRACK_MIN`, follow [tracks.md](../cycle-plan/reference/tracks.md) to apply its item acceptance and no-plan hand-off. Otherwise follow the skill's existing procedure unchanged.

Follow [stops.md](../cycle-checkpoint/reference/stops.md) for command output, pickup and text limits. At `BUDGET handoff`, checkpoint at the next safe boundary, publish NEXT with `Stop: offer`, give its one Paste line and continue this turn without notifying. At a genuine stop publish NEXT, call PushNotification (ledger `NOTIFY unavailable` if missing), print Decisions and Paste, then release last.
After compaction: complete `cycle-checkpoint resume` and re-invoke this skill via the Skill tool once for the same set; if already reloaded for this recovery, verify pins and continue.

One Opus supervisor decomposes an approved plan, one pinned implementer creates each serialized change set in an isolated worktree, and a separate Sonnet (documentation) or Opus (everything else) worker reviews each item; Fable reviews no item (D-FIR-1) and makes one bug check per phase that held a specialist item (D-FIR-3). The supervisor admits only directly verified work. A worker report is evidence, never verification. Every terminal outcome includes task, issue, risk, further-work and documentation close-out; documentation is brought current here, not by a later cycle-docs run (D-CSC-5).

Continue the **same branch and PR recorded by cycle-plan**. Read [branch-pr-lifecycle.md](../cycle-plan/reference/branch-pr-lifecycle.md) at preflight for per-repo branches, resume and publication. Accepted work lands only on the recorded integration branch. `pr=auto` is the sole mode: commit on the branch and publish under existing authority or record `PR: pending — <reason>`. Opus owns Git/PR operations and CI collection. Merge, release and deployment retain their separate gates.

Claim a new set with `checkpoint.sh claim "$S"` without `--next`, even when the commission carries `next=` as input evidence. Leave the producing set unclaimed by this session and close its fulfilled hand-off with `checkpoint.sh next --close <dest> "$S"`. On resume, claim first. Use `--next <hub-path>` only to resume the set that published that hand-off. Stop on refusal. Freeze snapshots, prompts, briefs and patches with `checkpoint.sh freeze "$S" <files…>`. For repeated captures use the lowest unused `<label>_r<n>`. Finish completed work with `checkpoint.sh clear "$S"`, which releases the claim itself. For a stop with a hand-off, including a terminal wait for the approver, run `checkpoint.sh release "$S"` last. Use only one.

## Workspace binding and resolved pins
Resolve [hub-context.md](../cycle-plan/reference/hub-context.md) first: the workspace profile supplies repository identity, paths, approval ownership, protected boundaries and local procedures. `root=` selects a hub or standalone repo; `hub=` remains an alias. Editing these instructions does not itself commission an implementation cycle. Shared CLI commands: [codex-invocation.md](../cycle-plan/reference/codex-invocation.md); Claude launch/resume checks: [claude-roles.md](../cycle-plan/reference/claude-roles.md).

- Astra implementation defaults to `codex=medium`; Opus supervision defaults to `medium`; all review workers default to `high`; the Sonnet documentation worker pins `high`. Resolve explicit `supervisor=`, `codex=` and `reviewer=` overrides in the commission. Higher efforts only when requested; no `ultra` or silent substitution. Sol has the bounded exceptions below. A supervisor override never changes a worker's pin.
- Except for standard supervisor acceptance in tracks.md, each item receives one independent review of `CHANGE-SET` and `ASSESSMENT` after Opus's direct checks pass; closure rounds follow only while a sustained BLOCKER or MAJOR stays open, up to four rounds per item (D-QT-3, 2026-09-23). Select the reviewer under [worker-routing.md](../cycle-plan/reference/worker-routing.md). No extra Codex cross-review unless the plan requires it. Fable reviews no item unless the approver's commission names it as that item's reviewer (worker-routing.md, D-FIR-1); no Fable confirmation follows a valid item review. The implementer never commits; Opus commits accepted items and applies them to canonical through Step 2.8.
- Approval defaults to `never`. Containment includes protected read/write policies, isolated worktrees, serialized items, target captures at every boundary, all-repository captures at cycle open/close and persisted-session forensic evidence on suspicion. No bypass sandbox or inferred host repair.

See [roles.md](reference/roles.md) for strict role pins and a fresh independent reviewer of the full patch and assessment; never reuse the author as reviewer.

| Role | Pin and responsibility |
|---|---|
| Supervisor | new launches use `claude-opus-5-6`. This release accepts `claude-opus-5-6`, `claude-opus-5-5`; verifies and commits, never authors deliverables |
| Codex implementer | `gpt-6.3-astra`, `medium`, isolated workspace-write; never commits, pushes or delegates |
| Sol helpers | `gpt-6.2-sol` `medium` extraction, evidence, synthesis and settled docs; no acceptance authority |
| Factual helper | `source-reader` / `claude-haiku-5-5` `low` for suitable small supervisor lookups; extraction when Codex is unavailable; Sol `medium` for batches and synthesis; no authorship, review or acceptance |
| Local helper | `localai` (profile-enabled, default off) Gemma `--schema` extraction, `embed`/`rank` pre-checks, file-to-file summaries; evidence only; Sol `medium` fallback, then Haiku when Codex is unavailable; [local-lane.md](../cycle-plan/reference/local-lane.md) |
| Registered Claude worker | `implementation-worker`, `claude-sonnet-5-6`, `high`; fallback for settled session-repo docs when the Sol docs-helper lane is unavailable, session repo worktree only |
| Independent reviewer | Fresh `implementation-reviewer-sonnet` for routine docs / `implementation-reviewer-opus` for every other item, `high`; a fresh `implementation-reviewer` (Fable, `high`) runs only the phase bug check (worker-routing.md, D-FIR-3) |

## Input, names, caps

- **Input**: one governing plan plus the approver's explicit commission of named phases, copied verbatim to `commission.md`; execute only those phases, in the plan's order. A **closed** plan gate passes with its record cited; a **delegated-conformance** gate is checked and recorded; a **pending** gate whose plan entry carries a defensible recommended default proceeds on it PROVISIONALLY under [provisional-decisions.md](../cycle-plan/reference/provisional-decisions.md) (D-QT-4, 2026-09-23); one without such a default, one classed EXPENSIVE and not yet ruled, or one naming a reserved action, stops until the approver's in-session decision lands as a numbered addendum. Before a pending plan gate awaits its addendum, publish the next-session hand-off under cycle-checkpoint, retaining the gate and recommended default; before `$S` exists the failure report is the hand-off.
- **Names**: `<C> = YYYY-MM-DD_<plan-slug>_execution`; `$S = $CYCLE_SCRATCH_ROOT/implementation-cycle/<C>/`. One durable execution record: `<EXEC_AUDIT_DIR>/<C>_record.md` (plan owned by the selected root, including a standalone repo) or `<repo>/<REPO_EXEC_AUDIT_DIR>/<C>_record.md` (member-repo plan). Verbatim reviews file beside it as `<C>_item<k>_xrev<n>_second_opinion.md` through `file_round.sh`; the record points to them. Fine-grained artifacts stay in `$S`.
- **Serialization**: one work item in flight; the next item's prompt may be prepared while Codex runs.
- **Caps**: three implementer attempts per assessment — the initial implementation and each cross-review rework count separately — then ESCALATE; up to four cross-review rounds per item (round 1 full, later rounds closure-focused; a further round runs only while a sustained BLOCKER or MAJOR is open or a closure row is NOT-LANDED/REGRESSED; D-QT-3), three attempts per round.

## Write surface and boundaries

See [boundaries.md](reference/boundaries.md) for frozen write/read scopes, protected surfaces and exact-path commits; never infer base-branch push, publication, merge or live-action authority.

## Context economy — how the supervisor spends its own tokens

Invoke [cycle-checkpoint](../cycle-checkpoint/SKILL.md) at the boundaries in its table (FILED/commit/phase close; every `launched`); other stage updates need no checkpoint — the PreCompact guard refuses a stale one.

Read [token-economy.md](../cycle-plan/reference/token-economy.md) once at framing. Use Sol `medium` for a useful batch before Opus repeats its broad source reading. Use `source-reader` for suitable small supervisor lookups; extraction when Codex is unavailable, under worker-routing.md: freeze an under-100K brief with protected-data exclusions and full coverage, record observed pins and independently open decisive anchors. Scripts keep raw outputs on disk while preserving exit status and source provenance; no test is accepted from a helper's summary alone.

- Opus owns tests, hash checks, reproduction, adjudication and filing; it may delegate bounded evidence/prose work under sol-helper.md. The selected reviewer receives the item prompt, complete patch, relevant source and concise evidence, not the supervisor's conversation or raw test logs. Do not start an independent review of a known-red attempt; fix it first. One item review supplies the item's final substantive check, apart from the phase bug check (D-FIR-3); phase-close counts and routine result verification remain Opus work.
- Read a report or review once normally, revisiting a section for a concrete gap; read the governing plan whole once at framing and by section afterwards; read an item's patch in full (that is assessment). Do not dump capture files or Codex logs; inspect bounded evidence when a gate failure or contradiction requires it.
- Ledger the result lines from `checkpoint.sh capture`, `gate.sh` and the short FILED line in 2.7.
- `state.md` lines ≤ 160 characters. Write narrative in `$S/notes.md` under `## ` headings naming the phase, item or decision ID it concerns, newest last, with only an optional title line before the first heading. Reserve lines starting with `## ` for section headings. Indent quoted headings and blocks, inside a fence too, so no quoted line starts with `## `. The `## RESUME` block (≤ 15 lines) at the top is published with `checkpoint.sh resume-set "$S" <block-file>` at every stage boundary. On resume follow cycle-checkpoint’s bounded notes reads. Read the RESUME copy with `checkpoint.sh get "$S" Pins` and check the supervisor model and effort against the ledgered pins (claude-roles.md).
- A heartbeat or wait turn is one line and at most the output read or re-arm call.

## Step 0 — preflight

```bash
export PLAN_REF="${CLAUDE_SKILL_DIR}/../cycle-plan/reference" IMPL_REF="${CLAUDE_SKILL_DIR}/reference"
```

If the retired publication argument is given, stop before preflight with exactly:
```text
pr=off is retired (D-CSR-3): cycles always commit on their branch and publish or record 'PR: pending — <reason>'; remove the argument.
```

Any failure reports and stops. Before every approval stop, publish the next-session hand-off (write, validate, copy to the working tree); commit only at existing record/terminal commits by exact path. Before `$S` exists the failure report is the hand-off; transient `/effort` or `/model` holds need none. If no snapshot is possible, state why without claiming a passed preflight.

1. See [preflight.md](reference/preflight.md) for the model gate; resolve and verify all role/effort pins before framing.
2. See [preflight.md](reference/preflight.md) for containment, frozen hashes and the capture integrity gate.
3. See [preflight.md](reference/preflight.md) for conditional host/runtime/data rules; record authority before touching those surfaces.
4. See [preflight.md](reference/preflight.md) for CLI/auth/trust and fixed-worktree checks; never infer configuration changes.
5. See [preflight.md](reference/preflight.md) for the active-hook stop rule.
6. See [preflight.md](reference/preflight.md) for set creation, verbatim commission and immutable numbered, hash-ledgered addenda.
7. See [preflight.md](reference/preflight.md) for branch/context freezing and R-1; publish NEXT before an approval hold.
8. See [preflight.md](reference/preflight.md) for immutable canonical and protected baselines before workers.
9. See [preflight.md](reference/preflight.md) for the read-only `-a never` probe and zero-bwrap gate; any miss stops.
10. See [preflight.md](reference/preflight.md) for the isolated write probe and exact-change gate; any miss stops.

## Step 1 — frame
When `next=<path>` is present, Opus reads it before framing as input evidence, copies its already-done list into the context pack (`$S/manifest.md` here), and still records the approver's verbatim commission; it grants no reserved authority.
Opus reads the profile's mandatory policy, status and decision sources, the governing plan and each target repository's instructions. Sol `medium` may collect remaining relevant docs/source/evidence as one bounded batch; Opus checks decisive anchors instead of repeating the scan. Run the protected-surface inventory check above. Identify existing task IDs, document/trackers affected, close-out destinations and their append-only rules before authoring starts.

Apply [spec-use.md](../cycle-spec/reference/spec-use.md) to item framing, patch scope and review. Publish `$S/manifest.md`: for every item — id; phase; lane; role; model; tier; reviewer agent/model/effort (or standard supervisor acceptance per tracks.md) and routine/specialist classification with the per-trigger `yes|no — <reason>` checklist from worker-routing.md; workdir (fixed worktree, or harness worktree for Claude); expected parent; declared write scope; declared read scope and Appendix-B rows; expected churn; acceptance criteria traced to the plan; verification commands; dependencies; provenance gate (runtime/source identity appropriate to the repository; documentation → git root + content hashes); affected existing task IDs and documentation. Also freeze close-out bookkeeping paths and destinations. Ledger `framed` with the manifest hash. Report, record and refresh the [per-phase estimate](reference/throughput.md#per-phase-estimate) for the commissioned work. Include the plan's Branch and delivery table, intended scope of each PR, required CI contexts/local fallback, publication authority and per-repo dependencies. Expected parents are heads of the recorded cycle branches, never an assumed default-branch HEAD. Settled documentation in any repository uses the Sol docs-helper (D-MIX-1); for the session repository the Sonnet `implementation-worker` is the recorded fallback when Sol is unavailable or unsuitable, otherwise Astra. Never use both authors for one attempt. Other Codex items pin Astra. Freeze the model and tier per attempt and pass them to both `explicit_run.sh launch` and `gate.sh`.

## Step 2 — serialized work-item loop

Item `item<k>`, attempt `a`, artifacts `$S/item<k>a<a>_*`; `test ! -e … &&` before creation (`set -e` does not stop a sequence in the Bash tool); no name reused.

1. **Prepare and capture.** Verify canonical symbolic branch and HEAD against the branch map and expected parent.
   Codex lane: validate that parent. Before every `git worktree remove` or `add` of `<root>`, in each item, attempt and session, run `checkpoint.sh worktree "$S" take <root>` ([fixed worktree holder](reference/boundaries.md#fixed-worktree-holder)); unless it prints `WORKTREE ok` or `held`, remove nothing and stop.
   After `held`, prove that an existing worktree is the ledgered one. Then `git worktree remove --force` it if it exists, `git worktree prune`, and create it with
   `git worktree add --detach <root> <parent>`; verify HEAD and cleanliness.
   REWORK attempts keep the worktree as it stands (2.2). Claude lane: validate canonical; the harness creates the worktree at spawn. Then `checkpoint.sh capture "$S" item<k>a<a>_pre <canonical target> <record repo>` and
   `checkpoint.sh capture "$S" --protected item<k>a<a>_pre_protected.txt <canonical target>`.
2. **Freeze the prompt or brief** from `reference/implementer-prompt.md`
   (first attempt) or its REWORK delta section (later attempts: the sustained
   defects and the original criteria; the worktree continues from its current
   state), or `reference/worker-brief.md`; `grep -c '{{'` prints 0; sha256
   ledgered.
3. **Launch** the Codex lane in the background with `explicit_run.sh launch "$S" item<k>a<a>`
   under codex-invocation.md. Use the frozen `--role` and `--tier` (Astra
   `primary` for substantive implementation or Sol/medium `docs-helper`),
   `--sandbox workspace-write --workdir <worktree> --out item<k>a<a>_report.md`.
   Apply the prelaunch shadow rows and author line forms in [tier-routing.md](../cycle-plan/reference/tier-routing.md) for either lane.
   Codex lane: ledger `launched <id> wait=run task=<harness task id> run=<12hex|unknown> pid=<pid|unknown>`, run `checkpoint.sh resume-set "$S" <block-file>` and invoke `cycle-checkpoint` (checkpoint-only; never wait for a `/compact`). Wait for task completion or use `explicit_run.sh wait` per codex-invocation.md. A long round is waited for, never killed. Stop for the approver on `held`.
   Claude lane: spawn the registered worker with the brief; on return, locate
   and verify its worktree before anything else.
4. **Gate** the Codex lane only after ledgering `done/completed` under codex-invocation.md:
   `gate.sh $S/item<k>a<a>_stdout.log --sandbox workspace-write --workdir <worktree> --model <frozen model> --tier <frozen tier> --exit … --output …`
   → PASS. Claude lane: verify model/effort and file-only tool use under
   claude-roles.md, plus the worktree root/base gate; no Codex banner gate.
   Either lane's report must not describe browsing, delegation, subagents,
   media generation or a denylisted read. A bwrap count > 0 is inspected per
   codex-invocation.md R-4(b): helper-origin voids and stops for the approver,
   assessor-origin is ledgered.
5. **Measure the change set** (unconditionally, before any verdict). In the
   worktree: `git add -A`; ledger `item<k>a<a> tree <40hex>` from `git write-tree`; `git diff --cached --name-status <parent>` is the
   measured change set. Apply the tracks.md name checks and stop on a match its grant does not cover. Otherwise make
   `git diff --cached --binary --no-ext-diff --no-textconv --no-color <parent> > $S/item<k>a<a>_changeset.patch`
   (ledger `item<k>a<a> changeset sha256 <64hex>`) its frozen content. Post-capture:
   `checkpoint.sh capture "$S" item<k>a<a>_post <canonical target> <record repo>` and
   `--protected`; `checkpoint.sh capture "$S" --compare` pre vs post must print `IDENTICAL`
   for both (the worktree is not canonical). **Write-scope gate**: every
   measured entry is inside the declared scope or matches declared churn
   (churn is unstaged with `git reset -q -- <paths>` and removed, never
   committed); anything else voids the attempt — ledger the offending paths (and `route-void item<k>a<a>` in a set with routing bindings), log a completed explicit run with `explicit_run.sh reject "$S" item<k>a<a> --why write-scope`,
   recreate the worktree at the parent (`take` first, as in 1), recommission or ESCALATE.
6. **Assess.** Use [generated facts](reference/throughput.md#generated-facts) for assessments and fix briefs. Verify every criterion directly: run the manifest's commands,
   read the full patch, exercise changed behaviour, render UI. For Python, use the plan's interpreter with worktree source/import identity
   asserted; for other stacks, prove equivalent worktree/build provenance.
   Use the target repository's prescribed offline validation commands. Record evidence and exactly **ACCEPTED / REWORK / ESCALATE** in
   `$S/item<k>_assessment.md`. REWORK → 2.2 with a delta prompt; three
   attempts for one assessment → ESCALATE.
   Start every check capture (including preflight and plan-level) with the
   verbatim command, working directory, `git rev-parse HEAD` and interpreter.
   For items (reference/throughput.md), record the tested_bytes.sh line in the
   header just before the run and after the full output just before the exit code.
   With no item change set, put `tested-bytes: n/a — no item change set` in the
   header and retain full output and exit code. Keep captures under `$S`;
   captures taken before `$S` exists are copied in at set creation.
   Before citing the capture path and SHA-256, the supervisor reads the header,
   checks command and HEAD against the claim and, for item checks, requires two `match` lines
   with each `frozen=` equal to the attempt's ledgered change-set hash.
   Before an ESCALATE awaits disposition, publish the next-session hand-off with accepted items, the blocked item and recommended default.
7. **Independent cross-review.** For standard supervisor acceptance, follow tracks.md instead of the reviewer steps below. Otherwise, after 2.6 is ACCEPTED, confirm the manifest's
   reviewer classification and per-trigger checklist against the measured patch under worker-routing.md.
   Freeze the assessment and evidence (criteria, commands, exits, results,
   source/import provenance, evidence paths; no denylisted bytes). Run
   tested_bytes.sh on the item worktree with the 2.5 parent and frozen patch
   (reference/throughput.md). Require `match` before cross-review. On
   `mismatch`, return to 2.5 to remeasure and reassess first.
   Copy the current assessment to the immutable attempt-specific
   `$S/item<k>a<a>_assessment.md`; review this copy, not the mutable current
   assessment. Referenced verification files are likewise immutable snapshots.
   Build `reference/cross-review-prompt.md` for both `CHANGE-SET` and
   `ASSESSMENT`, including input hashes, check results and the frozen reviewer
   identity, classification and per-trigger checklist.
   Coordinates `item<k>_xrev<n>a<a>`. Launch the selected registered reviewer under
   claude-roles.md, save its final response verbatim, and verify the observed
   model/effort, permitted tools and unchanged reviewed inputs/worktree.
   These are Claude checks, not the Codex-banner `gate.sh`. Run the unchanged
   validator with `--mode raw --cite-backing --object CHANGE-SET --object ASSESSMENT`
   (rounds ≥ 2 pass `--prior`). Invalid output or role/tool failure voids the
   attempt; retain it, retry within the three-attempt cap, then ESCALATE.
   Adjudicate every finding singly (SUSTAINED /
   SUSTAINED-AS-MODIFIED / REJECTED, evidence required; severity, cost and disposition per [autonomy.md](../cycle-plan/reference/autonomy.md); one reproduction may
   serve several findings) in `$S/item<k>_xrev<n>_adjudication.md`. Run `rounds.sh stat` and, from round 2, `rounds.sh stall` under [round statistics, stalls and stops](../cycle-plan/reference/review-round.md#round-statistics-stalls-and-stops). File the
   review with `file_round.sh` using a separate copy of the rulings, `$S/item<k>_xrev<n>_audit_header.md`, as header. Ledger `FILED item<k>_xrev<n> review_sha256=<64hex>`. A sustained **BLOCKER or MAJOR** with a
   determined correction → REWORK (2.2) and, unless a CHEAP MAJOR qualifies for measured small-correction closure, a closure round (`xrev<n+1>`,
   same reviewer, closure table plus new BLOCKER/MAJOR only) after the
   rework while the four-round cap allows; a sustained BLOCKER whose
   correction needs an approver decision → ask at once (D-QT-5), never a
   rework on a default nor deferred to the cap;
   sustained MINOR → fixed in the rework when CHEAP, else backlog ([autonomy.md](../cycle-plan/reference/autonomy.md)), closed by
   supervisor verification without another reviewer round; an
   assessment-only finding revises the assessment. Opus directly verifies
   MINOR corrections against the sustained finding, reruns affected checks
   and remeasures the final patch; record its hash and the delta from the
   reviewed patch. An unrelated change or an unverified correction cannot
   inherit acceptance. Cap reached with a BLOCKER or MAJOR open → ESCALATE.
8. **Apply and commit** (after ACCEPTED and a closed review or completed standard supervisor acceptance). In the
   worktree: `git commit --only -- <measured paths>` with the item's
   message; record the hash. Never preset a commit date later than the time of the commit. Before application, require canonical symbolic
   branch = the recorded cycle branch and HEAD = the frozen expected parent;
   any movement stops application for reconciliation. In that canonical branch:
   `git diff --quiet HEAD -- <measured paths>` and
   `git diff --cached --quiet -- <measured paths>` (in-scope paths clean,
   else stop for the approver); ledger `git diff --cached --name-only` (pre-existing
   staged entries); then `git cherry-pick --ff <hash>` (only from the verified
   expected parent; never replay onto a moved or default branch). Post-check:
   `git diff-tree --no-commit-id --name-only -r HEAD` equals the measured
   path set; the pre-existing staged list is unchanged; `checkpoint.sh capture "$S" item<k>a<a>_post_r<n>` post-
   commit on target and record repo differs from post-capture by exactly the
   commit. Ledger `route-patch item<k>a<a> sha=<64hex>` first in a set with routing bindings, then `item<k> commit <40hex>`. Any failure:
   `git cherry-pick --abort`, re-check the staged list, stop for the approver — never
   a manual repair. Claude-lane items: the same steps in the harness
   worktree.
   After `item<k> commit` and completed application/post-checks, run `checkpoint.sh resume-set "$S" <block-file>` and invoke `cycle-checkpoint` (checkpoint-only; auto-compaction may cut anywhere after this).

## Deviations

See [reserved-authority.md](reference/reserved-authority.md) for deviation classification and numbered addenda; a deviation with a defensible recommended default inside the commissioned phases and reversible on the cycle branch is carried PROVISIONALLY only when classed CHEAP (EXPENSIVE stops for a ruling) under provisional-decisions.md (D-QT-4), never silently — except a decision that resolves a sustained BLOCKER, which is asked at once (D-QT-5); publish NEXT before awaiting decisions.

## Phase close, record, terminal stops, resume

At phase close follow the notes read in terminal-states.md. Before closing a phase that held a `specialist` item, other than the last commissioned phase, run the one-round Fable phase bug check in [worker-routing.md](../cycle-plan/reference/worker-routing.md) (D-FIR-3). See [terminal-states.md](reference/terminal-states.md) and [closeout.md](reference/closeout.md) for phase close, terminal states, governing-plan updates and resume; verify branch/HEAD, use exact-path record commits, preserve append-only audits and forward-only corrections, and publish NEXT at every stop.

## Reserved to the approver — never decided here

See [reserved-authority.md](reference/reserved-authority.md) for reserved decisions; never waive a failed gate or infer authority.

## Failure modes

See [failure-modes.md](reference/failure-modes.md) for holds, void attempts and ESCALATE; follow-up records never commission further work.
