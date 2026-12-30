#!/usr/bin/env bash
# Compare an item's frozen patch with the bytes in its worktree.
set -o pipefail
export LC_ALL=C GIT_OPTIONAL_LOCKS=0

error() {
    printf 'ERROR %s\n' "$1" >&2
    exit 2
}

[[ $# == 3 ]] || error 'usage: tested_bytes.sh <worktree> <parent> <frozen-patch>'
worktree=$1
parent=$2
patch=$3
[[ -d $worktree ]] || error 'invalid worktree'
[[ $parent =~ ^[0-9a-f]{40}$ ]] || error 'invalid parent'
[[ -f $patch && -r $patch ]] || error 'patch must be a readable regular file'

repo() {
    git -C "$worktree" -c diff.autoRefreshIndex=false "$@" 2>/dev/null
}

top=$(repo rev-parse --show-toplevel) || error 'invalid worktree'
[[ $worktree -ef $top ]] || error 'expected worktree top'
repo rev-parse --verify "$parent^{commit}" >/dev/null || error 'unknown parent commit'

frozen=$(sha256sum 2>/dev/null < "$patch") || error 'cannot hash frozen patch'
staged=$(repo diff --cached --binary --no-ext-diff --no-textconv --no-color "$parent" -- | sha256sum) || error 'cannot hash staged diff'
unstaged=$(repo diff --binary --no-ext-diff --no-textconv --no-color | wc -c) || error 'cannot measure unstaged diff'
untracked=$(repo ls-files --others --exclude-standard -z | tr -cd '\000' | wc -c) ||
    error 'cannot count untracked entries'
frozen=${frozen%% *}
staged=${staged%% *}
verdict=mismatch
if [[ $frozen == "$staged" && $unstaged == 0 && $untracked == 0 ]]; then
    verdict=match
fi
printf 'TESTED-BYTES %s frozen=%s staged=%s unstaged=%s untracked=%s parent=%s\n' \
    "$verdict" "$frozen" "$staged" "$unstaged" "$untracked" "$parent"
[[ $verdict == match ]]
