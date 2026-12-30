#!/usr/bin/env bash
# Use the profile-selected Python for evidence checks.
[[ -n ${CYCLE_PYTHON:-} ]] || { echo 'ERROR input: set CYCLE_PYTHON to the profile Python'; exit 2; }
exec "$CYCLE_PYTHON" "$(dirname "$0")/evidence_check.py" "$@"
