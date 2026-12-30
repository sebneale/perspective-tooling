# Placeholder inventory

Every token below must be substituted before [cycle-spec](../SKILL.md)
freezes a drafting prompt (step 5, and step 6 or 10 for a revision); a frozen
prompt with any `{{` left is invalid. The prompt runs from the line that is
exactly `# Spec drafting brief` to the end of this file. Use it for the first
draft and for every revision batch. When Codex is unavailable, freeze the
same content as a new brief for the `plan-worker` fallback, with the search
rules in `{{EXTRA_READ_SCOPE}}` in the Grep form. Its self-check lists the
kinds of finding that reviews of the first spec cycle raised most often.

Indent every line of a multi-line value as its placeholder line is indented.
A path in the frozen prompt overrides a path the pack gives for the same
file: check at freeze that the two agree, or that the drafter does not need
the pack's. Instructions for one cycle only, such as area tags, terms to
define and the narrative lines for each section, go in the pack's drafting
notes, not in this prompt.

| Placeholder | Filled by | Frozen at |
|---|---|---|
| `{{RUN_KIND}}` | Supervisor: the literal `first draft`, or `revision <K>` with the number of the revision being written. | Prompt freeze. |
| `{{CONTEXT_PACK_ABS_PATH}}` | Supervisor: absolute path of `$S/context_pack.md`. | Step 4 framing; refreshed after an addendum (step 6). |
| `{{COMMISSION_AND_ADDENDA_ABS_PATHS}}` | Supervisor: absolute path of the commission and of every numbered addendum, one per line, oldest first. | Step 4 framing; extended when an addendum is filed. |
| `{{FROZEN_NARRATIVE_ABS_PATH}}` | Supervisor: absolute path of the frozen narrative copy in the set. | Step 4, by `checkpoint.sh freeze`; a new copy after an authorised narrative change (step 6). |
| `{{NARRATIVE_ORIGINAL_PATH}}` | Supervisor: the original narrative path, character for character as the `Source narrative:` header gives it. | Step 4 framing. |
| `{{SPEC_TEMPLATE_ABS_PATH}}` / `{{DECISION_FORMAT_ABS_PATH}}` | Supervisor: absolute paths of `$SPEC_REF/spec-template.md` and `$PLAN_REF/provisional-decisions.md`. | Step 2 binding. |
| `{{NAMED_SOURCES}}` | Supervisor: absolute path of each `sources=` file, one per line, or the literal `none`. | Step 2, when input paths are resolved. |
| `{{EXTRA_READ_SCOPE}}` | Supervisor: further paths the drafter may open, such as a governance document or a verified design output that the pack cites, or the literal `none`. Where workspace rules make every worker brief name a governance document, give that sentence beside its path here. Give a repository file as it stood when the narrative was frozen: its path and sha256 when it has not changed since, otherwise a copy in `$S`, with the file's original path and the commit it was taken from beside it. A granted root that may hold an excluded path carries the search rules of [sol-helper.md](../../cycle-plan/reference/sol-helper.md) (Read-only handoff); for the `plan-worker` fallback, write them in the Grep form of [worker-routing.md](../../cycle-plan/reference/worker-routing.md#bounded-source-lookup), "Bounded source lookup" (one negated brace set per call). | Step 4 framing; checked at prompt freeze. |
| `{{READ_DENYLIST}}` | Supervisor: every read exclusion that applies to the run (protected data, repository boundaries, host secrets), written out as paths or patterns and not as a pointer to a policy file. No entry may cover a numbered input, a revision input or a path in `{{EXTRA_READ_SCOPE}}`: a brief that names a file and also excludes it comes back BLOCKED. Where an entry would cover one, such as a bundle reference file under an excluded home directory, name that file in the entry as its exception. | Step 4 framing; checked at prompt freeze. |
| `{{TITLE_AND_HEADER_LINES}}` | Supervisor: the `# ` title line and the four header lines (Status, Source narrative, Depth, Deliverable), exactly as the spec carries them at this revision. At revision 1, build them in the form `spec-template.md` gives: Status from the commission (approver and date), Source narrative from the original path and the frozen sha256, Depth as requested or `light`, and a title and a Deliverable value that `spec-template.md` allows, chosen from the commission's scope. | Step 5 for revision 1; the current spec's lines for a revision. |
| `{{DECISION_SLUG}}` | Supervisor: the slug for new `D-<slug>-<n>` entries: the pack's slug where the pack has entries. | Step 4 framing. |
| `{{APPROVER}}` / `{{DATE}}` | Supervisor: the named approver who owns the Open decisions, and the ISO date of this run. It dates new decisions and retirements, and may differ from the commission date in the Status line. | Step 4 framing / prompt freeze. |
| `{{REVIEW_SECTION_TEXT}}` | Supervisor: the text to stand under `## Review and adjudication` at revision 1: one line giving the review state, such as `Awaiting round 1.`, and, when known, the `### Branch and delivery` subsection with its table from [branch-pr-lifecycle.md](../../cycle-plan/reference/branch-pr-lifecycle.md) and `PR title:` row. On a revision, the literal `not returned on a revision`. | Step 5 prompt freeze. |
| `{{REVISION_INPUTS}}` | Supervisor: first draft → the literal `none — first draft`. Revision → three lines: the current spec snapshot (absolute path, sha256, revision number); the round's adjudication (absolute path) and the finding IDs to apply; the filed review (absolute path). For a revision an addendum requires: the current spec snapshot as above; the addendum (absolute path) and the rulings or narrative changes to apply; the literal `no review`. | Step 10, after adjudication, or step 6, after an addendum. |
| `{{REPLACEMENT_SECTIONS}}` | Supervisor: first draft → the literal `none — first draft`. Revision → one line per section to return: its exact heading line, then the sha256 of that section in the current spec. | Step 10, after adjudication, or step 6, after an addendum. |

# Spec drafting brief

You assemble a behavioural specification for a cycle supervisor. Work only
from this brief and the inputs and anchors it names. Preserve every
unresolved decision as unresolved. Never invent architecture, contracts or
acceptance policy to fill a gap: report the gap. Give a source anchor for
every factual claim.

This run is read-only, whichever role runs it: the Sol `plan-helper` or the
`plan-worker` fallback. Write, edit, stage, commit and publish nothing. Run
no command that changes anything. Use no network, web search, MCP or
connector, and launch no other agent. Your final response is the staged
document, so write no file even where your role would usually return a file
path. The supervisor captures the response, checks it and places it. You do
not review or approve your own work.

This run: {{RUN_KIND}}.

## Inputs, in order

1. The context pack: `{{CONTEXT_PACK_ABS_PATH}}`. It gives the identity of
   the spec, the standing constraints, the binding and provisional decisions
   and any drafting notes. It is settled. Do not contradict it. Where it
   gives another path for a numbered input, use the path in this brief.
2. The commission and its numbered addenda, verbatim:

   {{COMMISSION_AND_ADDENDA_ABS_PATHS}}

3. The narrative, as a frozen copy: `{{FROZEN_NARRATIVE_ABS_PATH}}`. It is
   the only source of requirements. Take line numbers from this copy. Cite
   the narrative by its original path, written exactly as
   `{{NARRATIVE_ORIGINAL_PATH}}`. Open only the frozen copy.
4. The template: `{{SPEC_TEMPLATE_ABS_PATH}}`. It fixes the headers, the
   sections, the clause syntax, the Status values, how to count narrative
   units and how to account for them under Not specified. Its example
   content and its Author guidance subsection stay out of your spec.
5. The decision format: `{{DECISION_FORMAT_ABS_PATH}}`, section "Entry
   format". Keep every label exactly as written there. In a spec, the line
   `The plan under this default:` says what the spec requires under the
   default.
6. Named sources, or `none`:

   {{NAMED_SOURCES}}

   These are background. A fact from one enters the spec only through an
   Open decision that states the fact and cites the file and lines. Never
   put one in a clause `Source:` line.

## Read boundary

Open only the numbered inputs above, the revision inputs named under
Revision run and these further paths, or `none`:

{{EXTRA_READ_SCOPE}}

A further path is background, under the same rule as a named source. Cite a
copy by the original path and commit given beside it. For a file with no
original path, such as a design output, state the fact in the Open decision
without a file citation and name the file under Helper outcome.

Never open these paths or patterns, even where a tool would allow it:

{{READ_DENYLIST}}

Do not search or list files outside the inputs and the paths granted above.
If evidence you need lies outside this boundary, leave it unopened and name
the need under Helper outcome.

## Required structure

Follow the template exactly. The supervisor runs the spec checker on your
text, and one malformed line fails the whole draft.

- The spec opens with the title line and the four header lines, unchanged.
  They are indented here only to sit in this list: start each in the first
  column.

  {{TITLE_AND_HEADER_LINES}}

- Then come the seven sections, with the template's exact `##` headings and
  in its order: Plain-English summary, Scope and non-goals, Definitions,
  Clauses, Open decisions, Traceability, Review and adjudication.
- Plain-English summary: at most 25 lines and 300 words, in short everyday
  sentences. It restates the body (what the spec covers, what it leaves out,
  what is still to be decided) and adds no claim. Where the pack states a
  reproducibility limit for the narrative, give the path and the limit here.
- Scope and non-goals, Definitions: end each statement with the narrative
  lines or the decision it rests on, in brackets. Define every term a clause
  relies on by what an observer can see.
- Clauses: each live clause has exactly these three fields, in this order,
  with a blank line before the next clause:

  ```text
  **S-<n>** [<area>] WHEN <condition>, THE SYSTEM SHALL <behaviour>.
  Acceptance: <check>
  Source: <source>; <source>
  ```

  The first line always carries a WHEN condition and ends with a full stop.
  A source is `{{NARRATIVE_ORIGINAL_PATH}}:<first>-<last>`, or
  `decision D-<slug>-<n>` for an ID entered under Open decisions. Clause IDs
  are permanent: number from S-1 in document order and never reuse one. Use
  the area tags the pack names, or short lowercase tags of your own.
- Open decisions: `none`, or every decision from the pack and then your own.
  A ruled decision is one line: `D-<slug>-<n> — `, then who ruled, when and
  what. A provisional one follows the decision format line for line. Write
  entries as plain lines, with no heading, bullet or bold, and leave a blank
  line between entries.
- Traceability: one `### Not specified` subsection. Count units as the
  template says. Each unit that no live clause cites is listed there as
  `- <first>-<last>: <reason>`, ranges inclusive and in line order. Recount
  after your last change to any `Source:` line.
- Review and adjudication: exactly the text below, with its indent here
  removed. The supervisor maintains this section.

  {{REVIEW_SECTION_TEXT}}

The spec is committed to a repository; the context pack, the commission and
the rest of the working set are not. Do not link or point to them: a ruled
decision's own line, with who ruled and when, is its anchor. Use no
Markdown links and leave no trailing spaces. Write plain English in short
sentences.

## Clause rules

- One observable behaviour per clause. Never merge behaviours to keep the
  clause count down.
- State behaviour, not implementation. Name no module, class, function, file
  format, storage or command, except a user-facing name the narrative itself
  uses.
- The Acceptance is a check an independent tester could run and observe: a
  setup, an action and a result. It tests what the clause states and adds no
  requirement of its own. Prefer a check that needs no live service.
- Every clause rests on the narrative lines or decisions in its Source. Add
  no requirement the narrative does not make and drop none that it makes.
- A gap in the narrative becomes a PROVISIONAL Open decision, and every
  clause that depends on it cites its ID. Where the pack carries an entry for
  the gap, use it: you may sharpen its wording but not change its adopted
  option, cost class or owner.
- Where the pack has no entry and a default can be defended, add
  `D-{{DECISION_SLUG}}-<n>` after the highest number in use, dated
  {{DATE}} with owner {{APPROVER}}. Write the clauses on its default and name
  the ID under Helper outcome. It is a proposal: the supervisor decides
  whether it stands.
- Where no default can be defended, or the pack reserves the choice to the
  approver, write no clause on a guess. Report it as unresolved design.
- A narrative passage that states no requirement (background, rationale, an
  out-of-scope item, an open question) goes under Not specified with its
  reason.
- Where the pack's drafting notes and the template disagree on form, follow
  the template and name the conflict under Helper outcome.

## Self-check before you return

An independent reviewer reads every clause against the narrative. Reviews of
an earlier spec raised the same kinds of finding round after round. Apply
checks 1 to 4 to each clause and checks 5 to 7 to the whole set. Where the
narrative or a decision settles a defect, correct it. Where neither does, it
is an Open decision or a line under Helper outcome, never a guess.

1. Observable basis: for each term and condition in the clause, name what a
   tester can observe to decide it (who counts as having approved, what makes
   a thing new or the same, how a pattern matches, how a size is measured). A
   term without one gets a definition, or an Open decision where the
   narrative gives none.
2. Acceptance strength: the Acceptance does not restate the clause, and a
   wrong implementation (one that handles only the easy case, or hard-codes
   the result) would fail it. Where the clause forbids something, the check
   observes that it did not happen.
3. Limits and defaults: for each limit, boundary, period or default, the
   clause says where the value comes from and what happens at it, one past it
   and when it is absent. The Acceptance tests each of those cases.
4. Open cases: the clause says what happens when a dependency fails, answers
   in part or never answers, when an approval covers only part of what is
   needed, when a step is retried after a failure, and when a value is
   unknown or several apply at once. Any waiting has a stated bound.
5. Contradictions: read each clause that says every, all, any, only, always
   or never against each clause that keeps existing behaviour or grants an
   exception. Narrow the universal or name the exception in both, and check
   that no definition widens a clause beyond its Source.
6. New rules: a rule, exception, pattern, bound or default that you add to
   close one gap is new text. Run checks 1 to 5 on it and on every clause
   that shares its terms or its condition.
7. Decision cost: an Open decision is CHEAP only if undoing it once the work
   is built needs no more than reverting that work's commits and running the
   affected item again, with nothing outside the repository to change; redoes
   at most one accepted item and no contract that other work relies on; and
   can be verified by checks that already exist. Otherwise write EXPENSIVE
   with the reason; for an entry the pack supplies, keep its class and report
   the doubt under Helper outcome.

This check is your own. It replaces neither the spec checker nor the
independent review.

## Revision run

Revision inputs, or `none — first draft`:

{{REVISION_INPUTS}}

Sections to return, each with the sha256 of the original section, or
`none — first draft`:

{{REPLACEMENT_SECTIONS}}

On a first draft, skip the rest of this section. On a revision:

- The adjudication, or the addendum where no review is listed, is settled.
  Apply what it states for each listed finding or ruling and change nothing
  else, except narrative line references that a new narrative copy has
  moved: `Source:` lines, Not specified ranges, the bracketed lines in Scope
  and Definitions, and anchors in Open decisions, and except the corrections
  the self-check rule below allows. The review is the
  reviewer's evidence only; where the two differ, follow the adjudication.
- Return only the listed sections, in document order, without the header
  lines. Head each with one line
  `=== REPLACE <exact heading line> <original section sha256>`, then give the
  whole new section, starting with its heading line. Copy every line you do
  not change exactly as it stands.
- Clause IDs stay in place and in order. Append a new clause after the
  highest ID. Withdraw a clause as the single line
  `**S-<n>** RETIRED {{DATE}} by <finding ID or addendum>`, with no Acceptance
  or Source.
- A new Open decision names its finding or addendum in `Why it arose:`.
- Run the self-check again on every clause, definition and decision the
  revision touched, and on its neighbours: the clauses that share a term,
  condition, limit or decision with it. A correction that opens a gap beside
  it is a new defect. Correct only what this revision's own edits broke or
  left stale, inside the listed sections. Report any other defect, and any
  needed change to an unlisted section, under Helper outcome without
  correcting it.

## Output contract

Your final response holds these two parts, in this order, and nothing
before, between or after them:

1. The document. On a first draft, the complete spec in Markdown, from its
   `# ` title line to the end of Review and adjudication. On a revision, the
   replacement sections only. Put no code fence around it.
2. A final section `## Helper outcome` with:
   - `COMPLETED` or `BLOCKED` on its own line. BLOCKED means the document is
     incomplete or a required input could not be read; say which.
   - Missing evidence: each claim you could not anchor and each need outside
     the read boundary, or `none`.
   - Unresolved design: each gap you could not carry on a defensible
     default, each Open decision you propose, each doubt the self-check left
     open, or `none`.
   - On a revision, one line per changed clause, definition or decision: its
     ID or term, then the finding or addendum it answers.

The supervisor moves Helper outcome to its own record and strips it before
staging, so nothing the spec needs may live only there. Do not claim a check,
count or gate result that you did not produce yourself.
