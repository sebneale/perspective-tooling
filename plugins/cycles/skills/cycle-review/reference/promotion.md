# Promotion review contract

## Classification and authority

At framing use `pr-read`, `discover` and forge `protection-read` for head and base to classify the actual (head ref, base ref) pair from forge facts, independently of the profile.
A ref is protected iff `protection-read` for that ref reports `protected=true` from either source; an `unavailable` or `ref_state=absent` receipt classifies nothing and the review stops as `BLOCKED — classification unavailable`. A terminal record under a login that cannot push the hub default follows the pending-record paragraph in [Findings and records](#findings-and-records).
Promotion-class iff the base is a protected non-default branch, OR the head is a protected branch, OR the head matches `release/*` or `hotfix/*` (non-empty remainder).
This includes a back-merge into the default. Everything else, including cycle/feature → default and stacked PRs onto unprotected branches, is ordinary and follows the existing procedure unchanged.
The optional [Promotion grammar](../../cycle-plan/reference/forge.md#promotion-grammar) only lists allowed edges/methods; it never decides class. Absent line → every promotion-class PR refused with `reason=absent-profile-line`.

A promotion-class merge requires literal `promotion=<head>→<base>` in the commission, using the actual head ref; ASCII `->` is accepted. The pair must equal `pr-read`'s pair. A pattern such as `release/*` is not a commissioned head.
Refuse absent/mismatched/pattern commissions as `unnamed`, unlisted edges as `unlisted`, failed source checks as `ancestry:<check>`, unavailable or overridden methods as `method-unavailable`; absence of the profile line always uses `absent-profile-line`.
Use exactly this refusal template:

```text
promotion refused: PR #<n> <head>→<base> reason=<unnamed|unlisted|absent-profile-line|ancestry:<check>|method-unavailable>; commission must name promotion=<head>→<base> and the profile Promotion: line must list that edge
```

The PR stays open under `action=review`; a promotion-class PR is never merged by `Delivery: merge=default`.

## Edges and merge verification

Positions: b1 = default/development, b2 = pre-release, b3 = release. The profile's listed `<m>`/fallback for the edge is its method; the table shows the example line's values; release/hotfix patterns and targets come from the profile. Match exactly one listed edge; never substitute the Delivery default. `tags=<bN>` identifies the tag branch, not tag authority for this review.
Run source/ancestry checks at framing and again at the pre-merge re-read, using freshly fetched refs and forge head/base facts. `invariant` means the workspace's chain-invariant check, if its profile names one, must PASS.

| Edge (head→base) | Method | Source/ancestry checks | Check-name (in order) |
|---|---|---|---|
| b1→b2 | ff-only | `merge-base --is-ancestor <base_sha> <head_sha>`; `invariant` PASS | `base-ancestor`, `invariant` |
| b2→b3 | ff-only | `merge-base --is-ancestor <base_sha> <head_sha>`; `invariant` PASS | `base-ancestor`, `invariant` |
| `release/<v>`→b2 | ff-only | `merge-base --is-ancestor <head_sha> <remote>/b1`; `merge-base --is-ancestor <base_sha> <head_sha>` | `release-dev-ancestor`, `base-ancestor` |
| `hotfix/<slug>`→b3 | ff-only | `merge-base --is-ancestor <remote>/b3 <head_sha>`; base == current `<remote>/b3` tip | `hotfix-prod-ancestor`, `hotfix-base-tip` |
| b3→b2 | ff-only, then `merge` on 405/422 refusal | head is current `<remote>/b3` tip; verify `<M>` by method actually used | `back-head-tip` |
| b2→b1 | ff-only, then `merge` on 405/422 refusal | head is current `<remote>/b2` tip; ledger `PROMOTION method=<used>` | `back-head-tip` |
| anything else promotion-class (feature→b2, hotfix→b1, release→b3, b1→b3) | — | refused: `reason=unlisted` | — |

A failed source/ancestry check refuses with `reason=ancestry:<name>`.

Only a listed fallback is permitted; never override an edge's method. On a promotion-class PR, a first method that the re-read repository settings show as not enabled is the promotion refusal with `reason=method-unavailable` before any request; no fallback follows, because a listed fallback follows only a server 405/422 refusal of the first method. A listed fallback is not substitution: on 405/422 from the first method, re-read repository `allow_*` using the [adapter mapping](../../cycle-plan/reference/forge/gitea.md#merge-method-mapping) and re-check unchanged head/base before exactly one fallback request; not enabled → the refusal above with `reason=method-unavailable`, no request. Ledger `PROMOTION method=<used>`. Fallback 405/409/422, or 409 at any step, is `BLOCKED` with the server message; no third request or head retry. A 403 at either step is the [human-merge stop](../../cycle-plan/reference/forge/gitea.md#human-merge-stop). Preserve each pre-send/outcome receipt; verification selects the pre-send named by the outcome’s `request=`, never the refused first method. Verify the forge method actually used with the forge contract, never the Delivery default. Reviewed head SHA must equal the merge request's `head_commit_id` and, for ff-only, `<M>`; for a `merge` back-merge verify `<M>^2 == <H>` (and the forge contract's first-parent check).
Any moved head, including an ordinary b1 commit, blocks as `BLOCKED — PR moving`; review again at the new head or close and reopen. Other review gates, native approvals and target-history `merge-verify` still bind.

## Findings and records

Fix routing overrides cycle-review §3's PR-head fix procedure:
- b1→b2 or release→b2: fix on b1 and replace the promotion PR; recreate the release pointer at the new b1 ancestor.
- b2→b3: fix on b1, then new forward PRs b1→b2 and b2→b3.
- Hotfix: fix on the unprotected `hotfix/<slug>` branch, then review its new head.
- Back-merge: stop progression for invariant check and forward repair.
No fix round adds a record commit to a chain head.

| Artefact | Ordinary PR | Promotion-class PR |
|---|---|---|
| `<V>_audit_report.md` | PR branch | Profile's hub audit directory, on freshly fetched hub default, D-CSC-1 docs-only commit |
| `<V>_snapshot<n>_second_opinion.md` | Beside audit | Same hub-default commit, beside audit |
| Checkpoint snapshots | `$S` | `$S` |
| NEXT | Hub `.claude/cycle/next/<V>.md` | Same hub path, on hub default |
| Receipt | PR comment and `Merged:` append on hub default, plus the conditional governing-plan update in closeout.md | PR comment and `Merged:` append only; promotion-class is ineligible for governing-plan updates |
| Head-specific summary | `review-post` at head | Same server comment only, no commit |

Hub and member promotion records route alike; member records begin `Promotion record for <o>/<r> PR #<n> <head>→<base>`.
Never commit the audit to the promotion head as part of review or a fix round. The sole record destination is the hub default under the profile's D-CSC-1 docs-only authority, even for member PRs.
For promotion class only, this replaces §4.1's pre-merge record commit: write audit, second opinions and NEXT to `$S`, sha256-ledger and checkpoint them; post the pre-merge head summary as a server comment only.
Commit them once to the freshly fetched hub default after the terminal outcome: `MERGED` after `merge-verify` (including the receipt append), or review-only / blocker acknowledgement hold (`VERIFIED`, `merge: pending — blocker acknowledgement (<ids>)`) / reserved-effect stop (VERIFIED with frozen `CYCLE_TRACK_MIN`) / refused / `BLOCKED` / `CHANGES-REQUIRED`, an ask stop included. Ordinary filing is unchanged. This push runs the push-identity check (with `user=`) of branch-pr-lifecycle.md, then branch-pr-lifecycle.md's author-identity check over the range fetched default..record commit, checks that `git rev-parse <record-sha>^` equals `git rev-parse <remote>/<default>` and `git rev-list --count <remote>/<default>..<record-sha>` prints 1 (the commit sits directly on the fetched tip; anything else stops; never forced), then pushes `<record-sha>:refs/heads/<default>` and verifies the remote ref equals it.
When the promotion head IS the hub default (hub b1→b2), a non-merge filing moves that PR's head. Record the reviewed SHA; any later merge requires a fresh review at the new head, never treating the filing head as already reviewed.
For the hub-default record use checkpoint precondition `<hub root> <hub default branch> <sha> as of <stamp>`; the branch token is free-form, so no checkpoint.sh change is needed.
A record push refused by protection stops the review; never retry on a different head. When the run merged the PR under `action=merge` while the PR has a chain (closeout.md "Chain-covered writes"), the stop and the `BLOCKED` verdict still apply, and the chain's `Merged: <M>` holder manifest written before the push is not withdrawn: it stays owed with `push_permission=true user_can_push=true push_refused=<reason>`, like every owed chain manifest, and no further pending filing is written. For such a run, a refused push of its route (iii) filing commit (closeout.md "Filing-only run and discharge") is a refused record push under this rule: the review stops `BLOCKED` before its record push, with no re-fetch, and is never retried on a different head; every chain manifest stays owed, the holder manifest with `push_permission=true user_can_push=true push_refused=<reason>`, and no further pending filing is written. A promotion-class run with owed manifests pushes its route (iii) filing commit (closeout.md "Filing-only run and discharge") after the terminal outcome, immediately before its record commit, whatever the verdict. A D-CSC-1 delta outside the profile's audit directory and `.claude/cycle/next/**` also stops the review.

Before the terminal hub-default commit, `protection-read` for the hub default must report `user_can_push=true`
for the login. Otherwise the whole terminal record (audit report, second opinions, NEXT and, for `MERGED`, the `Merged:` append and the closed stubs of closeout.md's chain close set (defined under "Filing-only run and discharge")) becomes a pending filing of `kind=record` under
closeout.md "Pending filing", keeping the outcome's own verdict; the terminal server comment on the PR carries
the verdict, the record head it would have recorded, and each entry's path and sha256. "A record push refused by
protection stops the review" applies to a server refusal after a `true` read, never to a read `false`, unknown or
unavailable permission. Discharge follows closeout.md "Filing-only run and discharge": a merged PR by the filing-only
run (`<V1>_filing<k>`), an open PR by hand or by the next review run of that PR that can push the default — on the
same day at the same head after the approver's `Delivery: user=` edit, that run is the re-review set `<V>_r<k>`, never a resume of the producing set.

Pending promotion records by verdict:

| Terminal verdict | Preserved | Server-side | Discharge |
|---|---|---|---|
| MERGED | audit, second opinions, NEXT (`file`), `Merged:` line (`append`), consumed hand-off and, with a chain, closeout.md's chain close set (`close`) | merge-SHA PR comment + pending line | filing-only run (i), hand (ii) |
| VERIFIED (review-only, human-merge stop, reserved-effect stop with frozen `CYCLE_TRACK_MIN`, or blocker acknowledgement hold: `merge: pending — blocker acknowledgement (<ids>)`) | audit, second opinions, NEXT (`file`) | terminal comment with sha256s | hand (ii), next run that can push (iii) |
| refused (`promotion refused: …`) | audit (with the refusal), second opinions if any, NEXT (`file`) | terminal comment with the refusal template | hand (ii), (iii) |
| BLOCKED | audit, second opinions, NEXT (`file`) | terminal comment | hand (ii), (iii) |

## Text cases

Text cases (no promotion executable is bundled):
Fixtures assume `Promotion: chain=dev>staging>prod forward=ff-only back=ff-only|merge release=release/*>staging:ff-only hotfix=hotfix/*>prod:ff-only tags=prod`, with protected chain branches and dev as default, unless a case removes the line.

- Positive `promotion_record_routed_to_default`: hub and member PR variants file audit and second opinions together on hub default; member record has the required prefix.
- Negative `promotion_fix_refuses_head_commit`: a proposed fix/record commit on a chain head is refused; use the fix routing above.
- Negative `promotion_head_moved_blocks_merge`: reviewed SHA differs from current head; `BLOCKED — PR moving`, no merge request.
- Positive `promotion_record_on_default`: NEXT accepts `<root> dev <40-hex> as of <UTC>` for the record branch.
- Positive `promotion_record_deferred_until_terminal`: ledger/checkpoint scratch records and post a comment before merge; one hub-default filing only after terminal outcome.
- Positive `promotion_hub_review_only_filing_moves_head`: hub dev→staging review-only filing moves dev; later merge requires fresh review at that head.
- Positive `edge_dev_staging_ff`: named dev→staging, base ancestor of head and invariant PASS, merges ff-only.
- Positive `edge_staging_prod_ff`: named staging→prod, base ancestor of head and invariant PASS, merges ff-only.
- Positive `edge_release_pointer_ff`: named release/v1.2.3→staging, head ancestor of dev and base ancestor of head, merges ff-only.
- Positive `edge_hotfix_prod_ff`: named hotfix/pin-fix→prod descends from current prod base tip, merges ff-only.
- Positive `edge_back_prod_staging_ff`: named prod→staging at current prod tip, ff-only succeeds and verifies `<M> == <H>`.
- Positive `edge_back_prod_staging_merge_fallback`: named prod→staging, ff-only returns 405/422; listed merge fallback verifies `<M>^2 == <H>`.
- Positive `edge_back_staging_dev_ff`: named staging→dev at current staging tip, ff-only succeeds; ledger `PROMOTION method=ff-only`.
- Positive `ordinary_feature_into_dev`: unprotected feature→dev is ordinary; existing Delivery procedure applies.
- Positive `ordinary_stacked_onto_unprotected`: unprotected feature→unprotected feature is ordinary, unchanged procedure.
- Negative `refuse_unnamed_dev_staging`: no literal commission pair; `reason=unnamed`.
- Negative `refuse_staging_dev_default_base`: staging→dev remains promotion-class despite default base; unnamed pair gets `reason=unnamed`.
- Negative `refuse_release_pointer_not_dev_ancestor`: release head not ancestor of dev; `reason=ancestry:release-dev-ancestor`.
- Negative `refuse_hotfix_not_from_prod`: hotfix head not descended from current prod; `reason=ancestry:hotfix-prod-ancestor`.
- Negative `refuse_feature_into_staging`: named feature→staging is unlisted; `reason=unlisted`.
- Negative `refuse_hotfix_into_dev`: named hotfix/pin-fix→dev is unlisted; `reason=unlisted`.
- Negative `refuse_absent_profile_line`: promotion-class release head with absent line; `reason=absent-profile-line`.
- Negative `refuse_absent_line_dev_staging`: protected dev→staging with absent line; `reason=absent-profile-line`.
- Negative `refuse_absent_line_staging_dev`: protected staging→dev with absent line; `reason=absent-profile-line`.
- Negative `refuse_commission_pattern_form`: `promotion=release/*→staging` cannot name release/v1.2.3; `reason=unnamed`.
- Negative `refuse_method_override`: `merge=squash` cannot override the listed edge method; `reason=method-unavailable`.

Text cases (no forge executable is bundled):
- Positive `promotion_class_from_fallback`: base `staging` via `source=branch-endpoint protected=true`, non-default; promotion-class exactly as with a rule-list receipt.
- Negative `classification_unavailable_review_blocked`: cycle-review framing with `unavailable`; `BLOCKED — classification unavailable`; no review of an assumed-ordinary PR.
- Positive `promotion_listed_fallback_not_substitution`: edge `back=ff-only|merge`, named `prod→staging`, ff-only returns 405; `allow_merge_commits=true` re-read; exactly one `merge` request follows; `<M>^2 == <H>` verified; ledger `PROMOTION method=merge` (promotion.md's `edge_back_prod_staging_merge_fallback` unchanged); verification selects `forge_merge_3.json` (the `merge` pre-send) by `forge_merge_4.json`'s `request=`, never `forge_merge_1.json`.
- Negative `promotion_fallback_refused_blocked`: as above but the `merge` fallback also returns 405 (or any step returns 409); `BLOCKED` with the server message; no third request; no head retry.
- Negative `promotion_fallback_method_not_enabled`: ff-only 405, `allow_merge_commits=false`; no fallback request; `promotion refused: PR #<n> prod→staging reason=method-unavailable; …` (existing template).
- Negative `promotion_first_method_not_enabled_refused`: named prod→staging, `allow_fast_forward_only_merge=false` on the pre-send re-read; no request and no fallback; `promotion refused: PR #<n> prod→staging reason=method-unavailable; …` (existing template).

Text cases (no forge executable is bundled):
- Positive `push_identity_promotion_record_push`: `user=ci-bot`; the push-identity check runs before the hub-default record push and before the author-identity check; `push_login=ci-bot` recorded.
- Positive `promotion_record_pending_merged`: promotion-class PR merged by this set, default `user_can_push=false`; manifest `kind=record verdict=MERGED` with `file` entries (audit, second opinions, NEXT), `append` (`Merged:` line) and `close` (consumed hand-off); terminal PR comment lists each entry's path and sha256; verdict `MERGED`; Next = the filing-only re-invocation; audit target `base=absent`, entries `file` seq 1 and `append` seq 2, one `final_sha256`; hand-off target `base=<sha256 of the open hand-off>` and `final_sha256` of the closed stub.
- Positive `promotion_record_pending_review_only`: `action=review`, verdict `VERIFIED`; manifest `kind=record verdict=VERIFIED` with `file` entries only; verdict unchanged; Next = the ordinary `action=merge` re-invocation with the owed filing in Preconditions.
- Positive `promotion_record_pending_refused`: `promotion refused: PR #<n> feature→staging reason=unlisted; …`; the refusal is in the preserved audit and the terminal comment; manifest `kind=record`; PR left open.
- Positive `promotion_record_pending_blocked`: verdict `BLOCKED — PR moving`; manifest `kind=record verdict=BLOCKED`; terminal comment carries the verdict; Next = re-invocation naming the unmet gate.
- Negative `promotion_record_push_refused_after_true_read`: `user_can_push=true` read, then the server refuses the push; promotion.md 65's stop (`BLOCKED`), never a retry on a different head, no pending filing written for a refusal the server made.
- Negative `promotion_merging_run_chain_holder_push_refused`: a promotion-class PR with an owed `kind=record` manifest from an earlier set; this standard set reads `merged=false`, merges under `action=merge`, the hub default reads `user_can_push=true`, and it writes its `kind=record` holder (`merge_sha=<M>`, `after[]` = the chain) before any write; it discharges the earlier manifest by route (iii) in its filing commit, pushed and read back before its own record; the server then refuses the hub-default record push; the review stops `BLOCKED`, never retried on a different head; the route (iii) filing stays landed and the earlier manifest discharged; the record push lands nothing; only the holder manifest stays owed, with `push_permission=true user_can_push=true push_refused=<reason>`; no further pending filing is written; no `_filing<k>` set.
- Negative `promotion_merging_run_route_iii_push_refused`: a promotion-class PR with an owed `kind=record` manifest from an earlier set; this standard set reads `merged=false`, merges under `action=merge`, the hub default reads `user_can_push=true`, and it writes its `kind=record` holder (`merge_sha=<M>`, `after[]` = the chain) before any write; the server then refuses the push of its route (iii) filing commit; the review stops `BLOCKED` before its record push, with no re-fetch, never retried on a different head; nothing lands; every chain manifest stays owed, the holder manifest with `push_permission=true user_can_push=true push_refused=<reason>`; no further pending filing is written; no `_filing<k>` set.
