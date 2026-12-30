# Local helper lane

The profile opts in under [hub-context.md](hub-context.md); missing/off rows
leave the pinned routes unchanged. Resolve the absolute client path and roles
before preflight. The local lane is a CLI helper, never an author, reviewer,
gate owner or acceptance authority. Endpoint and served-model configuration
belong to the client, not the profile. Chat uses `gemma`; `qwen` is refused.

## Routing and preflight

Every `local_lane.sh` call and every `explicit_run.sh launch` takes
`CYCLE_LOCALAI`, `CYCLE_LOCALAI_ROLES`, `CYCLE_LOCALAI_WAKE`, `SENSITIVE_POLICY`, `READ_POLICY`,
`CYCLE_REPO_MAP`, `CYCLE_SCRATCH_ROOT`, `CYCLE_GATE_NAME` and `CYCLE_PYTHON`
from the frozen `## Bindings` of `$S/hub_context.md`. Read each binding with
`grep '^KEY='` (substituting the key), never `source`, and export its value
for that call. The `explicit_run.py launch` guard applies when `SENSITIVE_POLICY` is non-empty
in the environment or in the frozen bindings.

For several source lookups, factual extraction or reference inventory in
[sol-helper.md](sol-helper.md), use local `extract` first when enabled and
available, then Sol `medium`, with `source-reader` (Haiku `low`) for extraction
when Codex is unavailable. For suitable small supervisor source lookups, use
local `extract` first when enabled and available, then `source-reader` (Haiku
`low`); Sol handles batch extraction. The cycle-review evidence-pack route stays pinned.
`helper=off` retains its existing direct-supervisor/fallback rules. Freeze the
brief, questions, mandatory sources, coverage, explicit read scope and every
protected-data exclusion before reading, under [worker-routing.md](worker-routing.md).
Keep the brief under 100K tokens without dropping coverage. Every lane obeys
Appendix B even for tracked files; local processing grants no denied read.
One helper at a time; no recursive delegation. Rank is only a similarity
pre-check; manual dedupe and independent clean-room audit remain required.

Once per set at R-1, run:

```bash
"$PLAN_REF/local_lane.sh" status "$S" preflight_local
```

Ledger its single line verbatim. The client runs `--version`, then
`status --json --timeout 10`; the floor is 1.4.2. Empty client or roles means
off (exit 99, not an error). Missing/non-executable client, launcher exit 2,
below-floor version or status exit 1 means unavailable with a recorded
reason. A status timeout is unavailable only after the wake handling below.
Status exit 0 means all roles available; on exit 3 the `gemma` row
controls extract/summarise/screen and `embed` controls rank. Other rows do not
control these roles. Use the pinned fallback when ordinary work is unavailable.

A preflight id (`preflight_local` or the recovery ids below) with client 1.5.0
or later can wake a sleeping server only with `wake=on` in the profile's
`Local inference` row (binding `CYCLE_LOCALAI_WAKE=on`). This setting is the approver's recorded decision to let a preflight
send a power signal; an agent never sets it, and it is off by default. Before the first `wake=on`, the approver confirms that the files which the client's wake configuration reads are inside the profile's read exception for the client. On status exit 3, a required service row
whose `healthy` is not `true` triggers wake for that service; missing rows,
only unrequired services down, and exit 0 do not trigger it. A status timeout
triggers all required services: sequential endpoint probes can exceed the
lane's 15 s status kill while the server sleeps, which is why a status timeout
must allow wake. Invalid JSON, a non-list, or exits other than 0 or 3 never wake.
The lane calls `localai wake` once per required service, `gemma` for
extract/summarise/screen then `embed` for rank, deduplicated, in a shared budget
of 480 s starting before the first probe. It stops on the first wake failure
and re-probes status once if any wake call exited 0. The client's wake
configuration decides whether a power signal is sent. The client guards each
wake call with at most one signal, and the lane can make up to two wake calls. Without that configuration it refuses and the lane goes on as it
does today: use the pinned fallback. Routine status ids never wake; below
1.5.0 nothing changes. This can take about nine minutes: run it in the
background or with a tool timeout of at least 600 s.

A lane killed or interrupted during wake writes no meta and cannot reuse its id. A power signal may already have been sent. Check `<id>_wake.txt`, tell the approver, and do not use the lane for this set until a new recovery id has passed under an addendum. Killing only the lane leaves the client running until it finishes; signal the process group to stop the wait.

Separately, the client's wake configuration can make ordinary client commands wake the server, whatever `CYCLE_LOCALAI_WAKE` says; this setting governs only the lane's wake call.

Wake-eligible meta adds `wake` with `attempted`, `first_status` (integer exit
or `timeout`), `calls` (service and exit, or null if the call could not finish),
and `reason`. `<id>_wake.txt` captures wake stdout only when used;
`<id>_status_before_wake.json` keeps the first status bytes, if any, when a
successful wake call leads to the single re-probe. Both paths must be fresh
for every id. A re-probe timeout leaves an empty `<id>_status.json`, keeps the
before-wake file, and reports `status unavailable` (exit 99).

After every wake-eligible preflight, read `wake` in the meta: the ledger line does not carry it, and `reason` can be null at exit 3. When `attempted` is true and `wake.reason` is set, read `<id>_wake.txt` and report it to the approver before falling back. Client exit 2 means a person must look, and its `no-boot` result means a signal was already sent. The lane discards wake stderr, so exit 3 with no `timeout` line in the capture needs a person to run the client directly. A later wake call shares the 480 s budget and is made only when at least 40 s of it remain; otherwise the lane records `wake budget exhausted` without calling the client (the client exits 3 below about 33 s). After an earlier call exited 0, read such an exit 3, or a later `wake budget exhausted` record made without a client call, with the re-probe's roles: if every enabled role is available, it is the budget running out, so record it and do not report it on its own; otherwise report it as above.

Reuse preflight evidence on resume; never loop re-probes. A later final call
exit 3 disables that role for the set. Sensitive content never falls back.

On status exit 99, read `reason` in `<id>_meta.json` (`preflight_local_meta.json`
by default): `lane off` means existing routes with no hold; `client unavailable`,
`version unavailable`, `version <x> below floor <floor>`, `status unavailable`
or `read policy unavailable`
means use the pinned fallback with no hold for ordinary work.
With the lane on, an unset, empty, non-absolute, unreadable or malformed
`READ_POLICY` stops status before any client call. With `SENSITIVE_POLICY`
set, `read policy unavailable` is a preflight stop.
Policy errors, an unavailable screen role, or a policy with the lane off stop
preflight (exit 99); do not launch. With no policy the meta records
`sensitive=off`, no screen runs and there is no sensitive gate. With policy,
preflight records its `policy_sha256` and validates the gate label
`^[A-Z][A-Z0-9-]{0,39}$` (default `APPROVER-GATE`). Recovery after a final
exit 3 requires an approver addendum and a new preflight id, `preflight_local2`.
Only recovery ids `preflight_local2` through `preflight_local9`, or
`preflight_local` followed by a decimal integer of at least 10 without leading
zeros, replace the set's canonical preflight meta. Routine status ids leave it unchanged.

## Calls and input guards

Use fresh ids matching `[A-Za-z0-9][A-Za-z0-9_-]{0,39}`; never reuse capture
paths. `test ! -e` every id artifact before launch and chain it with `&&`: `set -e`
does not stop a command sequence in the Bash tool. Freeze and hash
`$S/<id>_prompt.md` for chat and summarise only, using
[local-extract-prompt.md](local-extract-prompt.md) or
[local-summarise-prompt.md](local-summarise-prompt.md). Freeze the question
array `$S/<id>_questions.json` and allow list `$S/<id>_files.txt` for extraction.
The files list has one supplied file per line, at most 2,000 entries; with a
policy, entries are absolute and map to the frozen repository map. The anchor
resolver also accepts root-relative entries. No `..` or symlink within a root.

```text
local_lane.sh status    <set> <id>
local_lane.sh chat      <set> <id> --schema <abs> [--max-tokens N] [--file <abs>]...
local_lane.sh summarise <set> <id> --file <abs> [--max-tokens N]
local_lane.sh embed     <set> <id> --stdin <abs>
local_lane.sh rank      <set> <id> --query <abs> --stdin <abs> [-n N]
local_lane.sh anchors   <set> <id> --root <abs> --allow <abs>
local_lane.sh project   <set> <id> --level status|claims --questions <abs>
local_lane.sh project   <set> <id> --level index
local_lane.sh screen    <set> <id> --input <abs> --files <abs> --root <abs>... [--policy <abs>] [--repo <id>]
```

Chat uses the [extraction schema](schemas/local-extract.schema.json),
`--model gemma --temperature 0.2 --max-tokens N --schema <abs>`, optional
`-f` files, and `--usage -- -` with the prompt on stdin. Summarise sends the
source only as `-f <abs>`, prompt only on stdin. Embed uses `--kind document`,
`--jsonl` if the first input byte is `{`, then `-- -` and stdin. Rank uses
`--json -n N -- <query text> -` and stdin candidates. Its query is visible in
the process list: one line, 1–2,000 bytes, not starting with `-`. Call timeout
is 540 seconds. Prompt + files + stdin are capped at 400,000 bytes; exit 99
`input too large; split` means the supervisor chunks the work. No truncation.

Exit 5 retries once; exit 3 retries once after `LOCAL_RETRY_PAUSE` (default
30 seconds); exits 4, 2 and 1 never retry. At most two attempts, no tight loop.
Calls are sequential in cycles; any parallel harness must cap concurrency at 4.
The wrapper scrubs every `LOCALAI_*` and `VLLM_*` variable plus `SSL_CERT_FILE`,
`REQUESTS_CA_BUNDLE` and `CURL_CA_BUNDLE`, then sets only
`LOCALAI_KEY_FILE=/dev/null`. Credential paths remain denied to agents; the
wrapper never reads or tests them. Client defaults own deployment configuration.

## Captures and ledger

Status writes `<id>_version.txt`, `<id>_status.json`, `<id>_meta.json`,
and `<id>_wake.txt` and `<id>_status_before_wake.json` (written only when used).
Calls write `<id>_local_cmd.txt` (argv, one token per line, `--` visible),
`<id>_local_stdout.json` (chat/rank), `.txt` (summarise) or `.jsonl` (embed),
`<id>_local_stderr.log`, `<id>_local_meta.json` and atomic `<id>_exit`.
Retries retain attempt stdout. Meta records version, alias, preflight model id,
timestamps, milliseconds, exit, attempts and input/output hashes. Stderr stays
on disk for humans: models never read it and the wrapper never parses it.
The wrapper never prints source/output content, keys, URLs or diagnostics.

```text
LOCAL <id> <status|chat|summarise|embed|rank|project>/<gemma|embed|-> exit=<n> ms=<n|?> sha=<12hex|->
ANCHORS <id> ok=<n> bad=<n> answers=<n> verdict=<pass|discard|error>
```

Ledger each line verbatim; never encode a local call as `AGENT`. Status and
project use `-`, summarise/chat use `gemma`, embed/rank use `embed`. Lines
remain under 160 bytes: id ≤40, exit ≤3 digits, ms ≤9 digits or `?`, counts
≤6 digits. Local calls have no token count; tokens on stderr are not parsed.
Screen uses the bundle's frozen `local-screen-prompt.md` (hash in meta), not
an id prompt. It prints one bounded line:
`SCREEN <id> <clear|blocked|failed> files=<n> hits=<n> unscreened=<n> calls=<n> ms=<n>`.
Exit 0 means clear, 1 blocked, 3 screen unavailable, 99 usage or denied path.

## Resolve before use

Run anchors against the frozen source root and allow list. Every returned path
must be allowed, without `..` or a symlink inside the root; its line must exist.
Whitespace-collapsed, case-preserved quote text must occur within line−1..line+1.
`found` requires at least one anchor; `not_present` requires none. The resolver
caps anchors at 10,000 and answers plus anchors at 999,999 so every `ANCHORS` count fits six digits, and writes `<id>_local_anchors.txt`, tab-separated
path/line/verdict, never quotes. Reasons include `allow-list`, `missing-file`,
`symlink`, `parent-component`, `line-beyond-eof`, `quote-mismatch`.
Exit 0/pass permits use; 1/discard rejects the entire batch; 99/error permits
no use. Ledger the result and fall back for ordinary work; a second discard
turns extract off for the set. Never repair or partially accept a bad batch.

After pass, ordinary output is evidence only: the supervisor checks decisive
anchors. Summaries are cited as summaries with raw source path/hash; a raw
file's do-not-read status remains. Deterministic projections require unchanged
resolved output. Status/claims require the supervisor's question array under
`$S`; normalized question matching yields a 1-based `qid` or null, never copies
a returned question. Both drop quotes; claims adds claim text. Index projection
keeps only index/embedding or input_index/score.

Sensitive raw captures and claims live under `$S/sensitive/` (0700).
Denied data is never readable by any lane; sensitive data is local-only;
ordinary data follows existing rules. Raw sensitive output, registered anchors
and unscreened claims are never supervisor evidence. A summary or claims
projection must be screened again before frontier use; its certificate lives
beside it, including under `$S/sensitive/`.

## Policy and read surface

The sensitive policy has one row per `(repo-id, class)`:
`<repo-id> <pii|client|corporate|secret> <relative root or glob>...`, or
`<repo-id> -` alone for that repository. Ignore blank lines and `#` comments.
Every id must be in `CYCLE_REPO_MAP`, every mapped repository needs a row,
duplicate pairs name both row numbers, and `hub pii -` is invalid. Tokens
are relative, without whitespace or parent components. Classes aggregate as
a sorted union. Overlap with a READ_POLICY denial is a preflight error:
the denial matches the token's fixed path (before its first wildcard component)
or an ancestor inside the repository; or an absolute denial's fixed path lies
at or beneath the token's fixed path and their glob languages intersect.
A bare token `x` covers `x/**`. Relative denials do not trigger the second
test, but still win at read time;
diagnostics name row numbers and offending tokens only. Denied always wins.

Every caller path is absolute without empty, `.` or `..` components, inside
the set, an absolute `CYCLE_SCRATCH_ROOT`, or a mapped repository root.
`--schema` may also name a regular file directly in the bundle's own `schemas/`
directory; all other checks still apply, with symlink checks from that directory.
No other argument gains this root. Each screen `--root` is either a mapped
canonical root or an existing real item-checkout directory strictly under
`CYCLE_SCRATCH_ROOT`, without symlink components. A checkout requires
`--repo <id>` naming a mapped repository; that id applies to every checkout
root in the call. Missing or symlinked roots refuse with exit 99, as do
unmapped roots outside scratch and checkouts without a mapped repository id.
Cycle-implement and cycle-review fix launches pass the item worktree as
`--root` with `--repo <id>`. Stage A applies the repository's policy tokens
relative to both its canonical root and each supplied checkout root. Scratch
paths outside those checkout roots gain no tokens. Register lookups compare
canonical equivalents in both directions for the supplied checkouts; new rows
keep the actual screened path so the verifier still compares literal inventory
paths. Before opening a path the wrapper
checks each component from its allowed root for a symlink. Components
`.config`, `.ssh`, `.gnupg`, `.codex`, `.venv` and `.git` are denied.
`READ_POLICY` must be an absolute, readable Markdown denylist: backticked
first-cell tokens are patterns; `except` outside backticks marks a boundary
row that contributes no pattern (a token such as `docs/except/**` still denies).
Absolute
patterns match absolute paths, and relative patterns match at any depth under
every allowed read root, including the set and scratch root. `**` spans components, `*` and `?` stay within a component;
a trailing slash denies the directory and everything beneath it. Malformed
or whitespace-containing tokens refuse the invocation. No caller-path mode
runs without a usable read policy. Unsafe direct arguments refuse with exit
99 before a client call; unsafe resolver entries instead produce `bad` anchors
(`parent-component`, `symlink`, or `allow-list`) and discard the output.
This lexical check plus a symlink-component test is a backstop to the
prompt-level read denylist. It does not detect hard links.

## Screening and certificates

Freeze the input and its files list beside each other. The list has one
absolute file or glob per line, no whitespace or parent components. The shared
Bash inventory expands with `globstar nullglob`, never follows symlinks, and
sorts regular files under `LC_ALL=C`. A literal line must name an existing
regular non-symlink file: directories and missing files are inventory errors.
Any symlink encountered in a literal path, a glob's fixed prefix or its
candidates is also an inventory error. A glob with no matches is a valid empty expansion.
Stage A registers declared hits without
sending them to the detector. Stage B screens other files in 200,000-byte
chunks. Files over 5 MB, binary files (NUL in the first 8 KiB), unreadable
files, entries beyond 2,000, or calls beyond `SCREEN_MAX_CALLS` (default 200)
are unscreened and block launch. Stop each file at its first hit or failed
chunk. Exit 5 retries once; exit 3 retries once after `LOCAL_RETRY_PAUSE`;
4/2/1 never retry. Only final exit 0 with verdict clear on every chunk is clear.
A final 3 disables screen for the set; subsequent screens fail without calls.

The append-only `$S/sensitive_register.tsv` contains path, sorted classes,
`source=declared|detected`, sha256 and `screened_by=<id>`, separated by tabs.
`<id>_screen_calls.jsonl` contains chunk, attempt, exit, milliseconds and chunk
hashes; `<id>_screen_findings.jsonl` contains classes, kinds, lines and counts,
with `partial:true` on early stop. No detector excerpts or raw diagnostics
leave the private chunk processing. Inventory is `<input minus .md>.screen_inventory`.
An unreadable input that cannot be hashed produces a `failed` certificate
while the SCREEN result remains blocked/unscreened; no hash is invented.
Any inventory error, including an unreadable listed member or the invalid
entries above, also writes a `failed` certificate while the SCREEN line is
`blocked` (trigger `d`).
The atomic `.screen` certificate grammar is:

```text
clear <sha256 input> <files-list basename> <sha256 files-list> <sha256 inventory> <sha256 policy> <sha256 register|-> <n>
blocked <sha256 input> <files-list basename> <sha256 files-list> <sha256 inventory> <sha256 policy> <sha256 register|-> <n>
failed
```

`screen_verify.sh inventory <files-list> <out>` is the common expansion rule;
`verify <input>` and sourceable `sv_verify <input>` verify the current state.
Failure tokens, in check order: `cert-missing`, `cert-not-clear`, `cert-grammar`,
`input-hash`, `files-list-missing`, `files-list-hash`, `policy-hash`,
`inventory-count`, `inventory-hash`, `inventory-cap`, `register-member`.
The old short certificate is invalid. If the register hash changed, a new row
for an unrelated path is accepted; a row for the input or inventory refuses.
A stale certificate requires re-screening, never bypassing the guard. Use
screen id `<launch id>_screen<n>` (n = 1, 2, … for each re-screen), never the
launch id: the wrapper writes `<id>_exit`. Ids are never reused; a verifier
refusal is followed by a re-screen under the next id. Re-screening replaces
the input's `.screen` and `.screen_inventory` atomically, refusing if either
is a symlink or a non-regular file. The id-named captures stay fresh.

## Frontier launch integration

Mechanism A is the frontier launch guard in `explicit_run.py launch`.
Mechanism B is the `hooks.json` PreToolUse `Agent` matcher running
`hooks/screen_guard.sh`. Register the set before its first launch. The guard
checks the certificate through `screen_verify.sh` after lexical authority,
component containment and the envelope hash. R0 refuses malformed events,
R1 rejects hashes or certificates, R2 requires the envelope, R3 rejects
cross-set policy launches, and R4 rejects unauthorised or unsafe paths.
A refusal is one line `screen-guard: refused (<rule> <name>): <reason>`;
ledger it as the `SCREEN` line and do not retry the launch.

| Launch | Mechanism | Files list source |
|---|---|---|
| cycle-plan Sol plan-helper | A | frozen draft prompt's bounded scope, context pack, commission, addenda and designs |
| cycle-plan plan-worker / plan-drafter | B | frozen brief's bounded scope and the same context files |
| cycle-plan Astra review | A | context pack paths and snapshot |
| Sol helpers in both cycles | A | `READ_SCOPE_AND_SOURCES` |
| source-reader | B | mandatory sources and read scope |
| cycle-implement implementer / worker | A / B | manifest `DECLARED_READ_SCOPE` |
| cycle-implement cross-review / phase bug check | A / B | `DECLARED_READ_SCOPE`, patch, assessment and evidence |
| cycle-review evidence pack | A / B | `READ_SCOPE_AND_DENYLIST` |
| cycle-review reviewers / fix rounds | A / B | brief `READ_SCOPE_AND_DENYLIST` or sustained findings and criteria |

Every launch screens its frozen prompt or brief and all readable files first.
The review evidence-pack route remains unchanged. Mechanism B's procedural
prompt is exactly `Read the frozen brief at <absolute path> (sha256 <hash>)
and follow it exactly. It is your only instruction.` All other instructions
belong in the brief. Its guard's authority is the registered set and its
scratch parent; it tests lexical authority before component containment.
The guard has these limits: (i) a session with no registered set gets no
mechanical enforcement: it allows the launch without inspecting the prompt,
so preflight registers the set and the procedural envelope covers earlier
launches; (ii) events over 32,768 bytes are refused in every session: use the
envelope instead of an inlined brief; (iii) an absent, non-string or unsafe
`session_id`, or one without a registration, allows the launch uninspected.
With a registered policy set, absent `tool_input`, missing or non-string
`prompt`, or a prompt nested deeper is refused as R2; without policy it is
allowed; (iv) reads are limited to the set's registry pointer, checkpoint,
`hub_context.md`, brief, `preflight_local_meta.json`, `sensitive_register.tsv`,
certificate, inventory, files list and the files it names, under the scratch
parent or in the lane's already-screened read scope. The policy file itself
is never opened. The event shape was confirmed against a captured Agent
PreToolUse event.

## Fail-closed hand-off

The gate is `${CYCLE_GATE_NAME}-SENSITIVE`. Triggers: (a) policy set with screen
unavailable, or registered data needs unavailable extract/summarise; (b) a lane
must read a registered path without a local equivalent, or a decision needs a
decisive registered anchor the supervisor cannot open; (c) a detector's final
exit is nonzero other than 3; (d) size, binary, unreadable, entry-cap or call-cap
makes an input unscreenable without a call; (e) policy/lane configuration
conflicts at preflight. The supervisor writes the bounded ledger record:
`GATE <CYCLE_GATE_NAME>-SENSITIVE <id> trigger=<a-e> paths=<n> classes=<sorted union|->`.
The wrapper never writes GATE. NEXT names paths/classes and the trigger only,
states that nothing was sent, and gives the approver four options: numbered
non-sensitive addendum, redacted copy, wait for the lane, or stop the item.
The cycle never chooses among them. Allowed supervisor material is counts,
line anchors with verdicts, status projections, and claims or summaries with
their own clear certificate. A hit in a supervisor-written prompt means the
supervisor already saw it; screening cannot recall that earlier transmission.

- "The supervisor is a Claude session. Anything it reads is sent to Anthropic. Sensitive routing keeps declared
  material out of the supervisor's reading and off every frontier lane; it cannot recall what the supervisor has
  already read."
- "The pre-screen detects; it does not prevent. A local model can miss personal data. Declared paths are the
  reliable control; detection is a backstop."
- "Implementer, reviewer and assessor lanes that must read sensitive files have no local equivalent. Such items
  stop at the sensitive gate until the approver decides; a local implementer lane needs its own evidence and
  decision (LL-6) and is not offered here."
- "Output derived from a declared or detected sensitive source is unverified: the supervisor reads a screened
  projection, never the source, so it cannot check the anchors itself. Such output informs routine work; it never
  decides an acceptance, a gate or a review. Where a decision needs the source, the approver checks it in person
  and records that check."

In a claimed set, a writer requires the current owner session. A single `CLAIM refused` line exits 4. A single `CLAIM busy` line exits 5. An invalid claim timing setting prints `FAIL` and exits 1.
