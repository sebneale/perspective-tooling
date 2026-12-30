#!/usr/bin/env bash
exec 2>/dev/null
set -eu
trap 'exit 0' EXIT
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
source "$HERE/checkpoint.sh"
# Without any registered set, only drain the event and do not start Python.
cp_registry && [[ -n $(compgen -G "$CP_REG/*.path") ]] || { cat > /dev/null; exit 0; }
python=${CYCLE_PYTHON:-python3}
CP_SESSION=$("$python" -B -c '
import json, re, sys
event = json.load(sys.stdin)
if event.get("hook_event_name") == "PostToolUse" and not event.get("agent_id"):
    sid = event.get("session_id")
    if isinstance(sid, str) and re.fullmatch("[a-zA-Z0-9-]{8,64}", sid):
        print(sid)
')
cp_safe_id "$CP_SESSION" && cp_registered || exit 0
cp_owner_read
[[ ! -d "$CP_SET/.owner" || $CP_OWNER == "$CP_SESSION" ]] || exit 0
"$python" -B "$HERE/session_budget.py" --warn "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" "$CP_SESSION" "$CP_REG" "$CP_FILE"
