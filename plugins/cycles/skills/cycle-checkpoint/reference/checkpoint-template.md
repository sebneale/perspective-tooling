# Canonical RESUME schema v1

The owning cycle writes this block in `state.md`. The helper snapshots it;
never author a separate checkpoint body. Required keys `Cycle Identity Root
Profile Pins Cursor Monitors Read Skip Next` appear once each; extra
`Key: value` lines are allowed (e.g. `Chain:` or `Notes:`), with unique keys.
At most 15 lines including the heading; next line is `## LEDGER` (or another
level-two section; `write` requires `## LEDGER` after RESUME). There is no file-position limit for the RESUME heading.
Do not insert a blank line before that next heading. ≤160 bytes per line.
Replace every `{{...}}`; identity is the set-directory basename.
FAIL/NOTE ledger lines are never deleted or rewritten on retry: a retry appends.
RESUME stays inside 15×160; historical ledger length is unbounded.
Join `checkpoint.sh resume-set "$S" <block-file>` and validation/write with `&&` as described below.

Map `Cycle: plan-cycle` → `/cycle-plan`, `implementation-cycle` → `/cycle-implement`, `review-cycle` → `/cycle-review`, `spec-cycle` → `/cycle-spec` (the cycle kind, not the command name).

```text
## RESUME
Cycle: {{plan-cycle|implementation-cycle|review-cycle|spec-cycle}}
Identity: {{B_or_C_or_V}}
Root: {{absolute_selected_root}}
Profile: @R/.claude/cycle/HUB.md {{frozen_profile_sha256}}
Pins: supervisor={{pinned_supervisor_model}}/{{tier}} expected_CLAUDE_EFFORT={{same_tier}}
Workers: {{all_role_model/tier_pins_and_helper_policy}}
Cursor: round={{n_or_none}} attempt={{a_or_none}} item={{id_or_none}} stage={{last_completed_stage}}
Monitors: {{id=@S/attempt_exit:codex_space_separated_or_none}}
Worktrees: {{absolute_or_alias_path#expected_HEAD_space_separated_or_none}}
Obligations: {{canonical_paths_expected_HEADs_cleanliness_chain_and_unapplied_commit_obligations_or_none}}
Rulings: {{binding_D_ids_addendum_numbers_open_finding_IDs_and_pending_gates_or_none}}
Read: @S/notes.md {{up_to_four_other_existing_evidence_file_paths}}
Skip: raw-logs captures filed-reviews
Next: {{exact_next_action_or_terminal_stop_and_required_authority}}
```

## Worked example

These typed lines use the corpus's existing commission and worktree paths:

```text
Monitors: monitor1=@S/round1a1_exit:codex
Worktrees: @R/wt#012345678901
Read: @S/commission.md
Skip: raw-logs captures filed-reviews
```

All three Skip tokens are required even when nothing is skipped.

| Field | Contract |
|---|---|
| Identity / Root / Profile | `$S` is the checkpoint's parent directory, not a second stored path. Profile may be any resolved existing path, not just the default shown. Its full hash is checked. |
| Workers | For sets with frozen `CYCLE_TRACK_MIN`, include one `track=<effective>` token (tracks.md). List each resolved role and tier. Preserve ledgered `luna` identities when reading old records. Preserve frozen `2.4.0` records and their alias meanings (`luna=gpt-6-luna`, `sonnet=claude-sonnet-5-5`, `opus=claude-opus-5-5`). In new `2.5.0` records write full resolved model IDs and efforts instead of aliases. Resolve aliases using `astra=gpt-6.3-astra`, `sol=gpt-6.2-sol`, `haiku=claude-haiku-5-5`, `sonnet=claude-sonnet-5-6`, `opus=claude-opus-5-6`, `fable=claude-fable-5-2`. Record helper `auto|off` and selected review/drafting routes and any factual-helper route (`source-reader=haiku/low`; Sol `medium` for batch extraction and synthesis). No inferred default on resume. |
| Cursor | Copy the last **completed** ledger stage, not the pending action or checkpoint operation. Plan: `preflight`, `framed`, `prompt-frozen`, `launched`, `gated`, `FILED`, `committed`. Implementation additionally uses `measured`, `assessed`, `reviewed`, `phase closed`, `record committed`. Preserve round/attempt/item coordinates even at holds; hold reason goes in Next. Holds and terminal states keep the last completed stage in `stage=` and put `HELD at R-1` / `stopped at <gate>` / `incomplete — escalated: <ids>` / `complete` first in `Next:`. |
| Monitors | Every in-flight task as `id=<path>:<kind>`: e.g. `id=@S/item8ba1_exit:codex` or `b2vtxf6b4=<scratch>/detector-repair-runs/E3.log:run`. Paths may name logs or future exit files; only their parent directory must exist. Non-`codex` kinds follow their own completion contract, recorded in Obligations or listed notes. A `launched` Codex cursor must have its task here. `codex` requires `explicit_run.sh status` to report `RUN … done/…` or `RUN … quarantined`, whether the run is watched by a background task, a Monitor slice, an `explicit_run.sh wait` call or neither; the harness task id and pid live in the ledger's `launched` line. |
| Worktrees / Obligations | Every in-flight worktree + expected HEAD of at least 7 hex digits (helper checks shape, supervisor checks Git). Prefer 12 hex digits in RESUME; resolve them uniquely against the expected repository and commit, and keep full commit identities in the frozen evidence. Keep chain/integration/cleanliness constraints explicit; cite a frozen detailed chain if necessary. `none` only when genuinely absent. |
| Rulings | Binding decision IDs, numbered addenda, unresolved findings and pending approvals. Bodies/hashes remain in the canonical commission/addenda and ledger. |
| Read | One to five existing evidence files, e.g. `@S/notes.md`. Read RESUME through `checkpoint.sh status`; never list or open `state.md` whole. Prioritise frozen hub context, commission, manifest/context pack and specific current obligation/evidence notes. Do not list whole directories. Required authoritative hash checks may open further named files; explain the specific need. |
| Skip | Required tokens mean raw logs, captures and filed reviews must NOT be bulk reread. Complete current objects and decisive source checks required by a gate remain mandatory. |

Path tokens use absolute paths, `@S/` or `@R/`; space-separated, no trailing
punctuation. Embedded prose paths are not machine-verifiable: move them to
standalone tokens. The helper validates existence of typed paths, headings,
caps, pin consistency and the profile hash; it cannot prove semantic coverage
of decisions or that a HEAD/Monitor claim is true. The supervisor owns that
check before calling it. Never use `eval` or source this Markdown.

Review uses existing `framed`, `assessed`, `reviewed`, `FILED`, `committed`
stages. Keep PR identity, the commissioned `action=review|merge` and expected
head/base in Obligations or its bounded frozen notes, with their operative
effect inline. `Next` must say when a merge request may already have been
sent: read server state before retrying. Checkpointing never grants merge
authority or changes a review-only commission.
Keep the `<V>_audit_report.md` path, the tier, the fix-round count and raw
`<V>_snapshot<n>_second_opinion.md` paths in `Obligations:`/`Read:` (or
bounded referenced notes within field caps).

## Validation and ledger

The owner performs one joined step: `checkpoint.sh resume-set "$S" <block-file> && checkpoint.sh status "$S" --check && checkpoint.sh write "$S" && checkpoint.sh status "$S"`.
The final status must report CURRENT. A failed rewrite must never be followed
by a snapshot: supersede any snapshot taken after it with a successful fresh
rewrite plus write; keep the immutable previous snapshot. A failed validation
or pre-publication write leaves no new checkpoint.

`checkpoint.sh status <set> --check` checks all RESUME fields and reports line numbers, keys and measured bytes.
It lists overlong historical ledger lines on stderr after RESUME diagnostics;
those ledger diagnostics never set the exit code or block a fresh checkpoint.
Only this explicit diagnostic mode scans ledger history for length violations.

`write <set> --expect stage=<stage>` requires the exact Cursor stage and adds
only `stage=<stage>` to the result. `write <set> --assert-frozen <path>` checks
an absolute or `@S/` input for remaining double-brace placeholders before any
snapshot is written. Missing or unreadable inputs fail too. Both flags may be
combined; calls without flags keep the original result format.

`write` appends its result plus the snapshot UTC stamp to `## LEDGER` after
snapshot and pointer publication. Never append it again. If that append fails,
the FAIL result names the retained snapshot: recover its result line and use
`checkpoint.sh ledger "$S" "<line>"` once. This command appends exactly one line,
rejects placeholders and duplicate CHECKPOINT first-four-field identities.
New lines must be at most 160 bytes under LC_ALL=C; split into numbered lines
or point to notes.md. Rejected overlong payloads are saved with UTC stamp and
byte length in `$S/ledger_rejected.txt`; state.md remains untouched.
After the multiline, oversize and placeholder checks, a line whose first word
is `AGENT` must match `AGENT <attempt-id> <agent> tokens=<n|?> ms=<n|?>`.
The attempt ID must satisfy `cp_safe_id` (`^[A-Za-z0-9][A-Za-z0-9_-]{0,95}$`)
and must not be an agent name; the agent must be registered in
`CP_LEDGER_AGENTS`. On AGENT rejection, the command preserves the payload
with UTC stamp and byte length in `$S/ledger_rejected.txt`, prints
`FAIL ledger: expected AGENT <attempt-id> <agent> tokens=<n|?> ms=<n|?>`
and exits 1, leaving state.md byte-identical. If preservation fails, it prints
`FAIL ledger: cannot preserve rejected payload` and exits 1 instead.

A line whose first word is `LOCAL`, `ANCHORS`, `SCREEN` or `ROUTE` (leading
blanks or tabs allowed for detection, as for AGENT), or that begins exactly
`GATE <LABEL>-SENSITIVE ` (label of capitals, digits and hyphens), must match
its form (grammar in [local-lane.md](../../cycle-plan/reference/local-lane.md)
for the existing forms, below for `ROUTE`, and in the refusal message). Otherwise
the payload is preserved once in `$S/ledger_rejected.txt` with UTC stamp and
byte length; the command prints
`FAIL ledger: expected <form grammar>` and exits 1, leaving state.md
byte-identical. If preservation fails, it prints
`FAIL ledger: cannot preserve rejected payload` and exits 1 instead.
`LOCAL … project/<alias>` is valid only with alias `-`; any other `GATE `
line (a free-text gate note) is untouched. Ledger corpus results inside a
prefixed free-text line such as `route corpus: ROUTE GREEN 69 cases`, because a
bare `ROUTE GREEN <n> cases` line is validated as a ROUTE form. `would=long`
stands for a selection that exceeds 40 characters, is non-ASCII or unprintable,
or contains two consecutive left braces, and the receipt holds the actual
selection.

```text
ROUTE <id> status/<ok|unavailable> exit=<n|-> ms=<n|?> ver=<X.Y.Z[aN|bN|rcN]|-> pol=<12hex|->
ROUTE <id> <row-id>/<agree|differ|none|drift|refused|error|timeout|nofamily> exit=<n|-> ms=<n|?> would=<runner/model/effort|long|-> sha=<12hex|->
```

In the refusal message, `<id>` is the attempt ID, `<s>` is `ok|unavailable`,
`<row>` is the row ID, and `<r>` is one of the eight row verdicts above.
`<n|->` is a one- to three-digit exit code or `-`, and `<n|?>` is elapsed
milliseconds in decimal digits or `?`. `<X.Y.Z[aN|bN|rcN]|->` is the router
version with an optional prerelease suffix or `-`. `<h>` is `12hex|-`, and
`<w>` is `runner/model/effort|long|-`.
