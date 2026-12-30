# One branch from plan to pull request

Read at preflight in the spec, plan and implementation cycles. Opus owns Git, PR administration and CI
evidence; workers retain their existing authoring/review boundaries. Resolve
the profile's delivery policy before using the [forge contract](forge.md). Editing these
skills alone does not commission a cycle.

## Branch identity and preparation

Cycle-spec creates a fresh branch before drafting or launching workers. A plan commissioned from its spec continues its recorded branch when the PR is unmerged or pending, and continues the PR when open. Every other **new plan** creates a fresh branch before drafting or launching workers. Default: `cycle/YYYY-MM-DD-<slug-with-hyphens>`; for cycle-plan, `branch=<name>` selects
another fresh name. Delivery always commits on that branch and publishes or records pending.
A resume or plan revision reuses the recorded branch; it is not a new plan.

1. Resolve the plan-owning repo and selected root that owns NEXT; they may
   be different repos. Resolve each remote and owner/repo from the profile,
   Git metadata and forge `discover`; never assume `origin`, `main`, or a hub
   remote for a member repo. With `user=` set and a forge other than `none`, run the push-identity check
   in Publication and authority from each pushing checkout now, before fetch
   or `ls-remote` discovery; ledger `PUSH-IDENTITY <repo> <remote> <login> ok|mismatch`
   with the actual result. Report a mismatch with the fix named in Publication
   and authority: set `credential.<push-url>.username` in that checkout;
   `<push-url>` is printed with userinfo removed.
   Write no `push-branch` refusal line at preflight because nothing was pushed;
   delivery to that repo is unauthorised, but local work continues. Every later
   push still runs that check and stops there on mismatch.
   Resolve and record each repo's base (the plan
   owner's from `base=<ref>` when given) in this order:
   - Explicit `base=<ref>` (`source=arg`): require non-empty
     `git ls-remote --heads <remote> refs/heads/<ref>`; offline, use a locally
     available identity marked `freshness unverified`. An absent explicit ref
     stops with `missing base: <ref> not found on <remote> for <repo>`;
     do not fall through to another base.
   - Forge `discover`'s `default_branch` (`source=discover`): fetch and freeze
     `refs/remotes/<remote>/<default_branch>`.
   - `git ls-remote --symref <remote> HEAD` (`source=symref`): parse `ref: refs/heads/<name>`
     for HEAD, then fetch and freeze that branch.
   - Offline only (`source=local`): `git symbolic-ref -q refs/remotes/<remote>/HEAD`, marked
     `freshness unverified`.
   - Otherwise stop before creating any branch with exactly
     `missing base: no default branch resolvable for <repo>; pass base=<ref>`.
   Freeze the full commit SHA (fetch the explicit base when online); ledger
   `BASE <repo> <name> <sha> source=arg|discover|symref|local` with the actual
   source. Never include local unpublished commits in a PR.
   Classify using forge `discover` and `protection-read` (either source; the branch endpoint supplies effective protection when the rule list is refused) for the named ref,
   independently of any profile line. An explicit
   base naming a protected non-default branch stops with exactly
   `base refused: <ref> is a promotion target; promotions are separate commissioned PRs`.
   A requested `branch=<name>` that is protected or matches `release/*` or
   `hotfix/*` stops with exactly
   `branch refused: <name> is a chain, release or hotfix head; promotions are separate commissioned PRs`.
   Online, classify and apply both refusals before creating the branch.
   Offline, `protection-read unavailable`, or `ref_state=absent`: record classification as pending; it must pass before first push or PR creation. The sole first-push exception is an absent new ref: apply name-pattern refusals now, create and push, then re-read protection before PR creation. A provisional admin-glob `protected=true` refuses before first push with the `branch refused:` message above; `glob_ambiguous` or a provisional `protected=false` proceeds to first push, and the post-push read decides. No 401/403/404/5xx/schema failure is treated as `protected=false`. See [two-source response rules](forge/gitea.md#branch-protection-two-sources).
   Plan and implementation cycles never create chain-branch PRs.
2. Inspect status, index, worktrees, hooks and any checkout/runtime freeze.
   Do not switch a checkout being used by a run, overwrite dirty/staged work,
   stash someone else's changes or reset a branch. Unrelated, noncolliding
   untracked files may stay only when recorded and preserved in the baseline.
   If a checkout cannot safely switch, prepare an isolated integration
   worktree and resolve its policy, trust and canonical map **before** any
   baseline, or report the specific preparation gap. Do not reinterpret a
   running cycle's canonical map as a worker-worktree map.
3. Validate the name with `git check-ref-format --branch`, rejecting option
   prefixes and shorthand such as `@{-1}`. Check local refs, remote refs and
   `git worktree list --porcelain` for collisions. Create with
   `git switch -c <branch> <base-sha>` in each owning checkout (one checkout
   when plan and NEXT share a repo). Never `switch -C`, `checkout -B`, reset,
   force-push or reuse an unrelated branch. A known collision gets a new
   recorded suffix; a resume must prove identity instead. An offline remote
   collision check stays pending and must pass before first push.
4. Verify symbolic branch, HEAD, base ancestry and preserved working state.
   Freeze `$S/branches.md` with the fields below and ledger its hash, then
   take the ordinary all-repository baseline. Branch identity is an extra
   gate: `capture.sh` records HEAD/content but does not prove branch ownership.

Text cases (no resolver executable is bundled):
- Positive `resolve_explicit_base`: remote-verified explicit ref wins; freeze its SHA, source=arg.
- Positive `resolve_discover_default` (default `main`): fetch/freeze the discovered name, source=discover.
- Positive `resolve_discover_default` (default `dev`): fetch/freeze the discovered name, source=discover; names are data.
- Positive `resolve_symref_fallback`: absent discovery, parse remote HEAD and fetch/freeze, source=symref.
- Negative `resolve_stop_unset`: no resolvable base stops with `missing base: no default branch resolvable for <repo>; pass base=<ref>`.
- Negative `resolve_stop_explicit_absent`: absent explicit ref stops with `missing base: <ref> not found on <remote> for <repo>`; do not fall through to another base.
- Negative `resolve_refuse_chain_base`: explicit protected non-default base stops with `base refused: <ref> is a promotion target; promotions are separate commissioned PRs`.
- Negative `resolve_refuse_chain_head`: `branch=staging` (protected) and `branch=hotfix/x` (pattern) each stop with `branch refused: <name> is a chain, release or hotfix head; promotions are separate commissioned PRs`.

The plan contains a durable **Branch and delivery** table:

| Repo ID / local root | Remote / owner / repo | Base branch / frozen base SHA | Cycle branch | PR / delivery state |
|---|---|---|---|---|
| Actual resolved values | Sanitized identity, no credentials | Exact start and intended PR target | Persistent branch | URL/number, or PR: pending — <reason> |
| PR title: | <title> | — | — | — |

Declare the PR title in this row; the Planning publication rule below specifies its release-title form.

Put the same table in the execution manifest/record. `$S/branches.md` also
records each initial HEAD, canonical integration checkout, owning plan path
and exact publication authority. Current/accepted/pushed/tested HEADs belong
in the ledger and PR body, not self-referential hashes in their own commit.
The scratch map is immutable: its PR column is the initial snapshot. Stable
PR receipts update the durable plan/record table, and subsequent delivery
state goes in the ledger. A commissioned identity/mapping change needs a new
hash-ledgered version with the reason; never overwrite the original map.
Carry the branch-map path/hash, branch names, PR URLs and next delivery step
in RESUME/NEXT within their existing size limits. Use RESUME's `Read` and
`Obligations` and NEXT's `Read`, `Preconditions` and `Next` sections; do not
invent new NEXT headings. A compact pointer to the table is sufficient; do
not change checkpoint schemas or capture formats.

## Implementation continues the branch

Implementation reads the plan's table before authoring. `branch=` can confirm
that identity, never silently replace it. Verify the plan commit is reachable
from the named branch and its latest accepted head matches the ledger. On
resume fetch/read remote state and distinguish the recorded commits from
someone else's movement; never overwrite it or reset to the planning SHA.
Resume the recorded base by its frozen SHA, never re-resolve it by name or
silently rebaseline. If its remote name was renamed, ledger
`BASE alias <old>→<new> <sha>` and record the alias and reason in a new
hash-ledgered branch map (e.g. `branches_v2.md`); never edit the original map
or a published NEXT in place. Republish NEXT through the normal protocol.
Before review or merge, require the server's `pr-read` base ref to equal the
recorded (aliased) base name; fetch that base and require
`git merge-base --is-ancestor <frozen-sha> refs/remotes/<remote>/<name>` to pass.
Either check failing stops review or merge.

For each newly commissioned product repo, create a corresponding fresh branch
(normally the same name) from that repo's verified base **before execution's
baseline**. Record all repo/branch/PR relationships: a hub PR cannot deliver a
product repo's code. Reuse already recorded branches and PRs. A later scope
extension that adds a repo needs the existing explicit scope/baseline process;
never recapture to hide changes. Legacy plans without branch metadata require
a recorded one-time adoption: establish fresh branches, cite the original
plan commit and record the mapping before implementation. An already closed
or merged cycle PR requires an explicitly recorded successor disposition;
do not reopen it or silently recycle its branch.

Item isolation is unchanged: detached Codex worktrees and Claude harness
worktrees start at the recorded integration branch's current accepted HEAD.
Immediately before Step 2.8, prove the canonical target's symbolic branch and
HEAD still equal the recorded branch and expected parent. A mismatch stops
application. Apply accepted commits **only to that branch**; never cherry-pick
them onto the default/base branch. Reconcile an interrupted application from
the actual commit chain before launching another item. Changes to a base
branch require an explicit integration step and renewed affected evidence;
no automatic rebase or default-branch merge inside an item.

## Publication and authority

`pr=auto` is the sole mode. It pushes the exact recorded cycle branch and
creates/updates its PR when the commission or workspace profile grants that
standing authority. Reuse existing authority; no confirmation per push or
PR update. A generic copied skill grants no authority over a different host.
If the forge is `none`, unreachable, unauthorised or unverified, commit on the
branch and write `$S/pr_body_<repo>.md`. Record `PR: pending — <reason>` in
the ledger, the plan's **Branch and delivery** table and NEXT `## Next`.
Add a Paste-free `Preconditions` entry naming the exact `push-branch` and
`pr-create` receipts still owed: repository, remote/ref, intended SHA, base/head
and `$S/forge_<op>_<n>.json` paths. Retain any already completed receipt;
never claim a pending operation succeeded or run local-only without this record.
For `forge=none`, record `PR: pending — forge=none` and do not attempt a push.
Continue permitted local work; ask only for missing authority at the completed hand-off.

Before any push, inspect the **whole PR diff and commit range** against the
target base, not only the last item. It must contain only the plan, accepted
commissioned changes and permitted records; stop on unrelated/unpublished
ancestry or protected data. Check both push and PR workflow triggers so routine
publication cannot silently authorize deployment. Verify the remote identity,
non-default destination and local/remote ancestry. Commits use the checkout's
configured author identity; never override it with `-c user.name`,
`-c user.email` or `--author`.

With `Delivery: user=<login>`, confirm the push identity first: from the pushing checkout or worktree, run
`git credential fill` with only `url=<push-url>` (the remote's push URL; no username), in memory, with
`GIT_TERMINAL_PROMPT=0`, and require its `username` to equal `<login>`. Any other value stops with exactly
`push identity refused: <remote> resolves username <observed> for <push-url>; Delivery user=<login>; set credential.<push-url>.username in that checkout`
and ledgers `FORGE push-branch refused push-identity-mismatch expected=<login> observed=<observed> remote=<remote>`.
In that message and ledger line, `<push-url>` is the push URL with any userinfo (`user[:secret]@`) removed.
The cycle never writes that key, never passes `-c credential.*`, and never embeds a login or secret in the push
URL. The author-identity check below is separate and unchanged: it compares commit authorship to the checkout's
configured author, which has nothing to do with the forge login.
A missing helper credential takes the same stop with empty `<observed>`.
The refusal pushes nothing, leaves that repo's forge unauthorised under this section,
records `PR: pending — push identity mismatch`, and local work continues.
A worktree inherits its main checkout's repo config, so a consumer's fix there
covers its worktrees. Never use a per-command environment credential override.
Record `push_login=<login> push_login_source=credential-fill` in the
`push-branch` receipt when `user=` is set. A successful identity check does not
prove server acceptance; retain the remote-ref equality check below.

Before each push,
`git log --format='%an <%ae>' <from>..<pushed-sha>` must print only the checkout's configured author identity.
`<pushed-sha>` is the exact commit being pushed, including a
commit made on a detached HEAD. `<from>` is the base for a branch the
cycle creates, or the remote branch's pre-push tip when the cycle adds
commits to an existing branch (a reviewed PR's branch). When the cycle
merges the base into the branch, append `^<remote>/<base>`, freshly
fetched, so commits already on the remote base are left out (FU-R7-1).
Any other line stops the push. Run the check immediately before the push and
push exactly the checked commit, never a branch name: another session can add
commits to a shared checkout's branch between the check and the push. Use an
explicit refspec: `git push <remote> <pushed-sha>:refs/heads/<branch>` (never
`--all`, `--mirror`, tags or force). Verify the remote ref equals `<pushed-sha>`.
For every initial `ref_state=absent` receipt that reaches first push (a provisional admin-glob `protected=true` refuses before it, above), regardless of source, re-run `protection-read` immediately after first push and before PR creation. The branch endpoint is authoritative; ledger any `glob-mismatch` per the adapter. `protected=true` applies the existing `branch refused:` message above, leaves the pushed branch and records the stop; unavailable keeps classification pending and creates no PR.

- **Planning:** after the final local document/review commit, push and open
  one draft PR. Keep `Status: ... awaiting <approver>`; a PR or green CI is
  neither plan approval nor an implementation commission. Unreviewed or
  unconverged plans remain drafts with those limitations prominent.
  The PR is created with the title declared as a `PR title:` row under the
  plan's Branch and delivery table; the adapter adds its own draft marker
  where it has one (Gitea `WIP: `). A plan that delivers a release declares
  `release: <bundle or product> <version> — <summary>`, because the forge's
  default merge message quotes the title.
- **Implementation:** update that same PR. Open linked PRs for changed member
  repos after their first accepted commit; do not publish an unaccepted worker
  patch. At phase/terminal close, push accepted changes and records, update
  the PR description and collect CI for its actual head. Retry by querying
  the recorded PR or matching repo/base/head first, never by blind creation.
- **Ready for review:** remove draft only when all work promised by that PR
  has passed local acceptance and independent review. With frozen `CYCLE_TRACK_MIN`, standard supervisor acceptance satisfies the item review condition when its `NO-REVIEWER` line is ledgered and no reviewer is owed. Keep partial, stopped
  or blocked work draft. A completed subset of phases does not complete a PR
  promising the whole plan. Report CI pending/unavailable separately from
  review readiness; never describe such a PR as merge-ready. The transition is
  `pr-update draft=false` followed by a `pr-read` showing `draft == false`.
- **Merge/release/deploy:** separate states and authority. Honour required
  reviewers, status contexts and base freshness. Do not auto-merge, approve
  your own PR, bypass protections, push the base branch, tag, publish packages
  or deploy merely because a PR exists. A new commit invalidates remote checks
  for the old head; changed behavior also needs renewed local review/checks.

An explicit [cycle-review](../../cycle-review/SKILL.md) commission reviews
the assembled PR against its purpose at a tier set by its diff and, for a PR
opened by cycle-plan or cycle-implement, merges it by default once every gate
passes (D-CSC-3, 2026-09-18); `action=review` leaves it open. Sustained
findings are fixed inside that cycle in at most four bounded rounds
(D-CSC-2; cap raised to three by D-MIX-9, 2026-09-21, and to four by D-QT-3, 2026-09-23; six while an F2/F3 MAJOR is open, autonomy.md §2). Planning and implementation never launch it automatically; they
print its command as the next step.

The PR body leads with the problem and delivered behavior, then links the
plan, decisions, review/close-out records, scope and remaining phases. Include
local commands/results with tested SHAs, CI contexts/run links and checked
head, dependencies/merge order for linked PRs, residual risks and rollback.
Preserve human-authored text when updating an existing PR. Use a body file or
structured API argument so newlines and shell metacharacters remain literal.

## Receipts, CI and stopping

Freeze `$S/pr_body_<repo-id>.md` before publication; keep API responses and
delivery evidence in scratch without credentials. After PR creation, a
small exact-path metadata commit may add its stable URL/number to the plan or
execution record and NEXT. This is receipt bookkeeping, not another review
round. Follow the normal checkpoint/NEXT protocol for that commit, check its
scope, push it, and then inspect CI at the **resulting** head. Put the final
pushed SHA and changing CI state in the ledger and PR body to avoid an endless
commit-to-record-its-own-hash loop. Final capture must include every receipt
commit. Record the delivery attempt, including a failed or offline attempt. Then finish
completed work with `checkpoint.sh clear "$S"` or a stop with a hand-off with
`checkpoint.sh release "$S"`. Post-merge receipts (the `Merged:` append
and closed hand-off, plus the conditional governing-plan update under closeout.md) are never published as their own PR. They are docs-only commits made detached at the freshly fetched
hub default tip (resolved per step 1; cycle-review closeout.md adds the parent and
count checks before the push) where the profile grants that standing authority (D-CSC-1). That standing receipt authority now also covers the eligible governing-plan update (a docs path) under cycle-review closeout.md.
An exact already-recorded plan merge is a verified no-op with no plan delta or owed text; no governing plan yields `plan status: not updated — no governing plan` with no owed text; no execution record (review step 2 recorded a governing plan but the merged PR adds no `<C>_record.md`) yields `plan status: not updated — no execution record` with no owed text; every other not-updated result retains the failed condition and exact owed text in appended Delivery (or the existing pending-filing record), NEXT and final output, without backlog filing. Before any hub-default receipt commit, read
`protection-read` for that default: only `user_can_push=true` permits the commit
and push, with the push-identity and author-identity checks unchanged. A
default with false, unknown or unavailable permission leaves a pending filing under
[closeout.md](../../cycle-review/reference/closeout.md), preserving the receipt and
closed stub for an account that can push; never force or fabricate `false`.
The PR comment always records the merge SHA, `merged_by` and `merged_at`; the audit
append is `Merged: <sha> <date> by <merged_by>`. Record merger and filing state
separately: `MERGED` stays truthful after verification, but `none — cycle closed`
requires the receipt on the fetched default, no owed filing and no
unrepresented `close` of closeout.md's chain close set after push and
read-back. For a pending filing, record the delivery attempt, refresh `$S/NEXT.md`, run
`checkpoint.sh next` to validate it and republish the uncommitted hub working-tree copy. In a claimed set the command records `NEXT <sha256> own`. Append that receipt manually only on a reported append failure. Without `.owner/`, ledger the printed result. Finish the hand-off with `checkpoint.sh release "$S"`. Filing-only and hand-filed discharge follow closeout.md.

Record distinct fields: implementation status; publication `pending|open`;
PR `draft|ready|closed|merged`; local checks with tested SHA; remote CI
`pass|fail|pending|unavailable` with head SHA and contexts. Pending publication
is unfinished delivery, even if implementation passed. Never equate a local
pass, empty status list, missing runner, stale run, API error or mirror sync
with remote CI success. Poll existing runs for a bounded period (default ten
minutes, waits at most 60 seconds); then persist the next check instead of
retrying indefinitely or commissioning infrastructure repairs. A CI failure
inside scope returns through the normal item/review gates; an infrastructure
failure records a concrete blocker and preserves the branch/PR.

Use the workspace's existing CI/CD system and required checks. Workflow
changes belong in the plan and normal implementation review. Where remote CI
is intentionally inactive, show the authorized local fallback and remote
`unavailable`; do not create fake success statuses. Runner registration,
secrets, webhooks, protection changes and deployment activation require their
own commission. Keep release and deployment gates in CD; PR jobs must not
receive production secrets or mount protected data. Never infer feature
parity from YAML syntax: use `discover` for the installed forge's version/capabilities.

Text cases (identity contract):
- Positive `push_identity_match`: fill with `url=<push-url>` returns `username=ci-bot`; `push-branch` receipt `push_login=ci-bot push_login_source=credential-fill`; author check then push as today.
- Negative `push_identity_mismatch_refused`: fill returns `username=other-bot` (repo-local key); stop `push identity refused: origin resolves username other-bot for https://git.example.org/<owner>/<repo>.git; Delivery user=ci-bot; set credential.https://git.example.org/<owner>/<repo>.git.username in that checkout`; nothing pushed; no config written.
- Negative `push_identity_no_override`: a proposed `-c credential.*.username=` or `https://ci-bot@…` push URL is refused by the text; only the checkout's own config decides.
- Positive `author_check_independent_of_login`: login `ci-bot`, checkout author `Jane Doe <jane@example.org>`; `git log --format='%an <%ae>'` prints only that identity; passes; `user=` plays no part.

Text cases (no forge executable is bundled):
- Positive `protection_absent_ref_pending`: rule list 403, branch 404 for `cycle/2026-10-13-x`; receipt `ref_state=absent unknown=[protected,…]`; pattern refusals applied; branch created; after first push the re-read returns `protected=false` and PR creation proceeds.
- Negative `protection_absent_ref_protected_after_push`: as above but the post-push read returns `protected=true`; stop `branch refused: cycle/2026-10-13-x is a chain, release or hotfix head; promotions are separate commissioned PRs`; no PR created; branch left and recorded.
