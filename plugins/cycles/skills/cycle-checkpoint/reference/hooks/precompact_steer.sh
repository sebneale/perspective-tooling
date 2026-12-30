#!/usr/bin/env bash
exec 2>/dev/null
set -euo pipefail
trap 'exit 0' EXIT
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
source "$HERE/checkpoint.sh"
cp_hook_input && [[ ${CP_INPUT[hook_event_name]:-} == PreCompact && ${CP_INPUT[trigger]:-} == auto ]] || exit 0
cp_registered || exit 0
export CLAUDE_CODE_SESSION_ID=$CP_SESSION
CYCLE_CLAIM_LOCK_WAIT=${CYCLE_CLAIM_LOCK_WAIT-2}
registered_set=$CP_SET
notice=''
if cp_guard >/dev/null; then
  cp_registered && [[ $CP_SET == "$registered_set" ]] || exit 0
else
  rc=$?
  cp_owner_read
  if [[ -d "$CP_SET/.owner" && $CP_OWNER != "$CP_SESSION" ]]; then
    echo 'set owned by another session — stop; do not resume this cycle'
    exit 0
  fi
  [[ $rc == 5 ]] || exit 0
  notice='ledger append skipped: lock busy'
fi
# cp_registered has validated and loaded the registered checkpoint.
quoted_body=$CP_BODY
guidance='STALE: repair RESUME first.'
checkpoint_notice=''
freshness=STALE
if cp_moved; then
  : # Keep the registered fields and repair guidance.
elif cp_fields; then
  quoted_body=$CP_BODY
  block_hash=$(cp_text_hash "$quoted_body")
  if [[ -z $notice && $block_hash != "$CP_RESUME_HASH" ]]; then
    # Keep errexit active inside the writer, including on I/O errors.
    set +e
    (set -e; cp_write_snapshot "$CP_SESSION") >/dev/null
    set -e
    cp_registered && [[ $CP_SET == "$registered_set" ]] || exit 0
    [[ $block_hash == "$CP_RESUME_HASH" ]] || checkpoint_notice='No checkpoint was registered.'
  fi
  if [[ $block_hash == "$CP_RESUME_HASH" ]]; then
    freshness=CURRENT
    guidance=''
  else
    guidance='The RESUME block in state.md is newer. Write a checkpoint first.'
  fi
elif cp_resume "$CP_SET/state.md" && [[ $(cp_text_hash "$CP_BODY") == "$CP_RESUME_HASH" ]]; then
  freshness=CURRENT
  quoted_body=$CP_BODY
  guidance='A path or hash that RESUME names has changed, so resume will ask for a repair.'
fi
if [[ -z $notice ]]; then
  if cp_ledger "auto-compaction $(date -u +%FT%TZ) checkpoint $CP_NUMBER $freshness"; then
    cp_beat || true
  else
    notice='Auto-compaction ledger line not written.'
  fi
fi
case "$(sed -n 's/^Cycle: //p' <<< "$quoted_body")" in
  spec-cycle) skill=/cycle-spec ;;
  plan-cycle) skill=/cycle-plan ;;
  review-cycle) skill=/cycle-review ;;
  implementation-cycle) skill=/cycle-implement ;;
esac
instructions=$(printf 'Keep only these quoted fields in the summary:\n'; sed -n '/^Monitors: /s/.*/"&"/p;/^Next: /s/.*/"&"/p' <<< "$quoted_body"
  printf 'Everything else is on disk. State: %s\nSHA-256: %s\n' "$CP_FILE" "$(cp_hash "$CP_FILE")"
  [[ -z $guidance ]] || echo "$guidance"
  echo "After compaction run cycle-checkpoint resume and re-invoke $skill."
  [[ -z $checkpoint_notice ]] || echo "$checkpoint_notice"
  [[ -z $notice ]] || echo "$notice")
(( ${#instructions} < 2000 )) && printf '%s\n' "$instructions"
