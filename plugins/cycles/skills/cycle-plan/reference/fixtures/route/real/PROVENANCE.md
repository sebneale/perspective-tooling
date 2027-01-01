# Modelrouter 0.22.2 capture provenance

The supervisor captured the 1.15.2 files on 2026-12-04 at 11:13 UTC in attempt
`capture2` (`$A`). The working directory was `$A`, with fresh `home`, `state` and
`artifacts` directories. The interpreter at
`/home/dev/.claude/skills/local-inference/.venv/bin/python` is a symlink to
`/usr/bin/python3.14` (Python 3.14.4). Each invocation used `-P -B -m modelrouter`.

The literal version line in `version_0.22.2.txt` is `0.22.2` followed by one LF.
The version gate parsed it with `"$CYCLE_PYTHON"`, set to `/usr/bin/python3.14`
(Python 3.14.4).
The production parser at `tier_route.py:243-245` strips whitespace and matches
`(modelrouter )?X.Y.Z`, yielding `0.22.2`. DEV-1 (P4) requires no parser change.

2026-12-31, cycles 2.11.1: in the paths of this document, the user name of the
capture host is replaced by the made-up name `dev`, and in a comment of a quoted
script the approver's name by `Ada`. The captured files hold neither name and
are unchanged. These digests therefore belong to the original paths and bytes,
and do not match a path or command as printed here: every
`store.state_dir_sha256`, in the captures and below, and the digests of the
`router.argv` files, transcripts and scripts that are not shipped.

## Capture commands and isolation

For the clean environment below, the supervisor set the shell variable:

```bash
MR_CAPTURE_PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/home/dev/.local/bin:/home/dev/.local/bin
```

`env -i` left `MODELROUTER_TIER_POLICY` absent, so the packaged policy applied.
Before the version run, the supervisor invoked the isolation check through the same
bwrap mounts and namespaces as `capture_router`:

```bash
bwrap --ro-bind / / \
  --tmpfs /home/dev/.config/ai-keys --tmpfs /home/dev/.codex \
  --tmpfs /home/dev/.claude/projects --tmpfs /home/dev/projects --tmpfs /mnt/nas \
  --bind "$A" "$A" --dev /dev --proc /proc --unshare-net --unshare-pid -- \
  /bin/sh -c '<checks>' >"$A/isolation.stdout" 2>"$A/isolation.stderr"
echo $? >"$A/isolation.exit"
```

The checks tested that `/proc/<supervisor pid>` was absent, printed `/proc/1/comm`
and the process count, and ran `ls -A` on each of the five tmpfs roots. They then ran
`find /home/dev/projects -path "$A" -prune -o -type f -print | wc -l`, tested that the
sentinel path was absent and tested that `$A` was present.

The supervisor PID was absent from the private `/proc`, and PID 1 was `bwrap`.
`/home/dev/.config/ai-keys`, `/home/dev/.codex`, `/home/dev/.claude/projects`
and `/mnt/nas` each had zero entries. The `/home/dev/projects` tmpfs had exactly
one entry, `cycle-skills-scratch`, leading to the bind-mounted attempt directory.
With `$A` pruned, `find` counted zero files elsewhere under `/home/dev/projects`.
The sentinel file written outside `$A` was invisible, the attempt directory was
visible, and the check exited 0.
The isolation covered only the paths listed above. It did not cover the
modelrouter approvals file, which the router resolves through the passwd home
directory (see the disclosure below).

```bash
MR_CAPTURE_PY=/home/dev/.claude/skills/local-inference/.venv/bin/python
MR_CAPTURE_NAS=()
if [ -e /mnt/nas ]; then
  MR_CAPTURE_NAS=(--tmpfs /mnt/nas)
fi

capture_router() {
  bwrap --ro-bind / / \
    --tmpfs /home/dev/.config/ai-keys --tmpfs /home/dev/.codex \
    --tmpfs /home/dev/.claude/projects --tmpfs /home/dev/projects \
    "${MR_CAPTURE_NAS[@]}" --bind "$A" "$A" --dev /dev --proc /proc \
    --unshare-net --unshare-pid -- \
    env -i PATH="$MR_CAPTURE_PATH" HOME="$A/home" \
      MODELROUTER_STATE_DIR="$A/state" LOCALAI_KEY_FILE=/dev/null \
      PYTHONDONTWRITEBYTECODE=1 "$MR_CAPTURE_PY" -P -B -m modelrouter "$@"
}

capture_router --version >"$A/version.stdout" 2>"$A/version.stderr"
echo $? >"$A/version.exit"
# Same parse as tier_route.py:243-245: strip, then (modelrouter )?X.Y.Z.
MR_VER=$("$CYCLE_PYTHON" -c 'import re,sys
m=re.fullmatch(rb"(?:modelrouter )?([0-9]+\.[0-9]+\.[0-9]+)", open(sys.argv[1],"rb").read().strip())
print(m[1].decode() if m else "-")' "$A/version.stdout")
if [ "$(cat "$A/version.exit")" = 0 ] && [ "$MR_VER" = 0.22.2 ]; then
  capture_router tier explain --tier extract-cheap --data-class synthetic \
    >"$A/explain.stdout" 2>"$A/explain.stderr"
  echo $? >"$A/explain.exit"
  capture_router tier explain --tier extract-cheap \
    --role extract --data-class synthetic --shape agent --sandbox read-only \
    --pinned-runner codex --pinned-model gpt-6-luna --pinned-effort low \
    --receipt "$A/artifacts/capture_route_extract.json" --artifact-root "$A/artifacts" \
    >"$A/explain_receipt.stdout" 2>"$A/explain_receipt.stderr"
  echo $? >"$A/explain_receipt.exit"
else
  # Neither explain runs. Freeze the version run and stop for Ada.
  echo "version gate refused: exit=$(cat "$A/version.exit") parsed=$MR_VER" >"$A/STOP"
fi
```

## Frozen files

The source column gives the stream or artifact path under `capture2`. The last
column gives the producing run's recorded exit status. The artifact came from
the `explain_receipt` run.

| Shipped file | Bytes | SHA-256 | Source | Exit |
| --- | ---: | --- | --- | ---: |
| `version_0.22.2.txt` | 7 | `76dff43b6331e7f1a4f0d1b14bbc1c3e001190af5a7ed008ab165bbc3c815e12` | `version.stdout` | 0 |
| `version_0.22.2.stderr` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | `version.stderr` | 0 |
| `version_0.22.2.exit` | 2 | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` | `version.exit` | 0 |
| `explain_0.22.2.json` | 4618 | `59531ba86aaa2692356bc50c06bcf36fe8b9729c0ea528dcc1c0c8db15d1ade5` | `explain.stdout` | 0 |
| `explain_0.22.2.stderr` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | `explain.stderr` | 0 |
| `explain_0.22.2.exit` | 2 | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` | `explain.exit` | 0 |
| `explain_receipt_0.22.2.json` | 4715 | `15450f368c5a87b912589a8af512b6532e69e5c08e5c5732cd6a9d4f5ac5e796` | `explain_receipt.stdout` | 0 |
| `explain_receipt_0.22.2.stderr` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | `explain_receipt.stderr` | 0 |
| `explain_receipt_0.22.2.exit` | 2 | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` | `explain_receipt.exit` | 0 |
| `capture_route_extract_0.22.2.json` | 3926 | `095744bea8b436dab27a4fb658b30e527e544deb5dec31af8ad9f5742a1692aa` | `artifacts/capture_route_extract.json` | 0 |

## Observed JSON fields

The top-level key sets of `explain_0.22.2.json` and `explain_receipt_0.22.2.json`
are identical. Each has JSON integer `schema_version` equal to `1` and lacks a
`schema` key. Their sorted top-level keys are:

```text
check_line, command, error, exit_code, next, outcome, output, receipt, receipt_path,
receipt_sha256, schema_version, selected
```

Both envelopes' embedded `receipt` objects and the top level of
`capture_route_extract_0.22.2.json` share the following sorted keys:

```text
after_completion_sha256, after_route_id, approvals, artifact_roots, attempts,
author_families, chain, constraints, cooldown_events, created_at, data_class,
deadline_ms, effort_requested, elapsed_ms, exclude_runner, failure_stage, finished_at,
gate, harness_offered, harness_only, id, kind, lifecycle, local_offered, mode,
modelrouter_version, outcome, output, paths, policy, probe_run, prompt, role, route_id,
sandbox, sandbox_enforced_by, schema_version, selected, shadow, shape, skips, started_at,
store, tier, timeout_s, validation, wake_requested, workdir
```

`refusal_extract_0.22.2.json` has exactly the top-level keys in the first list
and its embedded `receipt` has exactly the keys in the second.

| Receipt | schema_version | kind | mode | role |
| --- | ---: | --- | --- | --- |
| Embedded in plain explain | `2` | `"tier-route"` | `"explain"` | `null` |
| Embedded in receipt-bearing explain | `2` | `"tier-route"` | `"explain"` | `"extract"` |
| On disk | `2` | `"tier-route"` | `"explain"` | `"extract"` |

The receipt-bearing envelope advertises `receipt_sha256` of
`095744bea8b436dab27a4fb658b30e527e544deb5dec31af8ad9f5742a1692aa`.
SHA-256 over the bytes of `capture_route_extract_0.22.2.json` yielded
`095744bea8b436dab27a4fb658b30e527e544deb5dec31af8ad9f5742a1692aa`.
The digests match. Parsing the on-disk JSON and comparing it with the envelope's
embedded `receipt` yielded equality.

Modelrouter itself emitted the `[redacted]` values in `receipt_path` and
`artifact_roots`, which the fixtures preserve byte-for-byte from the source stdout
and receipt without hand editing.

## Replay observation (D-MR22-P6, provisional)

`/home/dev/.local/bin/codex` resolves under the masked `/home/dev/.codex/` tree.
The on-disk receipt lists `codex/gpt-6-luna` in `skips` with reason
`"availability: not installed"`. Its shadow records `agrees` as `false`,
`differs` as `["runner","model"]` and `would_select.destination` as
`"claude/claude-haiku-5-5"`. The expected replay verdict for this capture is `differ`.

This is genuine 0.22.2 output under the prescribed isolation. The router also
read the host approvals file, which that isolation did not cover (see the
disclosure below). The fixture preserves
the envelope and receipt shape. Keeping it is the supervisor's provisional default
under D-MR22-P6. The alternative requires approver approval for a new capture with
a read-only bind of only the Codex release `bin/` directory.

## Disclosure: host approvals and state-path digests (D-PR58-1)

`capture_route_extract_0.22.2.json` and the embedded `receipt` objects in
`explain_0.22.2.json` and `explain_receipt_0.22.2.json` each carry
`approvals.sha256` with `approvals.source` set to `"trusted-path"`, as well
as `store.state_dir_sha256`.

The PR #58 review traced both fields to the installed modelrouter 0.22.2
source. In `routing/approvals.py`, `account_home()` uses the account's
passwd home directory (`pwd.getpwuid(...).pw_dir`) to resolve
`~/.config/modelrouter/remote-approvals.toml`. The router read the capture
host's live file outside the isolation because `HOME="$A/home"` did not
affect that lookup and the bwrap tmpfs mounts did not mask the file.
`approvals.sha256` is the SHA-256 of that file. Each receipt's two `remote
approval` constraint rows were evaluated against those live approvals, and both
record `applied`. Each receipt's selected candidate has launch `cli`. In
explain mode, `routing/tier_walk.py` returns a CLI launch for a candidate only
when its approval check found no refusal. The captured selection was therefore
computed from those live approvals. In `routing/state.py`,
`store.state_dir_sha256` is the SHA-256 of the state-directory path string
encoded as `os.fsencode(str(path))`, with no file content hashed.

Both digests ship as captured under the approver's D-PR58-1 option (a)
ruling of 2026-12-04, recorded in the PR #58 review records. The ruling
reconciles keeping the digests in these fixtures with the design in
[`tier-routing.md`, Summary](../../../tier-routing.md#summary), which omits
the approvals digest from the `summary` report. Neither digest is a
credential. The fixtures are test data, and replay reads no approvals file.

As plan item 1A requires, the commands above record the capture host's
directory paths, apart from the replaced user name. They contain neither
credentials nor file content.

The embedded receipt in `refusal_extract_0.22.2.json` carries
`store.state_dir_sha256`, the digest of the isolated capture's state-directory
path. Its `approvals.sha256` is null, so this fixture contains no approvals digest.

The six 1.15.3 producer files are `plan_excluded_0.22.2.json`,
`plan_helper_0.22.2.json`, `plan_drafter_0.22.2.json`,
`capture_route_plan-excluded_0.22.2.json`, `capture_route_plan-helper_0.22.2.json`
and `capture_route_plan-drafter_0.22.2.json`. Each receipt carries the isolated
state-directory path digest in `store.state_dir_sha256`. Its `approvals.sha256`
is the digest of `remote-approvals_throwaway_0.22.2.toml`. The approver's real
approvals digest is absent from the 1.15.3 capture fixtures (D-C153-1).

## Not shipped

This section is about the 1.15.2 implementation set only. The 1.15.3 set has its own `capture1`,
named below, and keeps its transcripts, `commands.trace` and `.argv` files unshipped.

The implementation working set retains the isolation check output, the supervisor's
command script and the voided first attempt (`capture1`). The supervisor's isolation
predicate counted files in that attempt directory, so no router call ran there.

## 1.15.3 capture of the extract refusal

The supervisor captured the refusal on 2026-12-04 at 20:32 UTC in `capture1`
of the 1.15.3 implementation set. Its `HEAD` records source commit
`131110859a3849aabd402cf26adadbfdb190e56e`. The capture script,
`capture1_cmd.sh` (lines 188–340 of
`docs/plans/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan.md`), has SHA-256
`63f3805d461dc932502edb732a65d07a705126d842e33c8bf07e55d3560491a9`.

### Isolation and version gate

The pre-check ran under the same mounts, private network and PID namespaces,
and clean environment as the refusal. It exited 0. PID 1 was `bwrap` and
the supervisor PID was absent. The tmpfs roots for `/home/dev/.config/ai-keys`,
`/home/dev/.codex`, `/home/dev/.claude/projects` and `/mnt/nas` were empty.
Under `/home/dev/projects`, the sole entry was `cycle-skills-scratch`, leading
to the visible attempt directory. Pruning that directory left zero non-directory
entries. The sibling sentinel was invisible and the router's interpreter could
not resolve `codex`.

For D-C153-1 the pre-check independently tested directory identity with
`test "$A/mrconf" -ef /home/dev/.config/modelrouter`, where `$A` is the attempt
directory below. The read-only bind hid the approver's approvals. The listing in
`isolation.stdout` contained exactly one approvals file, the throwaway
`remote-approvals.toml`. Its in-sandbox SHA-256 was
`17aa0f91195903e15f677d8f2d624e0bdaa45765a8f91226debddb9c5389e3d2`,
matching the generated file. The version gate then ran the router with
`-B -P -m modelrouter --version`, recorded exit 0 and parsed exactly `0.22.2`.

### Refusal command

The `extract` entry in `cases.json` supplied this row argv.

```text
-P -m modelrouter tier explain --tier extract-cheap --role extract --data-class synthetic --shape agent --sandbox read-only --pinned-runner codex --pinned-model gpt-6-luna --pinned-effort low --receipt {S}/{id}_route_extract.json --artifact-root {S}
```

The NUL-separated `refusal_extract.argv` substitutes the attempt's
`gitroot` directory for `{S}` and `refusal_extract` for `{id}`. An empty
`.git` directory in that artifact root triggers the refusal. The expanded
invocation from `commands.trace` follows, with shell line breaks for readability.

```bash
bwrap --ro-bind / / \
  --tmpfs /home/dev/.config/ai-keys --tmpfs /home/dev/.codex \
  --tmpfs /home/dev/.claude/projects --tmpfs /home/dev/projects --tmpfs /mnt/nas \
  --bind /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1 \
    /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1 \
  --ro-bind /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1/mrconf /home/dev/.config/modelrouter \
  --dev /dev --proc /proc --unshare-net --unshare-pid \
  --chdir /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1 -- \
  env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/home/dev/.local/bin \
    HOME=/home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1/home \
    MODELROUTER_STATE_DIR=/home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1/state \
    LOCALAI_KEY_FILE=/dev/null PYTHONDONTWRITEBYTECODE=1 \
    /home/dev/.claude/skills/local-inference/.venv/bin/python -B \
    -P -m modelrouter tier explain --tier extract-cheap --role extract \
    --data-class synthetic --shape agent --sandbox read-only --pinned-runner codex \
    --pinned-model gpt-6-luna --pinned-effort low \
    --receipt /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1/gitroot/refusal_extract_route_extract.json \
    --artifact-root /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1/gitroot
```

The headed transcripts record the working directory, source HEAD, interpreter,
command, streams and exit.

| Transcript | SHA-256 |
| --- | --- |
| `capture1/isolation.transcript` | `7adb886797e9f31dee2434b3d6685cc37269f029de00eb3684cad71687a5d69b` |
| `capture1/version.transcript` | `5f26994544968768fc91757f026e846119f9ac7797f10e398a1f08cc35804de7` |
| `capture1/refusal_extract.transcript` | `52d9a4ed99d8aec515ed4518da6e46e772159c7186313e8c46717198f1e908a9` |

### Frozen files and refusal qualification

| Shipped file | Bytes | SHA-256 from `capture1/SHA256SUMS` | Source |
| --- | ---: | --- | --- |
| `refusal_extract_0.22.2.json` | 1917 | `d60c9836bf840b5e6137c821bfd24afe033696047845603f260f1ad8eae468cf` | `refusal_extract.stdout` |
| `refusal_extract_0.22.2.exit` | 2 | `53c234e5e8472b6ac51c1ae1cab3fe06fad053beb8ebfd8977b010655bfdd3c3` | `refusal_extract.exit` |
| `refusal_extract_0.22.2.stderr` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | `refusal_extract.stderr` |

The process exited 2. Its stdout is one JSON object whose envelope and embedded
receipt have the respective sorted key sets listed in [Observed JSON fields](#observed-json-fields).
The envelope has integer `schema_version` 1, `outcome` `config`, `error.code`
`git-directory` and `receipt_path` null. Although the router wrote no disk receipt,
the envelope advertises the embedded receipt's digest in `receipt_sha256` as
`5e68a63a85fbc9d3d82af4962159c99e35bceafb7216ee6559078cb4ead49eea`.
The schema-version-2 receipt records `failure_stage` `pre-chain`. Its `approvals`
object has `present=false`, `usable=false`, `sha256=null`, `reason=null` and
`source="trusted-path"`. The isolation pre-check listed the throwaway
`remote-approvals.toml` in the bound approvals directory, so the evidence places
the git-directory refusal before the router recorded approvals.

D-C153-P8 records existing wrapper behavior. After validating the envelope,
`tier_route.py:337–354` maps any nonzero router exit to `refused` regardless
of the envelope's `outcome`.

## 1.15.3 capture of the producer rows

These five commands ran in order under the same `capture1` isolation, interpreter
and environment as the refusal above. Each exited 0. The expanded router arguments
come from `commands.trace` and the three NUL-separated explain `.argv` files.

```bash
/home/dev/.claude/skills/local-inference/.venv/bin/python -B -P -m modelrouter tier explain --tier synthesise-mid --role plan-excluded --data-class synthetic --shape agent --sandbox read-only --effort high --harness --exclude-runner codex --pinned-runner claude --pinned-model claude-sonnet-5-5 --pinned-effort high \
  --receipt /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1/artifacts/plan_excluded_route_plan-excluded.json \
  --artifact-root /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1/artifacts

/home/dev/.claude/skills/local-inference/.venv/bin/python -B -P -m modelrouter cooldown set codex/gpt-6.2-sol --for 1800

/home/dev/.claude/skills/local-inference/.venv/bin/python -B -P -m modelrouter tier explain --tier synthesise-mid --role plan-helper --data-class synthetic --shape agent --sandbox read-only --effort high --exclude-runner claude --pinned-runner codex --pinned-model gpt-6.2-sol --pinned-effort high \
  --receipt /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1/artifacts/plan_helper_route_plan-helper.json \
  --artifact-root /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1/artifacts

/home/dev/.claude/skills/local-inference/.venv/bin/python -B -P -m modelrouter cooldown set claude/claude-fable-5-2 --for 1800

/home/dev/.claude/skills/local-inference/.venv/bin/python -B -P -m modelrouter tier explain --tier design-frontier --role plan-drafter --data-class synthetic --shape agent --sandbox read-only --harness --harness-only --exclude-runner codex --pinned-runner claude --pinned-model claude-fable-5-2 --pinned-effort high \
  --receipt /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1/artifacts/plan_drafter_route_plan-drafter.json \
  --artifact-root /home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-04_cycles_1_15_3_issues_59_61_implementation_plan_execution/capture1/artifacts
```

Each transcript records the capture HEAD `131110859a3849aabd402cf26adadbfdb190e56e`.

| Transcript | SHA-256 |
| --- | --- |
| `capture1/plan_excluded.transcript` | `1f719c00c79421e2501733690b1d9dc66b03004978b2c02a28cef44a35dcc258` |
| `capture1/cooldown_helper.transcript` | `9a144e601fce3152fe204e3fb9991914c07ff527001163895e06d1c4a918c90d` |
| `capture1/plan_helper.transcript` | `517b59d7fbdf8fa82a904788701f2a4196363fbf691d92cf474292a10a681760` |
| `capture1/cooldown_drafter.transcript` | `974755b937abe692f88e4967965c521171f5d115c0e4dfdab06b3b108b11526c` |
| `capture1/plan_drafter.transcript` | `ae409680ed8b68b40931dd2c9b8e09e8edcb8bbe6f2a60c523ceaf7dcbdc8e46` |

### Frozen files and producer qualification

| Shipped file | Bytes | SHA-256 from `capture1/SHA256SUMS` | Source |
| --- | ---: | --- | --- |
| `plan_excluded_0.22.2.json` | 4480 | `4f5969cd61594dab9c9d0f4b893d50ba541ac1130e55c93708d10e6331300cbf` | `plan_excluded.stdout` |
| `plan_excluded_0.22.2.exit` | 2 | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` | `plan_excluded.exit` |
| `plan_excluded_0.22.2.stderr` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | `plan_excluded.stderr` |
| `capture_route_plan-excluded_0.22.2.json` | 3707 | `d61df5a2fd5d065d9c667a6ba6e2d6a73c9dff7a4fd1dd8f42faba7675215536` | `artifacts/plan_excluded_route_plan-excluded.json` |
| `plan_helper_0.22.2.json` | 4407 | `ece133601812998356efc8de28846a248fa01796cf8899546b0e620f88692ee6` | `plan_helper.stdout` |
| `plan_helper_0.22.2.exit` | 2 | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` | `plan_helper.exit` |
| `plan_helper_0.22.2.stderr` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | `plan_helper.stderr` |
| `capture_route_plan-helper_0.22.2.json` | 3749 | `e4945a8267df9c0e832831748d9b3cd02b41b2046dcb69cc0051a5d31c671804` | `artifacts/plan_helper_route_plan-helper.json` |
| `plan_drafter_0.22.2.json` | 5144 | `86601711dc1c155f6449d3dd21783e8e755056e7c2316c842776b31cd1ee6c15` | `plan_drafter.stdout` |
| `plan_drafter_0.22.2.exit` | 2 | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` | `plan_drafter.exit` |
| `plan_drafter_0.22.2.stderr` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | `plan_drafter.stderr` |
| `capture_route_plan-drafter_0.22.2.json` | 4316 | `5d46a6614ba817efbca1b2c7fd33d471ac81d2d6797880b496933ced64fd59e4` | `artifacts/plan_drafter_route_plan-drafter.json` |
| `remote-approvals_throwaway_0.22.2.toml` | 679 | `17aa0f91195903e15f677d8f2d624e0bdaa45765a8f91226debddb9c5389e3d2` | `mrconf/remote-approvals.toml` |

All three envelopes report `outcome="explained"`. Each receipt records its row
as `role` and `modelrouter_version="0.22.2"`. For each row, the raw disk receipt
SHA-256 in the table equals the envelope's `receipt_sha256`. The parsed disk
receipt equals the embedded receipt.

All three receipts record `approvals.present=true`, `usable=true`, `reason=null`
and `source="trusted-path"`. Their `approvals.sha256` equals the shipped
throwaway file's digest in the table. For D-C153-P2, its five entries cover the
remote agent destinations of the packaged `synthesise-mid` and `design-frontier`
chains. Each approves only `synthetic`, with `approved_by="throwaway"` and
`approved_on=2026-12-04`.

### Observed producer fields

Both cases use the real preflight's saved `route_status.json`. For each row,
`producer_attempt` in `fixtures/route/corpus.py` replays the shipped
`<name>_0.22.2.json` as `stdout_file` (with underscores in the name) and
`capture_route_<row>_0.22.2.json` as `receipt_file`. It checks these wrapper line fields.

| Corpus case | Row | Expected verdict | Expected `would=` field |
| --- | --- | --- | --- |
| `R-HELPER-OFF` | `plan-excluded` | `agree` | `would=claude/claude-sonnet-5-5/high` |
| `R-PRODUCER` | `plan-helper` | `none` | `would=-` |
| `R-PRODUCER` | `plan-drafter` | `differ` | `would=claude/claude-opus-5-5/high` |

#### `plan-excluded`

| Receipt field | Captured value |
| --- | --- |
| `skips` | `[{"destination": "codex/gpt-6.2-sol", "detail": null, "index": 0, "reason": "availability: runner excluded", "until": null}, {"destination": "localai/gemma", "detail": null, "index": 2, "reason": "constraint: shape", "until": null}]` |
| `selected` | `{"destination": "claude/claude-sonnet-5-5", "effort": "high", "index": 1, "launch": "harness", "model": "claude-sonnet-5-5"}` |
| `shadow` | `{"agrees": true, "differs": [], "pinned": {"effort": "high", "model": "claude-sonnet-5-5", "runner": "claude"}, "would_select": {"destination": "claude/claude-sonnet-5-5", "effort": "high", "index": 1, "launch": "harness", "model": "claude-sonnet-5-5"}}` |
| `cooldown_events` | `[]` |

#### `plan-helper`

| Receipt field | Captured value |
| --- | --- |
| `skips` | `[{"destination": "codex/gpt-6.2-sol", "detail": null, "index": 0, "reason": "availability: not installed", "until": null}, {"destination": "claude/claude-sonnet-5-5", "detail": null, "index": 1, "reason": "availability: runner excluded", "until": null}, {"destination": "localai/gemma", "detail": null, "index": 2, "reason": "constraint: shape", "until": null}]` |
| `selected` | `null` |
| `shadow` | `{"agrees": false, "differs": ["runner", "model", "effort"], "pinned": {"effort": "high", "model": "gpt-6.2-sol", "runner": "codex"}, "would_select": null}` |
| `cooldown_events` | `[]` |

#### `plan-drafter`

| Receipt field | Captured value |
| --- | --- |
| `skips` | `[{"destination": "claude/claude-fable-5-2", "detail": null, "index": 0, "reason": "cooldown: active", "until": 1796418178.7017236}, {"destination": "codex/gpt-6.2-astra", "detail": null, "index": 1, "reason": "availability: runner excluded", "until": null}]` |
| `selected` | `{"destination": "claude/claude-opus-5-5", "effort": "high", "index": 2, "launch": "harness", "model": "claude-opus-5-5"}` |
| `shadow` | `{"agrees": false, "differs": ["model"], "pinned": {"effort": "high", "model": "claude-fable-5-2", "runner": "claude"}, "would_select": {"destination": "claude/claude-opus-5-5", "effort": "high", "index": 2, "launch": "harness", "model": "claude-opus-5-5"}}` |
| `cooldown_events` | `[{"action": "hit", "destination": "claude/claude-fable-5-2", "reason": "manual", "source": "manual", "until": 1796418178.7017236}]` |

The Sol cooldown was set before `plan-helper`, but the capture masked Codex
(D-MR22-P6). This row exercises an availability skip on the Sol CLI destination.
It cannot exercise a Sol cooldown skip. Both selections are null. For
`plan-drafter`, the Fable cooldown produced a hit and the Opus harness fallback
was selected. That row exercises a non-CLI fallback rather than an empty selection.

## #65 capture of modelrouter 0.23.0 tier rows (T1, T2)

The supervisor captured T1 and T2 on 2026-12-05 at 20:26 UTC under the #65
implementation set. The attempt directory, called `$A` below, was
`/home/dev/projects/cycle-skills-scratch/implementation-cycle/2026-12-05_cycles_issue65_research_via_modelrouter_run_implementation_plan_execution/capture_t`.
`$A/HEAD` records source commit `21c14883733a3d4f0e7e50e0eac923fdc3e51c3b`.
The kit was `scripts/runcapture/capture_run.sh` at that commit. Its SHA-256
`82772ce0eba55cf2e4493abbf16ab2025007a9f4a08eb7edb93273501d455be3`
matches `kit_sha256` in all four headed transcripts. The driver,
`capture_t_cmd.sh`, has SHA-256
`c7289748b07e3fc544d16cf06f050fe69ac0883e5c0e2c365d6772f79c30446f`.
The run log, `capture_t_run.txt`, has SHA-256
`d260a3532c7ce4f0d831ec4bec0b5fd69b37a3b4c724a912680ce0b44350948d`
and records `2026-12-05T20:26:42Z`.

### Tier isolation

Both rows ran in tier mode under the 1.15.3 isolation. The sandbox mounted
`/` read-only, with tmpfs at `/home/dev/.config/ai-keys`, `/home/dev/.codex`,
`/home/dev/.claude/projects`, `/home/dev/projects` and `/mnt/nas`. It
bind-mounted `$A` at the same path and read-only bound `$A/tier` over
`/home/dev/.config/modelrouter`. It mounted `/dev` and `/proc` with
`--dev` and `--proc` and unshared the network and PID namespaces with
`--unshare-net` and `--unshare-pid`. The clean environment used `env -i`
with `PATH`, `HOME=$A/home`, `MODELROUTER_STATE_DIR=$A/state`,
`LOCALAI_KEY_FILE=/dev/null` and `PYTHONDONTWRITEBYTECODE=1`.

Each isolation pre-check exited 0. Its `isolation.stdout` listed exactly one
bound entry, `remote-approvals.toml`, and reported PID 1 as `bwrap`. The
in-sandbox SHA-256 matched the creation digest
`718170860dcfe09b90e2c0704e883f5ccb8231e30e03240fbb195af0d08ecc92`.
The `approvals.before` and `approvals.after` files for both rows recorded
that same digest, including before T1 and after T2.

For D-RR-P8, the 679-byte `$A/tier/remote-approvals.toml` was created
solely for this capture, separate from the approver's real tier approvals
file. Its five rows approve only `synthetic`, with `approved_by = "throwaway"`
and `approved_on = 2026-12-05`.

- `claude/claude-fable-5-2`
- `claude/claude-opus-5-5`
- `claude/claude-sonnet-5-5`
- `codex/gpt-6.2-astra`
- `codex/gpt-6.2-sol`

Neither capture contains a real approvals digest.

### Version and plain explain

The NUL-separated `router.argv` files record the following invocations.

```bash
/home/dev/.claude/skills/local-inference/.venv/bin/python -B -P -m modelrouter --version
/home/dev/.claude/skills/local-inference/.venv/bin/python -B -P -m modelrouter tier explain --tier extract-cheap --data-class synthetic
```

T1 wrote `0.23.0` followed by LF to stdout, left stderr empty and exited 0.
The capture driver (`capture_t_cmd.sh`, lines 13–15) used `/usr/bin/python3.14`
to apply the same regex as the production parser at `tier_route.py:243-245`,
stripping whitespace and then matching
`(modelrouter )?X.Y.Z` to yield exactly `0.23.0`.

T2 used the same plain `tier explain` arguments as the 0.22.2 capture.
It exited 0 with empty stderr and one JSON object on stdout with
`outcome` set to `explained`. The retained `router.stdout`,
`router.stderr` and `router.exit` files preserve those bytes. The embedded
receipt contains this `approvals` object.

```json
{"present": true, "sha256": "718170860dcfe09b90e2c0704e883f5ccb8231e30e03240fbb195af0d08ecc92", "usable": true, "reason": null, "source": "trusted-path"}
```

The observed case was the digest case, with `approvals.present=true` and
`approvals.sha256` equal to the tier throwaway file's SHA-256. The null case
would have `present=false` and `sha256=null`.

T2 selected nothing. Both the top-level and receipt `selected` fields were
`null`, and the outcome was `explained`. The `extract-cheap` chain was
`codex/gpt-6-luna`, `claude/claude-haiku-5-5`, then `localai/gemma`. The receipt
records `constraint: remote not approved` with detail `destination not listed`
for Luna and Haiku, and `constraint: shape` for Gemma. The shadow `would_select`
destination was `claude/claude-haiku-5-5`.

The tier throwaway file lists the same five destinations as the 1.15.3
throwaway file, all outside this chain, so both remote approval constraints
were `refused`. The 0.22.2 plain explain ran against the approver's file and
recorded both remote approval constraints as `applied`.

`receipt.policy` identifies the packaged policy.

```json
{"source": "packaged", "sha256": "cea8ba46adab8ca2ebfc24018ab5486ec315f704db52e0939baadf7b2cdc18de", "schema_version": 1}
```

`receipt.store.state_dir_sha256` is
`cadab0f3951bd726e09a86a9e469f1daa04a0ff70d1d3805259994362e19cfed`.
It hashes only the UTF-8 path of the attempt's own state directory,
`$A/state`, using the expanded value of `$A`.

Neither router call contacted a model. The router capture ran only T1, T2
and the two isolation pre-checks.

### Transcripts and frozen files

| Transcript relative to `$A` | SHA-256 |
| --- | --- |
| `artifacts/rows/T1/router.transcript` | `bdae50fed3459d5c0aa8d07c0ec08f5ada2c9d450f17910e13b83e36db92f464` |
| `artifacts/rows/T1/isolation.transcript` | `92d16755cb0c32ccf3cf36262928db63f02bf4d4efa8dfa48d63098e7e7161a7` |
| `artifacts/rows/T2/router.transcript` | `3a85233b12c1a4b2692a023a82b0026d4e207fda97e1ac0d405ec9923df5c93f` |
| `artifacts/rows/T2/isolation.transcript` | `50698c4d11af86ec43f960c5fc7eb2bb3a06fd86a583081547e9bc310786fd10` |

| Frozen file relative to `$A` | Bytes | SHA-256 from `$A/SHA256SUMS` |
| --- | ---: | --- |
| `artifacts/rows/T1/router.argv` | 89 | `eb4d1afc0d3b491aa32f0eec80b2e32af901dad74e664ea3827297c85efd3136` |
| `artifacts/rows/T1/router.stdout` | 7 | `d1994e4942b06ec398ed7d9fa91ecce4079cd3f85ffe9e04588866291263149c` |
| `artifacts/rows/T1/router.stderr` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `artifacts/rows/T1/router.exit` | 2 | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` |
| `artifacts/rows/T1/router.transcript` | 778 | `bdae50fed3459d5c0aa8d07c0ec08f5ada2c9d450f17910e13b83e36db92f464` |
| `artifacts/rows/T1/isolation.transcript` | 2824 | `92d16755cb0c32ccf3cf36262928db63f02bf4d4efa8dfa48d63098e7e7161a7` |
| `artifacts/rows/T2/router.argv` | 136 | `771380910c37ed96cc382309479b866bb1e47bd1a8a83be7d47fbf5ccc5c33e2` |
| `artifacts/rows/T2/router.stdout` | 4568 | `d521033fe364454875bf137b0daae69c1954c30bc35cd39af5fed92533e9773b` |
| `artifacts/rows/T2/router.stderr` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `artifacts/rows/T2/router.exit` | 2 | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` |
| `artifacts/rows/T2/router.transcript` | 5386 | `3a85233b12c1a4b2692a023a82b0026d4e207fda97e1ac0d405ec9923df5c93f` |
| `artifacts/rows/T2/isolation.transcript` | 2824 | `50698c4d11af86ec43f960c5fc7eb2bb3a06fd86a583081547e9bc310786fd10` |
| `tier/remote-approvals.toml` | 679 | `718170860dcfe09b90e2c0704e883f5ccb8231e30e03240fbb195af0d08ecc92` |
| `HEAD` | 41 | `8166948b84c1b0d46e2bca25badb66c8d54f88d51dd07a11165769215dcc13b8` |

`$A/SHA256SUMS` has 41 entries and SHA-256
`4100c37a0b0c182e855450ee601314e842cd5918fba45f214aadb8bd32016877`.
The 27 entries outside the table are the kit's per-row snapshots
(`approvals.before/after`, `attempt.before/after`, `state.before/after`,
`isolation.argv/exit/pidns/stderr/stdout` and `router.pidns` for each row) plus
`tier.sha256`, `explicit.sha256` and `explicit/run-approvals.toml`, with the
explicit-run files reserved for the later explicit-run bind and their digest
deliberately omitted from this tier record.

Item 2A of the #65 plan ships fixtures derived from these files and replays them.

### Shipped tier fixtures and replay (2A)

| Shipped fixture | Source relative to `$A` | Bytes | SHA-256 |
|---|---|---:|---|
| `version_0.23.0.txt` | `artifacts/rows/T1/router.stdout` | 7 | `d1994e4942b06ec398ed7d9fa91ecce4079cd3f85ffe9e04588866291263149c` |
| `version_0.23.0.stderr` | `artifacts/rows/T1/router.stderr` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `version_0.23.0.exit` | `artifacts/rows/T1/router.exit` | 2 | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` |
| `explain_0.23.0.json` | `artifacts/rows/T2/router.stdout` | 4568 | `d521033fe364454875bf137b0daae69c1954c30bc35cd39af5fed92533e9773b` |
| `explain_0.23.0.stderr` | `artifacts/rows/T2/router.stderr` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `explain_0.23.0.exit` | `artifacts/rows/T2/router.exit` | 2 | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` |
| `remote-approvals_throwaway_0.23.0.toml` | `tier/remote-approvals.toml` | 679 | `718170860dcfe09b90e2c0704e883f5ccb8231e30e03240fbb195af0d08ecc92` |

`R-REAL-UNLISTED-0230` replays `version_0.23.0.txt`, with `explain_0.23.0.json` available as the explain answer, and
requires `status/unavailable` after the version call alone: from cycles 2.0.2, 0.23.0 is not in `ROUTER_VALIDATED`.
In cycles 2.2.0, a router floor plus exact tier exceptions replaced `ROUTER_VALIDATED`.
Version 0.23.0 falls below both the 2.2.0 floor of 0.24.1 and the current floor of 0.25.0,
and the tier exceptions are exactly 0.22.1 and 0.22.2.
Through 2.0.1 the same files were replayed as the accepting case `R-REAL-PREFLIGHT-0230`.

`R-REAL-APPROVALS-0230` requires the receipt's `approvals.sha256` to equal the
SHA-256 of `remote-approvals_throwaway_0.23.0.toml` when `present=true`.
When `present=false`, the digest must be null. The capture recorded
`present=true` and digest
`718170860dcfe09b90e2c0704e883f5ccb8231e30e03240fbb195af0d08ecc92`.
No other approvals fingerprint ships in a tier fixture. The explicit-run rule
`X-APPROVALS-DIGEST` does not read tier fixtures (DS5.3).

2026-12-19: The cycles router floor is 0.26.0. The explicit and research stub routers
now default to `modelrouter 0.26.0`.
