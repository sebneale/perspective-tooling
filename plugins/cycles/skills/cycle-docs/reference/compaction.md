# Compaction and archiving

Use for legacy review, shortening, consolidation or relocation. The outcome is
a smaller normal reading path with an accurate, retrievable historical record.
Saving disk space is not the objective. Preserve the complete original of
historical material; a summary is a derivative, not replacement evidence.

## Select a disposition

Inspect purpose, status, supporting evidence, successors, inbound references
and unresolved obligations. Review older/long-unreviewed documents earlier when
their subject changes frequently. Neither age, length nor lack of recent edits
is a reason by itself to archive.

| Finding | Action |
|---|---|
| Accurate, current and useful | Keep; shorten only if clarity improves. |
| Needed but inaccurate or stale | Update a living document, or correct a historical record forward. |
| Duplicated guidance | Merge unique information into its canonical owner; link from other entry points. |
| Closed, superseded or legacy material with historical value | Produce a faithful compact summary, then archive the original. |
| Mixed current guidance and long history | Keep current guidance and obligations accessible; move historical detail to a linked record. |
| Old but still authoritative, actively used, or status uncertain | Retain; document the reason or evidence gap. |
| Misplaced | Relocate to the owning category/repo, preserving provenance and references. |

A parked, blocked or rejected programme can still contain binding constraints.
Before archiving its history, preserve those constraints in current guidance
and route every unfinished obligation to an existing live plan, issue or board
row. Name its owner/decision gate where recorded; never invent acceptance,
closure, abandonment or a successor. An explicit cancellation is itself a
decision worth preserving.

## Compact without losing the meaning

Read the complete source and all linked corrections/supersession decisions that
affect its conclusion. Use primary evidence for disputed claims. Reconcile an
original error with its correction explicitly; do not repeat the error as fact
or silently erase the fact it was corrected.

The summary must retain, where present:

- Purpose, scope, covered dates and the status **as of** the source record.
- Decisions and identifiers, rationale, material alternatives rejected and why.
- What was completed, failed, cancelled, deferred or never started; distinguish
  release, publication and deployment.
- Key results with units, denominators, conditions and uncertainty; preserve
  negative results and limits that change the interpretation.
- Binding constraints, exceptions, risks and unresolved obligations with links
  to their current owners/trackers and any actual successor.
- Source paths, relevant commits/evidence and later corrections sufficient to
  find and assess the original claim.

Remove repeated framing, duplicated tables, routine progress narration and logs
whose useful conclusions are retained with evidence links. Keep exact commands,
definitions, thresholds or examples when readers need them to act correctly.
Do not replace clear prose with cryptic abbreviations or dense tables merely
to meet a token target. Some local repetition is useful for a self-contained
procedure; avoid forcing readers through many tiny files.

Use the existing document shape when possible. A historical summary can be as
small as:

```markdown
# <Topic> — historical summary
Status: HISTORICAL SUMMARY — covers <period>; summarised <date>.
Sources: <links to full records and corrections; original paths and provenance>.
Current guidance: <canonical successor link, or explicit evidence gap>.

<Outcome, decisions and rationale, key evidence and limits.>
<Remaining obligations and their live destinations, or evidenced closure.>
```

Use a concise entry in an existing index for a small record; create a separate
summary only when it improves retrieval. Consolidate related records when their
chronology, provenance and differing outcomes remain unambiguous. Do not create
a summary of a summary when the originals are available. New dated historical
summaries also become append-only after completion.

## Put each layer in its proper home

Follow owning-repo and workspace rules rather than creating a competing
taxonomy. Living repo guides stay with their code; shared plans and audits
use the destinations assigned by local policy. A summary belongs with its subject, linked from the
existing index. Keep it out of active-plan inventories if it is only history.

Archive originals in the owning category's existing archive; if none exists
and local rules allow it, use `<category>/archive/`. Keep original filenames
and enough structure to avoid collisions. Never centralise product histories
in the hub merely for convenience. ADR numbering, retention obligations and
fixed-path consumers may require an original to stay in place: then keep its
body intact, label its status through permitted metadata/indexing, route normal
reading to the summary, and record the physical-move exception.

For historical material misplaced across repo boundaries, preserve a full
versioned copy and its original repo/path/commit provenance in the destination
before retiring the old location. Each repo is independently versioned; a move
must not leave either checkout dependent on an untracked copy elsewhere.

## Archive only after checking preservation

1. Capture original path, owning repo, available commit and a content hash
   before edits/moves; a commit alone does not capture uncommitted changes.
   Draft and check the summary before retiring the original reading path.
2. Map every material decision, outcome, correction and obligation to the
   summary or an explicitly linked section. Compare the summary to the full
   record; preserve details that change a reader's decision. Confirm live
   obligations remain visible from current entry points.
3. Move the complete original without overwriting a destination. Verify its
   content hash; if policy permits a new status note, verify the old body is
   unchanged and record that addition separately. Never rewrite a frozen body
   to fix its relative links or substitute current values.
4. Search inbound references by full path, basename and relevant anchors in
   scoped repos, including scripts and documentation build inputs. Update
   living references and indexes. Frozen citations need a resolvable route:
   use a short old-path stub where permitted, preserve referenced anchors, or
   use the workspace's established archive-path resolution convention. Check
   it actually resolves for the consumer; the convention alone does not make a
   Markdown hyperlink or script work. Preserve outgoing relative-link meaning
   with appropriate layout/compatibility pointers or an explicit original-base
   map. If an exact-path consumer cannot be supported, retain the original in
   place and record why instead of forcing a breaking move.
5. Add a compact archive-index entry with status/covered period, original path,
   archive and summary links, successor if any, and archive date. Reuse existing
   metadata instead of duplicating a second catalogue. Keep historical entries
   intact when refreshing living indexes.
6. Make normal navigation and handovers prefer current guidance and the summary.
   Exclude archived bodies from routine agent reading/search unless history is
   requested; keep an explicit route to include them. Where existing docs build
   or search configuration is in scope, remove archives from default results
   without deleting them. Moving a file alone does not reduce loaded context.

Do not delete historical originals or use git history as their only archive.
Do not alter global discovery rules, fixed entry points, generated PDFs or
release records as a side effect. A published PDF remains a snapshot; link any
new summary/correction separately under the established report conventions.

## Measure and close out

Measure before/after using the same explicit set of normal entry points and
required reads. Include newly required summaries, indexes and stubs; report
archived originals separately. Use an available local tokenizer with its
encoding named; otherwise report words/bytes as a proxy, not an exact token
count. No model inference or new dependency is needed for this measurement.

Report paths measured, method, before/after and savings (or growth), alongside
preservation and link checks. Do not claim token savings just from a rename,
or total-repository shrinkage when the archived originals remain. Prefer the
smallest useful context; no fixed compression ratio overrides fidelity. Leave
already concise material alone. Record incomplete candidates and the reason,
and use the full-sweep close-out only when running that mode.

## Practice behind this procedure

These are writing guidance, not additional workspace policy or mandatory reading per sweep:

- [Write the Docs principles](https://www.writethedocs.org/guide/writing/docs-principles/):
  current, discoverable sources near their code; reduce duplication while
  keeping useful examples and enough context.
- [Diátaxis](https://www.diataxis.fr/start-here/): organise around the reader's
  need; link to deeper explanation when the task does not require it inline.
- [Google technical writing](https://developers.google.com/tech-writing/one/short-sentences):
  remove unnecessary words while keeping sentences clear.
- [Read the Docs deprecation guidance](https://docs.readthedocs.com/platform/latest/guides/deprecating-content.html):
  distinguish obsolete content visibly and preserve routes to current content.
