#!/usr/bin/env bash
# Snapshot only the canonical RESUME block; also supplies read-only hook functions.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then set -euo pipefail; fi
export LC_ALL=C

cp_fail() { printf 'FAIL %.155s\n' "$1"; exit 1; }
cp_invalid() { CP_WHY="$1"; return 1; }
cp_hash() { local h; h=$(sha256sum < "$1"); printf '%s' "${h%% *}"; }
cp_text_hash() { local h; h=$(printf '%s\n' "$1" | sha256sum); printf '%s' "${h%% *}"; }
cp_safe_id() { [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9_-]{0,95}$ ]]; }
CP_LEDGER_AGENTS='doc-verifier evidence-collector implementation-reviewer implementation-reviewer-opus implementation-reviewer-sonnet implementation-worker plan-drafter plan-worker source-reader'

# Read only the prefix through the first section after RESUME. Never scan logs
# or the ledger. Hash includes the heading and one LF after every line.
cp_resume() {
  local line found=0 count=0
  CP_BODY=''
  [[ -f "$1" && -r "$1" ]] || return 1
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == '## RESUME' ]]; then
      (( found == 0 )) || return 1
      found=1
    elif (( found )) && [[ "$line" == '## '* ]]; then
      break
    fi
    if (( found )); then
      count=$((count + 1))
      (( count <= 15 && ${#line} <= 160 )) || return 1
      CP_BODY+="${line}"$'\n'
    fi
  done < "$1"
  (( found )) || return 1
  CP_BODY=${CP_BODY%$'\n'}
}

cp_path() {
  local token="$1"
  case "$token" in
    @S/*) CP_PATH="$CP_SET/${token#@S/}" ;;
    @R/*) CP_PATH="$CP_ROOT/${token#@R/}" ;;
    /*) CP_PATH="$token" ;;
    *) return 1 ;;
  esac
  [[ ! "$CP_PATH" =~ [[:space:]#] && "$CP_PATH" != *'//'*
     && ! "$CP_PATH" =~ (^|/)\.\.?(/|$) ]] || return 1
}

# Full diagnostics are for explicit validation only; hooks keep cp_resume's
# bounded prefix reader. Line numbers below are state.md line numbers.
cp_problem() {
  [[ -n "$CP_WHY" ]] || CP_WHY="$4"
  CP_ERRORS+=("RESUME $1 $2 bytes=$3 expected $4")
}
cp_field_value() {
  local key="$1" scope="$2" value="${CP_FIELDS[$1]}" token head path stage id kind n
  local -a tokens=()
  local -A monitors=()
  local track_seen=0
  case "$key" in
    Cycle)
      [[ "$value" == plan-cycle || "$value" == implementation-cycle || "$value" == review-cycle || "$value" == spec-cycle ]] || { cp_invalid 'Cycle: expected plan-cycle, implementation-cycle, review-cycle or spec-cycle'; return 1; }
      [[ "$CP_SET" == */"$value"/"${CP_FIELDS[Identity]:-}" ]] || { cp_invalid 'Cycle: set directory mismatch'; return 1; } ;;
    Identity) [[ "$value" == "${CP_SET##*/}" ]] || { cp_invalid 'Identity: set basename mismatch'; return 1; } ;;
    Root) cp_path "$value" && [[ "$value" == /* && ( "$scope" == text || -d "$value" ) ]] || { cp_invalid 'Root: absolute directory required'; return 1; } ;;
    Pins)
      [[ "$value" =~ ^supervisor=[A-Za-z0-9._-]+/(medium|high|xhigh|max)\ expected_CLAUDE_EFFORT=(medium|high|xhigh|max)$ ]] || {
        cp_invalid 'Pins: expected supervisor=model/tier expected_CLAUDE_EFFORT=tier'; return 1;
      }
      [[ "${BASH_REMATCH[1]}" == "${BASH_REMATCH[2]}" ]] || { cp_invalid 'Pins: tier mismatch'; return 1; } ;;
    Cursor)
      [[ "$value" =~ ^round=([0-9]+|none)\ attempt=([0-9]+|none)\ item=([^[:space:]]+)\ stage=(.+)$ ]] || {
        cp_invalid 'Cursor: expected round=... attempt=... item=... stage=...'; return 1;
      }
      stage=${BASH_REMATCH[4]}
      case "$stage" in
        preflight|framed|prompt-frozen|launched|gated|measured|assessed|reviewed|FILED|committed|'phase closed'|'record committed') ;;
        *) cp_invalid "Cursor: unknown stage; use 'record committed' 'phase closed' FILED committed reviewed assessed measured gated launched prompt-frozen framed preflight"; return 1 ;;
      esac ;;
    Profile)
      read -r token head path <<< "$value"
      [[ "$head" =~ ^[a-f0-9]{64}$ && -z "$path" ]] || { cp_invalid 'Profile: expected path and SHA256'; return 1; }
      cp_path "$token" && [[ "$scope" == text || -f "$CP_PATH" ]] || { cp_invalid "Profile: path token $token not found"; return 1; }
      [[ "$scope" == text || "$(cp_hash "$CP_PATH")" == "$head" ]] || { cp_invalid 'Profile: SHA256 mismatch'; return 1; } ;;
    Read)
      read -r -a tokens <<< "$value"; n=${#tokens[@]}
      (( n >= 1 && n <= 5 )) || { cp_invalid "Read: $n tokens (expected 1..5)"; return 1; }
      for token in "${tokens[@]}"; do
        cp_path "$token" && [[ "$scope" == text || -f "$CP_PATH" ]] || { cp_invalid "Read: path token $token not found"; return 1; }
        [[ "$CP_PATH" != "$CP_SET/state.md" && ( "$scope" == text || ! "$CP_PATH" -ef "$CP_SET/state.md" ) ]] || { cp_invalid 'Read: use status for RESUME; never open state.md whole'; return 1; }
      done ;;
    Skip)
      [[ " $value " == *' raw-logs '* && " $value " == *' captures '* && " $value " == *' filed-reviews '* ]] || {
        cp_invalid 'Skip: require raw-logs captures filed-reviews'; return 1;
      } ;;
    Monitors)
      [[ "$value" != none || "${CP_FIELDS[Cursor]:-}" != *' stage=launched' ]] || { cp_invalid 'Monitors: launched requires a task, for example run1=@S/run1.log:log'; return 1; }
      [[ "$value" != none ]] || return 0
      read -r -a tokens <<< "$value"
      for token in "${tokens[@]}"; do
        [[ "$token" == *=*:* ]] || { cp_invalid 'Monitors: expected id=path:kind'; return 1; }
        id=${token%%=*}; path=${token#*=}; kind=${path##*:}; path=${path%:*}
        cp_safe_id "$id" || { cp_invalid "Monitors: invalid id $id"; return 1; }
        cp_safe_id "$kind" || { cp_invalid "Monitors: invalid kind $kind"; return 1; }
        [[ -z "${monitors[$id]+x}" ]] || { cp_invalid "Monitors: duplicate id $id"; return 1; }
        monitors[$id]=1
        cp_path "$path" || { cp_invalid "Monitors: invalid path token $path"; return 1; }
        [[ "$scope" == text || -d "${CP_PATH%/*}" ]] || { cp_invalid "Monitors: parent for $path not found"; return 1; }
      done ;;
    Worktrees)
      [[ "$value" != none ]] || return 0
      read -r -a tokens <<< "$value"
      for token in "${tokens[@]}"; do
        [[ "$token" == *'#'* ]] || { cp_invalid 'Worktrees: expected path#HEAD'; return 1; }
        head=${token##*#}
        [[ "$head" =~ ^[a-f0-9]{7,}$ ]] || { cp_invalid 'Worktrees: HEAD needs at least 7 hex digits'; return 1; }
        cp_path "${token%#*}" && [[ "$scope" == text || -d "$CP_PATH" ]] || { cp_invalid "Worktrees: directory ${token%#*} not found"; return 1; }
      done ;;
    *)
      read -r -a tokens <<< "$value"
      for token in "${tokens[@]}"; do
        case "$token" in
          track=*)
            if [[ "$key" == Workers ]]; then
              (( track_seen == 0 )) || { cp_invalid 'Workers: duplicate track'; return 1; }
              [[ "$token" =~ ^track=(quick|standard|full)$ ]] || { cp_invalid 'Workers: invalid track'; return 1; }
              CP_TRACK=${token#track=}
              track_seen=1
            fi ;;
          @*|/*) cp_path "$token" && [[ "$scope" == text || -e "$CP_PATH" ]] || { cp_invalid "$key: path token $token not found"; return 1; } ;;
        esac
      done ;;
  esac
  return 0
}
cp_fields() {
  local line key value n=0 count=0 found=0 start=0 first='' reason
  local -A numbers=() lengths=()
  local -a keys=()
  CP_TRACK=full; CP_FIELDS=(); CP_ERRORS=(); CP_WHY=''; CP_BODY=''
  local input=${2:-$CP_SET/state.md}
  if [[ ! -f $input || ! -r $input ]]; then
    cp_problem 0 RESUME 0 'RESUME: readable state.md required'
  else
    while IFS= read -r line || [[ -n "$line" ]]; do
      n=$((n + 1))
      if [[ "$line" == '## RESUME' && $found == 0 ]]; then found=1; start=$n
      elif (( found )) && [[ "$line" == '## '* ]]; then
        [[ "$line" != '## RESUME' ]] || cp_problem "$n" RESUME "${#line}" 'RESUME: duplicate heading'
        break
      fi
      (( found )) || continue
      count=$((count + 1)); CP_BODY+="$line"$'\n'
      key=${line%%:*}
      (( count <= 15 )) || cp_problem "$n" "$key" "${#line}" 'RESUME: at most 15 lines'
      (( ${#line} < 161 )) || cp_problem "$n" "$key" "${#line}" 'RESUME: at most 160 bytes per line'
      [[ "$line" != '## RESUME' ]] || continue
      if [[ "$line" != *': '* ]]; then cp_problem "$n" "$key" "${#line}" 'RESUME: expected Key: value'; continue; fi
      key=${line%%: *}; value=${line#*: }
      if [[ ! "$key" =~ ^[A-Za-z][A-Za-z0-9_-]*$ ]]; then cp_problem "$n" "$key" "${#line}" 'RESUME: invalid key'; continue; fi
      [[ "$line" != *'{{'* ]] || cp_problem "$n" "$key" "${#line}" "$key: placeholder remains"
      [[ -n "$value" ]] || cp_problem "$n" "$key" "${#line}" "$key: empty value"
      if [[ -n "${CP_FIELDS[$key]+x}" ]]; then cp_problem "$n" "$key" "${#line}" "$key: duplicate key"; continue; fi
      CP_FIELDS[$key]=$value; numbers[$key]=$n; lengths[$key]=${#line}; keys+=("$key")
    done < "${2:-$CP_SET/state.md}"
    (( found )) || cp_problem 0 RESUME 0 'RESUME: heading missing'
  fi
  CP_BODY=${CP_BODY%$'\n'}
  for key in Cycle Identity Root Profile Pins Cursor Monitors Read Skip Next; do
    [[ -n "${CP_FIELDS[$key]+x}" ]] || cp_problem "$start" "$key" 0 "$key: required key missing"
  done
  CP_ROOT=${CP_FIELDS[Root]:-}
  first=$CP_WHY
  for key in "${keys[@]}"; do
    if ! cp_field_value "$key" "${1:-full}"; then
      reason=$CP_WHY; CP_WHY=$first
      cp_problem "${numbers[$key]}" "$key" "${lengths[$key]}" "$reason"
      first=$CP_WHY
    fi
  done
  CP_WHY=$first
  (( ${#CP_ERRORS[@]} == 0 ))
}
cp_report() {
  # Preserve the one-line stdout FAIL contract; details belong on stderr.
  printf 'FAIL %.155s\n' "$CP_WHY"
  printf '%s\n' "${CP_ERRORS[@]}" >&2
}
cp_ledger_diagnostics() {
  local line n=0 found=0 ledger=0
  [[ -r "$CP_SET/state.md" ]] || return 0
  while IFS= read -r line || [[ -n "$line" ]]; do
    n=$((n + 1))
    if (( ledger )); then
      (( ${#line} < 161 )) || printf 'LEDGER %s bytes=%s > 160\n' "$n" "${#line}" >&2
    elif [[ "$line" == '## RESUME' ]]; then found=1
    elif (( found )) && [[ "$line" == '## '* ]]; then ledger=1
    fi
  done < "$CP_SET/state.md"
}
cp_ledger() {
  local line="$1" old a b c d rest stamp identity mode agent_valid=0
  local agent_start=$'^[ \t]*AGENT([[:space:]]|$)'
  local agent_form='^AGENT ([^[:space:]]+) ([^[:space:]]+) tokens=([0-9]+|\?) ms=([0-9]+|\?)$'
  local local_form='^LOCAL ([A-Za-z0-9][A-Za-z0-9_-]{0,39}) (status|chat|summarise|embed|rank|project)/(gemma|embed|-) exit=([0-9]{1,3}) ms=([0-9]{1,9}|\?) sha=([0-9a-f]{12}|-)$'
  local anchors_form='^ANCHORS ([A-Za-z0-9][A-Za-z0-9_-]{0,39}) ok=([0-9]{1,6}) bad=([0-9]{1,6}) answers=([0-9]{1,6}) verdict=(pass|discard|error)$'
  local screen_form='^SCREEN ([A-Za-z0-9][A-Za-z0-9_-]{0,39}) (clear|blocked|failed) files=([0-9]{1,6}) hits=([0-9]{1,6}) unscreened=([0-9]{1,6}) calls=([0-9]{1,4}) ms=([0-9]{1,9}|\?)$'
  local gate_form='^GATE ([A-Z][A-Z0-9-]{0,39})-SENSITIVE ([A-Za-z0-9][A-Za-z0-9_-]{0,39}) trigger=[a-e] paths=([0-9]{1,6}) classes=((pii|client|corporate|secret)(,(pii|client|corporate|secret)){0,3}|-)$'
  local route_timing=' exit=([0-9]{1,3}|-) ms=([0-9]+|\?)'
  local route_status="status/(ok|unavailable)${route_timing}"' ver=([0-9]+\.[0-9]+\.[0-9]+((a|b|rc)[0-9]+)?|-) pol=([0-9a-f]{12}|-)'
  local route_row='[a-z][a-z0-9-]{0,15}/(agree|differ|none|drift|refused|error|timeout|nofamily)'
  route_row+="${route_timing}"' would=([!-.0-~]+/[!-.0-~]+/[!-.0-~]+|long|-) sha=([0-9a-f]{12}|-)'
  local route_form="^ROUTE [A-Za-z0-9][A-Za-z0-9_-]{0,39} ($route_status|$route_row)$"
  local route_start=$'^[ \t]*ROUTE([[:space:]]|$)'
  local local_start=$'^[ \t]*LOCAL([[:space:]]|$)'
  local anchors_start=$'^[ \t]*ANCHORS([[:space:]]|$)'
  local screen_start=$'^[ \t]*SCREEN([[:space:]]|$)'
  local gate_start='^GATE [A-Z0-9-]+-SENSITIVE '
  local form='' grammar='' form_valid=0
  CP_WHY=''
  [[ -f "$CP_SET/state.md" ]] || { cp_invalid 'ledger: state.md missing'; return 1; }
  [[ -n "${line//[[:space:]]/}" ]] || { cp_invalid 'ledger: empty line'; return 1; }
  [[ "$line" != *$'\n'* && "$line" != *$'\r'* ]] || { cp_invalid 'ledger: exactly one line required'; return 1; }
  if (( ${#line} > 160 )); then
    stamp=$(date -u +%FT%TZ)
    printf '%s bytes=%s %s\n' "$stamp" "${#line}" "$line" >> "$CP_SET/ledger_rejected.txt" || {
      cp_invalid 'ledger: cannot preserve rejected payload'; return 1;
    }
    cp_invalid "ledger line ${#line} bytes > 160; split or use notes.md"; return 1
  fi
  [[ "$line" != *'{{'* ]] || { cp_invalid 'ledger: placeholder remains'; return 1; }
  if [[ "$line" =~ $agent_start ]]; then
    if [[ "$line" =~ $agent_form ]]; then
      b=${BASH_REMATCH[1]}; c=${BASH_REMATCH[2]}
      if cp_safe_id "$b" && [[ " $CP_LEDGER_AGENTS " == *" $c "* && " $CP_LEDGER_AGENTS " != *" $b "* ]]; then
        agent_valid=1
      fi
    fi
    if (( ! agent_valid )); then
      stamp=$(date -u +%FT%TZ)
      printf '%s bytes=%s %s\n' "$stamp" "${#line}" "$line" >> "$CP_SET/ledger_rejected.txt" || {
        cp_invalid 'ledger: cannot preserve rejected payload'; return 1;
      }
      cp_invalid 'ledger: expected AGENT <attempt-id> <agent> tokens=<n|?> ms=<n|?>'; return 1
    fi
  fi
  if [[ "$line" =~ $local_start ]]; then
    form=$local_form
    grammar='LOCAL <id> <cmd>/<alias> exit=<0-999> ms=<n|?> sha=<12hex|->'
  elif [[ "$line" =~ $anchors_start ]]; then
    form=$anchors_form
    grammar='ANCHORS <id> ok=<n> bad=<n> answers=<n> verdict=<pass|discard|error>'
  elif [[ "$line" =~ $screen_start ]]; then
    form=$screen_form
    grammar='SCREEN <id> <clear|blocked|failed> files=<n> hits=<n> unscreened=<n> calls=<0-9999> ms=<n|?>'
  elif [[ "$line" =~ $gate_start ]]; then
    form=$gate_form
    grammar='GATE <label>-SENSITIVE <id> trigger=<a-e> paths=<n> classes=<pii,client,corporate,secret|->'
  elif [[ "$line" =~ $route_start ]]; then
    form=$route_form
    grammar='ROUTE <id> status/<s> exit=<n|-> ms=<n|?> ver=<X.Y.Z[aN|bN|rcN]|-> pol=<h> or ROUTE <id> <row>/<r> exit=<n|-> ms=<n|?> would=<w> sha=<h>'
  fi
  if [[ -n "$form" ]]; then
    if [[ "$line" =~ $form ]]; then
      form_valid=1
      # Projection is bookkeeping, and has no model alias.
      if [[ "$form" == "$local_form" && "${BASH_REMATCH[2]}" == project && "${BASH_REMATCH[3]}" != - ]]; then
        form_valid=0
      fi
    fi
    if (( ! form_valid )); then
      stamp=$(date -u +%FT%TZ)
      printf '%s bytes=%s %s\n' "$stamp" "${#line}" "$line" >> "$CP_SET/ledger_rejected.txt" || {
        cp_invalid 'ledger: cannot preserve rejected payload'; return 1;
      }
      cp_invalid "ledger: expected $grammar"; return 1
    fi
  fi
  read -r a b c d rest <<< "$line"
  if [[ "$a" == CHECKPOINT && "$b" =~ ^[0-9]+$ && "$c" =~ ^[a-f0-9]{64}$ && "$d" == "checkpoint$b.md" ]]; then
    identity="$a $b $c $d"
    local found=0 ledger=0
    while IFS= read -r old || [[ -n "$old" ]]; do
      if (( ledger )); then
        read -r a b c d rest <<< "$old"
        [[ "$identity" != "$a $b $c $d" ]] || {
          cp_invalid 'ledger: CHECKPOINT line already present'; return 1;
        }
      elif [[ "$old" == '## RESUME' ]]; then found=1
      elif (( found )) && [[ "$old" == '## '* ]]; then ledger=1
      fi
    done < "$CP_SET/state.md"
  fi
  # Respect read-only files even for a privileged test invocation.
  mode=$(stat -c %a -- "$CP_SET/state.md")
  [[ -w "$CP_SET/state.md" ]] && (( (8#$mode & 8#222) != 0 )) || { cp_invalid 'ledger: state.md not writable'; return 1; }
  if ! { printf '%s\n' "$line" >> "$CP_SET/state.md"; } 2>/dev/null; then
    cp_invalid 'ledger: state.md append failed'; return 1
  fi
}
cp_has_ledger() {
  local line found=0 closed=0
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == '## RESUME' ]]; then found=1
    elif (( found )) && [[ "$line" == '## '* ]]; then closed=1
    fi
    if (( closed )) && [[ "$line" == '## LEDGER' ]]; then return 0; fi
  done < "$CP_SET/state.md"
  return 1
}

cp_registry() {
  CP_REG=${CYCLE_CHECKPOINT_REGISTRY:-${HOME:-}/.claude/cycle-checkpoints}
  [[ "$CP_REG" == /* && -n "${HOME:-}${CYCLE_CHECKPOINT_REGISTRY:-}" ]] || return 1
}

# Bounded JSON parser: no jq/Python, no eval, no grep over quoted instructions.
# Only top-level scalar fields are retained; nested objects cannot spoof them.
cp_json_ws() { CP_JSON="${CP_JSON#"${CP_JSON%%[!$' \t\r\n']*}"}"; }
cp_json_string() {
  local re='^"([^"\\]|\\["\\/bfnrt]|\\u[0-9a-fA-F]{4})*"' raw
  [[ "$CP_JSON" =~ $re ]] || return 1
  raw=${BASH_REMATCH[0]}; CP_JSON=${CP_JSON:${#raw}}
  raw=${raw:1:${#raw}-2}
  # Decoding is deferred to cp_hook_input for the few retained fields.
  CP_VALUE=$raw
}
cp_json_value() {
  local depth="$1" kind key value sep re scalar
  (( depth <= 16 )) || return 1
  cp_json_ws; kind=${CP_JSON:0:1}
  case "$kind" in
    '"') cp_json_string ;;
    '{'|'[')
      CP_JSON=${CP_JSON:1}; cp_json_ws
      if [[ "$kind${CP_JSON:0:1}" == '{}' || "$kind${CP_JSON:0:1}" == '[]' ]]; then
        CP_JSON=${CP_JSON:1}; return 0
      fi
      while :; do
        key=''
        if [[ "$kind" == '{' ]]; then
          cp_json_string || return 1; key=$CP_VALUE; cp_json_ws
          [[ "${CP_JSON:0:1}" == ':' ]] || return 1
          CP_JSON=${CP_JSON:1}
        fi
        cp_json_ws; scalar=${CP_JSON:0:1}
        CP_VALUE=''; cp_json_value "$((depth + 1))" || return 1; value=$CP_VALUE
        if (( depth == 0 )) && [[ "$kind" == '{' ]]; then
          case "$key" in
            session_id|trigger|source|hook_event_name)
              [[ "$scalar" == '"' ]] || return 1
              [[ -z "${CP_INPUT[$key]+x}" ]] || return 1
              CP_INPUT[$key]=$value ;;
          esac
        fi
        cp_json_ws; sep=${CP_JSON:0:1}; CP_JSON=${CP_JSON:1}
        if [[ "$kind$sep" == '{}' || "$kind$sep" == '[]' ]]; then break; fi
        [[ "$sep" == ',' ]] || return 1
        cp_json_ws
      done ;;
    *)
      re='^(null|true|false|-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?)'
      [[ "$CP_JSON" =~ $re ]] || return 1
      CP_JSON=${CP_JSON:${#BASH_REMATCH[0]}}; CP_VALUE='' ;;
  esac
}
cp_hook_input() {
  local key raw decoded part
  CP_INPUT=(); CP_JSON=''
  # Reject oversize input rather than spending seconds parsing it.
  IFS= read -r -d '' -n 32769 CP_JSON || true
  (( ${#CP_JSON} <= 32768 )) || return 1
  cp_json_ws; [[ "${CP_JSON:0:1}" == '{' ]] || return 1
  cp_json_value 0 || return 1
  cp_json_ws; [[ -z "$CP_JSON" ]] || return 1
  for key in "${!CP_INPUT[@]}"; do
    raw=${CP_INPUT[$key]}; decoded=''
    while [[ -n "$raw" ]]; do
      if [[ "${raw:0:1}" != \\ ]]; then
        decoded+=${raw:0:1}; raw=${raw:1}
      elif [[ "${raw:0:2}" == '\u' && "${raw:2:4}" =~ ^00[2-7][0-9a-fA-F]$ ]]; then
        printf -v part '%b' "\\x${raw:4:2}"; decoded+=$part; raw=${raw:6}
      elif [[ "${raw:0:2}" == '\/' ]]; then
        decoded+='/'; raw=${raw:2}
      else return 1
      fi
    done
    CP_INPUT[$key]=$decoded
  done
  CP_SESSION=${CP_INPUT[session_id]:-}
  cp_safe_id "$CP_SESSION" || return 1
}

# Missing/malformed pointers or missing state identify no active registration.
# No scanning other sessions or relying on cwd; explicit set= is the fallback.
cp_registered() {
  cp_registry || return 1
  local pointer="$CP_REG/$CP_SESSION.path" line n=0
  [[ -f "$pointer" && ! -L "$pointer" && -O "$pointer" ]] || return 1
  (( $(stat -c %s -- "$pointer") <= 4097 )) || return 1
  CP_FILE=''
  while IFS= read -r line || [[ -n "$line" ]]; do
    n=$((n + 1)); (( n == 1 && ${#line} <= 4096 )) || return 1
    CP_FILE=$line
  done < "$pointer"
  [[ "$CP_FILE" == /*/checkpoint+([0-9]).md ]] || return 1
  [[ -f "$CP_FILE" && ! -L "$CP_FILE" && -O "$CP_FILE" ]] || return 1
  CP_SET=${CP_FILE%/*}
  [[ -f "$CP_SET/state.md" ]] || return 1
  cp_snapshot || return 1
  # The stamp records the writer; owned pointers may alias older session IDs.
}
cp_snapshot() {
  local -a header=()
  (( $(stat -c %s -- "$CP_FILE") <= 3220 )) || return 1
  local lines; lines=$(wc -l < "$CP_FILE")
  (( lines >= 16 && lines <= 20 )) || return 1
  mapfile -t -n 5 header < "$CP_FILE"
  [[ "${header[0]:-}" == '# cycle-checkpoint v1' && "${header[1]:-}" =~ ^Number:\ [1-9][0-9]*$
     && "${header[2]:-}" =~ ^UTC:\ [0-9TZ:-]+$ && "${header[3]:-}" =~ ^Resume-SHA256:\ [a-f0-9]{64}$
     && "${header[4]:-}" == Session:* ]] || return 1
  CP_NUMBER=${header[1]#Number: }
  CP_RESUME_HASH=${header[3]#Resume-SHA256: }
  CP_STAMP_SESSION=${header[4]#Session: }
  cp_safe_id "$CP_STAMP_SESSION" || return 1
  cp_resume "$CP_FILE" || return 1
  [[ "$(cp_text_hash "$CP_BODY")" == "$CP_RESUME_HASH" ]] || return 1
  # Structural headings, pins and existing paths are checked when made, and
  # again by the supervisor. Hooks must still recover a removed worktree.
  [[ "$CP_BODY"$'\n' == *$'\nCycle: plan-cycle\n'* || "$CP_BODY"$'\n' == *$'\nCycle: implementation-cycle\n'* || "$CP_BODY"$'\n' == *$'\nCycle: review-cycle\n'* || "$CP_BODY"$'\n' == *$'\nCycle: spec-cycle\n'* ]] || return 1
}

# NEXT is evidence written by the owner, never an executable script.
cp_next_destination() {
  local dest="$1" identity="$2"
  [[ "$dest" == /*/.claude/cycle/next/"$identity.md" ]] || cp_fail 'Destination: expected root/.claude/cycle/next/set-id.md'
  CP_ROOT=${dest%/.claude/cycle/next/*}
  cp_path "$CP_ROOT" && [[ -d "$CP_ROOT" && "$(realpath -e -- "$CP_ROOT")" == "$CP_ROOT" ]] || cp_fail 'Root: canonical directory required'
  [[ "$(realpath -m -- "$dest")" == "$dest" ]] || cp_fail 'Destination: symlink or non-canonical path'
  [[ ! -e "$dest" || -f "$dest" ]] || cp_fail 'Destination: regular file required'
}

cp_next_close() {
  local dest="$1" line identity tmp='' digest
  [[ -f "$dest" && ! -L "$dest" ]] || cp_fail 'Destination: existing regular hand-off required'
  IFS= read -r line < "$dest" || cp_fail 'Identity: missing line'
  [[ "$line" =~ ^\#\ Next\ session\ —\ (plan-cycle|implementation-cycle|review-cycle|spec-cycle)\ ([A-Za-z0-9][A-Za-z0-9_-]*)$ ]] || cp_fail 'Identity: invalid hand-off'
  local kind=${BASH_REMATCH[1]} caller=${2:-} own_set=''
  identity=${BASH_REMATCH[2]}
  cp_next_destination "$dest" "$identity"
  if [[ -n ${CYCLE_SCRATCH_ROOT:-} && -d "$CYCLE_SCRATCH_ROOT/$kind/$identity" ]]; then
    own_set="$CYCLE_SCRATCH_ROOT/$kind/$identity"
  fi
  [[ -n $caller || -n $own_set ]] || cp_fail 'Set: cannot resolve hand-off set without caller set'
  if [[ -n $caller ]]; then
    cp_resolve_set "$caller" || cp_fail "$CP_WHY"
    caller=$CP_SET
    if [[ $caller != "$own_set" ]]; then cp_guard || exit $?; fi
  fi
  if [[ -n $own_set ]]; then
    cp_resolve_set "$own_set" || cp_fail "$CP_WHY"
    if [[ -n $caller && $caller != "$own_set" ]]; then
      cp_guard close-other || exit $?
    else
      cp_guard || exit $?
    fi
  fi
  tmp=$(mktemp "${dest%/*}/.next.XXXXXX")
  trap 'rm -f -- "${tmp:-}"' EXIT
  printf '%s\nStatus: closed\n' "$line" > "$tmp"
  digest=$(cp_hash "$tmp")
  chmod 644 "$tmp"
  mv -f -- "$tmp" "$dest"; tmp=''
  CP_SET=${caller:-$own_set}
  cp_beat
  printf 'NEXT %s .claude/cycle/next/%s.md\n' "$digest" "$identity"
}

# Validate the first section before the shared heading and path checks.
cp_next_decisions() {
  local kind line id='' field label value start=1 i step=5 none_seen=0
  local -a ordered=(Question Options Recommended Cost Blocks)
  local -A seen=()
  [[ ${lines[1]} == 'Status: '* ]] || cp_fail 'Status: expected after identity'
  [[ ${lines[2]:-} == 'Stop: '* ]] || cp_fail 'Stop: required after Status'
  kind=${lines[2]#Stop: }
  case "$kind" in decision|gate|hold|unreviewed|failure|complete|offer) ;;
    *) cp_fail "Stop: unknown kind $kind" ;; esac
  while (( start < ${#lines[@]} )) && [[ ${lines[start]} != '## '* ]]; do ((start+=1)); done
  [[ ${lines[start]:-} == '## Decisions' ]] || cp_fail 'Decisions: must be the first section'
  i=$((start+1))
  while (( i < ${#lines[@]} )) && [[ ${lines[i]} != '## '* ]]; do
    line=${lines[i]}
    ((i+=1))
    (( i-start <= 60 )) || cp_fail 'Decisions: exceeds 60 lines'
    if [[ ! $line =~ [^[:space:]] ]]; then
      (( step == 5 )) || cp_fail "Decisions: $id lacks ${ordered[step]} before blank line"
    elif [[ $kind != decision && $kind != gate ]]; then
      [[ $line == none && $none_seen == 0 ]] || cp_fail "Decisions: expected none for $kind"
      none_seen=1
    elif [[ $line == '### '* ]]; then
      (( step == 5 )) || cp_fail "Decisions: $id lacks ${ordered[step]}"
      id=${line#\#\#\# }
      id=${id#"${id%%[![:space:]]*}"}
      id=${id%"${id##*[![:space:]]}"}
      [[ -n $id ]] || cp_fail 'Decisions: empty entry name'
      [[ ! ${seen[$id]+x} ]] || cp_fail "Decisions: duplicate $id"
      seen[$id]=1
      step=0
    else
      label=${line%%:*}
      [[ -n $id ]] || cp_fail "Decisions: unexpected line $line"
      if [[ $line == *:* ]]; then
        for field in "${ordered[@]:0:step}"; do
          [[ $label != "$field" ]] || cp_fail "Decisions: $id repeats $field"
        done
      fi
      (( step < 5 )) || cp_fail "Decisions: $id: unexpected line $line"
      field=${ordered[step]}
      [[ $line == "$field:"* ]] || cp_fail "Decisions: $id lacks $field before $label"
      value=${line#*:}
      [[ $value == ' '* && $value =~ [^[:space:]] ]] || cp_fail "Decisions: $id empty $field"
      if [[ $field == Cost ]]; then
        [[ $value =~ ^\ (CHEAP|EXPENSIVE)\ —\ .*[^[:space:]] ]] || cp_fail "Decisions: $id invalid Cost"
      fi
      ((step+=1))
    fi
  done
  if [[ $kind == decision || $kind == gate ]]; then
    [[ -n $id ]] || cp_fail 'Decisions: expected entry'
    (( step == 5 )) || cp_fail "Decisions: $id lacks ${ordered[step]}"
  else
    (( none_seen )) || cp_fail "Decisions: expected none for $kind"
  fi
  (( total_lines-(i-start) <= 60 )) || cp_fail 'NEXT: exceeds 60 lines'
}

cp_next() {
  local dest="$1" line key value section='' token path latest='' cited digest body
  local tmp='' before result resume=0 no_command=0 commands=0 action_count=0 spec_count=0 punctuation='[].,;:)]+$'
  local -a lines=() tokens=()
  local -A fields=() sections=()
  [[ -f "$CP_SET/NEXT.md" && ! -L "$CP_SET/NEXT.md" ]] || cp_fail 'NEXT: regular file required'
  before=$(cp_hash "$CP_SET/NEXT.md")
  mapfile -t lines < "$CP_SET/NEXT.md"
  local total_lines=${#lines[@]}
  while (( ${#lines[@]} )) && [[ -z "${lines[-1]}" ]]; do unset 'lines[-1]'; done
  (( ${#lines[@]} >= 2 )) || cp_fail 'NEXT: missing identity or status'
  body=$(cat "$CP_SET/NEXT.md")
  [[ "$body" != *'{{'* ]] || cp_fail 'NEXT: placeholder remains'
  local cycle="${CP_SET%/*}" identity="${CP_SET##*/}"
  cycle=${cycle##*/}
  [[ "$cycle" == plan-cycle || "$cycle" == implementation-cycle || "$cycle" == review-cycle || "$cycle" == spec-cycle ]] || cp_fail 'Cycle: invalid set directory'
  [[ "$identity" =~ ^[A-Za-z0-9][A-Za-z0-9_-]*$ ]] || cp_fail 'Identity: unsafe set basename'
  [[ "${lines[0]}" == "# Next session — $cycle $identity" ]] || cp_fail 'Identity: set mismatch'
  cp_next_destination "$dest" "$identity"
  if (( ${#lines[@]} == 2 )) && [[ "${lines[1]}" == 'Status: closed' ]]; then
    (( total_lines <= 60 )) || cp_fail 'NEXT: exceeds 60 lines' # Closed stubs deliberately survive missing historical evidence.
  else
    cp_next_decisions
    for line in "${lines[@]:1}"; do
      if [[ "$line" == '## '* ]]; then
        section=${line#'## '}
        case "$section" in Paste|Next|Decisions|Preconditions|'Already done'|Read|'Do not read'|Pins) ;;
          *) cp_fail "Headings: unknown $section" ;; esac
        [[ -z "${sections[$section]+x}" ]] || cp_fail "Headings: duplicate $section"
        sections[$section]=0
      elif [[ -n "$line" && "$line" != '```'* ]]; then
        if [[ -z "$section" ]]; then
          [[ "$line" == *': '* ]] || cp_fail 'Identity: expected Key: value'
          key=${line%%: *}; value=${line#*: }
          case "$key" in Status|Stop|Root|Set|Checkpoint) ;; *) cp_fail "Identity: unknown key $key" ;; esac
          [[ -n "$value" && -z "${fields[$key]+x}" ]] || cp_fail "$key: empty or duplicate"
          fields[$key]=$value
        else
          sections[$section]=$(( ${sections[$section]} + 1 ))
          # A precondition names a HEAD when it carries a 40-hex run, a 12-hex run or the word HEAD/head/detached
          # outside a path component (path separators, `_` and `-` do not bound a match).
          if [[ "$section" == Preconditions && ( "$line" =~ [0-9a-f]{40} || "$line" =~ (^|[^0-9a-f/_-])[0-9a-f]{12}([^0-9a-f/_-]|$) || "$line" =~ (^|[^[:alnum:]_/-])([Hh][Ee][Aa][Dd]|[Dd]etached)([^[:alnum:]_/-]|$) ) ]]; then
            local precondition='^/[^[:space:]]+ ([^[:space:]]+) [0-9a-f]{40} as of [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z$'
            [[ "$line" =~ $precondition ]] || cp_fail 'Preconditions: expected path branch HEAD as of UTC stamp'
            token=${BASH_REMATCH[1]}
            [[ "$token" != detached@* || "$token" =~ ^detached@[0-9a-f]{12}$ ]] || cp_fail 'Preconditions: expected detached@<sha12>'
          fi
          if [[ "$section" == Paste ]]; then
            if [[ "$line" == 'none — '* && "$line" != 'none — ' ]]; then
              [[ ${fields[Stop]} != decision && ${fields[Stop]} != gate ]] || cp_fail 'Paste: decision or gate requires a continuation command'
              no_command=1; continue
            fi
            [[ "$line" == /* ]] || cp_fail 'Paste: command must start with /'
            read -r -a tokens <<< "$line"
            commands=$((commands + 1))
            # Bare skill names only; the plugin launch prefix (/cycles:cycle-*) is rejected as unknown (B2, 1.9.0).
            case "${tokens[0]}" in
              /cycle-checkpoint)
                [[ "$line" == "/cycle-checkpoint resume set=$CP_SET" && $resume == 0 ]] || cp_fail 'Paste: invalid resume command'
                resume=1 ;;
              /cycle-plan|/cycle-implement|/cycle-review|/cycle-spec)
                [[ " $line " == *" root=$CP_ROOT "* && " $line " == *" next="* ]] || cp_fail 'Paste: commission needs root= and next='
                if [[ "${tokens[0]}" == /cycle-plan ]]; then
                  [[ " $line " =~ \ rounds=[1-9][0-9]*\  ]] || cp_fail 'Paste: commission needs rounds='
                  spec_count=0
                  for token in "${tokens[@]:1}"; do
                    [[ "$token" == spec=* ]] || continue
                    [[ "$token" == spec=/* ]] || cp_fail 'Paste: spec= needs an absolute path'
                    (( ++spec_count == 1 )) || cp_fail 'Paste: duplicate spec='
                  done
                elif [[ "${tokens[0]}" == /cycle-spec ]]; then
                  [[ "${tokens[1]:-}" == /* ]] || cp_fail 'Paste: spec needs an absolute narrative path'
                  local depth_count=0
                  for token in "${tokens[@]:2}"; do
                    [[ "$token" == depth=* ]] || continue
                    (( ++depth_count == 1 )) || cp_fail 'Paste: duplicate depth='
                    [[ "$token" == depth=light || "$token" == depth=full ]] || cp_fail 'Paste: depth must be light or full'
                  done
                elif [[ "${tokens[0]}" == /cycle-implement ]]; then
                  [[ "${tokens[1]:-}" == /* && " $line " == *' phases='* ]] || cp_fail 'Paste: commission needs plan and phases='
                else
                  [[ "${tokens[1]:-}" =~ ^https://[^[:space:]?#]+/(pulls|pull|pullrequest)/[1-9][0-9]*/?$ ]] || cp_fail 'Paste: review needs an HTTPS PR URL'
                  action_count=0
                  for token in "${tokens[@]:2}"; do
                    if [[ "$token" == action=* ]]; then
                      [[ "$token" == action=review || "$token" == action=merge ]] || cp_fail 'Paste: review action must be review or merge'
                      action_count=$((action_count + 1))
                    fi
                  done
                  [[ "$action_count" == 1 ]] || cp_fail 'Paste: review needs exactly one explicit action='
                fi
                [[ " $line " == *" next=$dest "* || " $line " == *" next=$CP_SET/NEXT.md "* ]] || cp_fail 'Paste: next= must name this hand-off'
                ;;
              /cycle-docs)
                # D-CSC-5: standalone sweep; instructions= is retired.
                [[ " $line " != *" instructions="* ]] || cp_fail 'Paste: cycle-docs takes no instructions= (retired 2026-09-18)'
                [[ " $line " == *" root=$CP_ROOT "* ]] || cp_fail 'Paste: cycle-docs needs root='
                if [[ " $line " == *" next="* ]]; then
                  [[ " $line " == *" next=$dest "* || " $line " == *" next=$CP_SET/NEXT.md "* ]] || cp_fail 'Paste: next= must name this hand-off'
                fi
                ;;
              *) cp_fail 'Paste: unknown cycle command' ;;
            esac
          fi
        fi
      fi
    done
    for key in Status Root Set Checkpoint; do
      [[ -n "${fields[$key]:-}" ]] || cp_fail "$key: required field missing"
    done
    for key in Paste Next Decisions Preconditions 'Already done' Read 'Do not read' Pins; do
      [[ -n "${sections[$key]:-}" && "${sections[$key]}" != 0 ]] || cp_fail "Headings: missing or empty $key"
    done
    [[ "${fields[Root]}" == "$CP_ROOT" && "${fields[Set]}" == "$CP_SET" ]] || cp_fail 'Identity: root or set mismatch'
    [[ "${fields[Status]}" != closed ]] || cp_fail 'Status: closed requires the two-line stub'
    (( (commands > 0 && no_command == 0) || (commands == 0 && no_command == 1 && sections[Paste] == 1) )) || cp_fail 'Paste: use commands or exactly none — reason'
    # Plain absolute paths, including key=/path arguments; no shell evaluation.
    section=''
    for line in "${lines[@]}"; do
      [[ "$line" != '## '* ]] || section=${line#'## '}
      line=${line//\`/}; line=${line//\"/}; line=${line//\'/}; line=${line//</ }
      read -r -a tokens <<< "$line"
      for key in "${!tokens[@]}"; do
        token=${tokens[$key]}
        if [[ "$section" == Paste && "$key" == 0 ]]; then continue; fi
        if [[ "$token" =~ (^|[=\(\[])(/[^[:space:]]*) ]]; then
          path=${BASH_REMATCH[2]}
          if [[ "$path" =~ $punctuation ]]; then path=${path%"${BASH_REMATCH[0]}"}; fi
          [[ "$path" =~ ^/[A-Za-z][A-Za-z0-9-]*$ ]] && continue
          cp_path "$path" && [[ -e "$CP_PATH" ]] || cp_fail "Paths: $path not found or invalid"
        fi
      done
    done
    # Read is a bounded list of existing files, one bare absolute path per line.
    section=''; key=0
    for line in "${lines[@]}"; do
      if [[ "$line" == '## '* ]]; then section=${line#'## '}; continue; fi
      [[ "$section" == Read && -n "$line" ]] || continue
      [[ "$line" == none ]] && continue
      cp_path "$line" && [[ -f "$CP_PATH" && "$line" != "$CP_SET/state.md" ]] || cp_fail 'Read: expected bare file, e.g. /workspace/commission.md; never whole state.md'
      key=$((key + 1)); (( key <= 5 )) || cp_fail 'Read: exceeds five files'
    done
    # Version sort avoids lexical checkpoint9 > checkpoint10 and arithmetic overflow.
    for path in "$CP_SET"/checkpoint*.md; do
      [[ "${path##*/}" =~ ^checkpoint[1-9][0-9]*\.md$ ]] || continue
      latest=$(printf '%s\n%s\n' "$latest" "$path" | sort -V | tail -n 1)
    done
    if [[ -z "$latest" ]]; then
      [[ "${fields[Checkpoint]}" == 'none — '* && "${fields[Checkpoint]}" != 'none — ' ]] || cp_fail 'Checkpoint: no snapshot; give the early-stop reason'
    else
      read -r cited digest value <<< "${fields[Checkpoint]}"
      [[ "$cited" == "${latest##*/}" && "$digest" =~ ^[a-f0-9]{64}$ && -z "$value" ]] || cp_fail 'Checkpoint: latest filename and SHA256 required'
      CP_FILE=$latest
      [[ ! -L "$latest" ]] && cp_snapshot || cp_fail 'Checkpoint: invalid latest snapshot'
      [[ "$digest" == "$(cp_hash "$latest")" ]] || cp_fail 'Checkpoint: SHA256 mismatch'
      cp_resume "$CP_SET/state.md" && [[ "$(cp_text_hash "$CP_BODY")" == "$CP_RESUME_HASH" ]] || cp_fail 'Checkpoint: current RESUME has moved'
      [[ "$CP_BODY"$'\n' == *$'\nRoot: '"$CP_ROOT"$'\n'* ]] || cp_fail 'Root: checkpoint mismatch'
    fi
  fi
  result="NEXT $before .claude/cycle/next/$identity.md"
  [[ "$(cp_hash "$CP_SET/NEXT.md")" == "$before" ]] || cp_fail 'NEXT: changed during validation'
  if [[ -e "$CP_SET/.owner/consumed/next_${before:0:12}" ]]; then cp_refuse next-taken || exit $?; fi
  mkdir -p -- "${dest%/*}"
  tmp=$(mktemp "${dest%/*}/.next.XXXXXX")
  trap 'rm -f -- "${tmp:-}"' EXIT
  cp -- "$CP_SET/NEXT.md" "$tmp"
  [[ "$(cp_hash "$tmp")" == "$before" ]] || cp_fail 'NEXT: changed during publication'
  chmod 644 "$tmp"
  mv -f -- "$tmp" "$dest"; tmp=''
  if [[ -d "$CP_SET/.owner" ]]; then
    cp_ledger "NEXT $before own" || cp_fail "ledger append: hand-off kept, append NEXT $before own via ledger"
  fi
  printf '%s\n' "$result"
}

cp_resolve_set() {
  local supplied="$1"
  [[ "$supplied" == /* && -d "$supplied" ]] || { cp_invalid 'set missing or not absolute'; return 1; }
  CP_SET=$(realpath -e -- "$supplied") || { cp_invalid 'checkpoint: I/O error'; return 1; }
  [[ "$CP_SET" == "${supplied%/}" && ! "$CP_SET" =~ [[:space:]#] ]] || cp_invalid 'set must be canonical without whitespace or #'
}

cp_last_line() {
  CP_PREFIX="$1" CP_NEXT_PATH="${2:-}" awk '
    ledger {
      if (ENVIRON["CP_NEXT_PATH"] != "") {
        if (/^NEXT[[:space:]]/ && NF == 3 && ($3 == "own" || $3 == ENVIRON["CP_NEXT_PATH"])) latest = $2
      } else if (index($0, ENVIRON["CP_PREFIX"]) == 1) latest = $0
      next
    }
    resume && /^## / { ledger = 1; next }
    $0 == "## RESUME" { resume = 1 }
    END { if (!length(latest)) exit 1; print latest }
  ' "$CP_SET/state.md"
}

cp_query() {
  local verb="$1" key="${3-}"
  [[ $# == 3 ]] || { cp_invalid 'expected a set and query argument'; return 1; }
  cp_resolve_set "$2" || return 1
  if [[ "$verb" == get ]]; then
    # Validate the block itself without opening any referenced evidence.
    cp_fields text || return 1
    if [[ "$key" == track ]]; then printf '%s\n' "$CP_TRACK"; return 0; fi
    [[ "$key" =~ ^[A-Za-z][A-Za-z0-9_-]*$ && -n "${CP_FIELDS[$key]+x}" ]] || { cp_invalid 'field missing'; return 1; }
    printf '%s\n' "${CP_FIELDS[$key]}"
  else
    [[ -f "$CP_SET/state.md" && -r "$CP_SET/state.md" ]] || { cp_invalid 'readable state.md required'; return 1; }
    [[ -n "$key" ]] || { cp_invalid 'empty prefix'; return 1; }
    cp_last_line "$key" || cp_invalid 'no matching ledger line'
  fi
}

cp_owner_read() {
  CP_OWNER='' CP_GEN=0 CP_AGE=0
  local base="$CP_SET/.owner" now
  if [[ -f "$base/log" ]]; then
    read -r _ _ CP_GEN _ < <(tail -1 "$base/log")
    CP_GEN=${CP_GEN#gen=}
  fi
  if [[ -f "$base/claim" ]]; then read -r CP_OWNER _ < "$base/claim"; fi
  if [[ -f "$base/beat" ]]; then
    now=$(date +%s); CP_AGE=$((now - $(stat -c %Y "$base/beat")))
  fi
}

cp_runs() {
  local req id answer
  CP_RUNS=0
  for req in "$CP_SET"/*_run_request.json "$CP_SET"/research/rq*a*/*_run_request.json; do
    [[ -f "$req" && ! -e "${req%request.json}verdict.json" ]] || continue
    id=${req##*/}; id=${id%_run_request.json}
    if [[ ${req%/*} != "$CP_SET" ]]; then
      [[ ${req%/*} == "$CP_SET/research/$id" ]] || { CP_RUNS=$((CP_RUNS+1)); continue; }
      id=research/$id
    fi
    if answer=$(bash "${BASH_SOURCE[0]%/*}/../../cycle-plan/reference/explicit_run.sh" peek "$CP_SET" "$id") &&
       [[ $answer =~ ^RUN\ [^[:space:]]+\ peek/(settled|gone)\  ]]; then continue; fi
    CP_RUNS=$((CP_RUNS+1))
  done
}

cp_refuse() {
  local owner=${CP_OWNER:0:12}
  if [[ ${CP_OPERATION:-} == capture ]]; then
    printf 'CAPTURE refused owner=%s why=%s\n' "${owner:--}" "$1"
  else
    cp_runs
    printf 'CLAIM refused owner=%s beat=%s runs=%s why=%s\n' "${owner:--}" "$CP_AGE" "$CP_RUNS" "$1"
  fi
  return 4
}

cp_guard() {
  local op=${1:-mutation}
  CP_OPERATION=$op
  if [[ ! -d "$CP_SET/.owner" && ! -e "$CP_SET/.owner.lock" && $op != claim ]]; then return 0; fi
  local wait=${CYCLE_CLAIM_LOCK_WAIT-30} stale=${CYCLE_CLAIM_STALE-1800}
  local invalid=''
  if [[ ! $wait =~ ^[0-9]+$ ]]; then invalid=CYCLE_CLAIM_LOCK_WAIT
  elif [[ ! $stale =~ ^[0-9]+$ ]]; then invalid=CYCLE_CLAIM_STALE
  fi
  if [[ -n $invalid ]]; then
    CP_WHY="$invalid must be a whole number"
    printf 'FAIL %s\n' "$CP_WHY"; return 1
  fi
  if [[ $op == claim && ! -d "$CP_SET/.owner" && ! -e "$CP_SET/.owner.lock" && -z ${CLAUDE_CODE_SESSION_ID:-} ]]; then
    cp_owner_read; cp_refuse no-session; return 4
  fi
  command -v flock >/dev/null || { CP_WHY='claim requires flock'; printf 'FAIL %s\n' "$CP_WHY"; return 1; }
  exec {CP_LOCK}>>"$CP_SET/.owner.lock"
  flock -x -w "$wait" "$CP_LOCK" || { printf 'CLAIM busy lock=%s\n' "$wait"; return 5; }
  cp_owner_read
  [[ -d "$CP_SET/.owner" || $op == claim ]] || return 0
  [[ -n ${CLAUDE_CODE_SESSION_ID:-} ]] || { cp_refuse no-session; return 4; }
  [[ $op != claim ]] || return 0
  if [[ $op == close-other && -z $CP_OWNER ]]; then return 0; fi
  [[ -n $CP_OWNER ]] || { cp_refuse released; return 4; }
  [[ $CP_OWNER == "$CLAUDE_CODE_SESSION_ID" ]] || { cp_refuse owner; return 4; }
}

cp_beat() {
  if [[ -d "$CP_SET/.owner" ]]; then touch -- "$CP_SET/.owner/beat"; fi
}

cp_transition_line() {
  local action=$1 why=$2 reason=${3:-} from='' session=$CLAUDE_CODE_SESSION_ID
  [[ $action != takeover ]] || from=" from=${CP_OWNER:0:12}"
  CP_LINE="CLAIM $action gen=$((CP_GEN+1)) by=${session:0:12}$from why=$why"
  CP_LOG_LINE="$CP_LINE${reason:+ reason=$reason}"
  (( ${#CP_LOG_LINE} <= 160 )) || cp_fail 'claim log line exceeds 160 bytes'
}

cp_transition() {
  local action=$1 base="$CP_SET/.owner" session=$CLAUDE_CODE_SESSION_ID
  CP_GEN=$((CP_GEN+1))
  cp_ledger "$CP_LINE" || cp_fail "$CP_WHY"
  printf '%s\n' "$CP_LOG_LINE" >> "$base/log"
  if [[ $action == release ]]; then rm -- "$base/claim"
  else
    printf '%s %s %s %s %s\n' "$session" "$(hostname)" "$(< /proc/sys/kernel/random/boot_id)" "$(date +%s)" "$CP_GEN" > "$base/claim.new"
    mv -- "$base/claim.new" "$base/claim"
  fi
  cp_beat
}

cp_moved() {
  [[ -f "$CP_SET/.owner/resume.sha256" ]] || return 1
  ! cp_resume "$CP_SET/state.md" || [[ "$(cp_text_hash "$CP_BODY")" != "$(< "$CP_SET/.owner/resume.sha256")" ]]
}

cp_option_value() {
  [[ -n ${2:-} && $2 != --* ]] || cp_fail "$1 requires a value"
}

cp_claim() {
  local next='' takeover=0 reason='' add='' base="$CP_SET/.owner" action=ok why=first moved='' digest='' recent marker marker_tmp
  while (( $# )); do
    case $1 in
      --next) cp_option_value "$@"; next=$2; shift 2 ;;
      --takeover) takeover=1; shift ;;
      --reason) cp_option_value "$@"; reason=$2; shift 2 ;;
      --addendum) cp_option_value "$@"; add=$2; shift 2 ;;
      *) cp_fail 'unexpected claim argument' ;;
    esac
  done
  [[ $reason != *$'\n'* && $reason != *$'\r'* ]] || cp_fail 'claim reason must be one line'
  cp_guard claim || exit $?
  cp_safe_id "$CLAUDE_CODE_SESSION_ID" || cp_fail 'unsafe session id'
  cp_moved && moved=' resume=moved'
  if [[ $CP_OWNER == "$CLAUDE_CODE_SESSION_ID" ]]; then
    cp_beat
    printf 'CLAIM held %s gen=%s%s\n' "${CP_OWNER:0:12}" "$CP_GEN" "$moved"; return
  fi
  if [[ -n $next ]]; then
    digest=$(cp_hash "$next")
    marker="$base/consumed/next_${digest:0:12}"
    if [[ -e $marker || -L $marker ]]; then cp_refuse next-taken || exit $?; fi
    recent=$(cp_last_line 'NEXT ' ".claude/cycle/next/${CP_SET##*/}.md" || true)
    [[ $recent == "$digest" ]] || { cp_refuse next-stale || exit $?; }
    why=handoff
  elif [[ -n $CP_OWNER ]]; then
    [[ $takeover == 1 && -n $reason ]] || { cp_refuse owner || exit $?; }
    cp_runs
    local stale=${CYCLE_CLAIM_STALE-1800}
    stale=${stale#"${stale%%[!0]*}"}
    if (( ${#stale} <= ${#CP_AGE} && CP_AGE > 10#${stale:-0} && ! CP_RUNS )); then why=stale
    else
      [[ $add == /* ]] || add="$CP_SET/$add"
      [[ ${add%/*} == "$CP_SET" && ${add##*/} == addendum* && -f $add && ! -L $add ]] || { cp_refuse owner || exit $?; }
      why=addendum
    fi
  elif (( CP_GEN )); then why=handoff
  fi
  [[ -z $CP_OWNER ]] || action=takeover
  cp_transition_line "$action" "$why" "$reason"
  mkdir -p -- "$base/consumed"
  if [[ ! -e "$base/resume.sha256" ]] && cp_resume "$CP_SET/state.md"; then cp_text_hash "$CP_BODY" > "$base/resume.sha256"; fi
  if [[ -n $digest ]]; then
    marker_tmp=$(mktemp "$base/consumed/.pending.XXXXXX")
    printf '%s\n' "$digest" > "$marker_tmp"
    ln -T -- "$marker_tmp" "$marker" || cp_fail 'could not reserve hand-off'
    rm -- "$marker_tmp"
  fi
  cp_transition "$action"
  printf 'CLAIM ok %s gen=%s%s\n' "${CLAUDE_CODE_SESSION_ID:0:12}" "$CP_GEN" "$moved"
}

# One set at a time may use the fixed worktree <kind>-cycle/wt/<key>. Its holder's path is kept beside it.
cp_worktree_refuse() {
  printf 'WORKTREE refused %s holder=%s why=%s\n' "$1" "${2:--}" "$3"
  exit 4
}

cp_worktree_state() {
  local path=$1 name top changes
  if [[ ! -e $path && ! -L $path ]]; then CP_TREE=absent; return; fi
  CP_TREE=foreign
  [[ -d $path && ! -L $path ]] || return 0
  for name in "${!GIT_@}"; do unset "$name"; done
  export GIT_OPTIONAL_LOCKS=0
  top=$(git -C "$path" rev-parse --show-toplevel 2>/dev/null) && [[ $top == "$path" ]] || return 0
  changes=$(git -C "$path" -c core.fsmonitor=false status --porcelain --untracked-files=all 2>/dev/null) || return 0
  if [[ -z $changes ]]; then CP_TREE=clean; else CP_TREE=dirty; fi
}

cp_worktree() {
  local action=${1:-} path=${2:-} reason='' add='' key root holder='' name='' why=free tmp ruled=0
  [[ $action == take || $action == give ]] && [[ -n $path ]] || cp_fail 'usage: checkpoint.sh worktree <set> take <path> [--reason <text>] [--addendum <file>]|give <path>'
  shift 2
  while (( $# )); do
    case $action:$1 in
      take:--reason) cp_option_value "$@"; reason=$2; shift 2 ;;
      take:--addendum) cp_option_value "$@"; add=$2; shift 2 ;;
      *) cp_fail 'unexpected worktree argument' ;;
    esac
  done
  [[ $reason != *$'\n'* && $reason != *$'\r'* ]] || cp_fail 'worktree reason must be one line'
  [[ -d "$CP_SET/.owner" ]] || cp_fail 'worktree requires a claimed set'
  root=${CP_SET%/*}/wt key=${path##*/}
  [[ $key =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ && $path == "$root/$key" ]] || cp_fail "worktree must be $root/<repo-id>"
  if [[ -n $add ]]; then
    [[ $add == /* ]] || add="$CP_SET/$add"
    [[ ${add%/*} == "$CP_SET" && ${add##*/} == addendum* && -f $add && ! -L $add ]] || cp_fail 'worktree addendum must be a file addendum* in the set'
    ruled=1
  fi
  mkdir -p -- "$root"
  [[ ! -L $root && $(realpath -e -- "$root") == "$root" ]] || cp_fail 'worktree root must be canonical'
  local record=$root/.$key.holder lock
  exec {lock}>>"$root/.$key.lock"
  flock -x -w "${CYCLE_CLAIM_LOCK_WAIT-30}" "$lock" || { printf 'WORKTREE busy %s\n' "$key"; exit 5; }
  if [[ -e $record || -L $record ]]; then
    [[ -f $record && ! -L $record ]] && holder=$(< "$record") || cp_fail 'worktree holder record is not a file'
    [[ $holder == "${CP_SET%/*}"/* && ${holder#"${CP_SET%/*}/"} != */* && $holder != *$'\n'* ]] || cp_fail 'worktree holder record is damaged'
    name=${holder##*/}
  fi
  if [[ $action == give ]]; then
    [[ $holder == "$CP_SET" ]] || cp_worktree_refuse "$key" "$name" holder
    [[ ! -e $path && ! -L $path ]] || cp_worktree_refuse "$key" "$name" present
    cp_ledger "WORKTREE give $key" || cp_fail "$CP_WHY"
    rm -- "$record"
    printf 'WORKTREE given %s\n' "$key"; return
  fi
  if [[ $holder == "$CP_SET" ]]; then printf 'WORKTREE held %s\n' "$key"; return; fi
  if [[ -d $holder ]]; then
    [[ ! -e $holder/.owner/claim ]] || cp_worktree_refuse "$key" "$name" live
    CP_SET=$holder cp_runs
    (( ! CP_RUNS )) || cp_worktree_refuse "$key" "$name" runs
  fi
  cp_worktree_state "$path"
  # Only clear ends a set. After a plain release its next session may still need the folder, if there is one.
  if [[ -d $holder && $CP_TREE != absent ]]; then
    [[ -f $holder/.owner/log && $(tail -1 "$holder/.owner/log") =~ ^CLAIM\ release\ .*\ why=clear$ ]] || (( ruled )) ||
      cp_worktree_refuse "$key" "$name" unfinished
  fi
  case $CP_TREE in
    foreign) cp_worktree_refuse "$key" "$name" not-a-worktree ;;
    dirty) (( ruled )) || cp_worktree_refuse "$key" "$name" dirty ;;
    clean)
      if [[ -d $holder ]]; then why=left
      elif (( ! ruled )); then [[ -n $reason ]] || cp_worktree_refuse "$key" "$name" unrecorded; why=reason
      fi ;;
  esac
  if (( ruled )); then why=addendum; fi
  name=${name:--}
  # A ledger line holds 160 bytes.
  cp_ledger "WORKTREE take $key why=$why from=${name:0:60}" || cp_fail "$CP_WHY"
  if [[ -n $reason ]]; then printf '%s %s %s\n' "$(date -u +%FT%TZ)" "$key" "$reason" >> "$CP_SET/.owner/worktrees"; fi
  tmp=$(mktemp "$root/.$key.new.XXXXXX")
  printf '%s\n' "$CP_SET" > "$tmp"
  mv -f -- "$tmp" "$record"
  printf 'WORKTREE ok %s why=%s from=%s\n' "$key" "$why" "$name"
}

cp_freeze() {
  local file name line prior
  local -a lines=()
  (( $# )) || cp_fail 'freeze requires files'
  for file do
    [[ $file == /* ]] || file="$CP_SET/$file"
    [[ $file == "$CP_SET/"* && -f $file && $(realpath -e -- "$file") == "$file" ]] || cp_fail 'freeze requires a regular set file'
    name=${file#"$CP_SET/"}
    case $name in
      state.md|.owner.lock|.owner/*|.stage/*) cp_fail 'cannot freeze set bookkeeping' ;;
    esac
    line="FROZEN $name $(cp_hash "$file")"
    [[ $line != *$'\n'* && ${#line} -le 160 ]] || cp_fail 'invalid FROZEN line'
    prior=$(awk -v name="$name" '/^FROZEN / && substr($0,8,length($0)-72)==name {print;exit}' "$CP_SET/state.md")
    [[ -z $prior || $prior == "$line" ]] || cp_fail "frozen file changed: $name"
    lines+=("$line")
  done
  for line in "${lines[@]}"; do
    name=${line#FROZEN }; name=${name% *}
    chmod 0444 -- "$CP_SET/$name"
    grep -Fxq -- "$line" "$CP_SET/state.md" || cp_ledger "$line" || cp_fail "$CP_WHY"
    printf '%s\n' "$line"
  done
}

cp_replace_resume() {
  local file=${1:-} restore='' tmp body hash
  if [[ $file == --from-checkpoint ]]; then
    [[ $# == 2 && $2 =~ ^[1-9][0-9]*$ ]] || cp_fail 'expected checkpoint number'
    CP_FILE="$CP_SET/checkpoint$2.md"; cp_snapshot || cp_fail 'invalid checkpoint'
    restore=$2; file=$CP_FILE
  else
    [[ $# == 1 && -f $file ]] || cp_fail 'expected RESUME file'
  fi
  cp_fields full "$file" || { cp_report; exit 1; }
  body=$CP_BODY; hash=$(cp_text_hash "$body")
  [[ -n $restore || $(cp_hash "$file") == "$hash" ]] || cp_fail 'expected only the RESUME block'
  tmp=$(mktemp "$CP_SET/.resume.XXXXXX")
  trap 'rm -f -- "${tmp:-}"' EXIT
  "${CYCLE_PYTHON:-python3}" - "$CP_SET/state.md" "$tmp" "$body" <<'REPLACE'
import os, re, sys
from pathlib import Path
src, dest, block = sys.argv[1:]
data = Path(src).read_bytes()
match = re.search(rb"(?ms)^## RESUME\n.*?(?=^## |\Z)", data)
if match is None:
    sys.exit("FAIL missing RESUME")
Path(dest).write_bytes(data[:match.start()] + os.fsencode(block) + b"\n" + data[match.end():])
REPLACE
  chmod --reference="$CP_SET/state.md" "$tmp"
  mv -- "$tmp" "$CP_SET/state.md"; tmp=''
  if [[ -d "$CP_SET/.owner" ]]; then printf '%s\n' "$hash" > "$CP_SET/.owner/resume.sha256"; fi
  if [[ -n $restore ]]; then cp_ledger "RESUME restored checkpoint$restore.md sha=${hash:0:12}" || cp_fail "$CP_WHY"; fi
  printf 'RESUME ok sha=%s lines=%s\n' "${hash:0:12}" "$(wc -l <<< "$body")"
}

cp_capture() {
  (( $# )) || cp_fail 'capture requires a label or option'
  local first=$1 label=$1 stage name='' rc=0 path target
  local -a args=() clean=(PATH=/usr/bin:/bin HOME="$HOME" LC_ALL=C)
  [[ ${CYCLE_REPO_MAP:-} == /* ]] || cp_fail 'capture needs absolute map'
  clean+=(CYCLE_REPO_MAP="$CYCLE_REPO_MAP")
  if [[ -v PROTECTED_ROOTS || $first == --protected ]]; then
    [[ ${PROTECTED_ROOTS:-} == /* ]] || cp_fail 'capture needs absolute protected roots'
    clean+=(PROTECTED_ROOTS="$PROTECTED_ROOTS")
  fi
  if [[ -n ${CAPTURE_DIFF_LINES:-} ]]; then clean+=(CAPTURE_DIFF_LINES="$CAPTURE_DIFF_LINES"); fi
  case $first in
    --protected) cp_option_value "$@"; label=protected; name=$2; shift 2 ;;
    --compare) label=compare; shift
      while [[ ${1:-} == --* ]]; do
        case $1 in
          --expect-head) cp_option_value "$@"; args+=("$1" "$2"); shift 2 ;;
          --diff-out) cp_option_value "$@"; name=$2; shift 2 ;;
          *) cp_fail 'unknown comparison option' ;;
        esac
      done
      (( $# >= 2 )) || cp_fail '--compare requires two captures' ;;
    *) shift ;;
  esac
  [[ $label =~ ^[A-Za-z0-9_-]+$ && ( -z $name || $name =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ) ]] || cp_fail 'invalid capture name'
  mkdir -p -- "$CP_SET/.stage"
  stage=$(mktemp -d "$CP_SET/.stage/$label.XXXXXX")
  trap 'rm -rf -- "$stage"' EXIT
  if [[ -n ${CP_LOCK:-} ]]; then flock -u "$CP_LOCK"; exec {CP_LOCK}>&-; fi
  case $first in
    --compare) [[ -z $name ]] || args+=(--diff-out "$stage/$name"); args=(--compare "${args[@]}") ;;
    --protected) args=(--protected "$stage/$name") ;;
    *) args=("$stage" "$label") ;;
  esac
  local out
  out=$(mktemp "$stage/.stdout.XXXXXX")
  env -i "${clean[@]}" "${BASH_SOURCE[0]%/*}/../../cycle-plan/reference/capture.sh" "${args[@]}" "$@" > "$out" || rc=$?
  if (( rc == 4 || rc == 5 )); then cp_fail "unexpected capture exit $rc"; fi
  if (( rc != 0 )) && [[ $first != --compare || $rc != 1 ]]; then cat -- "$out"; exit "$rc"; fi
  cp_guard capture || exit $?
  for path in "$stage"/*; do
    [[ -f $path ]] || continue
    target="$CP_SET/${path##*/}"
    if [[ -e $target || -L $target ]]; then cp_refuse "exists:${path##*/}" || exit $?; fi
  done
  for path in "$stage"/*; do
    [[ -f $path ]] || continue
    chmod 0444 "$path"; ln -- "$path" "$CP_SET/${path##*/}"
  done
  cp_beat
  if [[ $first == --compare && $rc == 1 && -n $name ]]; then
    "${CYCLE_PYTHON:-python3}" - "$out" "$stage/$name" "$CP_SET/$name" <<'PUBLISHED'
import os
import sys

output, staged, published = map(os.fsencode, sys.argv[1:])
with open(output, "rb") as stream:
    for line in stream:
        path = line.removesuffix(b"\n")
        sys.stdout.buffer.write(published + line[len(path):] if path == staged else line)
PUBLISHED
  else
    cat -- "$out"
  fi
  exit "$rc"
}

cp_main() {
  local op=${1:-}
  if [[ $op == release || $op == clear ]]; then
    (( $# == 2 )) || cp_fail "$op requires exactly one set"
  fi
  if [[ $op =~ ^(next|ledger|write|clear|claim|release|freeze|capture|resume-set|worktree)$ && ${2:-} != --close && $# -ge 2 ]]; then
    cp_resolve_set "$2" || cp_fail "$CP_WHY"
    if [[ $op == claim ]]; then shift 2; cp_claim "$@"; return; fi
    cp_guard "$op" || exit $?
    case $op in
      release) [[ -d "$CP_SET/.owner" ]] || cp_fail 'set has never been claimed'; cp_transition_line release stop; cp_transition release; printf 'RELEASED %s gen=%s\n' "${CLAUDE_CODE_SESSION_ID:0:12}" "$CP_GEN"; return ;;
      freeze) shift 2; cp_freeze "$@"; cp_beat; return ;;
      resume-set) shift 2; cp_replace_resume "$@"; cp_beat; return ;;
      capture) shift 2; cp_capture "$@"; return ;;
      worktree) shift 2; cp_worktree "$@"; cp_beat; return ;;
      write) if cp_moved; then cp_fail "RESUME changed outside resume-set"; fi ;;
    esac
  fi
  if [[ "${1:-}" == get || "${1:-}" == last ]]; then
    cp_query "$@" 2>/dev/null || { printf 'FAIL %.155s\n' "$1: ${CP_WHY:-read failed}" >&2; exit 1; }
    return
  fi
  if [[ "${1:-}" == next ]]; then
    [[ $# == 3 || ( $# == 4 && $2 == --close ) ]] || cp_fail 'usage: checkpoint.sh next <absolute set> <absolute hub file> | next --close <absolute hub file> [<absolute set>]'
    if [[ "$2" == --close ]]; then cp_next_close "$3" "${4:-}"; return; fi
    [[ "$2" == /* && -d "$2" ]] || cp_fail 'Set: absolute directory required'
    CP_SET=$(realpath -e -- "$2")
    [[ "$CP_SET" == "${2%/}" && ! "$CP_SET" =~ [[:space:]#] ]] || cp_fail 'Set: canonical path required'
    cp_next "$3"; cp_beat; return
  fi
  [[ $# -ge 2 && "$1" =~ ^(write|status|clear|ledger)$ ]] || cp_fail 'usage: checkpoint.sh write|status|clear|ledger|get|last|next|claim|release|freeze|capture|resume-set|worktree <set> [arguments]'
  local mode="$1" supplied="$2" n=1 result tmp='' pointer_tmp='' session pointer expected_set current_body status_rc
  local check=0 expect='' frozen='' stamp ledger_line rc=0
  shift 2
  if [[ "$mode" == ledger ]]; then
    [[ $# == 1 ]] || cp_fail 'usage: checkpoint.sh ledger <absolute set> "<line>"'
    ledger_line=$1; shift
  fi
  while (( $# )); do
    case "$mode:$1" in
      status:--check) (( check == 0 )) || cp_fail 'duplicate --check'; check=1; shift ;;
      write:--expect) [[ $# -ge 2 && "$2" == stage=?* && -z "$expect" ]] || cp_fail 'expected --expect stage=<stage>'; expect=${2#stage=}; shift 2 ;;
      write:--assert-frozen) [[ $# -ge 2 && -z "$frozen" ]] || cp_fail 'expected --assert-frozen <path>'; frozen=$2; shift 2 ;;
      *) cp_fail 'unexpected checkpoint argument' ;;
    esac
  done
  cp_resolve_set "$supplied" || cp_fail "$CP_WHY"
  if [[ "$mode" == ledger ]]; then cp_ledger "$ledger_line" || cp_fail "$CP_WHY"; cp_beat; return; fi
  if (( check )); then
    if cp_fields; then :; else cp_report; rc=1; fi
    if ! cp_has_ledger; then
      if (( rc )); then
        printf 'FAIL ledger: missing ## LEDGER after RESUME\n' >&2
      else
        printf 'FAIL ledger: missing ## LEDGER after RESUME\n'
      fi
      rc=1
    fi
    (( rc )) || printf 'VALID RESUME\n'
    cp_ledger_diagnostics
    exit "$rc"
  fi
  cp_registry || cp_fail 'registry must be absolute'
  session=${CLAUDE_CODE_SESSION_ID:-unregistered}
  cp_safe_id "$session" || cp_fail 'unsafe session id; use explicit set with session id unset'
  if [[ "$mode" == clear ]]; then
    for pointer in "$CP_REG/"*.path; do
      [[ -f "$pointer" && ! -L "$pointer" && -O "$pointer" ]] || continue
      (( $(stat -c %s -- "$pointer") <= 4097 )) || continue
      IFS= read -r result < "$pointer" || true
      [[ "${result%/*}" != "$CP_SET" ]] || rm -f -- "$pointer" "${pointer%.path}.budget"
    done
    if [[ -d "$CP_SET/.owner" ]]; then
      cp_ledger 'CLEARED set-registrations' || cp_fail "$CP_WHY"
      cp_transition_line release clear
      cp_transition release
    fi
    printf 'CLEARED set-registrations\n'; return
  fi
  if [[ "$mode" == status ]]; then
    expected_set=$CP_SET
    cp_resume "$CP_SET/state.md" || cp_fail 'current RESUME unreadable (15 lines / 160 bytes)'
    current_body=$CP_BODY; status_rc=1
    CP_SESSION=$session
    if ! cp_registered; then
      result='FAIL no active session pointer; resume with explicit set'
    elif [[ "$CP_SET" != "$expected_set" ]]; then
      result='FAIL pointer names another set'
    elif [[ "$(cp_text_hash "$current_body")" != "$CP_RESUME_HASH" ]]; then
      result='FAIL checkpoint stale'
    else
      result="CURRENT $(cp_hash "$CP_FILE") ${CP_FILE##*/}"; status_rc=0
    fi
    printf '%s\n%s\n' "$result" "$current_body"
    CP_SET=$expected_set
    if [[ -d "$CP_SET/.owner" ]]; then
      cp_owner_read
      local moved=''
      cp_moved && moved=' resume=moved'
      printf 'owner=%.12s beat=%s%s\n' "${CP_OWNER:--}" "$CP_AGE" "$moved"
      for pointer in "$CP_REG/"*.path; do
        [[ -f $pointer && $pointer != "$CP_REG/$session.path" ]] || continue
        IFS= read -r result < "$pointer" || continue
        [[ ${result%/*} != "$CP_SET" ]] || printf 'pointer=%s\n' "${pointer##*/}"
      done
    fi
    exit "$status_rc"
  fi
  cp_fields || { cp_report; exit 1; }
  if [[ -n "$expect" ]]; then
    local stage=${CP_FIELDS[Cursor]##* stage=}
    [[ "$stage" == "$expect" ]] || cp_fail "expected stage $expect, RESUME has $stage"
  fi
  # Optional frozen input check uses the same placeholder rejection as RESUME.
  if [[ -n "$frozen" ]]; then
    [[ "$frozen" == /* || "$frozen" == @S/* ]] && cp_path "$frozen" && [[ -f "$CP_PATH" && -r "$CP_PATH" ]] || cp_fail 'assert-frozen: readable absolute or @S/ file required'
    local placeholders
    placeholders=$(grep -c '{{' -- "$CP_PATH") || [[ $? == 1 ]] || cp_fail 'assert-frozen: read failed'
    (( placeholders == 0 )) || cp_fail "assert-frozen: $frozen has $placeholders placeholder lines"
  fi
  cp_write_snapshot "$session" "$expect"
}

# Caller holds the set guard and has validated CP_BODY.
cp_write_snapshot() {
  local session=$1 expect=${2:-} n=1 tmp='' pointer_tmp='' result stamp ledger_line pointer expected_set
  cp_has_ledger || cp_fail 'ledger: missing ## LEDGER after RESUME'
  CP_RESUME_HASH=$(cp_text_hash "$CP_BODY")
  while [[ -e "$CP_SET/checkpoint$n.md" || -L "$CP_SET/checkpoint$n.md" ]]; do n=$((n + 1)); done
  CP_FILE="$CP_SET/checkpoint$n.md"
  umask 077
  # Only checkpoint-prefixed temporaries; append state only after publication.
  tmp=$(mktemp "$CP_SET/checkpoint.tmp.XXXXXX")
  trap 'rm -f -- "${tmp:-}" "${pointer_tmp:-}"' EXIT
  stamp=$(date -u +%FT%TZ)
  {
    printf '# cycle-checkpoint v1\nNumber: %s\nUTC: %s\nResume-SHA256: %s\nSession: %s\n' \
      "$n" "$stamp" "$CP_RESUME_HASH" "$session"
    printf '%s\n' "$CP_BODY"
  } > "$tmp"
  result="CHECKPOINT $n $(cp_hash "$tmp") checkpoint$n.md"
  [[ -z "$expect" ]] || result+=" stage=$expect"
  ledger_line="$result $stamp"
  (( ${#ledger_line} <= 160 )) || cp_fail 'stamped ledger result exceeds cap'
  (( ${#result} <= 160 )) || cp_fail 'ledger result exceeds cap'
  # Fail a concurrent state change before publication. One supervisor owns S.
  cp_resume "$CP_SET/state.md" || cp_fail 'RESUME changed during checkpoint'
  [[ "$(cp_text_hash "$CP_BODY")" == "$CP_RESUME_HASH" ]] || cp_fail 'RESUME changed during checkpoint'
  chmod 400 "$tmp"
  ln -- "$tmp" "$CP_FILE" || cp_fail 'checkpoint number collision'
  rm -f -- "$tmp"; tmp=''
  if [[ "$session" != unregistered ]]; then
    mkdir -p -- "$CP_REG"; chmod 700 "$CP_REG"
    pointer_tmp=$(mktemp "$CP_REG/$session.path.XXXXXX")
    printf '%s\n' "$CP_FILE" > "$pointer_tmp"
    mv -f -- "$pointer_tmp" "$CP_REG/$session.path"; pointer_tmp=''
  fi
  # Every existing alias for this set follows the newest snapshot, even when
  # hook JSON and the writer's environment session ID differ after resume.
  for pointer in "$CP_REG/"*.path; do
    [[ -f "$pointer" && ! -L "$pointer" && -O "$pointer" ]] || continue
    (( $(stat -c %s -- "$pointer") <= 4097 )) || continue
    IFS= read -r expected_set < "$pointer" || true
    [[ "${expected_set%/*}" == "$CP_SET" ]] || continue
    pointer_tmp=$(mktemp "$CP_REG/alias.path.XXXXXX")
    printf '%s\n' "$CP_FILE" > "$pointer_tmp"
    mv -f -- "$pointer_tmp" "$pointer"; pointer_tmp=''
  done
  cp_ledger "$ledger_line" || cp_fail "ledger append: checkpoint$n.md kept, append it via ledger"
  cp_beat
  printf '%s\n' "$result"
}

declare -a CP_ERRORS=()
declare -A CP_FIELDS=() CP_INPUT=()
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  # Unexpected I/O failures still have the sibling one-line result contract.
  set -E
  trap 'printf "FAIL checkpoint: I/O error\n"; exit 1' ERR
  cp_main "$@"
fi
