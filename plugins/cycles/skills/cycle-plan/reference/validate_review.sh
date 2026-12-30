#!/usr/bin/env bash
# Use the profile-selected Python for review validation.
exec "$CYCLE_PYTHON" "$(dirname "$0")/validate_review.py" "$@"
