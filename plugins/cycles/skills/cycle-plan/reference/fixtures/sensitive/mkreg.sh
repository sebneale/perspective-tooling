#!/usr/bin/env bash
# Register caller-built synthetic fixtures; never build or alter their contents.
set -euo pipefail
export LC_ALL=C
HERE=$(cd -- "${BASH_SOURCE[0]%/*}" && pwd -P)
source "$HERE/../../../../cycle-checkpoint/reference/checkpoint.sh"
refuse() { printf 'mkreg: invalid registration arguments\n' >&2; exit 2; }
[[ $# == 3 ]] || refuse
registry=$1 session=$2 set=$3
[[ $registry == /* && $set == /* ]] || refuse
cp_safe_id "$session" || refuse
# Compare both forms, including descendants and symlinked default parents.
default=${HOME:-}/.claude/cycle-checkpoints
reg_lex=$(realpath -ms -- "$registry") || refuse
reg_phys=$(realpath -m -- "$registry") || refuse
def_lex=$(realpath -ms -- "$default") || refuse
def_phys=$(realpath -m -- "$default") || refuse
for reg in "$reg_lex" "$reg_phys"; do
  for def in "$def_lex" "$def_phys"; do
    [[ $reg != "$def" && $reg != "$def"/* ]] || refuse
  done
done
registry=$reg_phys
[[ -d $set ]] || refuse
set=$(cd -- "$set" && pwd -P) || refuse
[[ ! -e $set/state.md && ! -L $set/state.md ]] || refuse
shopt -s nullglob
existing=("$set"/checkpoint*.md)
(( ${#existing[@]} == 0 )) || refuse
[[ ! -e $registry/$session.path && ! -L $registry/$session.path ]] || refuse
umask 077
# Snapshot grammar is the checkpoint writer's five-line header plus cp_resume.
# This fixture intentionally uses cp_registered validity, not status --check.
printf -v resume '## RESUME\nCycle: implementation-cycle\nIdentity: %s\nRoot: %s\nProfile: fixture\nPins: supervisor=fixture/high expected_CLAUDE_EFFORT=high\nCursor: round=none attempt=none item=fixture stage=preflight\nMonitors: none\nRead: fixture\nSkip: raw-logs captures filed-reviews\nNext: fixture\n## LEDGER\n' "${set##*/}" "$set"
# Validate the bounded RESUME grammar before creating any file.
# Path values cannot inject another heading or RESUME line.
[[ $set != *$'\n'* ]] || refuse
count=0
while IFS= read -r line; do
  (( ${#line} <= 160 )) || refuse
  count=$((count + 1))
done <<< "$resume"
(( count <= 15 )) || refuse
created=()
complete=0
cleanup() {
  trap - EXIT
  if (( ! complete )); then
    (( ${#created[@]} == 0 )) || rm -f -- "${created[@]}"
    exit 1
  fi
}
trap cleanup EXIT
created+=("$set/state.md")
printf '%s' "$resume" > "$set/state.md"
cp_resume "$set/state.md"
CP_RESUME_HASH=$(cp_text_hash "$CP_BODY")
CP_FILE=$set/checkpoint1.md
created+=("$CP_FILE")
printf '# cycle-checkpoint v1\nNumber: %s\nUTC: %s\nResume-SHA256: %s\nSession: %s\n%s\n' \
  1 2000-01-01T00:00:00Z "$CP_RESUME_HASH" "$session" "$CP_BODY" > "$CP_FILE"
cp_snapshot || exit 1
mkdir -p -- "$registry"
created+=("$registry/$session.path")
printf '%s\n' "$CP_FILE" > "$registry/$session.path"
export CYCLE_CHECKPOINT_REGISTRY=$registry
CP_SESSION=$session
cp_registered && [[ $CP_SET == "$set" ]] || exit 1
printf '%s %s files=3\n' "$registry/$session.path" "$set"
complete=1
