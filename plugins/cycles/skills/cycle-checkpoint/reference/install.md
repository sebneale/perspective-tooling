# Install alongside the cycles

Copy `cycle-checkpoint/` with the spec/plan/implementation skills and optional
`cycle-review/`, preserving their sibling
relationship. Workspace bindings still come from the selected profile via
cycle-plan/reference/hub-context.md. `CHECKPOINT_REF` comes from the invoking
SKILL.md's export line; do not derive scratch paths from the installation root.
No new profile fields are required.

Install `reference/next-session-template.md` with the helper and mirror the
`.claude/cycle/next/README.md` into each selected root. The owner
publishes one `<B, C or V>.md` there; no registry or hook changes are needed.
Fresh sessions read a hand-off only when the approver names its cycle or path.

The plugin manifest version (`.claude-plugin/plugin.json` `version`) is the
bundle version: it equals the `metadata.version` carried by every bundle
SKILL.md; the six SKILL.md files and `plugin.json` are bumped together in one commit. `plugin.json`
and `hooks/hooks.json` are outside `bundle_manifest.sha256` (D-CSR-14). Their hashes are in
`plugin_files.sha256`, which the manifest covers. After a bump or a hook change, run
`check_bundle.sh --write <plugin-root>` to rewrite the list, then the manifest. The checker
rewrites the list only where it compares wiring and only if neither `--manifest` nor `--legacy` is given.
The list names those of the two files that the plugin has. A file changed, removed or added since
the list was written is drift, and so is a missing list. The checker skips the comparison only
for a copy installation (`<hub>/.claude`), which carries the list but has no plugin wiring.
It treats a root as a copy if it has no `.claude-plugin` directory and either the root itself
or the link used to reach it is named `.claude`. Otherwise a copy is reported as missing both
files. Nothing else in the plugin root is covered. Run
`run_bundle_corpus.sh` after any change to the checker or the installer.

## Record publication

At every terminal or approval stop, publish the actual stop/terminal block with `checkpoint.sh resume-set "$S" <block-file>` → `checkpoint.sh write "$S"` → write NEXT citing that
checkpoint → `checkpoint.sh next "$S" "<selected root>/.claude/cycle/next/<B, C or V>.md"`.
Publication writes, validates and copies into the working tree; it does not
commit. Before `$S` exists the failure report is the hand-off. Transient
`/effort` or `/model` holds need no hand-off. If no snapshot is possible,
record why without claiming a passed preflight.

The two arguments after `next` are the set and destination. Validation never
runs paste commands or checks Git/host preconditions on the owner's behalf.
It accepts a reasoned missing checkpoint only before the first snapshot and
a two-line closed stub. Other hand-offs cite the latest valid snapshot of
current RESUME at publication. Typed absolute paths are checked. On first
publication use scratch NEXT for `next=`, then replace that argument with
the now-existing hub copy and validate/publish again.

At the existing record/terminal commit, include the exact hub path and any
fulfilled input hand-off's closed stub in the measured path checks and commit.
If the plan/record belongs to a member repo, keep that commit there and include
the hand-off in a paired selected-root record commit; never pass a hub path to
a member's Git command. Approval stops create no extra commit point.
After commit checks, ledger the hash outside RESUME so RESUME does not move.
Always verify the current cycle's published hand-off with
`cmp "$S/NEXT.md" <hub>/.claude/cycle/next/<V>.md` after publication. In a claimed set, `next` records `NEXT <sha256> own` itself. Without `.owner/`, ledger `NEXT <sha256> <path>`. The receipt commit carries that path, detached at the freshly fetched
hub default tip (resolved per branch-pr-lifecycle step 1; parent and count checks
per cycle-review closeout.md); this current-cycle check never requires it in the reviewed PR.
If the reviewed PR carries `.claude/cycle/next/<C>.md`, verify
`git show <head>:<path> | sha256sum` against the producing set's
`NEXT <sha256> own` or `NEXT <sha256> <path>` ledger receipt and compare bytes with `<producing S>/NEXT.md`
when readable. Otherwise record `carried NEXT <C>: producing set unavailable; blob sha verified against the PR head only`.
Name the producing set, receipt line (or its unavailability), and reviewed revision.
For cycle-branch/PR delivery, finish the owning cycle's publication and any
stable PR receipt commit under
[branch-pr-lifecycle.md](../../cycle-plan/reference/branch-pr-lifecycle.md)
before the final `clear` for completed work or `release` for a session stopping with a hand-off. A receipt changing NEXT repeats the same resume-set/write/next
ordering and exact-path checks; no new commit merely to record its own hash.
At completion, `clear` releases the claim itself. A terminal wait for the approver uses only `release` after the hand-off. The last pre-commit snapshot
is the final terminal snapshot. Post-commit checkpoints at continuing phase
boundaries are uncited; refresh whenever the described state changes; a
post-commit checkpoint alone does not. Do not take a snapshot merely to ledger
a bookkeeping hash. In the selected root, find the containing commit with
`git log -1 --format=%H -- .claude/cycle/next/<B or C>.md`.
When a consumed hand-off's follow-on completes, run
`checkpoint.sh next --close <dest> "$S"`; it validates the existing identity against
the destination basename and atomically writes the two-line hub stub without
writing into the consumed set's scratch. Include it at the same record boundary.

## Compaction hooks

Supervisor installation step: merge this `hooks` value into the session
project's `.claude/settings.json`, retaining its existing `worktree` value and
any unrelated hooks. This is a **proposal**, not a change performed by the
checkpoint skill. The commands below assume the bundled project installation;
for skills installed elsewhere, substitute their actual quoted absolute paths.

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "bash \"$CLAUDE_PROJECT_DIR/.claude/skills/cycle-checkpoint/reference/hooks/budget_warn.sh\""
          }
        ]
      }
    ],
    "PreCompact": [
      {
        "matcher": "auto",
        "hooks": [
          {
            "type": "command",
            "command": "bash \"$CLAUDE_PROJECT_DIR/.claude/skills/cycle-checkpoint/reference/hooks/precompact_steer.sh\""
          }
        ]
      },
      {
        "matcher": "manual",
        "hooks": [{"type": "command", "command": "bash \"$CLAUDE_PROJECT_DIR/.claude/skills/cycle-checkpoint/reference/hooks/precompact_guard.sh\""}]
      }
    ],
    "SessionStart": [
      {
        "matcher": "compact",
        "hooks": [{"type": "command", "command": "bash \"$CLAUDE_PROJECT_DIR/.claude/skills/cycle-checkpoint/reference/hooks/sessionstart_reinject.sh\""}]
      }
    ]
  }
}
```

The scripts also check the input event/trigger. Never add an auto-blocking
guard. `SessionStart` stdout is context; stdout of the manual PreCompact hook is empty. Automatic compaction snapshots a valid RESUME and supplies summary instructions.
The hook records `auto-compaction <UTC> checkpoint <n> CURRENT|STALE` in the ledger.
A displaced session only receives the instruction to stop.
With a busy lock, the hook gives summary instructions and reports that it skipped the ledger append.
If a checkpoint write fails before registration, the hook names the registered checkpoint and reports `No checkpoint was registered.`
PostToolUse warns once per crossing of CYCLE_BUDGET_SOFT (default 250000).
On a valid session registration with moved RESUME, manual guard exits 2 with
one stderr line: `checkpoint stale — run /cycle-checkpoint first`.
No registration, malformed/dangling pointer, missing state, absent/unsafe ID
or unsupported JSON input: return 0 silently. Snapshot/RESUME corruption at a
valid active registration is treated as stale when the current block cannot
be read, with `RESUME unreadable (caps) — run checkpoint.sh resume-set with a valid block, then /cycle-checkpoint`;
corrupt snapshot registration itself is ignored. SessionStart injects the current
RESUME marked CURRENT or STALE; it falls back to the snapshot only when the
current block is unreadable. For another owner it prints only `set owned by another session — stop; do not resume this cycle`. On lock timeout the owner receives the read-only RESUME output and `ledger append skipped: lock busy`. With the lock acquired, a valid registration with
state.md present appends exactly one `resumed after compaction <UTC>: checkpoint
<n> <CURRENT|STALE|fallback>` line through `ledger`. UTC comes from `date -u`.
An append failure adds exactly one stdout line `ledger append failed: <reason>`;
the exit code remains 0. An inactive guard keeps its silent output and writes
nothing. Repeated SessionStart calls each append a new line: this is an
append-only event record, not idempotent suppression across invocations.
See the supervisor's `(hook absent)` fallback under Resume evidence below.
This is a targeted
staleness guard, not a compaction security boundary or proof of cycle validity.

Registry: `${CYCLE_CHECKPOINT_REGISTRY:-$HOME/.claude/cycle-checkpoints}`, mode
700, pointers mode 600. `write` publishes the absolute snapshot path under
`<CLAUDE_CODE_SESSION_ID>.path` atomically. Each write also refreshes every
existing pointer whose target directory is that exact set. Snapshot Session
is writer provenance, not a restriction on these owned pointer aliases. Set `CYCLE_CHECKPOINT_REGISTRY` only
to an owned, dedicated absolute directory (tests use their fixture root).
Hooks use the JSON `session_id`, not an environment ID that might refer to
the initial startup session. They never scan for another session's checkpoint.
A changed/missing ID uses `/cycle-checkpoint resume set=<absolute S>` and a
fresh registration after the supervisor's identity checks. `clear` removes
registrations pointing into that exact set and their budget-warning cache files, retaining snapshots. Missing
targets remain inert until explicit clear or replacement; hooks do not delete
files. Concurrent sessions for different sets remain separate; do not let two
supervisors write one set.

No PostCompact logger is supplied: summary logging duplicates conversation
context, expands the write surface and is unnecessary for re-entry. The
immutable snapshots and existing persisted sessions supply initial forensics.
The compaction hooks’ Bash parser accepts the documented JSON envelope, handles nested
ignored fields and escaped strings, and retains only four top-level fields.
It caps input at 32 KiB and nesting at 16; unsupported/oversize input is inert.
The PostToolUse hook uses `CYCLE_PYTHON` (default `python3`) to accept large tool
events. It selects the supervisor’s transcript by session ID through the session
budget reader. A private registry file records the last parsed size and warning
flag. Growth of 100,000 bytes or truncation triggers another usage check.
Measure <1 s on this host with representative events; fixture timing does not
establish latency for every possible live filesystem or event size.

Hub `CLAUDE.md` addition (installed in both hubs 2026-09-14 — the auto-compaction
path's steering; install the new-session line below too):

```markdown
# Compact instructions
Keep cycle identity, pinned roles/effort and the checkpoint path/hash.
Keep all in-flight task IDs; outputs and exit files remain on disk.
Drop tool output, raw logs, captures and review/patch bodies.
If a cycle is in progress, on resume invoke cycle-checkpoint, then the named cycle skill.
To continue a spec, plan, implementation or review cycle in a new session, read `.claude/cycle/next/<the cycle the approver names>.md` and run its Paste lines; never pick the newest file.
For cycle-review, preserve the exact PR/head/base, commissioned action and whether a merge request needs server read-back; never infer merge authority from a checkpoint.
```

Required now that the default is checkpoint-only with auto-compaction
(`/autocompact <tokens>`, set once by the approver). It duplicates the explicit-offer
focus deliberately; it does not select a set, replace the hooks or guarantee that a
skill survived whole. The supervisor decides whether this project-wide rule
is appropriate. This bundle edits neither CLAUDE.md nor settings.json.

## Collector command guard

Supervisor installation step: merge this `PreToolUse` entry into the
project's `.claude/settings.json`, retaining existing values and hooks.
This is a **proposal**, not a change performed by the checkpoint skill.
The commands below assume the bundled project installation; for skills
installed elsewhere, substitute their actual quoted absolute paths.

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [{"type": "command", "command": "bash \"$CLAUDE_PROJECT_DIR/.claude/skills/cycle-review/reference/hooks/collector_guard.sh\" || exit 2"}]
      }
    ]
  }
}
```

For plugin delivery, `hooks/hooks.json` carries the same entry with command
`bash "${CLAUDE_PLUGIN_ROOT}/skills/cycle-review/reference/hooks/collector_guard.sh" || exit 2`.
Use the project entry for a project installation; plugin delivery relies on
the plugin's `hooks/hooks.json` entry and adds no project entry.

Plugin delivery namespaces the agents as `cycles:<role>`; launch names follow
claude-roles.md (1.7.2). Skills resolve with or without the `cycles:` prefix,
as slash commands and through the Skill tool (probed on 2.1.296), so hand-off
Paste lines and "invoke cycle-checkpoint" need no change. A repo switching to
the plugin removes its copied skills, agents and project cycle hooks;
otherwise both agent forms are listed (the profile then picks one,
claude-roles.md) and every cycle hook runs twice.

With a wrong or missing script path, `|| exit 2` converts the failure to
exit 2 at shell level for every Bash call in every session and agent, the
main session included. Whether the harness then blocks those calls, at
any event size, is subject to the missing-script limitation below. Where
it does block, every Bash call is refused, causing a lockout. To recover
from that lockout, correct or remove the entry with the Write or Edit
tool, or outside Claude Code, then rerun the corpus.

The hook runs for every Bash call, but applies the command list only when
the event's top-level `agent_type` is `evidence-collector` or ends in
`:evidence-collector`; the suffix covers a plugin-namespaced agent name.
Valid events with neither `agent_id` nor `agent_type` (the main session)
and events from other agents are allowed silently, subject to the input
checks below, which apply to every event before identity is read. An event with
`agent_id` but no `agent_type`, or with an empty or non-string
`agent_type`, is refused.

With `bash <script> || exit 2`, a live probe observed the harness block a
small Bash event when the hook exited 1. Conversion of a missing
interpreter's failure to exit 2 follows shell semantics only; harness
blocking in that case has not been established. If the script is missing
or unreadable, nothing reads the event from stdin, and the hook can exit
before the harness has written the event. The harness's write can then
fail for an event of any size and is certain to fail for an event larger
than the pipe buffer. The harness's handling of that failure is
unestablished, so such an event may not be blocked. After installing,
moving or upgrading the bundle, confirm that the script exists and is
readable at the attached path before relying on the guard.
For plugin delivery, the attached path is the one under the plugin root
the harness actually uses; an unset or wrong `${CLAUDE_PLUGIN_ROOT}` has
the same effect as a missing script.
Every guard refusal exits 2 with
one stderr line beginning `collector-guard: refused (` and naming the
rule. The collector records a refused command under its Gaps, never a
workaround.

The earlier optional permissions entry `Bash(git *--output*)` is
superseded: it matched only some spellings and also blocked unrelated
supervisor commands. Remove it when attaching the guard. An installation
without the guard has no enforcement; the collector's own command list
still binds it. Do not remove the guard while relying on the deny's absence.

Set `REVIEW_REF` to the cycle-review `reference` directory. Before running the corpus,
set `CYCLE_PYTHON` to a Python 3.9 or later (standard library only). Run
`"$REVIEW_REF/run_collector_guard_corpus.sh"` before attaching and after any change to the script.
It also runs the evidence-check corpus and prints `EVIDENCE-CHECK GREEN <m> cases` before
`ALL GREEN <n> checks; max_hook_us=<n>`. Without the required Python, the nested run fails
and the guard reports `CORPUS RED`.

Scope and exit-2 blocking were established by a live probe with the project
settings form only, on Claude Code 2.1.295. After a harness upgrade,
re-establish that the identity key and exit-2 blocking still hold before
relying on the guard. A live probe on Claude Code 2.1.296 used the `sdk-cli`
entrypoint (headless `claude -p`) with plugin delivery through `--plugin-dir`.
The collector's Bash events carried top-level `agent_type` string
`cycles:evidence-collector`. The guard's `:evidence-collector` suffix arm
matched it and refused an unlisted command. The probe did not record harness
blocking at 2.1.296. The owner ruled on 2026-10-10 that the suffix rule is
retained. The interactive entrypoint and other harness versions remain
unobserved for plugin delivery.

Once attached, any Bash event (main session or any agent) whose JSON
exceeds 32 KiB is refused with stderr reason `(R0 input): oversize`, because
the size cap applies before the event's identity is read. Write large
content with the Write tool. Raw NUL input is also refused before identity
is read, with reason `(R0 input): invalid` (or `(R0 input): oversize` if
the size cap is reached first).

The guard is validated only where the Bash tool runs `bash` and no shell
function or alias is defined for `git` or `sha256sum`. Under another shell,
some bare tokens the guard allows could expand.

The guard refuses a standalone `sha256sum` whose path is absolute, starts
with `~`, or has a `..` component (R6a).
A relative path that names an excluded location, and a symbolic link inside
the checkout, remain possible; the collector's own exclusion rule still binds.

An oversize event is read to the end of its input before it is refused,
at roughly 0.44 s per MiB in testing, with no size or time bound on that
drain. The harness's hook timeout is not established, and a timed-out hook
may not block. No timeout field is set on the attachment.

Parsing cost grows faster than linearly for pathological events: a crafted
event near the 32 KiB cap took about 5.7 s in the worst measured shape.
Ordinary events take milliseconds.

## Resume evidence

After compaction run `checkpoint.sh last "$S" 'resumed after compaction '`.
Check the stamp, checkpoint number and freshness against this resume. If this resume's `resumed after compaction <stamp>: checkpoint <n> <CURRENT|STALE|fallback>`
line is present, append nothing. Otherwise use `ledger` to append that same
line with the suffix `(hook absent)` and a `date -u +%FT%TZ` stamp. Never add a
second line when the hook already recorded this resume.

For each relative-path hash list, record the directory in which its hashes
were computed and verify from it: `(cd <verification dir> && sha256sum -c <list>)`.
`hashes_live.txt` is relative to the hub `.claude` directory, not RESUME `Root:`.
Name the verification directory and list in the ledger line.
