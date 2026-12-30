#!/usr/bin/env bash
set -euo pipefail
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$HERE/../checkpoint.sh"
cp_hook_input 2>/dev/null || exit 0
[[ "${CP_INPUT[hook_event_name]:-}" == PreCompact && "${CP_INPUT[trigger]:-}" == manual ]] || exit 0
cp_registered 2>/dev/null || exit 0
if [[ -d "$CP_SET/.owner" ]]; then
  cp_owner_read
  [[ $CP_OWNER == "$CP_SESSION" ]] || exit 0
fi
# Repair with checkpoint.sh resume-set "$S" <block-file>.
if ! cp_resume "$CP_SET/state.md"; then
  printf 'RESUME unreadable (caps) — run checkpoint.sh resume-set with a valid block, then /cycle-checkpoint\n' >&2
  exit 2
fi
if [[ "$(cp_text_hash "$CP_BODY")" != "$CP_RESUME_HASH" ]]; then
  printf 'checkpoint stale — run /cycle-checkpoint first\n' >&2
  exit 2
fi
