---
name: cycle-spec
description: >-
  Turn a commissioned narrative into a traceable behavioural specification. Assemble observable clauses, review them independently against the narrative, and deliver the spec and its review record on a draft PR.
model: claude-opus-5-6
effort: high
argument-hint: "<narrative path> [root=] [profile=] [depth=light|full] [sources=<path>,…] [name=<feature>] [next=<path>]"
when_to_use: User asks for a reviewed specification from a requirements narrative.
disable-model-invocation: false
allowed-tools:
  - "Bash(${CLAUDE_SKILL_DIR}/reference/spec_check.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/capture.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/explicit_run.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/tier_route.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/research_lane.sh resolve *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/local_lane.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/gate.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/validate_review.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/rounds.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-plan/reference/file_round.sh *)"
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-checkpoint/reference/checkpoint.sh *)"
metadata:
  bundle: cycles
  version: "2.10.0"
---

# Spec cycle

## Commission and set

1. Accept only the argument hint. For an unknown argument (including `track=`, `supervisor=`, `rounds=`, `research=` or `helper=`) or an unknown depth, stop before preflight with exactly `Invalid cycle-spec arguments. Nothing was started.`
2. Bind the workspace and `SPEC_DIR` under [hub-context.md](../cycle-plan/reference/hub-context.md). Bind `SPEC_REF=${CLAUDE_SKILL_DIR}/reference`, `PLAN_REF=${CLAUDE_SKILL_DIR}/../cycle-plan/reference` and `CHECKPOINT_REF=${CLAUDE_SKILL_DIR}/../cycle-checkpoint/reference`.
   Resolve input paths and read grants before opening them. Before creating the set, the supervisor checks that the narrative path has no symlink in any component and names a readable regular file of at most 4 MiB containing valid UTF-8. If any check fails, stop with exactly `Invalid cycle-spec narrative. Nothing was started.`
   Use the plan slug rule for `name`; by default strip the narrative filename's final extension, lowercase ASCII letters, replace runs outside `[a-z0-9_]` with underscores and trim leading underscores. Require a valid nonempty slug. Stop on an existing entry (including a dangling symlink) at `<SPEC_DIR>/<name>.md`.
3. Follow [cycle-plan](../cycle-plan/SKILL.md) Step 0, its write surface, claim, checkpoint and recovery procedure with these substitutions: document = the spec; audits = `<name>_spec_review.md` then `<name>_spec_review_round<n>.md` in `PLAN_AUDIT_DIR`; set `S=$CYCLE_SCRATCH_ROOT/spec-cycle/<B>`, `B=YYYY-MM-DD_<name>_spec`; RESUME `Cycle: spec-cycle`.
   Use the plan reference directory for shared scripts. On a fresh set resolve research with `--profile <absolute profile> --mode off`. On pickup verify and reuse those frozen off bindings. Every launch is read-only, including probes, assembly and revision. Follow [stops.md](../cycle-checkpoint/reference/stops.md) for pickup, notification, text limits and terminal release or clear.

## Frame and draft

4. Frame under cycle-plan Step 1, including any incoming hand-off. Copy the original narrative bytes into a fresh file in the set. Compare against the original and use `checkpoint.sh freeze "$S" <copy>` to ledger its SHA-256.
   Supply that frozen copy and the original path/hash to the drafter and reviewer. For an external or untracked narrative, state the path and reproducibility limit in both the summary and hand-off. Never copy the narrative into the repository.
5. Use [spec-template.md](reference/spec-template.md) for headers, permanent clause IDs, sections and coverage. Record the original path and frozen hash in `Source narrative:`. Start at the requested depth, or light when omitted.
   The Sol `plan-helper` assembles from the frozen narrative, named sources and template under cycle-plan Step 2. Use its recorded fallbacks; Fable `plan-drafter` contributes only to a recorded design gap at full depth. Build each assembly or revision prompt from [spec-draft-prompt.md](reference/spec-draft-prompt.md); `grep -c '{{'` must print 0 before freezing. For any Claude drafting role request the text as its response; the supervisor stages it in the set. Hold if the selected role cannot operate read-only.
   Each clause describes behaviour and an observable acceptance check, free of implementation. For a narrative gap, enter a PROVISIONAL [Open decision](../cycle-plan/reference/provisional-decisions.md) and cite its ID from dependent clauses. A fact from `sources=` can enter only through an Open decision, never directly as a clause source. Account for each non-requirement passage under Not specified with its reason.
6. **Spec gate.** After every revision, immediately before each review snapshot and before committing, run `"$SPEC_REF/spec_check.sh" "$spec" --narrative "$narrative"` against the original path. Require exit zero and ledger the entire `SPEC ok` line.
   A changed narrative holds the cycle until a new commission or numbered addendum authorizes the new hash. For an addendum, freeze a new copy, preserve the prior copy and refresh the affected pack, sources and spec before checking again.
7. After each passing spec gate and after each adjudication, read the spec's `Depth:` header. If it says `light` and the gate line shows more than 25 live clauses, use `checkpoint.sh ledger "$S"` to record `DEPTH light -> full clauses=<n>` with the live count. If a BLOCKER was sustained at light depth, record `DEPTH light -> full blocker=<ID>` with its finding ID instead.
   Once the ledger write succeeds, set the header to `Depth: full` and repeat the spec gate. Never lower the depth. Rounds already made count toward the full cap.

## Review, adjudicate and file

8. Use cycle-plan Steps 3–4 for the frozen snapshot, attempts, launches, gates, evidence and filing. Assemble [spec-review-prompt.md](reference/spec-review-prompt.md) from the shared prompt as directed there.
   Fill the snapshot's absolute path, SHA-256, revision R, canonical spec path, S, frozen narrative path, approver and date, binding and provisional decision lists, object labels (`SPEC`, `NARRATIVE` in order) and round number N.
   Select the applicable round blocks. For closure supply filed audit and adjudication paths and the previous roundstat's exact prior_open IDs. Check all paths and zero remaining placeholders before freezing.
9. Launch the independent Astra primary at high under [explicit-run.md](../cycle-plan/reference/explicit-run.md). At the validator gate use `"$PLAN_REF/validate_review.sh" "$review" --round "$n" --mode raw --cite-backing --object SPEC --object NARRATIVE` (the wrapper runs `validate_review.py`); from round 2 also pass `--prior` per [review-round.md](../cycle-plan/reference/review-round.md).
   Check each Claim begins with its review class. Use the cycle-spec parts column and stem for `rounds.sh stat`, closure and stall.
10. Adjudicate before choosing the next round. Apply the depth rule to the adjudicated severity. Ask immediately when correcting a BLOCKER needs the approver's choice. Apply the spec gate and count rule to revised bytes.
    At light depth run one valid Astra round and verify corrections directly, with evidence-backed plan-verify closure rows and refreshed stat. At full depth use the plan round cap and convergence rules of review-round.md. File each valid review verbatim with `file_round.sh` at its routed audit path and put its summary in the spec's Review and adjudication section.

## Finish

11. Use the literal review-round status forms with `cycle-spec`. Follow cycle-plan Step 6 and [branch-pr-lifecycle.md](../cycle-plan/reference/branch-pr-lifecycle.md) for the final capture, exact-path commit on the fresh cycle branch and draft PR.
    Use the commit message `docs: add <name> spec (cycle-spec: <R> rounds, <a>/<b> sustained)`, or for zero valid rounds `docs: add <name> spec (cycle-spec: UNREVIEWED)`. Put the Branch and delivery table from branch-pr-lifecycle.md, including its `PR title:` row, in a subsection of Review and adjudication. The default title is `docs: add <name> spec`. The later plan reads branch and base there.
    Record the PR (or pending reason) under Review and adjudication using the shared delivery receipt procedure. Leave the PR draft for the plan to continue on that branch.
12. Give cycle-plan's final output and two-group decision digest; ask for EXPENSIVE rulings under stops.md. Publish and print the filled spec-to-plan Paste line from [next-command.md](../cycle-plan/reference/next-command.md). End here: write no plan, change no code and start no other cycle.
