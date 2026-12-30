## Phase close, record, terminal stops, resume

Before every record/bookkeeping commit below, verify each owning checkout's
recorded branch and expected HEAD. Recheck branch identity after application.

- **Phase close**: when `$S/notes.md` exists, apply the following notes reads. List headings with `grep -n '^## ' "$S/notes.md"`. With no headings, read the legacy notes whole.
  Otherwise read any lines before the first heading with `sed -n "1,$((first-1))p" "$S/notes.md"` when `first > 1`.
  Select every section whose heading names the phase or one of its items. Expand ranges such as `DEV-1..7` in the phase's RESUME.
  If any decision, finding, deviation, risk or item IDs are cited, use one lookup over all cited IDs, `grep -n -F -e "$id1" -e "$id2" … "$S/notes.md" | cut -d: -f1` (one `-e` per ID), and select every section containing a returned line number.
  Read each selected section once with `sed -n "${start},${end}p" "$S/notes.md"` from its heading to just before the next (use `end='$'` for EOF).
  Use `checkpoint.sh last "$S" "item<k> commit "` for one item's commit receipt. See [closeout.md](closeout.md) for phase verification, exact-path bookkeeping and post-commit checkpoint/delivery ordering.
- **Terminal stop** (`stopped at <gate>`, `incomplete — escalated: <ids>`):
  run closeout.md for the actual partial state; `checkpoint.sh resume-set "$S" <block-file>` → `checkpoint.sh write` → write NEXT citing it → `checkpoint.sh next`, then commit the record with the exact hub hand-off path
  and permitted bookkeeping immediately; a product commit awaiting its
  record commit is reconciled forward on resume, never rolled back.
  Use the literal stopped/incomplete state; after commit checks, ledger the
  hash outside RESUME, publish only accepted work/records to a draft PR under
  existing authority and record pending delivery/CI. Retain the pre-commit snapshot. Notify, print Decisions and Paste, then release last under [stops.md](../../cycle-checkpoint/reference/stops.md).
- **Cycle completion**: final `checkpoint.sh capture "$S" final` and `--compare` over all baselined
  repositories; confirm each commit's path set with `git show --name-only`;
  verify all six close-out categories and existing-document reconciliation;
  complete publication or explicitly record `pending`, with PR URL,
  final pushed SHA and CI evidence. At `complete` only, before the terminal
  record commit is pushed, decide readiness eligibility:

  1. Every phase promised by the whole PR is complete.
  2. Every item is ACCEPTED with independent review or, with frozen `CYCLE_TRACK_MIN`, by standard supervisor acceptance with its `NO-REVIEWER` line ledgered and no reviewer owed.
  3. No pending ESCALATE disposition or open BLOCKER/MAJOR.

  The terminal record commit carries `PR ready eligibility: yes — conditions 1–3 met`
  or `PR ready eligibility: no — <unmet condition>`. When eligibility is yes,
  the pre-push NEXT names the review command below without a draft precondition.
  After the terminal record push and body refresh, check condition 4: remote
  head equals the final pushed SHA. When conditions 1–4 hold, read the current
  title with `pr-read` and compare it with the plan's `PR title:` row under
  Branch and delivery, ignoring the adapter's draft marker (Gitea `WIP: `).
  Run one `pr-update pr=<n> draft=false`, including any title correction in
  that same call so the title equals the declared title; then `pr-read` proving
  `draft == false` and that the title equals the declared title. Retain the
  comparison, update and read-back receipts. Record
  `PR title: <title> (matches plan | corrected)` with the applicable result.
  `matches plan` means equal after removing the adapter's draft marker.
  With no such plan row, send no title in the ready update and record
  `PR title: <title> (no plan title)` from read-back; still prove `draft == false`.
  Record condition 4, the update and read-back in the ledger, PR body and final
  output as `PR ready: yes — read back draft=false at <sha>` or
  `PR: draft — ready transition failed: <reason>`, without an extra commit.
  Eligibility `no` or condition 4 false uses the failure form with reason
  `not attempted — <unmet condition>`, for example
  `PR: draft — ready transition failed: not attempted — condition 4: remote branch moved`.
  Unsupported, refused or still-draft results also use the failure form.
  After a failed or not-attempted transition, refresh `$S/NEXT.md`,
  without another commit. Only an attempted transition that is unsupported,
  refused or still draft after the update carries the exact next-review
  precondition `after the draft flag is removed from PR #<n> (<reason>)`.
  Eligibility `no`: the precondition names the unmet condition. Condition 4
  false: the precondition is reconciling the PR's remote branch under the
  shared lifecycle (Resume below). Neither requires manual draft removal.
  A `<reason>` carried into a NEXT precondition names no SHA and avoids the
  words HEAD, head and detached. `checkpoint.sh next` validates the refreshed
  `$S/NEXT.md` and republishes the hub working-tree copy, which stays
  uncommitted. In a claimed set the command records `NEXT <sha256> own`. Append that receipt manually only on a reported append failure. Without `.owner/`, ledger the printed result. The next session's `next=` names that hub
  copy. cycle-review's carried-NEXT check verifies the PR-head blob against the
  earlier committed `NEXT` ledger receipt (before the record commit), and the
  refreshed `$S/NEXT.md` against the later receipt, and records this expected difference as
  `carried NEXT <C>: refreshed after record commit (ready transition <result>)`;
  `<result>` is the PR-body result text after `ready transition ` (for example
  `failed: <reason>`). Implementation records no `carried NEXT` line,
  and the refreshed NEXT is not a carried-NEXT failure.
  After read-back (or a not-attempted result), add the result to the PR body,
  re-freeze `$S/pr_body_<repo-id>.md`, and send a separate body-only `pr-update`
  from that file, then read it back. This is not the ready/title update and
  requires no extra commit.
  Never claim ready without read-back; stopped/incomplete work stays draft.
  Report remote CI independently; it does not hold readiness. Complete
  implementation is not proof of green CI, merge, release or deployment.
  Pending required delivery remains incomplete
  in the delivery state, independently of the implementation outcome;
  the final states are `complete`, `stopped at <gate>` and
  `incomplete — escalated`.
  For a ready PR, the NEXT Paste line and the final output's Next command
  block name `/cycle-review <PR URL> action=merge root=<root> next=<hand-off>` as the
  next step (D-CSC-3: merge is cycle-review's default for a cycle PR;
  `action=review` is the exception; `action=` is always written, D-QT-1: the block is printed at
  every terminal state, resume command first when stopped or incomplete).
  Do not invoke cycle-review from here. End with
  `Recommended: /clear before running it.` (D-CSC-9).
  Remove the fixed worktree and give it up ([fixed worktree holder](boundaries.md#fixed-worktree-holder)), unless uncommitted work in it is still needed.
  For complete, `checkpoint.sh resume-set "$S" <block-file>` → `checkpoint.sh write` → write NEXT citing it (Paste may be `none — <reason>`) → `checkpoint.sh next`; close any fulfilled input via `checkpoint.sh next --close <dest> "$S"`. Include exact hub paths in the existing terminal record commit; after checks and delivery/receipt steps, ledger hashes outside RESUME and run `checkpoint.sh clear "$S"` to remove registrations and release the claim. The last pre-commit snapshot is final.
- **Governing plan**: suffix its `Status:` with ` | execution: <state> (<C>)`
  and append one `## Execution` entry; never imply approval. `<C>` is the cycle ID itself: a link may
  follow `(<C>)` but never replaces it. Before the terminal record commit, put the cycle ID and the paths
  into this command and require exit 0:
  `grep -m1 '^\(- \)\?\(\*\*\)\?Status:' <plan> | grep -F ' | execution: ' | grep -qF '(<C>)'`.
  At `complete` only, require also:
  `[ "$(grep -cE 'PR ready eligibility: (yes — conditions 1–3 met|no — .+)' <record>)" = 1 ]`.
  cycle-review's receipt appends the merged segment; never pre-write it. The plan's branch/PR
  mapping remains the delivery identity. Branch pushes/PR updates use recorded
  authority; merges, tags and deployment retain their separate gates.
- **Resume**: follow cycle-checkpoint's resume protocol and bounded notes reads.
  Read the cursor with `checkpoint.sh get "$S" Cursor` for structured RESUME. Reconcile any worktree commit without a
  canonical application (`git log` both sides) before anything else; verify
  recorded branch identity and reconcile PR/remote head under the shared
  lifecycle before publishing or launching another item; then
  continue from the last complete stage (`prompt-frozen / launched / gated /
  measured / assessed / reviewed / committed / phase closed / record
  committed`).

