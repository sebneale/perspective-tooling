# Token economy with the same acceptance bar

Read once at framing, then only the section relevant to a concrete problem.
The model routing and acceptance gates live in the cycle skills. These rules
reduce repeated work, not the evidence or reasoning needed for correctness.

## Spend tokens where judgment is needed

Use rounds.sh facts for counts, file lists and capture citations in item and PR assessments and fix briefs ([throughput.md](../../cycle-implement/reference/throughput.md#generated-facts)). Use scripts for hashes, extraction and prescribed checks. Group
related lookups or edits into one bounded assignment when they share inputs.
Skip a helper when briefing and checking it would exceed doing the task.
Default Astra implementation to `medium`; keep Claude authors/reviewers and Astra plan
review at `high`. Route evidence batches, settled documentation authoring,
settled plan assembly and eligible routine PR review to the Codex lane,
routine documentation review to a Sonnet worker and every other item review
to an Opus worker under [worker-routing.md](worker-routing.md), leaving
Fable the design sections, the one phase bug check (D-FIR-3) and complex PR
reviews that need it (D-FIR-1, 2026-10-06; D-MIX-1..4,
2026-09-21; D-G6-1..4, 2026-09-23: the all-models Claude allowance is the
binding budget and Fable draws on it, so every Opus/Sonnet call moved to
Codex is headroom Fable can use). Higher efforts require an explicit request for that role.
Sol uses `medium` for extraction and synthesis; a missing proof or design question
returns to the owning role instead of triggering a chain of cheap retries.
Every Codex role runs on the Fast service tier (Luna and Sol D-G6-6, Astra
D-AF-1, time-boxed), and `helper-read` runs in
the foreground (D-G6-7): a minute-long read costs one blocking tool call
instead of a Monitor arm, a completion turn and, in cycle-implement, a
checkpoint.

Under worker-routing.md, use `source-reader` (Haiku `low`) for suitable
small supervisor lookups; extraction when Codex is unavailable. Sol `medium` handles
batch extraction and synthesis. Freeze the brief
before broad reading, with questions, mandatory sources, coverage requirements,
read scope and protected-data exclusions. Keep prompts under 100K tokens
without losing requested coverage. Exclusions bind even to tracked files:
never open a denied path; report it instead. Before writing the brief, read
"Bounded source lookup" in
[worker-routing.md](worker-routing.md#bounded-source-lookup) and apply it in
full. It is the supervisor's copy of the rules for clean search roots, negated
`glob` filters, rewritten exclusion globs and Grep in place of Glob; the agent
definitions carry their own copies, so change them together. The agent's
rewrite of the brief's exclusions and its search refusals override the brief.
Record observed model/effort and
require anchored facts, searched/read coverage and unresolved items. The
supervisor independently opens decisive anchors; this evidence is never
verification, authorship or review.

## Retrieve once, keep evidence reachable

Use file-name search, then symbol/text search, then bounded reads; a search
miss is not proof of absence until the relevant scope is covered. Summaries
carry source paths, locations and versions/hashes, all required criteria,
open questions, contradictory evidence and failures. Important constraints
are copied exactly. Do not truncate away a failure or drop requirements to
meet a line budget. The supervisor and reviewer open decisive anchors and
the complete review object; they need not repeat the helper's broad scan.

Use [stops.md](../../cycle-checkpoint/reference/stops.md) to capture long command output. Keep raw test output in its evidence file and return command, working directory,
exit code, tested source identity, counts and relevant failure excerpts.
Preserve the test command's exit status when redirecting/filtering; a
successful grep/tail is not a successful test. Opus's acceptance checks stay
independent of the implementer's report. After a supervisor check passes,
reuse it only while the tested source/dependencies, environment and command
are unchanged, and where the governing plan permits reuse. Changed inputs,
failures, uncertainty or a required phase check justify another run.

## Keep handoffs small and cache use honest

Use stable role instructions and tool definitions, then changing task data.
Keep tool/MCP surfaces minimal and avoid unnecessary model/effort changes
within one role. Do not copy the supervisor transcript into workers or turn
off standing policy discovery for a smaller prompt. Independent review uses
a fresh context with the raw object and evidence, not the implementer's
reasoning history. Rework keeps the worktree, sends only defects plus binding
constraints, and does not regenerate unchanged documents or code.

Provider caching depends on matching prefixes and eligible cache boundaries;
identical-looking prompt files alone do not prove a hit. The CLI controls its
API payload, so do not add guessed API cache/compaction flags. Use available
cache metrics. Caching reduces billed input/latency, not context size or the
need for evidence. No padding or extra model calls solely to manufacture a
cache hit. The 55-minute heartbeat (D-MIX-5) is only the commissioned progress
cadence; do not shorten it or assume it guarantees a warm cache under every
subscription/provider setting. Every heartbeat is a full-context supervisor
turn: on a multi-hour Codex run the cadence, not the model, is the cost.

## One cycle per session, few stops per cycle

Chained cycles in one session were the dominant cost on 2026-09-17/18 (83%
of usage from 8h+ sessions, 22% at >150k context); on 2026-09-20/21 sessions
of 8h+ were still 47% and subagent-heavy sessions 69%, with the review loop
(plans and PR reviews converging in three to five rounds against a cap of
two) adding a stop, hand-off and re-entry per extra round. The caps are now
five plan rounds, four implementation cross-review rounds and four PR fix rounds (D-MIX-8, D-QT-3; six while an F2/F3 MAJOR is open, autonomy.md §2) and undecided matters are
carried provisionally to one end-of-cycle digest (D-MIX-10,
[provisional-decisions.md](provisional-decisions.md)). Apply the stall stops in review-round.md. Each cycle ends by
printing the next cycle's exact command and `Recommended: /clear before
running it.` (D-CSC-9); the operator clears and pastes. Bookkeeping that
would spawn another cycle (receipt PRs, doc-cycle instruction files) is
retired (D-CSC-1, D-CSC-5).

Inside a cycle the check is measured, not remembered: after each mandatory
boundary checkpoint the supervisor runs
[session_budget.sh](../../cycle-checkpoint/reference/session_budget.sh) (cycle-checkpoint, *Boundaries and
cost*). It reports `BUDGET handoff` when context or active hours exceed their limit. Follow [stops.md](../../cycle-checkpoint/reference/stops.md) for soft warnings and hand-off offers.

## Resume and measure

Use [cycle-checkpoint](../../cycle-checkpoint/SKILL.md) for a hashed RESUME snapshot and user-typed `/compact` at eligible round/launch boundaries. The 2026-09-14 brief's verified Claude Code facts (recorded in [rationale.md](../../cycle-checkpoint/reference/rationale.md)) say invoked skill bodies survive only up to 5,000 tokens each / 25,000 total, oldest dropped first and start retained; only five read/edited files return, with files over 5,000 tokens reduced to paths. Keep re-entry instructions early and re-invoke the full cycle skill via the Skill tool after compaction; never rely on remembered logs or a truncated cycle body.

At stage boundaries preserve the existing RESUME record: source identity,
roles/tiers, gate state, decisions, unresolved finding IDs, evidence paths and
next action. After compaction read that record and missing relevant sources;
do not reread the entire ledger or discard authority/provenance to save space.
Keep filed reviews and decisions verbatim. Output limits are targets: an
incomplete or truncated review cannot count as a complete review.

At cycle close record available usage by role: input/cached input, output
and reasoning tokens when exposed, wall time, helper calls/retries, sustained
findings, rework and final acceptance coverage. Missing metrics are unknown,
not zero; distinguish API price estimates from subscription usage. Compare
representative completed work with similar scope, including verification and
rework cost. Keep the cheaper route only if evidence coverage and outcomes
hold; do not claim quality parity or savings from model labels alone.

Two ledger contracts make that record countable (1.3.0).

After every Claude subagent returns, append its canonical AGENT line through
`checkpoint.sh ledger <absolute set> "<line>"`, using the Agent result's usage
footer; use ? for an unavailable token or duration value.

The canonical line is `AGENT <attempt-id> <agent> tokens=<n|?> ms=<n|?>`
(`total_tokens`, `duration_ms`); `<attempt-id>` is the returned file's prefix
(`round2a1`, `draft3a1`, `item4_xrev1a1`). `<agent>` is the bare role, never
the plugin launch name (`implementation-worker`, not
`cycles:implementation-worker`); `checkpoint.sh` rejects other forms (the same rule covers Paste and Next-command lines: next-command.md). After every adjudication is filed,
ledger `ADJUDICATED <file stem> reviewer=<model> sustained=<a> total=<b>`
(stem of the adjudication file, e.g. `round2_adjudication`), where `a` counts
SUSTAINED and SUSTAINED-AS-MODIFIED rulings and `b` every ruled finding.

Local work uses the `LOCAL`, `ANCHORS`, `SCREEN` and sensitive `GATE` ledger forms; see [local-lane.md](local-lane.md) for their grammar. Local calls carry no token count (energy model) and are accounted separately from the AGENT and Claude lane totals.

Codex tokens need no line: the gate's logs carry them.
[usage_report.sh](../../cycle-checkpoint/reference/usage_report.sh) `[--since <date>] <scratch parent>` reads logs and ledgers into per-set and per-lane
tables (unknowns print `?`, incomplete lane totals `≥`); run it before proposing a routing change and cite
its table, not impressions.

## Basis (checked 2026-09-09)

- [OpenAI latest-model guidance](https://developers.openai.com/api/docs/guides/latest-model) (checked for GPT-5.6; the GPT-6 roles follow the same rules): lean prompts, intentional effort and representative validation.
- [OpenAI latency guidance](https://developers.openai.com/api/docs/guides/latency-optimization): fewer requests/outputs and deterministic alternatives.
- [OpenAI prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching): stable rendered prefixes, cache boundaries and actual usage metrics.
- [Claude Code cost guidance](https://code.claude.com/docs/en/costs): bounded subagent contexts, filtered tool output, effort and cache observability.
