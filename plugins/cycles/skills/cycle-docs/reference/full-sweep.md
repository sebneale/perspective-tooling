# Full documentation sweep

Read [SKILL.md](../SKILL.md) first and resolve [workspace context](workspace-context.md).
Scope is the selected root and resolved repository inventory; honour a narrower
request. Read each repo's applicable rules before working there. Use
[compaction and archiving](compaction.md) for lifecycle work.

## 1. Inventory and establish evidence

Capture each repo's working-tree status so unrelated edits remain identifiable.
Enumerate tracked documents with `git ls-files` and candidate paths with
`rg --files`; include relevant untracked drafts without silently staging them.
Do not recursively load ignored data, backups or whole archives.

Run the configured fast documentation check and retain its baseline, or record
manual coverage when no checker exists. Inspect the check's coverage rather
than treating it as a universal validator. Build
a compact working inventory: path/owner, purpose, living or historical status,
evidence/as-of date, duplication/successor, proposed disposition and reason.
Group unchanged material; do not publish a redundant catalogue of every file.

Verify the claims in scope against the appropriate source:

| Claim | Evidence |
|---|---|
| Source version and dependencies | The project's package/build manifests, version declarations, lockfiles or constraints, relevant code and tests |
| Release contents | CHANGELOG, release commit and peeled tag commit; packaged artefacts when relevant |
| Available migrations or staged runtime artefacts | Migration files or package/image metadata; label these as available/staged |
| Publication or deployment | Dated publication/deploy evidence; current authorised read-only observations for a present-tense live claim |
| Plan/issue/task outcome | Implementation and acceptance evidence, decisions and close-out records |

Do not read secrets to infer runtime state. If current evidence is unavailable,
label the last verified state and the gap. Historical evidence establishes its
own observation date, not an indefinite claim about today.

## 2. Reconcile current guidance

Reconcile any canonical current-state summary named by local policy first,
then dependent entry points and metadata. Without one, verify claims directly
against their sources. Preserve historical rows and dated entries. Check
coordination items, when present, for duplicate IDs, valid links and honest status.

Check file maps, command examples, API/config references, architecture and
workflow guidance against their implementations and contracts. Inspect relevant
script comments too. Distinguish intended requirements from current behaviour:
document a deviation and file the code defect rather than rewriting the rule
to endorse it. Do not execute a mutating example just to verify its syntax.

## 3. Review relevance and compact context

Identify active reader needs and canonical sources. Look for duplicated facts,
obsolete handovers, superseded recommendations, completed runbooks, abandoned
drafts and large histories embedded in entry points. Use status, successors,
references and change history as evidence; age is a review signal only.

Apply [the compaction procedure](compaction.md) to eligible material. Keep
needed definitions, operating steps, exceptions and current obligations easy
to retrieve. Record retained candidates and why, including older material that
still governs a decision. Do not archive an active or parked obligation as if
it were completed.

## 4. Correct placement and plan status

Use the selected workspace and owning-repo rules to route misplaced documents.
Keep repo knowledge with its owner; use a hub destination only when local
policy assigns it there. A standalone repo needs no hub-level taxonomy.
Review destinations, original paths, inbound references and outgoing relative
links before moving anything.

Verify each plan's established status field against actual outcomes; date
corrections while preserving the record. Read the owning archive policy and
update its living inventory when plans move. Compacted terminal plans may
be archived with citations preserved under its current policy. Record moves
and summaries without rewriting the index's earlier archive-move history.

## 5. Reconcile work records

Compare behaviour-changing commits since the last applicable sweep with each
repo's changelog and issue tracker, where present. Check resolution fields against release
evidence. Record missing shipped behaviour under a new CHANGELOG heading;
never edit a frozen release section.

Keep release, publication and deployment states distinct; not every library
release needs deployment. Check active board fields against the latest comments
and evidence. An old comment may still be correct. Append corrections rather
than rewriting history; do not close an obligation because its plan moved.

Use local tracker schemas and cross-repo issue-routing rules. Link implementing
issues from coordination records when required. Update existing entries; add
future work only when local policy calls for it. With no tracker, record the
finding in the sweep result; do not install a new issue or task system.

## 6. Verify

Review changed claims against sources, then verify summary fidelity, archived
originals, links/anchors, indexes and affected documentation guards. Check that
the normal reading path loads concise current guidance and retrieves history
on demand. Report context measurements using the compaction procedure.

Re-run the applicable documentation checks. Resolve in-scope failures;
report pre-existing or out-of-scope failures separately without claiming green.
For a full sweep, run the full-sweep gates required by local policy; required
gates must pass before committing under this workflow. Keep output for the close-out and report actual
skips. If a gate fails, fix documentation defects in scope and record remaining
blockers; do not start unrelated implementation work or claim completion.

Focused maintenance uses applicable documentation/link checks and repo-required
gates; it does not inherit the full-sweep gate just by reading this reference.

### 6a. Publication drift

Where local policy designates a publication channel for maintained documents
and supplies a read-only drift check, run it after the sweep's changes are
recorded and report its result in the close-out; items awaiting publication are
follow-ups, not gate failures. Publishing to that channel is a separate action
under the authority local policy names; a sweep does not perform it.

## 7. Record and land

Write a concise dated audit at the destination prescribed by the owning policy,
or report in the response if no stored record is required. Include scope and evidence, corrected drift,
compaction/move mappings and preservation checks, context measurements,
issues/tasks, incomplete work and residual risks. Record discarded findings
only when they would otherwise recur. Link details instead of pasting logs.
Use a new dated follow-up if that audit is already frozen.

Update affected existing indexes, trackers and coordination records. Keep
future work uncommissioned. Commit only sweep changes per repo when authorised
by the request/workflow, following its commit conventions. Never include
unrelated dirty-tree edits. Pushes and release ceremonies require their own
existing authority.

## Interpretation checks

- Plan/audit body versions describe their time; verify present-tense claims and
  status separately. Resolve paths using the record's owning repo and local
  path convention.
- Read recorded dependency holds, intentional tracker exclusions and sanctioned
  architecture exceptions from local policy before filing apparent violations.
- Enumerate tag types before counting and peel annotated tags before comparing
  release commits. Read branch names from git; older records can correctly name
  a former branch. Publication cannot be proved from local refs alone.
- Use the locally required runtime and lint targets; broadening lint to unrelated
  trees creates out-of-scope findings. Run checker fixtures against a scratch
  copy through the checker's supported interface; do not mutate real repos to
  manufacture drift. Read local historical examples only when needed.
