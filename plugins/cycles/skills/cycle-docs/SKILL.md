---
name: cycle-docs
argument-hint: "[root=] [profile=] [mode=fast|focused|full] [track=quick|standard|full]"
description: >-
  Check and maintain workspace documentation for accuracy, currency, relevance, concise context and correct location. Start with a fast check, then focused maintenance or a full sweep as requested. Preserve historical evidence and unresolved obligations; never infer release, publication, deployment or product-change authority.
when_to_use: User requests a standalone documentation audit, reconciliation, compaction, archiving, release follow-up or handover. Not part of the plan/implement/review delivery chain.
disable-model-invocation: true
metadata:
  bundle: cycles
  version: "2.11.1"
---

# Documentation sweep

Before preflight, stop on an unknown track value with exactly `track must be quick, standard or full. Nothing was started.` With no `track=` on a fresh commission, recommend and ask under tracks.md after workspace resolution freezes the bindings. At workspace resolution, if the profile has a `Tracks` row other than `off`, resolve it once per [hub-context.md](../cycle-plan/reference/hub-context.md) and freeze the resulting `CYCLE_TRACK_*` lines in a `## Bindings` block in the working notes or sweep record. With `CYCLE_TRACK_MIN` there, start at that minimum as the floor and record the TRACK line there per [tracks.md](../cycle-plan/reference/tracks.md). Inspection mode remains independent. Run no classifier in cycle-docs. Hand over `/cycle-review` with `track=<recommended>` (never below the effective track, per tracks.md) to classify and review the delivery PR, placing the `Track:` line in completion output directly before `/cycle-review` and ahead of the `/clear` advice. Without the frozen minimum, continue unchanged. Only `mode=` sets the inspection scope.

Keep guidance accurate, useful and easy to find; minimise context while retaining reconstructive evidence.
Resolve [workspace context](reference/workspace-context.md) first: root, repo scope, policies and checks.
Each touched repo's rules govern ownership and historical records.
Editing this skill does not commission a sweep.

## Standalone by design

This sweep is invoked by the user on its own cadence (D-CSC-5, 2026-09-18).
The only instructions this skill reads from other cycles are [stops.md](../cycle-checkpoint/reference/stops.md) for command output and text limits, and the Tracks text of `hub-context.md` and `tracks.md`, when the profile has a `Tracks` row other than `off`. Without such a row, skip both Tracks texts and still check the `track=` value. stops.md always applies.
Documentation currency
for delivered work is a cycle-implement close-out duty and a cycle-review
gate. Default: fast check. `mode=focused|full` needs the user's own request.
File `<date>_doc_cycle.md` at the profile's sweep-record destination recording
scope checked, corrections and skipped checks. On completion, end the output
with the recommendation to `/clear` before the next cycle command.

## Choose the scope

- **Fast check (default):** run the configured read-only documentation check.
  If none exists, inspect the scoped entry points, their current-state claims
  and links against primary sources; report this limited manual coverage.
  Investigate failures against primary sources; interpret warnings against
  recorded decisions. A clean result covers only the checks performed, not all
  accuracy, relevance or links. Report coverage and material warnings. Correct confirmed
  drift when maintenance is requested; audit-only requests remain read-only.
- **Focused maintenance:** inspect the named documents and affected references.
  For shortening, consolidation, relocation or legacy review, read
  [compaction and archiving](reference/compaction.md). Fix related drift without
  automatically expanding into a workspace audit.
- **Full sweep:** when requested, follow [the full procedure](reference/full-sweep.md)
  across the resolved repository inventory, unless the user narrows scope. Include
  relevance, compaction candidates, placement and verification in the close-out.

Inventory paths and statuses first; read relevant sections next. Open archived
bodies only to resolve evidence questions or prepare a faithful summary. Read
each compaction candidate and its corrections in full before summarising it.
In focused or full mode, [claim checks](reference/claim-check.md) for a batch
may go to the optional `doc-verifier` agent; the sweep still decides.

## Review each document on four axes

| Axis | Decision |
|---|---|
| Accuracy | Verify behaviour, commands, configuration, contracts and quantities against the source they describe. Preserve uncertainty and intended requirements when implementation violates them. |
| Currency | Distinguish present claims from dated findings. Verify status and supersession from outcomes; a new edit timestamp is not evidence of review. |
| Relevance | Identify the reader and task: instruction, reference, explanation or historical evidence. Retain useful older material; compact duplicates and closed work whose detail is no longer routinely needed. Age alone never proves obsolescence. |
| Placement and context | Keep one canonical home under the owning repo or sanctioned hub category. Prefer concise guidance with links to optional detail; repair navigation when moving material. |

For changed, uncertain or retired documents, record the source, as-of date,
disposition and reason in the sweep record or existing index. Add an owner,
review trigger or successor where useful; do not invent them or add boilerplate
metadata to every file. Prioritise release/deployment changes, changed APIs,
closed plans, contradictions and heavily used entry points.

## Preserve the record

Classify sections as well as files: a living index can contain frozen history.
Apply the owning policy's schemas and permitted amendments. The following
preservation defaults apply where that policy is silent; they do not impose
particular filenames, status fields or a tracker format.

| Material | Permitted maintenance |
|---|---|
| Living guides, indexes, hub summaries, repo metadata and unreleased CHANGELOG entries | Correct or compact in place after verifying retained information. |
| Plans | Update the established status field with evidence and date; preserve executed, accepted or superseded bodies as records. Compact historical material into a separate summary. |
| Dated audits and experiment/research reports | Preserve original text; correct with a dated follow-up, or an appended note only where local rules permit. |
| ADRs | Dated status-header note only; original body remains unchanged. |
| Dated ops records | Dated supersession note; retain the body. |
| Released CHANGELOG sections | Freeze; put corrections under a new heading, identifying the release that actually carried the behaviour. |
| Work trackers, when present | Update current fields under their schema; preserve dated history. Archive completed entries only under the owning policy. |

Compaction of historical records creates a clearly labelled summary and retains
the complete original in an archive. Never substitute a summary for the sole
copy, erase corrections or make a failed/partial outcome read as success.
Archive only after obligations, provenance and links have been checked using
the [compaction procedure](reference/compaction.md).

## Evidence and authority

Reconcile the workspace's canonical current-state summary, when present,
against primary sources first, then update dependent summaries. Historical
tables and dated entries stay historical. A stale arbiter does not outrank
the source it summarises. A repo without a central summary starts from the
source of each claim; do not create a coordination document just for a sweep.

Source version, built/vendor artefacts, publication and live deployment are
different claims. A migrations directory shows available migrations, not the
applied schema; a wheel directory does not prove what the worker runs. State
what was verified and when; use authorised read-only evidence for live claims.
Recheck external specifications in their primary documentation when relevant.

Re-derive claims received from reports or agents. Enumerate before giving totals;
compare tags with `git rev-parse '<tag>^{commit}'`, not annotated-tag object
SHAs. Read applicable exceptions from the local documentation policy when
those checks matter. In this skill, name sources and decisions rather than
copying mutable versions, counts or branch names.

A sweep does not itself authorise releases, publication, deployment, pushes,
tag/branch changes, version bumps, parked phases, product promotion/retirement,
or live-service, retention and backup actions. Honour existing explicit
authority; otherwise record the finding and continue independent documentation
work. Follow host rules before any host-sensitive action. File genuine code
defects under the owning issue policy; do not refactor code or weaken a
requirement to hide a violation. Create task entries only when local policy
calls for them; do not invent a board in a repo that has none.

## Completion

Review the diff, verify changed claims and links, and run applicable document
guards. Report scope checked, corrections, compacted/archived/moved paths,
measured context change and method when compacting, plus unresolved findings
and skipped checks. Full sweeps use the audit and configured gates in the full
procedure. Never claim a complete sweep from a fast check alone.
