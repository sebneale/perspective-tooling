#!/usr/bin/env bash
# session_budget.sh — advisory size check of the calling supervisor session.
#
#   session_budget.sh [<absolute working set>]
#
# Prints one line: "BUDGET ok|handoff context=<k>k active=<h>h compactions=<n> idle_compactions=<n> delta=<change>[ reason=<r>]"
# or "BUDGET unknown <reason>". context = input + cache tokens of the session's latest
# main-thread assistant turn (what every further turn re-reads). When usage.iterations
# is a list, use its last message iteration (missing or null counters count as 0),
# falling back to top-level counters if no message exists, any counter is invalid,
# or all three counters are missing or null.
# active = wall time
# with idle gaps over 30 minutes removed. handoff when context exceeds
# CYCLE_BUDGET_CONTEXT (default 300000) or active hours exceed CYCLE_BUDGET_HOURS
# (default 6). Reads only this session's own transcript
# (${CLAUDE_CONFIG_DIR:-$HOME/.claude}/projects/*/$CLAUDE_CODE_SESSION_ID.jsonl), never
# another session's. Hooks can import session_budget.py. With <S> the line is also ledgered through
# checkpoint.sh. A failed append prints a second diagnostic line. Always exits 0: advice, not a gate.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
line=$("${CYCLE_PYTHON:-python3}" -B "$HERE/session_budget.py" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" "${CLAUDE_CODE_SESSION_ID:-}" \
  "${CYCLE_BUDGET_CONTEXT:-300000}" "${CYCLE_BUDGET_HOURS:-6}" "${1:-}" 2>/dev/null) || line="BUDGET unknown transcript unreadable"
echo "$line"
if [[ -n ${1:-} ]] && ! "$HERE/checkpoint.sh" ledger "$1" "$line" >/dev/null 2>&1; then
  echo "ledger append failed"
fi
exit 0
