#!/usr/bin/env bash
# Settings PreToolUse guard. Parse only stdin; never execute the command.
set -euo pipefail
export LC_ALL=C
readonly GUARD_SCOPE=settings GUARD_AGENT_KEY=agent_type
readonly GUARD_AGENT_ID_KEY=agent_id GUARD_AGENT_NAME=evidence-collector
allowed=0 rule=R0 rule_name=internal reason=failure
finish() {
  trap - EXIT
  if (( allowed )); then exit 0; fi
  local prefix suffix room
  prefix="collector-guard: refused ($rule $rule_name): "
  suffix=' — allowed: plain git show|diff|log|merge-base|merge-tree, sha256sum <file>, git show <rev>:<path> | sha256sum'
  room=$((199 - ${#prefix} - ${#suffix}))
  printf '%s%s%s\n' "$prefix" "${reason:0:room}" "$suffix" >&2
  exit 2
}
trap finish EXIT
refuse() { rule=$1; rule_name=$2; reason=$3; exit 2; }
allow() { allowed=1; exit 0; }
[[ ${GUARD_SELFTEST_FAIL:-0} != 1 ]] || false

# Bounded recursive descent. Decoded fields are retained only in their own
# object context; an ignored object cannot supply identity or command fields.
J='' V='' TYPE=''
declare -A fields=() types=()
ws() { J=${J#"${J%%[!$' \t\r\n']*}"}; }
unicode() {
  # Called in || contexts: set -e is suspended; every failure must return 1.
  local cp=$1 oct
  # Bash cannot hold NUL. Preserve it as a forbidden control-byte sentinel,
  # never erase it (especially from an identity, key or command).
  if (( cp == 0 )); then V+=$'\001'
  elif (( cp < 128 )); then
    printf -v oct '\\%03o' "$cp"; printf -v oct '%b' "$oct"; V+=$oct
  elif (( cp < 2048 )); then
    printf -v oct '\\%03o\\%03o' "$((192 | cp >> 6))" "$((128 | cp & 63))"
    printf -v oct '%b' "$oct"; V+=$oct
  elif (( cp < 65536 )); then
    printf -v oct '\\%03o\\%03o\\%03o' "$((224 | cp >> 12))" "$((128 | cp >> 6 & 63))" "$((128 | cp & 63))"
    printf -v oct '%b' "$oct"; V+=$oct
  else
    printf -v oct '\\%03o\\%03o\\%03o\\%03o' "$((240 | cp >> 18))" "$((128 | cp >> 12 & 63))" "$((128 | cp >> 6 & 63))" "$((128 | cp & 63))"
    printf -v oct '%b' "$oct"; V+=$oct
  fi
}
string() {
  # Called in || contexts: set -e is suspended; every failure must return 1.
  local re='^"([^"\\'$'\001-\037'']|\\["\\/bfnrt]|\\u[0-9a-fA-F]{4})*"'
  local raw part esc cp low
  [[ $J =~ $re ]] || return 1
  raw=${BASH_REMATCH[0]}; J=${J:${#raw}}; raw=${raw:1:${#raw}-2}; V=''
  # Validate literal UTF-8 as well as JSON escapes, independent of locale.
  local utf8=$'^([\x20-\x7f]|[\xc2-\xdf][\x80-\xbf]|\xe0[\xa0-\xbf][\x80-\xbf]|[\xe1-\xec\xee-\xef][\x80-\xbf]{2}|\xed[\x80-\x9f][\x80-\xbf]|\xf0[\x90-\xbf][\x80-\xbf]{2}|[\xf1-\xf3][\x80-\xbf]{3}|\xf4[\x80-\x8f][\x80-\xbf]{2})*$'
  [[ $raw =~ $utf8 ]] || return 1
  while [[ -n $raw ]]; do
    part=${raw%%\\*}; V+=$part; raw=${raw:${#part}}
    [[ -n $raw ]] || break
    esc=${raw:1:1}; raw=${raw:2}
    case $esc in
      '"'|'\'|'/') V+=$esc ;;
      b) V+=$'\b' ;; f) V+=$'\f' ;; n) V+=$'\n' ;;
      r) V+=$'\r' ;; t) V+=$'\t' ;;
      u)
        cp=$((16#${raw:0:4})); raw=${raw:4}
        if (( cp >= 55296 && cp <= 56319 )); then
          [[ $raw =~ ^\\u[dD][c-fC-F][0-9a-fA-F]{2} ]] || return 1
          low=$((16#${raw:2:4})); raw=${raw:6}
          cp=$((65536 + (cp - 55296) * 1024 + low - 56320))
        elif (( cp >= 56320 && cp <= 57343 )); then return 1
        fi
        unicode "$cp" ;;
      *) return 1 ;;
    esac
  done
}
value() {
  # Called in || contexts: set -e is suspended; every failure must return 1.
  local depth=$1 context=$2 kind key child slot sep
  local number='^(null|true|false|-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?)'
  (( depth <= 16 )) || return 1
  ws; kind=${J:0:1}; V=''
  case $kind in
    '"') string || return 1 ;;
    '{'|'[')
      J=${J:1}; ws
      if [[ $kind${J:0:1} == '{}' || $kind${J:0:1} == '[]' ]]; then
        J=${J:1}
      else
        while :; do
          key='' child=ignore slot=''
          if [[ $kind == '{' ]]; then
            string || return 1; key=$V; ws
            [[ ${J:0:1} == ':' ]] || return 1
            J=${J:1}
            if [[ $context == root ]]; then
              case $key in
                "$GUARD_AGENT_KEY"|"$GUARD_AGENT_ID_KEY"|tool_name|tool_input) slot=$key ;;
              esac
              [[ $key != tool_input ]] || child=input
            elif [[ $context == input && $key == command ]]; then slot=command
            fi
          fi
          value "$((depth + 1))" "$child" || return 1
          if [[ -n $slot ]]; then
            [[ ! ${types[$slot]+present} ]] || return 1
            fields[$slot]=$V; types[$slot]=$TYPE
          fi
          ws; sep=${J:0:1}; J=${J:1}
          if [[ $kind$sep == '{}' || $kind$sep == '[]' ]]; then break; fi
          [[ $sep == ',' ]] || return 1
          ws
        done
      fi
      V='' ;;
    *)
      [[ $J =~ $number ]] || return 1
      J=${J:${#BASH_REMATCH[0]}} ;;
  esac
  TYPE=$kind
}
# -d NUL makes a raw NUL detectable instead of silently dropping it. Success
# means either that delimiter or the oversized byte count was reached.
if IFS= read -r -d '' -n 32769 J; then
  # Neither the cap nor a NUL is EOF. Consume the rest so the event writer
  # completes normally before we refuse, using only bounded builtin reads.
  while IFS= read -r -d '' -n 65536 _; do :; done
  (( ${#J} <= 32768 )) || refuse R0 input oversize
  refuse R0 input invalid
fi
(( ${#J} <= 32768 )) || refuse R0 input oversize
ws; [[ ${J:0:1} == '{' ]] || refuse R0 json invalid
value 0 root || refuse R0 json invalid
ws; [[ -z $J ]] || refuse R0 json trailing
if [[ ! ${types[$GUARD_AGENT_KEY]+present} ]]; then
  [[ ! ${types[$GUARD_AGENT_ID_KEY]+present} ]] || refuse R0 identity missing
  allow
fi
[[ ${types[$GUARD_AGENT_KEY]} == '"' && -n ${fields[$GUARD_AGENT_KEY]} ]] || refuse R0 identity invalid
[[ ${fields[$GUARD_AGENT_KEY]} == "$GUARD_AGENT_NAME" ||
   ${fields[$GUARD_AGENT_KEY]} == *:"$GUARD_AGENT_NAME" ]] || allow
[[ ${types[tool_name]:-} == '"' && -n ${fields[tool_name]:-} ]] || refuse R0 tool missing
[[ ${fields[tool_name]} == Bash ]] || allow
[[ ${types[tool_input]:-} == '{' && ${types[command]:-} == '"' ]] || refuse R0 command missing
C=${fields[command]}
[[ -n $C ]] || refuse R0 command empty
(( ${#C} <= 4096 )) || refuse R7 size bytes
C=${C%$'\n'}
[[ -n $C ]] || refuse R0 command empty
chars="^[A-Za-z0-9 '_./:,*=%~^()|-]*$"
[[ $C =~ $chars ]] || refuse R1 characters invalid

declare -a words=() quoted=()
bare='^[A-Za-z0-9_./:,=%~^-]+$'
literal='^[A-Za-z0-9_./:,=%~^*() -]*$'
while [[ -n $C ]]; do
  C=${C#"${C%%[! ]*}"}; [[ -n $C ]] || break
  q=0
  if [[ ${C:0:1} == "'" ]]; then
    q=1; C=${C:1}; token=${C%%\'*}
    [[ $C == *"'"* ]] || refuse R2 tokens quote
    C=${C:${#token}+1}
    [[ -z $C || ${C:0:1} == ' ' ]] || refuse R2 tokens adjacent
    [[ $token =~ $literal ]] || refuse R2 tokens quoted
  else
    token=${C%% *}; C=${C:${#token}}
    [[ $token == '|' || $token =~ $bare ]] || refuse R2 tokens unquoted
  fi
  words+=("$token"); quoted+=("$q")
  (( ${#words[@]} <= 64 )) || refuse R7 size tokens
done
n=${#words[@]}; (( n )) || refuse R0 command empty
pipes=0
for token in "${words[@]}"; do
  [[ $token != '|' ]] || pipes=$((pipes + 1))
done
if (( pipes )); then
  (( pipes == 1 && n == 5 )) || refuse R3 shape pipe
  [[ ${words[0]} == git && ${words[1]} == show && ${words[3]} == '|' && ${words[4]} == sha256sum && ${quoted[4]} == 0 ]] || refuse R3 shape pipe
  [[ ${words[2]} == ?*:* && ${words[2]} != -* ]] || refuse R3 shape blob
  n=3
fi
[[ ${quoted[0]} == 0 ]] || refuse R4 command quoted
positional() {
  local path=$1 component
  [[ $path != /* && $path != '~'* ]] || refuse R6a paths outside
  path=${path//:/\/}; path=${path//)/\/}
  while :; do
    component=${path%%/*}
    [[ $component != .. ]] || refuse R6a paths parent
    [[ $path == */* ]] || break
    path=${path#*/}
  done
}
case ${words[0]} in
  sha256sum)
    (( n == 2 )) && [[ ${words[1]} != -* ]] || refuse R4 command hash
    positional "${words[1]}"
    allow ;;
  git)
    (( n >= 2 )) && [[ ${quoted[1]} == 0 ]] || refuse R4 command verb
    case ${words[1]} in show|diff|log|merge-base|merge-tree) ;; *) refuse R4 command verb ;; esac ;;
  *) refuse R4 command unlisted ;;
esac
ended=0 pending=''
for ((i=2; i<n; i++)); do
  token=${words[i]}
  # Separate values are literal data. A dash-leading token remains an option,
  # so a missing value cannot hide an output option from the allowlist.
  if [[ $pending == --format || $pending == --pretty ]]; then
    [[ $token != *%G* ]] || refuse R5a signature format
  fi
  if [[ -n $pending && $token != -* ]]; then
    # R6 also covers separate option values. In particular an optional-value
    # flag cannot exempt the following positional path from R6a.
    positional "$token"
    pending=''; continue
  fi
  pending=''
  if [[ $token == -* ]]; then
    (( ! ended )) || refuse R6 positionals option
    if [[ $token == -- ]]; then ended=1; continue; fi
    name=${token%%=*}; valid=0 takes_value=0
    case ${words[1]} in
      show|diff|log)
        case $name in
          -p|-s|-M|--patch|--no-patch|--stat|--numstat|--shortstat|--name-only|--name-status|--raw|--summary|--full-index|--no-abbrev|--no-color|--oneline|--no-renames|--no-ext-diff|--no-textconv) valid=1 ;;
          --abbrev|--find-renames|--diff-filter|--unified|--format|--pretty|--diff-algorithm) valid=1; takes_value=1 ;;
          *) if [[ $name =~ ^-U[0-9]+$ ]]; then valid=1; fi ;;
        esac
        if [[ ${words[1]} == log ]]; then
          case $name in
            --first-parent|--no-merges|--merges|--reverse|--topo-order|--ancestry-path|--no-decorate|--follow|--all|--left-right) valid=1 ;;
            -n|--max-count|--grep|--author|--since|--after|--until|--before|--date|--decorate) valid=1; takes_value=1 ;;
            *) if [[ $name =~ ^-[0-9]+$ ]]; then valid=1; fi ;;
          esac
        fi ;;
      merge-base)
        case $name in --is-ancestor|--all|--octopus|--independent) valid=1 ;; esac ;;
      merge-tree)
        case $name in
          --write-tree|--messages|--no-messages|--name-only) valid=1 ;;
          --merge-base) valid=1; takes_value=1 ;;
        esac ;;
    esac
    (( valid )) || refuse R5 options unlisted
    if [[ $token == *=* ]]; then
      if [[ $name == --format || $name == --pretty ]]; then
        [[ ${token#*=} != *%G* ]] || refuse R5a signature format
      fi
    elif (( takes_value )); then pending=$name
    fi
  else
    positional "$token"
  fi
done
allow
