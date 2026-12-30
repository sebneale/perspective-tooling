#!/usr/bin/env bash
# Frozen client floor; the interpreter is selected by the cycle profile.
LOCALAI_FLOOR=1.4.2
exec "$CYCLE_PYTHON" "$(dirname "$0")/local_lane.py" --floor "$LOCALAI_FLOOR" "$@"
