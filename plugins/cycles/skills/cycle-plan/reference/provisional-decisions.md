# Provisional decisions — carry, do not stop (D-MIX-10, 2026-09-21)

An undecided matter that surfaces while drafting or adjudicating is not a
reason to stop the cycle. The supervisor records it as a `D-<slug>-n` entry
with `Owner: <approver>`, chooses the recommended default, writes the plan as
if that default were decided, marks the entry PROVISIONAL and continues. The
approver rules on expensive entries at the end of the cycle from a plain-English
digest; the digest counts CHEAP defaults and points to their record. They need no answer.

## What may be carried provisionally

Design, scope-within-mandate, sequencing, verification-method and
acceptance-detail choices whose alternatives can be stated and whose
recommended default has a defensible reason. Nothing in
[reserved-authority.md](reserved-authority.md) is ever adopted provisionally:
approval, commissioning, caps, tiers, efforts, merges, releases, publication,
host changes, waivers and anything the hub profile reserves still stop for
the approver. A matter too underspecified to give a defensible default is
asked about before drafting, as before. **A decision needed to resolve a
sustained BLOCKER is asked at once** (stop, hand-off, numbered addendum),
never carried on a default; only MAJOR- and MINOR-driven or design choices
carry (D-QT-5, 2026-09-23).

## Entry format (in the plan's decisions section)

```text
D-<slug>-<n> — PROVISIONAL (recommended default adopted <date>; owner <approver>)
Question: <one plain sentence: what has to be chosen>
Why it arose: <drafting gap | round <n> finding F<n>.<k> | source anchor>, in plain English
Options: (a) … (b) … (c) …
Adopted: (<letter>) — <why it is the recommended default, one or two sentences>
The plan under this default: <what the plan does because of it, plain English>
If you choose otherwise: <what changes per alternative — sections, phases, effort, risk>
Cost to change later: CHEAP | EXPENSIVE — <one plain sentence: what undoing it would take once the work is built>
```

Classify reversal cost using R1–R3 in [autonomy.md](autonomy.md#1-cost-tests).
Entries from before 1.13.0 without this field print in full in the first
group and count as needing a ruling, including for the next-command
precondition; no standing by commission.

Write for the approver, not for the cycle: no ledger jargon, no attempt IDs,
no validator terms. A reader who has not followed the cycle must be able to
rule from the entry alone.

## During the cycle

- The reviewer prompt lists provisional entries separately from binding ones
  (second-opinion-prompt.md). A provisional default, marked as such, is not a
  BLOCKER for "pre-empting a decision reserved to the approver"; a hidden
  decision, or a default written as if binding, is.
- A round finding that disputes the default itself is adjudicated on the
  evidence like any other: if the reviewer shows the default violates a
  standing constraint or cannot execute, switch to the next best option,
  record the switch in the entry and keep it PROVISIONAL — unless the
  finding is a sustained BLOCKER, which is asked at once instead (D-QT-5);
  otherwise reject the finding as relitigating a carried decision.
- A new provisional entry in a later round is added the same way; the
  revision that adds it is part of the ordinary revision pass.
- Ratified, changed and withdrawn entries from an earlier addendum are never
  reopened provisionally.

## At the end (converged, unconverged at the cap, or UNREVIEWED)

1. Print the **decision digest** in the final output with these two groups:

   ```text
   Decisions that need your ruling (expensive to change later): <n>
   None — nothing here needs your ruling.
   Defaults adopted for you (cheap to change later; no answer needed): <m>
   ```

   The first group prints each EXPENSIVE entry in full, in ID order, followed
   by `D-<slug>-<n>: ratify | (letter) | other: <text>`. Use the `None` sentence
   only when this group is empty. The second gives the CHEAP count and a record pointer. An entry without a cost field prints in full in the first
   group and counts as needing a ruling, including for the next-command
   precondition.
2. The hand-off opens with `## Decisions`: every owed ruling or gate, grouped by shared answer under the nine-entry limit in stops.md, otherwise `none`. Put the number of adopted defaults and the record location in `## Next`.
3. The plan's `Status:` remains `awaiting <approver>`; plan approval,
   implementation commission and every ruling are reserved. Reserved matters
   never carry at either cost. An EXPENSIVE entry requires the approver's words
   in a numbered addendum; silence or a commission never ratifies it, and an
   unruled EXPENSIVE entry holds dependent phases. An explicit implementation
   commission on a plan whose digest listed a CHEAP default lets it stand:
   implementation records
   `stands by the approver's commission of <date>; not separately ruled`
   and does not stop for it. The approver may overturn a CHEAP default at any
   time. The approver's verbatim rulings become the next numbered addendum:
   a ratified entry becomes binding with the ruling date;
   a changed entry is applied in one revision pass under the ordinary
   revision rules. A substantive change (a different option, not a wording
   ratification) voids the earlier reviewed/converged state for that plan:
   its `Status:` becomes `revised, unreviewed since revision <K>` until a
   further round reviews it, which needs the cap to allow it or the addendum
   to raise the cap. Review evidence for one option never covers another.

## In cycle-implement and cycle-review (D-QT-4, 2026-09-23)

The same carry applies inside an implementation or review cycle, so that a
choice with a defensible recommended default costs the approver one digest
line at the end instead of a stop mid-cycle.

- **May be carried** only after classification as CHEAP: a plan gate marked
  `pending` whose entry names a recommended default; a deviation inside the
  commissioned phases that has a defensible default, stays on the cycle
  branch and is reversible by
  reverting the item's commits; the approach for a cycle-review fix when the
  sustained finding admits more than one fix.
- **Still stops**: an unruled EXPENSIVE choice (hand-off, numbered addendum
  and ruling before dependent work); anything reserved-authority.md or the
  profile reserves —
  a merge outside the commissioned `action=merge`, push beyond the cycle
  branch, tag, release, deploy, host/GPU or protected-surface changes, trust
  changes, cap/tier/effort changes, waiving a failed gate, check or probe,
  ESCALATE at a cap, and any decision that resolves a sustained BLOCKER
  (D-QT-5: the approver rules on blockers; MAJOR/MINOR fixes carry). No
  default exists for these.
- **Merge is not held** for a carried entry: a cycle-review commissioned
  with `action=merge` merges once every gate passes, and the digest names
  the commits a ruling against the carried option would revert on the
  target. The approver's rollback after a merge is a revert, not a reopen.
- **Recorded** in the entry format above: in the execution record (implement)
  or the audit report's `## Decisions` (review). Use two groups in that record or report:
  in group 1, `<n>` counts unruled entries only; EXPENSIVE choices ruled
  in-cycle follow the unruled entries with their addendum number and without
  the `ratify | (letter) | other` answer form. CHEAP carried defaults appear
  in group 2 with the rollback commits.
  Each recorded entry names its rollback commits. In final output give EXPENSIVE entries in full and the CHEAP count with a record pointer.
  The D-QT-4 conditions (reversible on the cycle branch, inside the
  commissioned envelope) rule out R1 only; test R2 and R3 before a carry.
  An EXPENSIVE result stops for a ruling.
  CHEAP carries do not hold an otherwise permitted merge.
- **Ruling**: the approver's verbatim rulings become the next numbered
  addendum. A changed entry is applied by reverting the named commits and
  re-running the item; acceptance evidence for the carried option never
  covers the replacement.
