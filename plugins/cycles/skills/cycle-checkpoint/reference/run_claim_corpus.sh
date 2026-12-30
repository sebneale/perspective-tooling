#!/usr/bin/env bash
set -eu
here=$(cd -- "$(dirname -- "$0")" && pwd)
exec "${CYCLE_PYTHON:-python3}" -B "$here/fixtures/claims/corpus.py"
