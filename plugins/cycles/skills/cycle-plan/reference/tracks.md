# Delivery tracks

For supervisor effort use [claude-roles.md](claude-roles.md). It does not depend on the track.

Before preflight, validate any explicit `track=quick|standard|full`. For any other value stop with exactly `track must be quick, standard or full. Nothing was started.`

At workspace resolution, cycle-docs resolves the profile's Tracks row once as described in [hub-context.md](hub-context.md) and writes the resulting `CYCLE_TRACK_*` lines in a `## Bindings` block in the working notes or sweep record. This is its frozen block. Use that record in place of a ledger for track decisions and the TRACK line.

The delivery rules below apply only when the frozen `## Bindings` contains `CYCLE_TRACK_MIN`. Without it, follow the skill's existing procedure unchanged and give the argument no further effect. An invalid row freezes a full minimum and empty remaining track values, so the set is activated.

## Framing and reclassification

Cycle-docs starts with the frozen row's minimum as its floor and runs no classifier. Hand over a `/cycle-review` command carrying `track=<recommended>` for the delivery PR under Resume and hand-off below. Cycle-review classifies and reviews that PR.

For cycle-plan, cycle-implement and cycle-review, at framing use the planned-path classifier and supervisor checklist in [hub-context.md](hub-context.md).

Before a measured classification, do the repository stop and match the names from `git diff --no-renames --name-only -z <base>...<head>` against the exclusions. This lists both the old and the new path of a renamed file. If a name matches, do not run the classifier. Take the floor full and stop for the approver, naming the paths. The numbered addendum names the delivery route. Then continue with the filtered patch only. The repository stop, lexical and resolved match and rename and copy check in [tier-procedures.md](../../cycle-review/reference/tier-procedures.md) apply here to cycle-plan, cycle-implement and cycle-review. In cycle-implement do them in step 2.5, with or without a Tracks row, before the item patch is frozen or read. The item is only staged there, so use `git diff --cached --no-renames --name-only -z <parent>` and `git diff --cached --name-status -M -C --find-copies-harder -l0 -z <parent>`. In cycle-plan and cycle-implement a match is a stop only, and no filtered patch is made. Work on that path continues only when the commission or a numbered addendum grants it by name. Such a grant covers the item patch, the phase patch and their reviewers only when it says so. Otherwise stop before the patch is frozen. The same rule holds at each later reclassification. Without a match, nothing changes.

For review of an existing PR use its actual base and head.

Select the higher of the floor and the commissioned track. Without a request on a fresh commission, recommend and ask as described in Recommend and ask below. Record `TRACK commissioned=<c> floor=<f> effective=<e>` in the ledger and show it in the first message when raising a request (use the chosen value for an uncommissioned selection).

For `route=collect`, a literal collect value is the branch. For a wildcard, the approver names the branch in the commission or as `base=` and it must match the glob. Without a matching name, stop at framing with a decisions-first hand-off. Cycle-plan passes the branch as `base=`. Cycle-implement compares the recorded base with that branch at framing and at every reclassification. On mismatch stop before item work or, on reclassification, before publication with a decisions-first hand-off. Never change the recorded base. Cycle-review holds a PR whose base differs from the required branch as a reserved effect below, naming the publish paths as `<paths>`. In all three skills the collect-base rule exempts only a release PR the approver names as such in the commission or a numbered addendum. Apply the other holds on either delivery route.

In the three cycles that run the classifier, reclassify on the measured change before each commit and before publication using the frozen bindings and updated checklist. Keep the highest of the existing effective track, the commissioned or chosen track and the new floor. Record any rise with the TRACK line and meet the higher track's plan, commission and review obligations before proceeding. If the required plan is missing, stop before item work with a decisions-first hand-off asking for a governing plan.

`track.sh candidate <S> --planned <file> --triggers <file> [--repo <id>]` reports eligibility for the expected fix. Supply its planned paths and line counts and its trigger checklist. It uses the classifier rules without the profile minimum. Exceeding either frozen quick limit adds `quick-files` or `quick-lines` at standard. With no reasons the candidate is quick. The answer exits 0 and carries no route. The running cycle still uses its floor or higher.

## Recommend and ask

Apply this only to a fresh commission of cycle-plan, cycle-implement, cycle-review or cycle-docs with frozen `CYCLE_TRACK_MIN` and no `track=`. Never question an explicit `track=`. Re-invocation and checkpoint resume keep the saved track and ask nothing (see Resume and hand-off below).

Before framing, the supervisor recommends a runnable track at or above the floor. For cycle-docs, ask after workspace resolution freezes the bindings. Before reading a PR diff here, do the repository stop and the name checks from Framing and reclassification. After a match the floor is full, and only the names or the filtered patch may be used. Assess what is known from the request text, named paths or PR diff, the frozen `CYCLE_TRACK_FULL_PATHS` and `CYCLE_TRACK_STANDARD_PATHS` globs, the quick and standard size limits and whether the work is expensive to undo.

Offer every runnable track at or above the floor. Include quick only when runnable and at or above the floor. If only one track remains, ask nothing, state the track in the first message and ledger `TRACK asked=single track=<t>`.

Otherwise ask once with AskUserQuestion under the header `Track`. In the question text, name quick when it is off and each track below the floor, explaining each omission. Put the recommended track first, label it `(Recommended)` and give a one-line reason drawn from the request. End each option's description with its trade-off.

- full: Most thorough: independent review of every item and the phase bug check. Takes significantly longer.
- standard: Independent review where a change is expensive to undo, supervisor acceptance elsewhere. Faster than full, with slightly more risk.
- quick: Fastest: supervisor checks only, no independent review. Highest risk of missed errors; use only for small fixes.

The answer becomes the commissioned track. Ledger `TRACK asked recommended=<r> answer=<a>` before the existing `TRACK commissioned=<c> floor=<f> effective=<e>` line. The floor and raise-only rules still apply.

If no answer is possible because the run is non-interactive or the question tool is unavailable, use the recommendation, ledger `TRACK asked=unanswerable recommended=<r>` and say so in the first message.

The `TRACK asked…` lines are ledger-only. A quick record's `## Track` section copies only the `TRACK commissioned=<c> floor=<f> effective=<e>` line.

## Obligations

Every track keeps R-1 and host checks, Appendix B, the pre-capture guard and captures, write-scope gate, gate.sh for every Codex run, all applicable per-commit check sets, tested-bytes lines, exact-path commits and author checks.

The Quick column defines the follow-on plan only. No set runs it or writes a quick record in this release. Every activated floor is at least standard.

| Skill | Quick (off) | Standard | Full |
|---|---|---|---|
| cycle-plan | Fixed redirect to `/cycle-implement "<what>" track=quick`. Commission and criteria stand in for plan. | Sol assembles. Fable only for a recorded design gap. Astra reviews under phase 6 rules and existing caps. | Current procedure. |
| cycle-implement | One item, commission with at least one criterion, each naming a check command. Supervisor verifies every criterion against captures. No independent item or phase bug review. Combined record. | Governing plan required. Independent item review for expensive-to-undo items. Other items use supervisor acceptance below. | Current procedure, every item reviewed. |
| cycle-review | Supervisor's verified assessment using the docs-only procedure at any tier. Approver merges. Post-merge audit belongs to the follow-on. | Diff sets tier, routine floor for code. Docs-only gets one reviewer on the routine route. One independent PR review and adaptive fix rounds. Approver merges. | Independent review at every tier, docs-only on the routine route. Current procedure with `action=merge`. |
| cycle-docs | Corrections within limits, PR and supervisor assessment. Approver merges. Post-merge audit belongs to the follow-on. | PR reviewed at its tier. Approver merges. | Current procedure with `action=merge`. |

Inspection scope for cycle-docs remains governed by `mode=`. “Approver merges” means the approver commissions cycle-review for that specific PR with `action=merge`, or merges it personally on the forge. No track gives a cycle any other merge authority.

### Standard supervisor acceptance

For a cheap-to-undo item without an independent reviewer, keep isolation, measurement, gate, write-scope controls, protected captures, criterion checks and a full patch read.

1. Verify raise-only classification and the undo decision against the measured patch.
2. Run cycle-implement's [tested_bytes.sh](../../cycle-implement/reference/tested_bytes.sh) with the item worktree, expected parent and frozen patch, in that order. Require a `TESTED-BYTES match` line.
3. Freeze the attempt-specific assessment and its evidence.
4. Ledger `NO-REVIEWER item<k> track=standard undo=cheap class=<files>/<lines>` using the measured class.
5. Apply Step 2.8 only with ACCEPTED, green required checks and equal tested bytes. An item raised to expensive owes its independent reviewer before phase close. If the item is already committed, the reviewer reads a fresh detached checkout at the item commit with the frozen patch and assessment. A sustained BLOCKER or MAJOR becomes a fix item in the same phase.

## Quick record validation

Run `track.sh record-check <file>` with `CYCLE_PYTHON` set to a usable Python interpreter. A valid record prints `RECORD ok` and exits 0. The first defect prints `RECORD fail why=<code>` and exits 3. Invocation errors and unreadable files exit 2.

- `title` or `status` identifies a malformed opening title or Status line, respectively.
- `section-missing`, `section-repeated`, `section-unknown`, `section-empty` and `section-order` identify an absent, duplicate, unrecognized, empty or misplaced section, respectively.
Quote each commission line with `> `, including headings and lines starting with C-numbers. Put the unquoted criterion lines below the quotation.

- `criterion` requires a unique C-number with text. `track` requires a valid TRACK line.
- `numstat` and `name-status` identify missing or malformed tab-separated Git blocks.
- `verification` requires five fields and a commissioned criterion. `command`, `capture` and `result` identify empty fields. `sha256` requires 64 hexadecimal digits. `verification-missing` means a criterion has no row.
- `pr` requires one populated PR line. `audit` requires the template’s exact audit line alone.

## Reserved effects

At every effective track, cycle-review checks the current PR before any merge pre-send receipt or request, whoever opened it. Check the classifier route and parse the NUL-delimited records from `git diff --name-status -z <base>...<head>`. Compare both names of a rename. Hold for any of the following:

- Classifier `route=hold`. After a name match the classifier does not run. The route named in the numbered addendum then takes its place, here and in the collect-base rule. Without a named route, hold.
- A deletion or a move into an archive path. An archive path contains a directory named `archive`, `archives`, `archived` or `history`, or is a destination the documentation policy names as an archive.
- An added, changed, renamed or deleted profile or policy path. These include every path under `.claude/cycle/` (including another host's profile), the bound profile and policy files, and the files named by the frozen profile's Write classification, Read denylist or Protected metadata roots rows. Only this profile and policy rule exempts paths under `.claude/cycle/next/` and the bound backlog index (`CYCLE_BACKLOG_INDEX`).
- An added, changed, renamed or deleted path the supervisor matches against frozen `CYCLE_TRACK_HOLD` using the Tracks glob rules in hub-context.md. The classifier does not perform this comparison.

For a held PR always send no request. When the other gates pass, end VERIFIED with `merge: not requested — reserved effect (<paths>)` in Delivery. If another gate fails, keep its verdict and also name the held paths in Delivery. When the blocker acknowledgement hold also applies and the remaining gates pass, end VERIFIED with both Delivery lines. Acknowledgement does not release a reserved effect. Only a numbered addendum under the approver's gate naming the held paths, or the approver's own merge on the forge, releases the hold. An addendum permits the ordinary gates to proceed. An `action=merge` commission never releases the hold.

## Resume and hand-off

For cycles with a working set, carry one `track=<effective>` token in RESUME Workers and repeat it in the hand-off's plan, implement, review or docs command when it resumes or continues the same set. Read the saved value with `checkpoint.sh get "$S" track` (full when absent). On re-invocation retain it when no track is supplied. Before proceeding, refuse a lower request with exactly `track is <effective> for this set and cannot be lowered.` Ledger a raise with the TRACK line.

A command that resumes or continues the same set keeps `track=<effective>` and adds no `Track:` line. The same rule applies when re-invoking the same cycle for the same plan, PR or set chain, even if it starts a new set (cycle-review filing-only `<V1>_filing<k>`, re-review `<V>_r<k>`, ruling `<V>_ruling<k>` or a new `<V>` at a new date or head, such as VERIFIED followed by `action=merge`). Only a command for a different cycle type (for example, plan to implement or implement to review) carries `track=<recommended>` and a `Track:` line. The supervisor assesses the recommendation for that cycle and never goes below the floor or the effective track of the set that writes the hand-off. Put the following line first under `## Next` in `NEXT.md` so the approver can edit the value before pasting. Cycle-docs, which writes no NEXT.md, puts the line in its completion output directly before the `/cycle-review` command and ahead of the `/clear` advice.

`Track: <recommended> recommended (<reason>); alternatives: <track> (<trade-off>), …`

## Text case

`quick_request_raised` — For each of cycle-plan, cycle-implement, cycle-review and cycle-docs, a quick request with frozen standard minimum and standard floor shows `TRACK commissioned=quick floor=standard effective=standard` in the first message and ledger (for cycle-docs, in the working notes or sweep record). Follow Standard. For cycle-docs the starting floor comes from the frozen row, and its delivery hand-off carries `/cycle-review` with `track=standard` for classification and review of the PR. In cycle-implement without a governing plan, lead the hand-off with the decision to commission a plan and stop before item work. Without the frozen minimum, follow the skill's existing procedure unchanged.

`unset_track_asked` — On a fresh cycle-implement commission without `track=`, with frozen standard minimum and quick off, the supervisor offers only full and standard, puts the recommended option first with the label `(Recommended)` and states in the question that quick is off. The answer becomes the commissioned track.

`resume_keeps_track` — On re-invocation without `track=` for a set whose RESUME carries `track=full`, the supervisor asks nothing and continues at full.
