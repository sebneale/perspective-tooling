# Route worker work before launching

Sol owns settled plan assembly (Sonnet `plan-worker` as fallback) and
eligible routine PR review; Sonnet workers own routine documentation review
and fallback documentation authoring; an Opus worker reviews every other
cycle-implement item and routine PRs Sol may not review (D-G6-3/4, 2026-09-23;
D-FIR-1).
Fable is reserved for substantive design, one bug check per implementation
phase (D-FIR-3) and complex PR review; it reviews no cycle-implement item
(D-FIR-1, 2026-10-06).
Astra implementation remains at `medium`, Astra plan review at `high`;
Claude authors and reviewers default to `high`. Resolve explicit effort overrides through
[claude-roles.md](claude-roles.md). Sol `medium` handles bounded extraction batches,
synthesis and settled documentation authoring in every repository
(D-MIX-1, 2026-09-21; D-G6-2).
Prefer the Codex lane wherever its gates cover the work: it does not draw on
the Claude subscription.

## Bounded source lookup

Sol `medium` handles batch extraction and synthesis.
Use `source-reader` (`claude-haiku-5-5`, `low`) for suitable small supervisor lookups;
extraction when Codex is unavailable. It is a factual
helper, never a review, authoring or acceptance role. It is a helper call under sol-helper.md; under `helper=off` it is not launched, and the supervisor reads directly and ledgers the reason.

See [local-lane.md](local-lane.md) for the local-first order, with the same frozen-brief, exclusions and under-100K rules.

Before broad reading, freeze a brief with questions, mandatory sources,
coverage requirements, bounded read scope and protected-data exclusions.
Keep it under 100K tokens without losing requested coverage. Freeze `$S/<id>_files.txt` beside the brief — the expanded read scope, one absolute path or glob per line, no whitespace; with `SENSITIVE_POLICY` set it is the screen's input (local-lane.md). Exclusions bind
even to tracked files: never open a denied path; report it instead. The brief
names search roots within its read scope and coverage area that contain no
denied path, or lists the exclusion globs to apply to each search.
Every Grep (any output mode) applies negated `glob` filters covering every exclusion the brief lists, unless the brief names its search root as containing no excluded path.
The Grep tool takes one `glob` argument: under a root not named clean, every call puts all rewritten exclusions into one negated brace set, such as `!{**/cycle/next/**,**/worktrees/**,**/.env,**/.env.*}` (a single exclusion may omit braces); one call per exclusion leaves the others unfiltered, and space- or comma-separated globs are never added outside the braces. Brace sets do not nest: expand exclusions containing `{…}` into separate alternatives; narrow with `path` or `type`, never a second pattern in `glob`.
A root counts as containing no excluded path only after the supervisor has
established it within the brief's read scope and named checkout or repository,
written relative to that checkout or repository.
The named checkout or repository must be the top of a working tree:
`git -C <checkout> rev-parse --show-toplevel` must print the checkout path's
resolved (`realpath`) form. A working-tree subdirectory, a repository's
`.git` directory or a bare repository fails; on failure, name no root.
Record this tree-top check command and result beside the named root, with
the listing command and result; without it, there is no clean-root grant.
Check the root itself first
against every exclusion and inlined denylist row; never name a root that is,
or lies inside, an exclusion. Before matching, expand `~` and any home-directory
or environment-variable shorthand to an absolute path; if undetermined, name
no root. Only inlined Appendix-B rows and explicitly repository-anchored
exclusions read a leading `/` solely from the repository root.
An inlined Appendix-B row is a path that appears, as written, as a row of a
table in the brief's frozen read-policy (`READ_POLICY`) file.
The brief gives that file's absolute path and SHA-256 beside the inlined
rows. Without that path and hash, no exclusion counts as an inlined
Appendix-B row: match every leading-`/` exclusion absolutely as well as
from the repository root.
Every other exclusion is a read-scope exclusion, including every `~`,
home-directory or other absolute path listed beside the rows or in the same
policy text.
Match every other leading-`/` exclusion both absolutely and from the
repository root; either match rejects the root.
For absolute matching, pair each exclusion as
written (after expansion) and as resolved (`realpath`, where it exists) with
both the checkout's lexical and fully resolved paths plus the root's or
entry's relative path; any matching pairing rejects the root. Exclusions
without a leading `/` match at any depth. Next check the root and its path
components below the checkout for symbolic links. Then list every entry under
it with its type, including hidden and ignored entries, checking each against
all exclusions and inlined denylist rows by the same rules, without opening
contents, following links or descending into a match. Any match or symbolic
link rejects the root. Record the listing command and its result beside each
named root in the brief. Full matching rules: the collector-lane clean-root
paragraph in `../../cycle-review/reference/evidence-brief.md`.
Take the establishing listing against the checkout the agent will search,
as the last step before freezing the brief, from a tree that cannot change
before the search; otherwise name no root.
Without that establishing check and a recorded listing command and result
beside the root, there is no clean-root grant: apply the negated-filter Grep
rule, do not run Glob there, and retain the Grep-discovery coverage statement
below.
Glob has no exclusion filter, so Glob runs only over a root the brief names as containing no excluded path; under any other root (one that holds an excluded path, or whose status the brief does not state), files are found with Grep in `files_with_matches` mode with the negated filter, and the coverage statement says that Grep discovery replaced the Glob and that it lists only files with a matching line, so it omits empty files and may omit binary files. `files_with_matches` only limits output and is not an exclusion
mechanism. A result that still points into an excluded path is reported by
path only under unresolved items and is never opened, quoted or used.
Exclusion globs are written relative to each search root and unanchored:
for an excluded path under the root, drop the root's own path from its front
and prefix `**/` (for exclusion `.claude/cycle/next/**`, root `.claude/` gives
`**/cycle/next/**`; root `.claude/cycle/` gives `**/next/**`); otherwise drop
any leading anchor and prefix `**/`. The brief and the agent reduce an exclusion that begins with `**/` and names the search root's directory, or a path inside it, to the part after that directory and prefix it with `**/`; for example `**/.claude/worktrees/` with root `.claude/` gives `**/worktrees/**`. The brief and the agent write every rewritten exclusion in normal form: a directory row (one ending in `/` or `/**`) becomes `**/<rest>/**`, never with a bare trailing `/`, because a trailing-`/` alternative inside a `{…}` set excludes nothing; any other row becomes `**/<rest>`. Grep matches `glob` filters relative to
the search root, so a repository-anchored pattern can match nothing. A root
that is an excluded path or lies inside one is not searched. The agent's rewrite of the brief's exclusions, its refusal to search such a root, its refusal to Grep without the filter on a root the brief does not name as clean and its refusal to Glob over such a root override the brief, even when the brief asks for an "exact" filter, for an unfiltered Grep, for that search or for that Glob, and the agent names in its coverage statement any unrelated paths its filter also excludes. After any result points into an excluded path,
the agent runs no further Grep of any output mode over that root until the filter excludes the hit path, and no Glob over that root; it reports the hit by path only under
unresolved items. Launch
under claude-roles.md and record observed model/effort. The agent returns
facts with `file:line` anchors, searched/read coverage and unresolved items
through the hand-back (`SubagentHandback`) when offered, otherwise as its final
response; it writes no file. The supervisor saves the `SubagentHandback` message
text byte-for-byte to `$S/<id>_source.md`; only when no hand-back exists does it
save the last assistant text byte-for-byte, recording that fallback. It then
computes the sha256 and ledgers it before use. The supervisor independently opens
decisive anchors. The output is evidence, never verification; content gaps
follow sol-helper.md, never acceptance of known-bad output.

## Routine branch, PR and CI work

The Opus supervisor owns branch preparation/resume checks, exact branch pushes,
PR bodies and create/update calls, CI status collection, required-check
comparison and delivery receipts under [branch-pr-lifecycle.md](branch-pr-lifecycle.md).
Use Git, the installed forge tools/API and scripts for deterministic work.
Useful bounded evidence/prose batches can go to Sol `medium`; the supervisor
verifies and publishes. No Astra/Fable call merely to
create a branch, poll CI, count statuses or format a PR. Failed application
checks return to the ordinary implementation/review lane; a new CI/security
design still takes the substantive route. Role separation and effort pins
are unchanged; cheaper administration never replaces independent review.

## Planning

Cycle-spec uses these drafting roles with the depth limits in [cycle-spec](../../cycle-spec/SKILL.md).

Use the Sol `plan-helper` (sol-helper.md, D-G6-3; `plan-worker` (Sonnet) when
Codex is unavailable or `helper=off`) for a plan whose architecture,
contracts, sequencing constraints and acceptance policy are already settled,
and for revisions whose resolution is determined by adjudication. It assembles the
document, turns settled decisions into implementation steps and checks,
updates references and integrates supplied design sections. Tiny mechanical
corrections and cycle records stay with the supervisor.

If planning requires new architecture, a contract or methodological decision,
or a change in acceptance policy, commission `plan-drafter` (Fable) for those
specific design sections. Supply the relevant source and constraints, not a
request to recreate the whole plan. Opus checks the returned design and uses
the `plan-helper` to assemble the complete draft. Fable returns only for new or
changed substantive design; routine prose expansion and settled review fixes
go to the `plan-helper`. An unresolved approver decision remains explicitly unresolved.
The full assembled plan still receives Astra's independent review.

## Implementation authoring

Astra keeps product code, UI, test authoring and substantive implementation.
Settled documentation in any repository, including the session repository,
goes to the Sol docs-helper in the lane's fixed Codex worktree (sol-helper.md); the
Sonnet `implementation-worker` with its verified harness worktree is the
recorded fallback when Sol is unavailable or the item is unsuitable for it,
and covers the session repository only: choosing a different `root=` does
not relocate the Claude harness. Never commission both a Claude worker and
Sol for the same authoring attempt.

## Implementation review

Bind the reviewed patch and shadow the launched reviewer row under
[tier-routing.md](tier-routing.md), including closure rounds.

Select one reviewer per item before launch and record its agent/model/effort
and routine/specialist classification in the manifest. At framing, classify
the plan’s planned change for that item against every specialist trigger
below: record each trigger as `yes|no — <reason>` in a per-trigger checklist;
any `yes` makes the item `specialist`. Confirm the classification and checklist
against the measured patch before Step 2.7.

| Item | Reviewer |
|---|---|
| Settled documentation, factual/reference corrections or mechanical updates touching no code, tests, configuration or scripts, and none of the triggers below | `implementation-reviewer-sonnet` |
| Every other item: any change to code, tests, configuration or scripts, and any item with a specialist trigger, documentation included | `implementation-reviewer-opus` |

Specialist triggers: new architecture or public/cross-repository contracts;
schema/persistence migrations; security or permission behavior;
concurrency/lifecycle behavior; statistical or numerical methods; ambiguous
acceptance or an unresolved correctness concern. Statistical or numerical
methods include code computing a reported estimate, interval, test statistic,
sample size or threshold, for example Wilson intervals feeding reported
limits. Security or permission behavior includes any path that widens or
restricts what a gate, validator, guard, allowlist or reviewer read/search
grant accepts, for example a change to the banner checks in `gate.sh`. A trigger does not change the item reviewer (D-FIR-1,
2026-10-06): record it in the manifest as the item's `specialist`
classification, and it makes the assembled PR `complex` in cycle-review, where
Fable reviews the whole diff once. cycle-review framing reads the set manifest
of a cycle-implement PR for that classification; when the set is not reachable
the supervisor classifies from the diff and records in `state.md` that the
manifest was not read.

Classify behavior and evidence, not file extension, patch size or a green test
suite alone. A documentation item that also touches code, tests, configuration
or scripts is a code item. Agent definitions, `SKILL.md` files and skill
reference files that carry model pins, tool lists, caps or routing are
configuration, not documentation. Uncertain or mixed items use `implementation-reviewer-opus`. Do not split a complex change
artificially to qualify its pieces as routine. Only an explicit approver
commission naming Fable for an item sends it to `implementation-reviewer`; a
plan's independent- or specialist-review requirement uses this routing, and a
plan that names Fable for an item is not that commission unless the approver's
commission of the work names it too. Previously frozen roles
remain frozen on resume unless the approver commissions a change.

Launch the selected reviewer directly. Do not add a Fable confirmation after
a valid Sonnet or Opus item review. Every reviewer inspects the full patch, relevant source and frozen
assessment, and use the same validator, evidence, adjudication, filing and
closure requirements. Keep the selected reviewer for any closure round.
If new evidence reveals a specialist trigger, record the reclassification in
the manifest; a valid Opus item review stands and the PR is reviewed as `complex`.
A Sonnet review of an item that turns out to touch code or show a specialist
trigger is a routing mismatch: void the attempt, retain its artifacts, consume its attempt slot
and launch `implementation-reviewer-opus` within the existing round/attempt caps. Changing reviewer never
resets those caps or accepts incomplete evidence.

## Phase bug check (D-FIR-3, 2026-10-06)

Use the assessment index and committed patch records for the review-fable
call in [tier-routing.md](tier-routing.md).

Fable's one call inside cycle-implement. Trigger: at the close of a
commissioned phase that held at least one item classified `specialist`,
after every item is ACCEPTED or dispositioned by the approver after ESCALATE
and phase verification is green, launch one fresh `implementation-reviewer`
(Fable, `high`) to find defects in the triggered behavior and its integration
across items. The check covers the commits actually in
`<phase base>..<phase head>` in each touched repository. Before the phase patch
is frozen, do the name checks of [tracks.md](tracks.md) on that range. Stop on a
match unless its grant covers the phase patch and its reviewer.
Skip the phase bug check at the
cycle's last commissioned phase: the delivered PR's `complex` review follows
and covers the same diff. A phase with no `specialist` item gets none.

Fill the cross-review-prompt.md placeholders for the phase, not an item:
work-item id `phase<p>`; lane = every lane used in the phase; declared write
scope = the union of the items' declared write scopes; expected parent,
`CHANGE-SET` patch path and sha256 each take one entry per touched
repository: expected parent = the phase base in that repository, `CHANGE-SET`
= `$S/phase<p>_<repo-id>_changeset.patch` with its sha256; worktree = the
canonical checkout, read in place and not written; `ASSESSMENT` = one frozen
index `$S/phase<p>_assessment.md` listing each item's assessment path and
sha256 and the phase verification result; mandate and acceptance criteria =
the triggered behavior and its integration across items, with the items'
criterion ids; review round 1; no `{{` left. Coordinates `phase<p>_xrev1a<a>`;
adjudication `$S/phase<p>_xrev1_adjudication.md`; filed review
`<C>_phase<p>_xrev1_second_opinion.md` through `file_round.sh` with a separate copy of the rulings, `$S/phase<p>_xrev1_audit_header.md`, as header. Ledger the short `FILED phase<p>_xrev1 review_sha256=<64hex>` line. Filing marks both inputs read-only. Keep the phase adjudication writable for closure entries. Use the same
validator as an item review. One review round per phase, the same
three-attempt cap as an item review. No Fable closure round.

Phase-check findings take severity, cost and disposition from autonomy.md
(§1 classification, §2 cycle-implement matrix). A CHEAP sustained BLOCKER or
MAJOR becomes a new fix item in the same phase, through the ordinary authoring
lane. That item gets an ordinary round-1 `implementation-reviewer-opus` item
review whose mandate and acceptance criteria name the phase finding id; the
supervisor records the finding closed in the phase adjudication when the item
is ACCEPTED; the phase stays open until then. An EXPENSIVE BLOCKER or MAJOR
means ESCALATE. Leave it open unless the approver authorises backlog under autonomy.md §2. A sustained BLOCKER needing an approver decision
is asked at once (D-QT-5). A CHEAP MINOR is fixed in the same-phase fix item
when one is opened; otherwise the correction on the cycle branch is authored
through the ordinary authoring lane from a bounded brief and verified by the
supervisor without a reviewer round, in its own exact-path commit. An EXPENSIVE
MINOR goes to backlog at close-out.

Not run: Fable is unavailable when the reviewer cannot be launched on its
pinned model or returns on another model; three void attempts of any kind
end the same way, notwithstanding the hold and ESCALATE rows of
cycle-implement's failure-modes.md, for this check only. In both cases
record the check as not run, with the reason, in the phase entry and the PR
body and close the phase; do not substitute a model and do not hold the
phase, since Opus has already reviewed every item.

## PR review tiers (D-CSC-4, 2026-09-18)

Bind each full range or delta to its reviewer attempt and shadow the
launched row under [tier-routing.md](tier-routing.md).

`cycle-review` selects by effective track first. With frozen CYCLE_TRACK_MIN, quick (off) has no reviewer at any tier. Standard and full always launch one. Otherwise use the base tier rule. Classify the assembled PR at framing:

| Tier | Trigger | Supervisor | Reviewer |
|---|---|---|---|
| `docs-only` | only documentation, hand-off, tracker and CHANGELOG paths | Sonnet (or Opus) | standard/full: routine Sol `pr-review` when eligible, otherwise `implementation-reviewer-sonnet`. Without the binding: supervisor assessment |
| `routine` | code/tests/docs with none of the specialist triggers above | Sonnet (or Opus) | Sol `pr-review` when every change already passed a Claude item review (sol-helper.md, D-G6-4; code fix deltas to `implementation-reviewer-opus`, D-G6-5); otherwise `implementation-reviewer-opus`, or `implementation-reviewer-sonnet` for a documentation-only diff |
| `complex` | any specialist trigger above, a cycle-implement set manifest recording any item `specialist`, or `tier=complex` | Opus | `implementation-reviewer` (Fable) |

`tier=` only raises the class; a reviewer's routing-mismatch finding raises
it too. Sustained findings are fixed in at most four bounded rounds (D-QT-3,
2026-09-23, raising D-MIX-9's three; six while an F2/F3 MAJOR is open, autonomy.md §2) inside the review cycle by the ordinary authoring lanes (Astra
for code, the Sol docs-helper or fallback `implementation-worker` for docs);
the reviewer never edits. Apply review-round.md for no-reviewer rounds and eligible small corrections. When a delta needs independent review the same reviewer identity re-reviews it,
except that on a Sol-reviewed PR a code/tests/config/scripts delta goes to
`implementation-reviewer-opus` (D-G6-5), and on a `complex` PR every fix-round
delta goes to a fresh `implementation-reviewer-opus` given the frozen
reviewer-brief, Fable's filed review and the adjudication (D-FIR-2,
2026-10-06). Fable makes the first full review of each frozen `complex`
snapshot, a refreshed snapshot included; it re-reviews no fix delta. A
refreshed snapshot is another actor's head move or a base move that changes
the PR diff. The cycle's own fix commits are always deltas, and its record
commit or a base-only move with an unchanged diff calls for no new Fable
review (tier-procedures.md).

## Evidence lane (D-CSC-6)

Fetch, diff enumeration, CI/approval polling, the criteria map and receipt
drafting are one Sol `medium` batch per review (sol-helper.md), or the
`evidence-collector` Haiku agent when Codex is unavailable. The pack is
facts with anchors; the supervisor reads decisive anchors and decides.

## Independence and handoffs

A fresh reviewer checks the complete final diff and integration assessment,
reusing valid item evidence where its coverage still applies. This separately
commissioned PR review does not add a phase-final round to cycle-implement
beyond the phase bug check above.

The Opus supervisor remains the acceptance authority; it does not review its
own assessment as a worker. Every independent reviewer is a fresh worker,
with a distinct identity, that did not author the patch, prepare the
assessment or contribute the implementation evidence. Never reuse the
documentation author or a helper for that item's independent review, even
when both roles use Opus. Do not pass the supervisor or author's conversation
to the reviewer. Record the actual model; an Opus review is not a Fable review.

Freeze bounded input paths and output contracts, and retain the existing
read/write/tool restrictions and source checks. Workers never delegate.
Record available Fable/Opus/Sonnet/Haiku and Codex helper calls and usage at
close-out; fewer required Fable or Opus calls is a routing change, not
measured token savings or quality parity. The D-MIX-3 read-out carries over
to the Sol `plan-helper` (D-G6-3; no Sonnet-assembled plan ran): after three
plans compare Astra sustained findings on Sol-assembled plans with the three
preceding Opus-assembled plans and record the outcome before keeping the pin.
D-G6-4 gets the same read-out after three Sol-reviewed routine PRs: sustained
findings and post-merge defects against the preceding Opus-reviewed ones.
