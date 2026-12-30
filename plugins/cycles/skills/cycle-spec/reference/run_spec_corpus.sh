#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$0")"
exec "${CYCLE_PYTHON:-python3}" -IB fixtures/corpus.py
