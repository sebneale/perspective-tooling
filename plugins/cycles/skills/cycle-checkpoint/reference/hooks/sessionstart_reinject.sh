#!/usr/bin/env bash
set -euo pipefail
trap 'exit 0' EXIT
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$HERE/../checkpoint.sh"
cp_hook_input 2>/dev/null || exit 0
[[ "${CP_INPUT[hook_event_name]:-}" == SessionStart && "${CP_INPUT[source]:-}" == compact ]] || exit 0
cp_registered 2>/dev/null || exit 0
export CLAUDE_CODE_SESSION_ID="$CP_SESSION"
CYCLE_CLAIM_LOCK_WAIT=${CYCLE_CLAIM_LOCK_WAIT-2}
guard_message=''
if cp_guard >/dev/null; then
  guarded_set=$CP_SET
  cp_registered 2>/dev/null && [[ $CP_SET == "$guarded_set" ]] || exit 0
else
  rc=$?
  cp_owner_read
  if [[ -d "$CP_SET/.owner" && $CP_OWNER != "$CP_SESSION" ]]; then
    echo 'set owned by another session — stop; do not resume this cycle'
    exit 0
  elif [[ $rc == 5 ]]; then
    guard_message="ledger append skipped: lock busy"
  else
    guard_message="ledger append failed: $CP_WHY"
  fi
fi
cycle_kind=''
if cp_resume "$CP_SET/state.md"; then
  current_hash=$(cp_text_hash "$CP_BODY")
  freshness=CURRENT
  [[ "$current_hash" == "$CP_RESUME_HASH" ]] || freshness=STALE
  printf 'Checkpoint: %s\nSHA256: %s\nResume-SHA256: %s (snapshot %s, %s)\n' \
    "$CP_FILE" "$(cp_hash "$CP_FILE")" "$current_hash" "$CP_NUMBER" "$freshness"
  printf '%s\n' "$CP_BODY"
  cycle_kind=$(sed -n 's/^Cycle: //p' <<< "$CP_BODY")
else
  freshness=fallback
  printf 'Checkpoint: %s\nSHA256: %s\n' "$CP_FILE" "$(cp_hash "$CP_FILE")"
  printf 'STALE snapshot fallback: current RESUME unreadable; repair and verify before continuing.\n'
  cat -- "$CP_FILE"
fi
if [[ -n $guard_message ]]; then
  printf '%s\n' "$guard_message"
elif ! cp_ledger "resumed after compaction $(date -u +%FT%TZ): checkpoint $CP_NUMBER $freshness"; then
  printf 'ledger append failed: %s\n' "$CP_WHY"
else
  cp_beat
fi
case "$cycle_kind" in
  spec-cycle) cycle_skill='/cycle-spec' ;;
  plan-cycle) cycle_skill='/cycle-plan' ;;
  implementation-cycle) cycle_skill='/cycle-implement' ;;
  review-cycle) cycle_skill='/cycle-review' ;;
  *) cycle_skill='the named cycle skill' ;;
esac
printf '%s\n' \
  "Re-entry: invoke cycle-checkpoint resume, then re-invoke $cycle_skill via the Skill tool before cycle work." \
  'Verify the supervisor model and $CLAUDE_EFFORT against the pinned supervisor tier; retain all worker pins.' \
  'Check every listed in-flight task first; codex: run explicit_run.sh peek "$S" <id>; on live, wait on the existing run and never relaunch; on settled or gone, hand back to the owning cycle for explicit_run.sh status; neither invalidates an attempt; held stops for the approver; other kinds: their own completion contract.' \
  'Validate current RESUME and frozen identities; continue from the last completed stage under the cycle gates.'
