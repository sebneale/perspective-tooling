# Bind the reusable cycles to a hub or standalone repository

The spec, plan, implementation, review, docs and checkpoint skills and their registered
Claude agents are a reusable Claude Code + Codex CLI workflow. Workspace policy is a separate input. Never infer
paths, permissions, repositories or an approver from the hub where the skills
were developed. A profile configures the workspace; it cannot waive model,
independence, evidence, scope or acceptance gates.

Resolve [branch-pr-lifecycle.md](branch-pr-lifecycle.md) alongside this binding.
The plan and execution share recorded branch identities. Prepare owning
checkouts before baseline; canonical integration paths remain distinct from
disposable item worktrees. Never silently substitute a worktree in an already
frozen map.

## Resolve once, before launching workers

Resolve bindings first; freeze the context and map during the cycle's
preflight after its working set exists. No worker launches before both steps.

1. Resolve `root=<absolute git root>` from the invocation (`hub=` remains a
   compatibility alias), or use the main session's Git root. If both arguments
   are supplied, they must resolve to the same root. Read its README and
   applicable AGENTS/CLAUDE policies. Follow applicable ancestor instructions,
   but never select a parent hub or sibling profile by searching upwards.
   Resolve `profile=<path>` relative to that root, defaulting to
   `.claude/cycle/HUB.md`. Missing profile or ambiguous ownership is a setup
   gap: report the specific missing binding before any worker or probe runs.
   Do not search another workspace for a convenient fallback. This default
   filename is also valid in a standalone repo; no containing hub is required.
2. Read that profile and resolve the fields below to canonical absolute
   paths. Relative paths in a profile are selected-root-relative, not
   skill-relative. The profile states `Workspace kind: hub` or `repo`. For
   compatibility, existing profiles explicitly identifying a hub and its
   inventory need no extra kind field. Use its repository inventory source;
   include the selected root and every declared member in the baseline,
   including data-only repositories. A standalone repo supplies a single
   explicit inventory row; no manifest or sibling layout is required. Check
   actual Git roots and unique stable IDs; reserve `hub` for the selected root
   in both kinds. This compatibility ID does not imply a multi-repo layout.
   No nested checkout is assumed to share its parent's policy or identity.
3. Resolve scratch/output routes and the approver before creating the cycle
   working set. Scratch must be dedicated to this hub, outside all canonical
   repositories, and not a root, home directory or ancestor of a repository.
   `Scratch parent` is one absolute path; a host-keyed, conditional, listed or
   prose value has no resolution rule and stops. Inspect path ownership
   before reusing worktrees or probes. Freeze the
   profile path/hash, inventory-source hash (the profile hash for an inline
   inventory), resolved paths and relevant
   binding rules in `$S/hub_context.md`; copy the required constraints into
   worker packs. A referenced summary never grants a denied read.
4. Write `$S/repos.tsv`: one `id<TAB>absolute canonical git root` per line,
   IDs starting with a letter/digit, then letters/digits/dot/underscore/hyphen.
   No header, duplicate IDs
   or paths, tab/newline in a path. Set `CYCLE_REPO_MAP` to this file and
   ledger its hash. These explicit IDs also key `PROTECTED_ROOTS`; basename
   guessing is forbidden. Production captures accept only ledgered canonical
   roots. Synthetic probe captures use their own explicit map as described
   below; they never replace or extend the canonical baseline map.
5. Export the resolved command variables below in every shell, background-task or Monitor call
   that needs them. Do not `source` or `eval` Markdown. Shell-quote concrete
   values correctly. Reference variables (`PLAN_REF`, `IMPL_REF`, `REVIEW_REF`,
   `CHECKPOINT_REF`) come from the invoking SKILL.md's export line. Read only the host
   preflight and policy sections applicable to this cycle.
   Use a set's `env.sh` only for that set. Never source another set's file.
   The supervisor writes `export PYTHONDONTWRITEBYTECODE=1` in the file.
   The file is `$S/env.sh`. It is optional and holds the exports of this step
   for this set. Without it, export `PYTHONDONTWRITEBYTECODE=1` in every shell too.

| Binding | Meaning |
|---|---|
| `CYCLE_HUB_ROOT` | Canonical selected Git root, including a standalone repo; compatibility variable name and default read-only CLI workdir |
| `CYCLE_SCRATCH_ROOT` | Dedicated scratch parent; plan sets `plan-cycle/<B>`, spec sets `spec-cycle/<B>`, execution sets `implementation-cycle/<C>`, review sets `review-cycle/<V>`, item worktrees `implementation-cycle/wt/<repo-id>`, cycle-review fix worktrees `review-cycle/wt/<repo-id>` |
| `CYCLE_REPO_MAP` | Frozen canonical repository ID/path map in the working set |
| `CYCLE_APPROVER` | Actual person/role owning decisions and approval; render their name in `<approver>` status and decision fields |
| `CYCLE_PYTHON` | Interpreter for cycle scripts, separate from target projects' runtime/test policy; run as `"$CYCLE_PYTHON"` |
| `SPEC_DIR` | Spec directory under the selected root, from the optional `Specs` profile row (default `docs/specs`) |
| `PLAN_DIR`, `PLAN_AUDIT_DIR` | Selected-root-relative document and review-filing directories |
| `REPO_DOC_DIR`, `REPO_PLAN_AUDIT_DIR` | Repo-relative design/document and plan-review directories |
| `EXEC_AUDIT_DIR`, `REPO_EXEC_AUDIT_DIR` | Selected-root-relative and member-repo-relative implementation and PR-review record/review directories |
| `WRITE_POLICY`, `READ_POLICY`, `PROTECTED_ROOTS` | Explicit hub write classification, read denylist and protected metadata-root table |
| `CYCLE_BACKLOG` | P: Backlog tracker mode; default `none`; unset keeps items in the record; invalid row (unknown token or bad `index=` path) → `backlog: pending — invalid Backlog tracker row`, never a stop |
| `CYCLE_BACKLOG_INDEX` | P: optional Backlog tracker `index=` document, resolved relative to the selected root; default empty; unset means no index line; invalid `index=` path → `backlog: pending — invalid Backlog tracker row`, never a stop |
| `CYCLE_LOCALAI` | Resolved absolute client path; empty means lane off |
| `CYCLE_LOCALAI_ROLES` | Enabled comma-separated helper roles; empty means off |
| `CYCLE_LOCALAI_WAKE` | `on` lets a preflight id call the client's wake command; anything else means it never does |
| `SENSITIVE_POLICY` | Resolved absolute policy path; empty means no screening or sensitive gate; non-empty enables screening and requires the local lane with `screen` |
| `CYCLE_RUN_PYTHON` | P `Explicit run` `python=`; required |
| `CYCLE_RUN_LAUNCH` | P `Explicit run` `launch=`; `run` |
| `CYCLE_RUN_CLASS` | P `Explicit run` `class=`; required |
| `CYCLE_RESEARCH_MODE` | Resolved research mode (off) |
| `CYCLE_RESEARCH_DEST` | Research destination (empty) |
| `CYCLE_RESEARCH_MAX` | Maximum questions (5 when on) |
| `CYCLE_RESEARCH_TIMEOUT` | Seconds per question run (900 when on) |
| `CYCLE_TRACK_MIN` | Tracks `min=` |
| `CYCLE_TRACK_QUICK` | Tracks `quick=` |
| `CYCLE_TRACK_STANDARD` | Tracks `standard=` |
| `CYCLE_TRACK_FULL_PATHS` | Tracks `full=` |
| `CYCLE_TRACK_STANDARD_PATHS` | Tracks `standard-paths=` |
| `CYCLE_TRACK_PUBLISH` | Tracks `publish=` |
| `CYCLE_TRACK_COLLECT` | Tracks `collect=` |
| `CYCLE_TRACK_HOLD` | Tracks `hold=` |
| `CYCLE_ROUTER` | P `Tier routing` first word; default empty; unset: routing off, current routes and launches |
| `CYCLE_ROUTER_PYTHON` | P `python=`; default empty; unset: routing off |
| `CYCLE_ROUTER_CLASS` | P `class=`; default empty; unset: routing off, profile error in `shadow` |
| `CYCLE_ROUTER_STATE` | P `state=`, else R `$CYCLE_SCRATCH_ROOT/router-state`; default resolved path; unset: routing off |
| `CYCLE_ROUTER_POLICY` | P `policy=`, the source path; default empty; unset: packaged policy |
| `CYCLE_ROUTER_TIMEOUT` | P `timeout=`; default `10`; unset: default |
| Policy sources | Framing read order, authority/issue/release rules, host preflight, expected churn and conditional host/data rules |
| Delivery policy | Forge/remote identity, base-branch resolution, branch naming, branch-push/PR authority, CI checks/local fallback and separate merge/release/deploy gates |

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

At preflight resolve the row once. Accept keys in any order. For an unknown,
repeated, missing required or invalid token, report the offending token as
a profile error. Freeze `CYCLE_TRACK_MIN=full` and the other seven values
empty. A valid row freezes all eight, including empty optional values.
Off or missing freezes none. Presence of `CYCLE_TRACK_MIN` in the frozen
`## Bindings` block is the sole activation test.

For a valid row, cycle-plan, cycle-implement and cycle-review follow these
steps at preflight. Cycle-docs freezes the values and runs no classifier.
An invalid row, reported and frozen as above, correctly gives `why=invalid-row`.
Cycle-review makes the call below after the name checks in tracks.md, with
one changed path as the planned path, and leaves it out after a match.
Never import `track.py`. Resolve the Tracks row by reading it under the grammar above and freeze the eight `CYCLE_TRACK_*` values. Then run `track.sh classify` with one planned path and the checklist. `why=no-row` or `why=invalid-row` means that the frozen values are missing or wrong.

`track.sh candidate <S> --planned <file> --triggers <file> [--repo <id>]` reports follow-up eligibility (tracks.md).

`track.sh classify <S>` takes `--planned <file>` or `--base <sha> --head <sha>`,
`--triggers <file>`, optional `--repo <id>` (default hub) and optional
`--commissioned quick|standard|full`. It reports the highest floor with the
file and line counts, matching reasons at that floor and publication route.
The quick limits, commissioned request and hold globs do not change the
result. Missing or invalid track bindings select full. A publish match
returns collect with a collect branch, or hold (exit 3) without one.
Other paths return default. Input errors exit 2.

`TRACK floor=… files=… lines=… why=… route=…`

- Full reasons in order: `no-row` missing minimum, `invalid-row` invalid bindings,
  `min` full minimum, `full-path` matching path, `trigger` specialist required,
  `external` external impact, `release` release change, `files` above standard file
  limit, `lines` above standard line limit, `repos` multiple repositories.
- Standard reasons in order: `min` standard minimum, `standard-path` matching path,
  `undo` expensive reversal, `items` multiple items, `binary` binary file,
  `rename` code rename.
- Built-in full paths: `**/hooks/**`, `.claude/cycle/**`, `.claude/settings*.json`,
  `**/.claude-plugin/**` and the bound profile and policy files. The backlog index
  and paths under `.claude/cycle/next/` are exempt from these built-ins.

Give one planned path per tab-separated line: status (`A`, `M` or `D`),
estimated added plus deleted lines (or `bin`), then the repo-relative path.
For `R`, give both old and new paths after the estimate. Measured counts use
the three-dot Git diff with renames disabled. A rename counts both paths,
and a binary contributes zero lines. A separate 50% similarity diff detects
code renames. Edits to version fields in package metadata, skill front matter
or Python version assignments also count as release changes. The rule reads changed lines as text and raises the floor on doubt, leaving a version set in a map over more than one line to the checklist’s `release` answer.

The checklist has one `key: value` per line. Give `yes — reason` or
`no — reason` for each of architecture, migration, security, concurrency,
statistics, acceptance, external and release. Give `cheap — reason` or
`expensive — reason` for undo, and nonnegative integer counts for items and
repos. Repeated, unknown or missing keys make the checklist invalid.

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

When resolving `policy=`, check the path lexically, component by component,
before any access. First refuse a `.`, `..` or empty component. Then require
the components of `CYCLE_HUB_ROOT` or `CYCLE_SCRATCH_ROOT` as a prefix, with
at least one component below the root. Finally compare the complete file path
through its filename against the frozen `READ_POLICY` Markdown table. The
reference parser, `ReadSurface` in `local_lane.py`, reads backtick-quoted
tokens in each row's first cell. Skip rows with no backticks or with the
word `except` outside backticks in that cell. An unreadable policy or one
malformed row denies the whole policy: unbalanced backticks in the first
cell, or a token containing whitespace or empty after stripping `/`.
Expand a pattern's leading `~` to the home directory. Match a relative token
as `**/<token>` under each read root (`$S`, every mapped repository root and
`CYCLE_SCRATCH_ROOT`), and an absolute token as an absolute glob. Within a
component, `*` matches any number of characters and `?` matches one. A
`**` component matches across zero or more components. A trailing `/` denies
the directory and everything below it.

A matching denial, missing `READ_POLICY` binding or unavailable policy cannot
show permission. At set creation, before status, append the session and policy
lines once to the set ledger with `checkpoint.sh ledger`. Never repeat them on
resumed preflight. A second `route policy read-policy:` line is a ledger fault.
It holds each cross-set pair whose `route-authors` line follows it.
Write the session line
`route session worktree: <absolute path|none>`, followed by
`route policy source: permitted|denied|none <path>` (omit the path for
`none`, meaning no `policy=`), then `route policy read-policy: <full READ_POLICY sha256>`
on the next line, appending ` row=<matching token>` for a matching denial.
Keep each line within 160 bytes. A refusal or a `policy=` path too long for
the source line is invalid: never inspect, open or copy it. Empty the routing
bindings and keep every role on its pin.

Preflight opens a permitted source exactly once by a no-follow walk from its
containing root. The walk repeats the component checks and opens each child
relative to its parent's descriptor. The final file must be regular and at
most 1 MiB. Preflight writes those bytes to `$S/route_policy/tiers.toml`,
makes the copy and its directory read-only, and saves the bytes' SHA-256 in
`$S/route_status.json`. Never reopen the source in the set. For every router
call with an override, the wrapper walks the copy afresh from
`CYCLE_SCRATCH_ROOT` and requires the bytes read through the descriptor to
hash to the saved SHA-256. It passes only the inherited descriptor path
`/proc/self/fd/<n>` in `MODELROUTER_TIER_POLICY`, never the copy's pathname
or the frozen source path. A refused walk or unequal hash makes no router call.

Binding-variable contract (Set by: P = profile row, R = resolved by the supervisor, A = argument/skill):

| Variable | Set by | Default | Unset → |
|---|---|---|---|
| `CYCLE_HUB_ROOT` | R (root=/session git root) | none | stop: `missing binding: root` |
| `CYCLE_PROFILE` | R (`profile=`, else `.claude/cycle/HUB.md`) | default path | stop, name the missing file |
| `CYCLE_SCRATCH_ROOT` | P "Scratch parent", one absolute path | none | stop (scratch rules above); a non-path value stops too |
| `CYCLE_REPO_MAP` | R (`$S/repos.tsv`) | none | stop before baseline |
| `CYCLE_APPROVER` | P "Approver" | none | stop — no approver, no `awaiting <approver>` |
| `CYCLE_GATE_NAME` | P "Approval gate label" | `APPROVER-GATE` | default; the profile may set its own label |
| `CYCLE_PYTHON` | P | none | stop before validator use |
| `SPEC_DIR` | P (optional) | docs/specs | Require a relative path inside the selected root. An absolute path, a `..` component or a symlink that leads outside the root stops the cycle before set creation. |
| `PLAN_DIR`, `PLAN_AUDIT_DIR`, `EXEC_AUDIT_DIR` | P | none | stop for the owning cycle |
| `REPO_DOC_DIR`, `REPO_PLAN_AUDIT_DIR`, `REPO_EXEC_AUDIT_DIR` | P | `not applicable` for kind repo | member routing unavailable → root routes only |
| `WRITE_POLICY`, `READ_POLICY`, `PROTECTED_ROOTS` | P | none | stop for cycle-implement/cycle-review; cycle-spec and cycle-plan proceed (no worker writes) |
| `CYCLE_FORGE` | P `Delivery: forge=` | `none` | PR pending (forge adapter contract), never a stop |
| `CYCLE_FORGE_SERVER`, `CYCLE_FORGE_OWNER`[, `CYCLE_FORGE_PROJECT`] | P `Delivery:` tokens | none | required iff `forge≠none` |
| `CYCLE_FORGE_AUTH` | P `auth=` (mechanism only) | `credential-helper` | adapter reports `auth: unavailable` → PR pending |
| `CYCLE_FORGE_USER` | P `Delivery: user=` (login only, never a secret) | none | optional: unset keeps the credential mechanism's own account and no login check; set with `forge=gitea` → identity contract (forge.md); set with another forge → that adapter's SPEC row; `forge=none` records the binding only |
| `CYCLE_BACKLOG` | P "Backlog tracker" | `none` | Unset: items stay in the record; invalid row (unknown token or bad `index=` path): `backlog: pending — invalid Backlog tracker row`; never a stop |
| `CYCLE_BACKLOG_INDEX` | P "Backlog tracker" `index=` | empty | Unset: no index line; invalid `index=` path: `backlog: pending — invalid Backlog tracker row`; never a stop |
| `CYCLE_DOC_POLICY` | P "Documentation policy" | `none` | cycle-docs fast mode only |
| `CYCLE_BUNDLE_INSTALL` | P `copy\|plugin` | `copy` | check_bundle warns `UNVERSIONED` (the value also settles a both-listed agent name: claude-roles.md) |
| `CYCLE_BUNDLE_MANIFEST` | R | `$CHECKPOINT_REF/bundle_manifest.sha256` | drift check skipped, reported |
| `SPEC_REF`, `PLAN_REF`, `IMPL_REF`, `REVIEW_REF`, `DOCS_REF`, `CHECKPOINT_REF` | R from the invoking skill's directory | sibling of the invoking skill | stop: scripts unreachable |
| `CYCLE_LOCALAI` | P "Local inference" | empty | lane off, fallback routes unchanged |
| `CYCLE_LOCALAI_ROLES` | P "Local inference" | empty | lane off, fallback routes unchanged |
| `CYCLE_LOCALAI_WAKE` | P "Local inference" `wake=on` | empty | no wake call from the lane |
| `SENSITIVE_POLICY` | P "Sensitive data" | empty | no screening, no sensitive gate |
| `CYCLE_RUN_PYTHON` | P `Explicit run` `python=` | required | profile error on invalid row |
| `CYCLE_RUN_LAUNCH` | P `Explicit run` `launch=` | `run` | profile error on invalid row |
| `CYCLE_RUN_CLASS` | P `Explicit run` `class=` | required | profile error on invalid row |
| `CYCLE_RESEARCH_MODE` | R resolve (resolved research mode) | off | Resume: no research key at all selects legacy off; only some keys are refused. With all four present, mode outside on/off gives `refused/wrapper why=bindings`. |
| `CYCLE_RESEARCH_DEST` | R resolve (research destination) | empty | Resume: no research key at all selects legacy off; only some keys are refused. With all four present, invalid destination when on gives `refused/wrapper why=bindings`. |
| `CYCLE_RESEARCH_MAX` | R resolve (maximum questions) | 5 when on | Resume: no research key at all selects legacy off; only some keys are refused. With all four present, invalid maximum when on gives `refused/wrapper why=bindings`. |
| `CYCLE_RESEARCH_TIMEOUT` | R resolve (seconds per question run) | 900 when on | Resume: no research key at all selects legacy off; only some keys are refused. With all four present, invalid timeout when on gives `refused/wrapper why=bindings`. |
| `CYCLE_TRACK_MIN` | P Tracks `min=` | required | omitted for off or missing row |
| `CYCLE_TRACK_QUICK` | P Tracks `quick=` | required | omitted for off or missing row |
| `CYCLE_TRACK_STANDARD` | P Tracks `standard=` | required | omitted for off or missing row |
| `CYCLE_TRACK_FULL_PATHS` | P Tracks `full=` | empty | omitted for off or missing row |
| `CYCLE_TRACK_STANDARD_PATHS` | P Tracks `standard-paths=` | empty | omitted for off or missing row |
| `CYCLE_TRACK_PUBLISH` | P Tracks `publish=` | empty | omitted for off or missing row |
| `CYCLE_TRACK_COLLECT` | P Tracks `collect=` | empty | omitted for off or missing row |
| `CYCLE_TRACK_HOLD` | P Tracks `hold=` | empty | omitted for off or missing row |
| `CYCLE_ROUTER` | P `Tier routing` first word | empty | routing off, current routes and launches |
| `CYCLE_ROUTER_PYTHON` | P `python=` | empty | routing off |
| `CYCLE_ROUTER_CLASS` | P `class=` | empty | routing off, profile error in `shadow` |
| `CYCLE_ROUTER_STATE` | P `state=`, else R `$CYCLE_SCRATCH_ROOT/router-state` | resolved path | routing off |
| `CYCLE_ROUTER_POLICY` | P `policy=`, the source path | empty | packaged policy |
| `CYCLE_ROUTER_TIMEOUT` | P `timeout=` | `10` | default |

Freeze delivery bindings and `$S/branches.md` under the shared lifecycle,
including the authority source and sole mode `pr=auto`. A missing delivery policy
does not prevent safe local planning on a fresh branch, but no remote mutation
is inferred: commit on the branch, prepare the PR and record `PR: pending — <reason>`
under the lifecycle procedure. Other workspaces
must opt into publication under their own authority. The frozen canonical
repository map and capture format are unchanged; branch identity is checked
separately before commits and on resume.

For cycle-review, freeze the existing PR identity and the exact record-branch
map; never create a replacement plan branch or retarget the PR. Bind permitted
review posting, native approval rules, merge methods, CI/deployment gates and
the authority of an explicit `action=merge` commission. Missing remote-write
authority permits local assessment only; report pending publication/merge.

For `Workspace kind: repo`, use `PLAN_DIR`, `PLAN_AUDIT_DIR` and
`EXEC_AUDIT_DIR` inside that repo; member-repo routes may be `not applicable`.
For a hub, local policy decides whether a document belongs at the selected
root or in a member repo. Do not impose programme directories or create a
task board, coordination file or tracker when local policy has none. Findings
then remain in the required plan or execution record.

Policy files must exist. For implementation, every mapped repository needs
an explicit protected-root row, including `-` when there are no such roots.
The table grammar is `id relative-root-or-glob ...`, whitespace separated;
no whitespace in patterns, absolute paths or `..` components. More complex
protected surfaces must be covered by a safe parent root. This table is a
path/size/mtime tripwire, not a content-integrity proof; worktree isolation
and measured scope remain the preventive controls. Never read denied data
to strengthen the tripwire without authority.

For the implementation write probe, reset/validate the two owned probe roots
first, then freeze `$S/probes.tsv` with IDs `writeprobe` and `writeprobe2`
and their absolute Git roots. Pass `CYCLE_REPO_MAP="$S/probes.tsv"` only to
the probe's before/after capture commands. Restore/use the canonical map for
every production boundary; do not recapture a baseline to incorporate probes.

Resume verifies the same profile, map and input hashes. With `CYCLE_FORGE_USER` set, resume re-runs the
adapter's identity check against the frozen `login` before any remote operation. A changed policy or
repository inventory requires an explicit recorded resolution, never a fresh
baseline that absorbs changes. Workers receive applicable rules and source
paths; they do not discover arbitrary profiles or read the entire inventory.
Freeze the used helper-script hashes too. An older cycle without this profile
and map must resume with its original frozen helper version or report a
migration gap; never reinterpret its captures using a changed format.

## Use in another workspace

Copy `cycle-plan/`, `cycle-implement/` and `cycle-checkpoint/` together into the target's
skill installation, retaining their sibling relationship, and the registered
`plan-worker`, `plan-drafter`, `implementation-reviewer-sonnet`,
`implementation-reviewer-opus`, `implementation-reviewer`, `implementation-worker`,
`evidence-collector` and `source-reader` definitions into its
`.claude/agents/`. Copy [hub-profile-template.md](hub-profile-template.md) to
that workspace's `.claude/cycle/HUB.md` (or an explicit `profile=` path) and
fill its bindings from its own policy. Set kind `repo` and one `hub` ID/root
row for a standalone checkout; use kind `hub` and its actual member inventory
for a hub. Do not copy another workspace's appendices, trust entries or scratch paths.
The implementation worker also needs the documented harness base setting
when its Claude lane is used; Codex authoring does not need that lane.
Copy `cycle-spec/` alongside them for specification drafting and review.
Copy `cycle-review/` alongside them to add PR review/conditional merge; it
reuses the existing review agents, shared references and checkpoint helper.

`cycle-docs/` can be copied alongside the cycles or alone. It has its own
workspace-context reference and needs no cycle agents or probes. Copy the
optional `doc-verifier` definition into `.claude/agents/` to use its claim
checks. The local
profile may link a **Documentation policy** with its checks, archive rules,
tracker schemas, exceptions and audit destination; those bindings are not
cycle launch prerequisites unless the commissioned work needs them.

The CLI tools require Bash, Git and the utilities used by their scripts;
their regression suite is exercised with Python 3.14. Pin a compatible cycle
interpreter explicitly and follow each product's own test/runtime policy.
Native Claude role checks require the documented agent/effort capabilities.
On a new host run the configured host preflight and both required synthetic
CLI probes before implementation. Fixtures prove script behavior, not live
model availability or sandbox compatibility. No other hub is installed,
trusted or modified merely by making this bundle reusable.
Cycle-review launches no Codex implementer or CLI probes; apply only the
profile's host checks relevant to its actual reads, tests and Claude reviewers.

## Bindings

End the frozen `$S/hub_context.md` with a `## Bindings` block containing
exactly one `KEY=value` line for each key below, populated with its resolved
value. For the sample below, never omit a key. Write unset or not-applicable values as `KEY=`. The sample assumes Tracks is off or absent.
Copy the four CYCLE_RESEARCH lines from resolve verbatim. Run `<skill dir>/reference/research_lane.sh resolve --profile <abs> [--mode <v>]` before S exists. On resume preserve the recorded values and use `<skill dir>/reference/research_lane.sh resolve --resume <S> [--mode <v>]` against this single block, passing `--resume <S>` as two separate words. If all four keys are absent, resolve selects off with `source=legacy`. If only some are absent, it gives `refused/wrapper why=bindings`.
With all four present, a mode outside on/off, or mode on with an invalid destination, maximum or timeout,
gives `refused/wrapper why=bindings`.
Preserve everything else in the frozen file. Scripts read a binding with
`grep '^KEY='`, never `source` or `eval`.
A `hub_context.md` frozen by an earlier bundle version without a key added later is
read as that key unset; it is not rewritten on resume.

```text
CYCLE_HUB_ROOT=
CYCLE_PROFILE=
CYCLE_SCRATCH_ROOT=
CYCLE_REPO_MAP=
CYCLE_APPROVER=
CYCLE_GATE_NAME=
CYCLE_PYTHON=
SPEC_DIR=
PLAN_DIR=
PLAN_AUDIT_DIR=
EXEC_AUDIT_DIR=
REPO_DOC_DIR=
REPO_PLAN_AUDIT_DIR=
REPO_EXEC_AUDIT_DIR=
WRITE_POLICY=
READ_POLICY=
PROTECTED_ROOTS=
CYCLE_FORGE=
CYCLE_FORGE_SERVER=
CYCLE_FORGE_OWNER=
CYCLE_FORGE_PROJECT=
CYCLE_FORGE_USER=
CYCLE_FORGE_AUTH=
CYCLE_DOC_POLICY=
CYCLE_BUNDLE_INSTALL=
CYCLE_BUNDLE_MANIFEST=
SPEC_REF=
PLAN_REF=
IMPL_REF=
REVIEW_REF=
DOCS_REF=
CHECKPOINT_REF=
CYCLE_PROFILE_SHA256=
CYCLE_BRANCH=
CYCLE_BASE_SHA=
CYCLE_LOCALAI=
CYCLE_LOCALAI_ROLES=
CYCLE_LOCALAI_WAKE=
SENSITIVE_POLICY=
CYCLE_RUN_PYTHON=
CYCLE_RUN_LAUNCH=
CYCLE_RUN_CLASS=
CYCLE_RESEARCH_MODE=off
CYCLE_RESEARCH_DEST=
CYCLE_RESEARCH_MAX=
CYCLE_RESEARCH_TIMEOUT=
CYCLE_ROUTER=
CYCLE_ROUTER_PYTHON=
CYCLE_ROUTER_CLASS=
CYCLE_ROUTER_STATE=
CYCLE_ROUTER_POLICY=
CYCLE_ROUTER_TIMEOUT=
```

A set with a `Tracks` row other than `off` adds the eight `CYCLE_TRACK_*` lines from the mapping table to this block.

Text cases (identity contract):
- Negative `identity_recheck_on_resume`: freeze says `ci-bot`, helper entry changed to `other-bot`, detected at resume; refused before any remote operation; local work continues.
