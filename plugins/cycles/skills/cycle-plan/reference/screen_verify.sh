#!/usr/bin/env bash
# Shared, source-safe certificate verifier. No interpreter dependency.
sv_fail() { printf '%s\n' "$1" >&2; return 1; }
sv_path() {
  local p=$1 part prefix=''
  [[ $p == /* && $p != *[[:space:]]* && $p != *//* && $p != */ ]] || return 1
  [[ ! $p =~ (^|/)\.\.?(/|$) ]] || return 1
  local -a components
  IFS=/ read -r -a components <<< "${p#/}"
  for part in "${components[@]}"; do
    prefix+=/$part
    [[ ! -L $prefix ]] || return 1
  done
}
# Expand one component at a time: never traverse a symlink directory, including
# with **. The optional callback lets the wrapper authorise before descending.
sv_walk() {
  local base=$1 rest=$2 head tail candidate
  head=${rest%%/*}; tail=''
  [[ $rest != */* ]] || tail=${rest#*/}
  if [[ $head == '**' ]]; then
    if [[ -n $tail ]]; then sv_walk "$base" "$tail" || return; fi
    for candidate in "$base"/*; do
      [[ ! -L $candidate ]] || return 1
      if declare -F sv_authorize >/dev/null; then sv_authorize "$candidate" || return; fi
      if [[ -d $candidate ]]; then sv_walk "$candidate" "$rest" || return
      elif [[ -z $tail && -f $candidate ]]; then printf '%s\n' "$candidate"; fi
    done
  else
    # Intentional pathname expansion of a single component; no eval.
    for candidate in "$base"/$head; do
      [[ ! -L $candidate ]] || return 1
      if declare -F sv_authorize >/dev/null; then sv_authorize "$candidate" || return; fi
      if [[ -n $tail ]]; then
        [[ ! -d $candidate ]] || sv_walk "$candidate" "$tail" || return
      elif [[ -f $candidate ]]; then printf '%s\n' "$candidate"; fi
    done
  fi
}
sv_paths() (
  export LC_ALL=C
  shopt -s globstar nullglob
  local list=$1 line
  while IFS= read -r line || [[ -n $line ]]; do
    [[ $line == /* && $line != *[[:space:]]* && $line != *//* && $line != */ && ! $line =~ (^|/)\.\.?(/|$) ]] || return 1
    if [[ $line != *[\*\?\[]* ]]; then
      sv_path "$line" || return 1
      if declare -F sv_authorize >/dev/null; then sv_authorize "$line" || return; fi
      [[ -f $line ]] || return 1
    fi
    sv_walk '' "${line#/}" || return
  done < "$list"
)
sv_inventory() (
  export LC_ALL=C
  local list=$1 out=$2 paths rc=0 p count=0 sum
  : > "$out" || return 1
  paths=$(sv_paths "$list") || rc=1
  while IFS= read -r p; do
    [[ -n $p ]] || continue
    ((count+=1))
    if ((count > 2000)); then [[ $rc == 1 ]] || rc=2; continue; fi
    if declare -F sv_member >/dev/null; then sv_member "$p"; fi
    sum=$( { sha256sum < "$p"; } 2>/dev/null) || { rc=1; continue; }
    printf '%s  %s\n' "${sum%% *}" "$p" >> "$out" || return 1
  done < <(printf '%s\n' "$paths" | sort -u)
  if declare -F sv_count >/dev/null; then sv_count "$count"; fi
  return "$rc"
)
sv_verify() (
  export LC_ALL=C
  local input=$1 stem=${1%.md} dir=${1%/*} cert text policy current inv count rc reg path
  local -a fields
  cert=$stem.screen
  [[ ! -L $cert && -f $cert ]] || { sv_fail cert-missing; return; }
  text=$(cat -- "$cert") || { sv_fail cert-grammar; return; }
  read -r -a fields <<< "$text"
  [[ ${fields[0]:-} == clear ]] || { sv_fail cert-not-clear; return; }
  local h='[0-9a-f]{64}'
  [[ $text =~ ^clear\ $h\ [^/[:space:]]+\ $h\ $h\ $h\ ($h|-)\ (0|[1-9][0-9]*)$ && ${#fields[@]} == 8 && ${fields[2]} != . && ${fields[2]} != .. ]] || { sv_fail cert-grammar; return; }
  sv_path "$input" && [[ -f $input ]] && current=$(sha256sum < "$input" 2>/dev/null) && [[ ${current%% *} == "${fields[1]}" ]] || { sv_fail input-hash; return; }
  local list=$dir/${fields[2]}
  sv_path "$list" && [[ -f $list ]] || { sv_fail files-list-missing; return; }
  current=$(sha256sum < "$list" 2>/dev/null)
  [[ ${current%% *} == "${fields[3]}" ]] || { sv_fail files-list-hash; return; }
  # Derived captures live one level below their set.
  local state=$dir
  [[ ${dir##*/} != sensitive ]] || state=${dir%/*}
  policy=''
  if [[ ! -L $state/preflight_local_meta.json && -f $state/preflight_local_meta.json ]]; then
    text=$(cat -- "$state/preflight_local_meta.json")
    [[ $text =~ \"policy_sha256\"[[:space:]]*:[[:space:]]*\"($h)\" ]] && policy=${BASH_REMATCH[1]}
  fi
  [[ $policy == "${fields[5]}" ]] || { sv_fail policy-hash; return; }
  inv=$(mktemp "${TMPDIR:-/tmp}/screen-inventory.XXXXXX") || { sv_fail inventory-hash; return; }
  trap 'rm -f -- "$inv"' EXIT
  sv_inventory "$list" "$inv" 2>/dev/null; rc=$?
  count=$(wc -l < "$inv"); current=$(sha256sum -- "$inv")
  ((rc != 1)) || { sv_fail inventory-hash; return; }
  # An over-cap expansion has a truncated inventory; report cap independently.
  if ((rc != 2)); then
    [[ $count == "${fields[7]}" ]] || { sv_fail inventory-count; return; }
    [[ $rc == 0 && ${current%% *} == "${fields[4]}" ]] || { sv_fail inventory-hash; return; }
  fi
  ((rc != 2)) || { sv_fail inventory-cap; return; }
  reg=$state/sensitive_register.tsv; current=-
  if [[ -L $reg ]]; then sv_fail register-member; return; fi
  if [[ -f $reg ]]; then current=$(sha256sum -- "$reg"); current=${current%% *}; fi
  if [[ $current != "${fields[6]}" && -f $reg ]]; then
    while IFS=$'\t' read -r path _; do
      [[ $path != "$input" ]] || { sv_fail register-member; return; }
      while IFS= read -r text; do
        [[ ${text:66} != "$path" ]] || { sv_fail register-member; return; }
      done < "$inv"
    done < "$reg"
  fi
)
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  case ${1:-} in
    inventory) [[ $# == 3 ]] && sv_inventory "$2" "$3";;
    verify) [[ $# == 2 ]] && sv_verify "$2";;
    *) exit 99;;
  esac
fi
