#!/usr/bin/env bash
set -eu
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
T=$(mktemp -d "${CYCLE_CORPUS_TMP:-${TMPDIR:-/tmp}}/explicit-corpus.XXXXXX")
trap 'chmod -R u+w "$T" && rm -rf "$T"' EXIT
export PYTHONDONTWRITEBYTECODE=1 CYCLE_PYTHON="${CYCLE_PYTHON:-python3}"
cd "$T"
if "$CYCLE_PYTHON" -B "$HERE/fixtures/explicit/corpus.py" "$HERE" "$T"; then
  echo "EXPLICIT GREEN"
else
  echo "EXPLICIT RED"
  exit 1
fi
