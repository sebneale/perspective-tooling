# Azure DevOps delivery adapter

verified against: none — SPEC; a live cycle must fill the verified line before this adapter may mutate

Use the [forge contract](../forge.md) and [lifecycle](../branch-pr-lifecycle.md).
Follow [forge.md's unverified-adapter rule](../forge.md#pr-always-d-csr-3).

Select `auth=cli:az` for an existing authenticated CLI; inspect installed help
and extensions without installing or changing login settings. Do not print or
persist credentials. Resolve the server/project/repository and supported API
version through discovery; proposed paths below are relative to the selected
server/project (`{repo}` is the repository ID). Paginate all list operations.
All operations return the contract's receipt fields and ledger line. Preserve
human text, exact base/head identities and read-back after writes; an ambiguous
write requires a query before retrying. No forced merge or auto-complete queue.

Issue operations are unsupported in this adapter; with `forge-issues`, record the item pending.
`pr-list` is unsupported in this adapter; record `open-PR check: unavailable — adapter`.

| Op | Proposed endpoint / CLI and mapping | Verified |
|---|---|---|
| `discover` | `az devops project show`; `az repos show`; inspect server API version/capabilities and repository `defaultBranch` | unverified |
| `auth` | Existing `cli:az` authentication; credential helper/store as configured; resolve availability without logging secrets | unverified |
| `identity` | `az account show` / connection data against `user=`; refuse on mismatch | unverified |
| `push-branch` | `git push <remote> <sha>:refs/heads/<b>` (the author-checked commit); verify the remote SHA equals it with `git ls-remote` | unverified |
| `pr-find` | `GET /_apis/git/repositories/{repo}/pullrequests`; filter source/target refs and exact repo identities, including closed states and pagination | unverified |
| `pr-create` | `POST /_apis/git/repositories/{repo}/pullrequests` with source/target refs, title, description from body-file, `isDraft: true`; only after `pr-find` | unverified |
| `pr-update` | `PATCH /_apis/git/repositories/{repo}/pullrequests/{n}` with owned title/description changes; `isDraft:false` to publish ready-for-review | unverified |
| `pr-read` | `GET /_apis/git/repositories/{repo}/pullrequests/{n}`; map status, `isDraft`, `lastMergeSourceCommit.commitId`, target ref and merge state | unverified |
| `ci-status` | `GET /_apis/policy/evaluations` for PR artifact and `GET /_apis/build/builds` for the PR ref; match source SHA and required policies; missing evidence is unavailable | unverified |
| `review-post` | `POST /_apis/git/repositories/{repo}/pullrequests/{n}/threads`; comment thread tied to frozen head/iteration; preserve thread ID and commit in receipt | unverified |
| `approvals-read` | `GET /_apis/git/repositories/{repo}/pullrequests/{n}/reviewers` plus policy evaluations; reviewer vote and stale/change-request rules; threads are not approvals | unverified |
| `protection-read` | `GET /_apis/policy/configurations` scoped to target repository/ref; required checks/approvals, freshness and allowed merge strategies | unverified |
| `merge` | `PATCH /_apis/git/repositories/{repo}/pullrequests/{n}` with `status: completed`, `lastMergeSourceCommit.commitId=<head>`, `completionOptions.mergeStrategy`; do not bypass policies | unverified |
| `merge-verify` | GET the PR again: completed state and `lastMergeCommit.commitId`; fetch target and `git merge-base --is-ancestor <merge-sha> <target>` | unverified |

Native approval mutation, if separately eligible and authorized, uses the PR
reviewer vote operation (`PUT /_apis/git/repositories/{repo}/pullrequests/{n}/reviewers/{id}`,
unverified). Default `review-post` creates a comment thread, never a fabricated
approval. Verify supported API versions, request fields, pagination and SHA
guards against vendor docs and installed capabilities before filling the banner.
