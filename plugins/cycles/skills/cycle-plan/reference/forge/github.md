# GitHub delivery adapter

verified against: none — SPEC; a live cycle must fill the verified line before this adapter may mutate

Use the [forge contract](../forge.md) and [lifecycle](../branch-pr-lifecycle.md).
Follow [forge.md's unverified-adapter rule](../forge.md#pr-always-d-csr-3).

Select `auth=cli:gh` for an existing authenticated CLI; inspect installed help
without installing tools or changing login settings. Do not print or persist
credentials. Discover the server's API root/version and repository identity;
REST paths below are relative to that root, with PR paths under
`/repos/{owner}/{repo}`. Encode path segments and paginate list operations.
All operations return the contract's receipt fields and ledger line. Preserve
human text and read back writes. Query before retrying an ambiguous write.

Issue operations are unsupported in this adapter; with `forge-issues`, record the item pending.
`pr-list` is unsupported in this adapter; record `open-PR check: unavailable — adapter`.

| Op | Proposed endpoint / CLI and mapping | Verified |
|---|---|---|
| `discover` | `GET /meta`, `GET /repos/{owner}/{repo}` via `gh api`; discover installed server/version, default branch and capabilities | unverified |
| `auth` | `gh auth status` for `cli:gh`; configured helper/store as applicable; never request or log token values | unverified |
| `identity` | `gh api user` `.login` against `user=`; refuse on mismatch | unverified |
| `push-branch` | `git push <remote> <sha>:refs/heads/<b>` (the author-checked commit); verify the remote SHA equals it with `git ls-remote` | unverified |
| `pr-find` | `GET /pulls?state=all&base=<base>&head=<owner>:<head>`; paginate and match exact head/base repositories and refs | unverified |
| `pr-create` | `POST /pulls` with base, head, title, body from body-file and `draft: true`; only after `pr-find` | unverified |
| `pr-update` | `PATCH /pulls/{n}` for owned title/body; `gh pr ready` or GraphQL `markPullRequestReadyForReview` for ready, `convertPullRequestToDraft` for draft | unverified |
| `pr-read` | `GET /pulls/{n}`; state, draft, head SHA, base, mergeable and merged fields | unverified |
| `ci-status` | `GET /commits/{sha}/check-runs`, `/commits/{sha}/statuses` and `/commits/{sha}/status` against `required_status_checks`; absent required evidence is unavailable | unverified |
| `review-post` | `POST /pulls/{n}/reviews {commit_id, body, event: COMMENT}` at frozen head; approval only for an eligible identity | unverified |
| `approvals-read` | `GET /pulls/{n}/reviews`; evaluate eligible current approvals, stale reviews/change requests against native policy | unverified |
| `protection-read` | `GET /branches/{ref}/protection` and `/rules/branches/{ref}`, plus repository merge settings; required checks/approvals, freshness and allowed methods | unverified |
| `merge` | `PUT /pulls/{n}/merge {sha, merge_method}` conditional on frozen head; never force or auto-queue | unverified |
| `merge-verify` | `GET /pulls/{n}` for merged state and merge SHA; fetch target and `git merge-base --is-ancestor <merge-sha> <target>` | unverified |

Commit/check/branch/rule paths in the table also use the repository prefix.
Verify API versions, fields, pagination, native protection/ruleset semantics,
draft transitions and SHA guards against vendor docs and installed capabilities
before filling the banner. A model review is not a separate native approver.

Text cases (identity contract):
- Positive `identity_other_forge_spec`: `forge=github user=ci-bot`; binding set; adapter refuses mutation as unverified (existing rule), identity row documented as unverified; no new stop.
