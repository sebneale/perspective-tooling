#!/usr/bin/env bash
set -eu
here=$(cd "$(dirname "$0")" && pwd)
root=$(mktemp -d "${CYCLE_CORPUS_TMP:-${TMPDIR:-/tmp}}/rounds.XXXXXX")
trap 'rm -rf -- "$root"' EXIT
"${CYCLE_PYTHON:-python3}" -B "$here/fixtures/rounds/evidence.py" "$root"
"${CYCLE_PYTHON:-python3}" -B "$here/fixtures/rounds/corpus.py" "$root"
cache=$(find "$here/../../.." -type d -name __pycache__ -print -quit)
[[ -z $cache ]] || { echo 'FAIL bundle contains __pycache__'; exit 1; }
echo 'ROUNDS CORPUS GREEN'
