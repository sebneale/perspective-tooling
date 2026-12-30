## Workspace binding and resolved pins

**Supervisor** — new launches use `claude-opus-5-6`. This release accepts `claude-opus-5-6`, `claude-opus-5-5`.
Frames, decomposes, gates, assesses, adjudicates, files, applies and commits.
Never authors a deliverable, so assessment cannot become self-assessment; its
own writes are cycle records, the ledger, authorized bookkeeping, git
application and commits. Documentation that changes a contract, architecture
or acceptance criterion is a deliverable, not bookkeeping: send it through
an item lane. Opus can run tests and verify their provenance; a separate worker reviews
the final patch and that evidence before acceptance is applied.

**Codex implementer** — `gpt-6.3-astra` via `explicit_run.sh launch`, `--sandbox workspace-write`
in a fixed worktree under `$CYCLE_SCRATCH_ROOT/implementation-cycle/wt/<repo-id>/`,
tier `medium` by default, `never` (strict pin), web-search-off, `mcp_servers={}`; never
commits, pushes, delegates or spawns.

**Sol helpers** — through that same CLI. Read-only evidence work
uses `gpt-6.2-sol` at `medium` for extraction and
synthesis (D-G6-2). Settled
documentation-only items in any repository, the session repository included,
use `role=docs-helper`, `tier=medium` in the Codex lane by default (D-MIX-1)
with all its worktree, assessment and independent review gates. See
[sol-helper.md](../../cycle-plan/reference/sol-helper.md) for exact routing,
prompt and fallback rules. `helper=auto` is default; `off` sends each
Sol item to its recorded fallback route (`implementation-worker` for
session-repository documentation, Astra otherwise), reason in the manifest. Helpers never own acceptance, gates or independent review.

**Factual helper** — `source-reader` (`claude-haiku-5-5`, `low`), Read/Glob/Grep
only, for small supervisor lookups; extraction when Codex is unavailable.
Sol `medium` handles batch extraction and synthesis.
Use the frozen-brief, protected-data, under-100K and decisive-anchor rules in
[worker-routing.md](../../cycle-plan/reference/worker-routing.md); record observed
pins. Its returned output is evidence, never authorship, review or acceptance. When the profile enables the local lane and preflight found it, `extract` runs first through [local-lane.md](../../cycle-plan/reference/local-lane.md) and its output is accepted only after the anchor resolver passes; Sol `medium` follows, then Haiku when Codex is unavailable.

**Registered Claude worker** — `.claude/agents/implementation-worker.md`, or
`cycles:implementation-worker` from the plugin cache under plugin delivery
(`model: claude-sonnet-5-6`, `effort: high`, file tools only,
`isolation: worktree`), the fallback for routine documentation deliverables
(references, usage text and factual updates with an already settled
specification) when the Sol docs-helper lane is unavailable or unsuitable,
with the reason recorded in the manifest. Substantive design, code, UI and
test authoring go to Astra. Harness worktree isolation covers the **session
repository only**: use this lane only when the item's canonical target is the
actual session repository, whether a hub or standalone repo. Selecting `root=` does not relocate the session or harness.
Route every other-repository authoring item to the Codex lane. The effective
session `.claude/settings.json` must carry `worktree.baseRef: "head"`.
The worker cannot run git, so the supervisor locates its worktree with
`git -C <repo> worktree list --porcelain` and proves repository ownership and
`HEAD` = expected parent before reading any produced write; wrong repo, wrong
base or an unverifiable root voids the attempt (Codex-lane reassignment is a
recorded deviation).

**Independent reviewer** — `implementation-reviewer-sonnet` (`claude-sonnet-5-6`)
for routine documentation, factual and mechanical items;
`implementation-reviewer-opus` (`claude-opus-5-6`) for every other item,
specialist-trigger items included; `implementation-reviewer`
(`claude-fable-5-2`) reviews no item unless the approver names it for one
(worker-routing.md, D-FIR-1) and makes the one-round phase bug check (D-FIR-3). All default to `high` and use
read-only file tools. A fresh worker reviews the full frozen patch, relevant source and
Opus's frozen assessment. It must not have authored the patch or contributed
its implementation evidence or assessment. Never reuse its author as reviewer.
