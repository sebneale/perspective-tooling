#!/usr/bin/env bash
id=-
case $1 in run|wait|status|build|gate|verify) [[ ${3:-} =~ ^rq[1-9][0-9]?a[1-9]$ ]] && id=$3 ;; esac
refuse() { printf 'RESEARCH %s refused/wrapper why=%s\n' "$id" "$1"; exit 99; }
profile_python() {
  local profile=$1 line token rows=0 keys=0
  local row='^[[:space:]]*\|[[:space:]]*Explicit run[[:space:]]*\|([^|]*)\|[[:space:]]*$'
  local -a tokens
  [[ $profile == /* && -f $profile ]] || refuse bindings
  while IFS= read -r line || [[ -n $line ]]; do
    [[ $line =~ $row ]] || continue
    ((++rows))
    read -ra tokens <<< "${BASH_REMATCH[1]}"
    for token in "${tokens[@]}"; do
      if [[ $token == python=* ]]; then
        ((++keys))
        CYCLE_PYTHON=${token#python=}
      fi
    done
  done 2>/dev/null < "$profile" || refuse bindings
  ((rows == 1 && keys == 1)) && [[ $CYCLE_PYTHON == /* && $CYCLE_PYTHON != *'~'* ]] || refuse bindings
}
if [[ -z ${CYCLE_PYTHON:-} ]]; then
  folder=${2:-}
  if [[ $1 == cite-check ]]; then
    [[ ${3:-} == /*/research/brief.json && $(realpath -m -- "$3") == "$3" ]] || refuse set
    folder=${3%/research/brief.json}
  fi
  if [[ $1 == resolve ]]; then
    args=("$@")
    folder= profile= resume=
    for ((i=1; i<${#args[@]}; i++)); do
      case ${args[i]} in
        --resume) resume=yes; folder=${args[i+1]} ;;
        --profile) profile=${args[i+1]} ;;
        --profile=*) profile=${args[i]#--profile=} ;;
        --resume=*) refuse bindings ;;
      esac
    done
    if [[ -z $resume ]]; then
      profile_python "$profile"
    fi
  fi
fi
if [[ -z ${CYCLE_PYTHON:-} ]]; then
  set_path=$(realpath -e -- "$folder" 2>/dev/null) && [[ $folder == "$set_path" || $folder == "$set_path/" ]] || refuse set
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
  context=$folder/hub_context.md
  [[ ! -L $context ]] || refuse set
  roots=0
  [[ -n $folder && -f $context ]] || refuse set
  blocks=0 keys=0 inside=0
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
        if ((inside)); then
          ((++keys))
          CYCLE_PYTHON=${line#*=}
        fi ;;
    esac
  done 2>/dev/null < "$context" || refuse set
  ((blocks == 1 && roots <= 1)) && [[ $roots == 1 || -n ${CYCLE_SCRATCH_ROOT:-} ]] || refuse set
  [[ $keys == 1 && $CYCLE_PYTHON == /* && -f $CYCLE_PYTHON && -x $CYCLE_PYTHON ]] ||
    refuse bindings
fi
[[ $CYCLE_PYTHON == /* && -f $CYCLE_PYTHON && -x $CYCLE_PYTHON ]] || refuse bindings
exec "$CYCLE_PYTHON" -B "$(dirname "$0")/research_lane.py" "$@"
