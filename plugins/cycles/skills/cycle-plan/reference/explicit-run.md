# Explicit runs

Use the wrapper from this directory. Explicit runs require modelrouter <!-- router:floor -->0.26.0 or later. Tier routing also accepts exactly <!-- router:tier-legacy -->0.22.1 and 0.22.2.

```text
explicit_run.sh check SET ID
explicit_run.sh launch SET ID --role ROLE --tier EFFORT --sandbox SANDBOX --workdir ABS --out BASENAME [--wait foreground|background]
explicit_run.sh status SET ID
explicit_run.sh wait SET ID --for SECONDS
explicit_run.sh peek SET ID
explicit_run.sh admissions SET
explicit_run.sh reject SET ID|research/ID --why gate|invalid-review|no-work|made-up|write-scope|unusable
explicit_run.sh failures SET [--since YYYY-MM] [--list]
```

Use a fresh ID of 1–40 ASCII letters, digits, underscores or hyphens, beginning with a letter or digit. The substrings `_run_`, `_route_`, `_renv_` and `_rerr_` are reserved.

Pass S’s canonical absolute path as `SET`, optionally followed by one `/`. The canonical set must be a direct child of plan-cycle, implementation-cycle, review-cycle or spec-cycle under the scratch root. The cycle-spec skill limits spec sets to read-only launches. The wrapper applies the same worktree rules to spec and plan sets. All three directories must be owned by the caller and lack world write. The environment and frozen scratch roots must agree when both are present. The wrapper uses CYCLE_PYTHON or its frozen binding. The client reads CYCLE_RUN_PYTHON, CYCLE_RUN_LAUNCH, CYCLE_RUN_CLASS, CYCLE_RESEARCH_MODE, CYCLE_RESEARCH_DEST, CYCLE_HUB_ROOT, CYCLE_SCRATCH_ROOT and SENSITIVE_POLICY from the Bindings section in hub_context.md. The check uses CYCLE_RESEARCH_MODE and CYCLE_RESEARCH_DEST only to decide whether the Claude contract counts. A sensitive policy in either the environment or the bindings requires prompt screening.

Run check after freezing state.md, repos.tsv and hub_context.md. A fresh check validates the interpreter, version and bare run usage refusal, then requests admissions before creating run_status.json. A resume check repeats the version and admissions calls under a fresh ID. Ledger RUN and ADMIT verbatim. ADMIT shows Claude ro (fresh), Codex caller-ro (proof directory), Codex web-search availability (fresh), and the first twelve hex digits of the report digest. A changed or unreadable Codex contract holds; Claude holds only with frozen research on and a Claude destination. Changed Claude help text does not stop a cycle that launches only Codex. Shape and tier predictions do not hold. On both checks, exit= reports the --version exit once that call returns. Every router call uses the private run-state directory directly under the scratch root. The client checks ownership, permissions, canonical location and separation from sets, repositories and workdirs before calling.

Launch consumes ID_prompt.md. The role, effort, sandbox and workdir select the cell. Only helper-read can launch in the foreground. Each launch requires a shipped configuration and any applicable Codex web risk acceptance. The shipped configurations cover eleven ordinary role cells. A separate Luna low cell verifies saved requests. Before dispatch the client exclusively creates ID_run_request.json (run-request-1) with identity, cell, switches, prompt digest and size, logical paths, router identity and complete argv.

| Role | Effort | Sandbox and workdir |
|---|---|---|
| primary (Astra) | medium, high, xhigh, max | read-only in the hub or workspace-write in the fixed worktree or write-probe root |
| helper-read | medium (Sol) | read-only in the hub |
| plan-helper (Sol) | high | read-only in the hub |
| pr-review (Sol) | high | read-only in the fetched repository |
| docs-helper (Sol) | medium | workspace-write in the fixed worktree |

Workspace-write admits the fixed `$CYCLE_SCRATCH_ROOT/implementation-cycle/wt/<repo-id>` and `$CYCLE_SCRATCH_ROOT/review-cycle/wt/<repo-id>` worktrees for mapped IDs. Primary also admits the writeprobe and writeprobe2 roots recorded in probes.tsv. A profile-given fix worktree outside those roots is refused `why=path`; cycle-review holds at R-1. A fixed worktree whose holder record does not name this set is refused `why=holder` ([fixed worktree holder](../../cycle-implement/reference/boundaries.md#fixed-worktree-holder)).

The router owns the named output, ID_receipt.json and its .run and usage siblings, ID_exit, and ID_stdout.log and its .events and .a1 siblings. The output .a1 sibling is reserved. Check saves exact report bytes exclusively as ID_run_admissions.json (0600). The wrapper retains ID_run_spawn.json, ID_run_result.json, ID_run_err.log (up to 64 KiB), ID_run_procexit.json and ID_run_verdict.json. The child publishes its process identity before exec. The wrapper records its exit before reaping it.

Status and wait print running while either recorded process identity is alive. A complete result requires a readable request, complete captured line, process-exit record, run record, receipt and numeric exit file. A verified refusal with matching process and line exits of 2 may precede the router artifacts. The client compares identities, switches, paths, output and configuration digests. Before the first verdict, a web receipt must match the requested format (Claude `claude-web-events/1`, Codex `codex-web-log/1`), the archive path and its measured length and digest. Codex also requires the log to match both measurements. Null events are allowed only for a non-completed outcome. A mismatch gives `done/invalid` (4). A null line output requires a null receipt output. Verification skips output path, byte and digest comparisons and still records presence at the requested path. It checks the exit file against child_exit, falling back to exit_code for a null child exit. A trusted completion requires a known admission status from the receipt. Missing or unknown admission gives `done/untrusted` (exit 5).

Missing completion prerequisites or a mismatch between the recorded process exit and the result line can produce held when neither recorded process is live. Launch compares the recorded state directory with the scratch-root run-state directory before replay. A mismatch skips the observer and returns running or confirmed held with obs=-. If observer checks prevent the call during launch reconciliation, it likewise uses obs=-. Every held result, including one after a failure, requires a confirming reading at least two seconds after the first. ID_run_observed.json retains the observer answer and completion evidence. Stop for the approver on held, retain the attempt and do not consume its output or relaunch. A duplicate launch with a request but no verdict or quarantine refuses why=path before any router call (99). A negative wait time likewise refuses why=wait (99). Once launch publishes its request or enters replay, a failure gives running (20) while a recorded process is alive and held (23) only when none is. With a request present, wait and status follow the same rule unless they refuse the state directory before the observer call (99). If the observer cannot start, the client reports obs=- and continues reconciliation. A confirmed hold then records a null observer answer. While a recorded process is live, wait re-reads once a second through its deadline. Observer exits describe the observer alone. A later status reads the evidence again.

A published verdict records presence, length and digest of each present receipt, output, exit, log and events file, and the number in the exit file. Launch, status and wait re-check these files before returning a stored verdict. Changed, missing or newly appeared evidence creates ID_run_quarantine.json and bars consumption. Peek reads identities and availability and reports live, settled or gone without writing or calling the router.

Ledger the single-line RUN records verbatim. Started gives the run prefix and PID. Running and held include the observer exit. Held ends with `ref=<code|-> adm=- warn=-`. Done reports exit, refusal, output, receipt and configuration digest prefixes, check verdict, bwrap count and elapsed milliseconds, and two independent fields. `adm=` reports the receipt admission and `warn=` reports warning codes. At 159 bytes the warning field becomes a count, then the ID and output or receipt prefixes may shorten. The verdict JSON retains the full warnings, admission source and any admitted flags. Quarantined names the differing artifact and prior verdict. Fields outside the compact value grammar print as long.

Run `explicit_run.sh admissions "$S"` at closeout. The receipt-only reader prints an `ADMISSIONS runs=…` line with counts for top-level and research runs, followed by one `NOT-PROVED` line per unproved run. `ADMISSIONS unavailable` means the set or its bindings were refused or the admission evidence could not be read, so no counts are available. Name each untested or admitted run in the closeout with its printed `NOT-PROVED <id> untested …` or `NOT-PROVED <id> admitted …` line, including level=<l> after warning codes when present. If a stored completion lacks a known receipt-sourced admission, or its request router version falls below the floor or differs from the version in the evidence-verified receipt, it replays as `done/untrusted … adm=unreadable` (exit 5) and `explicit_run.sh admissions` reports `NOT-PROVED <id> unreadable -`. A quarantine marker takes precedence over a stored verdict.

## Failure log

Every run that gets a result or a confirmed hold adds a line to `$CYCLE_SCRATCH_ROOT/run-state/cycle-log/runs`, and one more when its result changes: time, month, host, set, ID, hash of the prompt, model, effort, role, class, reason and the path of the evidence. The last line of a run is its result, so a held run that completes later counts as completed. A set made again under the same name with the same prompt text counts as the same run. A run logged as `completed` and then as `untrusted` stays `untrusted`, even if a later `status` trusts it again. If `untrusted` was logged first, a later `status` that trusts the run adds `completed`. The run then counts as completed, even if a still later `status` does not trust it. Every class except `completed` counts as failed, whatever caused it. All lines of a run belong to the month of the first. The file holds no prompt or output text. The log never changes the result or the exit code of a run. If it cannot be written, or its lock stays busy for two seconds, the wrapper prints `RUNLOG unavailable` on stderr, and the next `status` of that run adds the line. To start a new log, move the folder away.

A completed run can still have unusable output. When the supervisor voids such an attempt, run `explicit_run.sh reject "$S" <id> --why <reason>` once, in a claimed set with `research/<id>` for a research run. The reasons are `gate` (`gate.sh` or the research gate failed), `invalid-review` (the review validator failed), `no-work` (the commissioned searches or commands were not run), `made-up` (claimed output that a rerun contradicts), `write-scope` (writes outside the brief) and `unusable`. It prints `RUN <id> rejected why=<reason>`. Other results are logged without it. `RUN <id> reject/unavailable why=<why>` (99) means that the judgment was not logged: `verdict` when the set has no completed verdict for that ID or the run is quarantined, `log` when the log could not be written, `reason` for an unknown reason, and otherwise the set, its bindings or the ID were refused. Correct a wrong argument. Otherwise ledger the line and go on.

`failures` reads the log of all sets under the scratch root. It prints one total line and one `MODEL <model>/<effort>/<role>` line with runs, failed runs, rate and classes. `--since` takes the first month to count, and `--list` adds one line per failed run. The log starts with the first run after the update. An older run is added when its status is read again. Claude agents, the local lane and a wrapper refusal before the call are not covered. `FAILURES unavailable` (99) means that the set or its bindings were refused, that the folder or the file is a link, belongs to someone else or can be written by others, that its lock is busy, or with `why=since` that the month is not `YYYY-MM`.

| Exit | Meaning |
|---:|---|
| 0 | check/ok, done/completed, peek, rejected or a `failures` report |
| 2 | done/refused |
| 3 | done/failed |
| 4 | done/invalid, done/drift or quarantined |
| 5 | done/untrusted |
| 20 | running |
| 23 | held |
| 99 | check/unavailable, refused/wrapper, reject/unavailable, `ADMISSIONS unavailable` or `FAILURES unavailable` |

A wrapper refusal prints `RUN <id> refused/wrapper cmd=<command> why=<reason>` (99). The command is `launch`, `wait`, `status`, `peek` or `check`. Any other command in this line prints as `-`. A `check/unavailable` line has no `cmd=`.

Pre-call reasons include set (confinement or missing set inputs), bindings (incomplete frozen configuration), role, wait, prompt, screen, class, version, path, trust, risk and state. An existing admissions target refuses path before any router call. Check also reports usage, drift, admissions (invalid or failed report) or contract (start-up hold).

On a fresh or resumed check, only `why=contract` adds a final field to the RUN line. It lists each tool that caused the hold once, in name order. The field is `tool=claude`, `tool=codex` or `tool=claude,codex`.

In a claimed set, a writer requires the current owner session. A command refused at entry prints only `CLAIM refused …` and exits 4. A launcher displaced after its `started` announcement prints the refusal as its final line. A single `CLAIM busy` line exits 5. An invalid claim timing setting prints `FAIL` and exits 1.

Registration creates `<id>_run_launch.json` with the wrapper PID, start ticks, boot ID, owner session and claim generation. After takeover the registered wrapper finishes its completion files. The new owner uses `status` or `wait` to publish and ledger the outcome without dispatching again. A temporary file left by a lost launcher is never adopted.

The first word distinguishes a `CLAIM` refusal from a `RUN` result at exit 4 (done/invalid, done/drift or quarantined). Any session can use `peek`, `admissions` and `failures`. In a claimed set only, `peek <S> research/<id>` reads the request, process records, completion artifacts and verdict under `<S>/research/<id>/` to report whether the attempt is live, settled or gone.
