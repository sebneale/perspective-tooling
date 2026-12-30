#!/usr/bin/env bash
if [[ ${CYCLE_PYTHON:-} != /* || ! -f $CYCLE_PYTHON || ! -x $CYCLE_PYTHON ]]; then
  printf 'ERROR interpreter\n' >&2
  exit 2
fi
script=${BASH_SOURCE[0]}
case $script in */*) dir=${script%/*};; *) dir=.;; esac
exec "$CYCLE_PYTHON" -IB "$dir/spec_check.py" "$@"
