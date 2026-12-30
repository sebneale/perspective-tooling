# Frozen phase2b normalisation fixture — 2026-09-14

Source (read-only):
`/data/lab-scratch/implementation-cycle/2026-09-12_detector_and_assessor_improvement_phase2b_execution/state.md`.
Only the RESUME and identity prefix were copied; no live file was changed.
The verbatim RESUME below is retained, including its stale/repeated Next
clauses. These are evidence to reconcile, not permission to repeat closed work.

The corpus substitutes its disposable root for `@FIXTURE_ROOT@`, copies the
frozen profile, and creates only empty worktree/log-path counterparts. It
never queries live task state or opens run logs. The profile hash is the
frozen hub-context hash a6b9a9b1bc1f850b4a5534e391f67e9a6c98d9b3a8a471455fe4984bb569155a.

Path mapping: `@R/wt/lab-analyser` represents
`/data/lab-scratch/implementation-cycle/wt/lab-analyser` at expected HEAD
83a249e. `@S/E3c.log`, `@S/E3e.log`, `@S/E4.log` represent
`/data/lab-scratch/detector-repair-runs/E3_count.log`, `E3_event.log`, `E4.log`.
Monitor b2vtxf6b4 covers E3's event/count pair; bm82e4oug covers E2/E4,
including `/data/lab-scratch/detector-repair-runs/E2.log`. Both IDs remain
inline. Supplementary ledger evidence at 2026-09-13T16:24:44Z records E3
pids 2853388 (event_dev) and 2853501 (count_dev); both are retained inline
for reconciliation. At 2026-09-14T12:37:48Z the ledger says event_dev DONE
and count_dev ongoing. These are `run` tasks: inspect task/pid status and
the paired read-outs/log completion markers; absence of a Codex exit file
is not an invalid attempt. No current liveness is asserted by this fixture.
Full-suite IDs bwmycublh and b5510hh1o occur in historical ledger rows, not
this RESUME; the subsequent accepted commits and recorded suite results
close their verification work. Their history is retained here as context.

Cursor maps item6's completed review/closure (ledger 2026-09-13T13:46:33Z)
to `stage=reviewed`, round 1, attempt 1. This fixture does not advance it.
Frozen workers from the identity prefix: gpt-6-astra/medium strict pin;
gpt-5.6-sol/low|medium; helper=auto. The next review is Fable as stated in
RESUME. The supervisor is claude-opus-5/high; verify CLAUDE_EFFORT on resume.

Inline Obligations abbreviates `lab-analyser`, `git merge --ff-only
phase2b-pending` onto main, then copy `$S/staged_benchmarks/` into
`lab-analyser/benchmarks/detector_repair/`, excluding `*_superseded`
directories, commit, push and record merge-base ancestry. Canonical stays
CLEAN at a3d3527 until E2/E3 finish, because run END records Git identity.
The exact chain and the 4b/5b/8b E3-code restriction stay inline.

Close-out includes the record, plan Status/Execution, COORDINATION, issue
notes 070–075, HR full-lag collapse, double-report floor versus level-route
misses, CUSUM unpinned choices, spike_channel zero-MAD inf, the Phase 6 E4
manifest-consuming confirmation prerequisite, and memory. Pending E2/item6
and E4/item8 actions are preserved verbatim below and require reconciliation
with their CLOSED statements; they are not silently deleted.

All manifest fragments/HEADs, review rounds, E3 read-out prerequisites,
addendum 2 rulings and reserved E0/H1d decisions remain in the following
verbatim evidence. The 15-line block retains every named task, HEAD chain,
operative integration obligation and ruling; supporting detail is in this
single required `Read:` file. No content was discarded to meet the cap.

## Original identity prefix

# state.md — 2026-09-12_detector_and_assessor_improvement_phase2b_execution
cycle: 2026-09-12_detector_and_assessor_improvement_phase2b_execution
S: /data/lab-scratch/implementation-cycle/2026-09-12_detector_and_assessor_improvement_phase2b_execution
root: /home/owner/LAB (hub; profile .claude/cycle/HUB.md)
plan: docs/plans/2026-09-10_detector_and_assessor_improvement_implementation_plan.md (revision 6 + execution entries; hub 67c3d2d)
phase: 2b (Part B: apply the rulings, vectorise MK, run the dev passes E1/E5/E2/E3/E4 under the frozen prereg)
supervisor: claude-opus-5 effort=high (CLAUDE_EFFORT=high observed)
codex: gpt-6-astra medium (strict pin); sol: gpt-5.6-sol low|medium; helper=auto
record: docs/audits/2026-09-12_detector_and_assessor_improvement_phase2b_execution_record.md (hub)

## Original RESUME evidence

## RESUME
stage: E1/E4/E5 CLOSED (manifests 633aa7c5… @ 3e134e2 / db744ff1… @ 83a249e / 0276c824… @ 6b612c1). E2 DONE+CLOSED (item6; no gate feasible, A1 stays, 074 deferred). E3 event_dev + count_dev RUNNING from canonical a3d3527 since 13th 13:37Z (Monitor b2vtxf6b4).
  next on E3 done: check the later read-out carries selection.candidates + other_development_readout (else re-run the smaller bank) → E2E3 --manifest-only → item7 assessment + Fable review → close-out.
worktree chain a3d3527 → 6b612c1 → 3e134e2 → 83a249e, pinned by canonical ref phase2b-pending; staged outputs in $S/staged_benchmarks/detector_repair/; Monitor bm82e4oug watches E2+E4.
OBLIGATIONS: canonical lab-analyser stays at a3d3527 and CLEAN until E2/E3 finish (git identity recorded at run END; E3 code untouched by 4b/5b/8b); then
  git merge --ff-only phase2b-pending onto main (FF-ONLY — acceptance condition, items 5/8 F2.x), copy staged_benchmarks → lab-analyser/benchmarks/detector_repair/ (drop *_superseded dirs), commit, push; record merge-base ancestry.
next: on E2 done → item6 (E2 read-out) assessment + Fable review; E3 event_dev + count_dev from canonical (gate auto from E2 read-out) → E2E3 --manifest-only → item7 review;
  on E4 re-run done → compare vs run 1, stage, item8 round 2; close-out (record, plan Status/Execution, COORDINATION, issue notes 070–075 + new: HR full-lag collapse, double-report floor vs level-route misses, CUSUM unpinned choices, spike_channel zero-MAD inf; Phase 6 E4 manifest-consuming confirm prerequisite; memory).
rulings: addendum 2 (E4 CUSUM fix + re-run; design gaps → issues; E1/E5 outcomes CONFIRMED); pushes authorised; E2 double run kept; E0 + H1d Seb's. Reviews filed: item1, item2, item3, item4, item5 (r1+r2), item8 (r1).
supervisor pin: claude-opus-5 @ high — check $CLAUDE_EFFORT on every resume

