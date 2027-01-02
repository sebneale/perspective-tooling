# Autonomy — cost and disposition

## 1. Cost tests

The approver’s yardstick is the only one: a fix is **EXPENSIVE** when doing it, or a choice when undoing it, would take a very large, complicated piece of work; everything else is **CHEAP**. Apply three questions in order:

1. **Reserved?** A reserved choice stops for the approver. A finding whose only fix is reserved is EXPENSIVE and takes its severity’s EXPENSIVE cell. Cost never grants authority.
2. **Gate?** A failed required check, probe, model or protection gate blocks as today. A finding whose non-fix leaves a gate failing must be fixed before close.
3. **Cost.** Default CHEAP; classify EXPENSIVE when a named indicator applies.

| Indicator | EXPENSIVE when | Required assessment |
|---|---|---|
| F1 design | Fix needs unsettled architecture, contracts or acceptance design | It cannot be expressed using only the sustained finding and existing acceptance criteria, or would itself be an implementation deliverable. Planning redesign within its mandate is CHEAP; F1 applies there only outside the mandate. |
| F2 scope | Fix writes outside the frozen write surface | Identify the outside-purpose/item path, other repository, protected surface or reserved action. |
| F3 budget | Fix cannot be made and verified within remaining caps | More than one worker and one fix round/rework would be needed, or no round remains. **Every finding still open at a cap is EXPENSIVE by F3.** |
| F4 proof | Existing required checks/probes cannot verify the fix | It needs new test infrastructure or an unauthorized live action. |
| R1 not revertible | Reversing the choice exceeds reverting own commits and rerunning the affected item | External data/published state or interfaces require other people or repositories to adapt. |
| R2 wide | Reversal redoes more than one accepted item or phase, or redesigns a contract accepted work relies on | Count the items, phases or sections whose acceptance evidence would be void. |
| R3 proof | Existing checks cannot verify reversal | Apply the F4 test. |

Unsure after the indicators → one second opinion; still unsure → EXPENSIVE. Cost never changes severity. Regrading severity requires its own evidence.

The supervisor alone classifies every sustained finding at adjudication. Keep the parsed prefix and append the new tokens:

```text
<ID> — SUSTAINED|SUSTAINED-AS-MODIFIED — severity=<BLOCKER|MAJOR|MINOR> cost=<CHEAP|EXPENSIVE(...)> disposition=<fix|backlog|ask|stop> [locus=<label>] [introduced=<yes|no|unknown> prior=<pointer|none> [at=<pointer>]] [recurs=<ID>] [origin=pre-existing] [ruling=addendum<k>] — <evidence>
<ID> — SPLIT — origin=<stall-split|pre-existing> [ruling=addendum<k>] — <reason>
```

Use `origin=pre-existing` when a `git show <base>:<path>` anchor verifies the finding predates the change. Use `ruling=addendum<k>` to cite the numbered split authorization. Use SPLIT to dispose an earlier round’s ID to backlog. See review-round.md for the other tokens and CLOSURE.

REJECTED findings carry no cost. The severity/cost/disposition triple also appears in audit Findings and dispositions, execution Issues and plan round summaries. A reviewer may remark on size only inside `Recommended change:`; reviewer output and validator grammar do not change.

## 2. Disposition matrices and reconciliation

**Split gate.** A BLOCKER or MAJOR needs the approver’s numbered addendum naming the item under `<gate name>-SPLIT` (append `-SPLIT` to the profile’s approval gate label) before a backlog disposition or nonblocking filing. This covers stall splits, round or attempt caps, escalations, close-out and bugs found outside the item’s scope during a cycle. Run `rounds.sh stat` on the intended finding disposition before filing. For a BLOCKER or MAJOR bug, the supervisor first checks that a ledgered addendum contains `<gate name>-SPLIT` and the bug ID. After filing, `stat` confirms the ruling through the `FOLLOWUP` line. `FAIL split needs addendum: <ID>` stops that path. Without the ruling, retain the last disposition, list the item as open in the record, keep the matrix verdict (`CHANGES-REQUIRED`, ESCALATE or unconverged), file nothing and ask the approver at the next stop with the split as an option. Every question offering a split names `<gate name>-SPLIT` and identifies each finding by its one ID from §4 for a same-set answer, or as `<record-id>/<ID>` after a terminal stop whose answer a new set carries. If a new set answers a same-set question, apply the binding line under Review MAJOR ask stop.

**cycle-review**

| Severity | CHEAP | EXPENSIVE, including open at round 4 |
|---|---|---|
| MINOR | Fix in a fix round; apply review-round.md closure rules | Backlog; review may close and merge under `action=merge` |
| MAJOR | Fix in a fix round, as MINOR | By indicator, below: only F2/F3 → keep fixing (wider scope, rounds 5–6); any F1 or F4, or no indicator can be named → stop and ask; otherwise (reserved-only, not widenable or open after round 6) → backlog only with ruling; `CHANGES-REQUIRED`, no close or merge |
| BLOCKER | Determined fix: obtain reviewer closure, or verified no-reviewer closure on a route without a reviewer, then hold merge for acknowledgement. A needed choice is asked at once. | Stop now; no fix round for any finding; backlog only with ruling; `CHANGES-REQUIRED`; no merge |

**cycle-implement**

| Severity | CHEAP | EXPENSIVE |
|---|---|---|
| MINOR | Rework; direct supervisor verification, no further reviewer round | Backlog at close-out; ACCEPTED may use the reviewed patch |
| MAJOR | REWORK and closure round unless eligible for delta-small | ESCALATE, preserving its reserved disposition, plus backlog only with ruling |
| BLOCKER | Determined correction: REWORK and reviewer closure round; name it in the summary, with no extra stop. A needed decision is asked at once. | ESCALATE plus backlog only with ruling |

**cycle-plan**

| Severity | CHEAP | EXPENSIVE |
|---|---|---|
| MINOR | Correct in revision pass | Named plan follow-up; round may converge |
| MAJOR | Correct; supervisor verification closes it | Defensible default: PROVISIONAL entry classified by reversal cost. No default: stop and ask. |
| BLOCKER | Correct; later valid review closes it. Needed decision: ask at once. | Stop and ask at once |

Caps remain reserved and unchanged, with one exception the approver ruled on 2026-11-18: review four fix rounds, or six while an F2/F3 MAJOR is open (the extension below); implementation four cross-review rounds and three attempts; planning five rounds. At review round 4, open MINORs go to backlog and cycle-review §4 continues on the current head; an open BLOCKER means `CHANGES-REQUIRED` plus backlog only with ruling; an open MAJOR takes the MAJOR row (open at a cap is F3).

**Review MAJOR extension** (the approver's 2026-11-18 ruling, replacing the 1.13.0 backlog rule). Record every indicator that applies to a sustained review MAJOR classed EXPENSIVE (`cost=EXPENSIVE(F1+F3)`), then take the first route that matches:

1. **Ask** — F1 or F4 applies, alone or beside others, or no indicator can be named after the second opinion: the ask stop below. Extra rounds and wider scope never settle a design or supply proof.
2. **Extend** — only F2 and/or F3 apply and the fix stays inside the limits below: `disposition=fix`, using either or both:
   - *Wider scope.* The supervisor alone may add widened paths to a fix round's frozen brief. A widened path is an exact repository-relative file outside the brief's ordinary paths (the files the PR changes and those the governing plan or commission names in scope), in the PR's own repository, committed on the PR branch in this PR and needed by the named MAJOR's fix. Never widened: another repository; a protected surface, a denylisted or excluded path, or anything the profile reserves; a path whose change is a reserved action or crosses cycle-review's boundaries (dependency upgrades, protection, tags, releases, deployment, promotion); a path that would raise the PR's tier when the tier table is re-applied with it. Record each before the brief is frozen as `widened: <finding id> <path> — <reason>` in `state.md` and the ledger (tier-procedures.md). A worker's write outside the frozen brief still rejects the fix.
   - *Extra rounds.* Fix rounds 5 and 6 may run, only while such a MAJOR is open and only for such MAJORs. Checkpoint before round 5 and record `extension: round <n> of 6 — <finding ids>` in `state.md` before each. One worker per round, the applicable closure checks and every other cap are unchanged; a fix needing more than one worker takes one round per worker. The F3 test for a MAJOR is made against the ordinary four rounds; a resume counts rounds from the ledger.
3. **Limit** — neither F1 nor F4 applies, and the only fix is reserved, F2 names a path that may not be widened, or the MAJOR is still open after round 6's delta re-review: `disposition=backlog` only with ruling; `CHANGES-REQUIRED`, no close or merge, after every other fixable finding is fixed. A round beyond six stays reserved, and a later invocation gets new rounds only as a new set under the ordinary set rules (closeout.md, Set identity and re-review).

In rounds 5–6 a new MAJOR from the delta re-review is open at a cap (F3) and takes these routes. After round 6's delta re-review every open MAJOR, new or carried, has its indicators recorded again and takes them in the same order: route 1 before route 3. A new MINOR joins the next extension round's brief only when that round runs anyway, and otherwise goes to the backlog; a BLOCKER takes its EXPENSIVE cell and ends the fix rounds. MINORs alone never open round 5. The extension follows the effective track and the closure rules in review-round.md at every tier. Promotion-class PRs take no extension (promotion.md routes fixes off the PR head): a route 2 MAJOR takes route 3 there; route 1 still applies.

**Review MAJOR ask stop.** Fix every other fixable finding first (the extension included), then end the review with a terminal stop: verdict `CHANGES-REQUIRED`; adjudication `disposition=ask`; no backlog filing for the asked finding; no merge request. The audit report's `## Decisions` carries one unruled group-1 entry per question in the provisional-decisions.md entry format, headed `D-<slug>-<n> — ASKED (nothing applied; owner <approver>)`, with `Recommended: (<letter>) — <why>` in place of `Adopted:`; its options state each fix design or proof route the supervisor can name and always include `defer: authorize <gate name>-SPLIT <record-id>/<ID>, file to backlog and leave the PR unmerged`. `## Findings and dispositions` records `ask <D-id>`, and `## Delivery` records the line below. File the record by the ordinary `CHANGES-REQUIRED` route for its path and use the ordinary terminal close-out; NEXT has `Stop: decision` and every asked id in `## Decisions`, grouped by shared answer when needed under stops.md.

```text
merge: not requested — awaiting ruling <D-ids> (<finding ids>)
```

The next command is `/cycle-review <PR URL> action=<commissioned action> …`, with precondition `after you rule on <D-ids> (<finding ids>); state the ruling when you run it`. The run that carries the ruling is always a new set with its own fix rounds — the standard `<V>` for a new date or head, otherwise `<V>_r<k>` or `<V>_ruling<k>` (closeout.md, Set identity and re-review) — and records the ruling verbatim as a numbered addendum of its commission, prefixing each carried line with `> `. Write current-set rulings without `>`. A ruled question is settled design or proof: the finding, if sustained again, is classed afresh without that indicator and is not asked again on the same question. For any split ruling after a terminal stop, if the new set sustains the same defect, the supervisor adds `<gate name>-SPLIT <new ID> — same finding as <record-id>/<ID>: <evidence>` below the quoted ruling before ledgering the addendum hash, or writes that line in a further numbered addendum. For a carried ruling, `stat` ignores the quoted lines. Only the binding line below them authorises the split. If the match is unclear, ask again. An invocation that carries no ruling follows the ordinary set rules and the question stands. The review never infers a waiver.

Implementation MINORs never open a closure round. A MINOR-only rework consumes the existing three-attempt cap. The supervisor retries within that cap or reclasses EXPENSIVE; at the cap it must reclass. Restore the reviewed patch by recreating the worktree at its parent, applying the frozen reviewed-attempt patch, remeasuring and requiring its SHA-256 to equal the frozen patch. Backlog the MINOR; a MINOR alone never ESCALATEs. BLOCKER/MAJOR open after round 4 still ESCALATE.

Planning round 5 is unchanged: MAJOR/MINOR corrections close on supervisor verification, and only outstanding BLOCKERs prevent convergence. D-QT-5 still asks immediately for a choice resolving a sustained BLOCKER. ESCALATE retains its meaning.

Under `action=merge`, send the merge request only when all existing gates pass, no sustained BLOCKER/MAJOR is left unfixed (backlogged ones included) and no blocker acknowledgement is pending. Backlog MINORs and CHEAP carried defaults do not hold merge. A supervisor on a no-reviewer route applies the same matrix to its own assessment findings.

The blocker hold applies only when a sustained BLOCKER was fixed in this review (the cycle-review CHEAP BLOCKER cell): send no merge request and end with a terminal VERIFIED merge-pending stop, like `user_can_merge unknown`. Set `## Delivery` as below, file the record by the ordinary VERIFIED route for its path (PR-branch, deferred or promotion), and use the ordinary terminal close-out: NEXT published, fix worktree removed and given up, claim released for the hand-off.

```text
verdict: VERIFIED
merge: pending — blocker acknowledgement (<ids>)
```

The next command is `/cycle-review <PR URL> action=merge …`, with precondition `after you have read the blocker summary for <ids>`; that re-invocation, in this session or a later one, is the acknowledgement for the named ids. It follows the same set rules as a re-invocation after any VERIFIED merge-pending stop, re-reads every gate and does not hold again for those ids.

## 3. Cost and recommendation second opinions

For uncertainty about cost or a recommended option, the supervisor may take **one read-only Sol call per adjudication**, batching every unsure item: `--role helper-read --tier medium`, foreground, bounded scope and exclusions. The answer is `CHEAP|EXPENSIVE — <id> — <anchors>` or an option recommendation with reasons. The supervisor opens decisive anchors and records `cost-opinion: <report path> <sha256>`. The opinion is evidence only; it never adjudicates, waives gates, approves or replaces independent review. Codex unavailable or `helper=off` → no opinion; uncertainty means EXPENSIVE.

## 4. Backlog filing

A backlog item is every sustained finding disposed as `backlog`, plus observations already carried beyond the cycle: review `P<k>` lines and implementation Issues/Further-work entries. Write the record evidence first; the issue points to it. Review files ordinary backlog items once after final adjudication/fix rounds and before cycle-review §4.1 (or its promotion/deferred replacement) writes the final audit report, so the report, summary and head review comment contain references. Implementation files at each phase close and terminal close-out, categories 2 and 4. At a stall, file immediately after the split pass decides. In any cycle, including planning, file an out-of-item-scope MINOR bug when found. File a BLOCKER or MAJOR bug outside that scope only once the split ruling is recorded. The post-merge governing-plan merge-facts update in cycle-review's receipt never files: its “not updated” outcomes, except `no governing plan` and `no execution record`, retain failed conditions and owed text in the existing receipt/pending-filing record, NEXT and final output.

The **filing login** is `user=` (`CYCLE_FORGE_USER`) when set; otherwise it is the login the server reports at `auth`. Record it in `$S/backlog/filing_login.txt`, never as the `login` key of `forge_identity.json`, and freeze it for the set; when `user=` is absent, `forge_identity.json` and receipts stay without `login`. Use it only for backlog filing: marker authorship, creator listings and the identity re-check immediately before each issue write. PR operations without `user=` keep their existing behavior.

Filing requires all four conditions:

1. `CYCLE_BACKLOG=forge-issues`.
2. Profile prose grants authority to create issues and comment on them.
3. The selected adapter supports the issue operations.
4. Auth passes, a filing login is frozen and the identity re-check against it passes.

Use the Delivery forge/repository for the repository owning the record, the existing forge receipt envelope and credential/identity rules, and the profile's title and index wording. Missing/`none` tracker retains record-only behavior.

### Granularity and content

Define `<record-id>` as the record file's basename without `.md`. Ordinary review item IDs for titles, markers and searches are the audit report's Findings-and-dispositions IDs `S<n>.F<n>.<k>` (no-reviewer route: the supervisor's recorded `S<n>.F<n>.<k>`) and `P<k>`; ordinary implementation Issues/Further-work entries are numbered `B<n>` in record order across the run, never renumbered or reused. For ordinary filings, create one issue per BLOCKER or MAJOR item, plus one bundle per record for the other items as a checklist. A later phase close finds that record's bundle and comments only missing items into it. A shared record ID never combines unrelated MAJOR/BLOCKER items. Title: `<item or record id>[ (<P-level>)]: <summary>`, subject to profile wording; individual titles carry the item ID and bundle titles carry the record ID. The body contains the record path and PR URL; each item's ID, severity, cost/indicator, claim paragraph, path evidence, recommended change and `blocks close: yes|no`. Include no credentials or excluded content. Every item in an issue body or comment carries its own stable marker line:

```text
cycle-backlog: <record-id> <item-id>
```

The record's bundle issue body also carries:

```text
cycle-backlog-bundle: <record-id>
```

Text case `backlog_snapshot_finding_ids_distinct`: two successive snapshots each have one new finding; the audit records `S1.F1.1` and `S2.F2.1`, producing distinct markers `cycle-backlog: <record-id> S1.F1.1` and `cycle-backlog: <record-id> S2.F2.1`; finding the first never suppresses filing the second.

### Ruled splits, stall splits and mid-cycle bugs

Every ruled split of a BLOCKER or MAJOR caused by this change uses `origin=stall-split` and this filing form at a stall, cap, escalation or close-out. For a split or mid-cycle bug, file one issue per item titled `<record-id> <item-id>: <summary>`. Include record path, PR URL (`PR: none yet` before a PR exists), item ID, severity, cost, `origin: stall-split|mid-cycle-bug`, claim, evidence paths, recommended change and `blocks close: no`. End the body with:

```text
cycle-backlog: <record-id> <item-id>
cycle-track-candidate: <quick|standard|full>
```

Omit the candidate marker without frozen `CYCLE_TRACK_MIN`. Otherwise run `track.sh candidate` on the expected fix paths (tracks.md). Quick is off in this release. Create no forge labels. Check the per-item marker before every write, including at close-out, so an existing filing is never repeated. Apply all four filing conditions and the same login, find-confirm-write, lost-response and pending rules. Place the backlog index line in the next record commit.

After filing or recording the pending outcome, ledger `FOLLOWUP <item-id> <#n|pending-<reason>> origin=<stall-split|mid-cycle-bug> sev=<BLOCKER|MAJOR|MINOR>` in at most 160 bytes. Never ledger a BLOCKER or MAJOR follow-up before the split ruling. Use a one-word or hyphen-joined reason. Use one ID in the title, marker, addendum, `FOLLOWUP` and record entry: `F<r>.<k>` in cycle-plan, `item<k>/F<r>.<n>` in cycle-implement, the audit ID `S<n>.F<n>.<k>` in cycle-review (accepted by `stat` for finding `F<n>.<k>`), or a single non-finding token such as `bug-2` for a mid-cycle bug. Close-out keeps that ID without a `B<n>` marker or another filing.

### Find, confirm, then write

Use `issue-find` on open issues with title IDs, then `issue-read` to confirm markers in the body or any comment, reading the complete comment list (paginated wherever the adapter's endpoint pages). Never rely on `q` body search. For an issue, a comment list shorter than the issue detail's reported comment count is an incomplete read: use the pending fallback, never a write. A marker counts only when the filing login wrote that body or comment; record another author's marker beside the URL, but do not treat it as proof.

1. **Individual issues:** find with this item's ID and read every candidate. If this item's marker is in a body or any comment, write nothing and record the URL. Otherwise, only for ordinary BLOCKER/MAJOR filings when the finding names an earlier item as the same recurring defect, find with that earlier item's ID and read every candidate. Check this item's marker in every candidate's body and every comment before any write; if present, write nothing and record the URL. Otherwise an open match confirmed by the cited earlier item's marker gets `issue-comment` with this item and its marker. Without that confirmed match, `issue-create` creates this item's issue.
2. **Bundled items:** find with the record ID and read every candidate to confirm the bundle marker. A confirmed bundle gets one `issue-comment` containing only missing items and their markers; if none are missing, write nothing. Without a confirmed bundle, `issue-create` creates the checklist with all item markers and its bundle marker.

Several confirmed candidates in either route → use the lowest-numbered and list the others in the record. Re-check the server-reported login against the filing login immediately before sending each create or comment; refusal records `backlog: pending — identity mismatch` under the pending fallback. Read back every write with `issue-read` and retain credential-free receipts. A recurring-comment rerun must follow the earlier-item route even when the new item's title-ID search returns nothing.

### Unknown or lost responses

Before each `issue-create` or `issue-comment`, record the attempt stamp with the attempted target in `$S`: the title for a create, the issue number for a comment. Before retrying an unknown or lost response, rediscover through every route the write could have landed on: `issue-find` with this item's ID, the earlier item's ID on the recurring route and the record ID on the bundle route; then `issue-read` every returned issue number. For a lost comment, also read the recorded issue number directly. A marker in the body or any comment proves that item's write landed: record the URL and do not repeat it. For a bundle, check every attempted item's marker and write only missing items under the ordered rules above.

A lost create has no issue number to read directly. Also list open issues with `created_by=<login>&since=<recorded attempt stamp>`, without `q`, through every page, and confirm markers by `issue-read` on every candidate; the login is the filing login. If a returned issue carries this item's marker in its body or any comment, the create landed and no further write is made. If completed rediscovery finds no candidate carrying it, one new `issue-create` is allowed. A failed or incomplete read is not evidence of absence; use the pending fallback after bounded waiting. A lost comment with no marker after completed rediscovery may retry only the missing items through the same confirmed-target rules. Record the attempt stamp and attempted target again before every retry.

### Records, index and pending fallback

Record each item as `backlog: <issue URL>` or `backlog: pending — <reason>`; summaries give one line per item. Review head comments and implementation PR bodies use `backlog: #<n>`. Never place a newly filed issue after a closing keyword in PR bodies, comments or commit messages; check the frozen PR body for these references.

When `CYCLE_BACKLOG_INDEX` is set, the index line is `#<n> — <title>` plus source record, placed where the profile names, in the record commit: review's PR-branch record commit or implementation's measured phase/terminal bookkeeping. Unset means no index line. It is never part of the post-merge receipt or a pending-filing manifest; those manifest entries remain whole files, end appends and stubs. In that case record the owed text. If the PR never merges, the issue still exists and the record identifies its branch-bound index line.

If no login can be observed, record `backlog: pending — no filing login` under this fallback. A missing or `none` Backlog tracker row is record-only: no prepared body, no `backlog: pending` line and no NEXT entry. Missing grant, unsupported adapter, unavailable auth, no filing login, identity refusal or server error after bounded waiting saves the prepared title/body at `$S/backlog/<item>.md`, hashes it, and records `backlog: pending — <reason>` in the record, summary and NEXT. This alone never stops a cycle, never counts as filed and never changes a verdict. Do not automatically retry pending items in a later cycle.

## 5. Plain-English summaries

Use heading `## Plain-English summary` exactly once, as the first `## ` section, directly after title and Status and before everything else. Status placement stays unchanged: audit Status remains line 3; the plan retains its first Status line.

Bound the summary to 25 lines and 300 words, with short everyday sentences and no ledger terms, attempt IDs or validator terms. IDs may follow plain statements in brackets. Every statement and number restates the technical body; introduce no new claims. The supervisor writes it last after that commit’s body is final, checking worker-supplied prose.

| Document | Lead-ins, each once; `none` where empty | Update rule |
|---|---|---|
| Plan | **What this plan does** · **What it leaves out** · **What you need to decide** — expensive entries individually and cheap-default count · **Review so far** | Every revision and final gate; after the final round, only the last two lead-ins may change mechanically |
| Execution record | **What was implemented** · **Fixes made along the way** · **Left for the backlog** · **Decisions taken on defaults** · **State and next step** | Replace at phase/terminal record commits, with `As of:`; everything below remains append-only |
| Audit report | **What this change does** · **What the review found** — BLOCKER first · **What was fixed in the review** (naming any widened files) · **Left for the backlog** · **Outcome and next step** | Write once with the record; end with the exact receipt-pointer sentence below |

Audit summary ending:

```text
the merge receipt, when there is one, is the `Merged:` line at the end of this file
```

Audit receipts remain append-only; they do not rewrite the summary. Apply the close-out limit in [stops.md](../../cycle-checkpoint/reference/stops.md). Each cycle’s final output opens with the same summary, before result lines, digest and Next command. A run that writes no record or audit report of its own (a cycle-review filing-only run) prints no summary. When a review merges after writing its audit report, the final output adds one plain sentence directly after the summary stating the merge outcome; the file's summary is not rewritten. Verbatim plan rounds, item cross-reviews and review snapshots get no summary; their audit-header/verbatim-delimiter contract stays unchanged. Pre-1.13.0 documents are not retrofitted.
