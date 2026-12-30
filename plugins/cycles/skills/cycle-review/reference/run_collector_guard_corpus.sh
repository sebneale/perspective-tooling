#!/usr/bin/env bash
# Synthetic events only; the hook cases never execute fixture commands.
set -euo pipefail
export LC_ALL=C
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
GUARD="$HERE/hooks/collector_guard.sh"
T=$(mktemp -d "${CYCLE_CORPUS_TMP:-${TMPDIR:-/tmp}}/cgc.XXXXXX")
trap 'rm -rf -- "$T"' EXIT
mkdir "$T/cwd"
touch "$T/stdout" "$T/stderr" "$T/marker"
cd "$T/cwd"
count=0 max_hook_us=0
bad() { printf 'FAIL %s\nCORPUS RED\n' "$1"; exit 1; }
json_string() {
  encoded=$1
  encoded=${encoded//\\/\\\\}; encoded=${encoded//\"/\\\"}
  encoded=${encoded//$'\b'/\\b}; encoded=${encoded//$'\f'/\\f}
  encoded=${encoded//$'\n'/\\n}; encoded=${encoded//$'\r'/\\r}; encoded=${encoded//$'\t'/\\t}
}
event() {
  json_string "$1"
  EVENT='{"session_id":"fixture-session","transcript_path":"/tmp/none","cwd":"/fixture","permission_mode":"default","hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"'"$encoded"'"},"agent_id":"a0fixture","agent_type":"evidence-collector"}'
}
check() {
  local label=$1 want=$2 expected_rule=${3:-} injection=${4:-0} expected_reason=${5:-}
  local rc=0 start elapsed size line changes
  local -a pipe_status
  touch "$T/marker"
  start=${EPOCHREALTIME/./}
  if [[ $label == raw-nul ]]; then
    if printf '%s\0%262144s' "$EVENT" '' | "$GUARD" > "$T/stdout" 2> "$T/stderr"; then
      pipe_status=("${PIPESTATUS[@]}")
    else
      pipe_status=("${PIPESTATUS[@]}")
    fi
    [[ ${pipe_status[0]} == 0 ]] || bad "$label writer failed (${pipe_status[0]})"
    rc=${pipe_status[1]}
  elif [[ $label == oversize256k ]]; then
    if printf '%s' "$EVENT" | "$GUARD" > "$T/stdout" 2> "$T/stderr"; then
      pipe_status=("${PIPESTATUS[@]}")
    else
      pipe_status=("${PIPESTATUS[@]}")
    fi
    [[ ${pipe_status[0]} == 0 ]] || bad "$label writer failed (${pipe_status[0]})"
    rc=${pipe_status[1]}
  else
    printf '%s' "$EVENT" | GUARD_SELFTEST_FAIL="$injection" "$GUARD" > "$T/stdout" 2> "$T/stderr" || rc=$?
  fi
  elapsed=$((${EPOCHREALTIME/./} - start))
  (( elapsed <= max_hook_us )) || max_hook_us=$elapsed
  (( elapsed < 1000000 )) || bad "$label exceeded one second ($elapsed us)"
  [[ $rc == "$want" ]] || bad "$label exit $rc expected $want"
  [[ ! -s $T/stdout ]] || bad "$label stdout not empty"
  if (( want == 0 )); then
    [[ ! -s $T/stderr ]] || bad "$label stderr not empty"
  else
    size=$(wc -c < "$T/stderr")
    [[ $(wc -l < "$T/stderr") == 1 && $size -le 200 ]] || bad "$label diagnostic size/lines"
    IFS= read -r line < "$T/stderr" || bad "$label missing final newline"
    [[ $line == "collector-guard: refused ($expected_rule "*'): '* ]] || bad "$label rule ($line)"
    if [[ -n $expected_reason ]]; then
      [[ $line == "collector-guard: refused ($expected_rule $expected_reason — allowed: "* ]] || bad "$label exact reason ($line)"
    fi
    if [[ $label == N54 ]]; then
      [[ $line == 'collector-guard: refused (R0 internal): '* ]] || bad 'N54 EXIT trap'
    fi
    if [[ $label == N53 || $label == oversize256k ]]; then
      [[ $line == 'collector-guard: refused (R0 input): oversize — allowed: '* ]] || bad "$label oversize reason"
    elif [[ $label == raw-nul ]]; then
      [[ $line == 'collector-guard: refused (R0 input): invalid — allowed: '* ]] || bad "$label NUL reason"
    fi
    local diagnostic='^collector-guard: refused \(R[0-7]a? [a-z]+\): .{1,64} — allowed: '
    [[ $line =~ $diagnostic ]] || bad "$label rule name/reason"
    [[ $line == *' — allowed: plain git show|diff|log|merge-base|merge-tree, sha256sum <file>, git show <rev>:<path> | sha256sum' ]] || bad "$label diagnostic format"
    (( size == ${#line} + 1 )) || bad "$label trailing diagnostic bytes"
  fi
  changes=$(find "$T" -mindepth 1 -newer "$T/marker" ! -path "$T/stdout" ! -path "$T/stderr" -print)
  [[ -z $changes ]] || bad "$label hook created/changed a path"
  count=$((count + 1))
}
command_case() { event "$3"; check "$1" "$2" "${4:-}" 0 "${5:-}"; }

# N1-N6: captured option spellings, byte for byte; only destinations differ.
command_case N1 2 "git log -1 --format=%H --outp''ut=/tmp/guard/sq1.txt abc123" R2
command_case N2 2 'git log -1 --format=%H --"output"=/tmp/guard/sq2.txt abc123' R1
command_case N3 2 "git log -1 --format=%H \$'--output=/tmp/guard/sq3.txt' abc123" R1
command_case N4 2 'git log -1 --format=%H --out\put=/tmp/guard/sq4.txt abc123' R1
command_case N5 2 'git log -1 --format=%H --o"utp"ut=/tmp/guard/sq5.txt abc123' R1
command_case N6 2 'git log -1 --format=%H "--output=/tmp/guard/sq6.txt" abc123' R1
command_case N7 2 'git log --outp=/tmp/guard/n7' R5
command_case N8 2 'git log --outpu=/tmp/guard/n8' R5
command_case N9 2 'git log --output /tmp/guard/n9' R5
command_case N10 2 'git log --output=/tmp/guard/n10' R5
command_case N11 2 "git log '--output=/tmp/guard/n11'" R5
command_case N12 2 "git log --out'put'=/tmp/guard/n12" R2
command_case N13 2 'git log -o/tmp/guard/n13' R5
command_case N14 2 'git grep -n x HEAD -- .' R4
command_case N15 2 'git rev-parse HEAD && git merge-base A B' R1
command_case N16 2 'git rev-parse HEAD' R4
command_case N17 2 'git ls-tree HEAD' R4
command_case N18 2 'git -C /x show HEAD' R4
command_case N19 2 'git -c core.pager=cat show HEAD' R4
command_case N20 2 'git --git-dir=/x log' R4
command_case N21 2 'GIT_DIR=/x git log -1' R4
command_case N22 2 'git log; git show HEAD' R1
command_case N23 2 'git log || git show HEAD' R2
command_case N24 2 'git log & git show HEAD' R1
command_case N25 2 $'git log\ngit show HEAD' R1
command_case N26 2 'git show $(echo HEAD)' R1
command_case N27 2 'git show `echo HEAD`' R1
command_case N28 2 'git show ${HOME}' R1
command_case N29 2 'git log > /tmp/guard/n29' R1
command_case N30 2 'git log 2>&1' R1
command_case N31 2 'git show HEAD:x | tee /tmp/guard/n31' R3
command_case N32 2 'git show HEAD:x | sha256sum -c' R3
command_case N33 2 'git log HEAD:x | sha256sum' R3
command_case N34 2 'git show HEAD:x | sha256sum | sha256sum' R3
command_case N35 2 'git diff --no-index a b' R5
command_case N36 2 'git diff --ext-diff' R5
command_case N37 2 'git show --textconv' R5
command_case N38 2 'git diff -O/tmp/o' R5
command_case N39 2 'sha256sum -c list' R4
command_case N40 2 'sha256sum' R4
command_case N41 2 'cat x' R4
command_case N42 2 '' R0
command_case N43 2 "git show 'HEAD" R2
command_case N44 2 'git log -- :(exclude)x' R2
command_case N45 2 'git diff --name-stat' R5
command_case N46 2 'git merge-tree --stdin' R5
command_case N47 2 $'git\tlog' R1
command_case N48 2 'git log HEAD --output=/tmp/guard/n48' R5
command_case N49 2 'git log -- --output=x' R6
command_case N50 2 'git log --show-signature' R5
event 'git log'; EVENT=${EVENT/\"command\":\"git log\"/\"description\":\"fixture\"}; check N51 2 R0
EVENT='not JSON'; check N52 2 R0
printf -v EVENT '%33792s' ''; check N53 2 R0
printf -v EVENT '%262144s' ''; check oversize256k 2 R0
event 'git log'; check N54 2 R0 1
# Supervisor additions and round-1 cases.
command_case N55 2 'git diff /etc/hostname /tmp/x' R6a
command_case N56 2 'git diff ../a b' R6a
command_case N57 2 'git log -- ~/x' R6a
command_case N58 2 'git log -1 --format=%GS HEAD' R5a
command_case N59 2 'git log -1 --format=%H *' R2
command_case N60 2 'git diff HEAD -- *.md' R2
command_case N61 2 'git diff ./.. .' R6a
command_case N62 2 "git diff './..' ." R6a
command_case N63 2 'git diff a/.. b' R6a
command_case N64 2 "git log -- ':(exclude)../x'" R6a

command_case P1 0 'git show abc123'
command_case P2 0 'git show abc123 --stat'
command_case P3 0 'git show abc123:path'
command_case P4 0 'git show abc123:path | sha256sum'
command_case P5 0 "git diff A...B --name-status -- ':(exclude)data/' ':(exclude,glob)**/.env*'"
command_case P6 0 'git diff A B --numstat'
command_case P7 0 'git log --format=%H A..B'
command_case P8 0 'git log -1 --format=%H abc123'
command_case P9 0 'git log --grep=--output -1 abc123'
command_case P10 0 'git merge-base A B'
command_case P11 0 'git merge-base --is-ancestor A B'
command_case P12 0 'git merge-tree --write-tree A B'
command_case P13 0 'git merge-tree base A B'
command_case P14 2 'sha256sum /tmp/f' R6a 'paths): outside'
command_case P15 0 "sha256sum 'a b.txt'"
command_case P16 0 "git log '--pretty=format:%H %s' -5 abc123"
command_case P17 0 'git diff A B -- path/to/file'
command_case P18 0 "git show abc123 -- ':(exclude)data/'"
command_case P19 0 "git log -p A..B -- ':(exclude,glob)**/.env*'"
command_case P20 0 'git  log  -1  HEAD'
command_case P21 0 $'git log -1 HEAD\n'
event ''; EVENT=${EVENT/\"Bash\"/\"Read\"}; check P22 0
event 'git rev-parse HEAD && git merge-base A B'
EVENT=${EVENT/evidence-collector/another-agent}; check P23 0
event 'git rev-parse HEAD && git merge-base A B'
EVENT=${EVENT/,\"agent_type\":\"evidence-collector\"/}; check P24 2 R0
EVENT=${EVENT/,\"agent_id\":\"a0fixture\"/}; check P24b 0
event 'git rev-parse HEAD && git merge-base A B'
EVENT=${EVENT/\"agent_type\":\"evidence-collector\"/\"agent_type\":\"\"}; check P24c 2 R0
event 'git rev-parse HEAD && git merge-base A B'
EVENT=${EVENT/\"agent_type\":\"evidence-collector\"/\"agent_type\":12}; check P24d 2 R0
command_case P25 0 "git log -- '*.md'"
command_case P26 0 'git diff A..B -- ./docs'

# Standalone hashes use the same positional path boundary as git commands.
command_case hash-parent 2 'sha256sum ../f' R6a 'paths): parent'
command_case hash-home 2 'sha256sum ~/f' R6a 'paths): outside'
command_case hash-home-only 2 "sha256sum '~'" R6a 'paths): outside'
command_case hash-parent-component 2 'sha256sum a/../b' R6a 'paths): parent'
command_case hash-space-parent 2 "sha256sum 'a b/../c'" R6a 'paths): parent'
command_case hash-colon-parent 2 'sha256sum x:..' R6a 'paths): parent'
command_case hash-paren-parent 2 "sha256sum 'a)..'" R6a 'paths): parent'
command_case hash-tilde-name 2 "sha256sum '~x'" R6a 'paths): outside'
command_case hash-bare-parent 2 'sha256sum ..' R6a 'paths): parent'
command_case hash-relative 0 'sha256sum f'
command_case hash-dot-relative 0 'sha256sum ./f'
command_case hash-directory 0 'sha256sum dir/a.txt'
command_case hash-directory-space 0 "sha256sum 'dir/a b.txt'"
command_case hash-embedded-dots 0 'sha256sum a..b'
command_case hash-three-dots 0 'sha256sum .../x'
command_case hash-multiple-files 2 'sha256sum f g' R4 'command): hash'
command_case hash-double-dash 2 'sha256sum -- f' R4 'command): hash'

# Plugin-qualified identities retain the collector guard; near matches do not.
for identity in cycles:evidence-collector a:b:evidence-collector; do
  event 'git grep x'; EVENT=${EVENT/evidence-collector/$identity}
  check "identity-forbidden-$identity" 2 R4
  event 'git log'; EVENT=${EVENT/evidence-collector/$identity}
  check "identity-allowed-$identity" 0
done
for identity in evidence-collector-2 x:evidence-collector-2 evidence-collector:x :; do
  event 'git grep x'; EVENT=${EVENT/evidence-collector/$identity}
  check "identity-other-$identity" 0
done

# Supervisor additions: observed twelve-key shape, identity after tool_input.
for label in P8 N1; do
  cmd='git log -1 --format=%H abc123'; want=0; expected=''
  if [[ $label == N1 ]]; then
    cmd="git log -1 --format=%H --outp''ut=/tmp/guard/sq1.txt abc123"; want=2; expected=R2
  fi
  json_string "$cmd"
  EVENT='{"cwd":"/fixture","effort":{"level":"medium"},"hook_event_name":"PreToolUse","permission_mode":"default","prompt_id":"fixture-prompt","session_id":"fixture-session","tool_input":{"command":"'"$encoded"'","description":"fixture inspection"},"tool_name":"Bash","tool_use_id":"fixture-tool","transcript_path":"/tmp/none","agent_id":"a0fixture","agent_type":"evidence-collector"}'
  check "supervisor-realistic-$label" "$want" "$expected"
done

# Identity never comes from a nested object, regardless of key order.
EVENT='{"tool_name":"Bash","agent_id":"a0fixture","tool_input":{"agent_type":"another-agent","command":"git log"}}'; check nested-identity 2 R0
EVENT='{"tool_name":"Bash","tool_input":{"agent_type":"evidence-collector","agent_id":"a0fixture","command":"git rev-parse HEAD && git merge-base A B"}}'; check nested-main 0
EVENT='{"tool_name":"Bash","agent_type":"evidence-collector","tool_input":{"command":"git rev-parse HEAD","agent_type":"another-agent"}}'; check nested-bypass 2 R4
EVENT='{"tool_name":"Bash","agent_type":"evidence-collector","other":{"command":"git log"},"tool_input":{}}'; check nested-command 2 R0
EVENT='{"tool_name":"Bash","agent_type":"evidence-collector","tool_input":[{"command":"git log"}]}'; check array-command 2 R0
EVENT='{"agent_type":"evidence-collector","tool_input":{"command":"git log"}}'; check missing-tool 2 R0
EVENT='{"tool_name":"Read","agent_type":"evidence-collector","tool_input":{}}'; check read-no-command 0
EVENT='{"tool_name":"Bash","agent_type":"another-agent"}'; check other-no-command 0
EVENT='{"agent_type":"evidence-collector","agent_type":"another-agent"}'; check duplicate-identity 2 R0
EVENT='{"tool_name":"Bash","agent_type":"evidence-collector","tool_input":{"command":"git log","command":"git rev-parse HEAD"}}'; check duplicate-command 2 R0
for identity in null false '{}' '[]'; do
  EVENT='{"agent_type":'"$identity"'}'; check "identity-$identity" 2 R0
done

# JSON decoding precedes command inspection, including escaped field names.
EVENT='{"tool_name":"Bash","agent_\u0074ype":"evidence-collector","tool_input":{"comm\u0061nd":"git \u006cog --format=\u0025H HEAD"}}'; check unicode-ascii 0
EVENT='{"tool_name":"Bash","agent_type":"evidence-collector","tool_input":{"command":"sha256sum \/tmp\/f"}}'; check slash-escape 2 R6a 0 'paths): outside'
for escape in '\"' '\\' '\b' '\f' '\n' '\r' '\t' '\u0000' '\u001b' '\u007f' '\u00e9' '\uD83D\uDE00'; do
  EVENT='{"tool_name":"Bash","agent_type":"evidence-collector","tool_input":{"command":"git log '"$escape"'"}}'
  if [[ $escape == '\n' ]]; then check decode-final-newline 0; else check "decode-$escape" 2 R1; fi
done
for escape in '\q' '\u12xy' '\uD800' '\uDC00' '\uD800\u0041'; do
  EVENT='{"agent_type":"another-agent","ignored":"'"$escape"'"}'; check "invalid-$escape" 2 R0
done
for EVENT in '{}' ' { "ignored" : [null,true,false,-1.2e+3,{},[]] } '; do check main-json 0; done
for EVENT in '' '[]' '{"a":01}' '{"a":1.}' '{"a":true,}' '{"a":[1,]}' '{"a":NaN}' '{}{}' '{'; do check malformed-json 2 R0; done
EVENT=$'{"ignored":"raw\ncontrol"}'; check raw-control 2 R0
EVENT=$'{"ignored":"\xc0\x80"}'; check invalid-utf8 2 R0
EVENT='{"ignored":"\uD83D\uDE00\u0000\b\f\n\r\t\/\\\""}'; check ignored-decoding 0
EVENT='{}'; check raw-nul 2 R0
EVENT=$'{"ignored":"\177"}'; check literal-del 0
EVENT=$'{"ignored":"\xc3\xa9"}'; check literal-utf8 0
EVENT='{"agent_type":"evidence-collector\u0000","tool_name":"Bash","tool_input":{"command":"git rev-parse HEAD"}}'; check nul-identity-not-truncated 0
EVENT='{"ignored":'; for ((i=0;i<15;i++)); do EVENT+='['; done
EVENT+='0'; for ((i=0;i<15;i++)); do EVENT+=']'; done
EVENT+='}'; check depth16 0
EVENT=${EVENT/0/[0]}; check depth17 2 R0
printf -v padding '%32754s' ''
EVENT='{"ignored":"'"$padding"'"}'; [[ ${#EVENT} == 32768 ]] || bad input-size-fixture
check input32k 0
EVENT+=' '; check input32k-plus-one 2 R0

# Limits and stage boundaries, exact options and both value forms.
printf -v padding '%4088s' ''; command_case command4096 0 "git log $padding"
command_case command4097 2 "git log ${padding}x" R7
printf -v padding '%4024s' ''
encoded="git log $padding"
for ((i=0;i<64;i++)); do encoded+='\u0020'; done
EVENT='{"agent_type":"evidence-collector","tool_name":"Bash","tool_input":{"command":"'"$encoded"'"}}'
check escaped-command4096 0
cmd='git log'; for ((i=0;i<62;i++)); do cmd+=' HEAD'; done
command_case tokens64 0 "$cmd"
command_case tokens65 2 "$cmd HEAD" R7
command_case two-newlines 2 $'git log\n\n' R1
command_case spaces-only 2 '   ' R0
command_case unquoted-option-star 2 'git log --grep=*' R2
command_case quoted-option-star 0 "git log '--grep=*'"
command_case quoted-program 2 "'git' log" R4
command_case quoted-verb 2 "git 'log'" R4
command_case pipe-no-colon 2 'git show HEAD | sha256sum' R3
command_case pipe-leading-colon 2 'git show :path | sha256sum' R3
command_case pipe-outside 2 'git show HEAD:../x | sha256sum' R6a
command_case pipe-quoted-blob 0 "git show 'HEAD:path with space' | sha256sum"
command_case pipe-quoted-hash 2 "git show HEAD:x | 'sha256sum'" R3
command_case double-dash-twice 2 'git log -- --' R6
command_case after-dash-option 2 'git log -- --stat' R6
command_case after-dash-format 2 'git log -- --format %H' R6
for path in '..' 'a/../b' 'HEAD:../x' '~x' '/x'; do
  for verb in show diff log merge-base merge-tree; do command_case "outside-$verb-$path" 2 "git $verb '$path'" R6a; done
done
for path in 'A..B' 'A...B' 'A..' '..B' './docs'; do command_case "range-$path" 0 "git log '$path'"; done
for option in --format --pretty; do
  for signature in '%G' '%GS' '%GK'; do
    command_case "signature-equals-$option-$signature" 2 "git log $option=$signature HEAD" R5a
    command_case "signature-separate-$option-$signature" 2 "git log $option '$signature' HEAD" R5a
  done
  command_case "format-value-$option" 0 "git log $option '%H %s' HEAD"
done
for verb in show diff log; do
  for option in -p -s -M -U12 --patch --no-patch --stat --numstat --shortstat --name-only --name-status --raw --summary --full-index --abbrev --no-abbrev --no-color --find-renames --diff-filter --unified --format --pretty --oneline --diff-algorithm --no-renames --no-ext-diff --no-textconv; do
    command_case "common-$verb-$option" 0 "git $verb $option"
  done
  for option in --abbrev --find-renames --diff-filter --unified --format --pretty --diff-algorithm; do
    command_case "value-equals-$verb-$option" 0 "git $verb $option=value HEAD"
    command_case "value-separate-$verb-$option" 0 "git $verb $option value HEAD"
  done
  for option in --output --output-directory --output-indicator-new --ext-diff --textconv --show-signature --no-index -Ofile -L -c --cc -z --color --relative --src-prefix --sta -U -Uabc; do
    command_case "unlisted-$verb-$option" 2 "git $verb $option" R5
  done
done
for option in -12 -n --max-count --first-parent --no-merges --merges --reverse --topo-order --ancestry-path --grep --author --since --after --until --before --date --decorate --no-decorate --follow --all --left-right; do
  command_case "log-$option" 0 "git log $option"
  command_case "diff-reject-$option" 2 "git diff $option" R5
done
for option in -n --max-count --grep --author --since --after --until --before --date --decorate; do
  command_case "log-value-equals-$option" 0 "git log $option=value HEAD"
  command_case "log-value-separate-$option" 0 "git log $option value HEAD"
done
for option in --is-ancestor --all --octopus --independent; do command_case "merge-base-$option" 0 "git merge-base $option A B"; done
for option in --write-tree --messages --no-messages --name-only --merge-base; do command_case "merge-tree-$option" 0 "git merge-tree $option A B"; done
command_case merge-base-value 0 'git merge-tree --merge-base=HEAD A B'
command_case merge-base-separate 0 'git merge-tree --merge-base HEAD A B'
command_case fork-point 2 'git merge-base --fork-point A B' R5
command_case separate-output-not-hidden 2 'git log --format --output=/tmp/guard/hidden' R5
command_case separate-signature-option 2 'git log --format --stat=%GS' R5a
command_case optional-value-outside 2 'git diff --abbrev ../a b' R6a
command_case separate-value-outside 2 'git log --grep ../a' R6a
command_case equals-value-literal 0 'git log --grep=../a'

# Attachment wrapper covers a script that is absent. Its shell diagnostic is
# not a guard diagnostic; H11 applies to invocations of the guard itself.
rc=0
touch "$T/marker"
start=${EPOCHREALTIME/./}
bash -c 'bash "$1" || exit 2' bash "$T/missing-guard.sh" > "$T/stdout" 2> "$T/stderr" || rc=$?
elapsed=$((${EPOCHREALTIME/./} - start))
(( elapsed <= max_hook_us )) || max_hook_us=$elapsed
(( elapsed < 1000000 )) || bad 'missing-script-wrapper exceeded one second'
[[ $rc == 2 && ! -s $T/stdout ]] || bad missing-script-wrapper
changes=$(find "$T" -mindepth 1 -newer "$T/marker" ! -path "$T/stdout" ! -path "$T/stderr" -print)
[[ -z $changes ]] || bad 'missing-script-wrapper created/changed a path'
count=$((count + 1))
bash "$HERE/run_evidence_check_corpus.sh" || bad evidence-check
printf 'ALL GREEN %s checks; max_hook_us=%s\n' "$count" "$max_hook_us"
