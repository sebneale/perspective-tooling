#!/usr/bin/env bash
ROUTER_FLOOR="0.26.0"
if [[ -z ${CYCLE_PYTHON:-} ]]; then
  refuse() {
    local LC_ALL=C id=${3:-}
    [[ $id =~ ^[A-Za-z0-9._-]{1,32}$ ]] || id=long
    if [[ $2 == admissions ]]; then
      echo 'ADMISSIONS unavailable'
    elif [[ $2 == failures ]]; then
      echo 'FAILURES unavailable'
    elif [[ $2 == check ]]; then
      printf 'RUN %s check/unavailable ver=- exit=- ms=? why=%s\n' "$id" "$1"
    elif [[ $2 == reject ]]; then
      printf 'RUN %s reject/unavailable why=%s\n' "$id" "$1"
    else
      local command=-
      case $2 in launch|wait|status|peek|check) command=$2 ;; esac
      printf 'RUN %s refused/wrapper cmd=%s why=%s\n' "$id" "$command" "$1"
    fi
    exit 99
  }
  set_path=$(realpath -e -- "$2" 2>/dev/null) && [[ $2 == "$set_path" || $2 == "$set_path/" ]] || refuse set "$1" "$3"
  kind_dir=${set_path%/*}
  root=${kind_dir%/*}
  root=${root:-/}
  case ${kind_dir##*/} in plan-cycle|implementation-cycle|review-cycle|spec-cycle) ;; *) refuse set "$1" "$3";; esac
  matches_root() { [[ $1 == /* && $(realpath -e -- "$1" 2>/dev/null) == "$root" ]]; }
  [[ -z ${CYCLE_SCRATCH_ROOT:-} ]] || matches_root "$CYCLE_SCRATCH_ROOT" || refuse set "$1" "$3"
  for dir in "$root" "$kind_dir" "$set_path"; do
    [[ -d $dir && -O $dir && ! -L $dir ]] && mode=$(stat -c %a -- "$dir") &&
      (( (8#$mode & 2) == 0 )) || refuse set "$1" "$3"
  done
  context=$2/hub_context.md
  [[ ! -L $context ]] || refuse set "$1" "$3"
  roots=0
  [[ -n $2 && -f $context ]] || refuse set "$1" "$3"
  blocks=0 keys=0 inside=0
  while IFS= read -r line || [[ -n $line ]]; do
    case $line in
      '## Bindings') ((++blocks)); inside=1 ;;
      '## '*) inside=0 ;;
      CYCLE_SCRATCH_ROOT=*)
        if ((inside)); then
          ((++roots))
          matches_root "${line#*=}" || refuse set "$1" "$3"
        fi ;;
      CYCLE_PYTHON=*)
        if ((inside)); then
          ((++keys))
          CYCLE_PYTHON=${line#*=}
        fi ;;
    esac
  done 2>/dev/null < "$context" || refuse set "$1" "$3"
  ((blocks == 1 && roots <= 1)) && [[ $roots == 1 || -n ${CYCLE_SCRATCH_ROOT:-} ]] || refuse set "$1" "$3"
  [[ $keys == 1 && $CYCLE_PYTHON == /* && -f $CYCLE_PYTHON && -x $CYCLE_PYTHON ]] ||
    refuse bindings "$1" "$3"
fi
exec "$CYCLE_PYTHON" -B "$(dirname "$0")/explicit_run.py" "$ROUTER_FLOOR" "$@"
