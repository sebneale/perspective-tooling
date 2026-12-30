#!/bin/bash
exec "${CYCLE_PYTHON:-python3}" -B "$(dirname -- "$0")/bounded.py" "$@"
