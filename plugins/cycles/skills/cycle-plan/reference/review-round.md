## Step 3 — review (round n, attempt a)

4. After ledgering `RUN … done/completed`, apply these **gates** and ledger each line:
   `gate.sh $S/round<n>a<a>_stdout.log --sandbox read-only --workdir "$CYCLE_HUB_ROOT" --tier <tier> --exit $S/round<n>a<a>_exit --output $S/round<n>a<a>_second_opinion.md`
   must print `PASS` (on a bwrap count > 0, inspect the log per codex-invocation.md
   R-4(b): helper-origin → void and stop for the approver; assessor-origin → ledger); then
   `"$CYCLE_PYTHON" "$PLAN_REF/validate_review.py" $S/round<n>a<a>_second_opinion.md --round <n> --mode raw --cite-backing --object <label>… [--prior <ids>]`
   must exit 0 (round 1 takes no `--prior`). For later rounds use the exact `prior_open` list from the previous round's latest roundstat JSON
   for both `--prior` and the reviewer's `{{PRIOR_SUSTAINED_IDS}}`.
   It includes supervisor-closed IDs awaiting reviewer closure. The review must also not
   describe browsing, delegating or generating media. A failed gate = invalid
   attempt: keep the files, ledger the reason, log a completed explicit run with `explicit_run.sh reject "$S" <id> --why gate` or `invalid-review`, recommission as attempt a+1
   (for a structure failure, copy the prompt and append a one-line defect
   note). Invalid attempts are never adjudicated.

## Step 5 — convergence

- **Severities** are defined in the reviewer prompt: BLOCKER — executing as
  written violates a standing constraint, fails, or pre-empts a decision reserved to the approver
  (a PROVISIONAL `D-` entry on its recommended default, marked as such, does
  not pre-empt anything; hiding the decision or writing it as binding does);
  MAJOR — an executor must guess something that changes what is built or
  verified; MINOR — everything else. Adjudication may re-grade a finding with
  a stated reason. Each sustained finding also gets a cost class ([autonomy.md](autonomy.md)).
- **Material** = a sustained-class BLOCKER whose correction has not yet been
  marked PRESENT-AND-SOUND and accepted in a later valid review. MAJOR and MINOR
  corrections close on Opus's own verification, ledgered with
  evidence.
- Round 1 is a full review. Every later round is **closure-focused**: the
  closure table for every prior sustained-class ID, plus new findings only at
  BLOCKER or MAJOR (the template's round-≥2 block says so). After the stall and small-correction rules below, run round n+1 iff
  n is below the cap (`rounds=N`, default 5; D-MIX-8, 2026-09-21) and round n
  either sustained a new BLOCKER or MAJOR or left any closure row NOT-LANDED
  or REGRESSED; a NOT-LANDED row alone continues the cycle. No mid-cycle stop for a decision that
  provisional-decisions.md can carry. Rounds beyond the cap only by the
  approver's explicit commission (a numbered addendum raising the cap).
- Converged: a valid round with nothing material. Unconverged at the cap:
  list every outstanding ID (unverified BLOCKER corrections and unresolved
  current-round BLOCKERs). Never converge by fiat.
- Final `Status:` lines, literally:
  - `Status: OPEN — reviewed (cycle-plan: <R> rounds, <a>/<b> sustained); revision <K>, awaiting <approver>`
  - `Status: OPEN — unconverged after <R> rounds (cycle-plan); outstanding: <F-ids>; revision <K>, awaiting <approver>`
  - `Status: OPEN — UNREVIEWED (cycle-plan: <reason>); revision <K>, awaiting <approver>`
  - `Status: CLOSED — accepted by <approver> (<PR/merge/release>); was: <prior reviewed text>`
  A CLOSED line is written only on the approver's closing commission;
  a cycle never closes a plan on its own.
  Appended ` | <key>: …` segments are permitted: implementation writes `execution`
  and the review receipt writes `merged`; neither approves; other segments remain the approver's.

  `<R>` = valid rounds; `<a>/<b>` = sustained-class over total findings of
  the last valid round; `<K>` = final revision.
  For reviewed, unconverged and UNREVIEWED outcomes, write the next-session hand-off with the literal Status and applicable paste commands (or `none — <reason>` when no command can continue), and print the provisional-decision digest; further rounds still require an addendum raising the cap.


## Round statistics, stalls and stops

Use the round number n for every file in a round and a for its valid review attempt. All input files below are in the working set. Use absolute paths in script calls.

| | cycle-plan | cycle-implement, item k | cycle-review | cycle-spec |
|---|---|---|---| --- |
| Stem | `round` | `item<k>_xrev` | `adjudication` | `round` |
| Valid review | `round<n>a<a>_second_opinion.md` | `item<k>_xrev<n>a<a>_second_opinion.md` | `snapshot<n>a<a>_second_opinion.md` | `round<n>a<a>_second_opinion.md` |
| Adjudication | `round<n>_adjudication.md` | `item<k>_xrev<n>_adjudication.md` | `adjudication<n>.md` | `round<n>_adjudication.md` |
| Supervisor closure | `round_closure<n>.md` | `item<k>_xrev_closure<n>.md` | `closure<n>.md` | `round_closure<n>.md` |
| Parts | `round<n>_parts.txt` | `item<k>_xrev<n>_parts.txt` | `parts<n>.txt` | `round<n>_parts.txt` |
| List once per part | Every `### Phase <n>` number in the reviewed snapshot, plus `summary`, `decisions`, `gates`, `scope`, `gaps` | Every item ID of the commissioned phase in the manifest. List the reviewed item plain, accepted items as settled and all others as unreviewed. | Every path label in `git diff --name-only <base>...<head>` at the reviewed head, plus `assessment`. In fix rounds mark previously reviewed parts untouched by the delta settled. | Every clause ID and all seven section names in the reviewed snapshot, plus `Not%20specified`. Encode section-name bytes outside the label alphabet as %XX (space = %20). |
| Earlier object for introduced | Valid attempt's snapshot in round n−1 | Patch frozen for cross-review round n−1, or its frozen assessment for an assessment finding | Tree reviewed in round n−1, as `<commit>:<path>`, or the frozen assessment used in round n−1 | Valid attempt’s spec snapshot in round n−1 |

A PR path label uses its first component, or its first two under `packages/` and `plugins/`. Encode each component byte outside `A-Z a-z 0-9 . _ @ + -` as `%XX` with uppercase hex. Use one label per line. Append a literal tab and `settled` for unchanged accepted coverage or a tab and `unreviewed` for a part never reviewed. Sort numbers numerically, then other parts in byte order.

In every PR review round, including the first, update the working copy `$S/assessment.md` for the current head with that head’s facts file. Run `rounds.sh facts --verify "$S/assessment.md" <facts>` before copying. On success copy the working assessment to `$S/assessment_round<n>.md` and run `checkpoint.sh freeze "$S" "$S/assessment_round<n>.md"` before review. For each same-round correction, verify and freeze a fresh `assessment_round<n>_r<k>.md` the same way and use that copy for review, stat and later pointers. Use that frozen copy as the reviewer's assessment. In a round without a reviewer pass it to stat as `--assessment`. In every reviewer round pass the validated response as `--review`.

Write one adjudication line per finding, and one CLOSURE line per reviewer closure row:

```text
<ID> — SUSTAINED|SUSTAINED-AS-MODIFIED — severity=<BLOCKER|MAJOR|MINOR> cost=<CHEAP|EXPENSIVE(...)> disposition=<fix|backlog|ask|stop> [locus=<label>] [introduced=<yes|no|unknown> prior=<pointer|none> [at=<pointer>]] [recurs=<ID>] [origin=pre-existing] [ruling=addendum<k>] — <evidence>
<ID> — REJECTED — <reason>
<ID> — CLOSURE — <PRESENT-AND-SOUND|NOT-LANDED|REGRESSED> — <ACCEPTED|DISPUTED> — <evidence pointer>
```

For each sustained BLOCKER or MAJOR copy the first locus from the heading (after any object prefix), or supply it if absent. Use `<part>[/<sub>]` without whitespace or commas. The longest listed part at a slash boundary or the end owns the finding. Set `recurs=<ID>` when the finding cites an earlier ID for the same defect. For SPLIT, origin and ruling follow [autonomy.md §§1–2](autonomy.md).
From round 2 open the earlier object in the table and search by content because lines move. For unchanged evidence write `introduced=no prior=<earlier object>:<lines>`. For changed evidence write `introduced=yes prior=<earlier object>:<lines>`. For absence use `introduced=yes prior=absent:<earlier object> at=<current object>:<lines>`. For a path missing in the earlier tree check `git cat-file -e <commit>:<path>` and cite that object and the current path. Lines are numbers or ranges separated by commas. When the place cannot be identified write `introduced=unknown prior=none`. Never guess. Omit both tokens in round 1.

Copy the reviewer's verdict into CLOSURE. Only accepted PRESENT-AND-SOUND closes the ID. For a later reviewer with open IDs give the brief the previous roundstat JSON's `prior_open` IDs and pass the comma-separated list as `--prior <ids>` to the validator. Text case `pr_snapshot_refresh`: another actor moves the head, or a base move changes the PR diff. Review the whole refreshed snapshot in the next round n of the same set. If the previous round’s latest JSON lists open IDs, start with their closure table. If `prior_open` is empty, start with the object lines and validate with `--prior none`. New findings start at F<n>.1 either way.

A supervisor closure contradicted by the next review or a recurring finding counts as open at the earlier close.

After each adjudication write the parts file, then run:

```text
rounds.sh stat <S> --stem <stem> --round <n> (--review <file> | --assessment <file>) --adjudication <file> [--closure <file>] --parts <file>
```

Ledger its ROUNDSTAT line verbatim. From round 2 run `rounds.sh stall <S>` and take the ordered steps below. Whenever a closure file is written later, rerun stat with that file and ledger the new line and, from round 2, check stall again before starting another round. A FAIL stops the step until corrected. Never ledger it as a result. For example, supply the missing adjudication for `FAIL closure row unadjudicated: <ID>` and check the route and severity for `FAIL closure not eligible: <ID>`.

### Small corrections

Run `rounds.sh delta <S> --kind code --from <sha|tree> --to <sha|tree> --triggers <file>` with the current classifier checklist (add `--repo <id>` for a member repo), or `rounds.sh delta <S> --kind plan --from <snapshot file> --to <revision file>` on set copies. Delta and facts require Git 2.41 or later. Older Git exits 2.
Measure the whole span since the last reviewer read the object. Only `size=small special=no` permits lighter closure. Ledger `delta-review <stem> <n> supervisor <DELTA line>` before writing the closure rows. Otherwise use the ordinary route. A BLOCKER always returns to the reviewer wherever the route has one.

| Cycle | From last reviewed object to current object | Supervisor action |
|---|---|---|
| cycle-review | Reviewed head to pushed fix head | Rerun affected checks there. Close each verified MINOR or MAJOR with basis `delta-small` and no reviewer launch. |
| cycle-implement | Tree of reviewed patch to tree of new patch | For a CHEAP MAJOR rerun affected checks and require `TESTED-BYTES match` on the new patch before closing with `delta-small`. Direct MINOR verification uses `minor-verify`. |
| cycle-plan | Reviewed snapshot to revision | If the round sustained no BLOCKER, verify every closure and write one `plan-verify` row per corrected MAJOR or MINOR. End rounds and record `reviewed` once all closures verify and no BLOCKER remains open. |
| cycle-spec | Reviewed snapshot to revision | At full depth follow cycle-plan. At light depth, after the single round, verify every correction and close it with `plan-verify` regardless of change size. A sustained BLOCKER raises the depth before closure. |

Write one evidence row per verified finding in the supervisor closure file:

```text
<ID> — SUPERVISOR-CLOSED — basis=<plan-verify|minor-verify|delta-small|no-reviewer> — <capture path> <sha256>
```

Name the capture in the set and its SHA-256. In a round without a reviewer re-verify the fix and use only `no-reviewer`, at any severity. No reviewer closure rows exist there. Carry `prior_open` into the next fix brief.

### Act on stall in order

1. On `pass=due`, split open MINORs and verified pre-existing findings under [autonomy.md §§2,4](autonomy.md). Verify pre-existing evidence with `git show <base>:<path>`. Keep a BLOCKER or MAJOR open unless its split has a numbered ruling. Run stat on the intended dispositions before filing, file immediately under §4 and apply eligible small closures to remaining fixes. Ledger `STALL-PASS round=<n> split=<k> stepped=<k>`, rerun stat, ledger its ROUNDSTAT and rerun stall.
2. On the STALL line's `stop=due`, ledger `STALL-STOP round=<n> ids=<ids>` using ROUNDSTAT's persist list. This test applies even on STALL no.
3. On the CHURN line's `stop=due`, ledger `STALL-CHURN round=<n> loci=<part>[,<part>]`. Copy the loci field exactly. For bounded output copy both fields: `STALL-CHURN round=<n> loci=@<count> rs=<12hex>`. Ledger both due stops before stopping once. Each of the three ledger events occurs at most once per set. Otherwise continue under the existing caps.

At either stop publish `Stop: decision`. In the leading five-field `## Decisions` entry, list applicable options below by number and in a few words on `Options:`. Put the chosen one on `Recommended:`. Paste the continuation command. Use `## Next` for evidence only. Give each persisting finding's ID chain, severity, cost and evidence paths. Copy the ROUNDSTAT lines. Write the full table with `rounds.sh stall <S> --table "$S/<stem>_table<n>.md"` and freeze the file. In `## Next` always give the table path and SHA-256 and copy its final `converged:`, `unstable:` and `unreviewed:` lines as printed. Include the whole table when NEXT fits its section budgets. To fit, first omit sub-label rows, then omit rows for parts without an open or new BLOCKER or MAJOR. Keep the finding chains. Point to the frozen table in the decision block under [stops.md](../../cycle-checkpoint/reference/stops.md). Identify unreviewed parts as not yet reviewed. Choose the split if CHURN names a part and another has converged. Otherwise explain the choice from the table evidence.

1. Split the unstable part out. Move it and its findings to a follow-on plan, item or separate PR. Proceed with the converged part.
2. Run one more fix round after a fresh design pass on the named section or item.
3. Split the persisting finding to a follow-up and proceed with approval. A PR carrying an unfixed BLOCKER or MAJOR gets no cycle merge request.
4. Narrow scope by removing the affected item or phase.
5. Accept as written with the risk recorded. Use a PROVISIONAL entry in a plan and retain CHANGES-REQUIRED in a PR.
6. Stop work.

Record the answer in a numbered addendum. Each split option names `<gate name>-SPLIT` and each affected finding by its one ID: `F<r>.<k>` for plans, `item<k>/F<r>.<n>` for items or `S<n>.F<n>.<k>` for PR review. Follow [autonomy.md §4](autonomy.md#4-backlog-filing). A split taking an open BLOCKER or MAJOR proceeds only with that gate and those IDs in the addendum. Use whole IDs. Quote carried rulings on lines beginning with `>`. Stat ignores those lines, including after leading whitespace. Only the unquoted binding for the current set authorises the split (§2).

### Text cases

- `d6_stop_locus_table_split_first` — At either STALL-CHURN or STALL-STOP, file every listed part and its introduced counts, and copy all three closing lines.
  Recommend from the table and offer “Split the unstable part out” first. A part with an open BLOCKER leaves only after a numbered `<gate name>-SPLIT` addendum names its ID.
- Standard PR, small non-special MAJOR correction: rerun checks at the pushed fix head.
  Ledger the delta and close with a delta-small row without launching a reviewer.
- Same fix touching `gate.sh`: the delta is special.
  Launch the delta reviewer.
- BLOCKER on a reviewer route: even a small non-special fix returns to a reviewer.
  Require an accepted PRESENT-AND-SOUND row.
- Quick PR, any tier (quick is off in this release): launch no reviewer.
  A BLOCKER closes only with an eligible no-reviewer row citing the matching capture.
- Standard PR, docs-only diff: launch one routine reviewer, Sol pr-review when eligible and otherwise implementation-reviewer-sonnet.
  Pass its validated response to stat with --review.
