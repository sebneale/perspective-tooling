# Explicit run contract

First written for 0.23.0 and updated in place since. Many later changes are
marked with the version that made them, in headings and in the text (for
example "From 0.26.1"); unmarked text can also be later than 0.23.0. Where two
marked passages differ, the one with the latest version governs, wherever it
stands.

## 0.25.0

Claude, Codex and agy each use the same fixed list for explicit CLI launches
and their probes, including the post-run version check where applicable (such
as Claude web runs). Caller configuration and credential variables such as
`CODEX_HOME`, `CLAUDE_CONFIG_DIR`, API keys and proxy settings no longer reach
explicit children, including the Codex MCP listing. The agy models and
usage helpers also use this list. Each child receives `PATH`, `LANG`, `LC_ALL`,
`TERM` and `TMPDIR` when set by the caller. The account database entry for the
current UID supplies `HOME` (home directory) and both `USER` and `LOGNAME`
(login name). The CLI receipt records only the sorted names in
`launch.env_names`, outside the configuration hash. An omitted variable can
break CLI authentication. Only the live proof can confirm it works.

Explicit Claude and Codex runs check the requested flags against the installed
CLI's help before launch. Unreadable help refuses with `contract-unreadable`.
A changed contract refuses with `contract-changed`. Both exit 2 and name each
reported item on stderr.

For the version label, Claude web cells use `CLAUDE_WEB_PROVED`, other Claude
cells use `CLAUDE_CLI_VALIDATED`, and Codex uses `CODEX_CLI_VALIDATED` or the
set's local proof file. A matching version records `tool_admission.status`
as `proved`. In 0.25.0, an unlisted version runs as `untested` with the warning
`tool-version-untested`, except on a Codex web cell, which still refuses with
`version-not-validated` (exit 2). Each warning gets one stderr line and appears
in the receipt, result, `run status` and `run wait`. Warnings preserve the run's
exit code. See the [0.26.0 admission rules](#from-0260-local-cli-version-admission).

Without `--level`, `modelrouter admit claude|codex` probes every help contract
row for that tool.
It prints the pinned and installed wording for each changed sensitive block,
marks blocks already admitted and prints a TOML row for each remaining block.
For Claude `--restricted`, `--permission-prompts` and
`--no-session-persistence`, and Codex `-c` and `--strict-config`, admission
rests on the wording alone. The command exits 0 if every row holds or is
already admitted and 2 otherwise. It names changes that need a release.
It makes no model call and writes no files.
From 0.26.0, Codex `-c` accepts two pinned wordings, and `admit codex` prints
an extra note when the installed help matches the deprecated wording.
For each changed block, the command prints one `Pinned:` line per accepted
wording, oldest first.

To admit reviewed wording, paste the printed row into
`.config/modelrouter/cli-admissions.toml` under the account database home.
The home, both configuration directories and the regular file must belong to
the account and disallow group and other writes. All path components are
opened without following links. Schema 1 has exactly the keys
`schema_version` and `admitted`. The example uses a digest placeholder.

```toml
schema_version = 1

[[admitted]]
tool = "claude"
flag = "--restricted"
help_sha256 = "<64 lowercase hex digits from admit>"
admitted_by = "operator"
admitted_on = 2026-12-10
```

In 0.25.0, the reader consults the file only for changed sensitive wording.
See the [0.26.0 admission rules](#from-0260-local-cli-version-admission).
A missing key, extra key, invalid type or failed file check invalidates all
rows and produces a diagnostic on stderr. A help row matches the tool, flag
and SHA-256 of the whitespace-collapsed installed block. A run using a row
records `tool_admission.status` as `admitted`, the flags in
`tool_admission.admitted`, the file digest in
`tool_admission.admissions_sha256`, and the warning
`contract-admitted-locally`. Codex web cells refuse changes requiring a row.
Missing flags, spelling, arity or choice changes, unreadable help and
self-report mismatches retain their refusal or failure outcomes.

Explicit Codex runs require exactly one banner line each for `workdir`,
`model`, `provider` (openai), `approval` (never), `sandbox` and
`reasoning effort`. Each value must match the request. The sandbox value is
`read-only` or the literal `workspace-write [workdir, /tmp, $TMPDIR]`.
Before launch, `codex mcp list --json` uses the launch environment, working
directory and ordered `-c` overrides. An enabled server or unreadable listing
refuses with `codex-mcp-configured` (exit 2). The receipt omits the listing.

From 0.26.1, Codex checks its tool host after the MCP listing passes.
Modelrouter runs `codex-code-mode-host --help` beside the resolved Codex
executable. A zero exit passes. An absent host beside a `#!` wrapper
defers the decision to C13. Other missing or unusable hosts refuse before
launch. The receipt keeps the observed version and admission and omits
probe output.

Explicit Codex and Claude runs pin the executable realpath at version lookup.
Every version, help and MCP probe, including the post-run V1 version probe
where applicable, executes that realpath with the absolute lookup path in
`argv[0]`, as the launch does. A change in device, inode, size or
nanosecond modification time before launch refuses with `path-changed` (exit 2).

Every explicit Claude cell, including cells without web, uses
`--output-format stream-json --verbose`. Only the web-proved Claude versions
have a stream-format proof. Versions 2.1.332 and 2.1.335 were proved in text
mode. The self-report check fails closed if a version's first record differs.

From 0.26.1, `--strict-mcp-config` accepts the old help wording and the
wording that mentions built-in MCP servers. Explicit Claude runs still
require an empty `mcp_servers` list in the init record. Matching help
allows an unlisted Claude version to run as `untested`.

The first record must be `system`/`init`. Its `tools` must match the enabled set,
`permissionMode` the requested permission mode (default `default`), `cwd`
the resolved working directory, `model` the requested model and
`claude_code_version` the probed version. The arrays `mcp_servers`,
`slash_commands`, `skills` and `additional_directories` must be present and
empty. Every entry in `plugins` must have path `builtin`. The receipt lists up to
64 plugin names in `plugins`, replacing names that fail the public identifier
check with `[redacted]`. G6 checks the model on a `system`/`init` first record and is
`not_evaluated` otherwise. The `hermeticity` row covers the remaining checks.

A missing or mismatching field stops the child group and ends the run with
`check_failed` (exit 5). The receipt sets `error.code` to
`self-report-mismatch` and names the field in `error.field`. A web archive keeps the
bytes received without a seal. The supervisor publishes no answer.
Without web, the reader processes the stream in memory, creates no event file
and leaves `paths.events` null. Its `tool_evidence` records `child_bytes` and
`child_sha256` for all bytes read, including on a mismatch stop. E1, E2 and V1
do not apply to these cells. Each stream record has a 1 MiB limit, including
the result record that carries the answer. An over-long result cannot supply
an answer. An unknown record type or over-long record
on an otherwise successful non-web run gives exit 0, tool verdict
`not_observed` and the warning `events-incomplete`. Web runs retain the
strict stream checks. A child-authored `modelrouter_end` is invalid in both modes.

Warning codes appear in `warnings` outside `config.fields` and appear on the result line only
when non-empty. The v1 config fingerprint retains the historical non-web
template identifier. The launch records the stream template actually used.

## From 0.26.0: local CLI version admission

### Admission file and decision

Schema 2 adds version admission for explicit Claude and Codex runs. It
requires at least one of the list keys `admitted` and `version` and allows
both. Help rows and schema 1 keep the shape and meaning above. An invalid
row or file invalidates all rows and produces one stderr diagnostic.
A missing file is silent unless a changed help block needs a help row.

A version row has exactly the fields in this example. The placeholders
show the shape only. Use the values printed by `admit`.

```toml
schema_version = 2

[[version]]
tool = "codex"
version = "<installed CLI version>"
binary_sha256 = "<binary digest from admit>"
help_sha256 = "<whole-help digest from admit>"
level = "live"
cells = ["web-search"]
evidence_sha256 = "<evidence digest from admit>"
router_version = "<router version from admit>"
admitted_by = "<account from admit>"
admitted_on = "<date from admit>"
```

The three digests are 64 lowercase hex digits. The CLI version is printable
and 1–32 bytes. `router_version` and `admitted_by` are nonblank strings. The
date is a TOML date or an ISO date string. A live row needs at least one
cell and allows no duplicates. An offline row has `cells = []`. Both tools
support `baseline` (web off) and
`web-search` (`--web search`). Claude also supports `web-fetch`
(`--web search+fetch`).

For version evidence, the run tries the built-in list for the cell first,
then, for Codex, an account-owned `codex_cli_validated` file beside the log
that names the version. When neither applies and the help is readable, the
run reads local version rows. A row must match the tool, version, binary
SHA-256 and whole-help SHA-256 (section 5). The run hashes the binary only
when a version row names the same tool and version. If it cannot read the
binary for hashing, no version row matches. If the binary's identity
changes, the run refuses with `path-changed`. A live row covers only the
cells it names and takes precedence over an offline row. An offline row
covers only runs with web off. Help rows supply wording admission where
allowed, including when the run has no version evidence.

Any remaining help problem refuses with `contract-changed` or
`contract-unreadable`, regardless of version evidence. Unlisted Codex web
runs require a matching live `web-search` row or the proof file. Otherwise
they refuse with `version-not-validated` after the help check passes.
Codex web applies no help rows. With matching help and no applicable
admission evidence, Claude and non-web Codex runs remain `untested`.

Tier commands use their own version check. `tier explain --probe` checks
the built-in list. `tier run` also accepts the Codex proof file beside its
log. Neither uses local version rows.

### Collecting admission evidence

```text
modelrouter admit <tool> --level offline [--evidence-dir <dir>]
modelrouter admit <tool> --level live --cells <list> --model <id> --effort <e> [--fetch-url <url>] [--evidence-dir <dir>]
```

Both levels check CLI lookup, the child environment, the version, the
binary digest and the full help contract. For Codex they also check the
MCP listing and, from 0.26.1, the tool host. The offline level makes no model call. It writes a mode-0600
`admission-evidence/1` JSON file and prints its path. It prints an offline
`[[version]]` row on success and exits 0. Failure exits 2.

The live level runs the offline checks, then makes one synthetic read-only
run per cell in a throwaway workdir through the normal explicit-run path.
It costs model calls. `run-approvals.toml` and all other run checks still
apply. For unlisted Codex web, the command supplies a proof file beside
its own cell log. Pass a comma-separated list of distinct cells.

Supply `--fetch-url` exactly when the list includes `web-fetch`. The URL
must use HTTPS, include a host, omit user info, fit in 256 bytes and pass
the secret filter. The command rejects whitespace, control characters,
invalid ports and backslashes in the authority. The secret filter splits
on `/`, `.` and `:`. Any resulting component made up of 32 or more ASCII
letters, digits, hyphens or underscores triggers it. So does a component
that starts with `sk-`, `AIza`, `ghp_` or `xox`, or contains `Bearer `.

The command records each cell in the evidence before starting it and
stops at the first failure. It prints the evidence path and prints a
live row only if every cell passes and the binary is unchanged. The
command exits 0 on success, 2 on failure and 130 on interrupt.

The defaults are `.config/modelrouter/admissions` for offline evidence
and `.local/share/modelrouter/admissions` for live evidence, both under
the account home. The command creates directories with mode 0700.
Explicit runs refuse artifact roots in the approvals directory, so live
evidence uses the share directory. A custom `--evidence-dir` must exist,
belong to the account and disallow group and other writes. A live evidence
directory must also be outside a Git tree.

No command writes `cli-admissions.toml`. Review the evidence and paste the
printed row into the file yourself. Use `schema_version = 2` for a version
row.

### Admission report

`modelrouter admissions --json [--proof-dir <dir>]` prints a read-only
JSON report for Codex and Claude. It makes no model call and writes no
files. A `run` prediction means only that CLI admission would allow the
reported invocation shape. The command does not check the Codex MCP
listing, approvals or the actual request.

The top-level keys are `schema` (`cli-admissions-report/1`),
`router_version` and `tools` (keyed by `codex` and `claude`). With
`--proof-dir`, it also reports the resolved directory as `proof_dir`.
Each tool object contains the following keys.

| Key | Contents |
| --- | --- |
| `lookup_path`, `version`, `binary_sha256_prefix` | The CLI lookup path, version and first 12 hex digits of the binary digest. Unavailable values are null. Paths may be redacted. |
| `sources` | `release` (non-web list membership), `legacy_file` (Codex proof match, null when no proof directory applies), `version_row` (matching rows as `{level, cells}`) and `help_rows` (admitted flags). |
| `contract_full` | `status` (`ok`, `changed` or `unreadable`) and `problems` from checking the full help table. |
| `entry_points` | `run` keyed by invocation shape, `tier_probe` as a single prediction, and `tier_run` keyed by directory. |

The run shapes use low effort with `gpt-6.2-sol` for Codex and
`claude-sonnet-5-6` for Claude.

| Tool | Shape | Sandbox | Workdir | Web | Service tier |
| --- | --- | --- | --- | --- | --- |
| Codex | `caller-ro` | read-only | caller | none | priority |
| Codex | `caller-ww` | workspace-write | caller | none | priority |
| Codex | `throwaway-ro` | read-only | throwaway | none | none |
| Codex | `web-search` | read-only | throwaway | search | none |
| Claude | `ro` | read-only | throwaway | none | none |
| Claude | `ww` | workspace-write | caller | none | none |
| Claude | `web-search` | read-only | throwaway | search | none |
| Claude | `web-fetch` | read-only | throwaway | search+fetch | none |

Each shape gives `argv_sha256` for its synthetic argv and one or more
directory predictions with `decision` (`run` or `refuse`), `status`,
`level`, `source` and `refusal`. `source` can be `release`,
`legacy-file`, `version-row`, `help-row` or null. Tier predictions give
`decision` (`available` or `skipped`) and `reason`. A run or tier run's
`fresh_dir` prediction assumes a new log directory without a proof file.
For Codex with `--proof-dir`, `proof_dir` also predicts the result for a
log directly in that directory, using any matching proof file there.

## 1. Commands and ownership

Invoke each command as `<python> -P -m modelrouter ...`. The harness chooses
the model, trusted configurations and research policy. An explicit run tries
one destination. It performs no tier selection or fallback.

| Command | Inputs and result |
| --- | --- |
| `run` | Supply the options in section 2. The supervisor prints one final JSON result line. |
| `run status` | Supply `--receipt PATH` and one or more `--artifact-root DIR`. Read the current state once. |
| `run wait` | Supply the status options and `--for SECONDS`, a number greater than zero and at most 3600. Poll while running, at one-second intervals. At the deadline return the last observation. |
| `agy models`, `agy usage` | Supply `--record PATH` and one or more `--artifact-root DIR`. Each invokes one bound helper and publishes a record (section 7). |

## 2. Run options

Pass UTF-8 arguments as `--name value` or `--name=value`. Values must be
nonempty, contain no NUL and cannot begin with `--`. Unknown options,
positional arguments and repeated single options give `usage`.

| Cardinality | Options |
| --- | --- |
| Exactly once | `--tool`, `--model`, `--id`, `--prompt`, `--output`, `--receipt`, `--exit-file`, `--log` |
| One or more | `--artifact-root`, `--data-class` |
| Optional, once | `--effort`, `--workdir`, `--sandbox`, `--web`, `--service-tier`, `--lifecycle`, `--timeout`, `--wake` |
| HTTP only, once each | `--request`, `--schema`, `--max-tokens`, `--temperature`, `--embed-kind`, `--top` |
| HTTP only, repeatable | `--input` |
| Optional, repeatable | `--block-tool`, `--allowance-min` |

- `--tool` accepts `codex`, `claude`, `agy` or `http`. A model is at most
  64 bytes and must pass the secret-shaped identifier check. A Codex or agy
  model matches `[a-z0-9][a-z0-9_.-]{0,63}`. HTTP takes two such segments
  separated by a slash (profile name). Claude requires
  `claude-[a-z0-9][a-z0-9_.-]{0,56}`. The aliases `opus`, `sonnet`,
  `haiku`, `opusplan`, `fable` and `default` give `model-alias`.
- Codex and Claude require `--effort` equal to `low`, `medium`, `high`,
  `xhigh` or `max`. agy effort is optional and binding-dependent.
  HTTP takes any effective effort from its profile.
  Repeat `--data-class` for every known class. Secret-shaped names are invalid.
  Every class must pass the web policy. The receipt sorts and deduplicates
  the names. Multiple classes set `data_class` to null and add `data_classes`.
  Single-class agent receipts retain only `data_class`.
- `--id` takes a public, non-secret identifier of at most 128 ASCII
  characters. Each slash-separated segment starts with an alphanumeric
  and continues with alphanumerics or `._:-`. A drive-letter prefix is
  invalid. `--data-class` matches `[a-z][a-z0-9_.-]{0,63}`.
  `--service-tier` matches `[a-z][a-z0-9-]*` and must pass the secret check.
- `--sandbox` defaults to `read-only`. `workspace-write` requires an
  explicit `--workdir`. With a caller directory, the caller retains it.
  Otherwise the supervisor creates a throwaway directory, attempts to
  remove it on exit and records any residue.
- `--web` takes `none` (default), `search` or `search+fetch`.
  `--block-tool` names one tool per occurrence. Section 4 gives the admitted
  combinations. Service tier and blocks default to absent.
- `--lifecycle blocking` (default) has a 540-second default timeout.
  `background` removes the default timeout. Both supervise until the attempt
  ends. To monitor concurrently, the caller starts the supervisor in the
  background and keeps it alive. `--timeout` overrides the default with
  finite positive seconds. Background HTTP requires an explicit timeout.
- Wake defaults to absent. Bare `--wake` means `on` only for HTTP or agy
  during parsing. A supplied value goes through switch validation. Only
  HTTP can admit wake, and only with value `on` and an applicable service.
- `--allowance-min WINDOW=AMOUNT` takes at most four distinct windows
  matching `[a-z][a-z0-9_-]{0,31}`. Use one to six decimal digits with
  an optional fraction of one to four digits. The default is no thresholds.
  No destination admits this option in 0.23.0 (section 4).

## 3. Admission and refusals

A run refusal has outcome `refused`, a `refusal` code and exit 2. No
requested model process or inference HTTP request has started. Version
validation can itself invoke a CLI version probe. Checks stop at the first
failure. Early refusals can precede creation of either record or receipt.

| Stage | Checks in order |
| --- | --- |
| V1 | Parse options, identifiers, aliases, enums, workdir requirement, timeout and thresholds. `usage` covers invalid arguments, `model-alias` a Claude alias, `workdir-required` a missing workspace-write directory. |
| V2 | Select transport, load any required binding and evaluate switches. `switch-unsupported` rejects an unsupported combination. `unknown-tool` rejects an unknown block name. `switch-conflict` rejects blocking a tool required by the selected web mode. HTTP then checks explicit effort and background timeout. Once the switch plan is admitted, a web-enabled run requires only public or synthetic data classes (`web-data-class`). See sections 7 and 8 for transport-specific refusals. |
| V3 | Reject artifact roots or workdirs containing or contained by the inference state root before creation. Select or create the workdir, resolve state, preflight paths and CLI arguments, pin and read the prompt, then exclusively publish the run record. HTTP requires UTF-8 prompt bytes. Before publication, read and decode each `--input` and `--schema`, parse and validate the schema, and parse and validate embed and rank payloads. |
| V4 | Read run approvals. For HTTP also read ordinary classes and defer the decision to V5. For agents require the exact destination and all declared classes. `not-approved` covers an absent or unusable file, an unlisted destination or an unlisted class. |
| V5 | Locate and validate the CLI or resolve and admit the HTTP profile under section 8. `not-installed` means lookup failed. `version-unknown` means a missing, nonprintable, secret-shaped or oversized version (32 bytes, including the escaped bound). After reading the version, run `<tool> --help` on the resolved executable and, for Codex, also `codex exec --help`. Unreadable help refuses with `contract-unreadable`. Other help problems refuse with `contract-changed`. Only after help passes can an explicit Codex web cell refuse with `version-not-validated` when no applicable version evidence exists (see local CLI version admission for 0.26.0). Codex then runs `codex mcp list --json` in the launch environment and checks the tool host. A failed host probe refuses with `codex-tool-host-unavailable`. Each help, MCP or tool host probe is bounded at 5 s and 256 KiB. The probes precede the run deadline and do not count toward `--timeout`. Including the version probe, these probes can take up to 10 s for Claude or 25 s for Codex. Build the configuration hash after validation. Recheck the pinned executable’s device, inode, size and nanosecond modification time immediately before launch. |
| V6 | Only a prepared allowance guard runs here. Read the initial display. `allowance-unreadable` means no usable reading. `allowance-below-threshold` means a reading is below its minimum plus one display step. The packaged binding never reaches V6. |

Use absolute, distinct paths. An artifact root must be a canonical,
existing user-owned directory outside Git and protected locations, without
world write permission. Keep it separate from workdir, state and approvals.
Supply an existing nonempty regular prompt. Keep output, receipt, log and
exit file under artifact roots. Output may already exist only as an empty,
user-owned, singly linked regular file. Reserve the log and output names
with suffix `.a1`, the receipt with suffixes `.run`, `.usage0`, `.usage1`,
and the log with suffix `.events`. The Codex proof filename also participates
in alias checks.

| Path or shared preflight code | Meaning |
| --- | --- |
| `codex-tool-host-unavailable` | The Codex tool host is missing or its `--help` probe could not complete successfully. Exit 2 at V5. |
| `path-too-long`, `path-alias`, `path-changed` | A checked path exceeds 256 JSON-escaped bytes, paths or identities collide, or a launch path differs from its preflight identity or name. |
| `relative-directory`, `relative-input`, `relative-target` | A required directory, prompt or artifact target respectively lacks an absolute path. |
| `invalid-artifact-root`, `outside-artifact-root`, `overlapping-artifact-root` | Root fails trust or directory checks, a target fails containment, or a root overlaps workdir, state or approvals. The shared runner has `missing-artifact-root` for an empty root set. The CLI catches that at V1 as `usage`. |
| `invalid-workdir` | Workdir fails directory or separation checks. |
| `invalid-prompt` | A `--prompt`, `--input` or `--schema` file is empty, cannot be opened, or fails file, identity or UTF-8 checks. |
| `invalid-runner-path` | A `--prompt`, `--input` or `--schema` file is missing, or path setup or reopening fails. |
| `git-directory`, `state-approvals-overlap` | A checked artifact directory lies in Git, or state overlaps the approvals directory. |
| `S1`, `S2`, `S3`, `S4` | Invalid or unsafe state path prefix, approvals-directory resolution or overlap, Git in the state path, or unsafe or inaccessible state directory, respectively. |
| `target-exists`, `archive-exists`, `invalid-initial-output` | An exclusive target exists, a reserved attempt archive exists, or existing output fails the initial file checks. |
| `invalid-receipt-parent`, `invalid-receipt-path` | Receipt parent fails safe reopening or validation, or receipt/root path resolution fails. |
| `receipt-exists`, `receipt-unwritable` | Exclusive receipt preflight or publication finds an existing destination or cannot write it. Final publication failure has exit 1. |
| `invalid-input` | An observer cannot safely read or interpret its input or rebuild a bounded result. |
| `invalid-id`, `invalid-sandbox`, `invalid-lifecycle`, `invalid-codex-option` | Shared CLI runner guards for identifiers, sandbox, lifecycle/timeout and Codex model/effort. The public parser already checks these inputs. |

Explicit approvals live under the operating-system account home at
`~/.config/modelrouter/run-approvals.toml`. Tier routing consults its own
`remote-approvals.toml`. The file is at most 1 MiB. Its top-level keys must
be exactly `schema_version` (integer 1 or 2) and `approved` (a list). Each
`[[approved]]` row requires `destination`, `data_classes`, `approved_by`
and `approved_on`. The destination must match `(codex|claude|agy)/<seg>` or
`http/<seg>/<seg>`, where each `<seg>` matches `[a-z0-9][a-z0-9_.-]{0,63}`.
Secret-shaped and duplicate destinations are invalid. `data_classes` is a
nonempty list of strings matching `[a-z][a-z0-9_.-]{0,63}`. Match the
requested destination exactly and require membership in that row's classes.
The requested destination is `<tool>/<model>`, using the values exactly as
passed to `--tool` and `--model`. Claude keeps its full `claude-` model ID
(for example, `claude/claude-haiku-5-5`). Each HTTP model is a two-segment
profile name such as `localai/qwen`, so HTTP destinations have the form
`http/<seg>/<seg>`.
The containing directory and regular file must be user-owned and forbid
group/other writes. Path traversal disallows symlinks. Any file violation
makes the entire approvals file unusable. Schema 2 HTTP rows may add
`origins`, a nonempty array of nonempty strings. Agent rows cannot add it.
HTTP rows without origins grant no coverage. Invalid patterns match nothing.
Each valid origin covers all classes listed in the row.

## 4. CLI switches, versions and live proof

| Tool | Workdir | Sandbox | Web | Other switches and evidence |
| --- | --- | --- | --- | --- |
| Codex | Caller | Either | `none` | With or without service tier. Matches the tier baseline. |
| Codex | Throwaway | Read-only | `none` | No service tier. P1 proved this shape. |
| Codex | Throwaway | Read-only | `search` | No service tier. P2 proved web search manually with structured events. |
| Claude | Caller or throwaway | Either, subject to V1 | `none` | No service tier. Supports tool blocks. P3 proved the read-only throwaway baseline on Claude Code 2.1.336. |
| Claude | Throwaway | Read-only | `search` | No service tier. P4 proved WebSearch. Tool blocks may narrow the list while retaining WebSearch. See [0.24.0 events](#0240-claude-web-events). |
| Claude | Throwaway | Read-only | `search+fetch` | No service tier. P4 and P5 proved WebSearch and WebFetch respectively. Tool blocks must retain both. See [0.24.0 events](#0240-claude-web-events). |

**From 0.25.0.** For `--web none`, Codex passes `-c tools.web_search=false`
followed by `-c web_search="disabled"`. Offline checks showed that
`--strict-config` accepts `web_search="disabled"` on Codex 0.171.0, 0.172.0
and 0.174.0. Only 0.174.0 was shown to perform no web searches. The listed
versions from 0.156.1 to 0.170.0 were not tested. A version that rejects the key
fails at configuration load, so the run ends before any search. For `--web search`,
the only web setting remains `-c tools.web_search=true`. The Codex template IDs
change to `codex-run/2` (explicit) and `codex-exec/2` (tier). This changes
`config.fields.argv_template` and therefore `config_sha256` from 0.24.1 for
every explicit Codex run, including `--web search` runs whose argv is unchanged.

**From 0.26.0.** Codex 0.178.0 also accepts `web_search="disabled"` under
`--strict-config` and performs no searches with `--web none` in the live proof.
On 0.178.0, root help lists `--search`, but `codex exec` has no web search
flag. Neither help lists a flag for reasoning effort, service tier or MCP
servers. Modelrouter still passes these settings with `-c` and
keeps `-a never` alongside `-c approval_policy="never"` (D-NXR-10 (a)).
The argv, receipt fields and template IDs `codex-run/2` and `codex-exec/2`
stay the same.

`Row.pins` stores the accepted wordings oldest first. The whole parsed help
block must match one pin. The Codex `-c` row keeps the wording used through
0.174.0 and adds the 0.178.0 wording that marks `-c` deprecated. The help
check classifies a mismatch against the newest pin as `spelling`, `arity`,
`choice` or `changed`. A further wording-only edit gives `changed` again.
If Codex removes `-c`, the explicit help check reports `missing` and refuses
the launch before the child starts.

Codex refuses `search` with a caller workdir, workspace-write or a service
tier. It refuses any throwaway service tier, `search+fetch` and every tool
block. Claude refuses `search` and `search+fetch` with a caller workdir
or workspace-write. These combinations give
`switch-unsupported` after earlier validation. On Claude, unknown blocks
and conflicts with required web tools take precedence over the final web
gate. The read-only base tool list is `Read`, `Glob`, `Grep`. Web modes
append their required tools and list them in `--allowedTools`. Workspace-write
adds `Edit`, `Write`. Blocks subtract named tools. The parser also recognizes
`Bash`, `WebSearch` and `WebFetch` as block names. Blocks are deduplicated
and sorted for evidence. Workspace-write always needs a caller workdir.

Codex and Claude refuse any supplied wake value or `--allowance-min` with
`switch-unsupported`. HTTP also refuses thresholds with `switch-unsupported`.
With the packaged agy binding, `agy-events-unbound` precedes the threshold
check.

In releases through 0.24.1, explicit runs and tier routing share the following version gates. `CODEX_CLI_VALIDATED`
contains `0.156.1`, `0.159.0`, `0.159.2`, `0.161.0`, `0.166.0`,
`0.167.0`, `0.170.0`, `0.171.0`, `0.172.0`, `0.174.0`.
An unlisted Codex version requires a matching version line in the owned
regular `codex_cli_validated` file beside the log. In 0.23.0,
`CLAUDE_CLI_VALIDATED` contains `2.1.332`, `2.1.335`, and `2.1.336`.
From 0.24.0, it adds `2.1.339`. From 0.24.1, it adds
`2.1.340`. An unlisted Claude version
is refused. The shared list also supplies the Claude version evidence check.
In 0.23.0, Claude `search` and `search+fetch` require Claude Code 2.1.336
(proved by P4 and P5). From 0.24.0, both modes also admit
2.1.339, proved by G-PROVE-339. From 0.24.1, both modes
also admit 2.1.340, proved by G-PROVE-340. V5 refuses other versions with
`version-not-validated`.
From 0.24.0, the web cells use `stream-json` as described in
[0.24.0 Claude web events](#0240-claude-web-events).

From 0.26.0, `CODEX_CLI_VALIDATED` adds `0.178.0`, and `CLAUDE_CLI_VALIDATED`
and `CLAUDE_WEB_PROVED` add `2.1.351`. These versions record `proved` and
Claude admits `search` and `search+fetch` on 2.1.351.
From 0.26.1, Claude Code 2.1.354 is validated for tier runs and for explicit
web runs after live proof.
From 0.27.0, Claude Code 2.1.355 is validated for tier runs and for explicit
web runs after live proof. Its help text is identical to 2.1.354's.
From 0.28.1, Claude Code 2.1.358 is validated for tier runs and for explicit
web runs after live proof. Its help text is identical to 2.1.355's.

G-PROVE P1 through P5 passed with synthetic prompts. P4 and P5 were manual
Claude Code 2.1.336 CLI runs with `claude-haiku-5-5` at low effort, each
in a fresh read-only throwaway workdir. The `stream-json` results showed
three successful WebSearch results for P4 and one WebFetch of the designated
URL for P5, with HTTP 200 and the fresh nonce in the result content. Both
used `--allowedTools`; whether it is necessary remains open.
P6/P7 (agy runs) were ineligible. For 0.23.0, there was no other live proving
call. The packaged binding comes from Phase 4 G-LIVE-AGY
live captures of agy 1.5.24 version, help, models and usage, with no agy
model run. Admitted baseline variants and tool narrowings
do not add live proof cells.
From 0.24.0, G-PROVE-339 passed on commit `925d1fff`
through `python -m modelrouter run` on Claude Code 2.1.339 with
`claude-haiku-5-5` at low effort, using synthetic prompts in read-only
throwaway workdirs, with the `web=none` baseline completing, `search`
completing with a clean, sealed, verified events archive and one successful
WebSearch, and `search+fetch` completing with a clean, sealed, verified events
archive and one successful WebFetch of the designated URL.
From 0.24.1, G-PROVE-340 passed the same three cells on commit
`7d870ce3` on Claude Code 2.1.340, with `https://example.com/` as the
designated fetch URL.

**From 0.26.0.** The live proof under MAINTAINER-GATE-PROVE-CLI on 2026-12-18 used
commit `23ebf112` and synthetic prompts through `python -P -m modelrouter run`.
Every accepted cell exited 0 and passed its checks. The Codex cells in caller
workdirs on `gpt-6-luna` and `gpt-6.2-sol` and both throwaway cells are reruns
because the first run lacked `codex-code-mode-host` beside the proof copy of
`codex` and lacked the run-approvals entry for `gpt-6.2-sol` with the
`synthetic` class.

- Codex 0.178.0 ran read-only in caller workdirs with service tier `priority`
  on `gpt-6-luna` at low effort, and `gpt-6.2-sol` and `gpt-6.3-astra` at
  medium effort. It also ran read-only in throwaway workdirs on `gpt-6-luna`
  at low effort with `--web none` and `--web search`.
  The single `gpt-6.3-astra` run used medium effort on 0.178.0. The live
  proof did not cover higher efforts, workspace-write or `gpt-6.3-astra`
  on older listed versions.
- G-PROVE-351 ran Claude Code 2.1.351 with `claude-haiku-5-5` at low effort.
  It covered `--web none`, `search` with one WebSearch, and `search+fetch`
  with one WebFetch of `https://example.com/`. Both web runs produced sealed,
  verified events archives.

C5, C9, C10 and, from 0.26.1, C13 are the Codex log checks defined in the
check table of the
[tier routing contract](2026-11-28_tier_routing_contract.md).

| Codex 0.178.0 setting | Evidence |
| --- | --- |
| `approval_policy="never"` | C5 found `approval: never` in the banner. |
| `model_reasoning_effort` | C5 found the requested `low` or `medium` in the banner. |
| `service_tier` | C10 found no service tier omission warning. C10 checks only for that warning. The proof could not establish that the tier took effect. the maintainer accepted this residual when 0.178.0 was listed. |
| `tools.web_search=false` with `web_search="disabled"` | `--strict-config` accepted the key. With tools available, C9 saw no `web search:` line. |
| `tools.web_search=true` | C9 with web allowed saw two `web search:` lines. |
| `mcp_servers={}` | C9 saw no `mcp:` line. An offline probe with one enabled synthetic server showed the override left the listing unchanged on 0.174.0 and 0.178.0. Explicit runs also refuse before launch if `codex mcp list --json` shows an enabled server (`codex-mcp-configured`). |

From 0.26.1, C13 checks complete lines after the Codex banner and before
the first line equal to `exec`. It counts the Code Mode startup warning
and timestamped tool-router errors for a failed spawn or gRPC session
opening. A nonzero count fails with `code-mode host failures: <n>`.
Quoted text after `exec` is outside the scan. A matching prompt line can
fail the check. An exact `exec` line in the prompt or a failure after the
first tool execution can hide an error. Model text before the first
`exec` line is scanned too, and so is the whole answer when no tool
runs. A matching model line can fail the check, and a model line equal
to `exec` can end the scan early.

`check codex` without `--model` now expects `gpt-6.3-astra`. For logs from
`gpt-6.2-astra` runs, pass `--model gpt-6.2-astra`.

### Web content and prompt injection

Web-enabled runs fetch untrusted content that may carry injected instructions.
Modelrouter requires `--data-class public` or `--data-class synthetic` for
these runs, refusing other declared classes with `web-data-class` before
reading the prompt. Callers must classify prompts accurately to keep private
data out of web-enabled prompts.

Claude runs with `--restricted`, which excludes command-running tools and
confines file tools to the working directory. Containment also requires an
empty throwaway workdir and a read-only sandbox, so Claude refuses caller
workdirs and workspace-write when web is enabled.

Codex web search uses a read-only sandbox that can still read files outside
its working folder. An injected result could induce Codex to disclose file
content in a search query. This risk remains in 0.23.0. Stronger containment
using an isolated user or home is planned.

Injected instructions can still steer the answer. Callers must treat all
web-run output as untrusted data. Cycle-skills owns quote verification and
research policy.

## 5. Result, receipt and integrity

The stdout protocol is one JSON line with a 2,048-byte budget including
the newline. The result projects bounded fields. Unavailable values are
null. Progress goes to stderr.

| Result keys | Contents |
| --- | --- |
| `schema`, `schema_version`, `kind`, `run_id` | Both schema values are 1. Kind is `run-result`. The fresh ID is 32 lowercase hex digits. |
| `outcome`, `exit_code`, `child_exit`, `refusal` | Run outcome, command exit code, child status when available, refusal code when applicable. |
| `tool`, `tool_version`, `model`, `effort`, `config_sha256` | Selected tool and model, validated configuration evidence as available. |
| `output`, `receipt` | Output has `path`, `sha256`, `bytes`. Receipt has `path`, `sha256`. |
| `checks`, `allowance` | Compact `verdict`, `failed` check IDs and `bwrap`. Guarded readings project `before` and `after` window maps. |

| Exit | Run outcome or condition |
| ---: | --- |
| 0 | `completed` |
| 1 | `internal`, final receipt publication failure or failure to write the exit file (interrupt retains 130 for the exit-file failure). Publication errors can preserve the preceding outcome. |
| 2 | `refused` |
| 3 | `launch_failed`, `runner_failed`, `usage_limit`, `busy`, `call_unavailable`, `call_failed` |
| 4 | `call_rejected` |
| 5 | `check_failed`, `tool_violation`, `call_output_invalid` |
| 124 | `timeout` |
| 130 | `interrupted` or command interrupted before reporting |
| 141 | Broken stdout pipe |

V3 publishes `<receipt>.run` with `schema_version` 1, `kind` equal to
`run-record`, `run_id`, caller `id`, `started_at`, `receipt`, `exit_file`
and `supervisor` (`pid`, `start_ticks`, `boot_id`). Once that succeeds,
the supervisor attempts final publication at the requested `--receipt`
path, including on a later refusal. Both files use exclusive publication.

| Final receipt keys | Contents |
| --- | --- |
| `schema_version`, `kind`, `modelrouter_version`, `run_id`, `id`, `started_at`, `finished_at`, `elapsed_ms` | Schema 1, kind `run`, package version, identity and timing. |
| `tool`, `model`, `effort`, `destination`, `tool_version`, `tool_version_after`, `data_class`, `config` | Request identity, version evidence and hashed configuration. |
| `sandbox`, `switches`, `lifecycle`, `timeout_s`, `workdir` | Switches have `web`, `blocked_tools`, `service_tier`, `wake`, `allowance_min`. Workdir has `policy`, `path`, `residue`. |
| `artifact_roots`, `prompt`, `paths` | Prompt digest and byte count. Paths cover `output`, `log`, `exit_file`, `events`, `run_record`. HTTP leaves child log and exit paths null. |
| `approvals`, `approval` | Store metadata (`present`, `sha256`, `usable`, `reason`, `source`) and match decision (`checked`, `result`, `detail`). |
| `data_classes`, `ordinary`, `limits`, `approval.basis`, `launch.transmissions` | HTTP admission and send evidence. See [section 8](#8-explicit-http-admission). |
| `launch` | `transport`, redacted `argv`, `argv_sha256`, `argv_template`, `pid`, `exit_code`, `signal`, `started_at`, `elapsed_ms`, `call`. CLI launches also include sorted `env_names`. From 0.30.0, Claude launches also include `tokens`, described below. HTTP uses call evidence in place of child metadata. |
| `outcome`, `refusal`, `error`, `checks`, `check_line`, `bwrap`, `tool_evidence`, `allowance`, `output` | Refusal records `code` and `stage`. Checks record `id`, `status`, `detail`. Claude reports `self-report-mismatch` with `error.field`. Without web, `tool_evidence.child_bytes` and `tool_evidence.child_sha256` cover the child bytes read, and E1, E2 and V1 do not apply. For Claude web cells, see [0.24.0 events](#0240-claude-web-events). Output carries the artifact reference. |
| `plugins`, `warnings` | Claude records builtin plugin names from the first record. Explicit CLI runs record warning codes outside `config.fields`. |
| `events` | Nullable archive verification metadata. See [Claude web events](#0240-claude-web-events) and [Codex web events](#from-0260-codex-web-events). |

**From 0.30.0.** `launch.tokens` of a Claude launch holds the counts from the
`usage` object of Claude's result record: `input`, `cache_creation`,
`cache_read` and `output`. A count that Claude did not report, or that is not a
non-negative integer, is null. `tokens` itself is null when the stream has no
such object. A missing count never changes the outcome. According to the
documentation of Claude Code, the counts leave out subagents and other models
that it calls itself. That has not been checked on a real run.

**From 0.25.0.** After the V5 version probe and before any version decision, explicit Claude
and Codex runs invoke `<tool> --help` on the resolved executable. Codex also runs `codex exec --help`.
Codex then runs `codex mcp list --json` in the launch environment. Each help
or MCP probe is bounded at 5 s and 256 KiB. The run deadline starts after
validation, so the probes do not count toward `--timeout`. A stalled CLI can
delay launch by up to 10 s for Claude (version and help) or 20 s for Codex
(version, two helps and MCP). From 0.26.1, Codex also probes its tool host,
which raises the Codex bound to 25 s. Validation compares the launched
options with the help declarations. Sensitive
options also have their help wording checked. Help problems refuse the launch.
In explicit Claude runs, G5 passes for a version the help check lets through.
In explicit Codex runs, C8 passes when the banner reports the probed version or the set's local proof names the banner version.

The final receipt includes `tool_admission` outside `config.fields` when the
check runs. On a V5 refusal after the help check, the receipt and result line
both carry `tool_version` and can carry the warning `tool-version-untested`.
Earlier refusals and other transports omit `tool_admission`. After the
help contract passes, a run using a row reports `status: admitted`,
warns `contract-admitted-locally` and omits `tool-version-untested`.
Otherwise the status is `proved` with built-in or proof-file version
evidence and `untested` without it.
The receipt records this evidence even when the help check refuses the launch.
`help_sha256` hashes the exact bytes of `--help`, followed for Codex by
`exec --help` with no separator. It is null if any source is unreadable.
`problems` contains up to eight pairs of item and kind (`missing`, `arity`,
`choice`, `spelling`, `changed` or `unreadable`). An empty list means all checks passed.

**From 0.26.0.** `tool_admission.level` is `release`, `legacy-file`, `live`,
`offline`, `help` or null. If help passes, a version row sets `live` or
`offline`. If only a help row is used, the level is `help`, even when the
version also appears on a built-in list or in a proof file. Otherwise the
level comes from the version source or is null. A help refusal can still
report the version source's level.

For `status: admitted`, `admitted` lists the admitted flags (possibly empty)
and `admissions_sha256` hashes the admission file. The receipt adds
`version_row_sha256` only when it uses a version row. This digest covers
the parsed row as UTF-8 JSON with sorted keys, compact separators, no ASCII
escaping and a final newline. The row date is normalized to ISO form.

`refusal.stage` can be V1 through V6 or `launch` (for example, `path-changed`
at launch). Receipt `error.code` values are `post-launch-failure`,
`exit-file-unwritable` and `self-report-mismatch`.

For R-DS1-15, hash only `config.fields`, including null fields. Its keys are
`v` (1), `tool`, `transport`, `tool_version`, `model`, `effort`, `sandbox`,
`web`, `workdir_policy`, `service_tier`, `blocked_tools`, `argv_template`,
`binding_sha256` and `endpoint`. Given decoded receipt and result objects,
recompute the digest as follows.

```python
import hashlib
import json

fields = receipt["config"]["fields"]
canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=False, allow_nan=False) + "\n"
digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
assert digest == receipt["config"]["sha256"] == result["config_sha256"]
```

The result line, status line and receipt emit `[redacted]` for any
secret-shaped path. Use the paths supplied to `--receipt` and `--output`
for verification. Hash the exact receipt file bytes and compare to
`receipt.sha256` on the result line. Match its kind and run ID. Read output
under the artifact root and verify both byte count and SHA-256 before
consuming it. The router
checks nonempty output against the captured digest and length. Codex also
checks the saved log, including the banner against the preflight version.
Status reconstructs output metadata from the receipt without rereading
output. Treat a missing receipt as an unknown final result.

### 0.24.0: Claude web events

Explicit Claude `search` and `search+fetch` runs use `claude-run-events/1`
in `config.fields.argv_template` and `launch.argv_template`. After the tool
switches, the argv tail is `--permission-prompts none --output-format
stream-json --verbose --no-session-persistence`. Child stderr goes to the
log. Modelrouter archives child stdout bytes verbatim at `<log>.events`,
the receipt's `paths.events`.

Modelrouter appends exactly one end record only for a whole, clean stream.
Sealing requires a normal zero exit and stdout EOF, a nonempty stream of
LF-terminated lines of at most 1 MiB each (excluding LF), and UTF-8 JSON
objects with unique keys and no non-finite constants. Allowed event types
are `system`, `assistant`, `user`, `rate_limit_event` and `result`. The first
event is `system` with subtype `init`. The only `result` event is last in
child stdout and has subtype `success`, `is_error: false`, a nonempty
UTF-8-encodable `result` string and a `permission_denials` list. Assistant
content blocks are `text`, `thinking` or `tool_use`, user content blocks
are `tool_result`, `tool_use` IDs must be unique strings, each `tool_result`
must match an open `tool_use` ID, and `is_error` must be a boolean, absent
or null. All calls must have a result, and any observed violation prevents
sealing. An unsealed archive retains the bytes already written.

The end record is compact ASCII JSON with sorted keys and one terminating
LF. Its exact keys are `child_bytes`, `child_sha256`, `event_count`,
`format` (`claude-web-events/1`) and `type` (`modelrouter_end`). The first
two fields cover the child stdout prefix. `event_count` counts every line,
including the end record. Trust the end record and the stream's completeness
only if the verified receipt's `events` block has `sealed: true` and the
archive's SHA-256 and byte count match `events.sha256` and `events.bytes`.
To check continuity, also require the last line to be the end record with
that type and format, check that `event_count` equals the LF-terminated
line count, then verify the SHA-256 and byte count of the exact prefix
against `child_sha256` and `child_bytes`. A last line that looks like an
end record is insufficient evidence on its own. If the child prints a
self-consistent `modelrouter_end` line, modelrouter archives it verbatim,
the reader treats the unlisted type as invalid and leaves the archive
unsealed, so the `events` block, when comparison runs and the archive
matches, has `sealed: false`.

Modelrouter publishes the final `result` string as UTF-8 with no added
newline only for a clean stream whose archive passes verification. Output
publication also checks the target against its pre-launch identity or
absence. A `completed` Claude web run has a sealed, verified archive.

The final receipt adds a nullable `events` key under `schema_version` 1.
A verified archive has `path`, `format` (`claude-web-events/1`), `sha256`,
`bytes`, `count` and `sealed`. The digest and byte count cover the entire
archive, including the end record if present. `count` counts LF-terminated
lines and equals `event_count` when `sealed` is true. Compare the saved
archive's SHA-256 and byte count against `events.sha256` and `events.bytes`
in the verified receipt before consuming it. Trust the end record and the
stream's completeness only if both values match and the verified receipt's
`events` block has `sealed: true`.

Claude web outcomes other than `completed` can carry a sealed matching
block, an unsealed matching block, or none.
The block is null for other cells, an archive mismatch or an
attempted reread that returns no digest. It is also null when comparison
never ran, such as on refusal, with an unfinished reader or on an archive
write failure before comparison.

The post-launch event checks use these rows when a launch exit code is
available and assessment runs.

| Check | Condition |
| --- | --- |
| E1 | Passes when the reread digest and size match the relayed archive. Fails on mismatch or an attempted reread without a digest. Absent when comparison was never attempted. |
| E2 | Fails if the reader saw a line exceeding 1 MiB. |
| E3 | Passes for `clean`, fails for `violation` or `unusable`, and is `not_evaluated` for `not_observed` on cells without web. |
| E4 | Checks the reread log digest and byte count for [Codex web events](#from-0260-codex-web-events). |
| V1 | Passes when the post-run version probe matches preflight. Fails for a different or unobserved version. |

Claude web `tool_evidence` uses `method: events` and `verdict` equal to
`clean`, `violation` or `unusable`. A known tool outside the enabled set,
an unknown tool or a non-null `parent_tool_use_id` on an `assistant` or
`user` event makes the verdict `violation`, even if the call was denied or
the stream is truncated. For `unusable`, `reason` is the reader's failure
token. It is null for `clean` and `violation`.

- The `reason` tokens are `child-exit`, `incomplete` (including an unfinished
  reader), `partial-line`, `overlong`, `invalid-line`, `no-init`, `no-result`,
  `after-result`, `result-error`, `tool-block`, `open-tool-call` and
  `too-many-tools` (more than 1,024 distinct tool-use IDs). A first-record
  mismatch can use a field name as its reason only when detected after the child
  exited by itself. Stopping a live child for a mismatch records `child-exit`.
  The possible field-name reasons are `tools`, `plugins`,
  `mcp_servers`, `slash_commands`, `skills`, `additional_directories`,
  `permissionMode`, `cwd`, `model` or `claude_code_version`.
- `tools_seen` and `blocked_seen` list sorted known tool names observed
  and known tool names used outside the enabled set, respectively.
  `unknown_seen` counts uses of unknown tools. `subagent_seen` is a boolean.
- `permission_denials` is the length of the first result's denial list,
  or null when no such list was observed. `web` holds `WebSearch` and
  `WebFetch`, each with `calls`, `ok` and `errors`. A correlated result
  with `is_error: true` counts as an error. An absent, null or false
  `is_error` counts as `ok`. A clean run can have zero searches.

An integrity failure here means archive verification fails (E1), the
reader saw an overlong line (E2) and archive comparison ran, or the
post-run version differs from preflight (V1). For an ordinary nonzero child
exit, an integrity failure gives `check_failed` (5) unless a tool violation
takes precedence.

| Condition | Outcome (command exit) |
| --- | --- |
| Clean, verified stream, answer published and checks pass | `completed` (0) |
| Clean, sealed, verified stream and G2 passes, but the post-run version probe returns no version or a different one | `check_failed` (5), V1 fails and the output reference is retained |
| Clean, sealed, verified stream but the output target fails the publication identity check | `check_failed` (5), G2 fails and there is no output reference |
| Timeout or supervisor interrupt | `timeout` (124) or `interrupted` (130), preserved even on archive mismatch or a tool violation |
| Launch failure | `launch_failed` (3), preserved |
| Tool violation outside those preserved outcomes | `tool_violation` (5), ahead of integrity failures |
| Unusable stream after a zero exit, or an integrity failure without a higher-priority outcome | `check_failed` (5) |
| Nonzero child exit or external signal without an overriding violation or integrity failure | `runner_failed` (3) for ordinary child failures |
| Archive write failure before comparison | `runner_failed` (3), or `interrupted` (130) if interrupted |
| Refusal before the child starts | `refused` (2) |

`child_exit` and the exit file keep the launch exit code when available,
including a negative code for an external signal and the supervisor's
codes for timeout or interrupt during launch. An interrupt during the
post-run version probe emits no check rows and gives `interrupted` (130).
It keeps any verified `events` block and retains the published answer's
metadata only if the output still passes the integrity check.
An interrupt after the end record is written but before archive
verification completes gives `interrupted` (130) with a null `events`
block, usually with an unfinished reader (`unusable`, reason
`incomplete`); the archive on disk can still end with a complete end
record. Trust it only under the sealed-receipt rule above.

### From 0.26.0: Codex web events

For explicit Codex `--web search`, stdout and stderr share one router-owned
pipe. The router alone writes the log and `<log>.events` from that pipe,
using the same bytes for both files. The receipt sets `paths.events` to
`<log>.events`.

After the run, the router compares each file's SHA-256 and byte count with
those measured during relay. E1 checks the archive and is absent if the
router never attempted the comparison. It also fails with
`incomplete stream` if the archive matches but the read is incomplete.
E4 checks the log. The Codex checks, including C9, use a digest-verified
read of the log and count exactly the digested bytes.

For a complete, verified stream, `events` contains `path` (`<log>.events`),
`format` (`codex-web-log/1`), `sha256`, `bytes`, `count` (the number of
LF-terminated lines), `sealed` (`false`) and `streams` (`stdout+stderr`).
`sealed: false` means the router writes no end record.

A mismatch, pipe or write error, or incomplete read gives `events: null`,
leaves `output` null in the receipt and result line, and ends with
`check_failed` (5). Timeout and interrupt retain their outcomes and exit
codes (124 and 130). The file Codex wrote as output can remain on disk.
A process that leaves the child group and keeps the pipe open makes the
read incomplete.

## 6. Status and wait

Both commands emit `kind` equal to `run-status`, with the result keys plus
`state`, `started_at`, `exit_file_code` and `evidence`. Evidence contains
booleans `record`, `receipt` and `exit_file`. A readable numeric exit file
supplies its own code. A redacted exit path cannot supply that evidence.

| State | Observer exit | Evidence |
| --- | ---: | --- |
| `finished` | 0 | Matching run record and final receipt. The line's `exit_code` is the reconstructed run exit, even on failure. Receipt digest covers the bytes read. |
| `running` | 20 | Record, no receipt, and a live supervisor matching PID, start ticks and boot ID. |
| `lost` | 21 | Record with a mismatched or unrecognizable final receipt, or a record with neither receipt nor live supervisor. |
| `not-found` | 22 | No run record. |

An observer refusal exits 2 with null state and outcome, the refusal code
and false evidence flags. Malformed input or an oversized reconstructed
finished line gives `invalid-input`. Wait returns as soon as it observes a
state other than running. Neither command launches, cancels or retries.

## 7. agy helpers

The declared wheel artifact `modelrouter/routing/runners/agy-binding.json`
binds only `models` and `usage` for agy 1.5.24. The binding derives from
the Phase 4 G-LIVE-AGY live captures of version, help, models and usage.
No agy model ran. A missing or invalid binding
gives `agy-unbound`. Every well-formed agy run with this binding hits
`agy-events-unbound` at V2 before any process starts. Threshold admission
requires a bound usage parser and a display step for each requested window
(`allowance-unbound` otherwise). All packaged steps are unsupported. With
this binding the earlier events check masks the allowance refusal, including
when `--allowance-min` is present.

Helpers validate paths, locate agy and check its version before capture.
Another installed version gives `agy-version-mismatch`. Each helper is
live contact with agy, takes no approval row and records allowance cost as
`indeterminate`. It runs the bound argv once with closed stdin and a
60-second bound. It hashes stdout as received into `<record>.raw`.

The exclusive JSON record at `--record` contains `schema_version` 1,
`kind` (`agy-models` or `agy-usage`), `modelrouter_version`, `agy_version`,
`binding_sha256`, `argv_template`, `taken_at`, `elapsed_ms`, `exit_code`,
`raw` (path, SHA-256 and bytes), `parse_ok`, `parsed` and `measured` from
the binding. Models parse to `models` rows with `name` and `efforts`.
Usage parses to `windows` rows with `name`, fixed-point string `remaining`,
`unit` and `display_step`.

Each helper stdout line is capped at 2,048 bytes including the newline.
Stdout carries `schema` and `schema_version` 1, `kind`, `outcome`, `record`
(path and SHA-256) and `raw` (SHA-256 and bytes). Success adds `count` for
models or `windows` for usage (over eight windows gives `windows_omitted`).
A refusal adds `refusal`, exit 2. Success exits 0. Helper execution failure
gives `call_failed`, exit 3. A successful process with unparseable stdout
gives `parse_failed`, exit 5, retaining raw evidence and a record with
`parse_ok` false. Record publication failure exits 1.

## 8. Explicit HTTP admission

`--tool http` selects a named text profile backed by vLLM, Anthropic or OpenAI
or a vLLM embedding profile. The
seam separates profile/target validation, connector, credential lookup,
optional wake and deadline-bound submission. It uses a throwaway
read-only workdir and web none. Caller workdir, workspace-write, web access,
tool blocks, service tier, thresholds and any supplied wake value other than
`on` are unsupported. Supply the required log and exit-file arguments for
preflight even though HTTP creates neither child artifact.

### Request forms

Select one form with `--request`. Chat is the default even for an embedding
profile. An HTTP-only option on an agent or an option on an incompatible
form gives `usage`, exit 2. Stdout retains the one-line run result.

At V3, a missing `--input` or `--schema` file gives `invalid-runner-path`.
An empty file, one that cannot be opened, or one that is not UTF-8 gives
`invalid-prompt`. An invalid schema (including a reference that cannot
resolve locally) or malformed embed or rank JSON gives `usage`. Each
refusal exits 2 before any endpoint contact.

| Form | UTF-8 `--prompt FILE` | `--output FILE` | `launch.argv_template` |
| --- | --- | --- | --- |
| `chat`, `screen` | User text | Reply text, validated when a schema is supplied | `http-chat/1` |
| `embed` | `{"texts":["a","b"]}` | JSON Lines, one `{"index":0,"embedding":[...]}` per text in input order | `http-embed/1` |
| `rank` | `{"query":"q","items":["a","b"]}` | JSON array of `{"input_index":0,"score":0.8}` rows in descending cosine similarity | `http-rank/1` |

Chat and screen accept repeated `--input FILE`. Append each in order as
`\n\n<file name="<basename>">\n<content>\n</file>`. Inputs and the optional
`--schema FILE` follow the prompt's absolute, nonempty regular file and
identity checks. Include them in all path and alias checks. The prompt
digest covers the assembled user text. The input estimate includes the
compact sorted JSON schema. Supply `--temperature T` from 0 through 2 or
omit it to leave the library default. Anthropic accepts neither explicit
temperature nor schema. OpenAI profiles refuse an explicit `--temperature 0.7`
with `profile-config-unsupported` because the backend omits the façade default
from the request. Only chat and screen accept `--max-tokens N`.

For extraction, supply a JSON Schema object with `--schema`. This requires
the schema extra and the profile's `structured_output` capability. The
whole reply must parse as strict JSON and validate without fetching remote
references. Invalid or truncated output gives `call_output_invalid`, exit 5.
For summarisation, omit the schema to receive plain text.

Screen requires at least one caller declaration and always adds
`unscreened` before admission. Even on loopback the destination's approval
row must cover the actual origin, `unscreened` and every other class.
The same rule applies whenever a call declares `unscreened`. The caller
provides the prompt and any schema, interprets the verdict and declares
classes on later calls.

Embedding and ranking take nonempty arrays of strings and use zero-based
indices. Only embed accepts `--embed-kind query|document` (default
`document`). Rank embeds the query with the query prefix and items with
the document prefix. Ties retain input order. Only rank accepts positive
`--top N` to limit the returned rows. Omit it to return all scores.

### Admission and receipts

| Refusal | Condition |
| --- | --- |
| `effort-unsupported`, `timeout-required` | Explicit effort supplied, or background selected without a timeout. |
| `unknown-profile`, `backend-unsupported`, `modality-unsupported` | No matching profile, unsupported backend, or missing requested modality. |
| `profile-config-unsupported` | Profile or options fail validation. OpenAI and Anthropic profiles require `key_file` or `key_env` unless credentials are injected. |
| `not-approved` | Destination, actual origin or class lacks required file coverage. |
| `key-requires-https`, `key-origin-not-covered` | Keyed HTTP outside loopback or independent key coverage missing. |
| `limit-input-tokens`, `limit-output-budget` | Input estimate or output budget exceeds its ceiling. |
| `limit-concurrency` | No slot is available for the profile and served model. `refusal.stage` is `launch`. |
| `wake-not-approved` | A built-in service origin lacks clearance. |
| `wake-not-applicable` | Wake requested for a target without a mapped wake service. |

V5 loads effective declarations, including trusted host and user layers.
An explicit path or `MODELROUTER_PROFILES` must meet the same user trust checks.
Only ordinary classes at loopback may bypass file approval. `unscreened` always
requires approval. Otherwise the destination row must cover every class and
the actual origin. An exact origin or a wildcard replacing the entire first
host label can match. Key coverage uses the same matcher independently.

`--wake` requires clearance for all four built-in service origins before
any contact. Whatever the run's profile name, the target's
`http/localai/<service>` row must cover its origin and every requested
class. For each peer, any HTTP approval row covering that peer's origin
and every requested class suffices, including the run's destination row.
We recommend one `http/localai/<service>` row for each of the four services.
Removing a peer's row leaves it cleared while another HTTP row covers its
origin and every requested class. Each service uses its own CA. Only the
target probe and work requests can carry its key.

The positive integer `--max-tokens` overrides `max_new_tokens`, then
`max_output_tokens` supplies the fallback. When all three are absent,
`output_budget_requested` and `output_budget_sent` are both null. On a
send this means the backend's library default applied.
Limits are inclusive. The input estimate rounds UTF-8 bytes divided
by three up to a whole token. A slot under the account's
`~/.local/state/modelrouter-inference` belongs to a profile and served model
until all its work ends, including abandoned work. Readiness (default on
for vLLM, off for APIs) and response deadlines each respect the remaining
run budget and their declared timeout. A 429 returns `busy` with exit 3.

HTTP adds `data_classes`, `ordinary`, `approval.basis` and `limits`, including
on admission refusal. Limits report the estimator, input estimate and limit,
requested and sent output budgets, output ceiling and concurrency limit.
The endpoint records the origin with port and hashes its base path.
`launch.call` records served name, status, timing, tokens, finish reason,
abandonment, wake and send count. Setup or pre-generation timeout leaves a
prepared call with `sends: 0` and empty `launch.transmissions`. When readiness
fails with `launch.call.sends` equal to 0, `launch.call.status_code` records
the readiness probe's status. Only HTTP error statuses (300 and above)
map to outcomes as for a chat send. A 200 response missing the served model
and a readiness timeout with run budget left (null status) both give
`call_unavailable`.

Each work send, including a failed one, records sequence, request kind, destination,
origin, served model, backend, classes, start time, duration, status, outcome,
token counts and finish reason. Unknown counts are null. Request content,
credentials and raw errors stay out of receipts. The transmission outcome
describes the send. For chat, screen, embed and rank, successful sends
record `ok` whether the run ends in `completed` or the subsequent output
check gives `check_failed`. If the reply is malformed, truncated or fails
schema validation (`call_output_invalid`), the last transmission row records
`failed` even with HTTP status 200.

For embed and rank, `limits.input_tokens_estimate` sums the rounded-up
estimates of **all** prefixed inputs, including the rank query and every
item even when `--top` is smaller. Admission compares this sum before any
contact. Each embedding HTTP send adds one `request: embed` transmission
with its own `input_tokens_estimate` for that prefixed batch and its own
reported usage, including on failure. `launch.call` describes the last send
and counts all sends. A failed batch leaves no partial output.

Exit 0 means completed, 2 refused, 3 busy (429 or 503), unavailable or
failed, 4 rejected, 5 invalid output or failed check, 124 timeout,
130 interrupt and 141 broken pipe.

## 9. For cycle-skills

This section is the 0.23.0 hand-off to cycle-skills, kept as a record. The
current minimum router version is `ROUTER_FLOOR` in the cycles plugin's
`explicit_run.sh`.

Pin 0.23.0 in the explicit-run validated list, using the tier-routing pin
`ROUTER_VALIDATED` as the precedent. Update both lists together. Replace the
shell launch block with `run`, `run wait` and `run status`. Dispatch on
schema and kind, distinguish observer exit from run exit, verify artifact
digests and recompute the configuration hash as in section 5. The tier
envelope still emits only `schema_version` for its schema. Cycle-skills owns
the bundle predicate fix and the decision to trust a configuration.
Web-enabled research runs require `--data-class public` or
`--data-class synthetic` and a matching run-approvals row, and their output
must be treated as untrusted.

## Compatibility

Within a schema version, changes to keys are additions outside
`config.fields`. Readers should ignore unknown keys. A documented code
keeps its meaning and any associated exit number. It is never renamed or
reused. New refusal, warning, error and check codes may be added within a
schema version. Readers should treat unknown codes as opaque. Changes to
which code a condition yields must be recorded in [CHANGES.md](../../CHANGES.md).
For explicit runs, the harness owns chains and acceptance decisions.

**In 0.25.0.** With matching help, explicit Claude runs on unlisted versions
proceed with `tool-version-untested`. Explicit Codex runs without web do the
same for unlisted versions without a local proof. Codex runs with web still
return `version-not-validated` (exit 2) for unlisted versions without a local
proof. In 0.24.1, explicit runs returned that refusal for any unlisted Claude
version and any unlisted Codex version without a local proof.

**From 0.26.0.** Explicit runs also accept matching local version rows for
the covered cells. See [local CLI version admission](#from-0260-local-cli-version-admission).

### Run receipt

The receipt has `schema_version` 1 and `kind` equal to `run`. The field set
of `config.fields` at `v: 1` is closed. It includes `tool_version`, which
stays in the hash described in section 5. For trust decisions, the harness
should compare the fields without `tool_version`.
**From 0.25.0.** The version evidence for trust decisions is
`tool_admission.status` (`proved`, `untested` or `admitted`) and `warnings`,
and the harness decides what `untested` and `admitted` mean for trust.

`launch.argv_template` identifies the template used for the launch. Its
revision changes whenever the argv that template produces changes.
`config.fields.argv_template` is a fingerprint label. **From 0.25.0.** For
Claude without web, the fingerprint keeps `claude-run/1` and the launch
records `claude-run-events/1`.

**From 0.25.0.** The receipt records `tool_admission` when the CLI help
check supplies admission evidence. The `warnings` list holds warning
codes and can be absent or empty. Readers should treat an absent list as
empty. Both keys are outside `config.fields`. See section 5 for the receipt
and section 3 for refusals.

Earlier receipts with `schema_version` 1 (0.23.0 to 0.24.1) carry neither
`tool_admission` nor `warnings`. For Claude without web, those receipts
record `claude-run/1` in `launch.argv_template`.

### Run result line

The result has `schema` and `schema_version` both equal to 1 and `kind`
equal to `run-result`. The JSON line stays within 2,048 bytes including
the newline by design. Tests check the bound. The result renderer
serialises the line without checking its length.

**From 0.25.0.** The result line carries `warnings` only when non-empty.
`run status` and `run wait` project
non-empty warnings only on finished `run-status` lines. They check the
same bound when rebuilding those lines and refuse an oversized line.
See sections 5 and 6 for exit codes.

### Run record

The `<receipt>.run` file has `schema_version` 1 and `kind` equal to
`run-record`. See section 5 for its fields and section 6 for how observers
use it.

### Tier envelope and route receipt

The tier envelope has `schema_version` 1 (T7). The route receipt has
`schema_version` 2 (T6). See the [tier routing contract](2026-11-28_tier_routing_contract.md).

`tier run` still walks the chain and `tier complete` still records
acceptance. In the CLI contract check and router trim implementation plan,
D-CC-8 sets the direction for the harness to take over and for both commands
to retire. Phase 7 removed `cli-check codex` in 0.25.0.
Where applicable to the tier formats, the tier
contract's provisional markers and these planned retirements take
precedence over the general rules above.

### agy helper records

The helper records have `schema_version` 1. See section 7 for the helper
records, stdout lines and codes.
