# Cycle workspace profile — replace every angle-bracket field

All relative paths below are relative to the selected Git root (hub or
standalone repo). This file is declarative Markdown, never a shell script. Fill it from this workspace's
actual policies before using a cycle. No blank or placeholder means
permission, an empty inventory, or a passed check.

| Field | Value |
|---|---|
| Workspace kind | <hub or repo> |
| Approver | <person or role holding decision authority> |
| Approval gate label | <gate label rendered in approval stops; default APPROVER-GATE> |
| Repository inventory | <canonical manifest path and checkout-resolution rule, or explicit complete ID/path list; selected root ID is hub; a standalone repo has only that row> |
| Scratch parent | <one absolute dedicated scratch path for this hub, outside repositories; no per-host values> |
| Cycle interpreter | <Python executable; validate the portable corpora with it> |
| Specs | docs/specs |
| Root plans / plan reviews | <PLAN_DIR> / <PLAN_AUDIT_DIR> |
| Member-repo documents / plan reviews | <REPO_DOC_DIR> / <REPO_PLAN_AUDIT_DIR; not applicable for kind repo> |
| Root / member-repo execution audits | <EXEC_AUDIT_DIR> / <REPO_EXEC_AUDIT_DIR; member route not applicable for kind repo> |
| Write classification | <WRITE_POLICY path: ignore sources, classifications, expected churn> |
| Read denylist | <READ_POLICY path: secrets/data rules including tracked data and exact exceptions> |
| Protected metadata roots | <PROTECTED_ROOTS path: one id row per repository; explicit '-' for none> |
| Documentation policy | <local documentation-policy path or none> |
| Bundle install | <copy\|plugin> |
| Delivery policy | `Delivery: forge=<gitea\|azure-devops\|github\|none> server=<https://host> owner=<owner> [project=<azure-project>] [user=<login>] auth=<credential-helper\|cli:tea\|cli:az\|cli:gh\|env:<NAME>> pr=auto ci=<remote-required\|local-fallback:<decision-id>\|none> merge=<default\|squash\|rebase\|merge\|ff-only>` |
| Backlog tracker | none |
| Local inference | off |
| Sensitive data | off |
| Explicit run | <fill in python= and class= for this hub> |
| Tracks | off |
| Tier routing | off |
| Research | off |

The `Specs` row is optional.

`Local inference` is `off` (also a missing row), or exactly one `localai=` and
one `roles=` token, plus an optional `wake=on` token, separated by whitespace.
`localai=default` resolves to the absolute
`$HOME/.claude/skills/local-inference/scripts/localai`; an absolute path
stays as given. No `~`, relative path or whitespace within a value is allowed.
`roles=` is a non-empty comma list of `extract`, `rank`, `summarise`, `screen`;
an empty or unknown role, unknown key, missing/duplicate key, a `wake=` value
other than `on`, or invalid path is a profile error at preflight naming the
offending token. `wake=on` sets `CYCLE_LOCALAI_WAKE=on`, the approver's decision
to let a preflight wake the server (local-lane.md); without it that binding is
empty. No endpoint or model configuration exists in the profile. `off` or a
missing row empties all three local bindings and leaves the existing routes
unchanged.

`Explicit run | python=<absolute interpreter> class=<name> [launch=run]`
is required and independent of `Tier routing`. Resolve its syntax with the profile
before the set exists, without a router call or a write. A missing row or a first
word of `off` is an error naming `Explicit run`. Read whitespace-separated
key=value tokens in any order. Report the offending token for a missing equals
sign, unknown or repeated key, empty value or invalid value. Require `python=`
to name an absolute, existing regular executable file with no `~` in its path.
Only `launch=run` is valid, and omitting it also selects run. Report
`launch=direct` as an error. Require `class=` to match `[a-z][a-z0-9_.-]{0,63}`
and exclude `public` and `synthetic`. Name a missing required token `python=` or
`class=`. On error leave all three bindings empty. On success freeze the interpreter
in `CYCLE_RUN_PYTHON`, `CYCLE_RUN_LAUNCH=run` and the class in `CYCLE_RUN_CLASS`.
A valid row and `check/ok` are required for the single explicit-run launch path.

`Research` is `off` (also the default for a missing row), or
`dest=<claude-fetch|claude-search|codex-search> [default=<off|ask|on>] [max=<1-5>] [timeout=<60-3600>]`.
Read whitespace-separated key=value tokens in any order. Defaults are off, 5 questions and 900 seconds.
Integers use decimal digits without leading zeros. A missing destination gives `token=dest=`.
An unknown, repeated, malformed or out-of-range token is reported verbatim.
Resolve reads only the Research, Explicit run and Sensitive data table rows. A duplicate of any
of these gives the first duplicate row name as the error token. A configured destination requires a
valid Explicit run row as above (both python and class required, launch omitted or run).
Apply the [resolution table](research-lane.md) before creating the set.

`Tracks` is `off` or a semicolon-separated row, for example
`min=standard; quick=files:5,lines:120; standard=files:25,lines:800; full=<globs>; standard-paths=<globs>; publish=<globs>; collect=<branch glob>; hold=<globs>`.
Supply `min=standard` or `min=full` and both pairs of nonnegative integer
limits. Each quick limit must be at most its standard counterpart. Other
keys are optional. Path lists use comma-separated globs. In a glob, `**`
can span zero or more directories, and `*` and `?` match within a component.
Other characters are literal. A glob cannot contain whitespace, comma, pipe,
a leading slash or a `..` component. Collect takes one branch glob.
Hold lists additional paths whose changes require approver review.

`Tier routing` is `off` (also a missing row), or `shadow` followed by exactly one
`python=` and one `class=` token and optional `state=`, `policy=` and `timeout=`
tokens, separated by whitespace. `python=` is the absolute path of the regular
executable interpreter for `<python> -P -m modelrouter`, with no default or
skill-tree lookup. `class=` is the shadow request's data class
(`[a-z][a-z0-9-]{0,31}`), with no default. `state=` is an absolute store path
(default `$CYCLE_SCRATCH_ROOT/router-state`). Keep it outside and disjoint from
every mapped repository, and disjoint from `$S`, `CYCLE_HUB_ROOT` and the fixed
worktree roots `$CYCLE_SCRATCH_ROOT/{implementation-cycle,review-cycle}/wt/<key>`.
Codex fixes use only `$CYCLE_SCRATCH_ROOT/review-cycle/wt/<repo-id>`. A profile-given alternative holds at R-1 (client `why=path`);
keep the store outside the fix worktree. `policy=` is an absolute tier-policy override path
(default none, the packaged policy). It must name a regular file permitted by
the read policy below the selected root or scratch parent, with no `.`, `..`
or empty component and no symlink below the root. Preflight copies it once;
every router call uses the copy through a descriptor. `timeout=` is a whole
number of seconds from 1 to 60 (default 10). No `~`, relative path or
whitespace within a value is allowed. An unknown first word (including any
later-stage mode on this release), unknown key, missing required or duplicate
key, or invalid value is a profile error naming the offending token at preflight.
`off`, a missing row or a profile error empties all six routing bindings and
leaves every route and launch unchanged.

`Sensitive data` is `off` (also a missing row) or a policy path, resolved relative
to the selected root to an absolute `SENSITIVE_POLICY`. Off means an empty
binding. A non-empty binding enables sensitive screening; preflight requires
a valid policy covering every mapped repository and the local lane with `screen` available.

`Backlog tracker` is `none` or `forge-issues [index=<relative path>]`.
A missing row or `none` retains record-only behavior, never a stop.
An invalid value (unknown token or bad `index=` path) records
`backlog: pending — invalid Backlog tracker row` under the pending
fallback, never a stop.
`forge-issues` uses the forge/repository from Delivery for the repository
owning the record. Optional `index=` identifies a selected-root-relative
document with one line per open item; without it there is no index line.
Profile prose governs title and index wording; filing follows
[autonomy §4](autonomy.md#4-backlog-filing).

The root routes apply inside a standalone repo. It needs no hub, manifest,
board or coordination document. Write/read policies remain explicit, including
an evidenced statement when no protected surfaces exist. Inventory hashes
refer to this profile when the complete inventory is inline.

## Framing and authority

<Ordered mandatory policy/decision/status sources. Applicable AGENTS/CLAUDE
instructions still apply. Name approval gates, issue routing, bookkeeping,
release/build procedures and append-only documents. Say when trackers or other
optional systems are absent; findings stay in the plan/execution record.
State any standing authority to create issues and comment on them; an unfilled template grants none.
State any cross-hub
restrictions. Local commit conventions may be supplied. State any standing
authority for exact cycle-branch pushes and PR create/update, with its source
and allowed remotes; an unfilled template grants none. Merge, release,
deployment and implementation commissions remain separate.>

## Branches, pull requests and CI

<Bind cycle-plan/reference/branch-pr-lifecycle.md to this workspace. A new
plan creates a fresh branch unless it continues its spec’s branch; implementation reuses its recorded branch
and PR, with one mapping per independent repo. Choose forge tooling/API and
version discovery, default-base resolution and branch naming. Specify any
standing publication authority; `pr=auto` is the sole mode: commit on the
branch and publish or record `PR: pending — <reason>` under the lifecycle procedure.
Name required CI checks and their workflow/runner evidence, local fallback
policy if remote CI is unavailable, and merge/release/deployment gates. A
missing runner or status must never count as success. Do not copy another hub's host,
credentials, runner decision or publication authority.

Prefer a least-privilege bot: a non-admin collaborator with push, named by `user=<login>` so every API call and
push is checked against that account. Such a bot cannot read the rule list; `protection-read` then uses the
branch endpoint and gates the fields it cannot see conservatively.
State who merges when the bot's `user_can_merge` is false, and who files the hub-default receipt when its
`user_can_push` is false: cycle-review stops cleanly as VERIFIED for a human merge; a later run verifies the
merge and files what the bot may file (the PR comment, and the `Merged:` append only when it can push the
default); otherwise the append is a pending filing for an account that can.

Recommended Gitea setup for a least-privilege bot ("a person approves, the bot merges"): on each branch cycles
merge into, set `required_approvals` to at least 1, enable the approvals whitelist with people only
(`approvals_whitelist_username` never names the bot), and enable the merge whitelist with the bot in
`merge_whitelist_usernames`. A person's approval is then the control; the cycle's gate checks it and merges as
the bot. A branch without this setup keeps the `VERIFIED` human-merge stop. These are server settings the
approver changes; a cycle never changes them.

For cycle-review, bind review posting and record-branch authority, eligible
native approvers, allowed/default merge methods, base-freshness policy and
the meaning of an explicit action=merge commission for a named PR.>

## Host preflight and conditional rules

<Read-only commands and exact expected results needed to establish this
host's CLI sandbox prerequisites, or an explicit statement that there are no
additional host checks. Core synthetic read/write probes still run in their
owning plan/implementation lanes; cycle-review needs no Codex probe. Include
conditional host, protected-data and runtime rules, with their source paths.>

No profile may enable a bypass sandbox or silently downgrade a failed gate.

## Documentation policy (optional; used by cycle-docs or relevant close-out)

<Local documentation-policy path, or inline evidence/current-summary routes,
fast/focused/full-sweep checks with working directories and runtime, ownership,
status/archive rules, tracker schemas, audit destination and interpretation
exceptions. State when a checker, tracker or stored sweep audit is not used.
Delete this section when cycle-docs is not being configured. These bindings do
not impose cycle preflight on documentation maintenance.>

## Local decision history (optional)

<Links to this hub's relevant decisions. Historical records are evidence;
read them only where needed to interpret the active policy.>
