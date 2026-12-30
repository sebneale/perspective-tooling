#!/usr/bin/env bash
# All inputs and client responses are invented and local to the disposable corpus.
set -eu
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/local-corpus.XXXXXX")
trap 'rm -rf "$T"' EXIT
mkdir "$T/bin"
cp "$HERE/fixtures/local/stub_localai.py" "$T/bin/localai"
chmod +x "$T/bin/localai"
export CYCLE_LOCALAI="$T/bin/localai"
export CYCLE_LOCALAI_ROLES=extract,rank,summarise,screen
export LOCAL_RETRY_PAUSE=0
export SENSITIVE_POLICY=''
"$CYCLE_PYTHON" "$HERE/fixtures/local/corpus.py" "$HERE" "$T"
