## Step 0 — preflight

2. `command -v codex && codex --version` must report 0.178.0, the version that the trusted cells of `run_configs.json` name, and `codex login status` must report a login.
   The read probe's receipt establishes router admission (`adm=proved`, `adm=untested` or `adm=admitted`).
   For a verified `version-not-validated` refusal, follow the [failure table](failure-modes.md) and hold for the approver. Verify exact trusted Git paths under the profile's CLI configuration rules.
   Never `--ignore-user-config`. A missing binding or failed check stops
   before any worker launch; no inferred trust/config changes.
3. After selecting the profile and before creating the set, run `<skill dir>/reference/research_lane.sh resolve --profile <abs> [--mode <v>]`
   with no environment prefix and the raw mode if supplied. With `CYCLE_PYTHON` unset, the wrapper takes
   `python=` from the profile's single Explicit run row (absolute executable regular file, no `~`). Follow [research-lane.md](research-lane.md) for `ask=yes` and resume.
   Stop on `bad-mode`, `resume-mismatch`, `sensitive`, `no-row`, `bad-row` or `no-run` (exit 3), or wrapper refusal.
   On success record the final mode line verbatim as a commission decision and freeze all four binding lines.
4. Prepare fresh plan/NEXT branches (verify recorded branches on resume
   or when continuing a spec branch) under branch-pr-lifecycle.md, before baseline or document writes.
   Freeze the branch map, publication mode/authority, resolved hub context
   and repository map as hub-context.md requires. When `SENSITIVE_POLICY` is set, the sensitive policy's rows cover the inventory and the local lane with `screen` is available; otherwise stop. Run the profile's read-only host preflight; record commands,
   output and exit codes in `$S/r1_check.txt`, with its hash in the ledger.
   When `CYCLE_LOCALAI` is set, run `"$PLAN_REF/local_lane.sh" status "$S" preflight_local` and ledger its line (with `CYCLE_LOCALAI_WAKE=on`, wake can take about nine minutes; allow 600 s or run in the background, local-lane.md); when `SENSITIVE_POLICY` is set, the `screen` role must be available, the policy must pass its checks (local-lane.md), and the set is registered with a cycle-checkpoint before any launch, else the cycle holds at R-1.
   Failure holds the cycle at R-1 until repaired. Publish the next-session hand-off with the unmet host check and recommended disposition.
   At set creation, before status, use `checkpoint.sh ledger` to append these
   lines once to the set ledger. Never repeat them on resumed preflight. A
   second `route policy read-policy:` line is a ledger fault. It holds each
   cross-set pair whose `route-authors` line follows it. Record `route session
   worktree: <absolute path|none>` (none), then write `route policy source:
   permitted|denied|none <path>` (omit the path for `none`, no `policy=`), then
   `route policy read-policy: <full READ_POLICY sha256>` on the next line,
   appending ` row=<matching token>` for a matching denial. Limit each line to
   160 bytes. A path too long for the source line is invalid: empty the routing
   bindings and keep every role on its pin.
   Use the set's frozen bindings and `repos.tsv` for the no-model check.
   Run `"$PLAN_REF/explicit_run.sh" check "$S" runcheck<k>` with the lowest unused k from 1 (fresh set: `runcheck1`) and ledger both printed lines (RUN and ADMIT) verbatim.
   On resume, after validating the identity header and ledgered hashes, run the check before the next launch with the next unused ID. With `run_status.json` present the client reuses it and repeats the version and admissions calls. Ledger both printed lines verbatim on every resume check. A changed or unreadable Codex contract holds. The Claude contract holds only with frozen research on and a Claude destination. Changed Claude help text does not stop a cycle that launches only Codex.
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
5. Baseline before the first worker/CLI call:
   `checkpoint.sh capture "$S" baseline <all canonical roots in CYCLE_REPO_MAP>` with
   the frozen map exported. Ledger each result; never replace a baseline
   after a worker has run. The one exception is `ERROR capture formats differ`: the baseline comes from
   another release. Keep its files, capture again under the label `baseline_r2`, compare with that one from
   then on, and say in the record what the gap leaves unproven. The profile and map hashes also remain fixed.
6. Read probe: use `explicit_run.sh launch` with `--role primary --tier <selected tier> --sandbox read-only --workdir "$CYCLE_HUB_ROOT"`
   under codex-invocation.md on a one-line grounded task — `wc -l` of a named file
   the cycle will not edit, answer computed by Opus first — artifacts
   `$S/preflight<i>_*`, never reused. Require verified `done/completed` before gating. Valid iff
   `gate.sh … --exit --output --probe` prints `PASS` (banner `approval: never`,
   zero bwrap lines) and the answer equals the precomputed one after trimming
   trailing whitespace. Report any refusal or failure and stop for the approver, with no relaunch (R-5/R-6). The cause is host-side, and a degraded sandbox fabricates plausible success.

