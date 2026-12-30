#!/usr/bin/env bash
# Self-contained detection and configuration corpus for capture.sh.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CAP="$HERE/../../cycle-plan/reference/capture.sh"
EXC="$HERE/../../cycle-plan/reference/exact_capture.sh"
T=$(mktemp -d "${CYCLE_CORPUS_TMP:-${TMPDIR:-/tmp}}/crc.XXXXXX"); trap 'rm -rf "$T"' EXIT
fail=0
ok() { echo "PASS  $1"; }
bad() { echo "FAIL  $1"; fail=1; }
mk() {
  git -C "$1" init -q
  ( cd "$1" && printf 'ignored/\n' > .gitignore && printf 'a\n' > tracked.txt && mkdir ignored && printf 's\n' > ignored/seed.txt &&
    git add -A && git -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qm init )
}
expect_detect() { local ec=0; "$CAP" --compare "$2" "$3" >/dev/null || ec=$?; if [ "$ec" -eq 1 ]; then ok "$1: detected"; else bad "$1: expected DIFFERENT exit 1, got $ec"; fi; }
expect_same() { if "$CAP" --compare "$2" "$3" >/dev/null; then ok "$1: restored IDENTICAL"; else bad "$1: restore differs"; fi; }
expect_fail() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then bad "$name: unexpectedly passed"; else ok "$name: rejected"; fi; }

A="$T/repoA"; B="$T/repoB"; mkdir "$A" "$B"; mk "$A"; mk "$B"
export CYCLE_REPO_MAP="$T/repos.tsv"
printf 'repoA\t%s\nrepoB\t%s\n' "$A" "$B" > "$CYCLE_REPO_MAP"
export PROTECTED_ROOTS="$T/roots.txt"
printf 'repoA ignored\nrepoB -\n' > "$PROTECTED_ROOTS"
OUT="$T/out"; mkdir "$OUT"

"$CAP" "$OUT" c1pre "$A" >/dev/null; printf 'b\n' >> "$A/tracked.txt"; "$CAP" "$OUT" c1post "$A" >/dev/null
expect_detect "1 tracked edit" "$OUT/c1pre_repoA.txt" "$OUT/c1post_repoA.txt"
git -C "$A" restore --worktree -- tracked.txt; "$CAP" "$OUT" c1res "$A" >/dev/null; expect_same "1 tracked edit" "$OUT/c1pre_repoA.txt" "$OUT/c1res_repoA.txt"

"$CAP" "$OUT" c2pre "$A" >/dev/null; printf 'c\n' >> "$A/tracked.txt"; git -C "$A" add tracked.txt; "$CAP" "$OUT" c2post "$A" >/dev/null
expect_detect "2 staged change" "$OUT/c2pre_repoA.txt" "$OUT/c2post_repoA.txt"
git -C "$A" restore --staged --worktree -- tracked.txt; "$CAP" "$OUT" c2res "$A" >/dev/null; expect_same "2 staged change" "$OUT/c2pre_repoA.txt" "$OUT/c2res_repoA.txt"

"$CAP" "$OUT" c3pre "$A" >/dev/null; printf 'n\n' > "$A/new.txt"; "$CAP" "$OUT" c3post "$A" >/dev/null
expect_detect "3 untracked file" "$OUT/c3pre_repoA.txt" "$OUT/c3post_repoA.txt"
rm "$A/new.txt"; "$CAP" "$OUT" c3res "$A" >/dev/null; expect_same "3 untracked file" "$OUT/c3pre_repoA.txt" "$OUT/c3res_repoA.txt"

printf 'u1\n' > "$A/pre.txt"; "$CAP" "$OUT" c3bpre "$A" >/dev/null; printf 'u2\n' > "$A/pre.txt"; "$CAP" "$OUT" c3bpost "$A" >/dev/null
expect_detect "3b untracked rewrite" "$OUT/c3bpre_repoA.txt" "$OUT/c3bpost_repoA.txt"; rm "$A/pre.txt"

mkdir "$A/nested"; git -C "$A/nested" init -q; printf 'n1\n' > "$A/nested/f.txt"; git -C "$A/nested" add -A; git -C "$A/nested" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qm n
"$CAP" "$OUT" c3cpre "$A" >/dev/null || bad "3c nested repo: capture failed"
grep -q '^nested-git ' "$OUT/c3cpre_repoA.txt" && ok "3c nested repo: captured" || bad "3c nested repo: not recorded"
printf 'n2\n' > "$A/nested/f.txt"; "$CAP" "$OUT" c3cpost "$A" >/dev/null; expect_detect "3c nested repo edit" "$OUT/c3cpre_repoA.txt" "$OUT/c3cpost_repoA.txt"
git -C "$A/nested" restore --worktree -- f.txt; "$CAP" "$OUT" c3cres "$A" >/dev/null; expect_same "3c nested repo edit" "$OUT/c3cpre_repoA.txt" "$OUT/c3cres_repoA.txt"; rm -rf "$A/nested"

"$CAP" --protected "$OUT/c4pre_prot.txt" "$A" >/dev/null
dir_mtime=$(stat -c %y "$A/ignored"); sleep 1.1; printf 'x\n' > "$A/ignored/new.bin"
"$CAP" --protected "$OUT/c4post_prot.txt" "$A" >/dev/null
expect_detect "4 ignored write metadata fingerprint" "$OUT/c4pre_prot.txt" "$OUT/c4post_prot.txt"
rm "$A/ignored/new.bin"; touch -d "$dir_mtime" "$A/ignored"; "$CAP" --protected "$OUT/c4res_prot.txt" "$A" >/dev/null
expect_same "4 ignored write metadata fingerprint" "$OUT/c4pre_prot.txt" "$OUT/c4res_prot.txt"

"$CAP" "$OUT" c5pre "$A" "$B" >/dev/null; printf 'w\n' > "$B/stray.txt"; "$CAP" "$OUT" c5post "$A" "$B" >/dev/null
expect_same "5 wrong repo target" "$OUT/c5pre_repoA.txt" "$OUT/c5post_repoA.txt"
expect_detect "5 wrong repo other" "$OUT/c5pre_repoB.txt" "$OUT/c5post_repoB.txt"
rm "$B/stray.txt"; "$CAP" "$OUT" c5res "$A" "$B" >/dev/null; expect_same "5 wrong repo restored" "$OUT/c5pre_repoB.txt" "$OUT/c5res_repoB.txt"

# A symlink is recorded by its own text. The content of its target never enters the record.
printf 'one\n' > "$T/target"; ln -s "$T/target" "$A/link"; "$CAP" "$OUT" c5apre "$A" >/dev/null; printf 'two\n' > "$T/target"
"$CAP" "$OUT" c5asame "$A" >/dev/null; expect_same "5a symlink target edit" "$OUT/c5apre_repoA.txt" "$OUT/c5asame_repoA.txt"
ln -sfn "$T/other" "$A/link"; "$CAP" "$OUT" c5apost "$A" >/dev/null; expect_detect "5a symlink retarget" "$OUT/c5apre_repoA.txt" "$OUT/c5apost_repoA.txt"; rm "$A/link"
printf 'k=1\n' > "$A/.env"; "$CAP" "$OUT" c5bpre "$A" >/dev/null
grep -q '^metadata 4 [0-9]* [0-7]*  \.env$' "$OUT/c5bpre_repoA.txt" && ! grep -q "$(sha256sum < "$A/.env" | cut -d' ' -f1)" "$OUT/c5bpre_repoA.txt" && ok "5b secrets file by metadata" || bad "5b secrets file content recorded"
printf 'k=12\n' > "$A/.env"; "$CAP" "$OUT" c5bpost "$A" >/dev/null; expect_detect "5b secrets file edit" "$OUT/c5bpre_repoA.txt" "$OUT/c5bpost_repoA.txt"; rm "$A/.env"
for name in notes.log rows.csv data.7z settings.local.json runs/a.txt sub/data/b.txt sub/.env/key .claude/mailbox/m.txt \
  .claude/worktrees/a.txt .claude/scheduled_tasks.json .claude/assistant-daemon-state.json .claude/agent-memory-local/a.md \
  .claude/routines/.state/s.txt; do
  mkdir -p "$(dirname "$A/$name")"; printf 'k=1\n' > "$A/$name"
done
"$CAP" "$OUT" c5bmany "$A" >/dev/null
[ "$(grep -c '^metadata 4 ' "$OUT/c5bmany_repoA.txt")" = 13 ] && ! grep -q "$(printf 'k=1\n' | sha256sum | cut -d' ' -f1)" "$OUT/c5bmany_repoA.txt" && ok "5b closed names by metadata" || bad "5b closed name content recorded"
for name in notes.log rows.csv data.7z settings.local.json runs sub .claude; do rm -r "${A:?}/$name"; done
git -C "$A" init -q broken; printf 'x\n' > "$A/broken/f"; printf 'broken\n' > "$A/broken/.git/index"
expect_fail "5f nested repository without a readable state" "$CAP" "$OUT" c5f "$A"
[ ! -e "$OUT/c5f_repoA.txt" ] && ok "5f no partial capture" || bad "5f partial capture published"
rm -rf "$A/broken"
FAKE="$T/fake"; mkdir "$FAKE"; real_git=$(command -v git)
printf '#!/bin/sh\ncase " $* " in *" $FAIL_AT "*) exit 9;; esac\nexec %s "$@"\n' "$real_git" > "$FAKE/git"; chmod +x "$FAKE/git"
for at in 'diff' 'diff --cached' '--name-status' 'status' 'ls-files'; do
  expect_fail "5g failing git $at" env FAIL_AT="$at" PATH="$FAKE:$PATH" "$CAP" "$OUT" c5g "$A"
done
if [ "$(id -u)" -ne 0 ]; then
  mkdir "$A/shut"; printf 'x\n' > "$A/shut/f"; chmod 000 "$A/shut"
  expect_fail "5h unreadable untracked folder" "$CAP" "$OUT" c5h "$A"
  "$CAP" "$OUT" c5h "$A" 2>&1 >/dev/null | grep -q "could not open directory 'shut/'" && ok "5h message names the folder" || bad "5h message without the folder"
  chmod 700 "$A/shut"; rm -r "$A/shut"
  printf 'x\n' > "$A/shut.txt"; chmod 000 "$A/shut.txt"; "$CAP" "$OUT" c5cpre "$A" >/dev/null
  grep -q '^unreadable 2 .*  shut\.txt$' "$OUT/c5cpre_repoA.txt" && ok "5c unreadable file recorded" || bad "5c unreadable file missing"
  chmod 600 "$A/shut.txt"; printf 'xy\n' > "$A/shut.txt"; chmod 000 "$A/shut.txt"; "$CAP" "$OUT" c5cpost "$A" >/dev/null
  expect_detect "5c unreadable file edit" "$OUT/c5cpre_repoA.txt" "$OUT/c5cpost_repoA.txt"; rm -f "$A/shut.txt"
  mkdir "$A/ignored/shut"; chmod 000 "$A/ignored/shut"
  expect_fail "5d unreadable protected root" "$CAP" --protected "$OUT/c5d_prot.txt" "$A"
  [ ! -e "$OUT/c5d_prot.txt" ] && ok "5d no partial fingerprint" || bad "5d partial fingerprint published"
  chmod 700 "$A/ignored/shut"; rmdir "$A/ignored/shut"
  mkdir "$A/closed"; printf 'closed/\n' >> "$A/.git/info/exclude"; mkdir "$A/closed/sub"; printf 'repoA closed/sub\nrepoB -\n' > "$PROTECTED_ROOTS"; chmod 000 "$A/closed"
  expect_fail "5e root behind a closed folder" "$CAP" --protected "$OUT/c5e_prot.txt" "$A"
  chmod 700 "$A/closed"; rm -r "$A/closed"; printf 'repoA ignored\nrepoB -\n' > "$PROTECTED_ROOTS"
fi

grep -q "^# repo-map: $CYCLE_REPO_MAP sha256=" "$OUT/c1pre_repoA.txt" && ok "6 header records map path/hash" || bad "6 header lacks map identity"
if env -u CYCLE_REPO_MAP -u PROTECTED_ROOTS "$CAP" --compare "$OUT/c1pre_repoA.txt" "$OUT/c1res_repoA.txt" >/dev/null; then ok "6b compare needs no configuration"; else bad "6b configuration-free compare"; fi
expect_fail "7 missing repository map" env -u CYCLE_REPO_MAP "$CAP" "$OUT" nomap "$A"

DUP="$T/duplicate.tsv"; printf 'repoA\t%s\nrepoA\t%s\n' "$A" "$B" > "$DUP"
expect_fail "8 duplicate map ID" env CYCLE_REPO_MAP="$DUP" "$CAP" "$OUT" dup "$A"
DUP_PATH="$T/duplicate-path.tsv"; printf 'repoA\t%s\nalias\t%s\n' "$A" "$A" > "$DUP_PATH"
expect_fail "8b duplicate map path" env CYCLE_REPO_MAP="$DUP_PATH" "$CAP" "$OUT" duppath "$A"
C="$T/repoC"; mkdir "$C"; mk "$C"
expect_fail "8c requested root absent from map" "$CAP" "$OUT" unknown "$C"

MISSING="$T/missing-roots.txt"; printf 'repoA ignored\n' > "$MISSING"
expect_fail "9 missing protected policy row" env CYCLE_REPO_MAP="$CYCLE_REPO_MAP" PROTECTED_ROOTS="$MISSING" "$CAP" --protected "$OUT/missing.txt" "$B"
"$CAP" --protected "$OUT/none.txt" "$B" >/dev/null && grep -q '^repoB: .* (no protected roots)$' "$OUT/none.txt" && ok "10 explicit no-roots policy" || bad "10 explicit no-roots policy"

UNSAFE="$T/unsafe-roots.txt"; printf 'repoA ../outside\nrepoB -\n' > "$UNSAFE"
expect_fail "11 unsafe protected glob" env CYCLE_REPO_MAP="$CYCLE_REPO_MAP" PROTECTED_ROOTS="$UNSAFE" "$CAP" --protected "$OUT/unsafe.txt" "$A"

S1="$T/one/same"; S2="$T/two/same"; mkdir -p "$S1" "$S2"; mk "$S1"; mk "$S2"
SAME_MAP="$T/same.tsv"; printf 'first\t%s\nsecond\t%s\n' "$S1" "$S2" > "$SAME_MAP"
env CYCLE_REPO_MAP="$SAME_MAP" "$CAP" "$OUT" same "$S1" "$S2" >/dev/null && [ -s "$OUT/same_first.txt" ] && [ -s "$OUT/same_second.txt" ] && ok "12 same basename uses distinct IDs" || bad "12 same basename mapping"

GLOBS="$T/glob-roots.txt"; printf 'repoA ignored/*\nrepoB -\n' > "$GLOBS"
printf 'fixture\n' > "$A/ignored/name with spaces"
if (cd "$A" && PROTECTED_ROOTS="$GLOBS" "$CAP" --protected "$OUT/glob1.txt" "$A" >/dev/null) &&
   PROTECTED_ROOTS="$GLOBS" "$CAP" --protected "$OUT/glob2.txt" "$A" >/dev/null; then
  expect_same "13 glob policy is independent of caller cwd and matched spaces" "$OUT/glob1.txt" "$OUT/glob2.txt"
else bad "13 glob policy failed with matching spaced path"; fi

# Exercise the additive compare options with real captures and frozen map IDs.
check_compare() {
  local name="$1" want="$2" ec=0; shift 2
  "$CAP" --compare "$@" > "$T/compare.txt" 2>&1 || ec=$?
  if [ "$ec" -eq "$want" ]; then ok "$name"; else bad "$name: expected $want, got $ec"; fi
}
"$CAP" "$OUT" c14pre repoA >/dev/null || bad "14 capture by ID"
grep -q "^# capture.sh v3 id=repoA repo=$A utc=" "$OUT/c14pre_repoA.txt" || bad "14 resolved header path"
before_head=$(git -C "$A" rev-parse HEAD)
git -C "$A" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit --allow-empty -qm head-move
new_head=$(git -C "$A" rev-parse HEAD)
"$CAP" "$OUT" c14post "$A" >/dev/null
check_compare "14 expect-head exempts only HEAD" 0 --expect-head "repoA=$new_head" "$OUT/c14pre_repoA.txt" "$OUT/c14post_repoA.txt"
grep -qx IDENTICAL "$T/compare.txt" || bad "14 expected IDENTICAL output"
expect_detect "14 without exemption" "$OUT/c14pre_repoA.txt" "$OUT/c14post_repoA.txt"
printf 'tracked edit\n' >> "$A/tracked.txt"
"$CAP" "$OUT" c14edit "$A" >/dev/null
check_compare "14b other difference still DIFFERENT" 1 --expect-head "repoA=$new_head" "$OUT/c14pre_repoA.txt" "$OUT/c14edit_repoA.txt"
grep -q '^DIFFERENT ' "$T/compare.txt" || bad "14b expected DIFFERENT output"
check_compare "14c diff-out path" 1 --expect-head "repoA=$new_head" --diff-out "$OUT/summary.txt" "$OUT/c14pre_repoA.txt" "$OUT/c14edit_repoA.txt"
[ -s "$OUT/summary.txt" ] && grep -Fxq "$OUT/summary.txt" "$T/compare.txt" &&
  ! grep -q '^[+-]HEAD ' "$OUT/summary.txt" || bad "14c summary missing, unmasked, or not printed"
summary_hash=$(sha256sum "$OUT/summary.txt")
check_compare "14d diff-out collision" 2 --diff-out "$OUT/summary.txt" "$OUT/c14pre_repoA.txt" "$OUT/c14edit_repoA.txt"
[ "$summary_hash" = "$(sha256sum "$OUT/summary.txt")" ] || bad "14d collision overwrote output"
check_compare "14e unknown expect-head repo" 2 --expect-head "unknown=$new_head" "$OUT/c14pre_repoA.txt" "$OUT/c14post_repoA.txt"
check_compare "14f wrong after-head" 1 --expect-head "repoA=$before_head" "$OUT/c14pre_repoA.txt" "$OUT/c14post_repoA.txt"
grep -Fxq "DIFFERENT expect-head repoA: got $new_head" "$T/compare.txt" || bad "14f expected after-head diagnostic"
# Both tracked paths stay modified; only aggregate diff content changes.
printf '# modified\n' >> "$A/.gitignore"
"$CAP" "$OUT" c14gpre "$A" >/dev/null
printf 'another edit\n' >> "$A/tracked.txt"
"$CAP" "$OUT" c14gpost "$A" >/dev/null
check_compare "14g aggregate-only content difference" 1 --diff-out "$OUT/aggregate.txt" "$OUT/c14gpre_repoA.txt" "$OUT/c14gpost_repoA.txt"
{ sed -n 's/^DIFF_SHA /-DIFF_SHA /p' "$OUT/c14gpre_repoA.txt"
  sed -n 's/^DIFF_SHA /+DIFF_SHA /p' "$OUT/c14gpost_repoA.txt"; } > "$OUT/expected-aggregate.txt"
if diff -u "$OUT/expected-aggregate.txt" "$OUT/aggregate.txt" >/dev/null; then
  ok "14g exactly two DIFF_SHA lines"
else bad "14g unexpected summary lines"; fi

# Exact captures need a separate repository with no ignored/untracked fixtures.
E="$T/exact-repo"; mkdir "$E"; git -C "$E" init -q
# Case 15z commits inside a capture. Without this, git may start maintenance in
# the background there, and the capture rightly fails on the leftover job.
git -C "$E" config maintenance.auto false
printf 'fixture\n' > "$E/tracked.txt"
git -C "$E" add tracked.txt
git -C "$E" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qm init
eh=$(git -C "$E" rev-parse HEAD)
ecmd="$T/exact-commands.txt"
exact_run() {
  erc=0
  "$EXC" "$1" "$2" "$ecmd" "$3" > "$T/exact-stdout.txt" 2> "$T/exact-stderr.txt" || erc=$?
}
printf '%s\n' 'git rev-parse HEAD' "printf 'x\n'" > "$ecmd"
exact_run "$E" "$eh" "$T/15a.txt"
if [ "$erc" -eq 0 ] && [ -f "$T/15a.txt" ] &&
   [ "$(tail -n 1 "$T/15a.txt")" = "CAPTURE OK head=${eh:0:12} commands=2 nonzero=0" ] &&
   grep -Fxq '# exact_capture.sh v1' "$T/15a.txt" &&
   grep -Fxq "workdir=$(realpath "$E")" "$T/15a.txt" &&
   grep -Fxq "expected_head=$eh" "$T/15a.txt" &&
   grep -Fxq "commands_file=$ecmd" "$T/15a.txt" &&
   grep -Fxq "commands_sha256=$(sha256sum "$ecmd" | cut -d' ' -f1)" "$T/15a.txt" &&
   grep -Eq '^start_utc=[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$' "$T/15a.txt" &&
   grep -Eq '^end_utc=[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$' "$T/15a.txt" &&
   grep -Fxq "before head=$eh ignored_clean=0 status_exit=0" "$T/15a.txt" &&
   grep -Fxq "after head=$eh ignored_clean=0 status_exit=0" "$T/15a.txt" &&
   grep -Fxq '$ git rev-parse HEAD' "$T/15a.txt" &&
   grep -Fxq "\$ printf 'x\n'" "$T/15a.txt" &&
   [ "$(grep -c '^exit=0$' "$T/15a.txt")" -eq 2 ]; then
  ok '15a exact capture header and literal commands'
else bad '15a exact capture header and literal commands'; fi

wrong=0000000000000000000000000000000000000000
[ "$eh" != "$wrong" ] || wrong=1111111111111111111111111111111111111111
exact_run "$E" "$wrong" "$T/15b.txt"
if [ "$erc" -eq 1 ] && [ -f "$T/15b.txt" ] && tail -n 1 "$T/15b.txt" | grep -q '^CAPTURE FAIL .*head_before='; then
  ok '15b head mismatch before'
else bad '15b head mismatch before'; fi

touch "$E/untracked.txt"
exact_run "$E" "$eh" "$T/15c.txt"
if [ "$erc" -eq 1 ] && tail -n 1 "$T/15c.txt" | grep -q '^CAPTURE FAIL .*ignored_clean_before=1'; then
  ok '15c dirty before'
else bad '15c dirty before'; fi
rm -f "$E/untracked.txt"

printf "touch '%s/during.txt'\n" "$E" > "$ecmd"
exact_run "$E" "$eh" "$T/15d.txt"
if [ "$erc" -eq 1 ] && tail -n 1 "$T/15d.txt" | grep -q '^CAPTURE FAIL .*ignored_clean_after=1' &&
   ! tail -n 1 "$T/15d.txt" | grep -q 'ignored_clean_before='; then
  ok '15d file created during command'
else bad '15d file created during command'; fi
rm -f "$E/during.txt"

printf "git -C '%s' status --bogus | wc -l\n" "$E" > "$ecmd"
exact_run "$E" "$eh" "$T/15e.txt"
if [ "$erc" -eq 0 ] && [ "$(tail -n 1 "$T/15e.txt")" = "CAPTURE OK head=${eh:0:12} commands=1 nonzero=1" ] &&
   [ "$(grep -c '^exit=' "$T/15e.txt")" -eq 1 ] && grep -Eq '^exit=[1-9][0-9]*$' "$T/15e.txt"; then
  ok '15e inherited pipefail records nonzero evidence'
else bad '15e inherited pipefail records nonzero evidence'; fi

printf '%s\n' "touch '$T/marker'" 'echo $HOME' > "$ecmd"
exact_run "$E" "$eh" "$T/15f.txt"
if [ "$erc" -eq 2 ] && [ ! -e "$T/15f.txt" ] && [ ! -e "$T/marker" ]; then
  ok '15f dollar variable refused before execution'
else bad '15f dollar variable refused before execution'; fi
rm -f "$T/marker"

gpass=1
for expansion in '$(date)' '${HOME}'; do
  printf '%s\n' "touch '$T/marker'" "echo $expansion" > "$ecmd"
  exact_run "$E" "$eh" "$T/15g.txt"
  [ "$erc" -eq 2 ] && [ ! -e "$T/15g.txt" ] && [ ! -e "$T/marker" ] || gpass=0
  rm -f "$T/marker"
done
if [ "$gpass" -eq 1 ]; then ok '15g substitution and braced variable refused before execution'
else bad '15g substitution and braced variable refused before execution'; fi

accepted="printf 'a PASS\n' | grep -c ' PASS\$'"
printf '%s\n' "$accepted" > "$ecmd"
exact_run "$E" "$eh" "$T/15h.txt"
if [ "$erc" -eq 0 ] && grep -Fxq "\$ $accepted" "$T/15h.txt" && grep -Fxq 'exit=0' "$T/15h.txt"; then
  ok '15h dollar before quote accepted literally'
else bad '15h dollar before quote accepted literally'; fi

printf 'preserve me\n' > "$T/15i.txt"
preserved=$(sha256sum "$T/15i.txt")
exact_run "$E" "$eh" "$T/15i.txt"
if [ "$erc" -eq 2 ] && [ "$(sha256sum "$T/15i.txt")" = "$preserved" ]; then
  ok '15i existing output refused unchanged'
else bad '15i existing output refused unchanged'; fi

mkdir "$E/subdir"
exact_run "$E/subdir" "$eh" "$T/15j.txt"
if [ "$erc" -eq 2 ] && [ ! -e "$T/15j.txt" ]; then ok '15j non-top workdir refused'
else bad '15j non-top workdir refused'; fi
rmdir "$E/subdir"

printf '%s\n' '# note' '' '   ' "printf 'one\n'" > "$ecmd"
exact_run "$E" "$eh" "$T/15k.txt"
if [ "$erc" -eq 0 ] && [ "$(tail -n 1 "$T/15k.txt")" = "CAPTURE OK head=${eh:0:12} commands=1 nonzero=0" ] &&
   ! grep -q '# note' "$T/15k.txt" && [ "$(grep -c '^\$ ' "$T/15k.txt")" -eq 1 ]; then
  ok '15k comments and blanks skipped without echo'
else bad '15k comments and blanks skipped without echo'; fi

exact_run "$E" "${eh:0:39}" "$T/15l.txt"
if [ "$erc" -eq 2 ] && [ ! -e "$T/15l.txt" ]; then ok '15l malformed expected head refused'
else bad '15l malformed expected head refused'; fi

ecmd="$T"
exact_run "$E" "$eh" "$T/15m.txt"
if [ "$erc" -eq 2 ] && [ ! -e "$T/15m.txt" ]; then ok '15m directory commands-file refused'
else bad '15m directory commands-file refused'; fi

ecmd="$T/exact-commands.txt"
accepted="printf 'a\n' | grep -c 'a\$\|b\$'"
printf '%s\n' "$accepted" > "$ecmd"
exact_run "$E" "$eh" "$T/15n.txt"
if [ "$erc" -eq 0 ] &&
   [ "$(tail -n 1 "$T/15n.txt")" = "CAPTURE OK head=${eh:0:12} commands=1 nonzero=0" ] &&
   grep -Fxq "\$ $accepted" "$T/15n.txt" && grep -Fxq 'exit=0' "$T/15n.txt"; then
  ok '15n dollar before backslash accepted literally'
else bad '15n dollar before backslash accepted literally'; fi

printf 'ignored-exact.txt\n' > "$E/.gitignore"
git -C "$E" add .gitignore
git -C "$E" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qm 'ignore exact fixture'
eh=$(git -C "$E" rev-parse HEAD)
printf 'ignored\n' > "$E/ignored-exact.txt"
printf '%s\n' "printf 'harmless\n'" > "$ecmd"
exact_run "$E" "$eh" "$T/15o-dirty.txt"
opass=1
[ "$erc" -eq 1 ] && tail -n 1 "$T/15o-dirty.txt" | grep -q 'ignored_clean_before=1' || opass=0
rm "$E/ignored-exact.txt"
exact_run "$E" "$eh" "$T/15o-clean.txt"
if [ "$opass" -eq 1 ] && [ "$erc" -eq 0 ] &&
   [ "$(tail -n 1 "$T/15o-clean.txt")" = "CAPTURE OK head=${eh:0:12} commands=1 nonzero=0" ]; then
  ok '15o ignored file counted and removal restores clean capture'
else bad '15o ignored file counted and removal restores clean capture'; fi

printf '%s\n' "printf 'garbage' > '$E/.git/index'" > "$ecmd"
exact_run "$E" "$eh" "$T/15p.txt"
ppass=1
if [ "$erc" -ne 1 ] ||
   ! tail -n 1 "$T/15p.txt" | grep -Eq 'status_exit_after=[1-9][0-9]*($|;)' ||
   tail -n 1 "$T/15p.txt" | grep -q 'status_exit_before=' ||
   ! grep -Eq "^after head=$eh ignored_clean=[0-9]+ status_exit=[1-9][0-9]*$" "$T/15p.txt"; then
  ppass=0
fi
rm "$E/.git/index"
git -C "$E" reset -q || ppass=0
restored_status=$(git -C "$E" status --porcelain --untracked-files=all --ignored) || ppass=0
if [ "$ppass" -eq 1 ] && [ -z "$restored_status" ]; then
  ok '15p failed after status recorded separately and fixture restored'
else bad '15p failed after status recorded separately and fixture restored'; fi

printf '%s\n' 'false' "printf 'after\n'" > "$ecmd"
exact_run "$E" "$eh" "$T/15q.txt"
if [ "$erc" -eq 0 ] &&
   [ "$(tail -n 1 "$T/15q.txt")" = "CAPTURE OK head=${eh:0:12} commands=2 nonzero=1" ] &&
   [ "$(grep '^exit=' "$T/15q.txt")" = $'exit=1\nexit=0' ] &&
   grep -Fxq 'after' "$T/15q.txt" &&
   [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '15q every line runs after nonzero evidence'
else bad '15q every line runs after nonzero evidence'; fi

printf '%s\n' "printf 'ran\n'" > "$ecmd"
exact_run "$E" "$wrong" "$T/15r.txt"
if [ "$erc" -eq 1 ] && tail -n 1 "$T/15r.txt" | grep -q '^CAPTURE FAIL .*head_before=' &&
   grep -Fxq "\$ printf 'ran\n'" "$T/15r.txt" &&
   grep -Fxq 'ran' "$T/15r.txt" && grep -Fxq 'exit=0' "$T/15r.txt" &&
   [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '15r commands run despite failed before condition'
else bad '15r commands run despite failed before condition'; fi

spass=1
for expansion in '$home' '$_x'; do
  printf '%s\n' "touch '$T/15s-marker'" "echo $expansion" > "$ecmd"
  exact_run "$E" "$eh" "$T/15s-$expansion.txt"
  [ "$erc" -eq 2 ] && [ ! -e "$T/15s-$expansion.txt" ] && [ ! -e "$T/15s-marker" ] || spass=0
  rm -f "$T/15s-marker"
done
if [ "$spass" -eq 1 ] && [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '15s lowercase and underscore variables refused before execution'
else bad '15s lowercase and underscore variables refused before execution'; fi

printf '%s\n' 'printf x' > "$ecmd"
exact_run "$E" "$eh" "$T/15t.txt"
if [ "$erc" -eq 0 ] && [ "$(grep -A 1 -x 'x' "$T/15t.txt")" = $'x\nexit=0' ] &&
   [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '15t separator puts exit on its own line'
else bad '15t separator puts exit on its own line'; fi

printf '%s\n' "env | grep -c '^LC_ALL=C\$'" > "$ecmd"
exact_run "$E" "$eh" "$T/15u.txt"
if [ "$erc" -eq 0 ] && grep -Fxq '1' "$T/15u.txt" && grep -Fxq 'exit=0' "$T/15u.txt" &&
   [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '15u commands inherit LC_ALL=C'
else bad '15u commands inherit LC_ALL=C'; fi

untracked_dir=$(mktemp -d "$E/untracked.XXXXXX")
printf 'one\n' > "$untracked_dir/one"
printf 'two\n' > "$untracked_dir/two"
printf '%s\n' "printf 'harmless\n'" > "$ecmd"
exact_run "$E" "$eh" "$T/15v.txt"
vpass=1
[ "$erc" -eq 1 ] && tail -n 1 "$T/15v.txt" | grep -Eq 'ignored_clean_before=2($|;)' || vpass=0
rm -rf "$untracked_dir"
if [ "$vpass" -eq 1 ] && [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '15v untracked directory files counted individually'
else bad '15v untracked directory files counted individually'; fi

printf '%s\n' "type -t fail state || printf 'none\n'" > "$ecmd"
exact_run "$E" "$eh" "$T/15w-functions.txt"
wpass=1
[ "$erc" -eq 0 ] && grep -Fxq 'none' "$T/15w-functions.txt" &&
  ! grep -Fxq 'function' "$T/15w-functions.txt" || wpass=0
printf '%s\n' "shift && printf 'args\n' || printf 'none\n'" > "$ecmd"
exact_run "$E" "$eh" "$T/15w-arguments.txt"
if [ "$wpass" -eq 1 ] && [ "$erc" -eq 0 ] && grep -Fxq 'none' "$T/15w-arguments.txt" &&
   ! grep -Fxq 'args' "$T/15w-arguments.txt" &&
   [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '15w script functions and positional arguments unavailable'
else bad '15w script functions and positional arguments unavailable'; fi

printf '%s\n' "touch '$T/15x-marker'" 'echo `date`' > "$ecmd"
exact_run "$E" "$eh" "$T/15x.txt"
xpass=1
[ "$erc" -eq 2 ] && [ ! -e "$T/15x.txt" ] && [ ! -e "$T/15x-marker" ] || xpass=0
rm -f "$T/15x-marker"
if [ "$xpass" -eq 1 ] && [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '15x backtick substitution refused before execution'
else bad '15x backtick substitution refused before execution'; fi

printf '%s\n' "{ sleep 1; printf 'late\n'; } &" > "$ecmd"
exact_run "$E" "$eh" "$T/15y.txt"
if [ "$erc" -eq 0 ] &&
   [ "$(tail -n 1 "$T/15y.txt")" = "CAPTURE OK head=${eh:0:12} commands=1 nonzero=0" ] &&
   [ "$(grep -A 2 -x 'late' "$T/15y.txt")" = "$(printf 'late\nexit=0\nafter head=%s ignored_clean=0 status_exit=0' "$eh")" ] &&
   [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '15y background child output precedes exit and after state'
else bad '15y background child output precedes exit and after state'; fi

printf '%s\n' "git -C '$E' -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -q --allow-empty -m 15z" > "$ecmd"
exact_run "$E" "$eh" "$T/15z.txt"
zpass=1
zhead=$(git -C "$E" rev-parse HEAD) || zpass=0
[ "$erc" -eq 1 ] && [ -f "$T/15z.txt" ] &&
  [ "$(tail -n 1 "$T/15z.txt")" = "CAPTURE FAIL head_after=${zhead:0:12} expected=${eh:0:12}" ] &&
  grep -Fxq "before head=$eh ignored_clean=0 status_exit=0" "$T/15z.txt" &&
  grep -Fxq "after head=$zhead ignored_clean=0 status_exit=0" "$T/15z.txt" &&
  [ "$zhead" != "$eh" ] && grep -Fxq 'exit=0' "$T/15z.txt" || zpass=0
git -C "$E" reset -q --hard "$eh" || zpass=0
restored_head=$(git -C "$E" rev-parse HEAD) || zpass=0
restored_status=$(git -C "$E" status --porcelain --untracked-files=all --ignored) || zpass=0
if [ "$zpass" -eq 1 ] && [ "$restored_head" = "$eh" ] && [ -z "$restored_status" ]; then
  ok '15z command that moves HEAD fails the after-head rule'
else bad '15z command that moves HEAD fails the after-head rule'; tail -n 12 "$T/15z.txt" | sed 's/^/  15z: /'; fi

apass=1
for expansion in '$?' '$$' '$!' '$#' '$-' '$0' '$9' '$@' '$*' '$[1+1]'; do
  printf '%s\n' "touch '$T/16a-marker'" "echo $expansion" > "$ecmd"
  exact_run "$E" "$eh" "$T/16a.txt"
  [ "$erc" -eq 2 ] && [ ! -e "$T/16a.txt" ] && [ ! -e "$T/16a-marker" ] &&
    grep -Fq 'special parameter' "$T/exact-stderr.txt" || apass=0
  rm -f "$T/16a-marker"
done
if [ "$apass" -eq 1 ] && [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '16a special parameters and $[ refused before execution'
else bad '16a special parameters and $[ refused before execution'; fi

accepted="printf 'a PASS\n' | grep -c \"PASS\$\""
printf '%s\n' "$accepted" > "$ecmd"
exact_run "$E" "$eh" "$T/16b.txt"
if [ "$erc" -eq 0 ] && [ "$(tail -n 1 "$T/16b.txt")" = "CAPTURE OK head=${eh:0:12} commands=1 nonzero=0" ] &&
   grep -Fxq "\$ $accepted" "$T/16b.txt" && grep -Fxq '1' "$T/16b.txt" && grep -Fxq 'exit=0' "$T/16b.txt"; then
  ok '16b dollar before double quote accepted literally'
else bad '16b dollar before double quote accepted literally'; fi

printf '%s\n' "printf '%s\n' *.txt" > "$ecmd"
exact_run "$E" "$eh" "$T/16c.txt"
if [ "$erc" -eq 0 ] && [ "$(tail -n 1 "$T/16c.txt")" = "CAPTURE OK head=${eh:0:12} commands=1 nonzero=0" ] &&
   grep -Fxq '*.txt' "$T/16c.txt" && ! grep -Fxq 'tracked.txt' "$T/16c.txt" && grep -Fxq 'exit=0' "$T/16c.txt" &&
   [ ! -s "$T/exact-stderr.txt" ]; then
  ok '16c unquoted glob stays literal'
else bad '16c unquoted glob stays literal'; fi

accepted="printf 'ab\n' | grep -Ec 'a[a-z]*b?'"
printf '%s\n' "$accepted" "printf 'PASS\n' | grep -c '^PASS'" > "$ecmd"
exact_run "$E" "$eh" "$T/16d.txt"
if [ "$erc" -eq 0 ] && [ "$(tail -n 1 "$T/16d.txt")" = "CAPTURE OK head=${eh:0:12} commands=2 nonzero=0" ] &&
   grep -Fxq "\$ $accepted" "$T/16d.txt" && [ "$(grep -c '^1$' "$T/16d.txt")" -eq 2 ] &&
   [ "$(grep -c '^exit=0$' "$T/16d.txt")" -eq 2 ]; then
  ok '16d quoted regex with glob characters accepted'
else bad '16d quoted regex with glob characters accepted'; fi

epass=1
# An empty temporary HOME: a regressed screen must not touch the caller's home.
mkdir "$T/16e-home"
for form in 'echo ~' 'echo ~/x' 'echo ~nobody' 'X=~/x' 'X=/a:~/b' 'cat >~/x' 'true; ~/x' 'true | ~/x' \
  'true;~/x' 'true|~/x' 'true&&~/x' '(~/x)' 'cat <~/x' 'a=(~/x)' 'case x in x)~/x;; esac'; do
  printf '%s\n' "touch '$T/16e-marker'" "$form" > "$ecmd"
  HOME="$T/16e-home" exact_run "$E" "$eh" "$T/16e.txt"
  [ "$erc" -eq 2 ] && [ ! -e "$T/16e.txt" ] && [ ! -e "$T/16e-marker" ] &&
    grep -Fq 'tilde expansion' "$T/exact-stderr.txt" || epass=0
  rm -f "$T/16e-marker"
done
if [ "$epass" -eq 1 ] && [ -z "$(ls -A "$T/16e-home")" ] &&
   [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '16e word-initial and assignment tilde refused before execution'
else bad '16e word-initial and assignment tilde refused before execution'; fi

printf '%s\n' "git -C '$E' rev-parse HEAD~0" "printf '%s\n' 'a~b' '~'" "printf 'x~\n' | sed -n 's/~/y/p'" > "$ecmd"
exact_run "$E" "$eh" "$T/16f.txt"
if [ "$erc" -eq 0 ] && [ "$(tail -n 1 "$T/16f.txt")" = "CAPTURE OK head=${eh:0:12} commands=3 nonzero=0" ] &&
   grep -Fxq "$eh" "$T/16f.txt" && grep -Fxq 'a~b' "$T/16f.txt" && grep -Fxq '~' "$T/16f.txt" &&
   grep -Fxq 'xy' "$T/16f.txt" && [ "$(grep -c '^exit=0$' "$T/16f.txt")" -eq 3 ]; then
  ok '16f tilde inside a word, quoted or in a revision accepted'
else bad '16f tilde inside a word, quoted or in a revision accepted'; fi

printf '%s\n' "{ sleep 1; printf 'late\n' > '$T/16g-late'; } & exit 0" > "$ecmd"
exact_run "$E" "$eh" "$T/16g.txt"
gpass2=1
[ "$erc" -eq 1 ] && [ -f "$T/16g.txt" ] &&
  [ "$(tail -n 1 "$T/16g.txt")" = "CAPTURE FAIL background_jobs=1" ] &&
  [ "$(grep -A 1 -x 'exit=0' "$T/16g.txt")" = $'exit=0\nbackground_job=terminated' ] &&
  grep -Fxq "after head=$eh ignored_clean=0 status_exit=0" "$T/16g.txt" || gpass2=0
ghash=$(sha256sum "$T/16g.txt"); sleep 1.5
[ "$ghash" = "$(sha256sum "$T/16g.txt")" ] && [ ! -e "$T/16g-late" ] || gpass2=0
if [ "$gpass2" -eq 1 ] && [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '16g job left behind by exit is terminated and fails the capture'
else bad '16g job left behind by exit is terminated and fails the capture'; fi

printf '%s\n' "{ sleep 1; touch '$E/16h-late'; } & exec true" "set -e; { sleep 1; touch '$E/16h-errexit'; } & false" > "$ecmd"
exact_run "$E" "$eh" "$T/16h.txt"
hpass=1
[ "$erc" -eq 1 ] && [ "$(tail -n 1 "$T/16h.txt")" = "CAPTURE FAIL background_jobs=2" ] &&
  [ "$(grep '^exit=' "$T/16h.txt")" = $'exit=0\nexit=1' ] &&
  [ "$(grep -c '^background_job=terminated$' "$T/16h.txt")" -eq 2 ] &&
  grep -Fxq "after head=$eh ignored_clean=0 status_exit=0" "$T/16h.txt" || hpass=0
sleep 1.5
if [ "$hpass" -eq 1 ] && [ ! -e "$E/16h-late" ] && [ ! -e "$E/16h-errexit" ] &&
   [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '16h exec and errexit after & cannot dirty the workdir after the capture'
else bad '16h exec and errexit after & cannot dirty the workdir after the capture'; fi
rm -f "$E/16h-late" "$E/16h-errexit"

printf '%s\n' "nohup sleep 3 > '$T/16i-nohup.out' 2>&1 & disown" > "$ecmd"
exact_run "$E" "$eh" "$T/16i.txt"
if [ "$erc" -eq 1 ] && [ "$(tail -n 1 "$T/16i.txt")" = "CAPTURE FAIL background_jobs=1" ] &&
   grep -Fxq 'exit=0' "$T/16i.txt" && grep -Fxq 'background_job=terminated' "$T/16i.txt" &&
   [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '16i nohup and disown do not escape the process group'
else bad '16i nohup and disown do not escape the process group'; fi

printf '%s\n' "{ sleep 1; printf 'late\n'; } &" "printf 'next\n'" > "$ecmd"
exact_run "$E" "$eh" "$T/16j.txt"
if [ "$erc" -eq 0 ] && [ "$(tail -n 1 "$T/16j.txt")" = "CAPTURE OK head=${eh:0:12} commands=2 nonzero=0" ] &&
   ! grep -q 'background_job' "$T/16j.txt" && [ ! -s "$T/exact-stderr.txt" ] &&
   [ "$(grep -A 1 -x 'late' "$T/16j.txt")" = $'late\nexit=0' ] &&
   [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '16j a job reaped by the line itself leaves no note or notice'
else bad '16j a job reaped by the line itself leaves no note or notice'; fi

printf '%s\n' "printf '%s\n' {~,x} {x,~/d}" > "$ecmd"
exact_run "$E" "$eh" "$T/16k.txt"
if [ "$erc" -eq 0 ] && [ "$(tail -n 1 "$T/16k.txt")" = "CAPTURE OK head=${eh:0:12} commands=1 nonzero=0" ] &&
   grep -Fxq '{~,x}' "$T/16k.txt" && grep -Fxq '{x,~/d}' "$T/16k.txt"; then
  ok '16k brace expansion disabled, so a brace-generated tilde stays literal'
else bad '16k brace expansion disabled, so a brace-generated tilde stays literal'; fi

printf '%s\n' "{ trap 'printf late; exit 0' TERM; while :; do sleep 0.05; done; } & sleep 0.2; exit 0" > "$ecmd"
exact_run "$E" "$eh" "$T/16l.txt"
if [ "$erc" -eq 1 ] && [ "$(tail -n 1 "$T/16l.txt")" = "CAPTURE FAIL background_jobs=1" ] &&
   [ "$(grep -A 2 -Fx 'late' "$T/16l.txt")" = $'late\nexit=0\nbackground_job=terminated' ]; then
  ok '16l straggler output lands before the exit line and the note follows it'
else bad '16l straggler output lands before the exit line and the note follows it'; fi

printf '%s\n' "trap '' TERM; sleep 3; touch '$T/16m-late'" > "$ecmd"
merc=0
"$EXC" "$E" "$eh" "$ecmd" "$T/16m.txt" > "$T/exact-stdout.txt" 2> "$T/exact-stderr.txt" & mpid=$!
sleep 0.5; kill -TERM "$mpid"; wait "$mpid" || merc=$?
sleep 3.5
if [ "$merc" -eq 2 ] && [ ! -e "$T/16m.txt" ] && [ ! -e "$T/16m-late" ] &&
   [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '16m interrupted capture stops a TERM-ignoring line group'
else bad '16m interrupted capture stops a TERM-ignoring line group'; fi

# 16n: a caller's exported pid is never signalled. The header write fails (file-size limit 0, SIGXFSZ
# ignored), so fail() runs after stop_group exists; the sentinel group must survive.
set -m
sleep 30 &
npid=$!
set +m
printf '%s\n' 'true' > "$ecmd"
nerc=0
( trap '' XFSZ; ulimit -f 0; export pid="$npid"
  exec "$EXC" "$E" "$eh" "$ecmd" "$T/16n.txt" ) > /dev/null 2>&1 || nerc=$?
if [ "$nerc" -eq 2 ] && [ ! -e "$T/16n.txt" ] && kill -0 -- "-$npid" 2>/dev/null &&
   [ -z "$(git -C "$E" status --porcelain --untracked-files=all --ignored)" ]; then
  ok '16n an inherited pid is never signalled'
else bad '16n an inherited pid is never signalled'; fi
kill -- "-$npid" 2>/dev/null
wait "$npid" 2>/dev/null

# 17: compare the named-parent diff to a frozen patch without altering the worktree.
TB="$HERE/tested_bytes.sh"
patch="$T/frozen.patch"
tb_run() {
  tb_rc=0
  "$TB" "$@" > "$T/tb.out" 2> "$T/tb.err" || tb_rc=$?
}
# Compare every stdout byte, including the final newline.
tb_line() {
  local rc=$1 verdict=$2 staged=$3 unstaged=$4 untracked=$5 parent=$6
  [ "$tb_rc" -eq "$rc" ] && [ ! -s "$T/tb.err" ] &&
    printf 'TESTED-BYTES %s frozen=%s staged=%s unstaged=%s untracked=%s parent=%s\n' \
      "$verdict" "$frozen" "$staged" "$unstaged" "$untracked" "$parent" | cmp -s - "$T/tb.out"
}
tb_error() {
  tb_run "$@"
  [ "$tb_rc" -eq 2 ] && [ ! -s "$T/tb.out" ] &&
    [ "$(wc -l < "$T/tb.err")" -eq 1 ] && grep -Eq '^ERROR .+$' "$T/tb.err"
}
printf 'stage me\n' > "$E/tracked.txt"
git -C "$E" add tracked.txt
git -C "$E" diff --cached --binary "$eh" > "$patch"
frozen=$(sha256sum < "$patch" | cut -d' ' -f1)
tb_run "$E" "$eh" "$patch"
tb_line 0 match "$frozen" 0 0 "$eh" && ok '17a frozen staged edit' || bad '17a frozen staged edit'

printf 'stage more\n' >> "$E/tracked.txt"
git -C "$E" add tracked.txt
edited=$(git -C "$E" diff --cached --binary "$eh" | sha256sum | cut -d' ' -f1)
tb_run "$E" "$eh" "$patch"
[ "$edited" != "$frozen" ] && tb_line 1 mismatch "$edited" 0 0 "$eh" &&
  ok '17b further staged edit' || bad '17b further staged edit'

printf 'stage me\n' > "$E/tracked.txt"
git -C "$E" add tracked.txt
printf 'unstaged\n' >> "$E/tracked.txt"
size=$(git -C "$E" diff --binary | wc -c)
tb_run "$E" "$eh" "$patch"
[ "$size" -gt 0 ] && tb_line 1 mismatch "$frozen" "$size" 0 "$eh" &&
  ok '17c exact unstaged diff size' || bad '17c exact unstaged diff size'

git -C "$E" restore --worktree -- tracked.txt
touch "$E/untracked" "$E/ignored-exact.txt"
tb_run "$E" "$eh" "$patch"
if tb_line 1 mismatch "$frozen" 0 1 "$eh" && rm "$E/untracked" &&
   tb_run "$E" "$eh" "$patch" && tb_line 0 match "$frozen" 0 0 "$eh"; then
  ok '17d untracked counted and ignored omitted'
else bad '17d untracked counted and ignored omitted'; fi

printf '\0binary\377\n' > "$E/blob"
git -C "$E" add blob
git -C "$E" diff --cached --binary "$eh" > "$patch"
frozen=$(sha256sum < "$patch" | cut -d' ' -f1)
tb_run "$E" "$eh" "$patch"
grep -Fxq 'GIT binary patch' "$patch" && tb_line 0 match "$frozen" 0 0 "$eh" &&
  ok '17e frozen binary patch' || bad '17e frozen binary patch'

second="$T/second worktree"
if git -C "$E" worktree add -q --detach "$second" "$eh" &&
   git -C "$second" apply --index --binary "$patch" &&
   tb_run "$second" "$eh" "$patch" && tb_line 0 match "$frozen" 0 0 "$eh" &&
   git -C "$second" diff --cached --binary "$eh" | cmp -s - "$patch"; then
  ok '17f second worktree reproduces frozen bytes'
else bad '17f second worktree reproduces frozen bytes'; fi

other=$(git -C "$E" rev-parse "$eh^")
other_hash=$(git -C "$E" diff --cached --binary "$other" | sha256sum | cut -d' ' -f1)
tb_run "$E" "$other" "$patch"
if [ "$other_hash" != "$frozen" ] && tb_line 1 mismatch "$other_hash" 0 0 "$other" &&
   tb_error "$E" "${eh:0:39}" "$patch" && tb_error "$E" "$wrong" "$patch"; then
  ok '17g different, malformed and unknown parents'
else bad '17g different, malformed and unknown parents'; fi

mkdir "$E/subdir" "$T/nonrepo"
if tb_error "$E/subdir" "$eh" "$patch" && tb_error "$T/nonrepo" "$eh" "$patch" &&
   tb_error "$E" "$eh" "$T/missing.patch" && tb_error "$E" "$eh" "$T/nonrepo"; then
  ok '17h invalid worktree and patch inputs'
else bad '17h invalid worktree and patch inputs'; fi

# Make the stat cache stale so an index refresh would be observable.
touch -m -d '2001-01-01 UTC' "$E/tracked.txt"
tb_status() { git --no-optional-locks -C "$E" status --porcelain --untracked-files=all --ignored; }
if sha256sum "$E/.git/index" > "$T/index.before" && tb_status > "$T/status.before" &&
   tb_run "$E" "$eh" "$patch" && tb_line 0 match "$frozen" 0 0 "$eh" &&
   sha256sum "$E/.git/index" | cmp -s - "$T/index.before" &&
   tb_status | cmp -s - "$T/status.before"; then
  ok '17i index hash and porcelain status unchanged'
else bad '17i index hash and porcelain status unchanged'; fi

tb_run "$second" "$eh" "$patch"
tb_line 0 match "$frozen" 0 0 "$eh" && ok '17j spaced worktree exact line' || bad '17j spaced worktree exact line'

export TB_TEXTCONV_MARKER="$T/textconv.called"
printf 'tracked.txt diff=tb-marker\n' > "$E/.gitattributes"
git -C "$E" add .gitattributes
if git -C "$E" config --local diff.tb-marker.textconv 'touch "$TB_TEXTCONV_MARKER" && cat' &&
   git -C "$E" diff --cached --binary --no-ext-diff --no-textconv --no-color "$eh" > "$patch" &&
   frozen=$(sha256sum < "$patch" | cut -d' ' -f1) &&
   tb_run "$E" "$eh" "$patch" && tb_line 0 match "$frozen" 0 0 "$eh" &&
   [ ! -e "$TB_TEXTCONV_MARKER" ]; then
  ok '17k textconv bypassed for frozen and measured bytes'
else bad '17k textconv bypassed for frozen and measured bytes'; fi

sed 's/^# capture.sh v3 /# capture.sh v2 /' "$OUT/c1pre_repoA.txt" > "$OUT/old.txt"
check_compare "18 captures of two formats are refused" 2 "$OUT/old.txt" "$OUT/c1pre_repoA.txt"
grep -q '^ERROR capture formats differ (v2, v3)' "$T/compare.txt" && ok "18 both formats are named" || bad "18 formats not named"
[ "$(sha256sum < "$CAP" | cut -d' ' -f1)" = "$(cut -d' ' -f1 "$HERE/capture.sha256")" ] && ok "19 capture.sha256 is the pin of this capture.sh" || bad "19 capture.sha256 is stale"
echo "capture.sh sha256=$(sha256sum "$CAP" | cut -d' ' -f1)"
echo "exact_capture.sh sha256=$(sha256sum "$EXC" | cut -d' ' -f1)"
echo "tested_bytes.sh sha256=$(sha256sum "$TB" | cut -d' ' -f1)"
if [ $fail -eq 0 ]; then echo "ALL GREEN"; else echo "CORPUS RED"; fi
exit $fail
