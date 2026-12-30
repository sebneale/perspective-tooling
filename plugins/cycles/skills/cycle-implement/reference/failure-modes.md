## Failure modes

| Seen | Do |
|---|---|
| Supervisor or worker base model ID or effort differs from its role pin (context-window suffix such as `[1m]` ignored; evidence per claude-roles.md, never a worker's metadata for the supervisor) | Hold the affected stage; print the observed ID and required pin verbatim; no substitution |
| `$CLAUDE_EFFORT` ≠ resolved supervisor tier at a turn start | Ask the approver to set `/effort <tier>`; no Codex launch until it matches |
| `capture.sha256` mismatch | Run `run_capture_corpus.sh`; red → stop |
| `ERROR capture formats differ` | The baseline comes from another release. Keep its files. Capture again before the next step with the label `baseline_r2` (then `_r3`), compare with that one from then on, and say in the record what the gap leaves unproven. Never compare by hand |
| Codex, auth, trust, hook or probe preflight fails | Report and stop |
| `gate.sh` FAIL on a Codex item, or Claude review checks / validator fail | Void the attempt; recommission (max three), then ESCALATE. On a completed explicit run, log it with `explicit_run.sh reject "$S" <id> --why gate` or `invalid-review` ([failure log](../../cycle-plan/reference/explicit-run.md#failure-log)). |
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
| Probe log has a `bwrap:` line under the strict pin | `gate.sh --probe` FAILs; stop for the approver (host regressed) |
| Codex item log has a `bwrap:` line under the strict pin | Inspect: helper-origin (outside exec output) voids and stops for the approver; assessor-origin (inside exec output) is ledgered |
| Measured change set outside declared scope, or canonical/protected capture changed | Void; on a completed explicit run log it with `explicit_run.sh reject "$S" <id> --why write-scope`; recreate the worktree at the parent; ledger the paths; stop for the approver if canonical moved |
| Harness worktree wrong repo/base or unverifiable | Void or record Codex-lane reassignment |
| Assessment REWORK three times | ESCALATE (a MINOR-only rework: restore the reviewed patch, backlog — [autonomy.md](../../cycle-plan/reference/autonomy.md)) |
| Cross-review sustained BLOCKER or MAJOR open after round 4 | ESCALATE |
| Cherry-pick refuses or the post-check differs | `git cherry-pick --abort`; stop for the approver |
| Governing plan contradicts reality | Deviation machinery |
| Heartbeats arrive | One line, no tools; wait for `RUN … done/…` |
| Session dies or context compacts mid-loop | Invoke `cycle-checkpoint resume`, re-invoke this skill and verify pins/hashes. Check the task, then use `explicit_run.sh status` before gating. Wait on `running`, reconcile commits and resume the last completed stage. |

The profile's host, product-runtime and cross-hub rules bind throughout.
The final reply states the implemented result, verification and limitations,
links the close-out record and identifies remaining work. Recording follow-up
work never starts another item, phase or cycle without a new commission.
