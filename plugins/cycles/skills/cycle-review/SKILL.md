---
name: cycle-review
description: >-
  Review one named PR against its commissioned purpose at a tier set by its diff (docs-only, routine, complex), run bounded fix rounds for sustained findings, and merge by default once every gate passes. Runs on the session model: Sonnet or Opus for docs-only/routine (Sol evidence, Haiku fallback; Sol review of routine PRs whose items passed Claude review); complex requires Opus and gets Fable review. Never deploys, closes an unmerged PR or spawns follow-on cycles.
model: inherit
argument-hint: "<PR URL> [root=<git-root>] [profile=<path>] [action=merge|review] [tier=docs-only|routine|complex] [reviewer=high|xhigh|max] [next=<path>] [track=quick|standard|full]"
when_to_use: User asks to review or merge a named PR.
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
  - "Bash(${CLAUDE_SKILL_DIR}/../cycle-checkpoint/reference/checkpoint.sh *)"
metadata:
  bundle: cycles
  version: "2.12.0"
---

# Review cycle

Before preflight, stop on an unknown track value with exactly `track must be quick, standard or full. Nothing was started.` With no `track=` on a fresh commission, recommend and ask under tracks.md before framing. With frozen `CYCLE_TRACK_MIN`, follow [tracks.md](../cycle-plan/reference/tracks.md) to check its reserved effects before any merge request. Otherwise follow the skill's existing procedure unchanged.

Follow [stops.md](../cycle-checkpoint/reference/stops.md) for command output, pickup and text limits. At `BUDGET handoff`, checkpoint at the next safe boundary, publish NEXT with `Stop: offer`, give its one Paste line and continue this turn without notifying. At a genuine stop publish NEXT, call PushNotification (ledger `NOTIFY unavailable` if missing), print Decisions and Paste, then release last.
After compaction: `cycle-checkpoint resume`, re-invoke this skill once, verify
the recorded PR, head/base, tier, action and role pins, then continue. Use
`checkpoint.sh get "$S" Pins` for supervisor pins and cycle-checkpoint’s bounded notes reads.

Review one explicitly named PR against its intended purpose and merge it when
every gate passes. `action=merge` is the default for a PR opened by cycle-plan
or cycle-implement; explicit `action=review` files findings and leaves it open.
Every Claude agent launch (evidence-collector, source-reader, fix-round
implementation-worker, reviewers) follows [claude-roles.md](../cycle-plan/reference/claude-roles.md).
Fixes for sustained findings happen inside this cycle (bounded, below); nothing
else is spawned — no receipt PR, no doc-cycle instructions, no follow-on cycle.

Claim a new set with `checkpoint.sh claim "$S"` without `--next`, even when the commission carries `next=` as input evidence. Leave the producing set unclaimed by this session and close its fulfilled hand-off with `checkpoint.sh next --close <dest> "$S"`. On resume, claim first. Use `--next <hub-path>` only to resume the set that published that hand-off. Stop on refusal. Freeze snapshots, prompts, briefs and patches with `checkpoint.sh freeze "$S" <files…>`. For repeated captures use the lowest unused `<label>_r<n>`. Finish completed work with `checkpoint.sh clear "$S"`, which releases the claim itself. For a stop with a hand-off, including a terminal wait for the approver, run `checkpoint.sh release "$S"` last. Use only one.

## 1. Frame — one pass, then freeze

```bash
export PLAN_REF="${CLAUDE_SKILL_DIR}/../cycle-plan/reference" REVIEW_REF="${CLAUDE_SKILL_DIR}/reference"
```

1. Resolve the profile, including the `Explicit run` row syntax before set creation, via [hub-context.md](../cycle-plan/reference/hub-context.md)
   and the PR's server, repo, number, state, draft flag, head, base and merge
   base ([forge.md](../cycle-plan/reference/forge.md)). Already merged → make
   step 3's model and effort checks at `docs-only`, then verify and follow §4.3 to file or report the owed receipt naming the merger (a PR merged with no selected receipt in this set — for example a human merge before or outside the cycle, including after a `VERIFIED` human-merge stop — takes the external path; otherwise this set's own receipts select the mode, whoever merged: [forge.md](../cycle-plan/reference/forge.md), [closeout](reference/closeout.md)); closed unmerged → report, never reopen.
   Classify head/base via `pr-read`, `discover`, `protection-read`: [promotion contract](reference/promotion.md), independent of the profile. Either source (including `source=branch-endpoint`) classifies equally; unavailable/absent is `BLOCKED — classification unavailable`, never ordinary by default.
   Record base `user_can_merge` for `<login>`; false under `action=merge` is a human-merge stop (§4.2), not a framing error; the full review still runs.
   Resolve the fixed fix-worktree path (`$CYCLE_SCRATCH_ROOT/review-cycle/wt/<repo-id>`) and freeze it in `$S/hub_context.md`. A profile-given alternative holds at R-1 (client `why=path`).
   Record `fix_lane=codex|claude-only` in `state.md` from the exact-trust check of the
   fix-worktree path (codex-invocation.md configuration invariants; the profile's host preflight); inspection
   and record worktrees need no trust.
   When `CYCLE_LOCALAI` or `SENSITIVE_POLICY` is set, run `"$PLAN_REF/local_lane.sh" status "$S" preflight_local` here and ledger its line (with `CYCLE_LOCALAI_WAKE=on`, wake can take about nine minutes; allow 600 s or run in the background, local-lane.md); with `SENSITIVE_POLICY` set, register the set before any launch and screen every frozen brief or prompt before its launch (local-lane.md).
2. At framing, before any source or patch read, apply the repository stop and both name checks in [tier-procedures.md](reference/tier-procedures.md). Follow [tracks.md](../cycle-plan/reference/tracks.md) on a match. Read the governing plan, explicit commission and binding decisions (or the
   user's stated purpose for a PR without a plan). Record plan path (or none) and `<C>` in `state.md`: `<C>` is the execution cycle whose `<C>_record.md` the PR delivers (none if no execution record); list acceptance criteria and apply [spec-use.md](../cycle-spec/reference/spec-use.md) to the reviewed head.
3. **Classify the tier from the names and the permitted diff only** (without a match, decide `docs-only` from the names first; otherwise use the filtered CHANGE-SET patch from framing) using the
   profile's tier table and [worker-routing.md](../cycle-plan/reference/worker-routing.md)
   triggers: `docs-only` / `routine` / `complex`. `tier=` may only raise it.
   A cycle-implement PR whose set manifest records any item `specialist` is
   `complex` (worker-routing.md, D-FIR-1).
   The skill inherits the session model (`model: inherit`, 1.4.1), so the
   session's `/model` is the supervisor. Compare the loaded model's base ID
   (the harness system prompt; a context-window suffix such as `[1m]` is not a
   different model — claude-roles.md) with the tier's accepted set:
   For new `docs-only`/`routine` reviews recommend `claude-sonnet-5-6`.
   This release accepts `claude-sonnet-5-6`, `claude-opus-5-6`, `claude-sonnet-5-5`, `claude-opus-5-5`.
   For `complex`, new launches use `claude-opus-5-6`. This release accepts `claude-opus-5-6`, `claude-opus-5-5`.
   If the base ID falls outside the set, print
   `source=supervisor system prompt; observed=<verbatim ID>; base=<ID without suffix>; required=<accepted base IDs in order>` and stop with
   `set /model claude-opus-5-6, then re-invoke` (or `claude-sonnet-5-6` for the
   cheaper tiers when the session is on another model).
   Then resolve the supervisor effort under claude-roles.md. `echo "$CLAUDE_EFFORT"` must
   match it before framing goes on; otherwise hold as described there.
4. `<V> = YYYY-MM-DD_<repo-id>_pr<number>_<head12>`, `$S = $CYCLE_SCRATCH_ROOT/review-cycle/<V>/`.
   An existing set is a resume/collision, never overwritten. Three sets are new by construction (closeout.md "Filing-only run and discharge", "Set identity and re-review"): a filing-only run, `<V1>_filing<k>`; a re-review after a recorded login or profile change at the same date and head, `<V>_r<k>`; and a ruling run after a review MAJOR ask stop at the same date, head, login and profile, `<V>_ruling<k>`. Write `commission.md`
   (verbatim), `pr.json` and `state.md` with the shared `## RESUME` schema. Write narrative in `$S/notes.md` under `## ` headings naming the phase, item or decision ID it concerns, newest last, with only an optional title line before the first heading. Reserve lines starting with `## ` for section headings. Indent quoted headings and blocks, inside a fence too, so no quoted line starts with `## `.
   At every tier, with or without tier routing, on a fresh set write `$S/repos.tsv` and ledger its hash as required by [hub-context.md](../cycle-plan/reference/hub-context.md) (“Resolve once”, step 4). On validated resume, verify the ledgered `repos.tsv` hash instead. The receipt is ledgered as `repos.tsv <sha256>`, and on resume `checkpoint.sh last "$S" 'repos.tsv '` returns it. Confirm that `$S/hub_context.md` ends with its frozen `## Bindings` block. For routing status and subsequent launch rows follow [tier-routing.md](../cycle-plan/reference/tier-routing.md) using this same map. Before the first source lookup or evidence batch, obtain routing status if enabled and always run `"$PLAN_REF/explicit_run.sh" check "$S" runcheck<k>` with the lowest unused k from 1 (fresh set: `runcheck1`) and ledger both printed lines (RUN and ADMIT) verbatim. On validated resume, run the check before the next launch with the next unused ID. With `run_status.json` present the client reuses it and repeats the version and admissions calls. Ledger both printed lines verbatim on every resume check. A changed or unreadable Codex contract holds. The Claude contract holds only with frozen research on and a Claude destination. Changed Claude help text does not stop a cycle that launches only Codex. For `Explicit run`, a profile error in the row or any `check` result other than `check/ok` (a `check/unavailable` line whatever its `why=`, a `refused/wrapper` line, a non-zero exit or no `RUN` line) holds the cycle at R-1 until repaired, with no fallback or addendum for this hold, and sessions publish the next-session hand-off before awaiting repair and use the frozen `CYCLE_RUN_PYTHON`, `CYCLE_RUN_CLASS` and `CYCLE_RUN_LAUNCH` bindings.
   `complex` only: freeze profile/map/inventory hashes and `record-branches.md`,
   and inspect only allowed paths from a detached worktree at the head. Other tiers use fetched objects without an inspection worktree.
   Only `docs-only` without a match reads the whole range unfiltered with `git show` and `git diff <base>...<head>`
   (record and receipt commits still use worktrees at every tier: closeout.md).

## 2. Evidence pack, then assess

Use `source-reader` (Haiku `low`) for suitable small supervisor lookups;
extraction when Codex is unavailable, under
[worker-routing.md](../cycle-plan/reference/worker-routing.md). It supplies facts only.
Sol `medium` handles batch extraction and synthesis; this
helper has no review or acceptance authority and does not replace the evidence pack.

Launch one evidence batch with [evidence](reference/evidence-brief.md):
Sol `medium` under [sol-helper.md](../cycle-plan/reference/sol-helper.md), or the
Haiku `evidence-collector` agent when Codex is unavailable. Sol writes
`$S/evidence.md` through its explicit-run output file (`--out`). The collector writes no
file: it returns the complete pack as its hand-back message (`SubagentHandback`)
when the harness offers that tool, and otherwise as its final response;
in both cases, the pack and nothing else,
with exactly the brief's sections, in order, within its bounds (no preamble,
output path or hash outside the pack). The supervisor saves the collector's
`SubagentHandback` message text byte-for-byte to `$S/evidence.md`; only when no
hand-back exists does it save the last assistant text byte-for-byte, recording
that fallback. Ledger the pack's SHA-256 before use. It lists commits, files,
changed symbols, CI/required contexts, approvals, base freshness, linked PRs
and the criteria→evidence map. It never decides. The collector supplies hashes.
Sol uses `supervisor`/`none`/`excluded` in `## Files`.
The checker hashes the head blobs. The supervisor reconciles Sol’s rows through the result line.

After the repository stop and path checks, the supervisor reads only the diff permitted in step 3. Where filtered, use the frozen patch and withheld list of the current head for assessment and brief. Never open a withheld path.
The supervisor verifies every criterion against decisive anchors (open only permitted files the map cites), reruns the
profile's required local checks for changed code and runs any live probe the profile requires for the touched
surfaces (tier-procedures.md, Live gate), checks documentation
currency for the touched surfaces (a stale doc is a finding), and writes the working assessment in `$S/assessment.md`.
Use [generated facts](../cycle-implement/reference/throughput.md#generated-facts) for assessments and fix briefs. Record criteria, results, reuse reasons and gate states in the assessment.
Give any observation to carry past the cycle its backlog line there. Reuse prior
tests only with matching source, command and coverage evidence. Empty or
unavailable remote checks are never success. A target with commits absent from
the head is merge-simulated in scratch (`complex`) or checked with
`git merge-tree` (other tiers). After a match, use the form in tier-procedures.md. Conflicts block.

Before assessment, run the Sol check once using the JSON and brief names ledgered for this launch.
The command shows the default names when neither file needed a correction.

```bash
"$REVIEW_REF/evidence_check.sh" check "$S/evidence_searches.json" --pack "$S/evidence.md" \
  --out "$S/evidence_rerun" --brief "$S/evidence_brief.md"
```

Use a fresh output path. Ledger the one result line and the full SHA-256 of each saved
`SHA256SUMS` and `hashes.tsv`. Follow the [action table](reference/evidence-check.md#results).
Classify every `mention-paths.tsv` row. Record discrepancies, verdicts with their IDs and
the reported `index` in the assessment. Accept no search under any `ERROR`.
Retry corrected arguments over the same frozen files.
`ERROR input` and `ERROR out: exists` leave nothing behind, so reuse the path
if fresh. After `ERROR out: file access`, the directory exists. Use a new directory name for that
retry and for any other second run.
A frozen-file defect found after launch voids this attempt’s search check. Frame a new evidence
attempt with a new brief and Sol run. Never accept a standalone result as review search evidence.

## 3. Independent review, fix rounds, adjudication

Promotion-class fixes follow [promotion routing](reference/promotion.md#findings-and-records), overriding the PR-head fix procedure below.

Every round, including the first, update and verify the working assessment with the current head’s facts, then copy and freeze `assessment_round<n>.md` as in [round statistics, stalls and stops](../cycle-plan/reference/review-round.md#round-statistics-stalls-and-stops).

- Select by effective track first. With frozen `CYCLE_TRACK_MIN`, quick (off) uses no reviewer at any tier. Standard and full always launch one. At `docs-only` use routine Sol `pr-review` when eligible, otherwise `implementation-reviewer-sonnet`. Without the binding only `docs-only` has no reviewer.
- On reviewer routes freeze [reviewer-brief](reference/reviewer-brief.md)
  and launch the tier's reviewer under [claude-roles.md](../cycle-plan/reference/claude-roles.md)
  in a fresh context. `routine` uses Sol `pr-review` (codex-invocation.md, gated
  `--model gpt-6.2-sol --tier high`) only when the eligibility in
  [sol-helper.md](../cycle-plan/reference/sol-helper.md) (D-G6-4) is recorded in
  `state.md`. Otherwise follow the tier table in worker-routing.md. Save the response verbatim to `$S/snapshot<n>a<a>_second_opinion.md`. Validate with
  `validate_review.py $S/snapshot<n>a<a>_second_opinion.md --round <n> --mode raw --cite-backing --object CHANGE-SET --object ASSESSMENT` (from round 2 pass the prior_open IDs with `--prior` and start with their closure table. Review a refreshed snapshot in full at the next round number. With no open IDs start with the object lines and pass `--prior none`);
  after adjudication, file with `file_round.sh` using a separate snapshot of the rulings, `$S/snapshot<n>_audit_header.md`, as header. Ledger `FILED snapshot<n> review_sha256=<64hex>`. Log an invalid Sol review with `explicit_run.sh reject "$S" <id> --why invalid-review`. Three invalid attempts → `UNREVIEWED`.

Adjudicate each finding SUSTAINED / SUSTAINED-AS-MODIFIED / REJECTED with
evidence, with severity, cost and disposition ([autonomy.md](../cycle-plan/reference/autonomy.md)), in `$S/adjudication<n>.md`; ledger the `AGENT` line for each Claude
reviewer and one `ADJUDICATED adjudication<n> …` line per adjudication
([token-economy.md](../cycle-plan/reference/token-economy.md), *Resume and measure*). After adjudication run `rounds.sh stat` with `--assessment` on a no-reviewer route and `--review` otherwise. From round 2 run `rounds.sh stall`. A specialist-routing-mismatch finding
raises the tier and restarts §3 under it. Sustained findings → **fix round**
(cap 4; D-QT-3, 2026-09-23, raising D-MIX-9's three; six while an F2/F3 MAJOR is open, autonomy.md §2): for a Codex worker add the fixed fix worktree
(`$CYCLE_SCRATCH_ROOT/review-cycle/wt/<repo-id>` only; a profile-given alternative holds at R-1 with `why=path`), after `checkpoint.sh worktree "$S" take <path>` ([fixed worktree holder](../cycle-implement/reference/boundaries.md#fixed-worktree-holder); any refusal: remove nothing and stop), detached at the PR head, ledger its
creation and HEAD, and verify HEAD and cleanliness. Current-set cleanup is by the same live set’s
supervisor after worker termination (Codex lane: see worker termination in tier-procedures.md) and staged-patch freezing with
sha256 and application or recorded rejection; changes beyond the frozen patch stop for the approver.
A later round creates it fresh at the new PR head; a same-set leftover may be removed only after worker
termination and when its ledger records creation and the prior attempt’s frozen/applied/rejected or
stale-attempt disposition covers its changes. Reclaiming a different set’s path requires ledgered
creation/HEAD, that set no longer live, worker termination for its attempts there, and cleanliness or
recorded disposition covering its changes (tier-procedures.md defines worker termination, a live set and
a stale-attempt disposition). Unknown ownership, dirty unrecorded state, a non-worktree path or any other
unmet condition stops for the approver in both cases; never force-remove on membership alone.
A Codex worker there requires `fix_lane=codex` from framing. Brief one worker — in that worktree Codex Astra `medium` for code or configuration, the Sol
`docs-helper` `medium` for a documentation-only fix (codex-invocation.md role table; sol-helper.md,
cycle-review paragraph; fallback `implementation-worker` when the fix worktree is untrusted or Sol is
unavailable, session repository only after clean canonical PR-head and verified harness-worktree gates,
reason in `state.md`; foreign-repository documentation fixes stop for the approver when the Codex lane is
unavailable) — with only the sustained findings and the
acceptance criteria; the reviewer never edits. A fallback round creates no fixed fix worktree and works
in its verified harness worktree; a path already created in that round is first cleaned up under
current-set cleanup, or, with no attempt launched there, under tier-procedures.md's unlaunched-path
rule (sol-helper.md, cycle-review paragraph).
Both lanes require staged name-status measurement and a frozen binary patch with sha256 before application
(tier-procedures.md); reject every path outside the brief, including newly created untracked files.
A fix that changes bundle text includes supervisor-owned manifest
regeneration after applying the worker's delta and before checks or commit.
Sweep the execution record, assessment and cycle-owned PR-body quotations
of the manifest and required-check results; refresh current-head claims
against the pushed fix SHA and retain historical results as historical.
Commit by exact path on the PR
branch and push (existing branch authority), refresh `pr.json`, re-verify the
changed criteria on the pushed commit (checks: tier-procedures.md), then apply the measured small-correction rule in review-round.md. If independent closure is due, re-review **the delta only** with the same reviewer
identity (Sol `pr-review`: a code delta
goes to `implementation-reviewer-opus`, D-G6-5 in sol-helper.md; `complex`: send the independent delta review to
`implementation-reviewer-opus`, D-FIR-2 in worker-routing.md). Cheap MINOR and MAJOR findings are fixed here;
an expensive MINOR goes to the backlog; an expensive MAJOR follows [autonomy.md §2](../cycle-plan/reference/autonomy.md#2-disposition-matrices-and-reconciliation): only F2/F3 → keep fixing
(recorded widened paths; rounds 5–6); any F1 or F4 → stop and ask (`CHANGES-REQUIRED`, question in `## Decisions`, no backlog filing); otherwise retain CHANGES-REQUIRED and leave open unless a numbered split ruling permits backlog. Round 4: an open MINOR goes to the backlog;
an open BLOCKER → `CHANGES-REQUIRED`, stop; an open MAJOR takes that rule (open at a cap is F3), after round 6 too: any F1 or F4 still asks, otherwise retain `CHANGES-REQUIRED` and backlog only with the split ruling. A MAJOR/MINOR fix whose approach needs a choice
with a defensible recommended default is taken PROVISIONALLY and listed in the
audit report's `## Decisions` digest (D-QT-4) when CHEAP to reverse; EXPENSIVE → asked. A choice that resolves a
sustained BLOCKER is asked at once (D-QT-5); reserved actions still stop.

## 4. File, merge, receipt

Promotion-class records follow [deferred filing](reference/promotion.md#findings-and-records), replacing §4.1 and combining the terminal filing/receipt.

After final adjudication/fix rounds, file backlog items once under [autonomy §4](../cycle-plan/reference/autonomy.md#4-backlog-filing) before the final audit report (§4.1 or its promotion/deferred replacement); retain pending references when filing is unavailable.
1. Write `<V>_audit_report.md` (summary first) per [closeout](reference/closeout.md)
   and commit it **on the PR branch** (exact path) (PR branch not writable by the login under `action=merge`: deferred filing, closeout.md); push when writable. Post a head-specific
   review summary via `review-post`. Checkpoint (`cycle-checkpoint`).
2. With frozen `CYCLE_TRACK_MIN`, apply tracks.md’s reserved-effect stop before any pre-send receipt or merge request, including after a head/base refresh. A hold always forbids a request. When other gates pass, use VERIFIED and the reserved-effect Delivery line. If another gate fails, keep its verdict and name the held paths in Delivery. If both holds apply and the remaining gates pass, use VERIFIED with both lines. Blocker acknowledgement never releases the reserved effect. The reserved-effect stop uses the same VERIFIED filing and terminal close-out as the acknowledgement hold below. Under `action=merge`, apply the blocker acknowledgement hold only when a sustained BLOCKER was fixed in this review (the CHEAP BLOCKER cell in [autonomy.md §2](../cycle-plan/reference/autonomy.md#2-disposition-matrices-and-reconciliation)): send no merge request; terminal `VERIFIED` merge-pending stop with `## Delivery` `merge: pending — blocker acknowledgement (<ids>)`, ordinary VERIFIED filing for its path (PR-branch, deferred or promotion), and ordinary terminal close-out (NEXT published, fix worktree removed and given up, claim released for the hand-off). Next command `/cycle-review <PR URL> action=merge …`, precondition `after you have read the blocker summary for <ids>`; that re-invocation, in this session or a later one, is the acknowledgement for the named ids, follows the same set rules as a re-invocation after any VERIFIED merge-pending stop, re-reads every gate and does not hold again for those ids.
   `action=merge`: no sustained BLOCKER/MAJOR left unfixed (backlogged ones included) and no pending blocker acknowledgement; re-read head, base, protection, approvals, CI and method; apply either source’s [unknown-field gates](../cycle-plan/reference/forge.md#conservative-protection-gates) and [adapter rules](../cycle-plan/reference/forge/gitea.md#conservative-protection-gates);
   `merge` then `merge-verify` against the exact head
   ([forge.md](../cycle-plan/reference/forge.md)). A draft, missing eligible
   approval or moved head blocks; two head/base refreshes → `BLOCKED — PR moving`.
   After other gates pass, `user_can_merge=false` sends no request: `VERIFIED`, `merge: pending human — <login> cannot merge <base>`; unknown sends none: `VERIFIED`, `merge: pending — user_can_merge unknown`.
   A merge-request 403 is the same human-merge stop; 405/409/422 after true is `BLOCKED` with the server message, subject only to [listed promotion fallbacks](reference/promotion.md). See [server-status handling](../cycle-plan/reference/forge/gitea.md#human-merge-stop); never force, auto-merge, mark ready (except the cycle-PR transition in closeout.md), dismiss reviews or change protection.
   Report `MERGED` only after target-history read-back.
   Promotion-class merge requires literal `promotion=<head>→<base>` and all [promotion checks/refusals](reference/promotion.md); `Delivery: merge=default` never authorizes it.
   Snapshot, refresh, reuse, record identity, Answer stamp: reference/tier-procedures.md
3. Receipt: PR comment with the merge SHA, `merged_by` and `merged_at`, then apply the non-default-base audit check in closeout.md when activated. Proceed to the ordinary receipt only when that check permits it. With hub-default `user_can_push=true`, make one commit detached at the freshly
   fetched hub default tip (resolved per branch-pr-lifecycle step 1; parent and count
   checks per [closeout](reference/closeout.md)) appending `Merged: <sha> <date> by <merged_by>` to the audit report and closing the
   chain close set defined in closeout.md, plus only the conditionally authorised governing plan under closeout.md's Governing plan update
   (strict-prefix/one-bullet shape check; already recorded leaves no plan delta; no governing plan: `plan status: not updated — no governing plan`, no owed text; no execution record: `plan status: not updated — no execution record`, no owed text; all other not-updated results retain owed text) — the profile's docs-only direct-to-default-branch authority; any other path in that delta voids it. Otherwise preserve [pending filing](reference/closeout.md). For filed or pending work, write the final checkpoint, refresh `$S/NEXT.md`, run `checkpoint.sh next` to validate it and republish the uncommitted hub working-tree copy. In a claimed set the command records `NEXT <sha256> own`. Append that receipt manually only on a reported append failure. Without `.owner/`, ledger the printed result. Finish under stops.md after final output: release for pending filing or clear completed work.
4. Final output opens with the summary, then PR, tier, reviewed head/base, verdict (`MERGED` /
   `VERIFIED` / `CHANGES-REQUIRED` / `BLOCKED` / `UNREVIEWED`), evidence and
   record paths, all lines from `explicit_run.sh admissions "$S"`, including any `level=` after the warning codes on admitted lines (if `ADMISSIONS unavailable` appears, print it verbatim and state that admissions could not be reported for this set), follow-ups (`VERIFIED` covers `action=review`, the human-merge stop, the blocker acknowledgement hold and, with frozen `CYCLE_TRACK_MIN`, the reserved-effect stop; `## Delivery` distinguishes them), then the **Next command** block from
   [next-command.md](../cycle-plan/reference/next-command.md) (D-QT-1): the
   re-invocation line for any verdict but fully filed MERGED, every token filled, and the
   literal `Recommended: /clear before running it.`

Boundaries: `$CYCLE_SCRATCH_ROOT/run-state/`, created by `explicit_run.sh check`, is the one explicit-run write outside `$S` and the fix worktree. No dependency upgrades, protection changes, tags, releases,
deployment or unrelated commits; merging must not cross a deployment gate.
