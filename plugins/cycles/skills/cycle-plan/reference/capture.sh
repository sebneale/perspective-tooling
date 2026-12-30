#!/usr/bin/env bash
# capture.sh — repository-state capture for plan-cycle and implementation-cycle.
#
#   CYCLE_REPO_MAP=/abs/repos.tsv capture.sh <out_dir> <label> <repo-path-or-id>...
#   capture.sh --compare [--expect-head <repo-id>=<sha>]... [--diff-out <path>] <a.txt> <b.txt>
#   CYCLE_REPO_MAP=/abs/repos.tsv PROTECTED_ROOTS=/abs/roots.txt \
#     capture.sh --protected <out_file> <repo-path-or-id>...
#
# repos.tsv is frozen input with one safe repository ID and one absolute,
# canonical Git root per tab-separated row. Protected fingerprints deliberately
# hash path, size and mtime metadata only: protected content is never opened.
# Every output records the command and repository-map identity that produced it.
set -u
CMD="capture.sh $*"
EMPTY_SHA=e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
declare -A ID_PATH PATH_ID POLICY_SPEC
MAP_PATH="" MAP_HASH=""

body_hash() { grep -v '^#' "$1" | sha256sum | cut -d' ' -f1; }
fail() { echo "ERROR $*" >&2; return 2; }
# Names that commonly hold secrets, data, model weights, logs or session state. The list is fixed: the
# script does not read the denylist of a profile.
closed_name() {
  case "/$1" in
    */output/*|*/checkpoints/*|*/runs/*|*/data/*) return 0;;
    */.claude/scheduled_tasks.json|*/.claude/assistant-daemon-state.json) return 0;;
    */.claude/worktrees/*|*/.claude/mailbox/*|*/.claude/agent-memory-local*|*/.claude/routines/.state/*) return 0;;
    */.env|*/.env/*|*/.env.*|*/.*.env.*|*/settings.local.json|*/data.7z) return 0;;
    *.log|*.jsonl|*.csv|*.bin|*.pt|*.safetensors|*.pkl) return 0;;
  esac
  return 1
}
# Record one untracked file. A symlink is recorded by its own text, never by its target. A file with
# a closed name and an unreadable file are recorded by size, mtime and mode: a touch reads as a
# change, and their content is never opened.
file_record() {
  local sum
  if [ -L "$1" ]; then
    printf 'symlink %s  %s\n' "$(readlink -- "$1" | sha256sum | cut -d' ' -f1)" "$1"
  elif closed_name "$1"; then
    printf 'metadata %s  %s\n' "$(stat -c '%s %Y %a' -- "$1")" "$1"
  elif sum=$(sha256sum -- "$1" 2>/dev/null); then printf '%s\n' "$sum"
  else printf 'unreadable %s  %s\n' "$(stat -c '%s %Y %a' -- "$1" 2>/dev/null || echo gone)" "$1"; fi
}
# One digest for all files below a directory; status 1 if any part cannot be read.
tree_digest() (
  set -o pipefail
  find "$1" \( -type f -o -type l \) -print0 | LC_ALL=C sort -z |
    while IFS= read -r -d '' p; do file_record "$p"; done | sha256sum | cut -d' ' -f1
)

# git status exits 0 and only warns when it cannot open an untracked folder. Fail then.
# Needs LC_ALL=C for the text of the warning.
git_state() {
  local err rc=0
  { err=$(git -C "$1" status --porcelain=v2 --untracked-files=all 2>&1 >&3) || rc=$?; } 3>&1
  [ "$rc" -eq 0 ] && [[ "$err" != *'could not open directory'* ]] && return
  printf '%s\n' "$err" >&2
  return 1
}
digest_of() ( set -o pipefail; "$@" | sha256sum | cut -d' ' -f1 )

load_map() {
  local supplied="${CYCLE_REPO_MAP:-}" line=0 id path extra canonical top
  [ -n "$supplied" ] || { fail "CYCLE_REPO_MAP is required"; return 2; }
  [[ "$supplied" = /* ]] || { fail "CYCLE_REPO_MAP must be absolute: $supplied"; return 2; }
  MAP_PATH=$(realpath -e -- "$supplied" 2>/dev/null) || { fail "repository map not readable: $supplied"; return 2; }
  [ "$MAP_PATH" = "$supplied" ] || { fail "repository map is not canonical: $supplied"; return 2; }
  [ -f "$MAP_PATH" ] && [ -r "$MAP_PATH" ] || { fail "repository map not readable: $MAP_PATH"; return 2; }
  MAP_HASH=$(sha256sum "$MAP_PATH" | cut -d' ' -f1)
  while IFS=$'\t' read -r id path extra || [ -n "${id}${path}${extra}" ]; do
    line=$((line + 1))
    [ -z "$id" ] && [ -z "${path:-}" ] && [ -z "${extra:-}" ] && continue
    [[ "$id" = \#* ]] && continue
    [ -n "$id" ] && [ -n "${path:-}" ] && [ -z "${extra:-}" ] || { fail "malformed repository map row $line"; return 2; }
    [[ "$id" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || { fail "unsafe repository ID at row $line: $id"; return 2; }
    [[ "$path" = /* ]] || { fail "repository root must be absolute at row $line: $path"; return 2; }
    canonical=$(realpath -e -- "$path" 2>/dev/null) || { fail "repository root missing at row $line: $path"; return 2; }
    [ "$canonical" = "$path" ] || { fail "repository root is not canonical at row $line: $path"; return 2; }
    top=$(git -C "$path" rev-parse --show-toplevel 2>/dev/null) || { fail "not a git work tree at row $line: $path"; return 2; }
    top=$(realpath -e -- "$top" 2>/dev/null) || { fail "cannot canonicalize git root at row $line: $path"; return 2; }
    [ "$top" = "$path" ] || { fail "map path is not the git root at row $line: $path"; return 2; }
    [ -z "${ID_PATH[$id]+x}" ] || { fail "duplicate repository ID in map: $id"; return 2; }
    [ -z "${PATH_ID[$path]+x}" ] || { fail "duplicate repository path in map: $path"; return 2; }
    ID_PATH[$id]="$path"; PATH_ID[$path]="$id"
  done < "$MAP_PATH"
  [ ${#ID_PATH[@]} -gt 0 ] || { fail "repository map is empty: $MAP_PATH"; return 2; }
}

repo_id() {
  local supplied="$1" canonical
  # Non-directory arguments may be IDs from the frozen CYCLE_REPO_MAP/repos.tsv.
  if [ ! -d "$supplied" ] && [ -n "${ID_PATH[$supplied]+x}" ]; then
    printf '%s\n' "$supplied"; return 0
  fi
  canonical=$(realpath -e -- "$supplied" 2>/dev/null) || { fail "repository path missing: $supplied"; return 2; }
  [ "$canonical" = "${supplied%/}" ] || { fail "repository path is not canonical: $supplied"; return 2; }
  [ -n "${PATH_ID[$canonical]+x}" ] || { fail "repository root is not in CYCLE_REPO_MAP: $canonical"; return 2; }
  printf '%s\n' "${PATH_ID[$canonical]}"
}

capture_one() {
  export LC_ALL=C
  local id="$1" repo="$2" out="$3" tmp="$3.tmp" bad=0 sum
  {
    printf '# capture.sh v3 id=%s repo=%s utc=%s\n' "$id" "$repo" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf '# command: %s\n# repo-map: %s sha256=%s\n' "$CMD" "$MAP_PATH" "$MAP_HASH"
    printf 'HEAD %s\n' "$(git -C "$repo" rev-parse HEAD 2>/dev/null || echo NONE)"
    printf 'STATUS\n'; git_state "$repo" || bad=1
    sum=$(digest_of git -C "$repo" diff) || bad=1; printf 'DIFF_SHA %s\n' "$sum"
    sum=$(digest_of git -C "$repo" diff --cached) || bad=1; printf 'CACHED_SHA %s\n' "$sum"
    printf 'STAGED\n'; git -C "$repo" diff --cached --name-status || bad=1
    printf 'UNTRACKED\n'
    ( set -o pipefail
      cd "$repo" && git ls-files --others --exclude-standard -z | LC_ALL=C sort -z | {
        lost=0
        while IFS= read -r -d '' p; do
          if [ ! -L "$p" ] && [ -d "$p" ]; then
            if git -C "$p" rev-parse --git-dir >/dev/null 2>&1; then
              sum=$(digest_of git_state "$p") || lost=1
              printf 'nested-git %s %s  %s/\n' "$(git -C "$p" rev-parse HEAD 2>/dev/null || echo NONE)" "$sum" "$p"
            else
              sum=$(tree_digest "$p") || lost=1
              printf 'dir %s  %s/\n' "$sum" "$p"
            fi
          else file_record "$p"; fi
        done
        exit "$lost"
      } ) || bad=1
  } > "$tmp" || { rm -f "$tmp"; fail "writing $out"; return 2; }
  [ "$bad" -eq 0 ] || { rm -f "$tmp"; fail "cannot read the whole state of $repo"; return 2; }
  mv "$tmp" "$out" || { rm -f "$tmp"; fail "writing $out"; return 2; }
  printf '%s %s\n' "$id" "$(body_hash "$out")"
}

compare_body() {
  if [ "$2" = yes ]; then grep -v -e '^#' -e '^HEAD ' "$1"
  else grep -v '^#' "$1"; fi
}

compare() {
  export LC_ALL=C
  local a b spec id sha aid bid got diff_out="" mask=no version='1s/^# capture\.sh \(v[0-9]*\) id=.*/\1/p'
  local -A expected=()
  while [ $# -gt 0 ]; do
    case "$1" in
      --expect-head)
        [ $# -ge 2 ] || { fail "missing --expect-head value"; return 2; }
        spec="$2"; id="${spec%%=*}"; sha="${spec#*=}"
        [[ "$spec" = *=* && "$id" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ && "$sha" =~ ^[[:xdigit:]]+$ ]] || { fail "invalid --expect-head: $spec"; return 2; }
        [ -z "${expected[$id]+x}" ] || [ "${expected[$id]}" = "$sha" ] || { fail "conflicting --expect-head: $id"; return 2; }
        expected[$id]="$sha"; shift 2;;
      --diff-out)
        [ $# -ge 2 ] && [ -n "$2" ] && [ -z "$diff_out" ] || { fail "invalid --diff-out"; return 2; }
        diff_out="$2"; shift 2;;
      --*) fail "unknown compare option: $1"; return 2;;
      *) break;;
    esac
  done
  [ $# -eq 2 ] || { fail "compare requires before and after captures"; return 2; }
  a="$1"; b="$2"
  [ -s "$a" ] && [ -s "$b" ] || { echo "ERROR missing capture file"; return 2; }
  aid=$(sed -n "$version" "$a"); bid=$(sed -n "$version" "$b")
  [ "$aid" = "$bid" ] || { echo "ERROR capture formats differ (${aid:-none}, ${bid:-none}). Take both captures with one capture.sh"; return 2; }
  if [ -n "$diff_out" ] && { [ -e "$diff_out" ] || [ -L "$diff_out" ]; }; then
    fail "--diff-out path already existing: $diff_out"; return 2
  fi
  if [ ${#expected[@]} -gt 0 ]; then
    aid=$(sed -n 's/^# capture.sh v[0-9]* id=\([^ ]*\) repo=.*/\1/p' "$a")
    bid=$(sed -n 's/^# capture.sh v[0-9]* id=\([^ ]*\) repo=.*/\1/p' "$b")
    [ -n "$aid" ] && [ "$aid" = "$bid" ] &&
      [ "$(grep -c '^HEAD ' "$a")" = 1 ] && [ "$(grep -c '^HEAD ' "$b")" = 1 ] || { fail "expected matching capture IDs and one HEAD each"; return 2; }
    for id in "${!expected[@]}"; do
      [ "$id" = "$aid" ] || { fail "unknown --expect-head repo: $id"; return 2; }
    done
    got=$(sed -n 's/^HEAD //p' "$b")
    if [ "$got" != "${expected[$aid]}" ]; then
      echo "DIFFERENT expect-head $aid: got $got"; return 1
    fi
    mask=yes
  fi
  if diff -q <(compare_body "$a" "$mask") <(compare_body "$b" "$mask") >/dev/null; then echo IDENTICAL; return 0; fi
  if [ -n "$diff_out" ]; then
    # Strip unified-diff metadata; retain all differing capture lines. These
    # aggregate hashes are a capture summary, never integration-tree evidence.
    ( set -o noclobber
      diff -U0 <(compare_body "$a" "$mask") <(compare_body "$b" "$mask") |
        sed '/^--- /d; /^+++ /d; /^@@/d' > "$diff_out"
    ) || { fail "writing --diff-out: $diff_out"; return 2; }
    echo "DIFFERENT $(basename "$a") vs $(basename "$b"):"
    printf '%s\n' "$diff_out"
  else
    echo "DIFFERENT $(basename "$a") vs $(basename "$b"):"
    diff <(compare_body "$a" "$mask") <(compare_body "$b" "$mask") | grep -E '^[<>]' | head -"${CAPTURE_DIFF_LINES:-40}"
  fi
  return 1
}

safe_root_token() {
  local token="$1"
  [ -n "$token" ] && [[ "$token" != /* ]] && [[ ! "$token" =~ (^|/)\.\.(/|$) ]] && [[ ! "$token" =~ [[:space:]] ]]
}

load_policy() {
  local supplied="${PROTECTED_ROOTS:-}" line=0 id spec extra token
  local -a root_tokens=()
  [ -n "$supplied" ] || { fail "PROTECTED_ROOTS is required for --protected"; return 2; }
  [[ "$supplied" = /* ]] || { fail "PROTECTED_ROOTS must be absolute: $supplied"; return 2; }
  supplied=$(realpath -e -- "$supplied" 2>/dev/null) || { fail "protected-roots file not readable"; return 2; }
  [ -f "$supplied" ] && [ -r "$supplied" ] || { fail "protected-roots file not readable: $supplied"; return 2; }
  PROTECTED_ROOTS="$supplied"
  while IFS=' ' read -r id spec extra || [ -n "${id}${spec}${extra}" ]; do
    line=$((line + 1))
    [ -z "$id" ] && continue
    [[ "$id" = \#* ]] && continue
    [ -n "${spec:-}" ] || { fail "missing protected-root policy at row $line"; return 2; }
    [ -z "${POLICY_SPEC[$id]+x}" ] || { fail "duplicate protected-root policy row: $id"; return 2; }
    [ -n "${ID_PATH[$id]+x}" ] || { fail "protected-root policy names unknown repository ID: $id"; return 2; }
    spec="${spec}${extra:+ $extra}"
    if [ "$spec" != "-" ]; then
      read -r -a root_tokens <<< "$spec"
      for token in "${root_tokens[@]}"; do
        [ "$token" != "-" ] && safe_root_token "$token" || { fail "unsafe protected-root token at row $line: $token"; return 2; }
      done
    fi
    POLICY_SPEC[$id]="$spec"
  done < "$PROTECTED_ROOTS"
}

protected() {
  local out="${1:-}"; [ -n "$out" ] || { fail "missing protected output file"; return 2; }; shift
  [ $# -ge 1 ] || { fail "no repositories supplied for --protected"; return 2; }
  load_map || return 2
  load_policy || return 2
  local repo id spec token match prefix bad=0 tmp="$out.tmp"; local -a ids=() repos=() existing=() root_tokens=()
  for repo in "$@"; do
    id=$(repo_id "$repo") || return 2
    [ -n "${POLICY_SPEC[$id]+x}" ] || { fail "no protected-root policy row for repository ID: $id"; return 2; }
    ids+=("$id"); repos+=("${ID_PATH[$id]}")
  done
  {
    printf '# capture.sh --protected v2 utc=%s\n# command: %s\n# repo-map: %s sha256=%s\n# roots: %s sha256=%s\n' \
      "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$CMD" "$MAP_PATH" "$MAP_HASH" "$PROTECTED_ROOTS" "$(sha256sum "$PROTECTED_ROOTS" | cut -d' ' -f1)"
    for ((i=0; i<${#ids[@]}; i++)); do
      id="${ids[$i]}"; repo="${repos[$i]}"; spec="${POLICY_SPEC[$id]}"
      if [ "$spec" = "-" ]; then printf '%s: %s (no protected roots)\n' "$id" "$EMPTY_SHA"; continue; fi
      ( set -o pipefail
        cd "$repo" || exit 2
        existing=()
        read -r -a root_tokens <<< "$spec"
        for token in "${root_tokens[@]}"; do
          # A folder that cannot be searched would make a present root look absent.
          prefix=./${token%%[*?[]*}
          while prefix=${prefix%/*}; [ ! -e "$prefix" ] && [[ "$prefix" == */* ]]; do :; done
          [ ! -d "$prefix" ] || { [ -r "$prefix" ] && [ -x "$prefix" ]; } || exit 2
          while IFS= read -r match; do
            if [ -e "$match" ] || [ -L "$match" ]; then existing+=("./$match"); fi
          done < <(compgen -G "$token" || true)
        done
        if [ ${#existing[@]} -eq 0 ]; then
          printf '%s: %s (no root present)\n' "$id" "$EMPTY_SHA"
        else
          sum=$(find "${existing[@]}" -printf '%p %s %T@\n' 2>/dev/null | LC_ALL=C sort | sha256sum | cut -d' ' -f1) || exit 2
          printf '%s: %s\n' "$id" "$sum"
        fi ) || bad=1
    done
  } > "$tmp" || { rm -f "$tmp"; fail "writing $out"; return 2; }
  [ "$bad" -eq 0 ] || { rm -f "$tmp"; fail "cannot read every protected root"; return 2; }
  mv "$tmp" "$out" || { rm -f "$tmp"; fail "writing $out"; return 2; }
  grep -v '^#' "$out"
}

case "${1:-}" in
  --compare) shift; compare "$@";;
  --protected) shift; protected "$@";;
  ""|-h|--help) sed -n '2,12p' "$0"; exit 2;;
  *) out_dir="$1"; label="${2:-}"; shift 2
     [ -d "$out_dir" ] || { fail "out_dir missing: $out_dir"; exit 2; }
     [ -n "$label" ] && [ $# -ge 1 ] || { fail "usage: capture.sh <out_dir> <label> <repo-path-or-id>..."; exit 2; }
     load_map || exit 2
     declare -A requested=(); ids=(); repos=()
     for repo in "$@"; do id=$(repo_id "$repo") || exit 2; [ -z "${requested[$id]+x}" ] || { fail "repository requested more than once: $id"; exit 2; }; requested[$id]=1; ids+=("$id"); repos+=("${ID_PATH[$id]}"); done
     rc=0; for ((i=0; i<${#ids[@]}; i++)); do capture_one "${ids[$i]}" "${repos[$i]}" "$out_dir/${label}_${ids[$i]}.txt" || rc=2; done; exit $rc;;
esac
