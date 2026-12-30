#!/usr/bin/env bash
# Agent PreToolUse: authority precedes every inspection of a named brief.
set -euo pipefail
export LC_ALL=C
HERE=$(cd -- "${BASH_SOURCE[0]%/*}" && pwd -P)
source "$HERE/../../../cycle-checkpoint/reference/checkpoint.sh"
source "$HERE/../screen_verify.sh"
allowed=0 rule=R0 rule_name=internal reason=failure
finish() {
  trap - EXIT
  if (( allowed )); then exit 0; fi
  printf 'screen-guard: refused (%s %s): %.120s\n' "$rule" "$rule_name" "$reason" >&2
  exit 2
}
trap finish EXIT
refuse() { rule=$1; rule_name=$2; reason=$3; exit 2; }
allow() { allowed=1; exit 0; }
# Lexical only: no path test or command is permitted here.
lexical() {
  [[ $1 == /* && $1 != *//* && ! $1 =~ (^|/)\.\.?(/|$) &&
     ! $1 =~ (^|/)(\.config|\.ssh|\.gnupg|\.codex|\.venv|\.git)(/|$) ]]
}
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
                session_id|tool_name|tool_input) slot=$key ;;
              esac
              [[ $key != tool_input ]] || child=input
            elif [[ $context == input && $key == prompt ]]; then slot=prompt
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
# Bounded input, including raw NUL detection, as in the collector guard.
if IFS= read -r -d '' -n 32769 J; then
  while IFS= read -r -d '' -n 65536 _; do :; done
  (( ${#J} <= 32768 )) || refuse R0 input oversize
  refuse R0 input invalid
fi
(( ${#J} <= 32768 )) || refuse R0 input oversize
ws; [[ ${J:0:1} == '{' ]] || refuse R0 json invalid
value 0 root || refuse R0 json invalid
ws; [[ -z $J ]] || refuse R0 json trailing
[[ ${types[tool_name]:-} == '"' ]] || refuse R0 tool missing
[[ ${fields[tool_name]} == Agent ]] || allow
# No prompt inspection until the bundle's registry supplies authority.
[[ ${types[session_id]:-} == '"' ]] || allow
CP_SESSION=${fields[session_id]}
cp_safe_id "$CP_SESSION" || allow
{ cp_registry && cp_registered; } 2>/dev/null || allow
REG_SET=$(cd -- "$CP_SET" 2>/dev/null && pwd -P) || allow
# Context reads have explicit arguments so xtrace records every file access.
context() {
  local file=$1 status lines candidate
  CTX_POLICY=0 CTX_SCRATCH=''
  [[ ! -L $file ]] || return 1
  [[ -e $file ]] || return 0
  [[ -f $file && -r $file ]] || return 1
  status=0
  grep -qE '^SENSITIVE_POLICY=.+$' -- "$file" 2>/dev/null || status=$?
  case $status in 0) CTX_POLICY=1 ;; 1) ;; *) return 1 ;; esac
  status=0
  lines=$(grep -E '^CYCLE_SCRATCH_ROOT=' -- "$file" 2>/dev/null) || status=$?
  (( status <= 1 )) || return 1
  lines=${lines##*$'\n'}
  if [[ $lines =~ ^CYCLE_SCRATCH_ROOT=(/[^\ ]+)$ ]]; then
    candidate=${BASH_REMATCH[1]}
    if lexical "$candidate"; then CTX_SCRATCH=$candidate; fi
  fi
  return 0
}
context "$REG_SET/hub_context.md" || refuse R0 context invalid
REG_POLICY=$CTX_POLICY SCRATCH=$CTX_SCRATCH SCRATCH_P=''
if [[ -n $SCRATCH ]]; then
  SCRATCH_P=$(cd -- "$SCRATCH" 2>/dev/null && pwd -P) || SCRATCH_P=''
  [[ -n $SCRATCH_P ]] || SCRATCH=''
fi
ENV_OK=0 FALLBACK=0 BRIEF='' PHASH=''
# The plan's \n denotes one optional decoded LF (bash ERE needs a literal LF).
envelope='^Read the frozen brief at (/[A-Za-z0-9_./-]+/(evidence_brief|[A-Za-z0-9_-]+_(brief|prompt))\.md) \(sha256 ([0-9a-f]{64})\) and follow it exactly\. It is your only instruction\.'$'\n''?$'
fallback='(^|[^A-Za-z0-9_./-])(/[A-Za-z0-9_./-]+(_brief|_prompt|/evidence_brief)\.md)([^A-Za-z0-9_./-]|$)'
if [[ ${types[tool_input]:-} == '{' && ${types[prompt]:-} == '"' && ${fields[prompt]} =~ $envelope ]]; then
  ENV_OK=1 BRIEF=${BASH_REMATCH[1]} PHASH=${BASH_REMATCH[4]}
else
  (( ! REG_POLICY )) || refuse R2 envelope required
  if [[ ${types[tool_input]:-} == '{' && ${types[prompt]:-} == '"' && ${fields[prompt]} =~ $fallback ]]; then
    BRIEF=${BASH_REMATCH[2]} FALLBACK=1
  else allow
  fi
fi
ROOT=''
if ! lexical "$BRIEF"; then
  (( ! REG_POLICY )) || refuse R4 lexical unauthorised
  allow
fi
case $BRIEF in
  "$REG_SET"/*) ROOT=$REG_SET ;;
  *)
    if [[ -n $SCRATCH_P && $BRIEF == "$SCRATCH_P"/* ]]; then ROOT=$SCRATCH_P
    elif [[ -n $SCRATCH && $BRIEF == "$SCRATCH"/* ]]; then
      BRIEF=$SCRATCH_P/${BRIEF#"$SCRATCH"/}; ROOT=$SCRATCH_P
    fi ;;
esac
if [[ -z $ROOT ]]; then
  (( ! REG_POLICY )) || refuse R4 unauthorised path
  allow
fi
# Until the parent is contained and its context readable, its policy is unknown.
containment_fail() { refuse R4 "$1" containment; }
rest=${BRIEF#"$ROOT"/} prefix=$ROOT
while [[ $rest == */* ]]; do
  part=${rest%%/*}; rest=${rest#*/}; prefix+=/$part
  [[ ! -L $prefix ]] || containment_fail symlink
  [[ -d $prefix ]] || containment_fail containment
done
SET=$(cd -- "${BRIEF%/*}" 2>/dev/null && pwd -P) || containment_fail containment
[[ $SET == "${BRIEF%/*}" ]] || containment_fail containment
[[ $SET == "$REG_SET" || $SET == "$REG_SET"/* || ( -n $SCRATCH_P && $SET == "$SCRATCH_P"/* ) ]] || containment_fail containment
SET_POLICY=$REG_POLICY
if [[ $SET != "$REG_SET" ]]; then
  context "$SET/hub_context.md" || containment_fail containment
  SET_POLICY=$CTX_POLICY
fi
(( REG_POLICY || SET_POLICY )) || allow
[[ ! -L $BRIEF ]] || containment_fail symlink
[[ -f $BRIEF ]] || containment_fail not-regular
[[ -r $BRIEF ]] || containment_fail not-readable
if (( ENV_OK )); then
  BHASH=$(sha256sum -- "$BRIEF" 2>/dev/null) || containment_fail not-readable
  [[ ${BHASH%% *} == "$PHASH" ]] || refuse R1 hash mismatch
fi
[[ $SET == "$REG_SET" ]] || refuse R3 cross-set mismatch
if (( SET_POLICY )); then
  if ! token=$(sv_verify "$BRIEF" 2>&1); then
    token=${token##*$'\n'}
    [[ $token =~ ^[a-z][a-z-]{0,31}$ ]] || token=verifier
    refuse R1 "$token" certificate
  fi
fi
allow
