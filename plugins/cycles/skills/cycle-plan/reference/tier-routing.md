# Tier routing at launch

## Binding and preflight

Resolve the profile row, read-policy permission and six frozen bindings under
[hub-context.md](hub-context.md). If `CYCLE_ROUTER` is empty, skip routing entirely.
Follow the status and resume procedure in [plan preflight](preflight.md) or
[implementation preflight](../../cycle-implement/reference/preflight.md).
In cycle-review at every tier, apply that same procedure after set creation
or validated resume: write `$S/repos.tsv` and ledger its hash as in
[hub-context.md](hub-context.md) ("Resolve once", step 4) before the status
call, which precedes the first source lookup or evidence batch (04, 24–26).
At set creation, before status, append `route session worktree: <absolute path|none>`
and both route policy lines once with `checkpoint.sh ledger`. A resumed preflight
never repeats them. A second `route policy read-policy:` line is a ledger fault.
It holds each cross-set pair whose `route-authors` line follows it. For review
use the frozen fix worktree when
the PR is in the session repository, otherwise `none`. Status requires `state.md` and
`repos.tsv`. It checks state-store disjointness from the set, hub, mapped
repositories and fixed implementation/review worktree roots. A profile-path
review fix worktree is unchecked.
The R-PROFILE cases pin the reference reading of the hub-context.md grammar
in `fixtures/route/profile_row.py`, not the supervisor's resolution.

If the first preflight does not yield `status/ok`, the summary lists the set
as unshadowed, and its launches owe nothing. If a set with `status/ok` gets
`status/unavailable` on resume (for example, after a policy copy changes),
ledger that line under a fresh ID and record the reason in `state.md`. Skip further tier-routing calls (shadow `explain` or `status`) and keep every role pinned.
Explicit-run calls follow the independent `check/ok` and launch contract in codex-invocation.md. Subsequent launches
carry no ROUTE line. The summary holds attributable pairs and lists
unattributed launches.

## Requests

S0 sends only selection metadata with the workspace's approved shadow
`class=`. Explain sends no prompt, brief or source content. Read `shadow`
as chain-order evidence and `selected` as current eligibility under the
receipt's selectors. Real content requires a separate grant. S0 runs no
dispatch, completion, probe, local or wake request, cooldown or approval write.

Each row uses its name as the role and `agent` as the shape. A dash in the
effort column omits `--effort`. In the offer column, H is `--harness`, HO is
`--harness --harness-only`, and "exclude" supplies `--exclude-runner`.
Pins below give the defaults for the actual launch.

With one row ID per line and the `(shadow-only)` label on the shadow-only row,
`tier_route.sh rows` prints the row IDs in this order:

```text
extract
source-reader
evidence
synth
plan-helper
plan-worker
plan-excluded
docs-restricted
docs-eligible
docs-excluded
impl-worker
impl-primary
plan-drafter
plan-review
review-fable
review-opus
review-sonnet
pr-review
plan-review-d (shadow-only)
```

| Row | Tier | Sandbox | Effort | Gate | Offer | Default pin (runner/model/effort) |
|---|---|---|---|---|---|---|
| extract | synthesise-mid | read-only | medium | — | — | codex/gpt-6.2-sol/medium |
| source-reader | extract-cheap | read-only | — | — | H | claude/claude-haiku-5-5/low |
| evidence | extract-cheap | read-only | medium | — | H | claude/claude-haiku-5-5/medium |
| synth | synthesise-mid | read-only | — | — | — | codex/gpt-6.2-sol/medium |
| plan-helper | synthesise-mid | read-only | high | — | exclude claude | codex/gpt-6.2-sol/high |
| plan-worker | synthesise-mid | read-only | high | — | H | claude/claude-sonnet-5-6/high |
| plan-excluded | synthesise-mid | read-only | high | — | H, exclude codex | claude/claude-sonnet-5-6/high |
| docs-restricted | synthesise-mid | workspace-write | medium | — | — | codex/gpt-6.2-sol/medium |
| docs-eligible | synthesise-mid | workspace-write | — | — | HO | codex/gpt-6.2-sol/medium |
| docs-excluded | synthesise-mid | workspace-write | — | — | HO, exclude codex | claude/claude-sonnet-5-6/high |
| impl-worker | synthesise-mid | workspace-write | — | — | HO | claude/claude-sonnet-5-6/high |
| impl-primary | implement-agentic | workspace-write | — | — | — | codex/gpt-6.3-astra/medium |
| plan-drafter | design-frontier | read-only | — | — | HO, exclude codex | claude/claude-fable-5-2/high |
| plan-review | review-frontier | read-only | — | plan-review | — | codex/gpt-6.3-astra/high |
| review-fable | review-frontier | read-only | — | implementation-review | H | claude/claude-fable-5-2/high |
| review-opus | review-frontier | read-only | — | implementation-review | H | claude/claude-opus-5-6/high |
| review-sonnet | synthesise-mid | read-only | high | routine-review | H | claude/claude-sonnet-5-6/high |
| pr-review | synthesise-mid | read-only | high | routine-review | — | codex/gpt-6.2-sol/high |
| plan-review-d (shadow-only) | review-frontier | read-only | — | plan-review | — | codex/gpt-6.3-astra/high |

Packaged Claude slots include the Opus fallback behind Fable in design-frontier.

| Tier | Packaged destination |
|---|---|
| synthesise-mid | claude/claude-sonnet-5-6/high |
| implement-agentic | claude/claude-sonnet-5-6/high |
| review-frontier | claude/claude-opus-5-6/high |
| design-frontier | claude/claude-opus-5-6/high |

Pass the launched worker's frozen pin. Above the default pin effort, the
wrapper sends the commissioned effort as both `--effort` and `--pinned-effort`
and excludes Codex for a Claude pin. `codex=` raises the Astra implementer.
`primary=xhigh|max` raises selected Claude drafting workers and
`reviewer=xhigh|max` raises selected Claude reviewers. Sol plan assembly and
PR review stay at high. If the chain cannot supply the effort, the shadow
result is `none` and the launch keeps its commissioned effort (pinned-effort).
With `helper=off`, skip helper launches and use the excluded row for the
worker actually launched, regardless of Sol availability.

## Wrapper and ledger

```text
tier_route.sh rows
tier_route.sh status <S> <id>
tier_route.sh explain <S> <id> --row <row> --pin <runner>/<model>/<effort> [--author-family <f> ... | --no-family]
```

Use `"$PLAN_REF/tier_route.sh" status "$S" preflight_route` at first shadow
preflight. Outside shadow mode or for a set under `spec-cycle`, status and explain exit 99 silently without calling the router or creating files. IDs must match
`[A-Za-z0-9][A-Za-z0-9_-]{0,39}` and contain none of `_route_`, `_renv_`,
`_rerr_`. A bad ID, missing set files at status, or invalid explain arguments
or existing explain targets give exit 2 before a router call. A gated row
requires a family option. With `--no-family` it prints `nofamily` without
calling the router or writing a file.

Each skill's `allowed-tools` grant matches the command text literally. Only the
expanded absolute path in its own `$PLAN_REF` spelling plus arguments matches:
`<skills>/cycle-implement/../cycle-plan/reference/tier_route.sh` for implement,
`<skills>/cycle-review/../cycle-plan/reference/tier_route.sh` for review, or
`<skills>/cycle-plan/reference/tier_route.sh` for plan. `..` is not normalised.
`"$PLAN_REF/..."` falls outside the grant because the variable cannot be checked
before execution. A `VAR=value` prefix also falls outside it. Chains with `;` or
`&&` are checked part by part and run without approval only if every part is
permitted. These grants exclude `export`, so `export ...; <path> ...` needs
approval. Outside the grant, the session's permission mode prompts or denies the
call under `claude -p`. The supervisor exports the bindings in the calling
command (hub-context.md, "Resolve once", step 5), so its normal call follows
that mode. A denied status prints no line, so preflight marks the set
unavailable.

The wrapper uses the frozen timeout and state store. An override reaches the
child through the checked copy's descriptor. The router floor is <!-- router:floor -->0.26.0 or later. Tier routing also accepts exactly <!-- router:tier-legacy -->0.22.1 and 0.22.2.
Status checks the version and requires the explain envelope to have integer `schema_version` 1. It
saves the receipt version and policy in
`$S/route_status.json`. Explain names `$S` as artifact root. For each ID and
row the receipt is `$S/<id>_route_<row>.json`, stdout is
`$S/<id>_renv_<row>.json` and stderr is `$S/<id>_rerr_<row>.log` (64 KiB
maximum with a truncation marker). Explain checks the envelope's receipt
SHA-256 and compares receipt version and policy with the saved preflight.

Append each printed line verbatim with `checkpoint.sh ledger` (under 160 bytes).

```text
ROUTE <id> status/<ok|unavailable> exit=<n|-> ms=<n|?> ver=<X.Y.Z[aN|bN|rcN]|-> pol=<12hex|->
ROUTE <id> <row>/<agree|differ|none|drift|refused|error|timeout|nofamily> exit=<n|-> ms=<n|?> would=<runner/model/effort|long|-> sha=<12hex|->
```

`agree` and `differ` report `shadow.agrees`; `none` means null
`would_select`. A version or policy mismatch gives `drift`, a nonzero router
exit with a readable envelope gives `refused`, invalid evidence or a failed
binding gives `error`, and expiry gives `timeout`. Each verdict exits 0.
`pol` and `sha` abbreviate the policy and receipt SHA-256 to 12 hex digits.
`would=long` stands for a selection over 40 characters, non-ASCII,
unprintable or containing two consecutive left braces, and also protects the
whole-line length bound. Read the actual selection from the receipt.

## Launch sites

Freeze and ledger the prompt or brief. For each required row run
`"$PLAN_REF/tier_route.sh" explain "$S" "$ID" --row "$row" --pin "$pin"`
and ledger its ROUTE line. Issue the existing pinned launch regardless of the
shadow verdict, then record `launched`. Call once per attempt ID and row.
A fresh ID gets its own calls, including content-gap and timeout retries.
A launch through `run` keeps the `launched` ledger line, the `<id>_exit` exit file and the `<id>_stdout.log` log.

| Site | Launch | Shadow row or exclusion |
|---|---|---|
| 01–03 | Helper extraction, synthesis and retries | `extract` for facts, `synth` for synthesis, both Sol `medium` |
| 04 | Every actual source-reader launch, including small lookups | `source-reader` |
| 05 | Cost or recommendation second opinion | `synth` |
| 06, 15, 34 | CLI validation | Excluded (separate proving run) |
| 07, 16, 17 | Synthetic read/write probes | Excluded (probe ID and workdir) |
| 08, 12 | Plan design and revision | `plan-drafter` |
| 09, 13 | Sol plan assembly and revision | `plan-helper` |
| 10, 14 | Claude plan assembly and revision | `plan-excluded` under `helper=off`, otherwise `plan-worker` after recorded Codex unavailability |
| 11 | Plan review | `plan-review`, plus shadow-only `plan-review-d` after a drafter launch |
| 18, 29 | Astra implementation or PR fix | `impl-primary` |
| 19, 30 | Sol documentation item or fix | `docs-restricted`, also `docs-eligible` in the recorded session worktree |
| 20, 31 | Claude documentation item or fix | `docs-excluded` under `helper=off` or for recorded Sol unsuitability, otherwise `impl-worker` after recorded Sol unavailability |
| 21–23 | Item review and phase bug check | Launched `review-sonnet`, `review-opus` or `review-fable` |
| 24, 26 | Sol evidence batch or retry | `extract` at `codex/gpt-6.2-sol/medium` |
| 25 | Claude evidence collector | `evidence` |
| 27, 32 | Sol PR or fix-delta review | `pr-review` |
| 28, 33 | Claude PR or fix-delta review | Launched `review-*` row |
| — | Supervisor session or local-lane call | Excluded (orchestration or local inference) |
| — | cycle-docs claim check (`doc-verifier`) | Excluded (no set or ledger) |

Apply the existing prelaunch hold at 31 first. A round held before dispatch has
neither a launch nor a shadow call. Count actual launches independently from ROUTE
lines using the Claude AGENT entry or the Codex run's `launched` entry or exit file
with its stdout banner. Match the receipt pin to the Codex banner. A missing
session-worktree record incurs both documentation rows for coverage. An
explicit `none` has no matching workdir.

## Review authors

Freeze the unit and write its evidence before the shadow call. Supply each
family once with `--author-family`. The supervisor's filing adds no author.

| Site | Unit and expected authors | Families supplied | Expected shadow |
|---|---|---|---|
| 11, plan | Snapshot, all prior applications | All for plan-review, applied drafters only for plan-review-d | Mixed: none, design: agree. Claude assembly: agree |
| 21, 22, item or closure | Frozen patch, latest preceding item worker and its producing predecessors | All | Codex: agree or X3. Claude: X4 |
| 23, phase | Committed patches of the items listed in the phase assessment | All | As for item review. Mixed: none |
| 21, 32, 33, delta | Applied fix in the reviewing set | Fix worker | As for item review. Sol PR review of Codex work: X5 |
| 27, 28, refreshed 32, 33 | Full snapshot, every item and fix in its range record | All | Codex-authored Sol PR review: X5. Mixed: none |
| 28, foreign or hand-authored | Full snapshot without a reconciled record | No family | nofamily |

Use the launched Claude reviewer for item, phase and PR checks. The base,
Opus and Sonnet agents owe review-fable, review-opus and review-sonnet,
respectively. Sol PR review owes pr-review. Each Astra plan review owes
plan-review. It also owes plan-review-d if a drafter previously launched.
Otherwise record and report that the launch has no design-only comparison.
That comparison counts in the summary and supports no Accept.

A launch ID identifies exactly one ledger launch line. Use `<attempt>/<agent>`
for AGENT (anthropic) and `<attempt>/codex` for `launched <id>` (openai).
Only the ledger launch line establishes Codex authorship. An exit file from
`run` without its launch line holds any pair whose expected authors need that run.
In a set with routing bindings, ledger `launched <id>` in the codex-invocation.md
form for every Codex launch counted here, even on immediate completion.

Before each gated call, freeze a regular author file at
`$S/<attempt-id>_authors_<row-id>.txt`. Write one entry per line:

```text
<source set absolute path> <source state.md sha256|-> <launch-id> <family>
```

Use a dash for the calling set and name it by its resolved absolute path,
with symlinks resolved as in `summary`. Include exactly the producing launches,
without duplicates. Ledger the SHA-256 of the file. With empty or missing
evidence, ledger none and use `--no-family`. The nofamily verdict holds
the group. Each ledger line below must fit in 160 bytes.

```text
route-authors <attempt-id> <row-id> sha=<64hex>
route-authors <attempt-id> <row-id> none
applied <draft-id> launch=<launch-id> sha=<64hex>
item<k>a<a> changeset sha256 <64hex>
route-void item<k>a<a>
route-patch item<k>a<a> sha=<64hex>
item<k> commit <40hex>
fix<r>a<a> changeset sha256 <64hex>
fix<r>a<a> patch-applied sha256 <64hex>
route-scope <attempt-id> full <base40>..<head40>
route-scope <attempt-id> delta <fix-id>
route-record snapshot<n> range <base40>..<head40>
route-record snapshot<n> set <absolute implementation-set path>
route-record snapshot<n> state <64hex>
route-record snapshot<n> item item<k> <commit40>
route-record snapshot<n> fix fix<r>a<a> <commit40>
```

A `full` call takes the record lines keyed by its own snapshot, whose range
must equal its scope.

Each application names the launch that wrote the stripped staged file and
its SHA-256. Use the launch attempt's `_design.md` for design and
`_document.md` for Sol or Claude assembly. Ledger the assembler and each
applied design, including reused designs under the successful draft ID.
Retain all prior applications. Unapplied outputs contribute no author.

For an item, keep the reviewed attempt's worker and all earlier workers
after the last voided attempt. In a set with routing bindings, ledger
`route-void item<k>a<a>` when the attempt is voided and the item's worktree
recreated, before its next launch. A void line written after that launch does
not apply to that attempt's patch, whose authors keep the voided worker. A
later attempt of the item still honours it. At
step 2.5 ledger the frozen
patch hash.
Before each commit ledger the applied patch's attempt and frozen hash.
Only unrelated lines may intervene between that marker and the commit.
Restoration names the reviewed patch and excludes discarded later rework.
For a phase, read the frozen `phase<p>_assessment.md`. A table row lists an
item if its trimmed first cell is exactly `item<k>` and the row names that
item's `item<k>_assessment.md` or `item<k>a<a>_assessment.md`. A `- ` bullet
lists the item if its first token is a path ending in that assessment filename.
Take the listed item's committed patch. An item with no commit line adds no
author. Multiple commit lines for one listed item are a fault.

At PR framing reconcile the whole range, including record-only commits.
Write one set and state line, one item line per implementation commit and
one fix line per reviewing-set fix. A refreshed snapshot gets its own
record. Use the reviewing attempt's own scope, ledgered before its author
line. For delta, require the named Codex or implementation-worker launch
and matching freeze and application hashes in this set before review.
The launch is `launched fix<r>a<a>` or an AGENT entry for that ID and
implementation-worker.
For full, the routed review's attempt ID is `snapshot<n>a<a>`: use it for
the reviewer's `explain` call and launch evidence, and fill the brief's
coordinate line in the form below before freeze. Match the record range
to the first coordinate line in `snapshot<n>/briefa<a>.md` for that
attempt:

```text
- Frozen head, target and merge-base SHAs: head=<40hex> target=<40hex> merge-base=<40hex>
```

The range runs from merge-base to head. Read the brief, author file,
phase index and staged files without following symlinks. For a cross-set
entry first require its source to equal the range record's set. Reject
empty, dot or dot-dot components in the complete state.md path. Require
it below the reviewing set's frozen scratch root. Use CYCLE_SCRATCH_ROOT,
CYCLE_HUB_ROOT and READ_POLICY from its hub_context.md Bindings block.
Open the policy by a no-follow walk from its frozen root, verify its hash
against the ledger's read-policy digest and apply the hub-context.md table
grammar to the complete path. Only after these checks open state.md by a
no-follow walk from the scratch root. Its SHA-256 must equal both the
entry and record digests. Apply the same checks when framing the record.
A missing binding, unreadable policy or policy hash mismatch fails closed.

## Summary

`tier_route.sh summary <set-dir> [<set-dir>...]` emits a Markdown report on
stdout. The commissioned supervisor captures it in an audit record. The
command writes no files and omits the approvals digest. A report exits 0
for every group result. Invalid arguments, a failure to resolve a set or
read its state, or two arguments resolving to the same directory (including
through a symlink) give exit 2 with no report.

Only sets whose first status line is `status/ok` owe evidence. The report
lists the others as unshadowed. For each actual launch in a shadowed set,
use the launch evidence and rows under "Launch sites" above. Each required
row owes one receipt for that set and attempt. The first ROUTE line for the
attempt and row supplies its verdict. For a worker with two alternative
rows, the matching ROUTE line identifies the row. Conflicting alternatives
fault both pairs. For a read-only Sol `medium` launch, consider only the
same attempt's ledgered `extract` and `synth` rows. If neither appears, count one
`unattributed` launch and leave both groups unchanged. If both appear, add one
faulted pair per group with `conflicting ROUTE rows`, holding both groups.
A single row adds one pair for normal checks. Either attributed case adds zero
unattributed launches.

An unreadable launch class matches no excluded or
mapped class under "Launch sites". This includes a Codex launch whose
stdout banner cannot be read or lacks model, workdir or reasoning effort,
or a model, sandbox and effort combination with no row, such as Sol
read-only at `high` when the set's `Cycle:` line gives neither a plan nor a
review cycle. An unreadable launch class faults any rows carried by its
ROUTE lines. A launch with no attributable row is listed and counted as
`unattributed`. Synthetic probes and local-lane calls owe no launch evidence. In every set,
the summary excludes attempts by name, namely `preflight<n>` probes and
historical CLI-check IDs from sets created before the 0.24.1 drop
(`clicheck<n>`, `clicheck<n>a`, or `clicheck<n>b`, with an optional
`_screen<m>` suffix on the `a` and `b` forms).

Each evidence group uses the row and the full 64-hex preflight policy digest
from `route_status.json`, matching the status line's `pol` prefix. A missing
or inconsistent digest gives `unknown` and faults the pairs. Receipts under
another digest never add to the group. Receipts from any accepted router version
(at or above the floor, or an exact tier legacy version)
under the same digest count toward one group. This includes a historical Luna `extract`
receipt and a current Sol `extract` receipt: both count toward the same group. Take the versions from the
group's `versions:` line in the summary, which covers counted receipts only. In the
Accept row's Router version cell, list each distinct version once in numeric release order,
then by phase (a < b < rc < release) and numeric serial, separated by commas (for example, `0.22.1, 0.22.2`).
A probe-map fault occurs when
`probes.tsv` exists in the set but is not a readable regular file. The
report adds a `Preflight fault` line, no probe workdir is excluded and
every pair in the set faults. A qualifying pair has no launch or
probe-map fault and meets all of these conditions:

- Its ROUTE verdict is `agree`, `differ` or `none`. The exact receipt and
  envelope files named under "Wrapper and ledger" are readable regular
  files, opened without following a final symlink. The receipt SHA-256
  begins with the line's `sha` and equals the envelope's `receipt_sha256`.
  The summary rechecks that the retained envelope is a JSON object whose
  `schema_version` is the integer `1`. A string, other integer, boolean
  or missing value faults the pair with `invalid envelope`.
- The receipt has schema version 2, kind `tier-route`, mode `explain`, the
  owed role, an accepted router version and the preflight's `policy.sha256`.
  Its pinned model and effort match the Codex banner when available. Its
  fields must be readable for classification and the selection checks.
- Its `route_id` is 32 lowercase hex digits. The earliest pair in argument
  and ledger order keeps the ID even if another check faults that pair.
  Later copies cannot qualify, even when their receipt bytes differ.

For historical sets, the receipt and retained envelope must agree on a
Luna-first `extract-cheap` chain under the frozen policy digest. The accepted
pre-0.27 router version must match both the status file and the ledger.
Judge a ledgered `extract` with a matching read-only `codex/gpt-6-luna/low`
banner and receipt under the original low default with omitted effort.
Under those same bindings only, a Haiku low `source-reader` whose shadow
selected `codex/gpt-6-luna` retains X2, including its named effort rule.
Current named differences are X1 and X3–X8.

For each gated row, check the unique author line, file hash, expected launch
set and launch families against the receipt's `author_families`, a list of
distinct families compared as a set. An author fault leaves the pair without
a qualifying receipt at check 1.

Take the first failing result in order, or `complete` if all five pass.

| Order | Check on the group | Source | Result when it fails |
|---|---|---|---|
| 1 | Every owed pair has a qualifying receipt | Launch evidence, preflight, ROUTE line, receipt and envelope | `hold` |
| 2 | Every disagreement is a named difference (as applicable to that row and policy) or a named result | Row, `shadow.agrees`, `shadow.differs`, `shadow.would_select` and receipt selectors | `hold` (unnamed difference) |
| 3 | Both non-null selections stay within the request and the documentation form matches | Row, pin, sandbox, `selected`, `shadow.would_select`, selectors and skips | `hold` (selection outside the row) |
| 4 | At least three qualifying receipts with distinct `route_id` from at least two sets | Group receipt and set counts | `short` |
| 5 | All qualifying receipts agree | Classification | `ruling` (each named difference or result is listed for the approver) |

The named result `pinned-effort` records a null shadow selection with a
requested effort above the row's default pin effort. The expected `none`
for mixed authors is a named result at check 5.

For check 3 use the row's sandbox and derive effort and offer from the pin
as under "Requests". Use the requested effort, or the pin effort if effort
is omitted. Only in the omitted case may a named difference that
includes effort account for a different selection effort. A raised Claude
pin adds a Codex exclusion when the offer has no runner exclusion. Harness
launches require a harness offer, harness-only excludes the Claude CLI, and
neither selection may use an excluded runner. Check the documentation forms:

- For this release X5 on `pr-review` and X6 on `impl-primary` recognise
  exactly `claude/claude-sonnet-5-6` and `claude/claude-sonnet-5-5`.
- This release requires a `docs-restricted` skip for either of those destinations with reason
  `constraint: effort unsupported`.
- `docs-eligible` requires top-level `harness_only` true.
- `docs-excluded` requires top-level `harness_only` true, `exclude_runner`
  equal to `codex` and the `codex/gpt-6.2-sol` skip with reason
  `availability: runner excluded`.

Each group prints its qualifying receipt count and the number of sets those
receipts come from. The `versions:` line lists each distinct counted version
once in ascending order. Each set that supplied counted receipts gets one
`contributing set` line, in `## Sets` order. Indented lines identify each
pair fault, each difference or named result (including its receipt's full
SHA-256), and each selection outside the row, as applicable:

```text
- <row> <policy-digest> <result> receipts=<n> sets=<n>
  - versions: <comma-separated versions or none>
  - contributing set: <resolved set path>
  - <set>/<attempt>/<launch-name>: <fault>
  - <classification or unnamed difference>: <receipt-path> sha256=<digest>
  - <receipt-path>: selection outside the row
```

The four group results sum to `groups`. The final line is:

```text
ROUTE-SUMMARY groups=<n> complete=<n> hold=<n> ruling=<n> short=<n> unattributed=<n>
```

## Accept record

No count is a decision. The approver records Accept, Hold or Rollback in
`.claude/cycle/tier-routing-accepts.md`, with a row ID on every decision.
Copy the full policy digest that keys the accepted evidence group, as in
this illustrative entry:

```text
| Row | Decision | Date | Policy digest | Router version | Evidence (summary path, sha256) | Differences accepted | Ruling |
| extract | Accept | 2026-12-.. | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | 0.22.2 | docs/audits/…, <sha256> | — | <the approver's words, or the addendum that carries them> |
```

Only the approver's written ruling changes the history. Append later
decisions for the same row. An Accept covers the row's default effort unless
the ruling names another. From S1, the profile's `accepts=` names the record
relative to the root, Step 0 hashes it into the ledger, and
`CYCLE_ROUTER_ACCEPTED=` freezes the accepted IDs.

The form admits no plan-review-d entry. Such an entry is a record fault.
It never enters CYCLE_ROUTER_ACCEPTED and enables neither plan-review nor
any dispatch. Live plan review requires its own Accept.

## Later stages

Workspace activation (G-S0) precedes shadow evidence collection. Each live
stage needs a separate commission, per-role decisions and the preceding
stage's stability. Each stage's own commission and plan supply its dispatch gates.

- S1 originally pinned Luna for extraction. 2.5.0 pins Sol `medium`.
  Both Claude rows stay held
  until the commission establishes a decision-only form for them.
- S2 covers synthesis and restricted documentation. The plan assembly pair
  stays pinned together pending a ruling on switching both producers.
- S3 covers implementation and fallback-eligible documentation. Before any
  Sonnet fallback launch, verify a qualifying Sol skip, a failed Sol start or
  recorded unsuitability with the exclusion and matching workdir on the
  receipt. Without that evidence, abandon the decision and return the item
  to the supervisor without launching a worker.
- S4 covers design under the registered agent's model and effort.
- S5 covers review after parity and the applicable per-role decisions.

In a claimed set, a writer requires the current owner session. A single `CLAIM refused` line exits 4. A single `CLAIM busy` line exits 5. An invalid claim timing setting prints `FAIL` and exits 1.
