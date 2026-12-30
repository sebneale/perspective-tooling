#!/usr/bin/env bash
refuse() { printf 'ERROR %s\n' "$1" >&2; exit 2; }
if [[ $1 == record-check ]]; then
  [[ $# == 2 && -f $2 && -r $2 ]] || refuse input
  [[ ${CYCLE_PYTHON:-} == /* && -x $CYCLE_PYTHON && -f $CYCLE_PYTHON ]] || refuse interpreter
  answer=$("$CYCLE_PYTHON" -B "$(dirname "$0")/track.py" "$@" 2>/dev/null)
  rc=$?
  case "$rc:$answer" in
    '0:RECORD ok'|'3:RECORD fail why='*) printf '%s\n' "$answer"; exit "$rc";;
    *) refuse 'input or interpreter';;
  esac
fi
[[ $1 == classify || $1 == candidate ]] || refuse command
set_path=$(realpath -e -- "$2" 2>/dev/null) && [[ $2 == "$set_path" || $2 == "$set_path/" ]] || refuse set
kind_dir=${set_path%/*}
root=${kind_dir%/*}
root=${root:-/}
case ${kind_dir##*/} in plan-cycle|implementation-cycle|review-cycle) ;; *) refuse set;; esac
matches_root() { [[ $1 == /* && $(realpath -e -- "$1" 2>/dev/null) == "$root" ]]; }
[[ -z ${CYCLE_SCRATCH_ROOT:-} ]] || matches_root "$CYCLE_SCRATCH_ROOT" || refuse set
for dir in "$root" "$kind_dir" "$set_path"; do
  [[ -d $dir && -O $dir && ! -L $dir ]] && mode=$(stat -c %a -- "$dir") &&
    (( (8#$mode & 2) == 0 )) || refuse set
done
context=$set_path/hub_context.md
[[ -f $context && ! -L $context && -r $context ]] || refuse set
blocks=0 keys=0 roots=0 inside=0
while IFS= read -r line || [[ -n $line ]]; do
  case $line in
    '## Bindings') ((++blocks)); inside=1 ;;
    '## '*) inside=0 ;;
    CYCLE_SCRATCH_ROOT=*)
      if ((inside)); then
        ((++roots))
        matches_root "${line#*=}" || refuse set
      fi ;;
    CYCLE_PYTHON=*)
      if ((inside)); then ((++keys)); interpreter=${line#*=}; fi ;;
  esac
done < "$context"
((blocks == 1 && roots <= 1)) && [[ $roots == 1 || -n ${CYCLE_SCRATCH_ROOT:-} ]] || refuse set
if [[ -z ${CYCLE_PYTHON:-} ]]; then
  ((keys == 1)) || refuse bindings
  CYCLE_PYTHON=$interpreter
fi
[[ $CYCLE_PYTHON == /* && -f $CYCLE_PYTHON && -x $CYCLE_PYTHON ]] || refuse interpreter
exec "$CYCLE_PYTHON" -B "$(dirname "$0")/track.py" "$@"
