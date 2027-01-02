# Sol helpers — bounded routine work in either cycle

Use `gpt-6.2-sol` (extraction, evidence and synthesis at `medium`, settled
plan assembly, settled documentation, eligible routine PR review) through the
existing Codex CLI and gates (D-G6-1..4, 2026-09-23). Helpers are auxiliary
roles, not plan designers, implementers of product behaviour or acceptance
authorities; the Sol `pr-review` role below is the one independent review
Sol gives, and only where its eligibility holds. `helper=auto` is the
default; `helper=off` sends every helper item to its recorded fallback route
(`plan-worker` for plan assembly, `implementation-worker` for
session-repository documentation, `evidence-collector` for the review
evidence pack, Astra otherwise), reason ledgered. No model or tier beyond
the codex-invocation.md role table.

## Route before reading twice

Opus reads the commission, binding policy, governing decisions and gates
itself. For the remaining work, choose once per coherent batch:

| Task | Route |
|---|---|
| Counts, hashes, inventories, prescribed tests, exact substitutions | Local script/command; Opus handles a trivial edit directly |
| Several source lookups, factual extraction, reference inventory | Local `extract` first when enabled and available (local-lane.md), then Sol, read-only, `medium`; `source-reader` (Haiku `low`) for extraction when Codex is unavailable |
| Suitable small supervisor source lookups | Local `extract` first when enabled and available (local-lane.md), then `source-reader` (Haiku `low`), facts only; Sol `medium` handles batch extraction and synthesis |
| cycle-review evidence pack (commits, files, symbols, criteria anchors, CI/approval states) per `cycle-review/reference/evidence-brief.md` | Sol, read-only, `medium`; `evidence-collector` (Haiku `medium`) when Codex is unavailable |
| Cost or recommendation second opinion ([autonomy.md](autonomy.md)) | Sol, read-only, `medium`; none when Codex is unavailable or `helper=off` |
| Source-linked context synthesis, failure triage, evidence comparison, settled prose corrections | Sol, read-only, `medium` |
| Settled spec or plan assembly and revision batches | Sol `plan-helper`, read-only, `high` (D-G6-3); Sonnet `plan-worker` when Codex is unavailable or `helper=off` |
| Settled documentation in any repository, including the session repository | Sol, workspace-write in the lane's fixed Codex worktree (item worktree in cycle-implement; fix worktree in cycle-review), `medium` (D-MIX-1) |
| Settled session-repo documentation when Sol is unavailable or the item is unsuitable for it, with the reason recorded | Sonnet `implementation-worker`, verified harness worktree |
| Architecture, new contracts, code, UI, test design, ambiguous acceptance | Original Fable/Astra role |

After freezing and ledgering the helper prompt or fallback brief, apply the rows and retry rules in [tier-routing.md](tier-routing.md) before each included launch.

For the cycle-review evidence pack, Sol runs the brief's supervisor-filled
whole-tree mention-search commands verbatim, preserving every exclusion
pathspec.

- **N1** Run each frozen command `M<k>` in its own exec, in order: the exec carries that one line exactly as the brief gives it, without its label, and nothing else.
- **N2** Never chain or wrap it: no `&&`, `||`, `;`, `&`, newline, pipe the frozen line does not contain, redirection, loop, subshell, command substitution, variable, `xargs`, `head` or `tail`; never add, drop or reorder an option, quote or pathspec.
- **N3** Write one block per frozen command under `## Docs touched`, in the brief's block form: label, command as run, exit status, output.
- **N4** Copy each output line from that command's exec result exactly as the tool returned it; never retype, reorder, summarise or reconstruct it.
- **N5** If the output is longer than 200 lines, quote the first 200, mark the block `output: first 200 of <n>` and record the omission under `## Gaps`.
- **N6** If the exec result is cut short or marked truncated, do not run the command in any other form: quote only its unbroken leading lines, mark the block `output: first <q> of unknown` and record it under `## Gaps`.
- **N7** Output from an exec that ran more than one command belongs to no block; run that frozen command again alone.

A narrower search (fewer paths, fewer pathspecs,
changed-file-only or single-blob) goes under `## Gaps` and cannot satisfy
`## Docs touched`.

Do not commission a helper after Opus has already done the same reading, or
for each file, count or test separately. Batch related work sharing source
context; retain per-item acceptance and serialization. One helper at a time,
no recursive delegation. A helper may run alongside useful Opus work only
when that work is read-only or confined to separate scratch artifacts. Freeze
the helper's inputs and every captured canonical surface until its post-check.

## Source-reader handoff

`source-reader` is a helper call under "one helper at a time,
no recursive delegation"; under `helper=off` it is not launched, and the
supervisor reads directly and ledgers the reason.

For `source-reader`, freeze the brief before broad reading: questions,
mandatory sources, coverage requirements, bounded read scope and protected-data
exclusions. Keep it under 100K tokens without losing requested coverage.
Exclusions bind even to tracked files: never open a denied path; report it
instead. Before writing the brief, read "Bounded source lookup" in
[worker-routing.md](worker-routing.md#bounded-source-lookup) and apply it in
full. It is the supervisor's copy of the rules for clean search roots, negated
`glob` filters, rewritten exclusion globs and Grep in place of Glob; the agent
definitions carry their own copies, so change them together. The agent's
rewrite of the brief's exclusions and its search refusals override the brief.
Launch the registered `claude-haiku-5-5` / `low` agent under
claude-roles.md and record the observed model/effort. It returns facts with
`file:line` anchors, searched/read coverage and unresolved items through the
hand-back (`SubagentHandback`) when offered, otherwise as its final response,
writing no file. The supervisor saves the `SubagentHandback` message text
byte-for-byte to `$S/<id>_source.md`; only when no hand-back exists does it save
the last assistant text byte-for-byte, recording that fallback. It then
computes the sha256 and ledgers it before use. The supervisor independently
opens decisive anchors; output is evidence, never verification or review.
Sol `medium` handles batch extraction and synthesis.
The content-gap rule below remains: one targeted Sol `medium` retry when
available, then the supervisor handles the gap in its existing role. If the
optional source-reader is unavailable, skip it and record the reason; never
accept known-bad output or relabel another model's result.

## Read-only handoff

After the cycle's existing preflight/probe and baseline, freeze
`$S/helper<k>a<a>_prompt.md` using [helper-prompt.md](helper-prompt.md), with
the bounded question(s), mandatory source paths, relevant policy, exact read
scope and protected-data exclusions. Use `helper<k>a<a>_report.md` for `--out`. Freeze `$S/helper<k>a<a>_files.txt` beside the brief — the expanded read scope, one absolute path or glob per line, no whitespace; with `SENSITIVE_POLICY` set it is the screen's input (local-lane.md).
The model cannot write files; CLI stdout and final-response artifacts belong
to the supervisor. Planning edits are proposed replacement sections with
exact anchors and original-source hashes; Opus applies only adjudicated,
in-scope corrections after checking them.

Grant specific subtrees where practical, such as `.claude/skills/` and
`.claude/agents/`, rather than broad roots. For each root containing or possibly
containing an excluded path, the supervisor writes into the helper prompt's
read-scope text, in shell terms: every content search repeats `rg -g '!<glob>'`
once per relevant exclusion, with root-relative, unanchored globs rewritten
under the exclusion-glob rules in
[worker-routing.md](worker-routing.md#bounded-source-lookup), "Bounded source
lookup"; file listings or name searches (such as `rg
--files`, `find` or `ls -R`) run only over a root the prompt names as containing
no excluded path under worker-routing.md's clean-root standard, and elsewhere
the helper lists matching files with filtered content search, stating that this
omits empty files and may omit binary files; the helper never searches a root
that is or lies inside an exclusion, reports an excluded hit by path only
without opening, quoting or using it, and does not search that root again until
the filter excludes the hit path. A broad grant never permits unfiltered content
searches or file listings over excluded subtrees. For root `.claude/`,
`.claude/cycle/next/` becomes `**/cycle/next/**` and `**/.claude/worktrees/`
becomes `**/worktrees/**`: examples, not the full relevant denylist.

Use `explicit_run.sh launch "$S" <id> --role helper-read --tier medium --sandbox read-only --workdir "$CYCLE_HUB_ROOT" --out <output basename> --wait foreground`
in one 600,000 ms Bash call (D-G6-7). `done/failed exit=124` (wrapper exit 3) invalidates the attempt. If the Bash call ends first, follow the `held` rule. Launch the one retry of an invalidated attempt
under a fresh ID in the background, omitting `--wait foreground`.
Follow [codex-invocation.md](codex-invocation.md) for task completion or `explicit_run.sh wait`.
Gate only `done/completed` with the frozen `--tier` and `--model` (`gpt-6.2-sol` at medium)
and the usual exit/output checks. The host probe is not repeated for every helper.
Record the role/model/tier, prompt/report hashes and gate result in state.md.
Put the active helper coordinate and next action in RESUME. On resume check the listed
task, then use `explicit_run.sh status "$S" <id>` and follow its line before gating; never launch a duplicate.
Use the cycle's canonical captures around a read-only helper and require
IDENTICAL; implementation helpers also retain the applicable protected-root
checks. Never recapture the baseline to absorb a helper's change.

Opus verifies required question/criterion coverage, source hashes and every
claim or proposed edit used to justify a decision. Open decisive source
anchors, not every file the helper visited. Missing evidence stays explicit;
a helper summary is neither an independent review nor proof of test success.
Host/sandbox or scope failures follow the existing stop rules. For a content
gap, one targeted retry at `medium` (Sol) is allowed, then Opus handles it in its
existing role. Codex unavailability routes extraction to `source-reader` as above; otherwise
unavailability skips this optional helper. Do not substitute
another model and label its response Sol. Never accept known-bad output to
save tokens, and never let helper retries expand the review-round cap.

## Documentation authoring in cycle-implement and cycle-review fix rounds

In cycle-implement, settled documentation in any repository, including the
session repository, is a Sol docs-helper item by default under [worker-routing.md](worker-routing.md);
the Sonnet `implementation-worker` is the recorded fallback. For a Sol
documentation item set `lane=Codex`, `role=docs-helper`, `model=gpt-6.2-sol`,
`tier=medium`. Launch with `explicit_run.sh launch` in the fixed item worktree. Use the normal implementer/REWORK prompt and all Step 2 gates:
fixed worktree, denylist, measured scope, direct Opus assessment, independent
review by the selected independent worker, and supervisor application/commit. A docs extension alone does
not qualify a task: new policy, contracts, architecture, executable examples
requiring design, or changed acceptance belong to Astra/Fable. No source,
tests, config, dependency or generated-artifact edits in a docs-helper item.
The supervisor still owns its records and verbatim review filing.

In cycle-review, sustained findings whose fix is documentation-only under
worker-routing.md's configuration-vs-documentation rule go to Sol `docs-helper`
`medium`; SKILL.md files, agent definitions and reference files carrying pins,
tool lists, caps or routing are configuration and go to Astra. The Sol worker
uses the fixed fix worktree `$CYCLE_SCRATCH_ROOT/review-cycle/wt/<repo-id>`
detached at the PR head, which requires its exact trust entry (`fix_lane=codex`).
The frozen prompt contains only the sustained findings and acceptance criteria
(cycle-review SKILL.md §3). Use `explicit_run.sh launch` with `--role docs-helper --tier medium --sandbox workspace-write --workdir <fix worktree>`. After `done/completed`, gate with
`gate.sh --sandbox workspace-write --workdir <fix worktree> --model gpt-6.2-sol --tier medium`;
canonical pre/post capture must be IDENTICAL. In either fix lane's worktree the
supervisor runs `git add -A`, measures
`git diff --cached --name-status <PR head>`, applies the fix-round name check in
`cycle-review/reference/tier-procedures.md`, and freezes
`git diff --cached --binary <PR head>` with its sha256 ledgered; every path
outside the brief, including newly created untracked files, rejects the fix
before application. For a Codex worker, log that with `explicit_run.sh reject "$S" <id> --why write-scope`. The supervisor then applies the full frozen patch,
regenerates generated artefacts (including the bundle manifest), commits by
exact path on the PR branch, pushes, re-verifies changed criteria on the pushed
head (checks: tier-procedures.md) and applies §3's supervisor closure rules for eligible small deltas and no-reviewer routes.
For independent delta review use the same routine reviewer identity, except that a
code/configuration delta after Sol `pr-review` goes to
`implementation-reviewer-opus` (D-G6-5); `complex` every delta to a fresh
`implementation-reviewer-opus` (D-FIR-2), Fable re-reviewing no fix delta.

From 1.9.0, when the fix worktree is untrusted (`fix_lane=claude-only`) or Sol
is unavailable, the supervisor may invoke the `implementation-worker` fallback
for a documentation-only fix from a frozen brief, reason in `state.md`, for the
actual session repository only. Canonical must be verified clean at the PR head
before launch; the harness uses `isolation: worktree` and the effective session
settings carry `worktree.baseRef: "head"`. The supervisor independently verifies
harness-worktree ownership and PR-head base; otherwise there is no fallback.
Foreign-repository documentation fixes stop for the approver when the Codex
lane is unavailable. A code or configuration fix with `fix_lane=claude-only`,
or with the Codex lane unavailable, stops for the approver; it has no fallback.
A fallback round creates no fixed fix worktree; a fixed worktree already
created in that round (Sol became unavailable) is first cleaned up under
cycle-review's current-set cleanup, or under its unlaunched-path rule when no
attempt was launched there (tier-procedures.md). Completion evidence is the
returned report plus supervisor model/effort and file-only-tool verification
and the harness-worktree root/base gate, with no exit file or pid. On return,
ledger the harness-worktree path and HEAD, verify ownership and PR-head base,
then measure and freeze its staged patch as above. After application or
recorded rejection, remove that ledgered harness worktree only when its changes
equal the frozen patch; changes beyond it, unknown ownership or a non-worktree
path stop for the approver. When the fresh staged measurement is empty,
whatever the reported outcome, ledger it and its sha256, apply nothing and
remove the harness worktree; a `BLOCKED` return with a non-empty measurement
is frozen and recorded as rejected under the gates above. A harness worktree
absent after a return whose changed-file list is `none` is recorded, not a
stop, only when its reported path is not in `git worktree list --porcelain`
and canonical is still clean at the PR head; otherwise stop for the approver.

Never apply docs-helper writes directly to canonical, use its self-report as
acceptance, or commission both Sol and the Claude documentation worker for the
same attempt. An item needing new design is returned before that design is
authored. Opus may reassign the unchanged commissioned item to Astra, with a
recorded reason and updated role/model/tier for the next frozen prompt;
existing attempt counts, worktree state and acceptance criteria carry over.
If Sol is known unavailable before launch, choose the `implementation-worker`
route for a session-repo item or the Astra docs route otherwise at framing
and record it; no attempt has been spent. After a launch, a failed
gate consumes that attempt before reassignment. Skipping an optional
read-only helper must not skip a commissioned documentation deliverable.
If it needs new authority or wider scope, the normal deviation gate applies.

## Assembly in cycle-plan and cycle-spec (D-G6-3)

Ledger the applied document and its contributing design launches under
[tier-routing.md](tier-routing.md) when applying the stripped staged text.

Launch Sol for settled plan assembly and adjudicated revision batches using
`explicit_run.sh launch` with `--role plan-helper --tier high --sandbox read-only --workdir "$CYCLE_HUB_ROOT"`,
gated `--model gpt-6.2-sol --tier high`. The frozen brief is the prompt
(`$S/<id>_prompt.md`); the model cannot write, so its final response is the
staged output captured by `--out <id>_document.md`: the complete plan for
a draft, or replacement sections each headed by its exact anchor and the
original section's sha256 for a revision. Open the prompt with the fixed
contract of `.claude/agents/plan-worker.md` (work only from the brief and
named anchors, preserve unresolved decisions, never invent architecture,
contracts or acceptance policy, give source anchors for new factual claims),
adapted to a read-only run. Gaps go in a trailing `## Helper outcome`
section (`COMPLETED|BLOCKED`, missing evidence, unresolved design) that Opus
moves to `state.md` and strips before hashing and staging. A design gap goes
back through worker-routing.md, never filled by Sol. Opus verifies anchors,
completeness and scope exactly as for the Claude worker; Astra's independent
plan review is unchanged. Unavailable Codex or `helper=off` routes the same
brief to `plan-worker` (Sonnet), reason recorded; the attempt caps are shared.

## Routine PR review in cycle-review (D-G6-4)

Before launch, bind the full range or applied fix delta and shadow pr-review
as specified in [tier-routing.md](tier-routing.md).

With frozen CYCLE_TRACK_MIN, quick (off) skips every reviewer. Standard and full launch one at every tier, including the routine route for docs-only. Without the binding docs-only skips the reviewer.

On the routine route, launch Sol with `explicit_run.sh launch` and `--role pr-review --tier high
--sandbox read-only --workdir <fetched repository>`, gated `--model gpt-6.2-sol
--tier high`, **only when every change in the PR already passed a Claude
independent review**: the head is a cycle-implement branch whose set ledger
has, for every manifest item, an `item<k> commit <hash>` preceded by a valid
`item<k>_xrev<n>a<a>` review from an `implementation-reviewer*` agent that
cleared the frozen patch; no manifest item is classified `specialist` (such
a PR is `complex`, worker-routing.md, D-FIR-1); and reconciling the whole `merge-base..head` range
shows every commit is either one of those ledgered item commits or touches
only cycle record, tracker or hand-off paths. Any other routine PR (a
hand-authored or foreign PR, an unledgered or out-of-path commit, a missing
or voided item review) uses `implementation-reviewer-opus`, or
`implementation-reviewer-sonnet` for a documentation-only diff.
Record the eligibility evidence (set path, ledger and manifest hashes,
item → commit → review file map, the range's commit inventory) in `state.md`
before launch. The prompt is the frozen reviewer-brief with its
Codex clause; the raw `--out` response is validated and filed exactly as a
Claude review. Fix-round deltas requiring a reviewer keep a Claude review of any Codex code
(D-G6-5): a delta that changes code, tests, configuration or scripts is
re-reviewed by `implementation-reviewer-opus`, from the frozen reviewer-brief
plus Sol's filed review and the adjudication; a documentation-only delta stays
with Sol, a fresh run distinct from the fix author's (a Sol docs-helper fix
reviewed by Sol is accepted in D-G6-4). Record the delta's classification and
reviewer in `state.md` each round. Codex
unavailable → `implementation-reviewer-sonnet` for documentation only, otherwise `implementation-reviewer-opus`, reason recorded. A specialist
trigger found by Sol raises the tier as for any reviewer.

## Preserve quality while reducing context

- Read [token-economy.md](token-economy.md) once at cycle framing. Use its
  evidence and reuse rules for both helper modes.
- Sol never adjudicates findings, waives gates, approves work or
  replaces the pinned second opinion. Test commands run locally and write their full
  outputs to files; Sol can interpret permitted output, while Opus verifies
  exit codes, actual source provenance and decisive results.
- The helper report targets about 80 lines, excluding requested replacement
  sections. This is a presentation target, not a truncation limit. Every
  required item and failure must remain represented; attach bounded evidence
  paths when the explanation needs more space.
