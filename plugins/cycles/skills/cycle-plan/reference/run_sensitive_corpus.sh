#!/usr/bin/env bash
set -eu
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/sensitive-corpus.XXXXXX")
trap 'rm -rf "$T"' EXIT
mkdir "$T/bin"
cp "$HERE/fixtures/local/stub_localai.py" "$T/bin/localai"
chmod +x "$T/bin/localai"
export CYCLE_LOCALAI="$T/bin/localai" CYCLE_LOCALAI_ROLES=extract,rank,summarise,screen
export SCREEN_MODEL=gemma
export LOCAL_RETRY_PAUSE=0 CYCLE_CHECKPOINT_REGISTRY="$T/registry"
unset STUB_TABLE SENSITIVE_POLICY
"$CYCLE_PYTHON" -u "$HERE/fixtures/sensitive/corpus.py" "$HERE" "$T"
