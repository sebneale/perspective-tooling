# Pinned Codex invocation — shared by cycle-plan and cycle-implement

Both skills use this command contract and its gates. Resolve hub-context.md
before launching: paths come from the selected profile, not the skill's
installation directory. Approval defaults to **`never`**. No profile can
silently change the pinned models, sandbox, tools or evidence requirements.
Re-run the relevant synthetic probe after changing an invocation, and on a
new host before using it for a cycle.

## Host precondition (R-1) — before the baseline and any worker/CLI call

After the working set and commission exist, run the profile's applicable
read-only host checks and record commands, output, exit codes and hash in
`$S/r1_check.txt`. Additional host prerequisites differ across installations;
do not require another hub's AppArmor profile or assume its checks passed.
A profile with no additional checks must say so explicitly. The actual CLI
read/write probes still run. A failed check holds at R-1 until repaired.

## Read-only review (cycle-plan rounds; both skills' read probes)

At site 11, shadow plan-review for the applied snapshot and plan-review-d
after a drafter launch. At sites 27 and 32, use the frozen full or delta
scope for pr-review. Follow [tier-routing.md](tier-routing.md).

- `codex-strict-1` pins `--strict-config`, `-a never`, `approval_policy="never"`, `tools.web_search=false` and `mcp_servers={}`.
- Read-only reviews pin the trusted repository workdir, read-only sandbox, frozen model and effort, and priority service tier.

## Workspace-write implementation (cycle-implement items, write probe)

- Workspace-write implementation pins the item worktree or write probe and workspace-write sandbox with the same approval and tool restrictions.
- The router supplies the prompt on stdin, selects the output file, disables color and captures the log. Wrapper detail: [explicit-run.md](explicit-run.md).

`danger-full-access` and any bypass flag are forbidden.

## Launch, wait and resume

    <PLAN_REF>/explicit_run.sh launch "$S" <id> --role <role> --tier <tier> --sandbox <sandbox> \
        --workdir <trusted -C path> --out <output basename> [--wait foreground]

- Freeze role, effort, sandbox, workdir and wait mode with the prompt. The wrapper resolves the model, validates the pairing and data class, and verifies applicable screening.
- Start `helper-read` foreground in one 600,000 ms Bash call. Exit 124 invalidates the attempt. Its one retry runs in the background.
- Start every remaining role with `run_in_background`. Read task output for at most 60 seconds for `RUN … started` or `RUN … done/…`. Ledger `launched <id> wait=run task=<harness task id> run=<12hex|unknown> pid=<pid|unknown>` within 160 bytes, even on immediate completion in a routed set. If no line arrives within 60 seconds, ledger `run=unknown` and call `explicit_run.sh status "$S" <id>`. The printed state decides, not the observer code. Never launch again.

  | `status` prints | Action |
  |---|---|
  | `running …`, also with `obs=21` or `obs=22` | Wait again. Ledger the `run=` value if it is not `-`. |
  | `done/completed` | Ledger the line and gate as usual. The line has no `run=`, so `unknown` stays. |
  | another `done/…`, or `quarantined` | Ledger the line and follow the failure table. `unknown` stays. |
  | `held …` | Stop for the approver under the held rule. |
  | `refused/wrapper …` | Follow the failure table. It is no proof that no worker runs. |
  | no line | Call `status` once more. If there is still no line, stop for the approver. |

- Wait for task completion or use `explicit_run.sh wait "$S" <id> --for <seconds>`, at most 540 seconds per Bash call or 1795 seconds per Monitor slice. Re-arm on `running`. Keep the one-line, 55-minute heartbeat and `Monitors: <task>=@S/<id>_exit:codex`. Waiting never signals the run.
- On resume check the harness task first, then use `explicit_run.sh status "$S" <id>` as the last call before gating. Any `running` line means wait again, including before a run record appears or while the exit file is pending. Ledger the terminal `RUN … done/…` line verbatim, including `adm=` and `warn=`. Only `done/completed` proceeds to the gate. No line from status, wait or peek permits a replacement launch. Never reuse an ID.

In a claimed set the launch record binds the wrapper process to the attempt. After takeover use `wait` on that ID and ledger the result. A displaced launcher reports `CLAIM refused` (4). Lock contention reports `CLAIM busy` (5).

`held` means no live process and no complete, consistent ending. A missing spawn or process-exit record, or a process exit inconsistent with the result, can cause a hold. Observer exit 21 (lost) or 22 (not found) is a reason shown to the approver and invalidates nothing. A stdout-only `ref=` code triggers no refusal handling. Stop, retain the ID and files, read no output and launch no replacement for that role under any ID until the approver rules in a numbered addendum. The ruling may release the role for a new attempt under a new ID.

`quarantined` means evidence changed or appeared after publication. The attempt is invalid. Skip its output and gate.

| Role | Model | Tier | Sandbox |
|---|---|---|---|
| `primary` (plan review, substantive implementation, probes) | `gpt-6.3-astra` | Plan review: `high`; implementation: `medium`; higher efforts only when explicitly requested | `read-only` or `workspace-write` as the skill requires |
| `helper-read` (both cycles), extraction, synthesis and the one content-gap retry | `gpt-6.2-sol` | `medium` | `read-only` |
| `plan-helper` (cycle-plan settled assembly and revisions, D-G6-3) | `gpt-6.2-sol` | `high` | `read-only`; the document is the run's output file (`--out`) |
| `docs-helper` (settled documentation: cycle-implement items and cycle-review documentation fix rounds) | `gpt-6.2-sol` | `medium` | `workspace-write` in the lane's fixed worktree: the item worktree (cycle-implement) or the fix worktree at the PR head (cycle-review, SKILL.md §3) |
| `pr-review` (cycle-review `routine` tier when eligible, D-G6-4) | `gpt-6.2-sol` | `high` | `read-only` at the fetched repository |

For a shadow-enabled launch, use the frozen role pin above with the site rows in [tier-routing.md](tier-routing.md).

`medium` is for cycle-implement, including its read and write probes.
Cycle-plan retains `high|xhigh|max`; freeze and gate its reviewer tier separately.

Helpers follow [sol-helper.md](sol-helper.md). A plan reviewer or substantive
implementer cannot be relabelled as a helper to reduce its tier. Do not add
models, `--json`, API cache flags or CLI resume modes to this invocation for
economy: they change contracts beyond this role extension. The one economy
flag is the service tier: every Codex role runs with
`service_tier="priority"` (OpenAI's Fast tier). Luna and Sol have run on it
since D-G6-6; Astra joined under D-AF-1 (1.6.1), a time-boxed widening the
approver reviews after a week. At the 6.2 pin, the models cache advertised 1.5x speed for
Luna and 2x speed with increased usage for `gpt-6.2-sol` and `gpt-6.2-astra`.
Reverting D-AF-1 restores Astra's default tier here, in `gate.sh` and in the
gate corpus together.

In a set whose routing status is `status/ok`, after freezing and ledgering
the prompt and before dispatch, run
`explain` once per required row and ledger each ROUTE line under the attempt ID
(tier-routing.md), using the commissioned effort of the worker being launched.
A fresh retry gets its own calls even when only the wait mode changes. Resuming the existing run retains its launch evidence.

## Gate the run

Gate every verified `done/completed` with the frozen expectations. Record the completion line with `chk=` and `bw=` alongside the independent gate line. Router exit 5 fails closed.

    "$PLAN_REF/gate.sh" "$S/<id>_stdout.log" --sandbox <s> --workdir <w> --model <frozen model> --tier <tier> \
        --exit "$S/<id>_exit" --output "$S/<out basename>" [--probe]

`--output` is the run's output file: `$S/<out basename>` from the launch's `--out`. `PASS bwrap=<n>` or `FAIL <reasons>`. Always gate against the model/tier frozen
before launch, not values copied back from the observed banner. In
particular, every Sol role requires its frozen effort and
`--model gpt-6.2-sol`; the default still expects Astra and must not be widened
to accept any model. For every role (Astra included, D-AF-1), the CLI's
`warning: Configured service tier … for model \`<model>\` and will be omitted`
line between the banner and the first `codex`/`exec`/`thinking` event fails the
gate; only quoted text later in the transcript is not checked. The default banner expectation is
`approval: never`. **bwrap lines under the strict pin (R-4)**: there is no
escalation path, so a sandbox-helper failure cannot be recovered and a degraded
sandbox may fabricate. (a) Probes run one supervisor-specified command, so pass
`--probe`: any `bwrap:` line fails the gate and the cycle stops for the approver. (b) On a
review or item run the count is reported; if it is > 0, inspect the log: a line
outside any exec output block (helper origin) voids the attempt and stops the
cycle for the approver; a line inside an exec output block is the assessor's own command
(observed 2026-09-05: a reviewer ran `bwrap` to test R-1 inside its sandbox, where
nested namespace creation is refused) and is ledgered, not a void. Reviews then go
through `validate_review.py --mode raw --cite-backing --object … [--prior …]`.

The log must contain an `OpenAI Codex v<X>` line before the banner. A verified completion with `adm=untested` proceeds to the same gate. If the CLI changes its event or warning markers, the absence checks can miss a warning. A passing gate leaves the receipt admission unchanged.

`run_gate_corpus.sh` (gate fixtures and the chained role, pin and launch checks) must stay green through any change to `gate.sh` or to this file.

## Configuration invariants

1. Keep user configuration and its exact trusted Git paths. Never
   `--ignore-user-config` or `--skip-git-repo-check`; a command-level trust
   override does not prove that the sandbox helper can use it.
2. Pin approval to `never` in both CLI and configuration. Keep persisted session evidence.
3. `tools.web_search=false` is insufficient by itself; a line-anchored
   `^web search:` event fails the gate. A missing private file must not cause
   a model to search the web for private content.
4. Keep `mcp_servers={}` and forbid account-hosted tools in every prompt.
   Empty local MCP configuration does not remove all hosted capabilities;
   `gate.sh` also rejects `^mcp: ` events.

## Other traps, all live-proven

- The router feeds the prompt on stdin. A prompt passed as an argument with
  stdin left open sits at "Reading additional input from stdin..." forever in a
  background shell.
- Trust binds to a **git repository**: a trusted path that is not a git repo
  fails with "Not inside a trusted directory…". `git init` first
  (`reset_probes.sh` does); never `--skip-git-repo-check`.
- Logs can carry binary bytes; every grep on them is `grep -a` (`gate.sh`).
- A degraded sandbox fabricates plausible success. Probes carry a precomputed,
  unguessable answer, compared after trimming trailing whitespace; a wrong
  answer is a stop regardless of the bwrap count.
- A `bwrap:` line is not always the helper's — see R-4(b) above.
- The workspace-write banner reads `sandbox: workspace-write [workdir, /tmp,
  $TMPDIR]`; `gate.sh` matches the prefix.
- `--strict-config` refuses unknown keys, so a typo fails loudly — keep it.
- Options go **before** `--` in git commands: `git commit --only -F - -- <paths>`;
  `-F` after `--` is read as a pathspec and the commit silently does not happen
  (bit twice: 2026-08-23 and 2026-09-05 — check `git log -1` after every commit).
