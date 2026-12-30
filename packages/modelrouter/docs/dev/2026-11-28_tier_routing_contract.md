# Tier routing contract for 0.22.0

The supported invocation for cycle-skills and operators is
`<python> -P -m modelrouter …`. The `modelrouter` console script is a
convenience. Whether it works after the skill installer renames the
relocatable environment is unverified until Phase 10 tests it (gap E9).
This is the offline-tested Phase 1–7 interface.
No live Codex, Claude, Gemini, local call or wake run has been
made for it. Phases 9–12 (release, skill re-pin, host delivery and enablement)
are pending.

## T1. Tier policy

`modelrouter/routing/tiers.toml` is a separate schema-version-1 resource.
A tier has a rank and an ordered chain. The walk considers only that chain.
Rank compares tiers for a gate minimum. Packaged agent entries below give
the default effort first, then other supported efforts.

| Tier | Rank | Destinations in order |
| --- | ---: | --- |
| `extract-cheap` | 1 | `claude/claude-haiku-5-5` (low, medium), `localai/gemma` for `json.extract` |
| `synthesise-mid` | 2 | `codex/gpt-6.2-sol` (medium, high), `claude/claude-sonnet-5-6` (high), `localai/gemma` for `docs.draft` |
| `implement-agentic` | 3 | `codex/gpt-6.3-astra` (medium, high, xhigh, max), `claude/claude-sonnet-5-6` (high) |
| `review-frontier` | 4 | `codex/gpt-6.3-astra` (high, xhigh, max), `claude/claude-fable-5-2` (high), `claude/claude-opus-5-6` (high) |
| `design-frontier` | 4 | `claude/claude-fable-5-2` (high), `codex/gpt-6.3-astra` (high, xhigh, max), `claude/claude-opus-5-6` (high) |

From 0.27.0, the tiers use `claude-sonnet-5-6` and `claude-opus-5-6`.
Modelrouter refuses tier-policy overrides containing `claude-opus-5-5`,
`claude-sonnet-5-5` or the old `extract-cheap` entry for `codex/gpt-6-luna`.

From 0.26.0, the three Astra rows use `gpt-6.3-astra` at the same efforts
(D-NXR-30).

All three packaged gates require independence. `plan-review` and
`implementation-review` require at least `review-frontier` rank.
`routine-review` requires at least `synthesise-mid` rank.

In `modelrouter/routing/tiers.py`, `load_tier_policy` uses an explicit path
first, then `MODELROUTER_TIER_POLICY`, then the package.
`PBAWRAPPER_TIER_POLICY` has no effect since the shim removal.
A user override is a complete TOML file with the same schema,
absolute path, regular file, at most 1 MiB, and both its given and resolved
paths must pass the protected-path check. The trusted base is the packaged
policy. Unknown keys are rejected.

- Keep all tier names, ranks, gate definitions and destination families.
  Within each tier, reorder, remove or disable entries (an empty chain is
  valid). Each retained identity may occur once. Agent identity is runner
  plus model, call identity is profile plus task class.
- Narrow the nonempty `efforts` list and choose its default `effort` from
  it. Claude's `launch` is a nonempty ordered subset of the original.
  Packaged Claude entries prefer `harness` then `cli`. Codex uses
  `service_tier = "priority"`. Families are `openai`, `anthropic` and
  `google` for the packaged Codex, Claude and local entries respectively.
- Set `enabled` (default true), Codex `service_tier`, Claude's positive
  finite `budget_usd`, and nonnegative integer cooldown `default_s` and `max_s`
  within schema rules (`default_s <= max_s`). Keep every packaged data
  class. An override may narrow `any` to `local-only` and may add only
  `local-only` classes. Overrides confer no remote approval.

## T2. Execution and caller-managed decisions

The command handlers are `modelrouter/routing/tier_run.py` and
`modelrouter/routing/tier_complete.py`. The CLI adapters live under
`modelrouter/routing/runners/`. An `agent` entry names a runner and model.
For `cli`, the adapter starts one
agent process per attempt, with its own process group, in the requested
working directory. The prompt goes to stdin. Codex uses strict exec settings,
the requested sandbox, approval never, web search off
(`-c tools.web_search=false -c web_search="disabled"`) and a named output.
The adapter passes `-c mcp_servers={}`. Offline checks showed that `--strict-config` accepts
`web_search="disabled"` on Codex 0.171.0, 0.172.0 and 0.174.0. Only 0.174.0
was shown to perform no web searches. The listed versions from 0.156.1 to
0.170.0 were not tested. A version that rejects the key fails at configuration
load, so the run ends before any search. Its combined stdout/stderr goes to the log. Claude uses
restricted print mode with Read, Glob and Grep, adding Edit and Write with
acceptEdits for workspace-write. Its stdout is captured for exclusive output
publication and stderr goes to the log. The Gemini adapter is registered but
unverified (`availability: runner unverified`), with no packaged chain entry.
There is no verified production Gemini argument table.

From 0.26.0, Codex 0.178.0 also accepts the key under `--strict-config` and
made no web searches in the live explicit run with web off.

The 0.26.0 offline probe showed that `-c mcp_servers={}` left the server
listing unchanged on Codex 0.174.0 and 0.178.0. In versions after 0.26.0,
the runner uses the explicit-run MCP check before each Codex CLI tier
attempt. Version 0.26.0 and earlier start Codex without it. The check runs
`codex mcp list --json` with the attempt's working directory, environment
and `-c` options. From 0.29.0 the program and this check receive only the
environment names in `modelrouter/routing/explicit/childenv.py`. An empty list or a list in which every server has
`enabled: false` permits launch. An enabled server or an unreadable listing
skips the entry with `availability: mcp servers not excluded` and detail
`null`. The other validated Codex versions were not probed. If one of them
gives no readable listing, its entry is skipped in the same way. The tier
run tries the next entry. This skip does not archive files.
C9 still fails a run if its log contains a line beginning `mcp: `.

From 0.26.1, a Codex CLI attempt checks `codex-code-mode-host` after the
MCP listing passes and before archiving earlier artifacts. Modelrouter
looks Codex up once, from the caller's folder and PATH, and resolves
links once. It uses that one file for the version probe, the MCP
listing, the host check and the launch. A relative PATH entry therefore
counts from the caller's folder, as in explicit runs, and not from the
run folder. It probes the host beside the resolved file with `--help`.
An absent host beside a `#!` wrapper defers the decision to C13. Other
missing or unusable hosts skip the entry with `availability: codex tool
host unavailable` and detail `null`. The tier tries the next entry. This
skip leaves earlier log and output files in place. If that file cannot
run, the entry is skipped as `availability: version unknown`. If it goes
away after the version probe, the MCP listing is unreadable and the
entry is skipped for that reason. No other `codex` on PATH is started in
its place.

`tier explain --probe` and `modelrouter admissions` have no run working
directory, so they check neither the MCP listing nor the tool host.
Harness launches are started by the caller.

Provide an existing absolute workdir and canonical, existing, caller-owned
artifact directories outside Git, without world-write permission. Keep roots
disjoint from the workdir, approvals and state. The workdir must neither
contain nor lie inside the state directory or the approvals directory; a
violation is refused before the chain as `invalid-workdir`. Provide an
absolute nonempty regular prompt. Keep the named write targets under the
roots, their parents existing, and inputs, targets, proof and archive names
distinct by path and inode. Log, exit, receipt and archive names must be
free. Output may also start as an empty caller-owned singly linked regular
file. Before a fallback attempt the previous log and output, when present,
are archived with `.a1`, `.a2`, etc. An unsafe archive stops fallback. A
terminal CLI attempt with an observed exit writes the child status to the
exit file. A terminal call or harness decision has no child exit file of its
own.

Progress goes to stderr: `launched <id> pid <pid> dest <destination> attempt <n>`,
`heartbeat <id> HH:MMZ` at 55-minute intervals, and `done <id> exit <code>`.
If survivors remain after cleanup, stderr reports `stop <id> group <pid> survivors <n>`. Interrupt or
timeout stops the group with SIGTERM and escalation to SIGKILL after five
seconds. Surviving members after normal leader exit get the same cleanup and
the leader's status governs (provisional, PD-T2.2-1). Both lifecycles wait.
The default CLI timeout is 540 seconds for blocking and unlimited for
background. An explicit timeout is positive finite seconds. A call receives
the remaining explicit request deadline.

A `call` entry offers a single text request to the existing endpoint router
with its task class and an allowlist containing just its profile. It requires
`--local`, shape `text`, no explicit effort, and the effective profile's
`served_name` must equal the packaged binding. Executable calls use a
local `vllm` profile and an approved endpoint origin. `--wake` opts in to call wake
handling. Without it a local run suppresses both wake paths. With `--local`
a non-UTF-8 prompt is refused pre-chain as `invalid-prompt`, even if an
agent comes first (provisional, PD-item7b-1). Otherwise agents accept bytes.

| Attempt result | What the walk does |
| --- | --- |
| `launch_failed` | Try the next entry. No agent started. |
| `call_unavailable`, `rate_limit` | Continue for underlying `no_candidate` or `unavailable`, or for `rejected` with an HTTP 429 attempt (record cooldown). |
| `usage_limit` | Record cooldown. Continue only for read-only. |
| `completed`, `check_failed` | Stop after checking the result. A local `ok` reply must also be published and pass output checks. |
| `runner_failed`, `timeout`, `interrupted` | Stop. A started write attempt is terminal. |
| `call_rejected`, `call_output_invalid`, `call_failed` | Stop for other rejection, truncated/invalid output, or auth/redirect/malformed failure respectively. An underlying configuration refusal also records `call_failed` but makes the route `config`. |

If all entries were skipped, the run yields `no_candidate`. If every
attempt allowed fallback and the chain runs out or archiving stops it, the
result is `exhausted`. Inspect the attempts before commissioning further work.

**Harness hand-off.** When an offered Claude harness mode wins, exit 10
means `decided`. The router starts no child for that entry. Earlier attempts
may exist. Act only on the successful envelope's `next` instruction. The
caller supplies the isolation and launches and observes the agent. Report
the result with `tier complete`, using the original decision receipt and
the same state directory. Completion is a separate receipt. A completed
report requires observed model and effort matching the decision to pass.
If JSON or schema validation was requested it also needs the finished
output, and a frozen schema needs matching schema bytes. Without a frozen
schema, supplying one is refused. Output otherwise is optional. The
completion reads this finished file under an artifact root.

| Reported status | Effect | Continuation permitted |
| --- | --- | --- |
| `completed` | Evaluate supplied output and attestation. Accept only if every check passes. | Never |
| `failed` | Record failure. | Read-only |
| `usage-limit` | Record caller-reported cooldown once. | Read-only |
| `abandoned` | Close an unused decision. | Either sandbox |

A lock serializes completion reservation, cooldown application and
publication. Repeating an identical report returns the original bytes and
exit code. A conflicting report is refused. Recovery reconciles an uncertain
publication at its recorded location before permitting another destination.

**Continuation.** Pass both `--after` (decision) and `--after-completion`
(published completion). Supply new run artifacts. The router binds the
decision kind, selection and route digest, the completion digest and published
record in the same store, and retry permission. Repeat the tier, gate, role,
effort, shape, sandbox, data class, author set, launch offers, runner
exclusion, wake, probe-run setting, workdir, prompt bytes and validation.
Policy source and hash must match. Binding refusals distinguish, among others,
`invalid-route-receipt`, `completion-mismatch`, `completion-not-published`,
`state-dir-mismatch`, `retry-not-permitted`, `request-mismatch` and
`policy-mismatch` (provisional, PD-T2.6-2). Entries through the decision's
index are skipped. Updated approvals and cooldown are evaluated on the rest.

A workspace-write continuation takes a locked exclusive claim in
`completions/<route_id>.claim.json` before walking. A claim in state
`claimed` refuses every further continuation of that completion with
`continuation-claimed`, whatever its `id`. It stays claimed on
a decision, interrupt, started CLI or potentially executed call. Release
happens only at the end of a walk that returned no decision and whose
attempt rows all show that nothing executed. There may be no rows, or
only failed CLI starts and unavailable or rate-limited calls whose
generation requests, if any, all received HTTP 429. A command that ends
after taking the claim and before that release point leaves it `claimed`,
even on a configuration or runner refusal before the first launch. Such a
claim is never retaken. The caller returns the item to its supervisor,
which may commission a fresh, separately authorised attempt outside the
continuation process.
A publication failure does not itself consume a releasable claim. Read-only
needs no claim.
With `--harness` or `--after`, a secret-shaped workdir is refused before
execution because its redacted value cannot bind (provisional, PD-T2.6-3).

## T3. Output and runner checks

`modelrouter/routing/checks.py` checks saved evidence. `check codex` prints
one gate line, `PASS bwrap=<n>` or `FAIL <reason>` with additional reasons
joined by a semicolon and space. Checks with absent optional inputs are
omitted. The caller judges a positive bwrap count outside probe mode.

| ID | Evidence |
| --- | --- |
| C1 | Readable, nonempty log |
| C2 | Supplied exit file reads as status zero |
| C3 | Supplied output exists and is nonempty |
| C4 | Nonempty Codex banner between divider lines |
| C5 | Banner matches workdir, model, openai provider, approval and reasoning effort |
| C6 | Banner sandbox matches |
| C7 | Codex version header before the banner |
| C8 | Packaged validated version or directory-local proof, unless `--cli-any` |
| C9 | No web-search or MCP event lines |
| C10 | No dropped service-tier warning in the startup region |
| C11 | Count lines beginning with `bwrap:`. Fail on a nonzero count with probe and approval never. |
| C12 | Gate argument usage failure |
| C13 | Count Codex tool host failure lines after the banner and before the first exact `exec` line. Fail on a nonzero count with `code-mode host failures: <n>`. Caller logging settings can hide tool-router errors. Prompt and model text before the first `exec` line are scanned too and can cause a false failure or end the scan early. |
| G1 | CLI exit zero |
| G2 | Nonempty output (regular file when checking a path) |
| G3 | Valid JSON with finite numbers, when JSON or schema requested |
| G4 | Instance validates against supplied JSON Schema, with no external retrieval |

For G4, reached unresolved references fail the check. An absent `$schema`
uses the latest draft and an unknown declared draft is a configuration error.
This follows the planned case table where it differs from the scorer
(provisional, PD-T3.4-1 and PD-T3.4-2). A missing schema dependency refuses
preflight (`modelrouter[schema]` supplies the dependency). After a child
exits, a validator configuration failure becomes G4
`schema check unavailable` (provisional, PD-T3.4-3).

Claude CLI records G5 version evidence. G6 (model), G7 (effort) and
`hermeticity` are `not_evaluated` with detail `no evidenced marker`
(provisional, PD-T3.5-2). Harness completion compares the caller's
attested model and effort under G6 and G7.

With `cli-check codex` removed in 0.25.0, the harness's `cli_check.sh` writes
the `codex_cli_validated` proof file that `check codex` still reads.

## T4. Availability and cooldown

Availability is evaluated in `modelrouter/routing/tier_walk.py`. For a
CLI run, check approval before the version process. Check for the
executable, a verified adapter, and a validated version. Missing adapters
are unverified (provisional, PD-T2.5-1). Gemini is explicitly blocked.
Explain without probing uses executable lookup only for CLI availability.
The five-second version probe receives only PATH and merges stderr into
stdout. Codex recognizes a `codex-cli` version line. Claude reads the first
whitespace-separated token of the first line, and only when that token is
a dotted number; otherwise the version is unknown. In 0.23.0 the validated
Claude versions are 2.1.332, 2.1.335 and 2.1.336; from 0.24.0
the list adds 2.1.339; from 0.24.1 it adds 2.1.340.
From 0.26.0, it adds 2.1.351 (G-PROVE-351), and the validated Codex list
adds 0.178.0.
From 0.26.1, Claude Code 2.1.354 is validated for tier runs and for explicit
web runs after live proof.
From 0.27.0, Claude Code 2.1.355 is validated for tier runs and for explicit
web runs after live proof. Its help text is identical to 2.1.354's.
From 0.28.1, Claude Code 2.1.358 is validated for tier runs and for explicit
web runs after live proof. Its help text is identical to 2.1.355's.
With explain probing, version refusal
for an installed Codex or Claude precedes approval refusal (provisional, PD-T4.1-1,
PD-T4.1-2 and PD-T4.1-3).
During a run, `modelrouter/routing/tier_run.py` checks the MCP listing and
tool host before each Codex CLI attempt (T2). Explain omits those checks.

`modelrouter/routing/state.py` and `modelrouter/routing/cooldown.py`
manage the store and its cache. `MODELROUTER_STATE_DIR` selects the store, otherwise
`${XDG_STATE_HOME:-$HOME/.local/state}/modelrouter`.
`PBAWRAPPER_STATE_DIR` has no effect since the shim removal.
Set `MODELROUTER_STATE_DIR` to a clean absolute path outside Git and disjoint from approvals.
Reads do not create it.
Writes check directory ownership, permissions, symlinks and file identity,
using private directories, mode-0600 files, locks and atomic publication.

`cooldown.json` contains entries with `since`, `until` (Unix seconds),
`reason`, `source`, `hits` and `route_id`. Exact destinations and
`codex/*`, `claude/*`, `gemini/*` are supported. An unexpired match with
the latest expiry wins, exact match on a tie. Automatic cooldown starts
at 1800 s and doubles for repeated active hits up to 21600 s under the
packaged policy. CLI usage-limit patterns ship empty. An ordinary nonzero
exit does not establish a usage limit. Local HTTP 429 and a harness
`usage-limit` report have their own event sources. Manual set takes a
positive integer duration. List returns active entries and reports
`cooldown: cache unreadable` if the cache cannot be read. From 0.29.0 a
write to an unreadable cache, or to one with another schema version, is
refused, so that live entries are not lost. `cooldown clear --all` resets it.
`tier complete` still completes: its receipt starts the cooldown events with the
`unreadable` row, and the cache does not take the new entry. A cache file that is
a link or belongs to another user is refused by every write and by a
`usage-limit` completion, and `--all` does not reset it. Remove it by hand.

Skip reasons are closed. Each row identifies the chain index and destination.
A cooldown skip includes its expiry. Read the full reason including its prefix.

| Category | Exact reasons |
| --- | --- |
| Constraints | `constraint: family equals author`, `constraint: data class not local`, `constraint: remote not approved`, `constraint: effort unsupported`, `constraint: shape`, `constraint: sandbox unsupported`, `constraint: served model not packaged` |
| Agent availability | `availability: not installed`, `availability: version unknown`, `availability: version not validated`, `availability: harness not offered`, `availability: cli launch excluded`, `availability: runner excluded`, `availability: runner unverified`, `availability: mcp servers not excluded`, `availability: codex tool host unavailable` |
| Call availability | `availability: local not offered`, `availability: call not executable`, `availability: endpoint unhealthy`, `availability: model not served` |
| Policy, cache or continuation | `disabled: entry`, `cooldown: active`, `prior: attempted` |
| Walk stopped | `not reached: selected earlier`, `not reached: decided earlier`, `not reached: terminal earlier`, `not reached: barrier failed` |

## T5. Constraints and approvals

Unknown tier, gate or data class is a configuration refusal. A gated
request must meet the rank minimum and supply at least one author family
for an independent gate. The walker skips disabled entries, then applies
shape, effort, sandbox, family and data class. An explicit effort must be
supported. Shape `agent` excludes calls. Either supported sandbox may be
requested. Every supplied author family excludes that family, even without
a gate. `synthetic` has locality `any` in the package. A `local-only` class
excludes remote agents, including harness decisions.

`modelrouter/routing/approvals.py` requires an exact destination and
data-class match for a remote CLI in
`.config/modelrouter/remote-approvals.toml` under the operating system
account home. HOME and the policy override cannot move this file.
Schema version 1 requires `[[approved]]` rows with `destination`,
`data_classes`, `approved_by` and `approved_on`. Duplicate destinations,
invalid rows or unsafe paths make the file unusable. The directory and regular
file must belong to the user and forbid group/other writes. Symlink traversal
is refused. An absent file grants no CLI launch. The skip detail identifies
`no approvals file`, `approvals unusable`, `destination not listed` or
`data class not listed`. Offering a harness permits a decision, with the
caller responsible for launch and sandbox enforcement. Local calls still
require their profile, task and endpoint eligibility.

## T6. Receipts and publication

`modelrouter/routing/tier_receipt.py` defines schema 2 for `tier-route`
and `tier-completion`. A local attempt
can embed an existing schema-1 call receipt. The following groups describe
**top-level** route keys. The plan groups request and result fields
conceptually. The wire format is flat (provisional, PD-T6.2-1).

| Route keys | Contents |
| --- | --- |
| `schema_version`, `kind`, `modelrouter_version`, `route_id`, `id`, `mode`, `created_at` | Version 2, type, package version, fresh 32-digit lowercase hex route ID, caller ID, `run` or `explain`, UTC timestamp. Explain sets `id` to `explain` (provisional, PD-T6.2-2). |
| `policy`, `approvals`, `store` | Policy has `source` (packaged or override), `sha256`, `schema_version`. Approvals expose only `present`, `sha256`, `usable`, `reason`, `source`. Before a read the placeholder has false presence/usability and null digest/reason (provisional, PD-T5.1-1). Store has `state_dir_sha256` or is null before state resolution. |
| `tier`, `gate`, `role`, `effort_requested`, `shape`, `sandbox`, `data_class`, `author_families` | Request selectors, including the sorted unique author set. |
| `harness_offered`, `harness_only`, `exclude_runner`, `local_offered`, `wake_requested`, `probe_run` | Caller offers, exclusions and Codex run check mode. |
| `lifecycle`, `timeout_s`, `workdir`, `artifact_roots`, `after_route_id`, `after_completion_sha256` | Execution parameters and prior decision/completion binding. A refused continuation has non-null prior identifiers only once the binding succeeded (item6d supervisor rule). |
| `prompt`, `paths`, `validation` | Prompt `sha256` and `bytes`. Paths contain `output`, `log`, `exit_file`. Validation contains `json_output`, `schema_sha256`. |
| `chain`, `constraints`, `skips`, `cooldown_events`, `attempts` | Ordered evidence detailed below. |
| `selected`, `outcome`, `failure_stage`, `output`, `sandbox_enforced_by`, `shadow` | Selection has `index`, `destination`, `model`, `effort`, `launch` or is null. Failure stage can be `pre-chain`, `barrier`, `attempt` or null. Output is null or `path`, `sha256`, `bytes`. Sandbox responsibility is `caller` for a harness selection, otherwise `runner`. See T7 for outcomes and T8 for shadow. |
| `started_at`, `finished_at`, `elapsed_ms`, `deadline_ms` | UTC timestamps and elapsed milliseconds. The tier commands leave `deadline_ms` null. |

- A chain row contains `index` (zero-based), `kind`, `destination`,
  `runner`, `model`, `family`, `effort`, `launch` and `locality`.
  A constraint has `name`, `inputs` (including `index`) and `result`
  (`applied` or `refused`). A skip has `index`, `destination`, `reason`,
  `detail`, `until`.
- A cooldown event has `destination`, `action`, `reason`, `source`,
  `until`. Actions are `hit`, `set`, `extended`, `refused`, `unreadable`.
  A hit describes the matching cache key and its values. An unreadable row
  occurs at most once, all other fields null. Events describe the computed
  event even if a write was refused (provisional, PD-T2.6-1 and PD-T4.3-1).
- An attempt contains `index`, `destination`, `launch`, `argv`,
  `argv_sha256`, `argv_template`, `cli_version`, `pid`, `started_at`,
  `elapsed_ms`, `exit_code`, `signal`, `outcome`, `usage_limit`,
  `checks`, `check_line`, `bwrap`, `call_receipt`. CLI-only evidence can
  be null on calls. Usage-limit evidence includes `source` and `until`.
  Check rows contain `id`, `status` (`pass`, `fail`, `not_evaluated`)
  and `detail`.

A completion contains `schema_version`, `kind`, `modelrouter_version`,
`route_id`, `route_receipt_sha256`, `status`, `attested`, `accepted`,
`retry_permitted`, `output`, `checks`, `cooldown_events`, `decided_at`
and `completed_at`. The caller supplies the attested `agent_name`,
`agent_id`, `observed_model`, `observed_effort` and `brief_sha256`.
These can be null subject to T2's status rules.

Hash the exact serialized bytes: UTF-8 JSON, sorted keys, compact separators,
unescaped Unicode, finite numbers and one trailing newline. The writer
creates a private temporary file, flushes and fsyncs it and links it to the
final name exclusively, mode 0600. Never overwrite a prior decision.
For a displaced run receipt, read the envelope's receipt. The router tries
`receipts/<YYYYMMDD>/<route_id>.json` under the store and returns the
recovery path if successful. A displaced explain returns its receipt in the
envelope and a null path (provisional, PD-T6.4-1). A run refused before
the walk returns any receipt in the envelope only. Usage errors can precede
receipt construction. An interrupt during final progress reporting may
leave a first-entry run without a receipt even after its child has stopped
(known limitation BL-item5e-2). Treat a missing receipt as an unknown
execution state.

Receipts record digests and sizes for prompt and output, without their text
or environment contents. Secret-shaped argv elements become `[redacted]`
before hashing. Public identifiers and secret-shaped artifact paths are
scrubbed. Artifact roots reflect the given paths, including relative paths
on refusal. The library retains the real explain publication path while
the CLI redacts a secret-shaped requested receipt path (provisional,
PD-T6.2-4 including (b) and (c)). In continuation comparison, author
families of 32 or more characters collapse to the redacted representation
(item7b recorded exception). The packaged families are all shorter.

## T7. Command line and exit status

Use the supported invocation `<python> -P -m modelrouter …` for the
commands below. The `modelrouter` console script is a convenience.
Phase 10 will test whether it still works after the skill installer
renames the relocatable environment (unverified, gap E9).
`--version` alone prints the version as plain text.

| Command | Arguments |
| --- | --- |
| `tier explain` | Shared selectors below. Optional `--probe`; optional `--pinned-runner R --pinned-model M --pinned-effort E` (all three together); optional `--receipt PATH` with at least one `--artifact-root DIR`. |
| `tier run` | Shared selectors. Require `--id ID --workdir DIR --prompt FILE --output FILE --log FILE --exit-file FILE --receipt FILE` and one or more `--artifact-root DIR`. Optional `--lifecycle blocking\|background`, `--timeout SECONDS`, `--schema FILE`, `--json-output`, `--probe-run`, paired `--after ROUTE --after-completion COMPLETION`. |
| `tier complete` | Require `--route-receipt FILE --receipt FILE --status STATUS` and one or more `--artifact-root DIR`. Attestation options are `--observed-model M --observed-effort E --agent-name N --agent-id I --brief-sha256 H` (digest is 64 lowercase hex digits). Optional/conditional `--output FILE --schema FILE` and required observations as in T2. |
| `check codex` | Positional LOG, required `--sandbox M --workdir DIR --tier E`; optional `--exit FILE --output FILE --model M --approval A --probe --cli-any`. Here `--tier` means reasoning effort. `--effort` aliases `--tier`, and `--exit-file` aliases `--exit`; last value wins (provisional, PD-T7.2-1). From 0.26.0, model defaults to `gpt-6.3-astra`. Approval defaults to `never`. |
| `cooldown list` | No arguments. Returns `entries` and `report` in the envelope output. |
| `cooldown set` | `DESTINATION --for SECONDS`. Returns the manual cooldown event. |
| `cooldown clear` | One destination or `--all`. Returns null output. |

**Shared selectors for run and explain.** Require `--tier T`. Optional
`--gate G`, `--role R`, repeatable `--author-family F`, `--data-class C`
(default `synthetic`), `--effort E` (low, medium, high, xhigh, max),
`--shape agent|text` (default agent), `--sandbox read-only|workspace-write`
(default read-only). Omit effort to use each entry's default. `--harness`
offers the Claude harness and `--harness-only` additionally excludes Claude
CLI. The latter requires the former and leaves Codex eligible. At most one
`--exclude-runner codex|claude|gemini` skips that runner before lookup.
`--local` offers calls and `--wake` requires it. The plan listed wake only
for run. Explain also accepts it and only records the request (provisional,
PD-item7c-1). Explain's `--probe` and pins are explain-only. Run's
`--probe-run` applies C11 to executed Codex attempts. The earlier staged
refusal of execution flags (PD-T7.2-2) ended as Phases 6 and 7 landed.

**Stdout.** Tier and cooldown commands return one JSON object with
`schema_version` 1, `command`, `outcome`, `exit_code`, `selected`,
`next`, `output`, `check_line`, `receipt`, `receipt_sha256`,
`receipt_path`, `error`. Unavailable values are null. The command is built
from the first two public command tokens. Errors carry `code` and a
scrubbed `message`. Receipt hashes cover T6 serialization. For a successful
decision, `next` carries `action = "launch-harness"`, `model`, `effort`,
`route_id`. Distinguish the status of the command from the receipt's
outcome, especially after a publication error. See `modelrouter/cli.py`
for dispatch and envelope handling (provisional, PD-T7.3-1 and PD-T7.3-2).
After a launch, a run reporting `error.code` of `post-launch-failure`
writes the receipt and exits with the status for the route's outcome.
A run with outcome `no_candidate` and error code `no-candidate` exits 2.
`check codex` prints T3's saved-log text protocol.
Non-UTF-8 arguments are usage errors for tier
commands (provisional, PD-T7.3-3 for explain and run).
The standalone saved-log check lacks that UTF-8 guard.

| Exit | Interpretation |
| ---: | --- |
| 0 | Run `completed`; explain `explained` even with no selection; completion `completed` and accepted; successful cooldown, version or saved-log check. |
| 1 | `internal`; post-walk `receipt-displaced`; post-execution `exit-file-unwritable`; saved-log gate failure. Exit-file failure preserves 130 on an interrupted route and receipt displacement takes precedence (provisional, PD-T2.2-2). |
| 2 | `config` (usage, constraint, configuration, binding or path refusal) or run `no_candidate`. Includes completion refusals and saved-log usage. |
| 3 | Run `exhausted`, `runner_failed`, `usage_limit`, `call_failed`; completion `failed`, `usage-limit`, `abandoned`; authentication failure at explain's probe barrier (`call_failed`). |
| 4 | Run `call_rejected`. |
| 5 | Run `check_failed` or `call_output_invalid`; completion reported completed but failed checks (`check_failed`). |
| 10 | Run `decided`. Caller handles the selected harness launch. |
| 124 | Run `timeout`. |
| 130 | Interrupt (`interrupted` on the normal route interrupt path). |
| 141 | Broken stdout pipe. |

## T8. Shadow selection and proposed cycle-skills mapping

`tier explain` is socket-free and spend-free by default. It reads policy,
approvals and cooldown, looks up executables on the filesystem and evaluates
offered local profiles statically. It starts no child, creates no state and
writes only an explicitly requested receipt. A successful explain has
`selected` equal to the first currently eligible entry or null.
`shadow.would_select` repeats the choice assuming remote CLI approval.
Other constraints, offers, availability and cooldown still apply. Neither
selection authorizes execution. With a full pin, `shadow.pinned` records it,
`shadow.agrees` compares runner, model and effort with the hypothetical
choice, and `shadow.differs` lists mismatching fields. With no pin,
`agrees` is null and `differs` is empty.

For example, shadow an existing Sol synthesis pin with this read-only request:

```sh
python -P -m modelrouter tier explain --tier synthesise-mid --role helper-read \
  --pinned-runner codex --pinned-model gpt-6.2-sol --pinned-effort medium
```

Read `receipt.shadow.agrees` for pin agreement and `selected` for current
eligibility. A missing CLI approval can change the latter alone.

`--probe` adds agent version checks. With `--local`, it also prepares CA
bindings and credentials for surviving call candidates before health/model
probes. Unhealthy endpoints and absent served models are ineligible for both
selections. A barrier failure stops selection, marks eligible entries
`not reached: barrier failed` and leaves `shadow` null (provisional,
PD-T6.2-3). Explain never sends inference or wake requests, including with
`--local --wake`.

**T8.3 proposal, owned by cycle-skills.** These are proposed caller requests.
Role labels carry no router policy. Each row uses shape agent, default effort
and read-only unless qualified below, and omits the local offer. Every gate
row supplies the family or families of the work under review.

| Role or use | Tier | Additional selectors or hand-off |
| --- | --- | --- |
| `helper-read`, extraction | `synthesise-mid` | Medium effort |
| `source-reader` | `extract-cheap` | Harness |
| `evidence-collector` | `extract-cheap` | Medium effort, harness |
| `helper-read`, synthesis | `synthesise-mid` | Defaults |
| `plan-helper` / `plan-worker` | `synthesise-mid` | High effort, harness. The worker is the Sonnet fallback of the helper's request. |
| `docs-helper` / `implementation-worker` | `synthesise-mid` | Workspace-write. Restricted form uses medium effort, no harness. For settled session-repository documentation with worker acceptance recorded, use default effort and `--harness --harness-only`. Add `--exclude-runner codex` when Sol was recorded unsuitable. The worker is a harness fallback only. |
| `primary`, implementation | `implement-agentic` | Workspace-write |
| `plan-drafter` | `design-frontier` | Harness |
| `primary`, plan review | `review-frontier` | Gate `plan-review` |
| `implementation-reviewer`, `implementation-reviewer-opus` | `review-frontier` | Gate `implementation-review`, harness |
| `pr-review` | `synthesise-mid` | High effort, gate `routine-review` |
| `implementation-reviewer-sonnet` | `synthesise-mid` | High effort, gate `routine-review`, harness |
| Supervisor sessions | Outside tier routing | The harness orchestrates. |

Cycle-skills owns suitability, worktree verification, fallback authorization
and the decision to drop a role's pin. In particular, an override can put
Sonnet first. A Sonnet decision alone cannot establish that Sol was
unavailable. Require a qualifying Sol availability/approval/cooldown skip,
a failed Sol start, or documented unsuitability with Codex excluded. Close
an unused decision as abandoned. A started write must return to the
supervisor for inspection before any newly commissioned attempt.
