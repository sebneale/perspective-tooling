# Gitea delivery adapter

verified against: Gitea 1.24.6 (2026-09-16)

| Contract op | Existing section / mapping |
|---|---|
| `discover` | [Discover before mutation](#discover-before-mutation) |
| `auth` | [Discover before mutation](#discover-before-mutation); identity freeze and re-check |
| `push-branch` | [Create or update exactly one PR](#create-or-update-exactly-one-pr); exact refspec in [lifecycle](../branch-pr-lifecycle.md#publication-and-authority) |
| `pr-find` | [Create or update exactly one PR](#create-or-update-exactly-one-pr) |
| `pr-create` | [Create or update exactly one PR](#create-or-update-exactly-one-pr); `WIP:` prefix, read back `draft==true` |
| `pr-update` | [Create or update exactly one PR](#create-or-update-exactly-one-pr); remove prefix and read back `draft==false` for ready |
| `pr-read` | [Create or update exactly one PR](#create-or-update-exactly-one-pr) |
| `pr-list` | `GET /repos/{owner}/{repo}/pulls?state=open`, paginated with `page`, `limit`; deduplicate listed PRs by `number`; if the number of distinct PRs read before base filtering differs from the list response's `X-Total-Count` header, the listing is incomplete. Keep only PRs whose `base.ref` equals the requested base (client-side filter), then `GET /repos/{owner}/{repo}/pulls/{index}/files` for each kept PR, also paginated with `page`, `limit`. Map `pr_number, pr_url, head_ref, head_sha, title, draft` from `number, html_url, head.ref, head.sha, title, draft`; `files[]` contains each changed file's `filename` plus `previous_filename` when present, so renames count on both paths. Read every page; an incomplete listing is `open-PR check: unavailable — <reason>`, never a partial list treated as complete. |
| `issue-find` | [Issues (backlog filing)](#issues-backlog-filing); `GET /repos/{owner}/{repo}/issues?state=open&type=issues&q=<query>` plus open-issue listing with `created_by=<login>` matched on title ID; both paginated with page/limit, candidates deduplicated |
| `issue-read` | [Issues (backlog filing)](#issues-backlog-filing); `GET /repos/{owner}/{repo}/issues/{index}` and `GET /repos/{owner}/{repo}/issues/{index}/comments`; complete comment list in one response on 1.24.6 |
| `issue-create` | [Issues (backlog filing)](#issues-backlog-filing); `POST /repos/{owner}/{repo}/issues {title, body}` only |
| `issue-comment` | [Issues (backlog filing)](#issues-backlog-filing); `POST /repos/{owner}/{repo}/issues/{index}/comments {body}` |
| `ci-status` | [Discover before mutation](#discover-before-mutation), [CI evidence and CD boundary](#ci-evidence-and-cd-boundary); commit statuses + actions tasks |
| `review-post` | [Review and conditional merge](#review-and-conditional-merge); `POST /pulls/{i}/reviews {commit_id, body, event}` |
| `approvals-read` | [Review and conditional merge](#review-and-conditional-merge); native review endpoint |
| `protection-read` | [Discover before mutation](#discover-before-mutation) |
| `merge` | [Review and conditional merge](#review-and-conditional-merge); `POST /pulls/{i}/merge {Do, head_commit_id, force_merge:false, merge_when_checks_succeed:false, delete_branch_after_merge:false}`; `merged_by.login` recorded |
| `merge-verify` | [Review and conditional merge](#review-and-conditional-merge); `merged_by.login` recorded |

Use with [branch-pr-lifecycle.md](../branch-pr-lifecycle.md). Opus executes these
routine operations using an installed Gitea connector, authenticated `tea`,
or the REST API. Check the installed CLI's help before using flags; `gh` targets
GitHub and is not a Gitea adapter. Do not install tools or change global login
settings merely to run a cycle. An existing API credential is sufficient.

## Issues (backlog filing)

Apply [autonomy §4](../autonomy.md#4-backlog-filing), including its four filing conditions, ordered matching rules and pending fallback. Use the existing forge receipt envelope, credential handling and discovery rules. In this section and the four issue mapping rows, `<login>` means the filing login from autonomy §4; on Gitea, when `user=` is absent, this is the `GET /user` `login` observed at `auth`. Immediately before each issue write, re-run `GET /user` and compare its login to the filing login. Paths are relative to the discovered API root:

```text
GET  /repos/{owner}/{repo}/issues?state=open&type=issues&q=<query>
GET  /repos/{owner}/{repo}/issues/{index}
GET  /repos/{owner}/{repo}/issues/{index}/comments
POST /repos/{owner}/{repo}/issues                 {title, body}
POST /repos/{owner}/{repo}/issues/{index}/comments {body}
```

Item-time read-only Swagger evidence (2026-11-17, Gitea 1.24.6) confirms all five endpoints. Paginate search with `page` and `limit`, retaining `state=open&type=issues` and the encoded query on every page. On 1.24.6 the comments endpoint accepts only `since` and `before` as query parameters, has no `page`/`limit`, and one GET returns every comment; omit the time filters to read the complete list. For an issue, a comment list shorter than the issue detail's `comments` count is an incomplete read: use the pending fallback, never a write. `issue-read` returns issue number, URL, state, title, author, body and every comment's ID/author/body; map the issue author and each comment author from their respective `user.login` fields.

The API documents `q` only as “search string”. The recorded 2026-11-17 control found 12 of 12 hits with the search word in bodies and absent from titles; a nonsense-word control returned zero. The supervisor's follow-up (2026-11-17) also recalled the owning issue for 12 of 12 ID-shaped title tokens using `q`. Matching remains independent of those observations: titles carry item IDs (individual issues) or the record ID (bundles); `issue-find` combines the paginated `q` search with a paginated `GET /repos/{owner}/{repo}/issues?state=open&type=issues&created_by=<login>` listing (no `q`), matched on the title ID, and deduplicates candidates by issue number. Use the filing login. `issue-read` confirms exact markers in the body or any comment only when authored by that login; record another author's marker beside the URL without treating it as proof. The recurring-defect route also searches the cited earlier item's ID, confirms its marker, and checks this item's marker on every candidate before commenting. Several confirmed candidates use the lowest-numbered; list the others in the record.

Creation sends only `title` and `body`, although `CreateIssueOption` accepts additional fields. Comments send only `body`. Supply bodies through file/JSON; do not add labels, milestones or assignees, or close, reopen or edit issues. Read back every write with `issue-read` and retain credential-free receipts.

Before each write record the attempt stamp with its attempted target in `$S`: title for create, issue number for comment. After an unknown/lost response, rediscover through every applicable route (this item's ID, cited earlier item's ID for recurring defects, record ID for bundles), then read every returned issue. For a lost comment also read the recorded issue number directly. A marker in any body or comment proves that item landed: record it and do not repeat it. For a lost create also paginate `GET /repos/{owner}/{repo}/issues?state=open&type=issues&created_by=<login>&since=<recorded attempt stamp>` without `q`, and confirm markers by `issue-read` on every candidate. A lost create has no number to read directly; only completed rediscovery with no candidate carrying its marker allows one new create. Bundle retries add only missing items; lost comments follow the same confirmed-target rules. Record each retry's attempt stamp and target before sending. Failed reads never prove absence; after bounded waiting use the pending fallback, never a blind retry.

## Discover before mutation

Resolve the exact Git remote and server from the branch map; check fetch and
push URLs agree with the intended repository. Use verified HTTPS and the
configured CA.

Resolve credentials through the existing credential helper or credential store, in memory; never print them, put
them in prompts/argv, save them in scratch/repositories, or disable TLS verification. Do not forward Authorization
across origins on redirects. With `Delivery: user=<login>` and `auth=credential-helper`, the fill request carries
`protocol=https`, `host=<host>` and `username=<login>` (plus `path=` when `credential.useHttpPath` is set) and
runs with `GIT_TERMINAL_PROMPT=0`; a helper that answers with a different `username`, or no credential, is
`auth: unavailable mechanism=credential-helper reason=no-credential-for-user`. For `cli:tea` and `env:<NAME>` the username hint does not
apply but the login check below does. Then `GET /user` (`login`, `id`, `is_admin`): with `user=` set, `login`
must equal `<login>` byte-for-byte; otherwise refuse, write the receipt
`auth: unavailable mechanism=<mechanism> reason=identity-mismatch expected=<login> observed=<login-seen>`, ledger
`FORGE auth refused identity-mismatch expected=<login> observed=<login-seen>`, and stop remote work with exactly
`identity refused: <server> authenticated as <login-seen>; Delivery user=<login>` (fix the helper entry or the
profile, never the cycle). The next resume re-runs `auth` because a refused `auth` writes no
[freeze](../forge.md). Also read `GET /repos/{o}/{r}` `permissions` for the record; a non-admin bot is the
expected case and is never a stop by itself.

With `user=` set, establish the [frozen identity](../forge.md) at `auth`;
re-run `GET /user` on every resume before remote work and immediately before
`push-branch`, `pr-create`, `pr-update`, `issue-create`, `issue-comment`, `review-post`, `comment-post`, `merge`,
and record/receipt pushes. Compare to the configured and frozen login;
refuse `FORGE <op> refused identity-mismatch expected=<login> observed=<login-seen>`
on mismatch, record `PR: pending — identity mismatch` (or
`merge: blocked — identity mismatch` in cycle-review), and continue local work.
For `issue-create`/`issue-comment`, record `backlog: pending — identity mismatch`, not `PR: pending — identity mismatch`; this does not by itself stop the cycle (forge.md).
For any mutation after a verified merge (the receipt comment or a push),
use forge.md's post-merge `Filing: pending` outcome and closeout.md recovery
instead; `merge: blocked` never applies after `merge-verify`.
Read-only operations carry the frozen `login` without a new call, except a
hub-default `protection-read` after `merge-verify`, which re-runs `GET /user`
first (forge.md).
A missing helper entry or substituted username stops before `GET /user` with
`auth: unavailable mechanism=credential-helper reason=no-credential-for-user`; never prompt.
`GET /user` 401 is `auth: unavailable mechanism=<mechanism> reason=unauthenticated`; PR pending.
Case-only login differences are mismatches: correct the profile to the server's
spelling, never normalize in the cycle. With `user=` absent, send no username
hint, run no login equality check and omit `login` from freeze and receipts;
merger comparison is record-only, except that backlog filing alone records and freezes the observed `GET /user` login as its filing login ([autonomy §4](../autonomy.md#4-backlog-filing)); PR operations are unchanged.

Read `GET /api/v1/version` and the server's `/swagger.v1.json` for actual
operations/fields. Read repository metadata, target branch protection,
workflow definitions and available runner/task evidence. A denied runner-list
request is unknown, not proof that there are no instance runners. Pagination
applies to PRs, statuses and tasks; do not assess only page one.

The table below was verified against a **Gitea 1.24.6** API schema on
2026-09-16. URL-encode each owner/repo/ref path segment and query value; cycle
branches contain `/`. Other versions must be checked before use.

| Purpose | API operation under `/api/v1` |
|---|---|
| Repository/default branch/Actions enabled | `GET /repos/{owner}/{repo}` |
| Identity of the credential in use | `GET /user` (`login`, `id`, `is_admin`); `GET /repos/{owner}/{repo}` `permissions` |
| Target branch/protection | `GET /repos/{owner}/{repo}/branches/{branch}` and `GET /repos/{owner}/{repo}/branch_protections` |
| Find existing PR | `GET /repos/{owner}/{repo}/pulls?state=all&base_branch=...&page=...&limit=...`; match exact head repo/ref and base repo/ref |
| Read/create/update PR | `GET /repos/{owner}/{repo}/pulls/{index}`, `POST /repos/{owner}/{repo}/pulls`, `PATCH /repos/{owner}/{repo}/pulls/{index}` |
| Status at the published commit | `GET /repos/{owner}/{repo}/commits/{sha}/status` and paginated `/commits/{sha}/statuses` |
| Workflows and execution evidence | `GET /repos/{owner}/{repo}/actions/workflows`, `/actions/tasks`; task job logs at `/actions/jobs/{job_id}/logs` |
| Runner visibility | `GET /repos/{owner}/{repo}/actions/runners`, `/orgs/{org}/actions/runners` where permitted |

`/actions/runs` is not a list-runs endpoint in 1.24.6; a 404 there does not
mean a repository has no CI. Prefer commit statuses and the version's tasks
API/UI.

### Branch protection: two sources

`protection-read` for `<ref>` calls both `GET /repos/{o}/{r}/branches/{ref}` and
`GET /repos/{o}/{r}/branch_protections`.
`user_can_push` and `user_can_merge` come only from the branch endpoint (the server's effective answer for this
login) and are `unknown` whenever it did not return 200. `protected` comes from the branch endpoint in every available row
where it returned 200; unavailable response pairs below classify nothing; in the single row rule list 200 / branch 404 it comes from
the rule list by name matching and carries `protected_source=rule-glob` and `ref_state=absent`; in every other row
it is unknown. A receipt therefore has `protected_source` ∈ {`branch-endpoint`, `rule-glob`} or lists `protected`
in `unknown[]`.
`allowed_methods[]` is never a rule field on
Gitea: it is the repository's `allow_merge_commits|allow_rebase|allow_rebase_explicit|allow_squash_merge|
allow_fast_forward_only_merge` with `default_merge_style` from `GET /repos/{o}/{r}`, readable by a non-admin and
re-read before merge.

- **`source=branch_protections`** (rule list 200, admin caller): the effective rule is the list entry whose
  `rule_name` equals the branch's `effective_branch_protection_name`; take `required_approvals`,
  `enable_status_check`/`status_check_contexts`, `block_on_outdated_branch` → `block_outdated`,
  `block_on_rejected_reviews` → `block_rejected_reviews` from it; `allowed_methods[]` from the repository
  settings. An empty name with `protected=true`, or a name not in the list, leaves the rule-only keys unknown
  (treat as the fallback below with `source=branch_protections` and the mismatch ledgered). Never pick a rule by
  guessing glob priority when the server has named one. Apply the same count/context validation below to the rule's `required_approvals`, `enable_status_check` and `status_check_contexts`; `block_on_outdated_branch` and `block_on_rejected_reviews` must be booleans, else unknown; a rule field that fails validation is listed in `unknown[]` and gated by the conservative gates below.
- **`source=branch-endpoint`** (rule list **403**, branch 200; the non-admin collaborator case). Validate each
  consumed field of the 200 body before use; a field that fails validation is omitted from the receipt and listed
  in `unknown[]` ([forge.md](../forge.md)), never defaulted: `protected` boolean (else `unavailable reason=schema`, the response table below);
  `required_approvals` integer ≥ 0; `enable_status_check` boolean → `status_checks=disabled|enabled`
  (`unknown` when absent); `status_check_contexts` consumed only when `enable_status_check=true` and then a
  non-empty list of non-empty strings → `required_contexts`; `enable_status_check=false` → `required_contexts=[]`
  (a disabled check, distinct from an enabled check with an unreadable list, which leaves `required_contexts`
  unknown); `user_can_push`, `user_can_merge` booleans. `unknown[]` always contains `block_outdated`,
  `block_rejected_reviews`, `allowed_methods` (fields this endpoint lacks; allowed methods are verified from
  repository settings at the gate, never from the receipt) plus every field that failed validation. The rule-only
  fields the server still enforces (merge whitelist, stale-approval handling, signed commits) are not receipt
  keys; `user_can_merge` is the server's own verdict on the whitelist for this login. Ledger
  `FORGE protection-read ok ref=<ref> source=branch-endpoint protected=<bool> user_can_push=<bool|unknown>
  user_can_merge=<bool|unknown> unknown=<k1,...> status_checks=<state>`.
- Keep these checks even when the caller is an administrator; an admin never overrides what they report.

| Body | Receipt | Gate |
|---|---|---|
| `required_approvals` absent | `unknown=[…, required_approvals]` | `BLOCKED — required_approvals unknown` |
| `required_approvals: "1"` or `-1` | same | same |
| `enable_status_check=false, status_check_contexts=null` (live evidence) | `status_checks=disabled required_contexts=[]` | `ci=` policy |
| `enable_status_check=true, status_check_contexts=null` | `status_checks=enabled`, `unknown=[…, required_contexts]` | `BLOCKED — required contexts unknown` under remote-required |
| `enable_status_check=true, status_check_contexts=[]` | same as null (an enabled check with no readable contexts is not "none required") | same |
| `enable_status_check` absent | `status_checks=unknown`, `unknown=[…, enable_status_check, required_contexts]` | as enabled-unknown |
| `user_can_push` absent | `unknown=[…, user_can_push]` | filing pending `permission=unknown reason=user_can_push absent` |
| `user_can_merge` absent | `unknown=[…, user_can_merge]` | request not sent; `VERIFIED` `merge: pending — user_can_merge unknown` |

| Rule list | Branch endpoint | Receipt / stop | `protected` supplied by |
|---|---|---|---|
| 200 | 200 | `source=branch_protections` (effective rule by name; validation above) | branch endpoint |
| 403 | 200 | `source=branch-endpoint`, `unknown[]` as in field validation above | branch endpoint |
| 403 | 404 | `ref_state=absent`, `protected` in `unknown[]` (absent-ref rules below) | none |
| 200 | 404 | `source=branch_protections ref_state=absent protected_source=rule-glob`, rule matched by name (absent-ref rules below) | rule list (glob), provisional; `protected=true` refuses before first push; otherwise re-read after first push before PR creation |
| 200 or 403 | 401 | `FORGE protection-read unavailable reason=unauthenticated endpoint=branch`; identity check above re-runs; classification pending | none |
| 200 or 403 | 403 | `FORGE protection-read unavailable reason=branch-forbidden login=<login> ref=<ref>`; classification pending; the rule list alone never classifies an existing ref | none |
| 200 or 403 | 5xx / timeout | `FORGE protection-read unavailable reason=server-error endpoint=branch`; retry both within the bounded wait, then pending | none |
| 200 or 403 | 200 without a boolean `protected` (schema drift) | `FORGE protection-read unavailable reason=schema endpoint=branch field=protected`; banner date must not be updated | none |
| 401 | any | `FORGE protection-read unavailable reason=unauthenticated`; identity check above | none |
| 404 | any | `FORGE protection-read unavailable reason=repo-not-visible login=<login>`; never `protected=false` | none |
| 5xx / timeout | any | `unavailable reason=server-error`; retry within the lifecycle's bounded wait, then pending | none |

Both endpoints are called on every attempt; select the row from the pair of results. A bounded retry re-runs both. A readable rule list never substitutes for a failed branch read; only the absent-ref glob row can derive provisional protection from rules. Every `unavailable` is classification pending and review `BLOCKED — classification unavailable`, never `protected=false`.

For rule list 200 / branch 404, predict matches against each `rule_name`: byte equality when no `*`, `?`, `[`, `{` occurs; `fnmatch` for names containing only `*`/`?` metacharacters; any `[`, `{`, `**` or backslash is ambiguous. With no ambiguity, one match gives `protected=true protected_source=rule-glob matched_rule=<name>` and its validated fields; several matches give `protected=true matched_rule=<all>` with rule-only keys unknown unless the rules agree; no match gives provisional `protected=false protected_source=rule-glob`. Any ambiguous rule leaves `protected` in `unknown[]` and records `glob_ambiguous=<rule names>`. All carry `ref_state=absent`; permissions stay unknown.

This matching is an unverified prediction. The admin effective-rule-name path also needs a live admin receipt before advancing the `verified against:` date; never guess glob priority when the branch names an effective rule. An absent-ref receipt with provisional admin-glob `protected=true` refuses
before first push with the lifecycle's `branch refused:` message: no push,
post-push read or PR creation follows. Every absent-ref receipt that the
lifecycle permits to reach first push requires a post-first-push protection
re-read before PR creation. The branch endpoint wins; disagreement records `FORGE protection-read glob-mismatch ref=<ref> predicted=<bool> observed=<bool>`. Apply the lifecycle's existing protected-head refusal, leave the pushed branch and record it. Apply release/hotfix pattern refusals before creation even while classification is pending. This first push is the absent-ref exception only; unrelated classification failures block first push.

## Create or update exactly one PR

1. Confirm the branch is pushed and the remote SHA equals the intended head.
   Read the recorded PR, or paginate PRs and match both repository identities,
   base and head. A matching closed/merged PR is a disposition gap, not an
   invitation to create a duplicate. Multiple matches require reconciliation.
2. Build JSON with a JSON serializer from the frozen body file. Creation uses
   `{"base": "<target>", "head": "<cycle-branch>", "title": "<title>",
   "body": "<literal Markdown>"}`. For an existing PR, PATCH only the title
   and cycle-owned body changes needed; preserve human notes and assignments.
   Never send reviewer approvals or a merge request as part of this operation.
3. On 1.24.6, create a draft with the server's recognized WIP title prefix
   (normally `WIP: `). Its create/edit schemas do **not** accept `draft: true`;
   the returned PR does expose `draft`. Verify `draft == true` after creation.
   If the prefix is not recognized, repair only that PR's title to the
   configured prefix and verify; otherwise leave publication incomplete and
   report the draft mismatch. Do not label an ordinary PR as a draft. When
   ready under the lifecycle gate, remove that prefix and verify `draft == false`.
   Use a native draft field only when the installed schema supports it.
4. Re-read the returned PR and verify URL/number, open state, base, head repo,
   head branch and SHA, draft state and body. Record its stable URL in the
   durable receipt and scratch ledger. If creation times out, query again
   before retrying: the server may already have created it. Do not retry an
   ambiguous write blindly. Authentication, permission and unsupported-schema
   errors leave publication pending; preserve the local commits and body.

`pr-read`'s `requested_reviewers[]` is the union of the PR object's `requested_reviewers` (user logins) and `requested_reviewers_teams` (team names), both read from the same PR GET. A PR GET with no requested reviewers was observed to return `[]` for both fields; `[]` and JSON `null` are both the empty set (`null` is read as empty defensively; it has not been observed). A missing key or any other non-list value makes `requested_reviewers` unknown, which the gate treats as `BLOCKED — review history unavailable`. The populated element shape (user `login`, team `name`) is unverified until a live read of a PR with a requested reviewer; these field names are checked against the deployed schema like every other API field.

## CI evidence and CD boundary

Evaluate the newest status for **each required context** at the published SHA,
plus the workflow jobs promised by the plan/profile. A combined `success`
alone is insufficient when required contexts are absent. Record run/task URL,
context, status and SHA; verify any external CI result identifies that SHA.
Missing, skipped required, queued and cancelled checks cannot satisfy success.
An empty set means unavailable unless the profile explicitly defines an
evidenced no-CI policy. An empty commit-status set carries no URL or SHA in its body,
so cite its request record (path with the full SHA, HTTP status and UTC read time)
as the SHA binding in the assessment. API failures are unavailable/unknown, never green.
Use the lifecycle's bounded wait and carry unfinished checks into NEXT.

Review readiness is distinct from merge readiness. Before an authorized
merge, re-read PR head, base, required checks and approvals; obey protection
and freshness rules without administrator overrides. When the receipt lists unknown keys, apply the [conservative gates](#conservative-protection-gates) and never substitute a method. Gitea's `mergeable`
field alone does not prove all policy gates. A changed base needs the planned
integration checks: Gitea 1.24 PR workflows run against the PR head, not a
synthetic merge commit. Merging and CD remain separately commissioned.

For commissioned workflow work, use repository-native `.gitea/workflows`
(or its already verified configuration), stable check names, supported PR/push
triggers, pinned action revisions, isolated runners and the repo's runtime
baseline. Run PR validation without production credentials. Verify artifact
provenance before a separately authorized release/deploy. In 1.24, GitHub-style
`permissions`, `concurrency` and `environment` keys do not provide the GitHub
guarantees; enforce the boundary with the actual runner/server/release policy.

## Conservative protection gates

| Unknown or missing key | Treat as | What is checked instead | Blocks with |
|---|---|---|---|
| `block_rejected_reviews` | true | `approvals-read` `change_requests` over the full paginated history (standing requests, any head) and any still-pending requested reviewer from `pr-read` must be zero | `BLOCKED — change request outstanding (block_rejected_reviews unknown)`; `approvals-read unavailable` or `requested_reviewers` unknown → `BLOCKED — review history unavailable` |
| `block_outdated` | true | `git merge-base --is-ancestor <base_sha> <head>` on freshly fetched refs must pass (the head contains the base tip); merge-simulation alone is not enough | `BLOCKED — head behind base (block_outdated unknown)`; the base update is a fix-round or owning-cycle merge of base into the branch, never an automatic rebase |
| `allowed_methods` | unknown at rule level | the neutral method resolved from commission/profile, else `default_merge_style`, maps through the method table below to one `Do` value, one flag and one verification row; the flag must be boolean `true` in `GET /repos/{o}/{r}` re-read immediately before the request | `BLOCKED — method <m> not enabled` / `enablement unknown` / `… has no verification contract` / `default merge style unknown`; no substitution; a server 405 after a passing check is BLOCKED (human-merge stop below) unless the PR is promotion-class and its `Promotion:` edge lists a fallback for that refusal, in which case the fallback is the next and last step (listed fallback below) |
| `required_approvals` absent, null, non-integer or negative (`unknown[]` lists it) | unknown | nothing can satisfy an unknown count | `BLOCKED — required_approvals unknown`; never read as 0 |
| `required_approvals` = integer n ≥ 0 | n | eligible approvals at the current head ≥ n | existing "missing eligible approval" stop |
| `enable_status_check` absent or non-boolean | unknown (`status_checks=unknown`) | as the enabled-with-unknown-contexts row | as below |
| `enable_status_check=false` | `status_checks=disabled`, `required_contexts=[]` | protection requires no contexts; the profile's `ci=` policy decides: `remote-required` with an empty required set is `ci: unavailable` (never green); `local-fallback:<id>` uses the named local evidence; `none` as the profile states | `BLOCKED — CI unavailable` under remote-required |
| `enable_status_check=true` with `status_check_contexts` null, absent, empty or containing an empty string or non-string (`unknown[]` lists `required_contexts`) | `status_checks=enabled`, `required_contexts` unknown | `remote-required`: nothing can evidence an unknown set; `local-fallback:<id>`: the named local evidence, recorded as `required_contexts unknown; server enforcement applies`; `none` as the profile states | `BLOCKED — required contexts unknown` under remote-required; a server refusal under local-fallback is BLOCKED as today |
| `enable_status_check=true` with a non-empty list of non-empty strings | `required_contexts=<list>` | `ci-status` per context at the head | existing CI gates |
| `user_can_push` / `user_can_merge` absent or non-boolean | unknown | nothing: `user_can_merge` unknown → request not sent (human-merge stop below); `user_can_push` unknown → deferred/pending filing ([closeout](../../../cycle-review/reference/closeout.md)) | `VERIFIED` with `merge: pending — user_can_merge unknown`; filing pending with `permission=unknown` |
| stale-approval handling (`dismiss_stale_approvals`, `ignore_stale_approvals`, not receipt keys) | strict | only eligible approvals at the current head count toward `required_approvals` | existing "missing eligible approval" stop |
| any other rule-only field | server-enforced | nothing client-side; a server refusal is reported verbatim in the outcome receipt | BLOCKED, never retried with force |

When `protected=false` (either source), the rule rows are not consumed — the values are recorded as reported — and
only the profile's `ci=` policy and the ordinary review gates apply.

No `force_merge`, admin override, protection change, marking ready (except the cycle-PR draft removal in cycle-review closeout.md and cycle-implement's ready transition in terminal-states.md), review dismissal, retry on a different head or method substitution. Substitution means a method the commission, profile or `Promotion:` edge did not list for that refusal. A listed `<m>|<fallback>` edge permits exactly one fallback on 405/422 after re-checking its enablement and unchanged head/base; ledger `PROMOTION method=<used>`. Unavailable fallback: the [promotion refusal](../../../cycle-review/reference/promotion.md) with `reason=method-unavailable`, no request. Ordinary PRs and edges without a fallback end at the first refusal.

## Review and conditional merge

`cycle-review` uses these additional 1.24.6 operations after its purpose and
evidence checks. Its explicit `action=merge` supplies authority for the named
PR; an ordinary review or implementation commission does not.

| Purpose | API operation under `/api/v1` |
|---|---|
| Native review history | Complete paginated `GET /repos/{owner}/{repo}/pulls/{index}/reviews` |
| Submit review at the frozen head | `POST /repos/{owner}/{repo}/pulls/{index}/reviews` with `commit_id`, `body` and a supported `event` |
| Merge the named PR | `POST /repos/{owner}/{repo}/pulls/{index}/merge` |
| Confirm result | `GET /repos/{owner}/{repo}/pulls/{index}` and target Git history; `/pulls/{index}/merge` returns 204 when merged |

Publish a concise review tied to `commit_id`; prefer `event: COMMENT` for the
cycle's evidence summary. A fresh model reviewer is not a separate Gitea user.
Do not manufacture required approvals, approve the calling account's own PR,
or dismiss another review. Preserve a stable cycle/snapshot marker in the body
and query existing reviews before retrying a timed-out POST; never duplicate
an ambiguous write blindly. A PR head that changed before posting requires
an explicitly historical review or a refreshed assessment, not current approval.

`approvals-read` pages `GET /repos/{o}/{r}/pulls/{index}/reviews` with explicit `page`/`limit` until a page is
shorter than `limit`; a failed page is `approvals-read unavailable` (never a count). Group submitted reviews by
`user.id` (ignore `state` `PENDING`), order each group by `submitted_at` then `id`. A reviewer's **standing
request** is their latest review whose `state` is the server's request-changes literal with `dismissed=false`,
unless a later review by the same reviewer has the approval literal; a later comment-type review does not clear
it, and `stale=true` or a `commit_id` older than the current head does not clear it (a request on an earlier head
stands). `change_requests` is the number of reviewers with a standing request; `change_request_reviews[]` lists
`{user, review_id, commit_id, stale}`. An **eligible approval** is a reviewer's latest review with the approval
literal, `dismissed=false`, `stale=false` and `commit_id` equal to the current head (approvals are current-head
only; an earlier-head approval is counted under `stale`). A `state` literal the adapter does not recognise is
ledgered `FORGE approvals-read note unknown-state=<literal>` and counted as a standing request (conservative). The
1.24.6 schema types `ReviewStateType` as a bare string: the adapter records the observed literals in the receipt
and the mapping it applied (`APPROVED` → approval, `REQUEST_CHANGES` → request, as the server documents them); a
live receipt must confirm them before the banner date advances for this path.
On complete history record `history_complete=true`; an incomplete page sequence is unavailable, never zero.

### Merge method mapping

Resolve the neutral method from the commission, the `Promotion:` edge or `Delivery: merge=`; `default` is the
repository's `default_merge_style` from `GET /repos/{o}/{r}`, re-read immediately before the request together
with the `allow_*` flags. Map by this table only:

| Neutral method | `Do` sent | Enablement flag (`GET /repos/{o}/{r}`) | `default_merge_style` value that resolves to it | forge.md verification row |
|---|---|---|---|---|
| `merge` | `merge` | `allow_merge_commits` | `merge` | merge commit |
| `squash` | `squash` | `allow_squash_merge` | `squash` | squash |
| `rebase` | `rebase` | `allow_rebase` | `rebase` | rebase |
| `ff-only` | `fast-forward-only` | `allow_fast_forward_only_merge` | `fast-forward-only` | fast-forward |
| — | `rebase-merge` | `allow_rebase_explicit` | `rebase-merge` | none: never sent |
| — | `manually-merged` | — | — | none: never sent |

A false enablement flag gives `BLOCKED — method <m> not enabled`; an absent/empty/unknown default gives `BLOCKED — default merge style unknown`. Stops before the sent line, each `BLOCKED` with the message in the outcome-less ledger line `FORGE merge refused
<reason>`: `method-no-contract` when the resolved value has no verification row (`merge=default` with
`default_merge_style=rebase-merge`: `BLOCKED — repository default merge style rebase-merge has no verification
contract; set Delivery: merge=<merge|squash|rebase|ff-only> or change the repository default`);
`default-unknown` when `merge=default` and `default_merge_style` is absent, empty or not one of the five values;
`method-not-enabled` when the row's flag is not boolean `true` (absent or non-boolean counts as not enabled:
`BLOCKED — method <m> enablement unknown`). The pre-send receipt records both `method=<neutral>` and
`request_value=<Do>`; verification uses the row the table names, never the shape of `<M>`. No substitution: a
stop names the fix, the cycle never picks another method (promotion fallbacks are listed methods; [promotion.md](../../../cycle-review/reference/promotion.md)).

### Merge request

Re-read current PR head, target,
draft/closed state, required statuses, approvals, dependencies and deployment
triggers. Only a passing final gate allows this JSON-serialized request:

```json
{
  "Do": "<verified allowed method>",
  "head_commit_id": "<full verified PR head SHA>",
  "force_merge": false,
  "merge_when_checks_succeed": false,
  "delete_branch_after_merge": false
}
```

Never use `Do: manually-merged`, a state=closed PATCH, or an auto-merge queue
as a substitute. Any rejected gate, conflict or head mismatch stops the mutation;
refresh the evidence within cycle-review's cap, never force or silently resolve conflicts.

Write the pre-send `merge` receipt — PR, `head_sha`, `base_sha` (the target tip re-read immediately before),
neutral `method`, the `Do` value from the method table, `request_stamp`, and `sim_tree` when the pre-merge
simulation ran. For every profile, with or without Tracks, write the existing receipt keys, then run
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
Exclude the refused outcome from selection and use a new number for the next attempt. An HTTP success or lost response is
not the receipt: write the outcome receipt naming the pre-send one, then read back `merged`, `merge_commit_sha`,
`merged_by.login`, `merged_at`, actual PR coordinates and the target history.
Verify the resulting commit/tree using [forge.md](../forge.md)'s selected mode;
squash/rebase need not preserve head ancestry.
Report an unexpected result without automatically reverting shared history.

The API guards `head_commit_id`; it has no expected-target-SHA field. Re-read
the target immediately before the request and record this limit. If policy
requires atomic preservation of the tested target, use an available server
mechanism that enforces it or remain blocked; do not invent a client-side
guarantee. An enabled fast-forward-only method can preserve the tested head
tree when its ancestry requirements hold. Never change server protections to
manufacture that capability during a review.

### Human-merge stop

Read the base's `user_can_merge` at framing and again at the final gate. Run the full review even when false. Under `action=merge`, after the other review gates pass, `user_can_merge=false` sends no merge request: `VERIFIED`, `merge: pending human — <login> cannot merge <base>`; nothing is forced. Unknown permission sends no request: `VERIFIED`, `merge: pending — user_can_merge unknown`. Under `action=review`, retain the usual flow and record the permission fact in Delivery.

A merge-request 403 is the same VERIFIED human-merge stop discovered late; record the status in the outcome receipt. After `user_can_merge=true`, a 405/409/422 is `BLOCKED` with the server message, except that a promotion edge's listed 405/422 fallback is the next and last request. Re-check fallback `allow_*` and unchanged head/base before sending; fallback 405/409/422 or 409 at any step is BLOCKED; 403 at either step is the human-merge stop. Every request has a pre-send and outcome receipt recording the fallback or stop. Never retry a method or head beyond the existing two head/base refreshes. These rules apply unchanged to promotion-class PRs; see [promotion filing](../../../cycle-review/reference/promotion.md#findings-and-records).

Recommended Gitea setup for a least-privilege bot ("a person approves, the bot merges"): on each branch cycles
merge into, set `required_approvals` to at least 1, enable the approvals whitelist with people only
(`approvals_whitelist_username` never names the bot), and enable the merge whitelist with the bot in
`merge_whitelist_usernames`. A person's approval is then the control; the cycle's gate checks it and merges as
the bot. A branch without this setup keeps the `VERIFIED` human-merge stop. These are server settings the
approver changes; a cycle never changes them.

## References and text cases

API fields are checked against the deployed schema; merge behavior is also
described by the [Gitea 1.24.6 merge handler](https://github.com/go-gitea/gitea/blob/v1.24.6/routers/api/v1/repo/pull.go).

Official version-specific references:
[API usage](https://docs.gitea.com/1.24/development/api-usage/),
[Actions differences](https://docs.gitea.com/1.24/usage/actions/comparison/),
[Actions FAQ](https://docs.gitea.com/1.24/usage/actions/faq/), and
[pull requests](https://docs.gitea.com/1.24/usage/pull-request/).
Use the deployed schema as the authority for REST fields.

Text cases (identity contract):
- Positive `identity_login_match`: `user=ci-bot`, helper returns `username=ci-bot`, `GET /user` login `ci-bot`; `auth: ok mechanism=credential-helper login=ci-bot identity=ok`; `forge_identity.json` has `user`, `login`, `user_id`, `is_admin`, `repo_permissions`, `identity_checked`, `auth_receipt`.
- Negative `identity_login_mismatch_refused`: `GET /user` login `other-bot`; receipt `auth: unavailable mechanism=credential-helper reason=identity-mismatch expected=ci-bot observed=other-bot`; stop `identity refused: https://git.example.org authenticated as other-bot; Delivery user=ci-bot`; no remote mutation.
- Negative `identity_helper_substitutes_username`: helper answers `username=other-bot` to a fill for `ci-bot`; `auth: unavailable mechanism=credential-helper reason=no-credential-for-user`; no `GET /user` call with that credential.

Text cases (no forge executable is bundled):
- Positive `protection_full_admin_effective_rule`: rule list 200 and branch 200 with `effective_branch_protection_name=main-rule`; `source=branch_protections`, rule-only keys from that rule, `unknown=[]`, `user_can_*` from the branch endpoint.
- Positive `protection_fallback_403_branch_endpoint`: rule list 403, branch 200 (`protected=true, required_approvals=0, enable_status_check=false, status_check_contexts=null, user_can_push=false, user_can_merge=false`); receipt `source=branch-endpoint protected=true required_contexts=[] required_approvals=0 user_can_push=false user_can_merge=false unknown=[block_outdated,block_rejected_reviews,allowed_methods]`; ledger `FORGE protection-read ok ref=main source=branch-endpoint protected=true user_can_push=false user_can_merge=false unknown=block_outdated,block_rejected_reviews,allowed_methods`.
- Positive `protection_fallback_contexts_enabled`: branch 200 with `enable_status_check=true, status_check_contexts=["lint","test"]`; `required_contexts=[lint,test]`.
- Negative `protection_404_repo_invisible_unavailable`: rule list 404; `FORGE protection-read unavailable reason=repo-not-visible login=ci-bot`; classification pending; never `protected=false`.
- Negative `protection_401_unauthenticated`: `unavailable reason=unauthenticated`; identity check re-run.
- Negative `protection_5xx_pending`: 503 twice within the bounded wait; `unavailable reason=server-error`; classification pending; first push blocked until it passes.
- Positive `protection_admin_absent_ref_glob`: rule list 200 with one rule `release/*`, branch 404 for `release/1.2`; receipt `ref_state=absent protected=true protected_source=rule-glob matched_rule=release/*`; the lifecycle refuses before first push with `branch refused: release/1.2 is a chain, release or hotfix head; promotions are separate commissioned PRs`; no push, no post-push read, no PR created.
- Negative `protection_admin_absent_ref_nonrelease_glob_refused`: rule list 200
  with one rule `cycle/*`, branch 404 for `cycle/2026-10-15-x`; receipt
  `ref_state=absent protected=true protected_source=rule-glob matched_rule=cycle/*`;
  the lifecycle refuses before first push with
  `branch refused: cycle/2026-10-15-x is a chain, release or hotfix head; promotions are separate commissioned PRs`;
  no push, no post-push read, no PR created.
- Negative `protection_admin_absent_ref_glob_ambiguous`: rules `release/*` and `{main,dev}`; branch 404 for `cycle/2026-10-13-x`; `protected` unknown, `glob_ambiguous={main,dev}`; classification pending; post-push read decides.
- Positive `protection_admin_absent_ref_no_match_confirmed`: rules `main`, `release/*`; branch 404 for `cycle/2026-10-13-x`; `protected=false protected_source=rule-glob` provisional; post-push read `protected=false`; PR creation proceeds.
- Negative `protection_admin_glob_post_push_disagreement`: prediction `protected=false`, post-push branch read `protected=true`; ledger `FORGE protection-read glob-mismatch ref=cycle/2026-10-13-x predicted=false observed=true`; branch endpoint wins; `branch refused: …` stop as in the post-push protected-head refusal.
- Negative `protection_branch_401_unavailable`: rule list 403, branch 401; `unavailable reason=unauthenticated endpoint=branch`; identity check re-run; classification pending.
- Negative `protection_branch_403_unavailable`: rule list 200, branch 403 for `main`; `unavailable reason=branch-forbidden login=ci-bot ref=main`; the readable rule list does not classify; pending.
- Negative `protection_branch_5xx_pending`: rule list 403, branch 503 twice within the bounded wait; `unavailable reason=server-error endpoint=branch`; pending; first push blocked until it passes.
- Negative `protection_branch_schema_drift`: branch 200 whose body lacks `protected`; `unavailable reason=schema endpoint=branch field=protected`; banner date not advanced; pending.
- Negative `gate_unknown_rejected_reviews_blocks`: `unknown` has `block_rejected_reviews`, `approvals-read` `change_requests=1`; `BLOCKED — change request outstanding (block_rejected_reviews unknown)`.
- Negative `gate_unknown_outdated_requires_fresh_head`: `unknown` has `block_outdated`, base tip not an ancestor of head, merge-simulation clean; `BLOCKED — head behind base (block_outdated unknown)`; no automatic rebase.
- Positive `gate_unknown_outdated_fresh_head_passes`: head contains base tip; gate continues.
- Positive `gate_method_verified_from_repo_settings`: `allowed_methods` unknown; `merge=default`, `default_merge_style=merge`, `allow_merge_commits=true` re-read before the request; method `merge` sent.
- Negative `gate_method_not_enabled`: profile `merge=squash`, `allow_squash_merge=false`; `BLOCKED — method squash not enabled`; no substitution.
- Negative `gate_no_method_substitution_on_405`: ordinary PR (no `Promotion:` edge), method enabled, server 405; `BLOCKED` with the server message; no second request with another method.
- Negative `gate_empty_contexts_not_green`: `required_contexts=[]` under `ci=remote-required`; `ci: unavailable`; BLOCKED; under `ci=local-fallback:D-1` the named local evidence decides.
- Positive `gate_stale_approval_not_counted`: approval at an older head, `required_approvals=1`; missing eligible approval stop as today.
- Negative `gate_never_force`: every merge request carries `force_merge:false`; a receipt showing otherwise fails review of the implementation.
- Positive `gate_method_table_ff_only_maps_fast_forward_only`: `merge=ff-only`, `allow_fast_forward_only_merge=true`; request `Do: fast-forward-only`; pre-send receipt `method=ff-only request_value=fast-forward-only`; verified by the fast-forward row.
- Positive `gate_default_resolves_through_table`: `merge=default`, `default_merge_style=squash`, `allow_squash_merge=true`; `Do: squash`; squash row.
- Negative `gate_default_rebase_merge_stops_before_request`: `merge=default`, `default_merge_style=rebase-merge`; `BLOCKED — repository default merge style rebase-merge has no verification contract; set Delivery: merge=<merge|squash|rebase|ff-only> or change the repository default`; no request; no substitution.
- Negative `gate_default_style_unknown_stops`: `merge=default`, `default_merge_style` absent; `BLOCKED — default merge style unknown`; no request.
- Negative `gate_method_flag_not_boolean_blocks`: `merge=rebase`, `allow_rebase` absent from the re-read body; `BLOCKED — method rebase enablement unknown`; no request.
- Negative `gate_manually_merged_never_sent`: any proposed `Do: manually-merged` (or `rebase-merge`) request is refused by the text; a receipt showing one fails review of the implementation.
- Negative `gate_change_request_earlier_head_blocks`: reviewer `jane` requested changes at head `<sha1>` (`dismissed=false`, `stale=true`), current head `<sha2>`, no later approval by `jane`; `change_requests=1`; `BLOCKED — change request outstanding (block_rejected_reviews unknown)`.
- Positive `gate_change_request_dismissed_not_counted`: the same review with `dismissed=true`; `change_requests=0` (other gates unchanged).
- Positive `gate_change_request_superseded_by_approval`: `jane` later approved at `<sha2>`; `change_requests=0`; the approval is eligible (current head, not stale, not dismissed).
- Negative `gate_change_request_followed_by_comment_still_counts`: `jane` later posted a comment-type review at `<sha2>`; `change_requests=1`; blocks.
- Negative `gate_approval_earlier_head_not_eligible`: `jane` approved at `<sha1>` only; `eligible_count=0`, `stale=1`; missing eligible approval stop when `required_approvals≥1`.
- Negative `gate_review_history_pagination_incomplete_blocks`: page 2 of the reviews list fails; `approvals-read unavailable`; `BLOCKED — review history unavailable`; never `change_requests=0`.
- Negative `gate_requested_reviewer_pending_blocks`: `block_rejected_reviews` unknown, `approvals-read` `change_requests=0`, `pr-read` `requested_reviewers=[jane]` (a re-request after a change request); `BLOCKED — change request outstanding (block_rejected_reviews unknown)`; no request.
- Positive `gate_requested_reviewers_empty_passes`: `block_rejected_reviews` unknown, `approvals-read` `change_requests=0`, the PR GET returns `requested_reviewers: []` and `requested_reviewers_teams: []` (or `null` for either); `pr-read` `requested_reviewers=[]`; the gate passes on this condition (other gates unchanged).
- Negative `gate_unknown_review_state_counts_as_request`: a review `state` literal the adapter does not map; ledger `FORGE approvals-read note unknown-state=<literal>`; counted as a standing request.
- Negative `protection_required_approvals_missing_unknown_blocks`: branch 200 without `required_approvals`; receipt lists it in `unknown[]`; `BLOCKED — required_approvals unknown`; never 0.
- Negative `protection_required_approvals_malformed_unknown`: `required_approvals: "1"` or `-1`; same.
- Positive `protection_status_check_disabled_empty_contexts`: `enable_status_check=false, status_check_contexts=null`; `status_checks=disabled required_contexts=[]`; `ci=` policy decides (the empty-context gate uses this body under `remote-required`).
- Negative `protection_status_check_enabled_null_contexts_unknown`: `enable_status_check=true, status_check_contexts=null`; `status_checks=enabled`, `required_contexts` in `unknown[]`; under `remote-required` `BLOCKED — required contexts unknown`; never `required_contexts=[]`.
- Negative `protection_status_check_enabled_empty_list_unknown`: `status_check_contexts=[]` with `enable_status_check=true`; same as null.
- Negative `protection_enable_status_check_missing_unknown`: `enable_status_check` absent; `status_checks=unknown`; gated as enabled-unknown.
- Positive `protection_user_can_fields_missing_unknown`: body lacks `user_can_push` and `user_can_merge`; both in `unknown[]`; merge request not sent (`VERIFIED`, `merge: pending — user_can_merge unknown`); any filing pending with `permission=unknown`.
- Positive `protection_rule_list_fields_validated`: admin caller, effective rule with `required_approvals: null`; `unknown[]` lists it; `BLOCKED — required_approvals unknown`.

Text cases (no forge executable is bundled):
- Positive `gitea_recommended_setup_documented`: least-privilege Gitea bot setup; hub-profile-template.md and forge/gitea.md "## Review and conditional merge" each carry the recommended-setup paragraph verbatim, with generic names only.
