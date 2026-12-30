#!/usr/bin/env bash
set -eu
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# Supports TMPDIR paths up to 111 bytes after JSON escaping.
T=$(mktemp -d "${CYCLE_CORPUS_TMP:-${TMPDIR:-/tmp}}/rc.XXXXXX")
trap 'chmod -R u+w "$T" && rm -rf "$T"' EXIT
export PYTHONDONTWRITEBYTECODE=1 CYCLE_PYTHON="${CYCLE_PYTHON:-python3}"
R="$T/data/tmp/archival/standards/durable"
mkdir -p "$R"
"$CYCLE_PYTHON" -B - "$R" "$T" <<'PY'
import json
import os
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()
tmpdir = Path(sys.argv[2]).resolve().parent
# Combine the longest set name and artifact filename, even across different cases.
attempt = root / 'claude-version-old-suffix/scratchvault/plan-cycle/setslug/research/rq1a1'
artifact = attempt / 'rq1a1_run_quarantine.json'
cap = 256
size = len(json.dumps(str(artifact))[1:-1].encode())
if size > cap:
    maximum = cap - len(os.fsencode(artifact.relative_to(tmpdir))) - 1
    print(f'RESEARCH RED reason=path-cap cap={cap} root_bytes={len(os.fsencode(root))} max_tmpdir_bytes={maximum}')
    sys.exit(1)
PY
cd "$T"
if "$CYCLE_PYTHON" -B "$HERE/fixtures/research/corpus.py" "$HERE" "$R"; then
  echo "RESEARCH GREEN"
else
  echo "RESEARCH RED"
  exit 1
fi
