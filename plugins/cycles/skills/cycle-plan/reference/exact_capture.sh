#!/usr/bin/env bash
# exact_capture.sh — literal-command evidence bound to a clean repository head.
#
#   exact_capture.sh <workdir> <expected-head> <commands-file> <out-file>
# Command failures are evidence; repository identity and cleanliness decide success.
# Captured lines must not leave background jobs running: each line runs in its own process group, which
# is signalled once the line's subshell exits; a surviving job fails the capture. A line that starts its own
# process group or session (set -m, setsid) escapes the group and is not contained.
# Residuals (documented, not contained): the screen reads each line's text once, so a line that re-parses
# its text (eval, set -B, set +f, shopt) or names variables in arithmetic can still expand; command files
# must be literal. A line's group is not the terminal's foreground job, so under a controlling terminal a
# line that reads /dev/tty stops and the capture waits indefinitely. A SIGKILL to the caller's process group
# does not reach the line. A signal arriving between a line's fork and the recording of its pid is not
# contained; the group is signalled after its leader is reaped, with no guard against pid reuse; and orphaned
# group members are assumed to be reaped (an unreaped zombie still counts as a member).
# If a group member cannot be signalled because permission is denied (EPERM), the group check
# can count it as gone.
set -o pipefail
export LC_ALL=C
# A caller's exported pid must never reach fail() or the signal trap.
unset pid

fail() { printf 'ERROR %s\n' "$*" >&2; [ -z "${pid:-}" ] || stop_group || :; exit 2; }
[ "$#" -eq 4 ] || fail 'usage: exact_capture.sh <workdir> <expected-head> <commands-file> <out-file>'
workdir=$1 expected=$2 commands_file=$3 out=$4
[ ! -e "$out" ] && [ ! -L "$out" ] || fail "out-file already exists: $out"
parent=.
[[ "$out" != */* ]] || parent=${out%/*}
[ -n "$parent" ] || parent=/
[ -d "$parent" ] || fail "out-file parent missing: $parent"
[ -f "$commands_file" ] || fail "commands-file is not a regular file: $commands_file"
workdir=$(realpath -e -- "$workdir" 2>/dev/null) || fail 'workdir is not a git work tree top'
top=$(git -C "$workdir" rev-parse --show-toplevel 2>/dev/null) || fail 'workdir is not a git work tree top'
[ "$top" = "$workdir" ] || fail 'workdir is not a git work tree top'
[[ "$expected" =~ ^[0-9a-f]{40}$ ]] || fail 'expected head must be 40 lower-case hex characters'

commands=()
prohibited='[$][{(a-zA-Z_]'
special='[$][0-9?$!#@*-]'
tilde='(^|[[:space:]|&;()<>=:])~'
while IFS= read -r line || [ -n "$line" ]; do
  [[ "$line" =~ ^[[:space:]]*$ || "$line" = \#* ]] && continue
  [[ ! "$line" =~ $prohibited ]] || fail 'command contains parameter expansion or command substitution'
  [[ "$line" != *'`'* ]] || fail 'command contains command substitution'
  [[ ! "$line" =~ $special && "$line" != *'$['* ]] || fail 'command contains a special parameter or arithmetic expansion'
  [[ ! "$line" =~ $tilde ]] || fail 'command contains tilde expansion'
  commands+=("$line")
done < "$commands_file" || fail "cannot read commands-file: $commands_file"
commands_sha=$(sha256sum < "$commands_file") || fail 'cannot hash commands-file'
commands_sha=${commands_sha%% *}

tmp=$(mktemp -- "$out.tmp.XXXXXX") || fail 'cannot create output temporary'
trap 'rm -f -- "$tmp"' EXIT
trap '[ -z "${pid:-}" ] || stop_group || :; exit 2' HUP INT TERM

# Capture git status separately from counting, preserving its own exit status.
state() {
  head=$(git -C "$workdir" rev-parse HEAD 2>/dev/null) || head=
  status=$(git -C "$workdir" status --porcelain --untracked-files=all --ignored 2>/dev/null)
  status_exit=$?
  ignored_clean=0
  while IFS= read -r entry; do
    [ -z "$entry" ] || ignored_clean=$((ignored_clean + 1))
  done <<< "$status"
}
# Wait up to two seconds for the current line's process group to empty.
group_empty() {
  local n
  for ((n=0; n<20; n++)); do kill -0 -- "-$pid" 2>/dev/null || return 0; sleep 0.1; done
  return 1
}
# Terminate the current line's process group, TERM then KILL; status 1 if it was already empty.
stop_group() {
  kill -TERM -- "-$pid" 2>/dev/null || return 1
  group_empty && return 0
  kill -KILL -- "-$pid" 2>/dev/null
  group_empty && return 0
  pid=
  fail 'background job survived SIGKILL'
}
state
before_head=$head before_clean=$ignored_clean before_status=$status_exit
{
  printf '# exact_capture.sh v1\nworkdir=%s\nexpected_head=%s\ncommands_file=%s\ncommands_sha256=%s\nstart_utc=%s\n' \
    "$workdir" "$expected" "$commands_file" "$commands_sha" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf 'before head=%s ignored_clean=%s status_exit=%s\n' "$head" "$ignored_clean" "$status_exit"
} > "$tmp" || fail 'cannot write capture header'
nonzero=0 stray_lines=0 pid=
for line in "${commands[@]}"; do
  printf '$ %s\n' "$line" >> "$tmp" || fail 'cannot write command'
  # Job control puts the subshell in its own process group; bash disables it inside the subshell,
  # so the line's jobs share that group.
  set -m
  (
    unset -f fail state group_empty stop_group
    set --
    set -f +B
    cd -- "$workdir" && eval "$line"
    command_rc=$?
    wait
    exit "$command_rc"
  ) </dev/null >> "$tmp" 2>&1 &
  pid=$!
  set +m
  wait "$pid"
  rc=$?
  # Anything still in the line's process group outlived its subshell; stop it before writing the record.
  stray=0
  stop_group && stray=1
  pid=
  [ "$rc" -eq 0 ] || nonzero=$((nonzero + 1))
  # The preceding echo guarantees a nonempty file, even for silent commands.
  [ "$(tail -c 1 -- "$tmp" | wc -l)" -ne 0 ] || printf '\n' >> "$tmp" || fail 'cannot write separator'
  printf 'exit=%s\n' "$rc" >> "$tmp" || fail 'cannot write command exit'
  if [ "$stray" -eq 1 ]; then
    stray_lines=$((stray_lines + 1))
    printf 'background_job=terminated\n' >> "$tmp" || fail 'cannot write background-job note'
  fi
done
state
reasons=()
[ "$before_head" = "$expected" ] || reasons+=("head_before=${before_head:0:12} expected=${expected:0:12}")
[ -n "$before_head" ] || reasons[0]="head_before=none expected=${expected:0:12}"
if [ "$head" != "$expected" ]; then
  short=${head:0:12}
  reasons+=("head_after=${short:-none} expected=${expected:0:12}")
fi
[ "$before_clean" -eq 0 ] || reasons+=("ignored_clean_before=$before_clean")
[ "$ignored_clean" -eq 0 ] || reasons+=("ignored_clean_after=$ignored_clean")
[ "$before_status" -eq 0 ] || reasons+=("status_exit_before=$before_status")
[ "$status_exit" -eq 0 ] || reasons+=("status_exit_after=$status_exit")
[ "$stray_lines" -eq 0 ] || reasons+=("background_jobs=$stray_lines")
result=0
if [ "${#reasons[@]}" -eq 0 ]; then
  final="CAPTURE OK head=${head:0:12} commands=${#commands[@]} nonzero=$nonzero"
else
  result=1
  final="CAPTURE FAIL ${reasons[0]}"
  for ((i=1; i<${#reasons[@]}; i++)); do final+="; ${reasons[i]}"; done
fi
{
  printf 'after head=%s ignored_clean=%s status_exit=%s\n' "$head" "$ignored_clean" "$status_exit"
  printf 'end_utc=%s\n%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$final"
} >> "$tmp" || fail 'cannot write capture result'
# -T refuses directory destinations; -n never replaces a racing output creator.
# mv -n may return success without moving, so also check the temporary is gone.
mv -nT -- "$tmp" "$out" && [ ! -e "$tmp" ] || fail 'out-file appeared or publication failed'
printf '%s\n' "$final"
exit "$result"
