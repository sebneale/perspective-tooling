#!/usr/bin/env bash
set -eu
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
base=${CYCLE_CORPUS_TMP:-${TMPDIR:-/tmp}}
base=${base%/}
# A ledger line holds a set path of at most 133 bytes, of which the cases use up to 21.
# Pad the root's name so that every run tests the longest path, whatever the length of TMPDIR.
cap=112
pad=$((cap - $(printf %s "$base/rt.XXXXXX" | wc -c)))
if ((pad < 0)); then
  echo "ROUTE RED reason=path-cap cap=$cap max_tmpdir_bytes=$((cap - 10))"
  exit 1
fi
zeros=$(printf '%*s' "$pad" '')
T=$(mktemp -d "$base/rt${zeros// /0}.XXXXXX")
trap 'chmod -R u+w "$T" && rm -rf "$T"' EXIT
export PYTHONDONTWRITEBYTECODE=1 CYCLE_PYTHON="${CYCLE_PYTHON:-python3}"
cd "$T"
"$CYCLE_PYTHON" -B "$HERE/fixtures/route/corpus.py" "$HERE" "$T"
