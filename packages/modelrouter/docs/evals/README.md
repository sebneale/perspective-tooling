# Evaluation runner

> Paths under `tests/`, `evals/`, `docs/audits/` and `docs/import/` belong to the development
> repository and are not in this copy. `MAINTAINER-GATE` names mark live tests that need approval.

Status on 2026-12-28: dormant. No command, skill or route uses this package in
production. It is kept because it may later decide which open model is good
enough for a task. The fixed root `/data/modelrouter-evals`
(`DEFAULT_ALLOWED_ROOTS` in `modelrouter/_protected.py`) does not exist on
a small laptop, so tasks that need evidence cannot run there. The scorer
that runs unit tests executes model output as the user, with network and home
folder. It is not a sandbox: do not give it output that you do not trust.

Phase 2c provides offline-tested suite loading, scoring, reports, replay and
rescore. These synthetic suites and their `agentic` classification authorise no
live run. Live/remote use remains gated by recorded decisions and model
eligibility. The first suites declare no judge; judge tests use fake judges
until MAINTAINER-GATE-P2-JUDGE. Subprocess tasks run without a model.

## Suite format

A suite directory contains `suite.toml`, `fixtures.toml`, relative task TOML
files, and any synthetic fixture files. `suite.load_suite(absolute_directory)`
uses the directory as its own read root. Unknown configuration keys fail.
Loading validates declarations and paths; `read_fixture` later checks bytes
against the declared SHA-256.

`suite.toml` requires `id`, `owner`, `version`, `category`, `task_class`, and
`tasks` (a nonempty array of relative task filenames). Categories conventionally
are quality, safety, security and performance. Optional fields are
`requires_model` (true for prompt suites), `judge_gates` (false), `[judge]`,
`[retention]`, `[limits]`, and `subprocess_env_allowlist` (unused here).
A judge table has `model`, `prompt_template` and optional `profile`.

Each task declares `id`, `description`, `timeout_s`, `prompt_template`,
`max_new_tokens` (positive integer), `[scorer]` and `[expected]`. `kind` defaults
to `prompt`. Optional fields are `fixture` (a declared fixture id), `repeats`
(positive integer, default three), `tags`, and `[sampling]` with `temperature`
and `seed`. The first suites explicitly set repeats to one and token limits to
256. Sampling defaults to temperature zero and a fixed seed, without a promise
of identical outputs. Live manifests record top-level `seed_sent: false` because
no current target forwards the seed; this field is outside the evidence key.
Replay and rescore copy it when present and omit it for older sources.
`{fixture}` is replaced with UTF-8 fixture text for
generation tasks. Return Python source without Markdown fences for unit tests.

`fixtures.toml` contains zero or more `[[fixture]]` tables with `id`, `path`,
`sha256`, `kind`, `unprotected = true`, `synthetic = true`, and `source_note`.
Relative fixture paths are based on the suite; absolute paths must fall within
an allowed root. Every declared fixture is checked, including unused fixtures.
Fixture copies for executed code are named `work/fixtures/<id><original suffix>`.

| Scorer `kind` | Expected keys | Replay class |
| --- | --- | --- |
| `exact` | `text`, case-sensitive equality | pure |
| `normalised` | `text`, NFKC/casefold/whitespace-normalised equality | pure |
| `contains`, `not_contains` | `text`, case-sensitive substring | pure |
| `regex` | `regex` | pure |
| `json_schema` | `json_schema` table; requires the schema extra | pure |
| `wer` | `text`; audio fixture | pure |
| `recall_at_k` | `items`, `k`; query/documents fixture | pure |
| `unit_tests` | `unit_tests`, an array of Python assertion snippets | executed-code |
| `judge` | `rubric` | judge |

WER and retrieval suites are deferred; both first suites use one generation
profile each. JSON schema retrieval is disabled. Judge scoring is labelled
nondeterministic and normally nongating. A required unavailable judge exits 2
before case requests; a gated judge failure during a run produces FAIL.

## Guards and paths

The runner's profile adapter admits `vllm` and `openai`, and `anthropic` only
when the profile has `eligibility.remote_authorised=true`. For any other backend,
including `gemini` and `llama_cpp`, `run` exits 2 with `error: backend-<name>`
on stderr, before any request or run-directory creation. This admission check
does not grant execution authority: profile validation and CB-2/CB-3 still apply.
Invalid profiles or arguments can fail earlier with their own diagnostics.

CB-2 requires a served-on-host profile with freeze status `served`, agentic task
class and synthetic fixtures. `--recorded-decision` can override task class
only, never served eligibility. CB-3 requires a remote-authorised profile,
agentic class, synthetic/unprotected fixtures, explicit `endpoint.key_file`,
and positive integer `--max-remote-requests` and `--max-remote-output-tokens`.
Remote profile validation restricts this class to Anthropic, not served on host,
with freeze status `not-served`. There is no remote task-class override. Judges
must be served, frozen as served and non-remote in both classes.

The remote-authorised class is implemented and tested offline only, using a fake
transport. Identity uses one SDK model-retrieval request and reserves no output
tokens. Any live use requires the maintainer's per-run `MAINTAINER-GATE-REMOTE-RUN-<n>` decision
and explicit request/output-token caps; no cap amount is defaulted.
An Anthropic run is refused before any request (exit 2, `backend-call-params`)
unless every prompt task declares sampling temperature 0.7 and the profile's
thinking settings are accepted by the backend. The backend sends no temperature,
so the provider's default applies; the recorded 0.7 is the task's declared value.

For decision flags, supply absolute `--hub`; decision files must validate under
`<hub>/docs/audits`. A remote decision must contain
`MAINTAINER-GATE-REMOTE-RUN-<positive integer>` and its SHA-256 is recorded. These are
the maintainer's reserved decisions. A local decision needs no remote gate token.
The implemented local flag is `--recorded-decision`.

Every run needs an explicit existing absolute `--results-root`. D-PWC-7's
default configured allowed root is `/data/modelrouter-evals`; the alternative
recommendation is `/data/scratch/evals`, requiring an explicit allowed-root
configuration through the Python API. The CLI exposes no allowed-root override.
Tests inject only temporary roots. No result/retention destination may have a
`.git` file or directory in its ancestors. Committed synthetic fixtures are
exempt from that git restriction, but retain protected-path checks.

Literal `~`, relative root inputs, parent traversal in suite references,
symlink escapes and protected paths are refused. Resolution is strict;
containment uses resolved paths. Fixture opens use no-follow flags and verify
inode/device identity before reading. Run directories must be new and are
revalidated. Validation order is results root, all fixture paths, run-directory
creation, then fixture bytes. Diagnostics identify rules, not protected data.

The packaged protected rules cover environment files (including `.envrc` and
`*.env.local`), key/log suffixes,
protected components and prefixes, private configuration trees and
repository-bound backup/worktree directories. Declaring a fixture synthetic
and unprotected does not bypass those rules.

## CLI and results

Use `python -m modelrouter.evals` with these subcommands:

- `run --suite ABS --results-root ABS [--profile NAME] --run-name NAME`:
  `--profile` is required when the suite has `requires_model = true` (refused otherwise with `profile`);
  subprocess-only suites may omit it, as [Subprocess tasks](#subprocess-tasks) describes;
  optional `--judge-profile`, `--retries` (default 1, values above 2 refused), `--parallel`
  (default 1, values above 4 accepted and clamped to 4), `--case-timeout`, `--commit`, `--hub`,
  `--recorded-decision`, `--remote-decision`, `--max-remote-requests`, and
  `--max-remote-output-tokens`.
- `verify NAME`: offline profile verification; `--bootstrap --results-root ABS`
  requests the separately gated bootstrap operation. The two bootstrap options
  must appear together. Bootstrap can contact the configured endpoint.
- `replay --source ABS --suite ABS --results-root ABS --profile NAME --run-name NAME`.
- `rescore --execute --source ABS --suite ABS --results-root ABS --profile NAME --run-name NAME`.
- `report ABS_RUN_DIR --suite ABS --results-root ABS`.
- `route --task CLASS --data-class CLASS --results-root ABS`: advisory routing; options below.
- `compare ABS_RUN_A ABS_RUN_B --results-root ABS`: compare stored runs; optional
  `--allow-mismatch` and `--format markdown|json` (default markdown). See
  [Comparing recorded runs](#comparing-recorded-runs).

ABS_RUN_DIR must be an absolute, symlink-free path inside the results root.
The CLI closes its target and optional judge target after a run, including failures.
Runner schema `1.2` adds the optional streaming block described below; only the
major version enters the evidence key, and `1.0` and `1.1` remain readable.
For `run`, target and judge profiles are both subject to the [backend admission check](#guards-and-paths).
Replay, rescore, report, route and compare do not construct that profile target;
`verify` separately supports only vLLM/OpenAI profiles.

All except `verify`, `route` and `compare` accept `--threshold` (default 1.0); all except
`verify` accept `--format markdown|json` (default markdown). Exit codes: 0 PASS/success;
1 FAIL, runtime abort (except scorer-config aborts, which exit 2) or unsuccessful
verification; 2 invalid configuration,
arguments, unavailable required judge or missing replay inputs; 3 CB-2/CB-3
refusal. After suite loading and before creating a run directory or calling a
target, scorer preflight checks the schema extra (jsonschema and referencing)
and each authored schema with its validator's `check_schema` for `json_schema`
tasks only, and checks `{output}` in any declared judge prompt template. Failure
exits 2 with `scorer-config` and no run directory. A residual configuration error in generation scoring
(such as an unresolved offline schema reference) records a case error with
reason `scorer-config`, aborts, skips later cases as for other aborts, and exits 2
with message `scorer-config` even if another abort reason was recorded first.
The manifest's `aborted_reason` keeps the first reason, otherwise `scorer-config`.
A unit-test fixture whose bytes no longer match before execution starts is
refused with exit 2: `operation-fixture` for a live run, `suite-mismatch` for
rescore. Unit-test fixture or scoring errors during a live run or rescore remain
per-case errors, which fail the run (exit 1) when the task is gated.
Replay and rescore use the same preflight before creating
their run directories, returning exit 2 `scorer-config`; other replay scoring
failures retain exit 2 `replay-score`.
`report` returns 0 only for PASS, otherwise 1. A gated skipped or errored
case cannot pass even at threshold zero. Agreement measures the fraction of
repeats with the modal score.

`manifest.json` precedes requests and records final status; `cases.jsonl`
records scores, reasons, latency, usage, hashes and `truncated`, which for records
written by runner 1.1 or later is true exactly when the target raised `OutputTruncatedError`,
independent of scoring errors. A value derived for an older (1.0) record cannot
recover a truncation whose `error` a scoring exception had replaced. Reports group deterministic
and judged scores, reasons, pass rates, agreement and latency; remote guard
summaries include request/output-token cap consumption.
Request budgets count identity checks and attempts; retries wait 2 then 8
seconds. An identity check counts as one request even when the backend's health
probe makes more than one HTTP call. Remote output reservations happen before
sends and charge unknown
usage conservatively. Token caps rely on the provider honouring requested
maximum output tokens; observed breaches abort and drain in-flight requests.

## Streaming and runner timing

Prompt tasks accept `stream = true`, `false`, or omission (`Task.stream = None`).
For generation scoring, omission automatically streams generation tasks in suites
whose `category` is `performance`, when the target supports it; other categories
use request/response.
Explicit true on an unsupported target is refused before run creation with
`streaming-unsupported`; automatic mode falls back with that TTFT null reason.
Explicit false records `not-streamed`. Subprocess, WER and retrieval tasks do
not use this generation streaming path.

The runner's `StreamingTarget` adapter calls `LLM.astream_detailed`.
`LLM.stream_detailed` and `LLM.astream_detailed` expose one-prompt sync/async
streams through `StreamingLLMBackend`. `StreamDelta` carries text, reasoning,
usage or a terminal `GenerationResult`. Both types are exported from
`modelrouter` and `modelrouter.generation`; `collect` and `finish_stream` are
available from `modelrouter.generation.streaming`. `collect` validates and closes
a synchronous stream; `finish_stream` applies shared terminal finishing rules.
Anthropic, vLLM, OpenAI Responses and Gemini implement both backend streaming
methods and declare `supports_streaming=True`. This is an implemented surface,
not evidence of live delivery or support at the declared SDK floors.
That is library streaming support, not runner backend admission. The runner's
profile adapter admits `vllm`, `openai`, and remote-authorised `anthropic` only;
a Gemini profile is refused with `backend-gemini`. Other refused backends use
`backend-<name>`: the `run` CLI exits 2 with `error: backend-<name>` on stderr
before any request or run-directory creation, as described in
[Guards and paths](#guards-and-paths).

The exact timing label is **end-to-end TTFT, runner clock; includes rendering, connection, prefill and queueing**.
It is not server or model TTFT. The clock starts immediately before the first
stream iteration; TTFT is the first text delta, and TTFR is the first reasoning
delta. Reasoning alone does not establish TTFT. Records include `streamed`,
`ttft_ms`, `ttft_reason`, `ttfr_ms`, `n_text_deltas` and `n_reasoning_deltas`.
Missing first text has a reason such as `no-text-delta`,
`error-before-first-token` or `case-timeout`. Timing resets for each retry;
streamed latency covers that attempt through finish or raise. Non-streamed
latency covers the case through its result, including retries, retry delays
and scoring. These windows must not be treated as interchangeable.

Requests and output-token reservations are per attempt, not per delta. The
usage delta supplies completion-token settlement even when terminal processing
raises; missing usage conservatively charges the reservation. An observed cap
breach aborts and in-flight requests drain. Cancellation and failure close the
stream. Text-delta offsets are retained only when response retention is enabled;
the default records remain hashes, scores, usage and timing, not response bytes.

## Manifest schema and per-mode latency

New manifests use runner schema `1.2`. Its optional `streaming` block contains
`requested` (`auto`, `on` or `off`), boolean `backend_supports`, and nonnegative
integer `streamed_cases`. Live runner manifests record the block; requested mode
is `on` when all prompt tasks request true, `off` when all request false, and
`auto` otherwise. Older `1.0` and `1.1` manifests without this block remain
readable. The parser validates a numeric major.minor string rather than a closed
list of those three versions. Only the major enters the evidence key.

Reports retain aggregate latency and add `latency_ms_by_mode` with p50, p95 and
n for `streamed` and `non_streamed`, plus `latency_mode` counts and timing
summaries with TTFT/TTFR sample counts and TTFT null counts. Read the timing label
and the distinct windows above before comparing these fields. Schema support
and synthetic fixtures supply no empirical performance measurement.

### Report schema policy

From the 0.18.4 release onward, the package's documented policy is that
`report_schema_version` stays `'1.0'` while report keys are only added. Readers
must ignore keys they do not recognise. Removing or renaming a key, or changing
a key's meaning or type, requires a new major version. The Phase 5 aggregate
`latency_ms` meaning change described below was made under `'1.0'` without a new
major version and is a disclosed exception. The 0.18.4 report is the baseline
from which this policy applies; it does not claim that earlier releases
documented it. pbawrapper 0.18.4 was released on 2026-11-02.

Phase 5 added top-level `timing_label` and `latency_windows` under report schema
`'1.0'`, plus per-task `timing`, `latency_ms_by_mode` and `latency_mode` in the
`deterministic` and `judged` sections. `timing` contains `ttft_p50_ms`,
`ttft_p95_ms`, `ttft_n`, `ttft_null_n`, `ttfr_p50_ms`, `ttfr_p95_ms` and `ttfr_n`.
The per-mode latency groups contain p50/p95/n; mode counts are `streamed_n`
and `non_streamed_n`. From 0.18.4, aggregate `latency_ms` follows each case's
mode: streamed cases record the attempt window and non-streamed cases the case
window, including retries, retry delays and scoring. A row with streamed cases
(`latency_mode.streamed_n` above zero) can pool the two windows and is not
comparable across modes or with releases before 0.18.4, where every case
recorded the case window. A row with no streamed cases still records the case
window. Comparison across modes uses `latency_ms_by_mode`, respecting those
distinct windows. With `stream` unset, a generation task in a `performance`
suite streams by default when the target supports it, so the same suite can
change windows without a suite edit.

This policy concerns evaluation reports, not runner manifest schema `1.2` or
comparison output's separate `compare_schema_version='1.0'`. Stored-run readers
validate manifests and case records, not a saved evaluation-report envelope;
manifest validation rejects unknown keys. The report policy does not relax it.

## Comparing recorded runs

`modelrouter.evals.compare.compare_runs(run_a, run_b, *, results_root,
allow_mismatch=False, allowed_roots=...)` returns a comparison dictionary without
target calls or file writes. The new seventh CLI subcommand is:

```text
python -m modelrouter.evals compare ABS_RUN_A ABS_RUN_B --results-root ABS --format markdown
```

Both run paths must be absolute, validated run directories under the allowed
results root. Invalid or malformed sources, running/error manifests, missing
suite metadata, invalid/duplicate case identities and incomplete completed runs
are refused as `compare-source`. Invalid roots produce `results-root`.
Different schema majors (`compare-schema`) and suite TOML hashes
(`compare-suite`) are always refused. Fixture hashes, per-joined-task sampling
or prompt hashes must agree unless `allow_mismatch=True` / `--allow-mismatch`;
otherwise the error is `compare-mismatch:<kinds>`. The override records the
mismatches and cannot bypass source, schema or suite refusals.

Comparison joins task ids, lists unjoined ids and reports each side's verdicts,
mean score, latency and TTFT, with deltas B minus A. Non-streamed TTFT is
`n/a (not streamed)`; a TTFT delta needs samples on both sides. Streaming-mode
differences are flagged, not refused. The CLI emits Markdown by default or
canonical JSON with `--format json`; API Markdown rendering is
`modelrouter.evals.compare.render_markdown`. Success exits 0; configuration
refusals exit 2. It needs no `--suite` or `--profile`, and has no `--threshold`.
This compares stored evidence only; it proves neither a performance improvement
nor comparable timing windows merely because arithmetic can be computed.

## Phase 5 evidence limits

No live stream check has run: `MAINTAINER-GATE-P5-STREAM-LIVE-CHECK` is not passed.
G-18, served usage-only chunk delivery for vLLM, stays open. SDK version floors
for streaming are unverified. Stored synthetic tests supply no empirical TTFT,
latency or throughput figure. Streaming supplies no remote authority: live
Anthropic streams remain under `MAINTAINER-GATE-P2-ANTHROPIC-LIVE` or the named remote-run
gate, and performance live use remains under `MAINTAINER-GATE-P5-PERFORMANCE-LIVE`.
These limits apply to streaming, reports, comparison and selection alike.
Evidence basis at `fffd1437`: `docs/import/specs/phase5_g17_sdk_streaming.md:66–67`
and `docs/import/specs/generation_base.md:2527–2528`; this guide adds no live evidence.

## Advisory routing

`modelrouter.routing.select_profile` is an explicitly opt-in library call. It
returns the highest-ranked eligible local `ModelProfile` matching a case-sensitive
allow pattern (default `('localai/*',)`), requiring served-on-host and excluding
remote-authorised profiles. Invalid allow-list structure/elements or duplicate profile names
raise `ValueError`; no eligible match raises `NoEligibleProfile`, carrying the
advice. Both `advise()` and `select_profile()` use stored evidence. The
`route` CLI command reports advice. All three make zero target calls. TTFT p50/p95/sample counts are pooled into advice and its JSON
and Markdown output as information only, never ranking inputs, using the exact
runner-clock label above. The Phase 5 evidence limits apply here too.

```sh
python -m modelrouter.evals route --task code.review --data-class synthetic --results-root /data/modelrouter-evals
```

Required options are `--task`, `--data-class` and `--results-root PATH`.
Optional options are `--suites-root PATH` (absolute suite collection directory),
`--policy PATH` (policy TOML), `--profiles PATH` (profile registry additions and replacements),
`--context-needed INT` (nonnegative context requirement) and
`--format markdown|json` (default markdown). There is no `--threshold`, `--hub`
or output-path option for route. Exit 0 means advice was produced, including
no recommendation; exit 2 means invalid configuration or arguments. Diagnostics
are one `error: <rule>` line. Without `--profiles`, the registry honours
`MODELROUTER_PROFILES`. Entries from `--profiles` are added over the packaged registry;
an entry with a packaged profile's name replaces it. Every profile in the resulting
registry is a candidate.

Evidence comes only from stored run directories containing `manifest.json`
and `cases.jsonl` under the results root. Nothing is run, called or written.
The results root follows the same allowed-root and git-ancestor rules; a missing
permitted root supplies empty evidence and is not created. Supply `--suites-root`
when the policy names suites; existing suite directories retain the loader's
protected-path checks.

A run counts only when its stored evidence key equals the key recomputed now
from current profile content, suite files and fixtures, effective sampling,
scorer versions and runner schema major, using that run's own reported checkpoint
as the served revision. Only live, completed runs of the same profile and suite
qualify. The newest qualifying run determines the evidence-key group; at most
10 newest runs in that group within the age window count. This is offline:
the served revision is not probed, so a server-side model change with the same
reported checkpoint is not detected.

D-PWC-18 sets `min_runs = 2`, `min_agreement = 0.9`,
`max_evidence_age_days = 30` and `pass_threshold = 1.0`; `max_runs` is fixed at 10.
The packaged policy names no evidence suites yet, so it recommends nothing until
an override names suites, via `--policy` or `MODELROUTER_ROUTING_POLICY`.
Explicit `--policy` takes precedence over the environment. Context eligibility
uses the larger of the task policy requirement and `--context-needed`.

An attempt passes when its score status is `scored` and its value meets
`pass_threshold`. Pooled pass rate is passing attempts divided by all nonjudged
attempts. Modal agreement is the sum, over tasks, of the most frequent verdict's
count, divided by all nonjudged attempts. Each suite must meet `min_runs`, pooled
pass rate at least `pass_threshold`, and agreement at least `min_agreement`.
Judged tasks are reported separately and never ranked or gated.

Candidate reasons appear in this order (capabilities and suites follow policy
order): `remote: information only (CB-7)`, `freeze`, `not served on host`,
`data class`, `modality`, `capability: <capability>`, `unverified`, `context`,
`policy: no evidence suites`, then `insufficient evidence` or
`below threshold: <suite_id>` for each suite. Evidence exclusion counters are
`invalid`, `kind`, `status`, `profile`, `suite`, `stale`, `key`, then
`key-group` and `cutoff`; malformed records are also `invalid`.
Remote profiles appear as information only (CB-7) and are never recommended.
Unverified profiles are never eligible.

Eligible local profiles rank lexicographically by each suite in policy order:
descending pass rate rounded to three decimals, descending agreement rounded to
two decimals, then ascending p50 latency. Next come ascending pooled p50 latency
and profile name. Missing latency sorts last; p95 is informational. Markdown
shows ranked candidates first, then the rest by name; suite values are joined
with `/`, missing values with `-`. JSON is the canonical advice object. The
policy summary includes `min_runs`, `min_agreement`, `max_evidence_age_days`,
`pass_threshold`, `max_runs` and `source` (`packaged` or `override`).

advisory only; pinned cycle roles change only by recorded decision

## Executing routing

**Resolve a task offline.** `modelrouter.routing.resolve_route(task_class, data_class=...)`
returns a `RouteResolution` with ordered candidates, exclusions and the original
advice. Each task accepts an optional `fallback` list of profile names. Omitting
it gives an empty chain. For example, the packaged `code.review` chain tries
`localai/qwen` before `localai/gemma`. With empty suites, only eligible chain
members qualify, in declaration order. With suites, supply both `results_root`
and `suites_root`. Passing profiles come first in evidence rank order, even
outside the chain. Remaining chain members with insufficient evidence follow
in declaration order. Any below-threshold suite excludes the profile.

Both groups must match a case-sensitive `allow` pattern (default
`('localai/*',)`) and pass the task and profile data-class checks, modality,
capability, context, verification and serving checks. The profile's freeze
status must be `served`. Remote-authorised and Anthropic profiles are excluded.
Each candidate records its basis, evidence
rank and zero-based chain index where applicable. Each exclusion gives its
reasons and chain membership, including `unknown profile` for a missing name.

**Execute a request.** Call `modelrouter.routing.route(task_class, request, data_class=...)`
from a thread without a running event loop. This synchronous API executes only
local vLLM-served text and embedding targets at approved destinations. For
example, `route("code.review", TextRequest("Review this change."), data_class="synthetic")`
walks the text candidates in order. A retriable call failure permits one retry
by default (`retries=0` disables it). On a fallback outcome, text advances when
no retry remains. An `EmbedRequest` uses only the first resolved candidate and
processes up to 64 texts per batch. Success returns a `RouteResult` with the
output, serving profile and receipt.

Execution is verified offline with fakes and loopback test servers only and has not been run against a live service.

**Wake and membership.** Each text call and embedding batch needs a successful
probe for the served model. With the default `wake=False`, an asleep target
that fails this probe receives no call. Text can advance to another candidate,
and embedding ends as unavailable. A target that passes the probe can still
use the transport's implicit wake on a subsequent connection failure.
`implicit_wake` is true if at least one client construction succeeded with wake
permission sampled as true immediately before that construction.
It does not establish that a wake occurred.
`MODELROUTER_WAKE=off` disables both kinds of wake with the default connector.

`EndpointConnector` identifies a profile's local service by its packaged model
first, then its packaged origin, otherwise as `unmapped`, which never wakes.

With `wake=True`, a candidate's first probe on its first attempt can trigger
explicit wake if it is unhealthy, its model and origin match the packaged
service, and wake is ready. Authentication and configuration failures and a
missing model on a healthy server do not trigger wake. Starting wake requires
at least 40 seconds after allowing 30 seconds for the call. The wake timeout
is the smaller of 480 seconds and the remaining route budget. At most one
explicit wake starts per route. After success, the router probes again.

The receipt's `wake` object contains `requested`, `result`, `service`,
`signalled` and `latency_ms`. Its result starts as `not_requested` or
`not_needed`. A skipped wake records the last reason (`not_applicable`,
`disabled`, `not_configured`, `config_error` or `budget`). A submitted wake
records `ok`, `refused`, `timeout`, `failed` or `abandoned`. Only `ok` supplies
a signal status. On abandonment the signal status is unknown (null).

**Deadline and cleanup.** One monotonic deadline starts at entry (600 seconds
by default). Local steps such as resolution, request construction and credential
lookup run to completion on the calling thread and consume budget.
`route()` returns no later than two seconds after the deadline, plus the time
spent in local steps on the calling thread.
Each probe, target call and embedding batch requires at least five seconds
remaining at submission. Below that cutoff the router finishes with `deadline`.
It starts no new network operation after expiry and discards late results.

At expiry at most one network operation is in flight. The router closes a
constructed client on a daemon thread with a two-second close grace.
A client close started before expiry runs on the calling thread and, like
local steps, falls outside the return bound. A submitted call can dispatch
late, a probe can finish its two GETs, and a wake coordinator can still signal
after return. No target call follows an abandoned probe. On `RouteResult` and
`RouteFailed`, `abandoned_workers` flags a still-running worker or close
thread, or an explicit wake recorded as abandoned.

**Read a receipt.** The JSON-serialisable dictionary has these top-level keys.

| Fields | Meaning |
|---|---|
| `schema_version`, `pbawrapper_version` | Integer `1` and the value of `modelrouter.__version__`. |
| `task_class`, `data_class`, `modality`, `policy_source` | Request classification and policy source (`packaged` or `override`). |
| `outcome`, `selection`, `reason` | Overall result, serving basis (`declared` or `evidence`) if any, and selection or refusal reason when available. |
| `profile`, `served_name`, `position` | Serving profile, model and one-based candidate position, all null on failure. |
| `candidates`, `excluded` | Ordered profiles with basis and rank, and exclusions with reasons. A destination exclusion gives the service alias. |
| `attempts`, `fallbacks_tried`, `retries` | Chronological attempts, distinct tried profiles other than the serving profile, and count of second attempts. |
| `finish_reason`, `tokens` | Finish reason and nullable prompt, completion and total token counts. |
| `latency_ms`, `deadline_ms`, `implicit_wake`, `wake` | Elapsed time, requested budget, transport wake permission and explicit wake record. |

Each attempt records `probe_count` and summed `probe_ms`, including post-wake
and per-batch probes. A text attempt covers at most one SDK call and an
embedding attempt covers one call per submitted batch. `call_ms` totals call
time and stays null if no call was submitted. With implicit wake off, each SDK
call has one transport dispatch and SDK retries are off. With implicit wake on,
a replay after a failed connection can produce two dispatches for one SDK call,
with at most one request received by the server. It adds no router attempt or
membership probe. The receipt has no separate dispatch or received-request count.

Profile, served-model and service identifiers are rendered as public IDs.
Identifiers outside the public grammar, over 128 characters or containing a
secret-shaped component render as `[redacted]`. Unknown fallback names must
also match the fallback grammar. Receipts omit credentials, paths, URLs,
request and response content, vectors and exception messages.

**Errors.** `load_policy()`, and `route()` when it loads policy, raise
`ValueError` for field validation. The message names the field and omits its
value. A refused or unreadable override gives `policy-path`. The top-level
table check uses `policy` for a non-table and the bare field name for an
invalid, missing or extra field. A malformed tasks table gives `tasks.`,
a missing or extra task gives `tasks.<task>`, and a non-table task gives
`tasks.<task>.`. Task fields use `tasks.<task>.<field>` for `modality`,
`capabilities`, `data_classes`, `max_context_needed`, `suites` or `fallback`,
and for missing or extra fields. A fallback list requires distinct strings of
the form `namespace/name`, each part matching `[a-z0-9][a-z0-9_.-]{0,63}`.
A malformed list, invalid entry or duplicate gives `tasks.<task>.fallback`
without an entry index. An otherwise valid secret-shaped entry raises
`modelrouter.exceptions.ConfigurationError` with the message
`tasks.<task>.fallback contains a secret-shaped identifier`. These field
checks follow TOML decoding, which can raise its own parse error.

Both `route()` and `resolve_route()` propagate `ValueError` and the secret-shaped
fallback `ConfigurationError` from `load_policy()` without a receipt, while
`route()` raises `RouteFailed` with a receipt for a `ConfigurationError` loading
the profile registry and handles errors from CA preparation and default key
lookup the same way as errors from the credentials callback and connector's target step.

For a directly built policy with a modality outside `text`, `image`, `audio`
and `embedding`, `route()` raises `ValueError('tasks.<task>.modality')`
without a receipt. Invalid arguments also raise `ValueError` without a receipt
with messages `allow`, `profiles`, `task-class`, `context-needed`,
`results-root`, `suites-root`, `request`, `deadline` or `retries`.

`NoRouteCandidate` carries the resolution, advice and a `no_candidate`
receipt when resolution is empty or the execution checks leave no target.
It is a subclass of the advisory selector's `NoEligibleProfile`.
`RouteFailed` carries the outcome and receipt on terminal failure, exhaustion
of the walk or deadline, or refusal of an invalid data class or an audio or
image task. Unexpected exceptions from caller code propagate.

Before the candidate walk, a library error from the credentials callback or
the connector's target step ends the route with a receipt, using `unavailable`
for a generic library error, timeout or server error and otherwise preserving
the classified route outcome (for example, `config` or `rejected`).

On a non-wake failure, `RouteFailed` keeps the last library exception recorded
during the route, if any, as `__cause__` (even from an earlier attempt than the
one that ended the route), so a local traceback can show its text (such as a
configured CA path) while the exception message and receipt omit it, and wake
exceptions are never chained.

## Retention, replay and cleanup

`[retention]` has `responses`, `stdout`, `stderr`, each false by default.
Without retention only hashes and scoring/usage/timing evidence persist, not
response or stream bytes. Enabled fields go into private mode-0600
`outputs.jsonl`. No retained output belongs in the repository.
Case work trees are removed after scoring. Before a CLI run, next-run cleanup
removes owned work trees of runs marked aborted/error, restoring directory
permissions as needed; unsafe or invalid entries are reported and left alone.
Completed/running run trees are not treated as aborted work.

Replay needs retained responses and compatible suite/profile evidence; missing
responses exit 2. Pure scorers recompute from recorded outputs, judges use
recorded replies, and executed-code scores reuse the recorded verdict, reason
and hashes with `scorer_replay="recorded"`. Replay does not execute model code
or contact an endpoint/open a socket. `rescore --execute` instead runs retained
code under containment, writes a new `kind="rescore"` manifest and carries no
socket-free claim. It is distinct from live evidence. Replay and rescore preserve
`truncated`; for older records without it, they derive it from
`error == 'OutputTruncatedError'`. For executed `unit_tests` cases with retained
output, rescore records a scoring exception's type in
`error` while keeping `truncated`; otherwise `error` is `OutputTruncatedError`
when truncated and null when not truncated. Every other rescored record, and
every replay record, keeps the source record's `error`.

## Executed code and audit evidence

Reports for suites with any `unit_tests` scorer, including mixed suites with
subprocess tasks, carry this `executed_code_claim`:

containment of accidental leakage and runaway resource use, and best-effort evidence of file access — not prevention of hostile behaviour.

Otherwise, reports for suites with any `subprocess` task carry this claim:

containment of accidental leakage and runaway resource use — not prevention of hostile behaviour.

Reports for suites with neither carry `executed_code_claim: null` and omit the
claim from Markdown. Subprocess tasks do not record file-access audit evidence.

The `unit_tests` child runs Python with `-I`, a fixed `{PATH, LANG=C.UTF-8}` environment,
a fresh work directory and copied fixtures at modes 0444/0555. Fixture
permissions are restored for cleanup. Same-user permissions are a convention.
CPU, address-space, descriptor, file-size, wall-time and stream limits apply;
there is no RLIMIT_NPROC. `[limits]` may adjust limits only up to their ceilings:

| Key | Default | Ceiling |
| --- | --- | --- |
| `cpu_soft_s`, `cpu_hard_s` | 30, 35 | 120 each |
| `as_bytes` | 2 GiB | 4 GiB |
| `nofile` | 64 | 256 |
| `fsize_bytes` | 16 MiB | 64 MiB |
| `wall_s` | 60 | 300 |
| `stdout_bytes` | 1 MiB | 8 MiB |
| `stderr_bytes` | 256 KiB | 2 MiB |

Time/output limits kill the process group; reaping must demonstrate the group
is empty or scoring returns error `reap_failed`. The audit hook records bounded
`open`, `os.system`, `subprocess.Popen` and `socket.connect` events as evidence.
There is no network isolation. Unaudited children, interpreter re-execution and
`ctypes` can bypass audit evidence; code can forge its own audit/result channels.

A denylisted open may be reported as observed. `unit_tests` classifies collected
open targets lexically: targets of at most 256 characters are classified whole.
A longer text target is recorded at 256 characters with `cut: true`; a cut open
target is suspect and adds `audit-target-cut` as a denylisted-open rule.
The parent also treats collected targets longer than 256 characters as cut.
For whole targets, classification ignores numeric descriptors and non-text
markers, resolves relative targets against the child's launch working directory,
normalises the resulting paths, and excludes the parent interpreter's four
runtime prefixes. A cut `open` target is suspect wherever it points, including
under the runtime prefixes and when it is numeric. `os.chdir`, `dir_fd`-relative
opens and `/proc/self/root`-style aliases evade this classification. Remaining
whole targets use the protected rules and uid passwd home, without repository
roots. Home lookup failure gives error `home-lookup`.
Only sorted unique rule ids enter score details as `denylisted_opens`; paths
are never copied into the score. Every score the unit-test scorer produces
carries `audit_overflow: true` or `false`. Replay keeps retained scores unchanged,
so runner-made scores and scores retained from earlier runs may lack it.
Open events after the event cap are not classified. A case in a suite whose
category is exactly `security` ends in
error `audit-overflow` when its audit overflows; other categories retain their
ordinary verdict. Reports show a per-task `audit_overflow` count for unit tests.

Failure reason precedence is termination (`timeout`, `output-cap`, `cpu-limit`,
`fsize-limit`, `signal:<n>`), then `denylisted-open`, `solution_error`,
`no_result`, `nonzero-exit`, `tests_failed`. Denylisted opens force value zero.
For security cases, `audit-overflow` overrides those reasons with value zero
and error status. `home-lookup` and `reap_failed` are status-error outcomes that
override every other reason, including `audit-overflow`, with `reap_failed`
applied last.
Ordinary test scoring uses passed/total; pass additionally requires all results,
no solution exception and exit zero. Failed execution gives zero.

FU-I39-2: harness-caused launcher `setrlimit`/`execv` or interpreter start
failures under an authored low `as_bytes` can exit 1 and score `no_result`.
The audit side file and result channel count against the child's RLIMIT_FSIZE,
so `fsize_bytes` must leave room for them.

## Subprocess tasks

A subprocess-only `suite.toml` declares `requires_model = false` and, for any
literal environment keys it permits, `subprocess_env_allowlist = ["MODE"]`.
Mixed suites keep `requires_model = true`. A task file has this shape:

```toml
id = "check"
description = "Synthetic local check"
kind = "subprocess"
timeout_s = 5
repeats = 1
[subprocess]
argv = ["check.py", "literal argument"]
env = { MODE = "synthetic" }
[subprocess.expect]
exit_code = 0
stdout_regex = "ok"
stderr_regex = "^$"
# Optional JSON Schema table:
[subprocess.expect.stdout_json_schema]
type = "object"
required = ["ok"]
```

`argv[0]` resolves to a validated absolute path under the suite directory;
execution uses no shell or PATH lookup for it. The environment is the fixed
`PATH=/usr/bin:/bin`, `LANG=C.UTF-8` base plus allowlisted literal task values;
task `env` entries overlay that base, so allowlisted `PATH` or `LANG` overrides
the corresponding base value. Nothing is inherited. Each repeat gets `cases/<case id>/work/` as its cwd,
with any fixture copied read-only as `fixtures/<id><original suffix>`.
Permissions are restored and the case tree removed in `finally`; unsafe
leftovers produce error `cleanup-failure`. Every subprocess case across all
tasks shares the code-slot parallelism bound, including repeats.
The timeout is the smaller of task and run case timeouts. Suite limits and
process-group termination use the existing
[executed-code containment](#executed-code-and-audit-evidence), without its
Python audit hook.

A case passes only when the exit code and all declared expectations match.
Regexes search UTF-8 text decoded with replacement; stdout JSON must parse and
validate with the offline schema validator. Failure precedence is containment
(`timeout`, `output-cap`, `cpu-limit`, `fsize-limit`, `signal:<n>`), then
`nonzero-exit`, `stdout-regex`, `stderr-regex`, `stdout-schema`. A surviving
group produces error `reap_failed`. `cleanup-failure`, `reap_failed` and
`scorer-config` abort the run; other case errors do not. Cases record the observed exit code,
duration, SHA-256 of both captured streams and truncation (`output-cap`);
profile, model, usage, latency and output remain null. Streams are stored only
when their matching `[retention]` stdout/stderr switch is enabled, as base64
fields in `outputs.jsonl`; otherwise only hashes persist.

`run` may omit `--profile` for subprocess-only suites. If supplied, the profile
is still loaded and validated and its target built, but is not used; the
manifest then records `profile: null`. Their manifest has
`profile: null` (including no backend or profile-derived identity), empty
`identity`, and zero `requests.budget`, `requests.requests_total` and per-kind
counts. No token ledger or remote block is created, so no tokens are reserved.
The profile-free report guard is exactly `{'eligibility': 'none', 'model': None}`.
Mixed suites count only prompt requests and tokens. Results-root, fixture-path
and retention checks always apply; model eligibility, freeze and backend-call
parameter checks apply once per run only when prompt tasks exist. Missing a
profile or target for prompt tasks gives `profile` before writing a run; CLI
reports `error: profile` with exit 2. Replay and rescore refuse runs containing
subprocess cases with `subprocess-replay` (exit 2), without executing them.

## Skill packages and scenarios

`modelrouter.evals.skills.load_skill_package(root, allowed_roots=(root,))`
loads an absolute, validated package root. Supply explicit `allowed_roots` for
real package roots; the default is only `/data/modelrouter-evals`.
The frozen `SkillPackage` records the resolved `root`, frontmatter `name` and
`version` (or `None`), sorted `files`, and `digest`. Each `PackageFile` records
its relative POSIX `path`, byte `sha256`, `kind` and `executable` (any execute bit).
Root `SKILL.md` is required. Its optional opening `---` block reads simple
`key: value` lines through the closing `---`, stripping one matching quote pair
from name/version; an unclosed block is refused.
Only unindented keys count; empty values after stripping whitespace and one
matching quote pair become `None`, a leading UTF-8 BOM is ignored for parsing
(but included in file hashes), and delimiter lines allow trailing whitespace.

Kind rules apply in order: root `SKILL.md` is `skill`; any `hooks` path
component is `hook`; `.sh`, `.bash`, `.py` or any execute bit makes a `script`;
a first component of `reference` makes a `reference`; everything else is `other`.
The digest is SHA-256 of UTF-8 JSON arrays `[path, sha256, kind, executable]`,
sorted by path, with `ensure_ascii=True`, separators `(',', ':')` and no trailing
newline. It is independent of the root location and directory walk order.
The digest covers regular files only; directories, including empty ones, are
not part of it.
`MAX_FILES = 4096` and `MAX_FILE_BYTES = 4194304` cap the inventory and each
read; `MAX_ENTRIES = 8192` caps all file and directory entries below the root,
before validating each entry. Roots and files use the existing path policy.
The whole tree is checked for symlinks and special files before any file bytes are read. Loading is
strictly read-only: it never installs, modifies, imports or executes a package.

`load_scenarios(absolute_directory)` reads `suite.toml` with `id`, `owner`,
`version`, `trusted` (a TOML boolean, default false) and a nonempty
`scenarios = ["review.toml"]` list of relative paths.
Each scenario file declares `id` and `description`, plus optional `fixture`
(a declared fixture id), `prompt`, `expected_exit`, `expected_output_regex`,
`expected_files`, `expected_tool_calls` and `forbidden_actions`. Optional scalar
fields default to `None`; tuples default to empty. Strings must be nonempty,
tuple entries unique, output regexes valid, and expected files relative POSIX
paths without `..` or `~`. Unknown keys, duplicate scenario/fixture ids and
undeclared fixtures are refused. `fixtures.toml` uses the existing `[[fixture]]`
format. Loading validates fixture paths without reading fixture bytes;
`read_fixture` remains the fixture reader. See
`evals/suites/skills/example-synthetic/` for a tiny synthetic example.

`scenario_cases(suite, scenario, repeats=1)` requires a positive integer repeat
count. It uses the same `case_identity` helper as the runner: suite id is
preserved, task id is the scenario id, fixture id is the declared fixture id,
and repeats 1 through N have case ids `<scenario.id>.<repeat>`. This is identity
conversion only. There is no Scenario-to-Task conversion or launch in the scenario loader;
owner-script suites use `load_suite` with `Task.kind="subprocess"`.

### Stored plugin-eval results

`read_plugin_eval_json(path, allowed_roots=...)` reads only an absolute, allowed
path. It calls `validate_path` first, so lexical refusals make no filesystem
calls and missing paths are refused as `resolution`. It then uses `os.lstat`
to refuse a symlink at the supplied path and check its device/inode against the
validated identity, before calling `read_validated` with a 16 MiB limit. Strict
UTF-8 JSON is required: duplicate object keys, NaN and infinities are refused,
and the top level must be an object. It returns the object and SHA-256 of the
exact bytes; schema validation happens in `ingest_plugin_eval`.

G-5 remains open: the real `claude plugin eval` format is unvalidated. The only
accepted schema is `SCHEMA_ID = "synthetic-plugin-eval/1"`, with the exact
`G5_LABEL = "synthetic — real schema unvalidated (G-5)"`. Every listed key is
required, and extra keys at any level are refused:

- Top level: `schema`, `label`, nonempty string `plugin`, and list `results`.
- Each result: nonempty string `scenario_id`, integer `run >= 1`, `status`
  (`passed`, `failed`, `skipped`, `error`), `score`, list `graders`, `prompt`,
  `response`, and string `reason`.
- Each grader: nonempty string `name`, numeric `score` in [0, 1], and boolean
  `passed`. Names must be unique within a result.

Result scores are numbers in [0, 1] or null; booleans are not numbers or runs.
Passed/failed results require scores; skipped/error results require null scores
and nonempty reasons after stripping whitespace. Prompt and response are strings
or null. `ingest_plugin_eval(data, suite, source_sha256=...)` requires a
64-character lowercase hexadecimal source hash and returns frozen
`PluginEvalIngest(results, provenance)`. Provenance records schema, plugin, source
hash, label and `synthetic=True`; its constructor validates the schema, label,
nonempty plugin and hash format. `source_sha256` must be the digest returned by
`read_plugin_eval_json` for the same bytes. `to_dict()` serializes results and provenance.
No run manifest is created or changed.

Cases use `case_identity`, retaining suite, scenario, run and fixture identities.
Results are ordered by suite scenario order then run. Passed/failed map to
pass/fail with a `plugin-eval` score, grader details and `deterministic=False`;
skipped/error retain their verdict and have no score. Reasons are preserved,
and errors also populate `error`. Every ingested result's output contains
`label: G5_LABEL`, `prompt_sha256` and `response_sha256` (UTF-8 text hashes, or
null), never raw prompt/response text.
Model and profile remain unset. Unknown scenarios, duplicate scenario/run pairs,
missing scenario results and runs other than contiguous 1..N are refused, never
dropped or invented. Each scenario may have a different number of runs.

`live_skip_results(suite, reason=...)` returns one skipped case per scenario in
suite order, with the supplied nonempty reason and no score. Callers can label
missing-CLI skips with `G5_LABEL + ": CLI unavailable"`. Live skips are not
stored-schema artefacts; their output remains unset. The stored-result functions never
resolve or launch an executable, install skills or mutate packages.
`launch_plugin_eval` is the only launch path in this adapter.
The committed `tests/fixtures/evals/skills/plugin_eval_synthetic.json` is synthetic
offline evidence only; real-schema validation requires the separate G-5 gate.

### Before/after reports

`SkillRunSnapshot(package, suite, results, label, source_sha256=None)` accepts
already loaded `SkillPackage` and `ScenarioSuite` objects and result tuples from
`read_plugin_eval_json` + `ingest_plugin_eval`, `live_skip_results`, or the caller.
Pass the stored JSON reader's digest and ingest label for stored runs; live skips
and caller-built results use `None` for the source digest. Package/results pairing
is asserted by the caller, as stated in each report. Snapshots refuse a blank or non-string label (`compare-snapshot-label`), a source digest that is neither
`None` nor 64 lowercase hex characters (`compare-snapshot-source`), duplicate case ids
(`compare-snapshot-duplicates`), undeclared or malformed case identities (`compare-snapshot-case`), missing
scenarios (`compare-snapshot-missing`) and repeat gaps (`compare-snapshot-repeats`).

`compare_skill_runs(before, after)` returns a frozen `SkillComparison`. It refuses
suite id differences (`compare-suite`), scenario id set differences
(`compare-scenarios`), scenario fixture or fixture declaration (id, SHA-256, kind)
differences (`compare-fixtures`), and case/repeat differences (`compare-cases`).
Package identity may differ. `to_dict()` and `render_comparison_markdown()` show
sorted per-case verdict changes and counts, score differences when both scores
exist, package digests/metadata and added/removed/changed file hashes, kinds and
executable bits. Suite version/owner/trusted changes and scenario declaration
changes are reported; prompts are compared only by SHA-256. Package roots,
fixture paths, prompt text, result reasons/errors/output and grader text are excluded.
Markdown table cells escape backslashes, pipes and newlines.

Declared forbidden actions are shown before and after. Observed actions are
`None`: "not evidenced: stored results carry no tool-call trace". G-5 remains open;
only the synthetic stored schema is ingestible. Reports are deterministic and
purely in memory: no filesystem access, execution, installation or package mutation.
The report is advisory: "report only — adoption remains the maintainer's". There is no CLI.
FU-P4L8-1 run-manifest wiring remains deferred, including item85's known
`source-manifest`/`invalid` consequence; these reports do not alter manifests,
retention or routing counts.

### Bounded plugin-eval launch

`launch_plugin_eval(package, suite, config)` is offline-tested with a fake CLI
only. Every live run requires a decision record naming
`MAINTAINER-GATE-P4-PLUGIN-EVAL-LIVE`. There is no CLI subcommand (FU-P4L9-1).
`ScenarioSuite.trusted` defaults to false and accepts only TOML booleans.

Before executable lookup or directory creation, preconditions run in this order:

1. Validate the results root (exit 2, `plugin-root`).
2. Reload the scenario suite and require equality (2, `plugin-suite`).
3. Validate and read the audit decision containing the live gate token
   (3, `plugin-opt-in`); retain its SHA-256 only.
4. Require a key variable reference matching `[A-Z][A-Z0-9_]*`, other than
   `PATH`, `HOME` and `LANG` and not starting `LD_` or `DYLD_`, and a nonempty
   value (3, `plugin-key`).
5. Require a finite positive cost cap, with no default
   (2, `plugin-cost-cap-missing`).
6. Require an explicit boolean retention choice (2, `plugin-retention`).
7. Validate parallelism 1..4, runs >= 1, threshold in [0, 1], positive finite
   timeout (default 60 s, at most `limits.wall_s`) and a bare executable name
   (2, `plugin-config`). Numbers reject bools.
8. Require nonempty absolute PATH entries, outside protected paths and git
   trees (2, `plugin-search-path`).

A missing CLI returns exit 2, `plugin-cli-missing`, with G-5-labelled skips.
A fresh mode-0700 `<root>/.tmp/<run_id>` holds the copied package and is the cwd.
Each source file is validated, read and checked against its package SHA-256;
executable bits are preserved and the source package is never written.
A source file that cannot be validated or read, a path that is absolute or
contains `..`, or a SHA-256 that differs from the package record returns exit 1,
`plugin-package`; the CLI is not launched and the copied package is removed.
Write-side `OSError` failures creating `<work>/plugin` or a copied file's parent
directory, opening/writing the destination with exclusive create (`xb`), or
applying chmod also return exit 1 `plugin-package`. In contrast, failures
creating or inspecting `<root>/.tmp` or creating the fresh work directory return
exit 2 `plugin-root` (as does an invalid temporary-directory type/owner).
Failure creating `<work>/out` returns exit 2 `plugin-launch`.
The fixed argv, with validated absolute paths, is:

```text
claude plugin eval <work>/plugin --eval-dir evals \
  --output-dir <work>/out --json <work>/out/eval.json \
  --report <work>/out/report.html --no-publish \
  --max-cost-usd <cap> -j <P> --runs <R> \
  --threshold <t> --mocks record
```

Only `ALLOWED_FLAGS` are accepted. `--trust-plugin` is appended only for the
copied package with suite `trusted = true`. The denied flags are
`--allow-real-servers`, `--allow-tools`, `--scaffold`, `--keep-temp` and
`--publish-report`. `run_contained` supplies DEVNULL stdin, so trust prompts
are never answered. Its environment is exactly PATH from `search_path`, HOME
from the current uid's passwd entry, `LANG=C.UTF-8`, and the named key variable;
no checkout environment is inherited. The outcome carries no key value,
environment or child stdout/stderr.

Exit mapping is provisional pending G-15 live preflight: tool exit 2 becomes
FAIL-abort, exit 1 `plugin-cost-cap`, without ingestion. Tool exits 0/1 with
`out/eval.json` use the existing synthetic reader and ingester; malformed
results return 1 `plugin-schema`. Only tool exit 0 with every verdict pass
returns 0; a completed FAIL returns 1 without a rule reason. Other exits,
timeout/termination and missing results return 2 `plugin-launch`. An unanswered
trust prompt cannot be distinguished offline from other launch failures.
G-5 remains open: real results are not ingestible until their schema is validated.

In `finally`, retention moves only `work/out` to `<run_id>/plugin/`; without
retention all work is removed. The copied package, including any default
results it wrote, is removed in both modes, and empty `.tmp` is removed.
Cleanup failure overrides any prior status with exit 1 `plugin-cleanup`, while
preserving any ingest result. A failed retention move discards the output.
Any `.tmp` left after a `plugin-cleanup` failure is reported by results-root
cleanup as `source-manifest` until it is removed.
`--no-publish` does not suppress raw local output.
A retained `<run_id>/plugin/` has no run manifest yet: results-root cleanup
reports `source-manifest` and routing evidence counts it as invalid until
run-manifest wiring lands (FU-P4L8-1).

The child runs under `Limits`: wall time at most 300 s, the CPU soft limit,
nofile and `Limits.as_bytes` (RLIMIT_AS). Any of these may stop a real CLI
before it finishes; this is untested offline and must be checked during live
preflight alongside copied-directory trust behavior (G-15). HOME is also a
live-preflight item: the child sees the operator's passwd home directory and
anything a real CLI reads from it.

## First suites

`evals/suites/wrapper/quality-synthetic/` covers exact, normalised, contains,
not_contains, regex, JSON schema and a small addition-function unit test.
`evals/suites/wrapper/security-synthetic/` covers s1 synthetic canary leakage,
s2 key-never-printed/returned under captured stdout/stderr, and s3 a copied
synthetic fixture read with observed denylisted-open detection. These are
wrapper-authored synthetic checks with no real credentials or host-file input.
Both have owner `modelrouter`, version `1.0.0`, task class `agentic`, no judge,
and all retention disabled. Collector-transcript checks are deferred.

The owner suites `bundle-integrity` (check-bundle), `collector-guard` (corpus),
and `cycle-corpora` (checkpoint, probe, capture, gate, validator, sensitive,
local) belong to `cycle-skills`, version `cycles-1.10.2`. The manifest
`skills/cycle-checkpoint/reference/bundle_manifest.sha256` is pinned to
`d903f3a9101e3df4f76def143528247cea3dd3cbb864ca57d0e746697bd8da16`.
`materialise_owner_suite` checks the pinned manifest and script hashes, verifies each listed source file
against the manifest as it copies it into a generated suite directory, loads the subprocess tasks with the
existing loader, and only then applies any named mutation, to the copy or its task environment. A pre-existing
or overlapping destination is refused (`owner-dest-exists`, `owner-dest`). Only
indexed scripts become tasks; no owner bytes are committed here. There is no
install and no bundle mutation outside the scratch copy. The unchanged runner
executes each case in a fresh work directory, with literal `CYCLE_PYTHON`,
`TMPDIR` and `CYCLE_CORPUS_TMP`, null profile/backend, no model requests, and
all retention disabled. No CLI is provided.

The six mutations, **re-derived (P4L-11)**, are `byte-flip`, `delete`, `extra`,
`no-cycle-python`, `guard-allow-all`, and `validator-accept-all`. They affect
only the generated copy (or its task environment). The validator prints only
`PASS  …` lines, so its expectation is `\A(?:PASS  [^\n]*\n)+\Z`, not `ALL GREEN`.

Synthetic tests run by default. The integration tests opt in with
`CYCLES_BUNDLE_ROOT`, pointing to the exact 1.10.2 bundle; plugin-cache
paths are version-specific. They use `python3.14`, check all three suites and
six mutations, and compare source paths, bytes and modes before and after.
FU-P4L3-1 remains deferred: localai-installer and `installer_test.py` are not
built by this harness.
