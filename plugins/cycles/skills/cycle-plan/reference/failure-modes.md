## Failure modes

| Seen | Do |
|---|---|
| Supervisor or worker base model ID or effort differs from its role pin (context-window suffix such as `[1m]` ignored; evidence per claude-roles.md, never a worker's metadata for the supervisor) | Hold the affected stage; print the observed ID and required pin verbatim; no substitution |
| Preflight failure (codex, auth, trust, slug, probe answer wrong) | Report and stop — nothing exists to file |
| Research resolve stops (exit 3) | Stop before creating the set, or before continuing a resumed set. For a new set run `<skill dir>/reference/research_lane.sh resolve --profile <abs> [--mode <v>]`. Correct the mode/answer (`bad-mode`), preserve the frozen mode (`resume-mismatch`), disable research on a sensitive profile (`sensitive`), or repair the missing/invalid row (`no-row`, `bad-row` with token, `no-run`). |
| Research admission refuses (99) | For `sensitive-profile` stop research. For `no-questions`, `prompt-unlisted` or `no-baseline`, restore the missing prerequisite before launch. For `no-trusted-cell` or `codex-risk`, record unavailable and end research. No refusal consumes an attempt or permits substitution. |
| Research launch cap | Record the capped question as a gap. Stop launches at twice the frozen maximum. Without gated output, report unavailable. |
| Research gate fail / safety | Fail consumes one attempt. In a claimed set, log a completed run with `explicit_run.sh reject "$S" research/<id> --why gate`. Retry within cap with a fresh built prompt and ID. Gate safety consumes the attempt. After `gate/safety` or a privacy result that sets `safety.stop`, end research, retain the marker and keep all research output quarantined. Stop the cycle for the approver and report the stop in the opening lines. After the approver's numbered addendum, run the local, read-only `<skill dir>/reference/research_lane.sh resolve --resume <S> [--mode <v>]` with `--resume <S>` as two separate words, then use only `status` and `wait`. Continue the plan with `Research: unavailable — safety` and report the stop in the final output's opening lines. |
| Research freeze rejected / capped | Below 80% supports consumes one freeze attempt. On cap end research as unavailable. Refused labels or corrections consume none. |
| Research citation check fails | Fix the first reported marker or supporting evidence and rerun. Complete post-sample labels and pass the post check before a review snapshot. |
| Reviewer unavailable after a draft exists (three failed attempts, auth lost, model or tier rejected) | File and commit the draft with the literal UNREVIEWED status; never substitute |
| `gate.sh` or the validator fails | Invalid attempt: keep files, ledger, recommission as a+1 (max three per round). On a completed explicit run, log it with `explicit_run.sh reject "$S" <id> --why gate` or `invalid-review` ([failure log](explicit-run.md#failure-log)). |
| `CLAIM refused` (4) or `CLAIM busy` (5) | Stop on refusal. After takeover the new owner waits on the same attempt ID. On lock contention retry the command after the lock is released. |
| Verified `done/refused`, `version-not-validated` for any role, including a probe | Report the RUN line and hold for the approver. Do not relaunch. |
| Other read or write probe refusal or failure | This row takes precedence over the generic rows. Report the wrapper line and stop for the approver. Do not relaunch. |
| `held` (including a stdout-only `ref=`) | Stop for the approver. Retain the ID and files, leave output unread and launch no replacement under any ID until a numbered addendum releases the role. Use a fresh ID if released. |
| `quarantined` | Invalid attempt. Leave output unread and skip the gate. |
| `done/untrusted` or `done/drift` | Invalid attempt. Stop for the approver. |
| Non-probe `done/failed` or `done/invalid` | Invalid attempt. Leave output unread, skip the gate and recommission under a new ID within the attempt cap. Never reuse the ID. |
| Non-probe `refused/wrapper` (99) | No attempt consumed. Refused `status`, `wait` or `peek` with `why=path` or `why=wait` caused by a supervisor argument: correct the argument and repeat the same call on the same ID; never launch. Refused `launch` with `why=path` for an ID that already has a request: use `status`/`wait` on that ID. Refused `launch` with `why=path`, `wait` or `prompt` caused by a supervisor argument and no request for the ID: correct it and relaunch under a new ID. Refused `launch` with `why=holder`: the holder record of the fixed worktree does not name this set; follow the holder table in cycle-implement’s boundaries.md, then relaunch under a new ID. Any other refusal on any command (a `why=path` or `why=wait` not caused by a supervisor argument, a repeat of the same refusal, or set, bindings, role, class, version, trust, risk, state, screen): stop for the approver; never launch. |
| `RUNLOG unavailable`, `reject/unavailable` or `FAILURES unavailable` | Ledger it and go on: the log is no evidence for a gate, and an error in it consumes no attempt. The row for the result of the run still applies. If the error repeats, name it to the approver in the final output. |
| Other verified refusal of a required Astra reviewer or implementer | Invalid attempt. A second identical refusal stops for the approver. |
| Other verified refusal of a Sol helper | Mark it unavailable for the set and use its recorded route (source-reader, plan-worker, evidence-collector, implementation-worker or implementation-reviewer-opus as applicable). |
| R-1 host precondition fails | Ledger `HELD at R-1` and stop for the approver until repaired. |
| Probe log has a `bwrap:` line under the strict pin | `gate.sh --probe` FAILs; stop for the approver (host regressed) — never an attempt loop |
| Review log has a `bwrap:` line under the strict pin | Inspect: helper-origin (outside exec output) voids the attempt and stops for the approver; assessor-origin (inside exec output) is ledgered |
| Document no longer equals the snapshot at adjudication | Round void; establish why first |
| Heartbeats arrive | One-line acknowledgement, no tools; wait for `RUN … done/…` |
| Session dies or context compacts mid-loop | Invoke `cycle-checkpoint resume`, re-invoke this skill and verify pins/hashes. Check the task, then use `explicit_run.sh status` before gating. Wait on `running` and resume the last completed stage. |

The hub and host policies apply throughout; a generic workflow is not
permission to cross a local boundary. The final reply links the implementation
plan and its review status, branch/PR URL or pending-publication reason, CI
state and unresolved decisions, and stops. Never
launch cycle-implement from this skill, including after a converged review.
