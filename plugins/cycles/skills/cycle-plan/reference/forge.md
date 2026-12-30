# Forge delivery contract

Cycles call these neutral operations; the selected adapter maps them to the
installed API/CLI. Each operation returns a receipt block written to
`$S/forge_<op>_<n>.json` (no credentials) and one ledger line:
`FORGE <op> <result> <key=value…>`.

Receipt numbering uses the highest existing `_<n>` suffix for that operation
plus one (starting at 1). Never overwrite: an existing path is a refusal
`FORGE <op> refused existing=<path>`. Freeze the adapter identity/config used
per set in `$S/forge_identity.json`; every receipt names that identity.
With `user=` set, add `user` (configured login), `login` (server-reported),
`user_id`, `is_admin`, `repo_permissions {admin, push, pull}`,
`identity_checked` (UTC stamp of the last successful check), and `auth_receipt`
(path of the establishing auth receipt) to the existing
`forge, server, owner, repo, server_version, adapter, auth, evidence` fields.
Never freeze email, avatar or any token. Write the file once at `auth`;
re-checks update only `identity_checked` and append to `evidence[]`.
Any other change is a new identity and is refused; re-freeze only by a
recorded identity change. A refused `auth` writes no freeze. On resume, a set
with no freeze and no successful `auth` receipt re-runs `auth`; an edited
freeze, or one missing after a successful `auth` receipt, refuses
`FORGE auth refused identity=<path>`; every operation refuses a mismatch with
`FORGE <op> refused identity=<path>`. Omit `user` when `user=` is absent and
`login` when `user=` is absent or the check did not run; backlog filing uses `$S/backlog/filing_login.txt` separately, so receipts and `forge_identity.json` stay without `login` when `user=` is absent.
Take repository and PR number from the set's `pr.json` or explicit `--pr`;
refuse any mismatch between those sources or with `forge_identity.json`.
This is an adapter contract; adapters are supplied per set, not executables
in this bundle. At framing, before any forge write, check that the set's adapter has every operation
this run can need (`merge`, `merge-verify`, `comment-post` and `pr-update` for a merging review). A
missing operation is a setup gap: add it to the set's copy, test it on a read, and never replace it by hand steps.

Every new receipt carries the additive common envelope
`op, forge, server, owner, repo, stamp, adapter_identity, result`.
The optional envelope key `login` is present iff the frozen identity carries
`login`, and equals it: Delivery `user` = frozen `login` = every new receipt's
`login`. `adapter_identity` still names the adapter/config, not the account.
A differing receipt login refuses `FORGE <op> refused identity=<path>`.
Receipts already on disk without `login` remain valid.
Op-specific fields below include the explicit identity and merge extensions.
Common `number`/`head`/`base` fields appear only for operations whose Input
column carries them (including `pr`/`head_sha`); `discover` and `auth` carry
none. Omit a key with no value, never invent it. Receipts already on disk
remain valid (D-LT-8).

| Op | Input | Receipt fields | Neutral semantics |
|---|---|---|---|
| `discover` | remote, server | `forge, server, version, repo_id, default_branch, capabilities[]` | version/API discovery before any mutation (forge/gitea.md#discover-before-mutation) |
| `auth` | mechanism[, user] | `auth: ok\|unavailable mechanism=<mechanism>[ login=<login> identity=ok][ reason=<r>]` | credential helper/store/CLI login; never print values; with `user=`, the server-reported login must equal it (adapter) |
| `push-branch` | remote, branch, sha | `pushed_sha, remote_ref[, push_login, push_login_source=credential-fill]` | `git push <remote> <sha>:refs/heads/<b>`, the push-identity-checked (with `user=`) and author-checked commit (branch-pr-lifecycle.md#publication-and-authority) |
| `pr-find` | base, head | `pr_url\|none, pr_number, state, draft` | exact base/head repo+ref match, paginated |
| `pr-create` | base, head, title, body-file, draft=true | `pr_url, pr_number, head_sha, draft` | idempotent after `pr-find`; body via file/JSON |
| `pr-update` | pr, title?, body?, draft? | same + `changed[]` | preserve human text |
| `pr-read` | pr | `state, draft, title, head_sha, base, mergeable?, merged, requested_reviewers[]` | read-back after every write |
| `pr-list` | base, state=open | `prs[{pr_number, pr_url, head_ref, head_sha, title, draft, files[]}]` | Paginated, read-only; files are each PR's changed-file list; an incomplete listing is unavailable, never a partial list; same envelope, credential and identity rules as other read operations |
| `issue-find` | query: record or item ID; state=open | `matches[{issue_number, issue_url, title}]` | Paginated, read-only search of open issues |
| `issue-read` | issue | `issue_number, issue_url, state, title, author, body, comments[{comment_id, author, body}]` | Read-only issue detail and complete comment list; paginated wherever the adapter's endpoint pages |
| `issue-create` | title, body-file | `issue_number, issue_url, state` | Only after find/read confirmation; identity re-check against the filing login ([autonomy §4](autonomy.md#4-backlog-filing)) immediately before send, refusal → `backlog: pending — identity mismatch`; body through file/JSON; no label, milestone or assignee |
| `issue-comment` | issue, body-file | `comment_id, url` | Add comment; identity re-check against the filing login ([autonomy §4](autonomy.md#4-backlog-filing)) immediately before send, refusal → `backlog: pending — identity mismatch`; never close, reopen or edit |
| `ci-status` | sha, required_contexts[] | `ci: pass\|fail\|pending\|unavailable, contexts[{name,status,url}]` | empty/absent required = unavailable (forge/gitea.md#ci-evidence-and-cd-boundary) |
| `review-post` | pr, head_sha, body, event=COMMENT | `review_id, commit_id` | comment-type unless an eligible approver identity |
| `comment-post` | pr, head_sha, body-file | `comment_id, url, head` | PR comment at the frozen head |
| `approvals-read` | pr, head_sha | `required, eligible_count, stale, change_requests, change_request_reviews[], history_complete` | paginated full review history; approvals count at `head_sha` only; a change request stands until dismissed or superseded by the same reviewer's later approval, whatever its `commit_id`; incomplete history is `unavailable`, never zero |
| `protection-read` | ref (base, head, or hub default for filing and hand-off-close reads) | `source, protected, required_contexts[], required_approvals, block_outdated, block_rejected_reviews, allowed_methods[], user_can_push, user_can_merge, unknown[]` | read at every classification and before every merge and every record, receipt, deferred-record, hub-default filing and hand-off-close commit; `protected` is true iff the forge reports a rule or policy applying to that ref; a key the source cannot supply is omitted and named in `unknown[]` (never guessed; gate conservatively, adapter rules) |
| `merge` | pr, head_sha, base_sha, method | pre-send receipt: `result=sent, head_sha, base_sha, method, request_value, request_stamp, sim_tree?`; outcome receipt: `result=ok\|refused\|lost, status?, merged, merge_sha, method, base_sha, merged_by, request=<pre-send path>` | two receipts per request: the pre-send receipt is written and ledgered before the request leaves and is the only source of `<B>`, `<H>` and `method` for verification; conditional on head SHA; never force/auto-queue; `merged_by` from the read-back |
| `merge-verify` | pr, merge_sha | `mode: table\|external, merged=true, in_target_history=true, merged_by, merger: self\|external, reason? needed on failure, verdict=BLOCKED on failure` | read-back + `git merge-base --is-ancestor`; mode and merger rules below |

Every auth receipt records the configured `mechanism`, including an
unavailable receipt. A refusal records `reason=<r>`; the adapter may also
record its existing refusal details such as `expected` and `observed`.
A key with no observed value is omitted.

`source` names the forge-specific endpoint class supplying protection values: the fuller rule/policy source or the effective branch source. `unknown[]` lists every receipt key omitted because the source lacks it (empty when none); unknown fields are never invented. `user_can_push` and `user_can_merge` are only the server's boolean answers for the authenticated login; missing or malformed values are omitted and named in `unknown[]`. An absent `protected` must be named in `unknown[]` and carry `ref_state=absent`; other failures yield no classification. A permission refusal of the fuller source selects the effective-protection source; any other failure is `protection-read unavailable reason=<r>` and never yields `protected=false`. Adapter response rules decide availability before any field is consumed.
Permission evidence in every pending artefact: record `push_permission=false|unknown|unavailable` and its reason (`true`, with `user_can_push=true` and, after a refused push, `push_refused=<reason>`, only on a receipt manifest, or a merging run's deferred-record `kind=record` manifest, under closeout.md "Chain-covered writes"). `user_can_push=false` appears only when the server returned that boolean; an `unknown` state names the omitted key (`user_can_push absent`), an `unavailable` state names the `protection-read` reason (`server-error endpoint=branch`, `branch-forbidden`, …). The PR-comment line, `## Delivery`, the final output, the ledger and NEXT all use the same wording: three-way for an unwritable default, and the `push to <default> refused (<reason>)` form for a refused push after a `true` read. Unavailable after the bounded wait → pending filing with `permission=unavailable`; the filing-only run retries the read. A later read `true` by the same login discharges by closeout.md route (i) with the same login (no profile edit needed). A push-identity refusal (branch-pr-lifecycle.md: `push identity refused: …`) of a receipt-manifest or deferred-record push leaves that manifest owed with `push_refused=push-identity-mismatch`. A forge identity re-check refusal (`identity-mismatch`) before that push sends no push and leaves that manifest owed with `push_refused=identity-mismatch`. A refused push that carries no manifest of the run's own (a closeout.md route (iii) filing commit, or a filing-only run that writes no manifest) leaves every chain manifest byte-unchanged and in the discharge state read from the fetched default (a manifest already discharged stays discharged; each owed manifest the commit would have applied stays owed); the reason appears only in the ledger, the PR comment line, the final output and NEXT. Both use the `push to <default> refused (<reason>)` form with `push-identity-mismatch` or `identity-mismatch`. For `identity-mismatch` no PR comment is posted and none is owed (`comment-post` is refused by the same re-check); the ledger, the final output and NEXT name the refusal. A promotion-class run that merged the PR under `action=merge` while the PR has a chain is the exception: its `Merged: <M>` holder manifest, written before any push, is its own, so a refused push of its closeout.md route (iii) filing commit leaves that holder owed with `push_permission=true user_can_push=true push_refused=<reason>` (promotion.md "A record push refused by protection").

Ledger: `FORGE protection-read ok ref=<ref> source=<source> protected=<bool> user_can_push=<bool> user_can_merge=<bool> unknown=<k1,k2,...>`; unknown values are not invented for ledger placeholders.
An adapter may append keys to this line (for example `status_checks`, `ref_state`, `protected_source`, `matched_rule`, `glob_ambiguous`); a key whose value is unknown renders as `<key>=unknown`, so an absent ref whose `protected` the source cannot supply ledgers `protected=unknown ref_state=absent`. The Gitea rule-glob source may instead supply a provisional `protected` boolean with `protected_source=rule-glob`; the lifecycle's pre-push refusal and post-push re-read rules still apply.

Merge verification has two modes, selected only by this set's own `merge` receipts for the PR and never by who
merged. The **selected receipt** is found by linkage: this set's outcome receipts for the PR with `result=ok` or
`result=lost` are the candidates; exactly one is expected, and the pre-send receipt it names by `request=<path>`
is the selected receipt. A `merge` receipt from an earlier bundle (neither `result=` nor `request=`) stays valid on disk
but is never a candidate, so it selects no receipt: verification takes external mode and the merger is `external`.
A pre-send receipt named only by a `result=refused` outcome is never selected — a refused
request merged nothing, whatever its method — so after a listed promotion fallback ([promotion.md](../../cycle-review/reference/promotion.md)) the
fallback's own pre-send receipt is selected and its `method` is the method verified; the ledger's `PROMOTION
method=<used>` must equal it. Two or more candidates → `FORGE merge-verify fail receipt-ambiguous receipts=<paths>`
→ `BLOCKED`, nothing reverted, a person decides. A pre-send receipt with a bounded sent line but no outcome receipt (the run ended between
ledgering and recording the outcome, so transmission is uncertain) is completed on resume by an outcome receipt `result=lost request=<path>` before any read-back,
never left unlinked. **Table mode**: the selected receipt is durable and complete — `head_sha`, `base_sha` and a resolved
`method` (never `default`) all present — and its `head_sha` equals the merged PR's read-back head. `<M>` is the
read-back `merge_commit_sha`; `<H>`, `<B>` and `method` are read from the selected receipt alone, never from a
summary, the live target ref, an outcome receipt or any other pre-send receipt; the table below runs. **External
mode** otherwise: no candidate outcome, hence no selected receipt; a selected receipt that is not durable (see below);
a selected receipt that is incomplete (ledger
`FORGE merge-verify note receipt-incomplete path=<p> missing=<keys>`; it is never completed after the fact); or one
whose `head_sha` is not the merged head (record `reviewed_head`/`merged_head`). A pre-send receipt is **durable**
when it exists at `$S/forge_merge_<i>.json` with `result=sent`, exactly one sent line names it in the ledger,
that bounded line precedes the request, and its digest matches the file's bytes now. Read head, base, method
and request_value from that receipt. A frozen receipt without a sent line was never sent. Leave it untouched
and unlinked and allocate the next number. An earlier bundle's receipt without a bounded line selects external mode.

For every profile, with or without Tracks, write the existing receipt keys, then run
`checkpoint.sh freeze <S> forge_merge_<i>.json` (also for an unclaimed set). Take the digest from its
`FROZEN forge_merge_<i>.json <sha256>` output and append
`FORGE merge sent pr=<n> receipt=forge_merge_<i>.json sha256=<64 hex>` with `checkpoint.sh ledger`.
With `i` the numeric receipt index, require the following command to succeed and print 1:

```sh
LC_ALL=C grep -Ecx "FORGE merge sent pr=[0-9]+ receipt=forge_merge_${i}[.]json sha256=[0-9a-f]{64}" "$S/state.md"
```
Immediately before the request,
read it with `checkpoint.sh last <S> "FORGE merge sent pr=<n> receipt=forge_merge_<i>.json "` and compare
its digest with the SHA-256 of the receipt's current bytes. Any failure, missing line or mismatch gives
`FORGE merge refused request-record-missing` and nothing is sent. For every refusal after the sent line is ledgered and before transmission,
write a new outcome receipt with `result=refused request=<pre-send path> reason=<reason>`, including for
a failed read-back, duplicate line, digest mismatch, moved head or base, or any other failed gate.
Exclude the refused outcome from selection and use a new number for the next attempt. Receipts are numbered in order of
writing, so a fallback leaves `forge_merge_1.json` (sent, `ff-only`), `_2` (`refused`, `request=_1`), `_3` (sent,
`merge`, written after `_2`), `_4` (`ok` or `lost`, `request=_3`): `_3` is selected. A lost or timed-out response
produces an outcome receipt `result=lost request=<pre-send path>` and verification in table mode with
`merger=external`; a lost response to the fallback request selects the fallback's receipt the same way. The
pre-send receipt is never overwritten (receipt numbering above); the outcome is a separate receipt naming it.

Table-mode method checks require the selected receipt's `base_sha`; without it,
`FORGE merge-verify fail base=unknown`. The explicit exception is external mode above:
an incomplete receipt selects external verification, never a fabricated `<B>`. Keep the
read-back and target-history `git merge-base --is-ancestor` check as well as this table:

| Method | Contract |
|---|---|
| merge commit (`merge`) | `git rev-parse <M>^2` == `<H>` and `git rev-parse <M>^1` == `<B>` |
| fast-forward (`ff-only`) | `<M>` == `<H>` and `git merge-base --is-ancestor <B> <M>` |
| squash | `<M>` has one parent == `<B>` and `git rev-parse <M>^{tree}` == `git merge-tree --write-tree <B> <H>` |
| rebase | with k = `git rev-list --count $(git merge-base <B> <H>)..<H>` (frozen pre-merge coordinates, so k is defined even when `<M>` == `<H>`): `git rev-parse <M>~k` == `<B>` (the first-parent count `git rev-list --count --first-parent <B>..<M>` == k is necessary, not sufficient, and is never used alone), the multiset of `git patch-id --stable` over `git rev-list --first-parent <B>..<M>` equals that over `git rev-list $(git merge-base <B> <H>)..<H>`, and `<M>` is in target history; a rebase that changed no commit IDs (`<M>` == `<H>`) passes only by this row, never by the fast-forward row |
| unknown + one parent | fail: `FORGE merge-verify fail method=unknown` (never guessed) |
| external (table mode not selected) | merged=true, <M> in target history, merged_by recorded, head evidenced per the External mode paragraph; method=unverified, method_observed recorded; never passes any other row |

An adapter maps each neutral method (`merge`, `squash`, `rebase`, `ff-only`) to exactly one request value, one
enablement flag and one verification row of the table above, and resolves `default` through the repository's
configured default by the same mapping; a request value with no verification row is never sent, and a default
that resolves to one stops before any request.

`merger=self` when this set holds an outcome receipt `result=ok` for the PR (the server confirmed this set's
request); then `merged_by` must equal the frozen `login` (when one is frozen), else `FORGE merge-verify fail
merger-mismatch expected=<login> observed=<merged_by>` → `BLOCKED`, reported without reverting shared history.
`merger=external` otherwise: the PR was merged before or outside this cycle, or this set's request was lost,
timed out, or was refused as already merged and the read-back shows `merged=true`; `merged_by` is recorded and
never a reason to reject — a human, the configured bot acting outside the cycle, or any other account are all
acceptable external mergers. Without a frozen `login`, `merged_by` is recorded and not compared. `merger` never
selects the mode and never waives a check.

External mode (`merge-verify` when table mode is not selected, above). `<M>` is
`merge_commit_sha` from `pr-read` after `merged=true`; `<H>` is `pr-read`'s `head_sha` of the merged PR;
`<remote>/<base>` is freshly fetched. Always: `git merge-base --is-ancestor <M> <remote>/<base>` must pass,
`merged_by` and `merged_at` are recorded, `merger` follows the merger rules. Then derive the shape of `<M>` and
the evidence that `<H>` landed, in this order, taking the first that applies:

- two parents and `git rev-parse <M>^2` == `<H>` → `method_observed=merge-commit`, `head_evidenced=by-parent`;
  `base_observed` = `git rev-parse <M>^1`, which is not compared with any receipt (none exists) but must satisfy
  both: it appears in `git rev-list --first-parent <remote>/<base>` and `git merge-base --is-ancestor <H> <M>^1`
  is false (the first parent is the target side, not the PR side);
- `<M>` == `<H>` → `method_observed=ff-or-noop-rebase`, `head_evidenced=by-identity`; this shape is produced by
  a fast-forward and by a rebase that changed no commit IDs, which cannot be told apart without `<B>`, so it is
  never recorded as `ff-only` or `rebase` and passes neither of those rows;
- one parent and `<M>` ≠ `<H>` → `method_observed=single-parent-rewrite`; content evidence is attempted with the
  observed parent in place of `<B>` (base identity is not verified, content is): `git rev-parse <M>^{tree}` ==
  `git merge-tree --write-tree <M>^1 <H>` → `head_evidenced=by-content:squash-tree`; else with
  k = `git rev-list --count $(git merge-base <M> <H>)..<H>`, `base_observed` = `git rev-parse <M>~k`, and the
  multiset of `git patch-id --stable` over `git rev-list --first-parent <M>~k..<M>` equal to that over
  `git rev-list $(git merge-base <M> <H>)..<H>` → `head_evidenced=by-content:rebase-patch-ids`;
- anything else (two parents with `<M>^2` ≠ `<H>`, more than two parents, a single-parent rewrite with no content
  match) → `head_evidenced=false`, `FORGE merge-verify fail external head-not-evidenced merged_by=<merged_by>`,
  verdict `BLOCKED`; the final output states that the PR is merged on the server, nothing is reverted, and a person
  decides (the approver may file the receipt by hand under closeout.md's receipt rules if they accept the content).

`method` is always `unverified` in external mode; `method_observed` is the shape above. Receipt keys:
`mode=external, merged=true, in_target_history=true, merge_sha, head, merged_by, merged_at, merger,
method=unverified, method_observed, head_evidenced, base_observed` (omit `base_observed` when the shape gives
none), plus `reviewed_head` when an earlier record or the Next-command precondition named one and
`merged_head` when it differs. Ledger
`FORGE merge-verify ok mode=external merged_by=<x> method_observed=<shape> head_evidenced=<how>` or the fail line.

If a FORGE line would exceed 160 bytes, ledger only `FORGE <op> <result> receipt=<receipt base name>`.
Before appending the pointer, store every value from the full line in the receipt, including
`reason=<failure reason>` and `verdict=BLOCKED` on failure. Read those values from the receipt.

A pre-send receipt missing `base_sha` or a resolved `method` at send time refuses
`FORGE merge refused request-record-missing`; nothing is sent. An incomplete receipt
found later is an older-bundle record, never repaired. After a lost response with
`merged=false`, the PR is not merged: use the existing refresh cap, then
`BLOCKED — merge state unknown`.

Text cases (no forge executable is bundled):
- Positive `derived_rebase_unchanged_ids`: method `rebase`, `<M>` == `<H>`,
  `<H>~k` == `<B>`; passes the rebase row with matching patch multisets.
- Negative `derived_rebase_base_off_chain`: matching rebased patches, but
  `<B>` is off `<M>`'s first-parent chain; fails the rebase row.

`git merge-tree --write-tree` requires a Git that provides it (Git 2.38 or
later); the cycle that runs `merge-verify` ledgers its `git --version` beside
the receipt line.

## Conservative protection gates

For protected refs, apply these rules to unknown keys from either source; [Gitea](forge/gitea.md#conservative-protection-gates) defines endpoint validation and method mapping.

- `block_rejected_reviews` unknown is true: full paginated `approvals-read` history must show zero standing change requests across all heads and `pr-read` zero still-pending requested reviewers; otherwise `BLOCKED — change request outstanding (block_rejected_reviews unknown)`; unavailable history or unknown `requested_reviewers` (adapter rules decide which encodings are empty and which are unknown) makes the gate unevaluable and gives `BLOCKED — review history unavailable`.
- `block_outdated` unknown is true: freshly fetched refs must pass `git merge-base --is-ancestor <base_sha> <head>`; a clean merge simulation is insufficient, failure is `BLOCKED — head behind base (block_outdated unknown)`, and the fix is an owning-cycle/fix-round merge of base, never an automatic rebase.
- `allowed_methods` unknown requires repository settings re-read immediately before sending: resolve the listed neutral method/default to exactly one request, boolean-true enablement flag and verification row; false is `BLOCKED — method <m> not enabled`, missing/non-boolean is `BLOCKED — method <m> enablement unknown`, unknown default is `BLOCKED — default merge style unknown`, and no verification contract stops before sending.
- `required_approvals` absent, null, non-integer or negative is unknown and gives `BLOCKED — required_approvals unknown`, never zero; an integer n ≥ 0 requires n eligible current-head approvals.
- `status_checks=unknown` (the adapter's status-check flag absent or non-boolean) is gated as enabled with unknown contexts; `status_checks=disabled` means `required_contexts=[]`, with `ci=` policy deciding (`remote-required`: `ci: unavailable`, `BLOCKED — CI unavailable`; `local-fallback:<id>`: named local evidence; `none`: as the profile states).
- Enabled checks require a non-empty list of non-empty context strings; absent/null/empty/malformed contexts are unknown, yielding `BLOCKED — required contexts unknown` under `remote-required`; `local-fallback:<id>` records `required_contexts unknown; server enforcement applies` with named local evidence, and `none` follows the profile; readable contexts require `ci-status` at the head.
- `user_can_merge` unknown sends no request: `VERIFIED` with `merge: pending — user_can_merge unknown`; `user_can_push` unknown leaves filing pending with `permission=unknown`.
- Stale-approval handling is strict: only eligible current-head approvals count; other rule-only fields remain server-enforced and refusals are recorded verbatim as BLOCKED, never forced.

When `protected=false` from either source, rule rows are not consumed; record values as reported and apply the profile's `ci=` policy and ordinary review gates.

No `force_merge`, admin override, protection change, marking ready (except the cycle-PR draft removal in cycle-review closeout.md and cycle-implement's ready transition in terminal-states.md), review dismissal, retry on a different head or method substitution. Substitution means a method the commission, profile or `Promotion:` edge did not list for that refusal. A listed `<m>|<fallback>` edge permits exactly one fallback on 405/422 after re-checking its enablement and unchanged head/base; ledger `PROMOTION method=<used>`. Unavailable fallback: the [promotion refusal](../../cycle-review/reference/promotion.md) with `reason=method-unavailable`, no request. Ordinary PRs and edges without a fallback end at the first refusal.

## Binding and delivery

The profile supplies this one-line grammar:

```text
Delivery: forge=<gitea|azure-devops|github|none> server=<https://host> owner=<owner> [project=<azure-project>] [user=<login>] auth=<credential-helper|cli:tea|cli:az|cli:gh|env:<NAME>> pr=auto ci=<remote-required|local-fallback:<decision-id>|none> merge=<default|squash|rebase|merge|ff-only>
```

`forge=<name>` selects `reference/forge/<name>.md`; a missing file is
`missing binding: forge adapter`. `forge=none` selects no adapter and follows
the PR-pending procedure below. Use `discover` before mutation; a banner is
not a substitute for discovering the installed version and capabilities.

`user=<login>` is optional and names the forge account the adapter must act as: one token of letters, digits,
`.`, `_` and `-`, starting with a letter or digit; no `@`, `:`, `/`, whitespace or quotes (the forge's own naming
rule is authoritative; `GET /user` settles the spelling). Absent `user=` leaves today's behaviour unchanged: the
credential mechanism supplies whatever account it is configured for and no login equality check runs. Present, it
binds `CYCLE_FORGE_USER`, is passed to the credential mechanism as the username hint, is checked against the
server's reported login at `auth`, is frozen in `forge_identity.json`, and every later mutation refuses an
identity that differs from it (adapter file: `reference/forge/<name>.md`). Example:
`Delivery: forge=gitea server=https://git.example.org owner=<owner> user=ci-bot auth=credential-helper pr=auto ci=local-fallback:D-1 merge=default`.

`user=` is accepted for every forge. With `forge=none`, record the binding
and do nothing with it. Adapters other than gitea document their identity check
as SPEC and remain non-mutating until verified.
With `user=` set, check at `auth`, on every resume before any remote operation,
and immediately before each mutation (`push-branch`, `pr-create`, `pr-update`,
`issue-create`, `issue-comment`, `review-post`, `comment-post`, `merge`, and the record/receipt pushes);
read-only operations carry the frozen `login` without a fresh check, except
a hub-default `protection-read` after `merge-verify` (below).
Re-check the server-reported login against the configured and frozen login;
a mismatch refuses `FORGE <op> refused identity-mismatch expected=<login> observed=<login-seen>`,
records `PR: pending — identity mismatch` (or `merge: blocked — identity mismatch`
in cycle-review), and leaves local work intact. Treat the forge as unauthorised
under the lifecycle's Publication and authority procedure. For `issue-create`/`issue-comment`,
a mismatch instead records autonomy §4's `backlog: pending — identity mismatch`
(never `PR: pending — identity mismatch`) and does not by itself stop the cycle;
each later PR mutation keeps its own identity re-check.

If the PR is already verified merged, a refused forge identity re-check
before any later mutation (the receipt PR comment, or a receipt,
deferred-record or chain filing push) cannot undo that merge, and
`merge: blocked — identity mismatch` never applies after `merge-verify`.
Retain `MERGED` and send no further comment or push. Every mutation left
is guarded by the same check, so no PR comment is posted and none is owed:
the receipt's merge SHA, `merged_by` and `merged_at`, and the refusal, go to
the ledger, the final output and NEXT only; the durable receipt is the
`Merged:` append of the owed filing. After `merge-verify`, every
hub-default `protection-read` is made immediately after a passing forge
identity re-check, as for a mutation; a refusal of that re-check is a
post-merge identity refusal. The permission state comes only from such a
checked read made before the refusal, cited by its protection receipt; no
other read is attributed to `<login>`. Without one, the state is
`unavailable` with reason `identity-mismatch`, no `user_can_push` key and
`protection_receipt=none`. When that read is
`user_can_push=true`, record
`Filing: pending — <login> push to <default> refused (identity-mismatch)`;
this form names the filing the refusal stops, whichever mutation was
refused, and the ledger names the refused operation. Otherwise the filing
is owed in its `push permission on <default> is <state>` form and the
refusal is named beside it. Recovery follows closeout.md's existing
no-chain preservation or chain-filing procedure. After the approver repairs
the credential/profile binding, re-run the identity checks; never replace
a frozen identity to absorb a mismatch. A recorded login change uses the
existing re-review or filing-only reconciliation rules where closeout.md
provides them; otherwise it stops for the approver.

### Promotion grammar

The optional profile line lists allowed edges and methods; absent means no promotions allowed.

```text
Promotion: chain=<b1>><b2>><b3> forward=<m> back=<m>[|<fallback>] release=<prefix>/*><bN>[:<m>] hotfix=<prefix>/*><bN>[:<m>] tags=<bN>
Promotion: chain=dev>staging>prod forward=ff-only back=ff-only|merge release=release/*>staging:ff-only hotfix=hotfix/*>prod:ff-only tags=prod
```

`<prefix>/*` matches with `fnmatch`, requiring a non-empty remainder; `<m>` (and fallback) is `ff-only` or `merge`.
See [promotion semantics](../../cycle-review/reference/promotion.md) for independent classification, checks, commissions and records.

## PR-ALWAYS (D-CSR-3)

`pr=auto` is the sole mode: cycles always commit on their branch and publish
or record `PR: pending — <reason>`. Given the retired publication argument,
stop before preflight with exactly:

```text
pr=off is retired (D-CSR-3): cycles always commit on their branch and publish or record 'PR: pending — <reason>'; remove the argument.
```

Retirement consistency checks cover the vocabulary, not just the retired
token: scan all skill files for that token and prose variants meaning
publication disabled, or disabled/pending alternatives. Only the literal
D-CSR-3 retirement notices here and in the planning and implementation
SKILL.md files may match; remove every other match before close-out.

For a forge that is `none`, unreachable, unauthorised or unverified, follow
[Publication and authority](branch-pr-lifecycle.md#publication-and-authority):
prepare the body, ledger and durable hand-off, naming receipts still owed.
An adapter whose banner is `verified against: none` refuses `pr-create` and
`merge` with `PR: pending — adapter unverified`, and likewise refuses `push-branch` (so the owed receipts are `push-branch` and `pr-create`); do not mutate through an
unverified adapter or treat its SPEC as implementation evidence.

Text cases (identity contract):
- Positive `identity_absent_user_unchanged`: no `user=`; no username hint, no login check, no `login` key in the freeze or receipts; delivery proceeds as in 1.7.2.
- Negative `identity_recheck_before_write`: freeze says `ci-bot`, helper entry changed to `other-bot` before `pr-create`; `FORGE pr-create refused identity-mismatch expected=ci-bot observed=other-bot`; `PR: pending — identity mismatch`.
- Negative `identity_frozen_file_altered`: `forge_identity.json` `login` edited; every op refuses `FORGE <op> refused identity=<path>`.
- Positive `identity_envelope_login_equal`: frozen `login=ci-bot`; every receipt in the set carries `login=ci-bot` equal to the freeze.

Text cases (merger and verification mode; no forge executable is bundled):
- Positive `merger_self_matches_login`: this cycle's merge succeeded, read-back `merged_by.login=ci-bot` equals the frozen login; `merge` receipt `merged_by=ci-bot`; `merge-verify merger=self`; `Merged: <sha> <date> by ci-bot`.
- Negative `merger_self_mismatch_fails`: request returned success, read-back `merged_by.login=jane`; `FORGE merge-verify fail merger-mismatch expected=ci-bot observed=jane`; `BLOCKED`; nothing reverted.
- Positive `merger_external_human_accepted`: PR merged by `jane` before the cycle; receipt filed with `merged_by=jane`; never rejected for being a human.
- Positive `merger_external_bot_accepted`: PR merged by `ci-bot` outside any cycle; `merger=external merged_by=ci-bot`; accepted and recorded.
- Positive `merger_recorded_without_user`: no `user=`; `merged_by` recorded, no comparison, no refusal.
- Positive `external_merge_commit_shape`: human merge commit, `<M>^2 == <H>`, `<M>^1` on the target's first-parent chain and not a descendant of `<H>`; receipt `mode=external method=unverified method_observed=merge-commit head_evidenced=by-parent base_observed=<M^1>`; passes on target history.
- Positive `external_ff_or_noop_rebase_recorded`: `<M> == <H>`; receipt `method_observed=ff-or-noop-rebase head_evidenced=by-identity method=unverified`; neither the ff-only row nor the rebase row is claimed; passes.
- Positive `external_squash_content_check`: human squash merge; `<M>^{tree}` equals `merge-tree --write-tree <M>^1 <H>`; `method_observed=single-parent-rewrite head_evidenced=by-content:squash-tree`; no `base=unknown` failure.
- Positive `external_rebase_content_check`: human rebase merge with changed IDs; patch-id multisets equal over `<M>~k..<M>` and the PR range; `head_evidenced=by-content:rebase-patch-ids base_observed=<M~k>`.
- Negative `external_head_not_evidenced_blocked`: human merge after a conflict resolution that changed the tree and the squash tree check fails; `FORGE merge-verify fail external head-not-evidenced merged_by=jane`; `BLOCKED`; nothing reverted; final output says the PR is merged on the server.
- Positive `external_reviewed_head_recorded`: the precondition named head `<sha1>`, the merged PR's head is `<sha2>`; receipt carries `reviewed_head=<sha1> merged_head=<sha2>`; `## Delivery` states the difference.
- Positive `merge_presend_receipt_before_request`: `forge_merge_1.json` `result=sent head_sha base_sha method request_value request_stamp sim_tree` and its FROZEN line and `FORGE merge sent pr=<n> receipt=forge_merge_1.json sha256=<64 hex>` exist before the POST; table mode reads head, base and method from the receipt; the outcome receipt `forge_merge_2.json` names `request=forge_merge_1.json`.
- `merge_sent_digest_mismatch_refused`: different bytes at read-back give `FORGE merge refused request-record-missing` before any POST. Outcome _2 records `result=refused request=forge_merge_1.json reason=request-record-missing`. A later attempt _3 succeeds with outcome _4 naming _3. On resume, _4 is the sole candidate and the unchanged merged head selects table mode from _3 without `receipt-ambiguous`.
- `merge_sent_line_duplicate_refused`: two bounded lines name _1, even with different PR numbers. Count 2 refuses before POST with `FORGE merge refused request-record-missing`; _2 records the refusal naming _1.
- `merge_frozen_receipt_never_sent`: frozen _1 has no sent line. Leave it unchanged and unselected. The next attempt writes _2 and its own sent line.
- `merge_earlier_bundle_receipt_external`: resume a merged 2.3.1 PR whose sent receipt lacks a bounded line. Verify in external mode and leave the receipt untouched.
- `forge_line_over_cap_pointer`: a long external merger login pushes the line past 160 bytes. Ledger only `FORGE merge-verify ok receipt=<receipt base name>` and read the values from that receipt. If external head evidence fails with that login, first store `mode=external`, the full `merged_by`, `reason=head-not-evidenced` and `verdict=BLOCKED` in the failure receipt, then ledger `FORGE merge-verify fail receipt=<receipt base name>`.
- Negative `merge_request_refused_without_presend_receipt`: a merge request proposed without the pre-send receipt is refused `FORGE merge refused request-record-missing`; nothing sent.
- Positive `lost_response_table_mode_merger_external`: request timed out; outcome `result=lost`; read-back `merged=true merged_by=jane` (or `ci-bot`), head unchanged; `merge-verify mode=table merger=external`; the method row from the pre-send receipt passes; `merge_tree_diff.txt` empty; not rejected for the merger.
- Positive `lost_response_head_moved_external_mode`: pre-send `head_sha=<sha1>`, read-back merged head `<sha2>`; `mode=external`, `reviewed_head=<sha1> merged_head=<sha2>`; external shape checks; no table row claimed.
- Positive `incomplete_presend_receipt_external_mode`: a `result=sent` receipt without `base_sha` (older bundle); ledger `FORGE merge-verify note receipt-incomplete path=… missing=base_sha`; external mode; the receipt is not edited.
- Positive `fallback_receipt_selected_after_refused_ff_only`: edge `back=ff-only|merge`; `forge_merge_1.json` (sent, `method=ff-only`), `_2` (`refused` 405, `request=forge_merge_1.json`), `_3` (sent, `method=merge`, written after `_2`), `_4` (`ok`, `request=forge_merge_3.json`); `merge-verify mode=table` reads `<B>`/`<H>`/`method` from `_3`; merge-commit row `<M>^1 == <B>`, `<M>^2 == <H>`; `_1` never consulted; `PROMOTION method=merge`.
- Positive `fallback_lost_response_selects_fallback_receipt`: as above but the `merge` request times out; `_4` `result=lost request=forge_merge_3.json`; read-back `merged=true`, head unchanged; `mode=table merger=external` with `_3`'s `method=merge`; `merge_tree_diff.txt` empty; not the fast-forward row.
- Negative `verify_receipt_ambiguous_blocked`: two outcome receipts `result=ok` naming different pre-send receipts for one PR; `FORGE merge-verify fail receipt-ambiguous receipts=forge_merge_2.json,forge_merge_4.json`; `BLOCKED`; nothing reverted.
- Positive `presend_without_outcome_completed_lost_on_resume`: `forge_merge_1.json` durable with `result=sent` and no outcome receipt at resume; `forge_merge_2.json` `result=lost request=forge_merge_1.json` is written before read-back; the lost-response rows then apply.
- Positive `refused_only_outcomes_external_mode`: every outcome receipt is `refused` (fallback refused too) and the PR was later merged by `jane`; no selected receipt; `mode=external merger=external merged_by=jane`.
