## Step 0 — preflight

1. Model gate (Roles and claude-roles.md). Resolve all roles/tiers and helper policy;
   check the Opus supervisor and registered workers before framing.
   `echo "$CLAUDE_EFFORT"` must match the supervisor tier.
2. Containment check: the profile's write/read policies and roots table are
   present and cover the complete resolved repository inventory, and, when `SENSITIVE_POLICY` is set, the sensitive policy's rows cover the inventory and the local lane with `screen` is available; otherwise stop. On resume,
   verify the frozen profile/map hashes. `sha256sum` of the shared `capture.sh` equals
   `capture.sha256`; a mismatch requires the capture corpus to pass
   and a reviewed updated hash before a cycle uses the changed script.
3. Read the profile's conditional host/runtime/data rules for the named
   phases. Record any required authority before touching those surfaces.
4. `codex --version` must report 0.178.0, the version that the trusted cells of `run_configs.json` name, and `codex login status` must report a login.
   The read probe's receipt establishes router admission (`adm=proved`, `adm=untested` or `adm=admitted`).
   For a verified `version-not-validated` refusal, follow the [failure table](failure-modes.md) and hold for the approver. Verify exact trusted Git paths under the profile's rules. Check
   target repos, probes and fixed worktrees; never `--ignore-user-config` or
   silently add trust/configuration.
5. `.git/hooks` in every touched repository: an active non-sample hook stops
   unless the plan declares it.
6. `mkdir $S`; `state.md` (identity header + RESUME); `commission.md`
   verbatim, sha256 ledgered; addenda as immutable numbered files, sha256
   ledgered at publication.
7. Verify/reuse the plan's branch/PR mapping and establish branches for newly
   commissioned repos under branch-pr-lifecycle.md before baseline. Freeze
   `branches.md`, publication mode/authority, `hub_context.md` and `repos.tsv`
   under hub-context.md, with profile and inventory hashes. Run the profile's read-only host preflight, recording
   commands, outputs and exit codes in `$S/r1_check.txt`. When `CYCLE_LOCALAI` is set, run `"$PLAN_REF/local_lane.sh" status "$S" preflight_local` and ledger its line (with `CYCLE_LOCALAI_WAKE=on`, wake can take about nine minutes; allow 600 s or run in the background, local-lane.md); when `SENSITIVE_POLICY` is set, the `screen` role must be available, the policy must pass its checks (local-lane.md), and the set is registered with a cycle-checkpoint before any launch, else the cycle holds at R-1. Failure holds the
   cycle at R-1 until repaired. Publish the next-session hand-off with the unmet host check and recommended disposition.
   At set creation, before status, use `checkpoint.sh ledger` to append these
   lines once to the set ledger. Never repeat them on resumed preflight. A
   second `route policy read-policy:` line is a ledger fault. It holds each
   cross-set pair whose `route-authors` line follows it. Record `route session
   worktree: <absolute path|none>` (the session repository’s fixed item
   worktree, or none), then write `route policy source: permitted|denied|none
   <path>` (omit the path for `none`, no `policy=`), then `route policy
   read-policy: <full READ_POLICY sha256>` on the next line, appending
   ` row=<matching token>` for a matching denial. Limit each line to 160 bytes.
   A path too long for the source line is invalid: empty the routing bindings
   and keep every role on its pin.
   Use the set's frozen bindings and `repos.tsv` for the no-model check.
   Run `"$PLAN_REF/explicit_run.sh" check "$S" runcheck<k>` with the lowest unused k from 1 (fresh set: `runcheck1`) and ledger both printed lines (RUN and ADMIT) verbatim.
   On validated resume, run the check before the next launch with the next unused ID. With `run_status.json` present the client reuses it and repeats the version and admissions calls. Ledger both printed lines verbatim on every resume check. A changed or unreadable Codex contract holds. The Claude contract holds only with frozen research on and a Claude destination. Changed Claude help text does not stop a cycle that launches only Codex.
   For `Explicit run`, a profile error in the row or any `check` result other than `check/ok` (a `check/unavailable` line whatever its `why=`, a `refused/wrapper` line, a non-zero exit or no `RUN` line) holds the cycle at R-1 until repaired, with no fallback or addendum for this hold, and sessions publish the next-session hand-off before awaiting repair and use the frozen `CYCLE_RUN_PYTHON`, `CYCLE_RUN_CLASS` and `CYCLE_RUN_LAUNCH` bindings.
   An empty `CYCLE_ROUTER` gives no invocation or ROUTE ledger entry. Otherwise
   run `"$PLAN_REF/tier_route.sh" status "$S" preflight_route` at first preflight.
   Ledger each printed line verbatim.
   The router floor is <!-- router:floor -->0.26.0 or later. Tier routing also accepts exactly <!-- router:tier-legacy -->0.22.1 and 0.22.2.
   An unsupported version gives `status/unavailable` with `ver=`. For a copy, ledger the frozen
   `CYCLE_ROUTER_POLICY` path and full `copy_sha256` from `$S/route_status.json`
   on two lines if one would exceed 160 bytes. Never hash the copy by pathname.
   On resume, an unavailable first preflight has no `$S/route_status.json`:
   keep the set unavailable and skip status. Otherwise require the saved record
   and reuse the copy. For an override, compare `copy_sha256` from the JSON
   with the full SHA-256 ledgered at first preflight. A mismatch or missing
   record is unavailable. If these checks pass, run status with a fresh, never
   reused id (e.g. `preflight_route2`) matching `[A-Za-z0-9][A-Za-z0-9_-]{0,39}`
   without `_route_`, `_renv_` or `_rerr_`. Status re-walks the copy without a router
   call and checks it only against the writable JSON: an equal hash is required
   for `status/ok`; a refused or changed copy gives `status/unavailable`.
   A non-zero exit or no printed line is unavailable: record the exit code
   (2 for missing `state.md`/`repos.tsv` or a bad id, 99 unless `CYCLE_ROUTER`
   is `shadow`). On any unavailable result, ledger the reason, record it in
   `state.md`, skip further tier-routing calls (shadow `explain` or `status`) and keep every role pinned.
   Explicit-run calls follow the independent `check/ok` and launch contract in codex-invocation.md.
8. Baseline: `checkpoint.sh capture "$S" baseline <all mapped canonical roots>` and
   `checkpoint.sh capture "$S" --protected "baseline_protected.txt" <same>`, with the
   explicit frozen map and roots table exported. Ledger every result; never
   replace the baseline after a worker launch. The one exception is `ERROR capture formats differ`
   ([failure modes](failure-modes.md)), which adds a second baseline under its own label.
9. Read probe: use `explicit_run.sh launch` with `--role primary --sandbox read-only --workdir "$CYCLE_HUB_ROOT"`
   at the resolved Codex tier (`medium` by default) on a
   `wc -l` task over a named file outside every write scope, answer
   precomputed. Require verified `done/completed`, then `gate.sh … --exit --output --probe` PASS (banner
   `approval: never`, zero bwrap lines) and the exact answer after trimming.
   Report any refusal or failure and stop for the approver, with no relaunch (R-5/R-6).
10. Write probe: `reset_probes.sh "$CYCLE_SCRATCH_ROOT"`; freeze the separate
    `probes.tsv` map from hub-context.md and take the before capture. Use `explicit_run.sh launch`
    with `--role primary --sandbox workspace-write` at the same resolved tier and `--workdir <writeprobe>`.
    Append a named line to `notes.txt`, leave `untouched.txt` alone. Require verified `done/completed`, then
    `gate.sh --sandbox workspace-write --workdir <probe> --probe` PASS, then
    an after capture showing exactly `notes.txt` modified and `untouched.txt`
    byte-identical. Scope the probe map to these capture commands; the
    canonical map and baseline remain unchanged. The contract is that exact
    change set, not an answer. Report any refusal or failure and stop for the approver, with no relaunch.

