#!/usr/bin/env bash
# Synthetic fixtures; local throwaway Git repositories under the temp dir only; no model calls or network.
set -euo pipefail
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
T=$(mktemp -d "${CYCLE_CORPUS_TMP:-${TMPDIR:-/tmp}}/ckc.XXXXXX")
punct_dir=''
trap 'rm -rf -- "$T" "$punct_dir"' EXIT
export CYCLE_SCRATCH_ROOT="$T"
export CYCLE_CHECKPOINT_REGISTRY="$T/registry"
export CLAUDE_CODE_SESSION_ID=fixture-session
S="$T/plan-cycle/fixture"
mkdir -p "$S" "$T/root" "$T/wt" "$T/root/wt"
printf 'synthetic profile\n' > "$T/root/profile.md"
printf 'frozen inputs\n' > "$S/commission.md"
hash=$(sha256sum < "$T/root/profile.md"); hash=${hash%% *}
CP="$HERE/checkpoint.sh"
GUARD="$HERE/hooks/precompact_guard.sh"
INJECT="$HERE/hooks/sessionstart_reinject.sh"
"${CYCLE_PYTHON:-python3}" -B "$HERE/fixtures/bounded_budget_corpus.py" "$HERE" "$T"
count=0; max_hook_us=0
bad() { printf 'FAIL %s\n' "$1"; exit 1; }
ok() { count=$((count + 1)); }
make_state() {
  cat > "$S/state.md" <<EOF
## RESUME
Cycle: plan-cycle
Identity: fixture
Root: $T/root
Profile: @R/profile.md $hash
Pins: supervisor=claude-opus-5/high expected_CLAUDE_EFFORT=high
Workers: primary=astra/high draft=opus/high design=fable/high helper=sol/low,medium policy=auto
Cursor: round=1 attempt=1 item=none stage=launched
Monitors: monitor1=@S/round1a1_exit:codex
Worktrees: @R/wt#0123456789012345678901234567890123456789
Obligations: canonical @R/profile.md unchanged; retain worker until exit
Rulings: D-example-1 addenda=none open=none
Read: @S/commission.md
Skip: raw-logs captures filed-reviews
Next: check monitor1 then exit then gate
## LEDGER
launched monitor1
EOF
}
run_result() {
  local want="$1" prefix="$2" label="$3"; shift 3
  local rc=0
  out=$("$@" 2> "$T/stderr") || rc=$?
  [[ "$rc" == "$want" && "$out" == "$prefix"* && "$out" != *$'\n'* && ${#out} -le 160 ]] || bad "$label (exit=$rc output=$out)"
  ok
}
query_result() {
  local want="$1" expected="$2" verb="$3" rc=0
  shift 3
  "$CP" "$verb" "$@" > "$T/query.out" 2> "$T/stderr" || rc=$?
  [[ "$rc" == "$want" ]] || bad "$verb $*: exit $rc"
  if (( want == 0 )); then
    cmp -s "$T/query.out" <(printf '%s\n' "$expected") && [[ ! -s "$T/stderr" ]] || bad "$verb $*: output"
  else
    [[ ! -s "$T/query.out" && $(wc -l < "$T/stderr") == 1 && $(wc -c < "$T/stderr") -le 161 ]] &&
      grep -qx "FAIL $verb: .\+" "$T/stderr" || bad "$verb $*: diagnostic"
  fi
  ok
}
status_result() {
  local want="$1" prefix="$2" label="$3" rc=0 body
  out=$("$CP" status "$S" 2> "$T/stderr") || rc=$?
  body=$(sed -n '/^## RESUME$/,/^## /p' "$S/state.md"); body=${body%$'\n## LEDGER'}
  [[ "$rc" == "$want" && "$out" == "$prefix"* && "${out#*$'\n'}" == "$body" ]] || bad "$label"
  ok
}
hook() {
  local script="$1" event="$2" want="$3" expected="$4" rc=0 start end elapsed
  start=${EPOCHREALTIME/./}
  out=$(printf '%s' "$event" | "$script" 2> "$T/stderr") || rc=$?
  end=${EPOCHREALTIME/./}; elapsed=$((end - start))
  (( elapsed <= max_hook_us )) || max_hook_us=$elapsed
  (( elapsed < 1000000 )) || bad 'hook exceeded 1 s'
  [[ "$rc" == "$want" ]] || bad "hook exit expected $want got $rc"
  case "$expected" in
    silent) [[ -z "$out" ]] || bad 'hook leaked stdout'
      [[ "$want" != 0 || ! -s "$T/stderr" ]] || bad 'fail-open hook leaked stderr' ;;
    inject) [[ "$out" == *'## RESUME'* && "$out" == *'Skill tool'* && "$out" == *'$CLAUDE_EFFORT'* ]] || bad 'missing re-entry context' ;;
    stale) [[ "$out" == *', STALE)'* && "$out" == *'Next: check all tasks'* && "$out" != *'Next: check monitor1'* ]] || bad 'current stale RESUME not injected' ;;
  esac
  ok
}
manual='{"session_id":"fixture-session","hook_event_name":"PreCompact","trigger":"manual","custom_instructions":null}'
auto='{"session_id":"fixture-session","hook_event_name":"PreCompact","trigger":"auto","custom_instructions":null}'
compact='{"session_id":"fixture-session","hook_event_name":"SessionStart","source":"compact"}'
(
  S="$T/hooks/plan-cycle/fixture"
  mkdir -p "$S"
  cp "$T/plan-cycle/fixture/commission.md" "$S/"
  make_state
  export CYCLE_CHECKPOINT_REGISTRY="$T/hooks/registry" CLAUDE_CONFIG_DIR="$T/hooks/config"
  "${CYCLE_PYTHON:-python3}" -B "$HERE/fixtures/compaction_hooks.py" "$HERE" "$S"
)
make_state
cp "$S/state.md" "$T/query-before"
query_result 0 'round=1 attempt=1 item=none stage=launched' get "$S" Cursor
query_result 0 'launched monitor1' last "$S" 'launched '
query_result 1 '' get "$S" Cur
query_result 1 '' get "$S" ''
query_result 1 '' last "$S" 'Cursor: '
query_result 1 '' last "$S" ''
query_result 1 '' get "$T/missing" Cursor
query_result 1 '' last "$T/missing" 'launched '
query_result 1 '' get "$T/root" Cursor
query_result 1 '' last "$T/root" 'launched '
cmp -s "$S/state.md" "$T/query-before" && [[ ! -e "$CYCLE_CHECKPOINT_REGISTRY" ]] || bad 'queries changed state or registered a pointer'
ok
printf '%s\n' 'fact.[1] older' 'fact.[1] newest' 'factX1 decoy' 'prefix fact.[1] suffix' >> "$S/state.md"
query_result 0 'fact.[1] newest' last "$S" 'fact.[1]'
sed -i '1i preamble only' "$S/state.md"
query_result 1 '' last "$S" 'preamble'
# A field query needs only the block, even when its evidence is unavailable.
sed -i 's|@R/profile.md|@R/missing.md|g' "$S/state.md"
query_result 0 fixture get "$S" Identity
sed -i 's/^Skip: /Skip /' "$S/state.md"
query_result 1 '' get "$S" Cursor
printf '## LEDGER\nCursor: stray\n' > "$S/state.md"
query_result 1 '' get "$S" Cursor
make_state
# The reason names a token of 150 bytes, so the line is cut at 160 bytes.
printf -v long '/%0147d//' 0
sed -i "s|^Read: .*|Read: $long|" "$S/state.md"
query_result 1 '' get "$S" Cursor
[[ $(wc -c < "$T/stderr") == 161 ]] && grep -q '^FAIL get: Read: path token /000' "$T/stderr" || bad 'long reason: cut'
ok
make_state
original=$(cat "$S/state.md")
run_result 0 CHECKPOINT 'valid pending exit and worktree' "$CP" write "$S"
file="$S/checkpoint1.md"
[[ -f "$file" && "$(cat "$CYCLE_CHECKPOINT_REGISTRY/fixture-session.path")" == "$file" ]] || bad 'absolute pointer'
[[ "$(head -n -1 "$S/state.md")" == "$original" && "$(tail -n 1 "$S/state.md")" == "$out "* ]] || bad 'state.md changes by exactly one appended line'
[[ "$(wc -l < "$file")" == 20 ]] || bad 'snapshot line count'
stamped_hash=$(sha256sum < "$file"); stamped_hash=${stamped_hash%% *}
[[ "$out" == "CHECKPOINT 1 $stamped_hash checkpoint1.md" ]] || bad 'snapshot hash/result'
ok
status_result 0 CURRENT 'status current'
hook "$GUARD" "$manual" 0 silent
hook "$INJECT" "$compact" 0 inject
printf 'CHECKPOINT ledger-only change\n' >> "$S/state.md"
hook "$GUARD" "$manual" 0 silent
printf '%s\n' "${original/check monitor1/check all tasks}" > "$S/state.md"
hook "$GUARD" "$manual" 2 silent
[[ "$(cat "$T/stderr")" == 'checkpoint stale — run /cycle-checkpoint first' ]] || bad 'stale reason'
ok
hook "$GUARD" "$auto" 0 silent
hook "$INJECT" "$compact" 0 stale
status_result 1 'FAIL checkpoint stale' 'stale status'
query_result 0 'check all tasks then exit then gate' get "$S" Next
run_result 0 'CHECKPOINT 2 ' 'immutable increment' "$CP" write "$S"
[[ "$(sha256sum < "$file")" == "$stamped_hash  -" ]] || bad 'old checkpoint changed'
ok
hook "$GUARD" "$manual" 0 silent

make_state
printf '%s\n' "${original/Next: /Missing: }" > "$S/state.md"
run_result 1 'FAIL Next: required key missing' 'missing heading' "$CP" write "$S"
printf '%s\n' "${original/Next: /Read: }" > "$S/state.md"
run_result 1 'FAIL Read: duplicate key' 'duplicate heading' "$CP" write "$S"
printf '%s\n' "${original/check monitor1/\{\{unfilled\}\}}" > "$S/state.md"
run_result 1 FAIL 'placeholder' "$CP" write "$S"
printf -v long '%161s' x
printf '%s\n' "${original/check monitor1/$long}" > "$S/state.md"
run_result 1 FAIL 'line over cap' "$CP" write "$S"
hook "$GUARD" "$manual" 2 silent
[[ "$(cat "$T/stderr")" == 'RESUME unreadable (caps) — run checkpoint.sh resume-set with a valid block, then /cycle-checkpoint' ]] || bad 'unreadable reason'
ok
hook "$INJECT" "$compact" 0 inject
[[ "$out" == *'STALE snapshot fallback:'* && "$out" == *'# cycle-checkpoint v1'* ]] || bad 'unreadable snapshot fallback'
ok
printf '%s\n' "${original/Next: /Extra: x$'\n'Next: }" > "$S/state.md"
run_result 1 FAIL 'block over cap' "$CP" write "$S"
printf '%s\n' "${original/@S\/commission.md/@S\/missing.md}" > "$S/state.md"
run_result 1 FAIL 'missing reread path' "$CP" write "$S"
printf '%s\n' "${original/@S\/round1a1_exit/@S\/missing\/exit}" > "$S/state.md"
run_result 1 FAIL 'missing exit parent' "$CP" write "$S"
printf '%s\n' "${original/expected_CLAUDE_EFFORT=high/expected_CLAUDE_EFFORT=max}" > "$S/state.md"
run_result 1 'FAIL Pins: tier mismatch' 'inconsistent pin' "$CP" write "$S"
printf '%s\n' "${original/claude-opus-5\/high expected_CLAUDE_EFFORT=high/claude-opus-5-6\/medium expected_CLAUDE_EFFORT=medium}" > "$S/state.md"
grep -q '/medium expected_CLAUDE_EFFORT=medium' "$S/state.md" || bad 'medium pin fixture'
run_result 0 CHECKPOINT 'medium pin' "$CP" write "$S"
query_result 0 'supervisor=claude-opus-5-6/medium expected_CLAUDE_EFFORT=medium' get "$S" Pins
printf '%s\n' "${original/claude-opus-5\/high expected_CLAUDE_EFFORT=high/claude-opus-5-6\/low expected_CLAUDE_EFFORT=low}" > "$S/state.md"
run_result 1 'FAIL Pins: expected supervisor=model/tier' 'low pin' "$CP" write "$S"
printf '%s\n' "${original/stage=launched/stage=CHECKPOINT}" > "$S/state.md"
run_result 1 FAIL 'invented stage' "$CP" write "$S"
printf '%s\n' "${original/Monitors: monitor1=@S\/round1a1_exit:codex/Monitors: none}" > "$S/state.md"
run_result 1 FAIL 'launched without Monitor' "$CP" write "$S"
printf '%s\n' "${original/@S\/commission.md/@S\/commission.md @S\/commission.md @S\/commission.md @S\/commission.md @S\/commission.md @S\/commission.md}" > "$S/state.md"
run_result 1 'FAIL Read: 6 tokens' 'six rereads' "$CP" write "$S"
for track in quick standard full; do
  printf '%s\n' "${original/Workers: /Workers: track=$track }" > "$S/state.md"
  run_result 0 CHECKPOINT "valid track $track" "$CP" write "$S"
  query_result 0 "$track" get "$S" track
done
for tokens in 'track=fast' 'track=full track=full'; do
  printf '%s\n' "${original/Workers: /Workers: $tokens }" > "$S/state.md"
  run_result 1 'FAIL Workers:' "invalid Workers tokens $tokens" "$CP" write "$S"
done
printf '%s\n' "$original" > "$S/state.md"
query_result 0 full get "$S" track
# Required-key contract: eleven-line minimal block plus a permitted extra key.
minimal=$(printf '%s\n' "$original" | sed '/^Workers:/d; /^Worktrees:/d; /^Obligations:/d; /^Rulings:/d')
printf '%s\n' "$minimal" > "$S/state.md"
run_result 0 CHECKPOINT 'required keys only' "$CP" write "$S"
query_result 0 full get "$S" track
hook "$INJECT" "$compact" 0 inject
printf '%s\n' "${minimal/Next: /Notes: retained detail$'\n'Next: }" > "$S/state.md"
run_result 0 CHECKPOINT 'extra keyed line' "$CP" write "$S"
# Required keys need not use the example's ordering.
{ printf '%s\n' "$minimal" | sed '/^Cycle:/d; /^## LEDGER/,$d'; printf 'Cycle: plan-cycle\n## LEDGER\n'; } > "$S/state.md"
run_result 0 CHECKPOINT 'required key at block end' "$CP" write "$S"
hook "$INJECT" "$compact" 0 inject
printf '%s\n' "${original/Read: @S\/commission.md/Read: @S/state.md}" > "$S/state.md"
run_result 1 'FAIL Read: use status for RESUME' 'whole-state reread prohibited' "$CP" write "$S"
printf '%s\n' "${original/claude-opus-5/future-supervisor}" > "$S/state.md"
run_result 0 CHECKPOINT 'supervisor model is not hard-coded' "$CP" write "$S"
printf '%s\n' "${original/0123456789012345678901234567890123456789/83a249e}" > "$S/state.md"
run_result 0 CHECKPOINT 'short worktree HEAD' "$CP" write "$S"
printf '%s\n' "${original/Next: check monitor1 then exit then gate/Next: see @S/commission.md)}" > "$S/state.md"
run_result 1 'FAIL Next: path token @S/commission.md) not found' 'prose path punctuation' "$CP" write "$S"
# A short fixed-root path keeps this case independent of the corpus root length.
punct_dir=$(mktemp -d /tmp/ckp.XXXXXX)
printf 'synthetic profile\n' > "$punct_dir/profile.md"
punct_line="Next: see $punct_dir/profile.md)"
[[ $(printf '%s' "$punct_line" | wc -c) -le 160 ]] || bad 'absolute path fixture line over cap'
ok
printf '%s\n' "${original/Next: check monitor1 then exit then gate/$punct_line}" > "$S/state.md"
run_result 1 "FAIL Next: path token $punct_dir/profile.md) not found" \
  'absolute prose path punctuation' "$CP" write "$S"
[[ "$out" == "FAIL Next: path token $punct_dir/profile.md) not found" ]] || bad 'absolute path failure text'
ok
printf '%s\n' "${original/Next: check monitor1 then exit then gate/${punct_line%)}}" > "$S/state.md"
run_result 0 CHECKPOINT 'absolute prose path without punctuation' "$CP" write "$S"
# Heading after line 64, and a block which straddles that former scan cap.
for prefix_lines in 55 70; do
  { for ((i=0; i<prefix_lines; i++)); do printf 'prefix\n'; done; printf '%s\n' "$original"; } > "$S/state.md"
  run_result 0 CHECKPOINT "RESUME after $prefix_lines lines" "$CP" write "$S"
  hook "$GUARD" "$manual" 0 silent
  hook "$INJECT" "$compact" 0 inject
done
mkdir -p "$S/logs" "$S/logs/existing-directory"
printf '%s\n' "${original/monitor1=@S\/round1a1_exit:codex/b2vtxf6b4=@S/logs/E3.log:run bm82e4oug=@S/logs/existing-directory:run}" > "$S/state.md"
run_result 0 CHECKPOINT 'two non-Codex tasks; parent-directory existence only' "$CP" write "$S"
hook "$INJECT" "$compact" 0 inject
[[ "$out" == *'b2vtxf6b4=@S/logs/E3.log:run bm82e4oug='* && "$out" == *'other kinds: their own completion contract'* ]] || bad 'non-Codex re-entry'
ok
make_state
printf 'changed profile\n' >> "$T/root/profile.md"
run_result 1 FAIL 'profile hash drift' "$CP" write "$S"
printf 'synthetic profile\n' > "$T/root/profile.md"
run_result 0 CHECKPOINT 'restore valid' "$CP" write "$S"

# JSON envelope: whitespace, nested spoof fields, quoted strings and unicode.
hook "$GUARD" $'{\n "session_id": "fixture-session", "hook_event_name": "PreCompact", "trigger": "manual",\n "extra": {"trigger":"auto"}, "custom_instructions": "quote \\" and newline \\n and \\u263a"\n}' 0 silent
hook "$INJECT" '{"session_id":"fixture\u002dsession","hook_event_name":"SessionStart","source":"compact"}' 0 inject
hook "$INJECT" '{"extra":{"session_id":"fixture-session"},"hook_event_name":"SessionStart","source":"compact"}' 0 silent
hook "$INJECT" '{"session_id":{"x":"fixture-session"},"hook_event_name":"SessionStart","source":"compact"}' 0 silent
hook "$GUARD" '{"session_id":"../fixture-session","hook_event_name":"PreCompact","trigger":"manual"}' 0 silent
hook "$INJECT" '{"session_id":"fixture-session","session_id":"another","hook_event_name":"SessionStart","source":"compact"}' 0 silent
hook "$GUARD" 'not JSON' 0 silent
hook "$INJECT" '{"session_id":"fixture-session","hook_event_name":"SessionStart","source":"startup"}' 0 silent
CLAUDE_CODE_SESSION_ID=wrong-environment hook "$INJECT" "$compact" 0 inject
hook "$INJECT" '{"session_id":"unknown","hook_event_name":"SessionStart","source":"compact"}' 0 silent
hook "$GUARD" '{"session_id":"unknown","hook_event_name":"PreCompact","trigger":"manual"}' 0 silent
run_result 0 CHECKPOINT 'missing ID still snapshots' env -u CLAUDE_CODE_SESSION_ID "$CP" write "$S"
[[ ! -e "$CYCLE_CHECKPOINT_REGISTRY/unregistered.path" ]] || bad 'invented session pointer'
ok
printf '%s\n' "${original/check monitor1/check all tasks}" > "$S/state.md"
run_result 0 CHECKPOINT 'session change explicit-set refresh' env CLAUDE_CODE_SESSION_ID=resumed "$CP" write "$S"
hook "$INJECT" '{"session_id":"resumed","hook_event_name":"SessionStart","source":"compact"}' 0 inject
hook "$GUARD" "$manual" 0 silent
hook "$INJECT" "$compact" 0 inject
[[ "$out" == *'Next: check all tasks'* && "$(cat "$CYCLE_CHECKPOINT_REGISTRY/fixture-session.path")" == "$(cat "$CYCLE_CHECKPOINT_REGISTRY/resumed.path")" ]] || bad 'old session alias did not advance'
ok

# Cleanup clears only this set, including old session aliases.
printf '/unrelated/checkpoint1.md\n' > "$CYCLE_CHECKPOINT_REGISTRY/other.path"
run_result 0 CLEARED 'clear' "$CP" clear "$S"
[[ ! -e "$CYCLE_CHECKPOINT_REGISTRY/resumed.path" && -f "$CYCLE_CHECKPOINT_REGISTRY/other.path" && -f "$file" ]] || bad 'clear scope'
ok
hook "$GUARD" "$manual" 0 silent
hook "$INJECT" "$compact" 0 silent
printf '%s\n' "$S/checkpoint999.md" > "$CYCLE_CHECKPOINT_REGISTRY/fixture-session.path"
hook "$GUARD" "$manual" 0 silent
hook "$INJECT" "$compact" 0 silent
printf '%s\n' "$file" > "$CYCLE_CHECKPOINT_REGISTRY/fixture-session.path"
mv "$S/state.md" "$S/state.saved"
hook "$GUARD" "$manual" 0 silent
hook "$INJECT" "$compact" 0 silent
mv "$S/state.saved" "$S/state.md"

# A forged manual trigger inside focus text cannot block an auto compaction.
printf '%s\n' "${original/check monitor1/check all tasks}" > "$S/state.md"
hook "$GUARD" '{"session_id":"fixture-session","hook_event_name":"PreCompact","trigger":"auto","custom_instructions":"\"trigger\":\"manual\""}' 0 silent
hook "$GUARD" $'{\n "session_id": "fixture-session", "hook_event_name": "PreCompact", "trigger": "manual",\n "extra": {"trigger":"auto"}, "custom_instructions": "quote \\" and newline \\n and \\u263a"\n}' 2 silent

# Full documented payload must really parse: stale manual state blocks, rather
# than merely failing open. Both oversize hooks must be silent in under 1 s.
hook "$GUARD" "$(cat "$HERE/fixtures/full_payload.json")" 2 silent
[[ "$(cat "$T/stderr")" == 'checkpoint stale — run /cycle-checkpoint first' ]] || bad 'full payload did not parse'
ok
hook "$GUARD" "$(cat "$HERE/fixtures/oversize_payload.json")" 0 silent
oversize_compact=$(cat "$HERE/fixtures/oversize_payload.json")
oversize_compact=${oversize_compact/PreCompact/SessionStart}
oversize_compact=${oversize_compact/\"trigger\": \"manual\"/\"source\": \"compact\"}
hook "$INJECT" "$oversize_compact" 0 silent

# Implementation labels containing spaces survive as the last completed stage.
S="$T/implementation-cycle/fixture"; mkdir -p "$S"
make_state
impl=$(cat "$S/state.md")
impl=${impl/Cycle: plan-cycle/Cycle: implementation-cycle}
impl=${impl/stage=launched/stage=record committed}
printf 'frozen inputs\n' > "$S/commission.md"
printf '%s\n' "$impl" > "$S/state.md"
run_result 0 CHECKPOINT 'implementation record committed' "$CP" write "$S"
hook "$INJECT" "$compact" 0 inject
S="$T/plan-cycle/fixture"
status_result 1 'FAIL pointer names another set' 'explicit set precedence'

# Real live RESUME normalisation (identifiers anonymised), rebased only into disposable counterparts.
S="$T/implementation-cycle/2026-09-12_detector_and_assessor_improvement_phase2b_execution"
mkdir -p "$S" "$T/root/wt/lab-analyser"
cp "$HERE/fixtures/phase2b-profile.md" "$S/profile.md"
# phase2b-notes.md is a pre-rule legacy copy, kept byte-for-byte and exempt from the notes writer rule that reserves `## ` lines for headings.
cp "$HERE/fixtures/phase2b-notes.md" "$S/notes.md"
normalised=$(cat "$HERE/fixtures/phase2b-resume.template.md")
normalised=${normalised//@FIXTURE_ROOT@/$T/root}
printf '%s\n## LEDGER\n' "$normalised" > "$S/state.md"
# The entire source block is preserved byte-for-byte in the sole Read file.
tail -c "$(wc -c < "$HERE/fixtures/phase2b-resume.original.md")" "$S/notes.md" > "$T/source-copy.md"
cmp -s "$HERE/fixtures/phase2b-resume.original.md" "$T/source-copy.md" || bad 'live RESUME evidence dropped'
ok
run_result 0 CHECKPOINT 'live phase2b normalisation' "$CP" write "$S"
status_result 0 CURRENT 'live current RESUME'
hook "$INJECT" "$compact" 0 inject
# fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding
for retained in b2vtxf6b4 bm82e4oug 2853388 2853501 a3d3527 6b612c1 3e134e2 83a249e phase2b-pending FF-ONLY 'E0+H1d Ada'; do
  [[ "$out" == *"$retained"* ]] || bad "live inline content missing: $retained"
done
[[ "$out" == *'Next: E3 read-out: selection.candidates+other_development_readout'* ]] || bad 'live next action lost'
ok
printf 'PASS live phase2b: 15 lines; max_line_bytes=152; full source retained in Read notes\n'

# Durable next-session hand-offs: both paste forms, strict paths, no pointer lookup.
S="$T/plan-cycle/fixture"
make_state
run_result 0 CHECKPOINT 'NEXT current checkpoint' "$CP" write "$S"
latest=${out##* }; latest_hash=$(sha256sum < "$S/$latest"); latest_hash=${latest_hash%% *}
dest="$T/root/.claude/cycle/next/fixture.md"
make_next() {
  # fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding
  cat > "$S/NEXT.md" <<EOF
# Next session — plan-cycle fixture
Status: OPEN — unconverged after 2 rounds (cycle-plan); outstanding: F-1; revision 3, awaiting Ada
Stop: decision
Root: $T/root
Set: $S
Checkpoint: $latest $latest_hash
## Decisions
### D-fixture-1
Question: Extend review for F-1?
Options: Close now or authorize another round.
Recommended: Authorize a closure round in addendum 2.
Cost: EXPENSIVE — reopening review requires another commission.
Blocks: Review of F-1.
## Paste
/cycle-checkpoint resume set=$S
/cycle-plan revise fixture root=$T/root rounds=2 supervisor=high primary=high codex=high helper=off next=$S/NEXT.md
## Next
Resume at the existing cap only with Ada's addendum; a fresh commission keeps rounds=2.
## Preconditions
R-1 must pass again; canonical $T/root clean at its containing record commit.
Required worktree $T/wt at 83a249e; reconcile any unapplied commit first.
## Already done
Rounds 1 and 2 filed; accepted F-2; no releases. Do not repeat accepted work.
## Read
$S/commission.md
## Do not read
Raw logs, captures and superseded drafts.
## Pins
supervisor=claude-opus-5/high primary=claude-opus-5/high design=claude-fable-5-2/high reviewer=gpt-6.3-astra/high helper=off
Original arguments: fixture root=$T/root rounds=2 supervisor=high primary=high codex=high helper=off
EOF
}
make_next
run_result 0 NEXT 'valid NEXT creates destination directory' "$CP" next "$S" "$dest"
cmp -s "$S/NEXT.md" "$dest" || bad 'NEXT copies differ'
next_hash=$(sha256sum < "$dest"); next_hash=${next_hash%% *}
[[ "$out" == "NEXT $next_hash .claude/cycle/next/fixture.md" ]] || bad 'NEXT hash/result'
ok
make_next
sed -i '/^## Next$/a Track: standard recommended (fixture); alternatives: full (fixture)' "$S/NEXT.md"
run_result 0 NEXT 'track recommendation first under Next' "$CP" next "$S" "$dest"
make_next
sed -i '/^## Paste$/a Track: standard recommended (fixture); alternatives: full (fixture)' "$S/NEXT.md"
run_result 1 'FAIL Paste: command must start with /' 'track recommendation first under Paste' "$CP" next "$S" "$dest"
for branch in main dev detached@012345678901; do
  make_next
  sed -i "s|^Required worktree.*|$T/wt $branch 0123456789012345678901234567890123456789 as of 2026-09-18T00:00:00Z|" "$S/NEXT.md"
  run_result 0 NEXT 'stamped precondition with branch' "$CP" next "$S" "$dest"
done
sed -i 's/ detached@012345678901 / /' "$S/NEXT.md"
run_result 1 'FAIL Preconditions:' 'precondition missing branch' "$CP" next "$S" "$dest"
make_next
sed -i "s|^Required worktree.*|$T/root dev 0123456789012345678901234567890123456789 as of 2026-09-24T00:00:00Z|" "$S/NEXT.md"
run_result 0 NEXT 'promotion_record_on_default' "$CP" next "$S" "$dest"
for prose in "Fixed worktree $T/wt detached at 012345678901, clean" "Canonical $T/wt head must equal the recorded head" "Required worktree $T/wt at 0123456789ab; reconcile first"; do
  make_next
  sed -i "s|^Required worktree.*|$prose|" "$S/NEXT.md"
  run_result 1 'FAIL Preconditions:' 'prose precondition naming a head' "$CP" next "$S" "$dest"
done
make_next
mkdir -p "$S/2026-09-18_hub_pr1_0123456789ab"; echo log > "$S/2026-09-18_hub_pr1_0123456789ab/item1a1_stdout.log"; echo 0 > "$S/item1a1.exit"
sed -i "s|^Required worktree.*|In flight: pid 4242, log $S/2026-09-18_hub_pr1_0123456789ab/item1a1_stdout.log, exit $S/item1a1.exit, expected 2026-09-18T01:00:00Z|" "$S/NEXT.md"
run_result 0 NEXT 'in-flight precondition without a head stays free-form' "$CP" next "$S" "$dest"
make_next
sed -i "s|^Required worktree.*|In flight: attempt item1a1, exit $S/item1a1.exit, log $S/2026-09-18_hub_pr1_0123456789ab/item1a1_stdout.log, expected 2026-09-18T01:00:00Z|" "$S/NEXT.md"
run_result 0 NEXT 'in-flight attempt with exit and log paths and expected completion' "$CP" next "$S" "$dest"
sed -i '/^In flight:/s/$/ run=0123456789ab/' "$S/NEXT.md"
run_result 1 'FAIL Preconditions:' 'in-flight attempt with ledger run prefix' "$CP" next "$S" "$dest"
make_next
# Final durable command points to the hub copy, which now exists.
sed -i "s|next=$S/NEXT.md|next=$dest|" "$S/NEXT.md"
run_result 0 NEXT 'NEXT durable self reference' "$CP" next "$S" "$dest"
valid_next=$(cat "$S/NEXT.md")
next_hash=$(sha256sum < "$dest")
reject_next() {
  run_result 1 "$1" "$2" "$CP" next "$S" "$dest"
  [[ "$(sha256sum < "$dest")" == "$next_hash" ]] || bad 'invalid NEXT changed hub copy'
  ok
}
for field in Question Options Recommended Cost Blocks; do
  sed "/^${field}:/d" <<< "$valid_next" > "$S/NEXT.md"
  reject_next "FAIL Decisions: D-fixture-1 lacks $field" "NEXT missing $field"
  sed "s/^${field}:.*/${field}:   /" <<< "$valid_next" > "$S/NEXT.md"
  reject_next "FAIL Decisions: D-fixture-1 empty $field" "NEXT empty $field"
  sed "/^${field}:/p" <<< "$valid_next" > "$S/NEXT.md"
  reject_next "FAIL Decisions: D-fixture-1 repeats $field" "NEXT repeated $field"
  # Move this field across an adjacent field, including the final Blocks line.
  adjacent=$field
  [[ $field != Blocks ]] || adjacent=Cost
  awk -v field="$adjacent:" '$1==field {saved=$0; getline; print; print saved; next} {print}' <<< "$valid_next" > "$S/NEXT.md"
  reject_next "FAIL Decisions: D-fixture-1 lacks $adjacent before " "NEXT $field out of order"
  sed "/^Blocks:/a $field: again" <<< "$valid_next" > "$S/NEXT.md"
  reject_next "FAIL Decisions: D-fixture-1 repeats $field" "NEXT trailing repeated $field"
done
sed '/^Blocks:/a Other: extra' <<< "$valid_next" > "$S/NEXT.md"
reject_next 'FAIL Decisions: D-fixture-1: unexpected line Other: extra' 'NEXT trailing unknown field'
sed '/^Question:/G' <<< "$valid_next" > "$S/NEXT.md"
reject_next 'FAIL Decisions: D-fixture-1 lacks Options before blank line' 'NEXT blank inside entry'
for edit in '/^Stop:/d' 's/^Stop:.*/Stop: other/'; do
  sed "$edit" <<< "$valid_next" > "$S/NEXT.md"
  reject_next 'FAIL Stop:' "NEXT $edit"
done
decision_case() {
  sed "$1" <<< "$valid_next" > "$S/NEXT.md"
  reject_next "FAIL Decisions: $2" "NEXT $1"
}
decision_case '/^Blocks:/a ### D-fixture-1' 'duplicate D-fixture-1'
decision_case '/^## Decisions/a stray' 'unexpected line stray'
decision_case '/^### /,/^Blocks:/c none' 'unexpected line none'
decision_case 's/^Stop:.*/Stop: complete/' 'expected none for complete'
decision_case '/^## Decisions/i ## Next' 'must be the first section'
sed 's|^Question:.*|Question: /absent/decision-evidence|' <<< "$valid_next" > "$S/NEXT.md"
reject_next 'FAIL Paths:' 'NEXT decision path'
sed '/^## Decisions$/G; s/^### D-fixture-1$/### Release gate/' <<< "$valid_next" > "$S/NEXT.md"
run_result 0 NEXT 'NEXT decision with leading blank and gate name' "$CP" next "$S" "$dest"
for kind in hold unreviewed failure complete offer; do
  sed "s/^Stop:.*/Stop: $kind/; /^### /,/^Blocks:/c none" <<< "$valid_next" | sed '/^## Decisions$/G; /^none$/G' > "$S/NEXT.md"
  run_result 0 NEXT "NEXT $kind with none" "$CP" next "$S" "$dest"
done
# Nine entries and five blank separators plus the heading fill the section.
awk '
  /^### /,/^Blocks:/ { entry = entry $0 "\n" }
  /^## Paste$/ {
    for (i = 2; i <= 9; i++) {
      copy = entry
      sub("D-fixture-1", "Fixture gate " i, copy)
      printf "%s", copy
    }
    for (i = 0; i < 5; i++) print ""
  }
  { print }
' <<< "$valid_next" | sed 's/^Stop: decision/Stop: gate/' > "$S/NEXT.md"
for ((i=$(wc -l < "$S/NEXT.md"); i<120; i++)); do echo >> "$S/NEXT.md"; done
run_result 0 NEXT 'NEXT both caps at 60' "$CP" next "$S" "$dest"
next_hash=$(sha256sum < "$dest")
awk '/^## Paste$/{print ""} {print}' "$dest" > "$S/NEXT.md"
reject_next 'FAIL Decisions: exceeds 60' 'NEXT section at 61'
{ cat "$dest"; echo; } > "$S/NEXT.md"
reject_next 'FAIL NEXT: exceeds 60' 'NEXT rest at 61'
printf '%s\n' "$valid_next" | sed '/^## Pins$/d' > "$S/NEXT.md"
reject_next 'FAIL Headings: missing or empty Pins' 'NEXT missing required heading'
printf '%s\n' "${valid_next/D-fixture-1/\{\{decision\}\}}" > "$S/NEXT.md"
reject_next 'FAIL NEXT: placeholder' 'NEXT placeholder'
printf '%s\n' "${valid_next/$latest_hash/0000000000000000000000000000000000000000000000000000000000000000}" > "$S/NEXT.md"
reject_next 'FAIL Checkpoint: SHA256 mismatch' 'NEXT wrong digest'
printf '%s\n' "${valid_next/$latest/checkpoint1.md}" > "$S/NEXT.md"
reject_next 'FAIL Checkpoint: latest' 'NEXT stale checkpoint cite'
printf '%s\n' "${valid_next/$S\/commission.md/$S/missing.md}" > "$S/NEXT.md"
reject_next 'FAIL Paths:' 'NEXT missing read path'
printf '%s\n' "${valid_next/next=$dest/profile=$T/missing next=$dest}" > "$S/NEXT.md"
reject_next 'FAIL Paths:' 'NEXT missing command path'
printf '%s\n' "${valid_next/Raw logs/See ($T/missing)}" > "$S/NEXT.md"
reject_next 'FAIL Paths:' 'NEXT embedded missing path'
printf '%s\n' "${valid_next/Raw logs/See \"$T/missing\"}" > "$S/NEXT.md"
reject_next 'FAIL Paths:' 'NEXT quoted missing path'
{ printf '%s\n' "$valid_next"; for ((i=0; i<61; i++)); do printf '\n'; done; } > "$S/NEXT.md"
reject_next 'FAIL NEXT: exceeds 60 lines' 'NEXT over cap'
printf '%s\n' "${valid_next/\/cycle-checkpoint resume/Paste: /cycle-checkpoint resume}" > "$S/NEXT.md"
reject_next 'FAIL Paste: command must start with /' 'NEXT labelled paste command'
printf '%s\n' "${valid_next/\/cycle-checkpoint resume set=$S/\/cycle-checkpoint resume set=$S extra}" > "$S/NEXT.md"
reject_next 'FAIL Paste: invalid resume' 'NEXT resume must be exact'
printf '%s\n' "$valid_next" | sed "\|^/cycle-checkpoint |a /cycle-checkpoint resume set=$S" > "$S/NEXT.md"
reject_next 'FAIL Paste: invalid resume' 'NEXT duplicate resume'
printf '%s\n' "$valid_next" | sed "\|^/cycle-checkpoint |a /cycle-plan fixture root=$T/root rounds=2" > "$S/NEXT.md"
reject_next 'FAIL Paste: commission needs' 'NEXT second cycle line must be a commission'
printf '%s\n' "$valid_next" | sed '\|^/cycle-checkpoint |d; \|^/cycle-plan |d' > "$S/NEXT.md"
reject_next 'FAIL Headings:' 'NEXT empty Paste'
reject_paste() {
  reject_next "FAIL Paste: $1" "$2"
  [[ "$out" == "FAIL Paste: $1" ]] || bad "$2 (output=$out)"
}
complete_next=$(sed 's/^Stop:.*/Stop: complete/; /^### /,/^Blocks:/c none' <<< "$valid_next")
printf '%s\n' "$complete_next" | sed '/^## Paste$/a none — cycle closed' > "$S/NEXT.md"
reject_paste 'use commands or exactly none — reason' 'NEXT none cannot accompany commands'
printf '%s\n' "$complete_next" | sed '\|^/cycle-checkpoint |d; \|^/cycle-plan |d; /^## Paste$/a none — ' > "$S/NEXT.md"
reject_paste 'command must start with /' 'NEXT none requires reason'
printf '%s\n' "$complete_next" | sed '\|^/cycle-checkpoint |d; \|^/cycle-plan |d; /^## Paste$/a none — cycle closed\nnone — still awaiting D-fixture-1' > "$S/NEXT.md"
reject_paste 'use commands or exactly none — reason' 'NEXT none must be the only line'
printf '%s\n' "$valid_next" | sed '/^## Read$/a none' | sed "/^## Do not read$/i $S/commission.md\n$S/commission.md\n$S/commission.md\n$S/commission.md\n$S/commission.md" > "$S/NEXT.md"
reject_next 'FAIL Read: exceeds five files' 'NEXT six reads'
printf '%s\n' "$valid_next" > "$S/NEXT.md"
printf '%s\n' "${original/check monitor1/check all tasks}" > "$S/state.md"
reject_next 'FAIL Checkpoint: current RESUME has moved' 'NEXT moved RESUME'
make_state
run_result 1 'FAIL Destination:' 'NEXT rejects foreign filename' "$CP" next "$S" "$T/root/.claude/cycle/next/other.md"
mkdir -p "$T/redirect"
ln -s "$T/redirect" "$T/root/redirect"
run_result 1 'FAIL Root:' 'NEXT rejects symlink root' "$CP" next "$S" "$T/root/redirect/.claude/cycle/next/fixture.md"
run_result 0 NEXT 'NEXT ignores bad session registry' env CYCLE_CHECKPOINT_REGISTRY=relative CLAUDE_CODE_SESSION_ID=invalid/id "$CP" next "$S" "$dest"
# Prose commands and ordinary sentence/list punctuation are not missing paths.
for prose in 'Use /effort high, (/cycle-checkpoint resume) or /model claude-opus-5.' "See $S/commission.md." "See ($S/commission.md)."; do
  printf '%s\n' "${valid_next/Raw logs/$prose Raw logs}" > "$S/NEXT.md"
  run_result 0 NEXT "NEXT prose: $prose" "$CP" next "$S" "$dest"
done
printf '%s\n' "${valid_next/Raw logs/See $S/commission.md, $S/commission.md; $S/commission.md: [$S/commission.md]. Raw logs}" > "$S/NEXT.md"
run_result 0 NEXT 'NEXT punctuation suffixes' "$CP" next "$S" "$dest"
printf '%s\n' "$valid_next" | sed '\|^/cycle-plan |d' > "$S/NEXT.md"
run_result 0 NEXT 'NEXT single-line resume only' "$CP" next "$S" "$dest"
printf '%s\n' "$valid_next" | sed '\|^/cycle-checkpoint |d; \|^/cycle-plan |d; /^## Paste$/a none — cycle closed disposition' > "$S/NEXT.md"
run_result 1 'FAIL Paste: decision or gate requires a continuation command' 'NEXT decision requires continuation' "$CP" next "$S" "$dest"
sed -i 's/^Stop:.*/Stop: complete/; /^### /,/^Blocks:/c none' "$S/NEXT.md"
run_result 0 NEXT 'NEXT complete without a continuation' "$CP" next "$S" "$dest"
# A new commission alone is valid, including plan -> implementation.
printf '%s\n' "$valid_next" | sed '\|^/cycle-checkpoint |d' > "$S/NEXT.md"
run_result 0 NEXT 'NEXT new commission only' "$CP" next "$S" "$dest"
sed -i "\|^/cycle-plan revise |c /cycle-implement $S/commission.md phases=3 root=$T/root supervisor=high codex=medium reviewer=high helper=off next=$dest" "$S/NEXT.md"
run_result 0 NEXT 'NEXT implementation commission' "$CP" next "$S" "$dest"
printf '# Next session — plan-cycle fixture\nStatus: closed\n' > "$S/NEXT.md"
run_result 0 NEXT 'NEXT closed stub valid' "$CP" next "$S" "$dest"
[[ "$(wc -l < "$dest")" == 2 ]] || bad 'closed stub shape'
ok
printf '\n\n' >> "$S/NEXT.md"
run_result 0 NEXT 'NEXT closed stub tolerates trailing blank lines' "$CP" next "$S" "$dest"
# Closing a consumed hand-off requires no surviving scratch or evidence paths.
printf '%s\n' "$valid_next" | sed '/^Stop:/d; /^## Decisions/,/^## Paste/{ /^## Paste/!d; }; /^## Preconditions/i ## Decisions\nD-fixture-1 awaiting ruling' > "$dest"
consumed_next_hash=$(sha256sum < "$S/NEXT.md")
sed -i "s|^Set:.*|Set: $T/vanished-set|" "$dest"
run_result 0 NEXT 'NEXT close without consumed scratch' "$CP" next --close "$dest"
[[ "$(cat "$dest")" == $'# Next session — plan-cycle fixture\nStatus: closed' && "$(wc -l < "$dest")" == 2 ]] || bad 'close mode stub shape'
[[ "$(sha256sum < "$S/NEXT.md")" == "$consumed_next_hash" ]] || bad 'close mode wrote consumed scratch'
ok
run_result 0 NEXT 'NEXT close is idempotent' "$CP" next --close "$dest"
printf '# Next session — plan-cycle wrong\nStatus: closed\n' > "$dest"
next_hash=$(sha256sum < "$dest")
run_result 1 'FAIL Destination:' 'NEXT close identity mismatch' "$CP" next --close "$dest"
[[ "$(sha256sum < "$dest")" == "$next_hash" ]] || bad 'invalid close changed hub copy'
ok
printf 'not an identity\n' > "$dest"
run_result 1 'FAIL Identity:' 'NEXT close invalid identity' "$CP" next --close "$dest"
run_result 1 'FAIL Destination:' 'NEXT close absent destination' "$CP" next --close "$T/root/.claude/cycle/next/absent.md"
# Spec checkpoints, both re-entry hooks and hand-offs.
S="$T/spec-cycle/spec-fixture"
dest="$T/root/.claude/cycle/next/spec-fixture.md"
mkdir -p "$S"
make_state
printf 'fixture narrative\n' > "$S/commission.md"
sed -i 's/^Cycle: plan-cycle$/Cycle: unknown-cycle/; s/^Identity: fixture$/Identity: spec-fixture/' "$S/state.md"
run_result 1 'FAIL Cycle: expected plan-cycle, implementation-cycle, review-cycle or spec-cycle' 'unknown RESUME kind' "$CP" write "$S"
sed -i 's/Cycle: unknown-cycle/Cycle: spec-cycle/' "$S/state.md"
run_result 0 CHECKPOINT 'spec checkpoint' "$CP" write "$S"
latest=${out##* }; latest_hash=$(sha256sum < "$S/$latest"); latest_hash=${latest_hash%% *}
status_result 0 CURRENT 'spec status'
spec_skill="$HERE/../../cycle-spec/SKILL.md"
for rule in 'more than 25 live clauses' 'DEPTH light -> full clauses=<n>' 'DEPTH light -> full blocker=<ID>'; do
  grep -Fq "$rule" "$spec_skill" || bad "spec depth rule missing: $rule"
done
for line in 'DEPTH light -> full clauses=26' 'DEPTH light -> full blocker=F1.2'; do
  run_result 0 '' 'spec depth ledger' "$CP" ledger "$S" "$line"
  grep -Fxq "$line" "$S/state.md" || bad "missing ledger entry: $line"
done
ok
hook "$INJECT" "$compact" 0 inject
[[ "$out" == *'re-invoke /cycle-spec via the Skill tool'* ]] || bad 'spec re-entry'
hook "$HERE/hooks/precompact_steer.sh" "$auto" 0 steer
[[ "$out" == *'re-invoke /cycle-spec.'* ]] || bad 'spec precompact steering'
make_next
sed -i '1c # Next session — spec-cycle spec-fixture' "$S/NEXT.md"
spec_paste="/cycle-spec $S/commission.md root=$T/root next=$S/NEXT.md"
plan_paste="/cycle-plan fixture rounds=2 root=$T/root next=$S/NEXT.md"
set_paste() { sed -i "\|^/cycle-checkpoint resume |{n;c $1
}" "$S/NEXT.md"; }
for paste in "$spec_paste" "$spec_paste depth=light" "$spec_paste depth=full" "$plan_paste spec=$S/commission.md"; do
  set_paste "$paste"
  run_result 0 NEXT 'valid spec commission or plan spec argument' "$CP" next "$S" "$dest"
done
next_hash=$(sha256sum < "$dest")
bad_spec_paste() {
  set_paste "$1"
  reject_paste "$2" "$1"
}
bad_spec_paste "/cycle-spec $S/commission.md next=$dest" 'commission needs root= and next='
bad_spec_paste "${spec_paste% next=*}" 'commission needs root= and next='
bad_spec_paste "${spec_paste% next=*} next=$T/root" 'next= must name this hand-off'
bad_spec_paste "/cycle-spec relative root=$T/root next=$dest" 'spec needs an absolute narrative path'
bad_spec_paste "$spec_paste depth=medium" 'depth must be light or full'
bad_spec_paste "$spec_paste depth=light depth=full" 'duplicate depth='
bad_spec_paste "$plan_paste spec=$S/commission.md spec=$S/commission.md" 'duplicate spec='
bad_spec_paste "$plan_paste spec=relative" 'spec= needs an absolute path'
bad_spec_paste "/cycles:${spec_paste#/}" 'unknown cycle command'
run_result 0 NEXT 'close spec hand-off' "$CP" next --close "$dest"
printf '# Next session — unknown-cycle spec-fixture\nStatus: closed\n' > "$dest"
run_result 1 'FAIL Identity: invalid hand-off' 'unknown hand-off kind' "$CP" next --close "$dest"
S="$T/unknown-cycle/spec-fixture"
mkdir -p "$S"
cp "$dest" "$S/NEXT.md"
run_result 1 'FAIL Cycle: invalid set directory' 'unknown hand-off directory' "$CP" next "$S" "$dest"

# Implementation-owned stopped set includes worktree and canonical HEAD obligations.
S="$T/implementation-cycle/implementation-fixture"; mkdir -p "$S"
printf 'implementation commission\n' > "$S/commission.md"
make_state
sed -i 's/^Cycle: plan-cycle$/Cycle: implementation-cycle/; s/^Identity: fixture$/Identity: implementation-fixture/; s|^Workers:.*|Workers: primary=astra/medium reviewer=opus/high helper=off|' "$S/state.md"
run_result 0 CHECKPOINT 'implementation NEXT checkpoint' "$CP" write "$S"
latest=${out##* }; latest_hash=$(sha256sum < "$S/$latest"); latest_hash=${latest_hash%% *}
make_next
sed -i 's/^Stop: decision/Stop: gate/; s/^### D-fixture-1/### ADA-GATE/' "$S/NEXT.md"
sed -i '1c # Next session — implementation-cycle implementation-fixture' "$S/NEXT.md"
sed -i 's|^supervisor=.*|supervisor=claude-opus-5/high primary=gpt-6.3-astra/medium reviewer=claude-opus-5/high helper=off|' "$S/NEXT.md"
# fixture data derived from a live hub set (2026-09), identifiers anonymised; not a binding
sed -i 's/^Status:.*/Status: OPEN — reviewed | execution: stopped at ADA-GATE (implementation-fixture)/; \|^/cycle-plan |d' "$S/NEXT.md"
sed -i "s|^R-1 must.*|$T/root main 0123456789012345678901234567890123456789 as of 2026-09-18T00:00:00Z|; s|^Required worktree.*|$T/wt detached@012345678901 0123456789012345678901234567890123456789 as of 2026-09-18T00:00:00Z|" "$S/NEXT.md"
sed -i "s|^Original arguments:.*|Original arguments: $S/commission.md phases=2b root=$T/root supervisor=high codex=medium reviewer=high helper=off|" "$S/NEXT.md"
run_result 0 NEXT 'NEXT implementation-owned stopped set' "$CP" next "$S" "$T/root/.claude/cycle/next/implementation-fixture.md"
# PR review survives compaction with its exact action and pending mutation state.
S="$T/review-cycle/review-fixture"; mkdir -p "$S"
printf 'review commission: exact PR, action=review\n' > "$S/commission.md"
make_state
sed -i 's/^Cycle: plan-cycle$/Cycle: review-cycle/; s/^Identity: fixture$/Identity: review-fixture/; s|^Workers:.*|Workers: reviewer=opus/high helper=off|; s/stage=launched/stage=reviewed/; s/^Monitors:.*/Monitors: none/; s/^Obligations:.*/Obligations: PR=org\/repo#12 action=review head=0123456 base=abcdef0; leave PR open/; s/^Next:.*/Next: file review; no merge authority/' "$S/state.md"
run_result 0 CHECKPOINT 'review checkpoint' "$CP" write "$S"
latest=${out##* }; latest_hash=$(sha256sum < "$S/$latest"); latest_hash=${latest_hash%% *}
status_result 0 CURRENT 'review status'
hook "$GUARD" "$manual" 0 silent
hook "$INJECT" "$compact" 0 inject
[[ "$out" == *'Cycle: review-cycle'* && "$out" == *'action=review'* && "$out" == *'no merge authority'* ]] || bad 'review authority lost on compaction'
ok
make_next
sed -i 's/^Stop: decision/Stop: complete/; /^### /,/^Blocks:/c none' "$S/NEXT.md"
sed -i '1c # Next session — review-cycle review-fixture' "$S/NEXT.md"
sed -i 's/^Status:.*/Status: VERIFIED — action=review; PR remains open/; s|^supervisor=.*|supervisor=claude-opus-5/high reviewer=claude-opus-5/high helper=off|' "$S/NEXT.md"
sed -i "s|^/cycle-plan .*|/cycle-review https://gitea.example/org/repo/pulls/12 action=review root=$T/root reviewer=high next=$S/NEXT.md|; s|^Original arguments:.*|Original arguments: https://gitea.example/org/repo/pulls/12 action=review root=$T/root|" "$S/NEXT.md"
dest="$T/root/.claude/cycle/next/review-fixture.md"
run_result 0 NEXT 'NEXT review-only commission' "$CP" next "$S" "$dest"
sed -i "s|next=$S/NEXT.md|next=$dest|" "$S/NEXT.md"
run_result 0 NEXT 'NEXT review durable self reference' "$CP" next "$S" "$dest"
# Simulate an explicit user addendum; the helper validates syntax, not authority.
printf 'addendum 1: user commissions action=merge for org/repo#12\n' >> "$S/commission.md"
sed -i 's/action=review/action=merge/; s/leave PR open/merge only after gates/; s/^Next:.*/Next: read server receipt before retrying pending merge request/; s/addenda=none/addenda=1/' "$S/state.md"
run_result 0 CHECKPOINT 'review merge pending checkpoint' "$CP" write "$S"
latest=${out##* }; latest_hash=$(sha256sum < "$S/$latest"); latest_hash=${latest_hash%% *}
sed -i "s|^Checkpoint:.*|Checkpoint: $latest $latest_hash|; s/action=review/action=merge/g; s/PR remains open/merge receipt pending/" "$S/NEXT.md"
run_result 0 NEXT 'NEXT explicit merge commission' "$CP" next "$S" "$dest"
hook "$INJECT" "$compact" 0 inject
[[ "$out" == *'action=merge'* && "$out" == *'read server receipt before retrying'* ]] || bad 'pending merge read-back lost'
ok
valid_next=$(cat "$S/NEXT.md")
next_hash=$(sha256sum < "$dest")
for bad_action in '' 'action=close' 'action=review action=merge' 'action=merge action=merge'; do
  printf '%s\n' "${valid_next//action=merge/$bad_action}" > "$S/NEXT.md"
  reject_next 'FAIL Paste: review' 'NEXT invalid/missing/duplicate review action'
done
for bad_url in 'http://gitea.example/org/repo/pulls/12' 'https://gitea.example/org/repo/pulls/not-a-number' 'https://gitea.example/org/repo/pulls/12#comment'; do
  printf '%s\n' "${valid_next//https:\/\/gitea.example\/org\/repo\/pulls\/12/$bad_url}" > "$S/NEXT.md"
  reject_next 'FAIL Paste: review needs an HTTPS PR URL' 'NEXT invalid review URL'
done
# Paste commissions are independent of the review fixture's cycle kind.
printf 'synthetic plan\n' > "$T/root/plan.md"
for paste in \
  "/cycle-plan $T/root/plan.md root=$T/root rounds=2 next=$dest" \
  "/cycle-implement $T/root/plan.md root=$T/root phases=1 next=$dest" \
  "/cycle-review https://gitea.example/org/repo/pulls/12 action=review root=$T/root next=$dest" \
  "/cycle-docs root=$T/root" \
  "/cycle-docs root=$T/root mode=focused next=$dest"; do
  printf '%s\n' "$valid_next" | sed "s|^/cycle-review .*|$paste|" > "$S/NEXT.md"
  run_result 0 NEXT "NEXT commission: $paste" "$CP" next "$S" "$dest"
done
next_hash=$(sha256sum < "$dest")
for paste in \
  "/plan-cycle $T/root/plan.md root=$T/root rounds=2 next=$dest" \
  "/implementation-cycle $T/root/plan.md root=$T/root phases=1 next=$dest" \
  "/review-cycle https://gitea.example/org/repo/pulls/12 action=review root=$T/root next=$dest"; do
  printf '%s\n' "$valid_next" | sed "s|^/cycle-review .*|$paste|" > "$S/NEXT.md"
  reject_next 'FAIL Paste: unknown cycle command' "NEXT legacy commission: $paste"
done
for paste in \
  "/cycles:cycle-plan $T/root/plan.md root=$T/root rounds=2 next=$dest" \
  "/cycles:cycle-implement $T/root/plan.md root=$T/root phases=1 next=$dest" \
  "/cycles:cycle-review https://gitea.example/org/repo/pulls/12 action=review root=$T/root next=$dest" \
  "/cycles:cycle-docs root=$T/root"; do
  printf '%s\n' "$valid_next" | sed "s|^/cycle-review .*|$paste|" > "$S/NEXT.md"
  reject_next 'FAIL Paste: unknown cycle command' "NEXT prefixed commission: $paste"
done
printf '%s\n' "${valid_next/\/cycle-checkpoint resume/\/cycles:cycle-checkpoint resume}" > "$S/NEXT.md"
reject_next 'FAIL Paste: unknown cycle command' 'NEXT prefixed resume'
# Restore the legacy loop's NEXT state; rejected cases leave next_hash unchanged.
printf '%s\n' "$valid_next" | sed "s|^/cycle-review .*|/review-cycle https://gitea.example/org/repo/pulls/12 action=review root=$T/root next=$dest|" > "$S/NEXT.md"
# D-CSC-5 (2026-09-18): cycle-docs consumes no instruction files; the token is retired.
for docs_args in \
  "instructions=$T/root/plan.md root=$T/root" \
  "root=$T/wrong" \
  ''; do
  printf '%s\n' "$valid_next" | sed "s|^/cycle-review .*|/cycle-docs $docs_args|" > "$S/NEXT.md"
  reject_next 'FAIL Paste: cycle-docs' "NEXT invalid docs commission: $docs_args"
done
printf '%s\n' "$valid_next" | sed "s|^/cycle-review .*|/cycle-docs root=$T/root next=$T/wrong.md|" > "$S/NEXT.md"
reject_next 'FAIL Paste: next= must name this hand-off' 'NEXT docs wrong hand-off'
printf '%s\n' "$valid_next" | sed "s|next=$dest|next=$T/wrong.md|" > "$S/NEXT.md"
reject_next 'FAIL Paste: next= must name this hand-off' 'NEXT review wrong hand-off'
for pr_url in \
  'https://github.example/org/repo/pull/12' \
  'https://dev.azure.example/org/project/_git/repo/pullrequest/12'; do
  printf '%s\n' "${valid_next//https:\/\/gitea.example\/org\/repo\/pulls\/12/$pr_url}" > "$S/NEXT.md"
  run_result 0 NEXT "NEXT review URL: $pr_url" "$CP" next "$S" "$dest"
done
next_hash=$(sha256sum < "$dest")
printf '%s\n' "${valid_next//https:\/\/gitea.example\/org\/repo\/pulls\/12/https:\/\/gitea.example\/org\/repo\/pullrequests\/12}" > "$S/NEXT.md"
reject_next 'FAIL Paste: review needs an HTTPS PR URL' 'NEXT wrong plural review URL'
printf '%s\n' "$valid_next" > "$dest"
printf '%s\n' "$valid_next" > "$S/NEXT.md"
run_result 0 NEXT 'NEXT review close' "$CP" next --close "$dest"
[[ "$(cat "$dest")" == $'# Next session — review-cycle review-fixture\nStatus: closed' ]] || bad 'review close identity'
ok
run_result 0 NEXT 'NEXT review close idempotent' "$CP" next --close "$dest"
# Early approval holds cannot invent checkpoint evidence.
S="$T/plan-cycle/early"; mkdir -p "$S"
printf 'early commission\n' > "$S/commission.md"
make_next
sed -i 's/^Stop: decision/Stop: hold/; /^### /,/^Blocks:/c none' "$S/NEXT.md"
sed -i '1s/fixture$/early/; s/^Checkpoint:.*/Checkpoint: none — R-1 failed before a complete RESUME identity/' "$S/NEXT.md"
run_result 0 NEXT 'NEXT early hold without snapshot' "$CP" next "$S" "$T/root/.claude/cycle/next/early.md"

# P1: explicit validation reports all bad fields, but ledger history is advisory.
S="$T/plan-cycle/fixture"
make_state
run_result 0 CHECKPOINT 'P1 initial checkpoint' "$CP" write "$S"
cp "$S/state.md" "$T/before"
run_result 0 'VALID RESUME' 'status check is read only' "$CP" status "$S" --check
cmp -s "$S/state.md" "$T/before" || bad 'status check wrote state'
[[ ! -s "$T/stderr" ]] || bad 'valid check emitted diagnostics'
ok
printf -v long '%161s' x
sed -i 's/check monitor1/check all tasks/' "$S/state.md"
printf '%s\n' "$long" >> "$S/state.md"
ledger_number=$(wc -l < "$S/state.md")
cp "$S/state.md" "$T/before"
run_result 0 'VALID RESUME' 'advanced valid RESUME with long history' "$CP" status "$S" --check
[[ "$(cat "$T/stderr")" == "LEDGER $ledger_number bytes=161 > 160" ]] || bad 'ledger diagnostic shape'
cmp -s "$S/state.md" "$T/before" || bad 'ledger history changed'
ok
run_result 0 CHECKPOINT 'long history permits write' "$CP" write "$S"
status_result 0 CURRENT 'advanced RESUME now CURRENT'
sed -i 's/^Monitors:.*/Monitors: broken/; s/^Worktrees:.*/Worktrees: broken/; s/^Skip:.*/Skip: none/' "$S/state.md"
run_result 1 FAIL 'aggregated invalid RESUME with long history' "$CP" status "$S" --check
[[ $(grep -c '^RESUME .* bytes=' "$T/stderr") == 3 && $(grep -c 'chars=' "$T/stderr") == 0 ]] || bad 'aggregate byte report'
grep -q '^RESUME .* Monitors bytes=.*expected Monitors: expected id=path:kind' "$T/stderr" || bad 'monitor expected shape'
grep -q '^RESUME .* Worktrees bytes=.*expected Worktrees: expected path#HEAD' "$T/stderr" || bad 'worktree expected shape'
[[ "$(tail -n 1 "$T/stderr")" == "LEDGER $ledger_number bytes=161 > 160" ]] || bad 'RESUME report must precede ledger'
ok
make_state
# Ledger byte boundaries, UTF-8, placeholder and multiline rejection.
for payload in '' '   '; do
  before=$(sha256sum < "$S/state.md")
  run_result 1 'FAIL ledger: empty line' 'empty ledger payload' "$CP" ledger "$S" "$payload"
  [[ "$out" == 'FAIL ledger: empty line' ]] || bad 'empty ledger failure text'
  ok
  [[ "$(sha256sum < "$S/state.md")" == "$before" ]] || bad 'empty ledger changed state'
  ok
  [[ ! -e "$S/ledger_rejected.txt" ]] || bad 'empty ledger preserved rejected payload'
  ok
done
for bytes in 160 161; do
  printf -v payload '%*s' "$bytes" x
  before=$(sha256sum < "$S/state.md")
  if (( bytes == 160 )); then
    run_result 0 '' 'ledger 160 bytes' "$CP" ledger "$S" "$payload"
    [[ "$(tail -n 1 "$S/state.md")" == "$payload" ]] || bad 'ledger payload changed'
  else
    run_result 1 'FAIL ledger line 161 bytes > 160; split or use notes.md' 'ledger 161 bytes' "$CP" ledger "$S" "$payload"
    [[ "$(sha256sum < "$S/state.md")" == "$before" ]] || bad 'rejected ledger changed state'
    grep -Eq '^[0-9TZ:-]+ bytes=161 ' "$S/ledger_rejected.txt" || bad 'rejected stamp/length missing'
    [[ "$(tail -n 1 "$S/ledger_rejected.txt")" == *" $payload" ]] || bad 'rejected payload missing'
  fi
  ok
done
# Exercise the receipt sequence in a set without .owner/.
pr=12345
for bytes in 125 160 161; do
  receipt="forge_merge_${bytes:1}.json"
  printf '%s\n' '{"result":"sent"}' > "$S/$receipt"
  digest=$(sha256sum < "$S/$receipt")
  digest=${digest%% *}
  run_result 0 "FROZEN $receipt $digest" freeze "$CP" freeze "$S" "$receipt"
  [[ "$out" == "FROZEN $receipt $digest" ]] || bad 'freeze digest'
  digest=${out##* }
  while (( 118 + ${#pr} + 2 < bytes )); do pr+=1; done
  prefix="FORGE merge sent pr=$pr receipt=$receipt "
  payload="${prefix}sha256=$digest"
  [[ ${#payload} == $bytes ]] || bad 'bounded sent length'
  if (( bytes == 161 )); then
    run_result 1 'FAIL ledger line 161 bytes > 160' 'overlong sent line' "$CP" ledger "$S" "$payload"
    [[ $(tail -n 1 "$S/ledger_rejected.txt") == *" $payload" ]] || bad 'sent rejection missing'
    query_result 1 '' last "$S" "$prefix"
  else
    run_result 0 '' 'bounded sent line' "$CP" ledger "$S" "$payload"
    query_result 0 "$payload" last "$S" "$prefix"
    if (( bytes == 125 )); then
      i=${bytes:1}
      for expected in 1 2; do
        if (( expected == 2 )); then
          run_result 0 '' 'second sent line' "$CP" ledger "$S" "${payload/pr=$pr/pr=98765}"
        fi
        count=$(LC_ALL=C grep -Ecx "FORGE merge sent pr=[0-9]+ receipt=forge_merge_${i}[.]json sha256=[0-9a-f]{64}" "$S/state.md")
        [[ $count == "$expected" ]] || bad "sent lines: expected $expected, got $count"
      done
    fi
  fi
done
sha=${digest:0:40}
payload="FORGE merge sent pr=1 head=$sha base=$sha method=merge request_value=merge receipt=forge_merge_1.json"
run_result 1 "FAIL ledger line ${#payload} bytes > 160" 'legacy sent line' "$CP" ledger "$S" "$payload"
[[ $(tail -n 1 "$S/ledger_rejected.txt") == *" $payload" ]] || bad 'legacy rejection missing'
query_result 1 '' last "$S" 'FORGE merge sent pr=1 '
printf -v payload '%158s' x
run_result 0 '' '158 ASCII plus e acute is 160 bytes' "$CP" ledger "$S" "${payload}é"
printf -v payload '%159s' x
run_result 1 'FAIL ledger line 161 bytes' '159 ASCII plus e acute is 161 bytes' "$CP" ledger "$S" "${payload}é"
run_result 1 'FAIL ledger: placeholder' 'ledger placeholder' "$CP" ledger "$S" '{{pending}}'
run_result 1 'FAIL ledger: exactly one line' 'ledger newline' "$CP" ledger "$S" $'one\ntwo'

# FU-HCR-4 P1-c1: compare the literal list with this tested bundle's agents.
agent_list=$(sed -n "s/^CP_LEDGER_AGENTS='\([^']*\)'$/\1/p" "$CP")
agent_tree=$(cd -- "$HERE/../../.." && pwd)
agent_names=()
for agent_file in "$agent_tree"/agents/*.md; do
  agent_name=${agent_file##*/}; agent_names+=("${agent_name%.md}")
done
[[ -n "$agent_list" && "$(printf '%s\n' $agent_list | LC_ALL=C sort)" == "$(printf '%s\n' "${agent_names[@]}" | LC_ALL=C sort)" ]] || bad 'P1-c1 agent list drift'
ok

# P1-c2/c4: every agent, unknown-value combination and legitimate ID shape.
make_state
cp "$S/state.md" "$T/agent-expected"
for agent in $agent_list; do
  for tokens in 001 '?'; do
    for ms in 0 '?'; do
      payload="AGENT launchproof_j $agent tokens=$tokens ms=$ms"
      run_result 0 '' 'P1-c4 canonical AGENT' "$CP" ledger "$S" "$payload"
      [[ -z "$out" ]] || bad 'canonical AGENT emitted output'
      printf '%s\n' "$payload" >> "$T/agent-expected"
      cmp -s "$S/state.md" "$T/agent-expected" || bad 'canonical AGENT append changed payload'
      ok
    done
  done
done
printf -v id96 'a%095d' 0
for attempt in round2a1 draft3a1 item4_xrev1a1 A-0 "$id96"; do
  run_result 0 '' 'P1-c2 safe attempt ID' "$CP" ledger "$S" "AGENT $attempt source-reader tokens=1 ms=1"
done

# P1-c3/c5/c6: exact failure, byte-identical state and exactly one preserved payload.
agent_failure='FAIL ledger: expected AGENT <attempt-id> <agent> tokens=<n|?> ms=<n|?>'
for payload in \
  'AGENT fix1a1 reviewer tokens=1 ms=1' \
  'AGENT fix1a1 implementation-reviewer-op tokens=1 ms=1' \
  'AGENT fix1a1 Source-reader tokens=1 ms=1' \
  'AGENT fix1a1 cycles:source-reader tokens=1 ms=1' \
  'AGENT fix1a1 cycles:implementation-worker tokens=1 ms=1' \
  'AGENT fix1a1 * tokens=1 ms=1' \
  'AGENT implementation-reviewer-opus fix1a1 tokens=1 ms=1' \
  'AGENT fix1a1 implementation-reviewer-opus tokens=1 tools=3 ms=1' \
  'AGENT fix1a1 implementation-reviewer-opus done tokens=1 ms=1' \
  'AGENT fix1a1 implementation-reviewer-opus tokens=1' \
  'AGENT tokens=1 ms=1' \
  'AGENT fix1a1 source-reader tokens=1 ms=1 extra' \
  'AGENT fix1a1 source-reader ms=1 tokens=1' \
  'AGENT fix1a1 source-reader tokens=-1 ms=1' \
  'AGENT fix1a1 source-reader tokens=1 ms=-1' \
  'AGENT fix1a1 source-reader tokens=no ms=1' \
  'AGENT fix1a1 source-reader tokens=1 ms=no' \
  'AGENT fix1a1 source-reader tokens= ms=1' \
  'AGENT fix1a1 source-reader tokens=1 ms=' \
  'AGENT fix1a1 unknown-agent tokens=1 ms=1' \
  'AGENT source-reader source-reader tokens=1 ms=1' \
  'AGENT -bad source-reader tokens=1 ms=1' \
  'AGENT _bad source-reader tokens=1 ms=1' \
  'AGENT a=b source-reader tokens=1 ms=1' \
  'AGENT a.b source-reader tokens=1 ms=1' \
  'AGENT a/b source-reader tokens=1 ms=1' \
  "AGENT ${id96}x source-reader tokens=1 ms=1" \
  'AGENT  fix1a1 source-reader tokens=1 ms=1' \
  'AGENT fix1a1 source-reader tokens=1 ms=1 ' \
  $'AGENT fix1a1 source-reader tokens=1 ms=1\t' \
  ' AGENT fix1a1 source-reader tokens=1 ms=1' \
  $'\tAGENT fix1a1 source-reader tokens=1 ms=1' \
  $' \tAGENT tokens=1 ms=1' \
  $'AGENT\tfix1a1 source-reader tokens=1 ms=1' \
  $'AGENT\vfix1a1 source-reader tokens=1 ms=1' \
  'AGENT'; do
  cp "$S/state.md" "$T/agent-before"
  cp "$S/ledger_rejected.txt" "$T/rejected-before"
  run_result 1 "$agent_failure" 'P1-c3/c5 malformed AGENT' "$CP" ledger "$S" "$payload"
  [[ "$out" == "$agent_failure" ]] || bad 'P1-c6 exact AGENT failure'
  cmp -s "$S/state.md" "$T/agent-before" || bad 'P1-c6 rejected AGENT changed state'
  rejected=$(tail -n 1 "$S/ledger_rejected.txt")
  stamp=${rejected%% *}
  [[ "$stamp" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]] || bad 'P1-c6 rejected timestamp'
  printf '%s bytes=%s %s\n' "$stamp" "$(LC_ALL=C printf '%s' "$payload" | wc -c)" "$payload" >> "$T/rejected-before"
  cmp -s "$S/ledger_rejected.txt" "$T/rejected-before" || bad 'P1-c6 payload not preserved exactly once'
  ok
done
mv "$S/ledger_rejected.txt" "$T/rejected-saved"
mkdir "$S/ledger_rejected.txt"
run_result 1 'FAIL ledger: cannot preserve rejected payload' 'P1-c6 preservation failure' "$CP" ledger "$S" 'AGENT bad'
[[ "$out" == 'FAIL ledger: cannot preserve rejected payload' ]] || bad 'preservation failure text'
cmp -s "$S/state.md" "$T/agent-before" || bad 'preservation failure changed state'
ok
rmdir "$S/ledger_rejected.txt"
mv "$T/rejected-saved" "$S/ledger_rejected.txt"


# Local ledger contract: named cases, exact append or exact preserved rejection.
local_failure='FAIL ledger: expected LOCAL <id> <cmd>/<alias> exit=<0-999> ms=<n|?> sha=<12hex|->'
anchors_failure='FAIL ledger: expected ANCHORS <id> ok=<n> bad=<n> answers=<n> verdict=<pass|discard|error>'
screen_failure='FAIL ledger: expected SCREEN <id> <clear|blocked|failed> files=<n> hits=<n> unscreened=<n> calls=<0-9999> ms=<n|?>'
gate_failure='FAIL ledger: expected GATE <label>-SENSITIVE <id> trigger=<a-e> paths=<n> classes=<pii,client,corporate,secret|->'
local_ledger_case() {
  local label="$1" payload="$2" failure="${3:-}" rejected stamp
  cp "$S/state.md" "$T/local-before"
  cp "$S/ledger_rejected.txt" "$T/local-rejected-before"
  if [[ -z "$failure" ]]; then
    run_result 0 '' "$label" "$CP" ledger "$S" "$payload"
    [[ -z "$out" ]] || bad "$label unexpected output"
    printf '%s\n' "$payload" >> "$T/local-before"
  else
    run_result 1 "$failure" "$label" "$CP" ledger "$S" "$payload"
    [[ "$out" == "$failure" ]] || bad "$label exact failure"
    rejected=$(tail -n 1 "$S/ledger_rejected.txt"); stamp=${rejected%% *}
    [[ "$stamp" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]] || bad "$label timestamp"
    printf '%s bytes=%s %s\n' "$stamp" "$(LC_ALL=C printf '%s' "$payload" | wc -c)" "$payload" >> "$T/local-rejected-before"
  fi
  cmp -s "$S/state.md" "$T/local-before" || bad "$label state bytes"
  cmp -s "$S/ledger_rejected.txt" "$T/local-rejected-before" || bad "$label preserved payload count/bytes"
  printf 'PASS %s\n' "$label"; ok
}
local_ledger_case K-01 'LOCAL x chat/gemma exit=0 ms=1 sha=0123456789ab'
local_ledger_case K-02 'AGENT x local:gemma tokens=1 ms=1' "$agent_failure"
local_ledger_case K-03 'LOCAL x bogus/gemma exit=0 ms=1 sha=-' "$local_failure"
local_ledger_case K-04 'LOCAL x chat/bogus exit=0 ms=1 sha=-' "$local_failure"
local_ledger_case K-05 'LOCAL x chat/gemma exit=0 ms=1 sha=0123456789a' "$local_failure"
local_ledger_case K-06 'LOCAL x chat/gemma exit=0 ms= sha=-' "$local_failure"
local_ledger_case K-07 'LOCAL x summarise/gemma exit=255 ms=? sha=-'
local_ledger_case K-08 'ANCHORS x ok=1 bad=0 answers=1 verdict=pass'
local_ledger_case K-09 'SCREEN x clear files=1 hits=0 unscreened=0 calls=3 ms=1'
local_ledger_case K-10 'GATE APPROVER-GATE-SENSITIVE x trigger=a paths=1 classes=pii,secret'
local_ledger_case K-11 'LOCAL x screen/gemma exit=0 ms=1 sha=-' "$local_failure"
local_ledger_case K-12 'SCREEN x clear files=1 hits=0 unscreened=0 calls=10000 ms=1' "$screen_failure"
local_ledger_case K-12-free-text 'GATE PASS bwrap=0'
local_ledger_case K-12-other-gate 'GATE arbitrary free-text note'
local_ledger_case K-14 'LOCAL x project/- exit=0 ms=1 sha=0123456789ab'
local_ledger_case K-14-rejected 'LOCAL x project/gemma exit=0 ms=1 sha=0123456789ab' "$local_failure"
local_ledger_case K-08-malformed 'ANCHORS x ok=1 bad=0 answers=1 verdict=unknown' "$anchors_failure"
local_ledger_case K-10-malformed 'GATE APPROVER-GATE-SENSITIVE x trigger=f paths=1 classes=-' "$gate_failure"
local_ledger_case K-10-label 'GATE 1-SENSITIVE x trigger=a paths=1 classes=-' "$gate_failure"
local_ledger_case K-07-leading-blank ' LOCAL x chat/gemma exit=0 ms=1 sha=-' "$local_failure"
local_ledger_case K-08-leading-tab $'\tANCHORS x ok=1 bad=0 answers=1 verdict=pass' "$anchors_failure"
local_ledger_case K-09-leading-blank ' SCREEN x clear files=1 hits=0 unscreened=0 calls=3 ms=1' "$screen_failure"

route_failure='FAIL ledger: expected ROUTE <id> status/<s> exit=<n|-> ms=<n|?> ver=<X.Y.Z[aN|bN|rcN]|-> pol=<h> or ROUTE <id> <row>/<r> exit=<n|-> ms=<n|?> would=<w> sha=<h>'
route_ref="$HERE/../../cycle-plan/reference"
if [[ ! -x /usr/bin/python3 ]]; then
  bad 'route-stand-in requires executable /usr/bin/python3 for its #!/usr/bin/python3 -B shebang'
fi
mkdir "$T/route-set"
touch "$T/route-set/state.md"
printf 'hub\t%s\n' "$T/root" > "$T/route-set/repos.tsv"
route_signal=$(CYCLE_PYTHON="${CYCLE_PYTHON:-python3}" CYCLE_ROUTER=shadow CYCLE_ROUTER_PYTHON="$route_ref/fixtures/route/stub_router.py" \
  CYCLE_ROUTER_STATE="$T/router-state" CYCLE_ROUTER_CLASS=synthetic CYCLE_ROUTER_POLICY='' \
  CYCLE_HUB_ROOT="$T/root" CYCLE_SCRATCH_ROOT="$T" CYCLE_ROUTER_TIMEOUT=1 \
  ROUTE_STUB_LOG="$T/route-calls" ROUTE_STUB_CASE='{"version":{"sigkill":true}}' \
  "$route_ref/tier_route.sh" status "$T/route-set" killed)
[[ "$route_signal" =~ ^ROUTE\ killed\ status/unavailable\ exit=99\ ms=[0-9]+\ ver=-\ pol=-$ ]] || bad 'ROUTE stand-in status'
(( ${#route_signal} < 160 )) || bad "ROUTE stand-in line length"
local_ledger_case route-stand-in "$route_signal"
local_ledger_case route-ok 'ROUTE preflight status/ok exit=0 ms=7 ver=0.22.2 pol=0123456789ab'
route_rc='ROUTE preflight status/ok exit=0 ms=7 ver=0.25.0rc1 pol=0123456789ab'
local_ledger_case route-rc "$route_rc"
local_ledger_case route-malformed-version "${route_rc/rc1/rc}" "$route_failure"
local_ledger_case route-unavailable 'ROUTE preflight status/unavailable exit=- ms=2 ver=- pol=-'
route_agree='ROUTE attempt extract/agree exit=0 ms=2 would=codex/gpt-6.2-sol/medium sha=0123456789ab'
local_ledger_case route-agree "$route_agree"
local_ledger_case route-printable-model "${route_agree/gpt-6.2-sol/gpt-6.3-astra_x}"
local_ledger_case route-long 'ROUTE attempt extract/differ exit=0 ms=2 would=long sha=0123456789ab'
local_ledger_case route-nofamily 'ROUTE attempt plan-review/nofamily exit=- ms=? would=- sha=-'
local_ledger_case route-free-text 'note: ROUTE x'
local_ledger_case route-verdict "${route_agree/agree/unknown}" "$route_failure"
local_ledger_case route-status-row-field 'ROUTE x status/ok exit=0 ms=2 would=- pol=-' "$route_failure"
local_ledger_case route-four-part "${route_agree/\/medium sha=/\/medium\/x sha=}" "$route_failure"
local_ledger_case route-row-version "${route_agree/would=/ver=}" "$route_failure"
local_ledger_case route-negative-exit "${route_agree/exit=0/exit=-9}" "$route_failure"
local_ledger_case route-large-exit "${route_agree/exit=0/exit=1000}" "$route_failure"
local_ledger_case route-short-sha "${route_agree%b}" "$route_failure"
local_ledger_case route-long-sha "${route_agree}c" "$route_failure"
local_ledger_case route-uppercase-sha "${route_agree%b}B" "$route_failure"
local_ledger_case route-long-row "${route_agree/extract/abcdefghijklmnopq}" "$route_failure"
local_ledger_case route-invalid-id "${route_agree/attempt/attempt.1}" "$route_failure"
route_two_part=${route_agree/\/medium/}
[[ "$route_two_part" != "$route_agree" && "$route_two_part" == *" would=codex/gpt-6.2-sol "* ]] || exit 1
local_ledger_case route-two-part "$route_two_part" "$route_failure"
local_ledger_case route-esc-model "${route_agree/gpt-6/gpt$'\x1b'-6}" "$route_failure"
local_ledger_case route-del-model "${route_agree/gpt-6/gpt$'\x7f'-6}" "$route_failure"
local_ledger_case route-non-ascii-model "${route_agree/gpt-6/gpt$'\xc3\xa9'-6}" "$route_failure"
local_ledger_case route-empty-would "${route_agree/codex\/gpt-6.2-sol\/medium/}" "$route_failure"
local_ledger_case route-trailing-space "$route_agree " "$route_failure"
local_ledger_case route-missing-field "${route_agree% sha=*}" "$route_failure"
local_ledger_case route-field-order "${route_agree/exit=0 ms=2/ms=2 exit=0}" "$route_failure"
local_ledger_case route-leading-space " $route_agree" "$route_failure"
local_ledger_case route-leading-tab $'\t'"$route_agree" "$route_failure"

# K preservation failure: the reserved LOCAL path must leave state untouched.
cp "$S/state.md" "$T/local-before"
mv "$S/ledger_rejected.txt" "$T/rejected-saved"
mkdir "$S/ledger_rejected.txt"
run_result 1 'FAIL ledger: cannot preserve rejected payload' 'K-local-preservation-failure' "$CP" ledger "$S" 'LOCAL bad'
[[ "$out" == 'FAIL ledger: cannot preserve rejected payload' ]] || bad 'K-local-preservation-failure exact output'
cmp -s "$S/state.md" "$T/local-before" || bad 'K-local-preservation-failure changed state'
rmdir "$S/ledger_rejected.txt"
mv "$T/rejected-saved" "$S/ledger_rejected.txt"
printf 'PASS K-local-preservation-failure\n'; ok

# P1-c7: earlier checks win even when an AGENT payload is also malformed.
printf -v payload 'AGENT %0155d' 0
run_result 1 'FAIL ledger line 161 bytes' 'AGENT size precedence' "$CP" ledger "$S" "$payload"
run_result 1 'FAIL ledger: exactly one line' 'AGENT multiline precedence' "$CP" ledger "$S" "$payload"$'\nsecond'
run_result 1 'FAIL ledger: placeholder remains' 'AGENT placeholder precedence' "$CP" ledger "$S" 'AGENT {{pending}}'
run_result 0 '' 'non-AGENT first word unchanged' "$CP" ledger "$S" 'NOTE AGENT malformed'
run_result 0 '' 'AGENT prefix is not first word' "$CP" ledger "$S" 'AGENTish malformed'
make_state
before=$(sha256sum < "$S/state.md")
last_pointer=$(cat "$CYCLE_CHECKPOINT_REGISTRY/fixture-session.path")
files_before=$(printf '%s\n' "$S"/checkpoint*.md)
run_result 1 'FAIL expected stage FILED, RESUME has launched' 'expected-stage mismatch' "$CP" write "$S" --expect stage=FILED
[[ "$(sha256sum < "$S/state.md")" == "$before" && "$(cat "$CYCLE_CHECKPOINT_REGISTRY/fixture-session.path")" == "$last_pointer" && "$(printf '%s\n' "$S"/checkpoint*.md)" == "$files_before" ]] || bad 'mismatch wrote evidence'
ok
printf '{{pending}}\n{{second}}\n' > "$S/frozen.md"
run_result 1 'FAIL assert-frozen:' 'unfrozen prompt fails' "$CP" write "$S" --assert-frozen @S/frozen.md
[[ "$out" == *'has 2 placeholder lines' ]] || bad 'placeholder count'
run_result 1 'FAIL assert-frozen:' 'missing frozen prompt fails' "$CP" write "$S" --assert-frozen @S/missing.md
[[ "$(sha256sum < "$S/state.md")" == "$before" && "$(printf '%s\n' "$S"/checkpoint*.md)" == "$files_before" ]] || bad 'frozen check wrote evidence'
ok
printf 'frozen prompt\n' > "$S/frozen.md"
run_result 0 CHECKPOINT 'frozen and stage match' "$CP" write "$S" --expect stage=launched --assert-frozen "$S/frozen.md"
[[ "$out" == *' stage=launched' ]] || bad 'stage result suffix'
read -r _ number _ _ _ <<< "$out"
[[ $(grep -c "^CHECKPOINT $number " "$S/state.md") == 1 ]] || bad 'write did not self append once'
receipt=$(tail -n 1 "$S/state.md")
[[ "$receipt" == "$out "* && "${receipt##* }" == "$(sed -n 's/^UTC: //p' "$S/checkpoint$number.md")" ]] || bad 'receipt UTC mismatch'
run_result 1 'FAIL ledger: CHECKPOINT line already present' 'duplicate receipt' "$CP" ledger "$S" "$receipt"
run_result 1 'FAIL ledger: CHECKPOINT line already present' 'duplicate spacing' "$CP" ledger "$S" "${receipt/CHECKPOINT /CHECKPOINT  }"
run_result 1 'FAIL ledger: CHECKPOINT line already present' 'duplicate with changed suffix' "$CP" ledger "$S" "${receipt% *} another"
status_result 0 CURRENT 'matched snapshot current'
make_state
sed -i 's/^## LEDGER$/## History/' "$S/state.md"
run_result 1 'FAIL ledger: missing ## LEDGER after RESUME' 'check missing ledger heading' "$CP" status "$S" --check
[[ "$out" == 'FAIL ledger: missing ## LEDGER after RESUME' ]] || bad 'missing ledger check failure text'
ok
files_before=$(printf '%s\n' "$S"/checkpoint*.md)
run_result 1 'FAIL ledger: missing ## LEDGER' 'missing ledger heading' "$CP" write "$S"
[[ "$(printf '%s\n' "$S"/checkpoint*.md)" == "$files_before" ]] || bad 'missing ledger published snapshot'
ok
make_state
run_result 0 CHECKPOINT 'before failed rewrite' "$CP" write "$S"
status_result 0 CURRENT 'before failed rewrite current'
files_before=$(printf '%s\n' "$S"/checkpoint*.md)
last_pointer=$(cat "$CYCLE_CHECKPOINT_REGISTRY/fixture-session.path")
snapshot_before=$(sha256sum < "$last_pointer")
sed -i 's/^Cursor:.*/Cursor: broken/' "$S/state.md"
run_result 1 FAIL 'failed rewrite validation' "$CP" status "$S" --check
run_result 1 FAIL 'direct write rejects failed rewrite' "$CP" write "$S"
[[ "$(printf '%s\n' "$S"/checkpoint*.md)" == "$files_before" ]] || bad 'failed rewrite snapshotted'
ok
[[ "$(cat "$CYCLE_CHECKPOINT_REGISTRY/fixture-session.path")" == "$last_pointer" ]] || bad 'failed rewrite changed pointer'
ok
[[ "$(sha256sum < "$last_pointer")" == "$snapshot_before" ]] || bad 'failed rewrite changed snapshot'
ok
sed -i 's/^Cursor:.*/Cursor: round=1 attempt=1 item=none stage=launched/' "$S/state.md"
status_result 0 CURRENT 'previous snapshot stays current'
sed -i 's/check monitor1/check all tasks/' "$S/state.md"
run_result 0 'VALID RESUME' 'repaired rewrite validation' "$CP" status "$S" --check
run_result 0 CHECKPOINT 'repaired rewrite write' "$CP" write "$S"
status_result 0 CURRENT 'fresh rewrite and write supersede'
# Both hook branches append once; absent registration remains inert.
make_state
before=$(sha256sum < "$S/state.md")
hook "$INJECT" '{"session_id":"no-registration","hook_event_name":"SessionStart","source":"compact"}' 0 silent
[[ "$(sha256sum < "$S/state.md")" == "$before" && ! -e "$CYCLE_CHECKPOINT_REGISTRY/no-registration.path" ]] || bad 'unregistered hook wrote'
ok
run_result 0 CHECKPOINT 'hook current fixture' "$CP" write "$S"
hook "$INJECT" "$compact" 0 inject
[[ $(grep -c '^resumed after compaction' "$S/state.md") == 1 ]] || bad 'readable hook duplicate'
grep -Eq '^resumed after compaction [0-9T:Z-]+: checkpoint [0-9]+ CURRENT$' "$S/state.md" || bad 'current hook receipt'
readable_output=$out
ok
query_result 0 "$(tail -n 1 "$S/state.md")" last "$S" 'resumed after compaction '
make_state
sed -i 's/check monitor1/check all tasks/' "$S/state.md"
hook "$INJECT" "$compact" 0 stale
grep -Eq '^resumed after compaction [0-9T:Z-]+: checkpoint [0-9]+ STALE$' "$S/state.md" || bad 'stale hook receipt'
ok
make_state
printf -v long '%161s' x
sed -i "s/^Next:.*/Next: $long/" "$S/state.md"
hook "$INJECT" "$compact" 0 inject
fallback_output=$out
file=$(cat "$CYCLE_CHECKPOINT_REGISTRY/fixture-session.path")
digest=$(sha256sum < "$file"); digest=${digest%% *}
expected=$(
  printf 'Checkpoint: %s\nSHA256: %s\n' "$file" "$digest"
  printf 'STALE snapshot fallback: current RESUME unreadable; repair and verify before continuing.\n'
  cat -- "$file"
  printf '%s\n' \
    'Re-entry: invoke cycle-checkpoint resume, then re-invoke the named cycle skill via the Skill tool before cycle work.' \
    'Verify the supervisor model and $CLAUDE_EFFORT against the pinned supervisor tier; retain all worker pins.' \
    'Check every listed in-flight task first; codex: run explicit_run.sh peek "$S" <id>; on live, wait on the existing run and never relaunch; on settled or gone, hand back to the owning cycle for explicit_run.sh status; neither invalidates an attempt; held stops for the approver; other kinds: their own completion contract.' \
    'Validate current RESUME and frozen identities; continue from the last completed stage under the cycle gates.'
)
[[ "$out" == "$expected" ]] || bad 'fallback hook output changed'
ok
[[ $(grep -c '^resumed after compaction' "$S/state.md") == 1 ]] || bad 'fallback hook duplicate'
ok
grep -Eq '^resumed after compaction [0-9T:Z-]+: checkpoint [0-9]+ fallback$' "$S/state.md" || bad 'fallback hook receipt'
ok
# chmod 444 failure, for each branch, preserves every pre-existing output line.
for branch in readable fallback; do
  make_state
  expected=$readable_output
  if [[ "$branch" == fallback ]]; then
    sed -i "s/^Next:.*/Next: $long/" "$S/state.md"
    expected=$fallback_output
  fi
  chmod 444 "$S/state.md"
  hook "$INJECT" "$compact" 0 inject
  chmod 600 "$S/state.md"
  [[ $(grep -c '^ledger append failed: ' <<< "$out") == 1 && "$(sed '/^ledger append failed: /d' <<< "$out")" == "$expected" ]] || bad 'hook append failure changed output'
  [[ $(grep -c '^resumed after compaction' "$S/state.md") == 0 ]] || bad 'failed hook appended'
  ok
done
make_state
run_result 0 CHECKPOINT 'publication append-failure fixture' "$CP" write "$S"
chmod 444 "$S/state.md"
run_result 1 'FAIL ledger append: checkpoint' 'snapshot retained on append failure' "$CP" write "$S"
chmod 600 "$S/state.md"
kept=$(cat "$CYCLE_CHECKPOINT_REGISTRY/fixture-session.path")
[[ -f "$kept" && "$out" == *"${kept##*/} kept, append it via ledger" ]] || bad 'published snapshot not retained'
number=${kept##*/checkpoint}; number=${number%.md}
digest=$(sha256sum < "$kept"); digest=${digest%% *}
run_result 0 '' 'manual append recovery' "$CP" ledger "$S" "CHECKPOINT $number $digest checkpoint$number.md"
status_result 0 CURRENT 'retained snapshot current'


# session_budget.sh / usage_report.sh (1.3.0): advisory, read-only, never fail the caller
PY="${CYCLE_PYTHON:-python3}"
cfg="$T/cfg"; mkdir -p "$cfg/projects/slug"
tr_line() { printf '{"type":"%s","timestamp":"%s","isSidechain":%s,"message":{"usage":{"input_tokens":%s,"cache_creation_input_tokens":0,"cache_read_input_tokens":%s}}}\n' "$@"; }
{ tr_line assistant 2026-09-23T08:00:00Z false 10 40000
  tr_line user 2026-09-23T09:00:00Z false 0 0
  printf '{"type":"system","subtype":"compact_boundary","timestamp":"2026-09-23T09:10:00Z"}\n'
  printf 'not json\n'
  tr_line assistant 2026-09-23T09:20:00Z false 5 159995
  tr_line assistant 2026-09-23T12:00:00Z false 5 20000
  tr_line assistant 2026-09-23T12:05:00Z true 10 900000; } > "$cfg/projects/slug/budget-session.jsonl"
budget() { env CLAUDE_CONFIG_DIR="$cfg" CLAUDE_CODE_SESSION_ID="$1" CYCLE_PYTHON="$PY" "${@:2}" "$HERE/session_budget.sh" ${BS:-}; }
check_budget_iterations() {
  local label=$1 expected=$2 iterations=${3-}
  printf '{"type":"assistant","message":{"usage":{"input_tokens":10000,"cache_creation_input_tokens":100000,"cache_read_input_tokens":200000%s}}}\n' \
    "${iterations:+,\"iterations\":$iterations}" > "$cfg/projects/slug/budget-iterations.jsonl"
  budget budget-iterations env -u CYCLE_BUDGET_CONTEXT -u CYCLE_BUDGET_HOURS > "$T/budget.out"
  cmp -s "$T/budget.out" <(printf '%s\n' "$expected") || bad "budget iterations $label: $(cat "$T/budget.out")"
  ok
}
top_budget='BUDGET handoff context=310k active=0.0h compactions=0 idle_compactions=0 delta=none reason=context>300k'
first_message='{"type":"message","input_tokens":5000}'
last_message='{"type":"message","input_tokens":2000,"cache_creation_input_tokens":4000,"cache_read_input_tokens":8000}'
advisor='{"type":"advisor_message","input_tokens":90000}'
check_budget_iterations interleaved 'BUDGET ok context=14k active=0.0h compactions=0 idle_compactions=0 delta=none' "[$first_message,$advisor,$last_message,$advisor]"
check_budget_iterations message-only 'BUDGET ok context=14k active=0.0h compactions=0 idle_compactions=0 delta=none' "[$first_message,$last_message]"
check_budget_iterations advisor-only "$top_budget" "[$advisor]"
check_budget_iterations absent "$top_budget"
check_budget_iterations empty "$top_budget" '[]'
check_budget_iterations non-list "$top_budget" "$last_message"
check_budget_iterations non-object 'BUDGET ok context=14k active=0.0h compactions=0 idle_compactions=0 delta=none' "[$last_message,null]"
check_budget_iterations missing-counters 'BUDGET ok context=5k active=0.0h compactions=0 idle_compactions=0 delta=none' "[$first_message]"
check_budget_iterations null-counter 'BUDGET ok context=8k active=0.0h compactions=0 idle_compactions=0 delta=none' "[$first_message,{\"type\":\"message\",\"input_tokens\":null,\"cache_read_input_tokens\":8000}]"
check_budget_iterations invalid-counter "$top_budget" "[$first_message,{\"type\":\"message\",\"input_tokens\":\"bad\"}]"
check_budget_iterations all-missing "$top_budget" '[{"type":"message"}]'
check_budget_iterations all-null "$top_budget" '[{"type":"message","input_tokens":null,"cache_creation_input_tokens":null,"cache_read_input_tokens":null}]'
check_budget_iterations empty-last-message "$top_budget" "[$first_message,{\"type\":\"message\"}]"
check_budget_iterations int-zero 'BUDGET ok context=0k active=0.0h compactions=0 idle_compactions=0 delta=none' "[$first_message,{\"type\":\"message\",\"input_tokens\":0}]"
out=$(budget budget-session); [[ "$out" == 'BUDGET ok context=20k active=0.4h compactions=1 idle_compactions=0 delta=none' ]] || bad "budget ok: $out"; ok
out=$(budget budget-session CYCLE_BUDGET_CONTEXT=15000); [[ "$out" == 'BUDGET handoff context=20k active=0.4h compactions=1 idle_compactions=0 delta=none reason=context>15k' ]] || bad "budget context: $out"; ok
out=$(budget budget-session CYCLE_BUDGET_HOURS=0.2); [[ "$out" == *"handoff"*"reason=active>0.2h" ]] || bad "budget hours: $out"; ok
tr_line assistant 2026-09-23T12:00:00Z false 5 299995 > "$cfg/projects/slug/budget-at-cap.jsonl"
out=$(budget budget-at-cap env -u CYCLE_BUDGET_CONTEXT -u CYCLE_BUDGET_HOURS)
[[ "$out" == 'BUDGET ok context=300k active=0.0h compactions=0 idle_compactions=0 delta=none' ]] || bad "budget at default cap: $out"; ok
tr_line assistant 2026-09-23T12:00:00Z false 6 299995 > "$cfg/projects/slug/budget-over-cap.jsonl"
out=$(budget budget-over-cap env -u CYCLE_BUDGET_CONTEXT -u CYCLE_BUDGET_HOURS)
[[ "$out" == 'BUDGET handoff context=300k active=0.0h compactions=0 idle_compactions=0 delta=none reason=context>300k' ]] || bad "budget over default cap: $out"; ok
out=$(budget missing-session); [[ "$out" == 'BUDGET unknown transcript matches=0' ]] || bad "budget missing: $out"; ok
out=$(budget '../slug/x'); [[ "$out" == 'BUDGET unknown no session id' ]] || bad "budget id: $out"; ok
make_state; before=$(wc -l < "$S/state.md")
out=$(BS="$S" budget budget-session); tail -1 "$S/state.md" | grep -q 'BUDGET ok context=20k' && [ "$(wc -l < "$S/state.md")" -eq $((before + 1)) ] || bad 'budget not ledgered'; ok
out=$(BS="$T/nowhere" budget budget-session; echo "rc=$?"); [[ "$out" == *'ledger append failed'*'rc=0' ]] || bad "budget ledger failure: $out"; ok
U="$T/usage"; us="$U/review-cycle/2026-09-23_fixture"; old="$U/plan-cycle/2026-09-01_old"; mkdir -p "$us" "$old"
printf 'Cycle: review-cycle\n## LEDGER\nAGENT review1a1 implementation-reviewer-opus tokens=1200 ms=5\nAGENT review1a2 implementation-reviewer-opus tokens=? ms=?\nADJUDICATED review1 reviewer=opus sustained=2 total=3\nBUDGET ok context=90k active=1.0h compactions=0\nBUDGET handoff context=160k active=2.0h compactions=1 idle_compactions=0 delta=+70k reason=context>150k\nresumed after compaction x: checkpoint 1 CURRENT\n' > "$us/state.md"
printf 'OpenAI Codex v0.156.1\n--------\nmodel: gpt-6.2-sol\nreasoning effort: high\n--------\nuser\ntokens used\n9\ncodex\ntokens used\n1,234\n' > "$us/helper1a1_stdout.log"
printf 'Cycle: plan-cycle\n## LEDGER\n' > "$old/state.md"
printf 'x' > "$old/round1a1_second_opinion.md"; printf 'x' > "$old/draft1a1_document.md"; printf 'OpenAI Codex v0.153.4\n--------\nmodel: gpt-6-astra\nreasoning effort: xhigh\n--------\n' > "$old/draft1a1_stdout.log"
printf 'F1 — SUSTAINED — a\nF2 — NOT-LANDED — b\nF3 — SUSTAINED-AS-MODIFIED — c\n' > "$old/round1_adjudication.md"
haiku="$U/review-cycle/2026-10-08_haiku"; mkdir -p "$haiku"
printf 'Cycle: review-cycle\n## LEDGER\nAGENT collect1a1 evidence-collector tokens=1000 ms=1200\nAGENT collect2a1 evidence-collector tokens=2000 ms=300\nAGENT collect3a1 evidence-collector tokens=900\nAGENT read1a1 source-reader tokens=400 ms=?\nAGENT read2a1 source-reader tokens=? ms=200\nAGENT read3a1 source-reader tokens=600 ms=800\nAGENT historic1a1 historic-worker tokens=300\nAGENT historic2a1 historic-worker tokens=700 ms=?\n' > "$haiku/state.md"
out=$(CYCLE_PYTHON="$PY" "$HERE/usage_report.sh" "$U")
grep -qxF '| 2026-09-23_fixture | review-cycle | 1 | 1,234 | 2 | ? | 2/3 | 160k | 1 |' <<<"$out" || bad "usage ledger row: $out"; ok
grep -qxF '| 2026-09-01_old | plan-cycle | 1 | ? | 1* | ? | 2/? | ? | 0 |' <<<"$out" || bad "usage fallback row: $out"; ok
grep -qxF '| implementation-reviewer-opus | 2 | ≥1,200 | 1 | ≥5 | 1 |' <<<"$out" && grep -qxF '| gpt-6.2-sol high | 1 | 1,234 | 0 |' <<<"$out" && grep -qxF '| gpt-6-astra xhigh | 1 | ? | 1 |' <<<"$out" || bad "usage lanes: $out"; ok
grep -qxF '| (untokened, pre-ledger) | 1 | ? | 1 | ? | 1 |' <<<"$out" || bad "usage pre-ledger lane: $out"; ok
grep -qxF '| evidence-collector | 3 | 3,900 | 0 | ≥1,500 | 1 |' <<<"$out" || bad "usage collector lane: $out"; ok
grep -qxF '| source-reader | 3 | ≥1,000 | 1 | ≥1,000 | 1 |' <<<"$out" || bad "usage reader lane: $out"; ok
grep -qxF '| historic-worker | 2 | 1,000 | 0 | ? | 2 |' <<<"$out" || bad "usage historic worker lane: $out"; ok
grep -qxF '| 2026-10-08_haiku | review-cycle | 0 | 0 | 8 | ? | ?/? | ? | 0 |' <<<"$out" || bad "usage haiku set: $out"; ok
mix="$U/plan-cycle/2026-09-24_mixed"; prose="$U/plan-cycle/2026-09-25_prose"; mkdir -p "$mix" "$prose"
printf 'Cycle: plan-cycle\n## LEDGER\nAGENT draft2a1 plan-drafter tokens=500 ms=9\nADJUDICATED round2_adjudication reviewer=astra sustained=1 total=1\n' > "$mix/state.md"
printf 'x' > "$mix/round1a1_second_opinion.md"; printf 'x' > "$mix/draft2a1_design.md"
printf 'F1 — SUSTAINED — a\nF2 — REJECTED — b\n' > "$mix/round1_adjudication.md"; printf 'prose only\n' > "$mix/round2_adjudication.md"
printf 'Cycle: plan-cycle\n## LEDGER\n' > "$prose/state.md"; printf 'We sustain F1.\n' > "$prose/round1_adjudication.md"
out=$(CYCLE_PYTHON="$PY" "$HERE/usage_report.sh" --since 2026-09-24 "$U")
grep -qxF '| 2026-09-24_mixed | plan-cycle | 0 | 0 | 2* | ? | 2/? | ? | 0 |' <<<"$out" || bad "usage mixed ledger+files: $out"; ok
grep -qxF '| 2026-09-25_prose | plan-cycle | 0 | 0 | 0 | 0 | ?/? | ? | 0 |' <<<"$out" || bad "usage prose adjudication unknown: $out"; ok
grep -qxF '| plan-drafter | 1 | 500 | 0 | 9 | 0 |' <<<"$out" || bad "usage complete time: $out"; ok
out=$(CYCLE_PYTHON="$PY" "$HERE/usage_report.sh" --since 2026-09-10 "$U" "$us"); grep -c '^| 2026-' <<<"$out" | grep -qx 4 || bad "usage since/dedup: $out"; ok
CYCLE_PYTHON="$PY" "$HERE/usage_report.sh" >/dev/null 2>&1 && bad 'usage without a root succeeded'; ok



# U-01..U-03: local accounting stays independent of both frontier lanes.
ul="$T/usage-local"; mkdir -p "$ul"
cp "$us/helper1a1_stdout.log" "$ul/helper1a1_stdout.log"
printf 'Cycle: review-cycle\n## LEDGER\nAGENT review1a1 implementation-reviewer-opus tokens=1200 ms=5\n' > "$ul/state.md"
frontier_before=$(CYCLE_PYTHON="$PY" "$HERE/usage_report.sh" "$ul" | sed -n '/^| codex lane/,$p')
printf 'LOCAL x chat/gemma exit=0 ms=7 sha=-\nLOCAL y chat/gemma exit=1 ms=11 sha=-\n' >> "$ul/state.md"
for case_id in U-01 U-02 U-03; do
  case "$case_id" in
    U-01) calls=2 ;;
    U-02) calls=5; printf 'SCREEN x failed files=1 hits=0 unscreened=1 calls=3 ms=13\n' >> "$ul/state.md" ;;
    U-03) calls=5; printf 'LOCAL z project/- exit=0 ms=1 sha=0123456789ab\n' >> "$ul/state.md" ;;
  esac
  out=$(CYCLE_PYTHON="$PY" "$HERE/usage_report.sh" "$ul")
  grep -qxF '| set | cycle | codex runs | codex tokens | claude calls | claude tokens | sustained/total | peak ctx | resumes | local calls |' <<<"$out" || bad "$case_id local calls column"
  grep -qxF "| usage-local | review-cycle | 1 | 1,234 | 1 | 1,200 | ?/? | ? | 0 | $calls |" <<<"$out" || bad "$case_id local calls"
  grep -qxF '| chat/gemma | 2 | 1 | 18 | 0 |' <<<"$out" || bad "$case_id local ms/exits"
  local_table=$(sed -n '/^Local lane/,$p' <<<"$out")
  grep -qxF 'Local lane — tokens: n/a (energy model)' <<<"$local_table" || bad "$case_id energy model"
  grep -qxF '| local lane (cmd/alias) | calls | non-zero exits | ms | records without ms |' <<<"$local_table" || bad "$case_id local columns"
  [[ $(grep -c tokens <<<"$local_table") == 1 ]] || bad "$case_id local tokens"
  frontier_after=$(sed -n '/^| codex lane/,/^Local lane/{ /^Local lane/d; p; }' <<<"$out")
  [[ "$frontier_before" == "$frontier_after" ]] || bad "$case_id frontier totals changed"
  if [[ "$case_id" != U-01 ]]; then
    grep -qxF '| screen/gemma | 3 | 1 | 13 | 0 |' <<<"$out" || bad "$case_id screen calls/failures"
  fi
  if [[ "$case_id" == U-03 ]]; then
    grep -qxF '| project/- | no call | 0 | 1 | 0 |' <<<"$out" || bad "$case_id project no call"
  fi
  printf 'PASS %s\n' "$case_id"; ok
done
# A ledger can contain a projection alias that checkpoint.sh would refuse.
printf 'LOCAL z project/gemma exit=0 ms=1 sha=-\n' >> "$ul/state.md"
out=$(CYCLE_PYTHON="$PY" "$HERE/usage_report.sh" "$ul")
grep -qxF '| project/gemma | no call | 0 | 1 | 0 |' <<<"$out" || bad 'U-03-project-alias label'
grep -qxF '| usage-local | review-cycle | 1 | 1,234 | 1 | 1,200 | ?/? | ? | 0 | 5 |' <<<"$out" || bad 'U-03-project-alias changed local calls'
printf 'PASS U-03-project-alias\n'; ok

# Mixed parent: every set gets the local column, including zero-call sets.
um="$T/usage-mixed-local"
mkdir -p "$um/review-cycle/with-local" "$um/review-cycle/without-local"
cp "$ul/state.md" "$um/review-cycle/with-local/state.md"
printf 'Cycle: review-cycle\n## LEDGER\n' > "$um/review-cycle/without-local/state.md"
out=$(CYCLE_PYTHON="$PY" "$HERE/usage_report.sh" "$um")
grep -qxF '| set | cycle | codex runs | codex tokens | claude calls | claude tokens | sustained/total | peak ctx | resumes | local calls |' <<<"$out" || bad 'U-mixed-local header'
grep -qxF '| without-local | review-cycle | 0 | 0 | 0 | 0 | ?/? | ? | 0 | 0 |' <<<"$out" || bad 'U-mixed-local zero row'
printf 'PASS U-mixed-local\n'; ok

out=$(CYCLE_PYTHON="$PY" "$HERE/usage_report.sh" "$um/review-cycle/without-local")
grep -qxF '| set | cycle | codex runs | codex tokens | claude calls | claude tokens | sustained/total | peak ctx | resumes |' <<<"$out" || bad 'U-no-local historical header'
if grep -q 'Local lane' <<<"$out"; then bad 'U-no-local unexpected local lane'; fi
printf 'PASS U-no-local\n'; ok

# Unknown time is per record, including zero-call screens and projections.
printf 'SCREEN y clear files=0 hits=0 unscreened=0 calls=0 ms=?\nLOCAL z project/- exit=0 ms=? sha=-\n' >> "$ul/state.md"
out=$(CYCLE_PYTHON="$PY" "$HERE/usage_report.sh" "$ul")
grep -qxF '| screen/gemma | 3 | 1 | ≥13 | 1 |' <<<"$out" || bad 'U-03 screen unknown ms'; ok
grep -qxF '| project/- | no call | 0 | ≥1 | 1 |' <<<"$out" || bad 'U-03 project unknown ms'; ok

# Isolated set: later canonical lines count; prose-prefixed lookalikes do not.
anchored="$T/usage-anchored/review-cycle/2026-10-10_anchored"; mkdir -p "$anchored"
cat > "$anchored/state.md" <<'EOF'
Cycle: review-cycle
## LEDGER
Synthetic usage fixture
AGENT anchor1a1 anchor-worker tokens=120 ms=7
AGENT anchor2a1 anchor-worker tokens=? ms=?
AGENT anchor3a1 anchor-legacy tokens=80
ADJUDICATED anchor_review reviewer=opus sustained=2 total=3
BUDGET ok context=40k active=1.0h compactions=0
x AGENT prefixed1a1 prefixed-worker tokens=9000 ms=9000
x AGENT prefixed-swapped prefixed2a1 tokens=8000 ms=8000
x ADJUDICATED prefixed_review reviewer=opus sustained=9 total=10
x BUDGET handoff context=900k active=2.0h compactions=1
EOF
out=$(CYCLE_PYTHON="$PY" "$HERE/usage_report.sh" "$T/usage-anchored")
grep -qxF '| 2026-10-10_anchored | review-cycle | 0 | 0 | 3 | ? | 2/3 | 40k | 0 |' <<<"$out" || bad "usage anchored set: $out"; ok
grep -qxF '| anchor-worker | 2 | ≥120 | 1 | ≥7 | 1 |' <<<"$out" || bad "usage anchored worker: $out"; ok
grep -qxF '| anchor-legacy | 1 | 80 | 0 | ? | 1 |' <<<"$out" || bad "usage anchored legacy: $out"; ok
for name in prefixed1a1 prefixed-worker prefixed-swapped prefixed2a1; do
  if grep -qF "| $name |" <<<"$out"; then bad "usage prefixed lane $name: $out"; fi
  ok
done

bash "$HERE/run_claim_corpus.sh"
bash "$HERE/run_bundle_corpus.sh"
printf 'ALL GREEN %s checks; max_hook_us=%s\n'  "$count" "$max_hook_us"
