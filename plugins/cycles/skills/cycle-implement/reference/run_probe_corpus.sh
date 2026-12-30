#!/usr/bin/env bash
# Self-contained ownership and deletion-safety corpus for reset_probes.sh.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RESET="$HERE/reset_probes.sh"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0
ok() { echo "PASS  $1"; }
bad() { echo "FAIL  $1"; fail=1; }
expect_fail() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then bad "$name: unexpectedly passed"; else ok "$name: rejected"; fi; }

SCRATCH="$T/scratch"; mkdir "$SCRATCH"; mkdir "$SCRATCH/unrelated"; printf 'keep\n' > "$SCRATCH/unrelated/marker"
"$RESET" "$SCRATCH" >/dev/null || bad "1 first clean reset"
[ -s "$SCRATCH/implementation-cycle/writeprobe/PROBE_IDENTITY" ] && [ -s "$SCRATCH/implementation-cycle/writeprobe2/PROBE_IDENTITY" ] && ok "1 first clean reset" || bad "1 probes missing"
printf 'mutated notes\n' > "$SCRATCH/implementation-cycle/writeprobe/notes.txt"
"$RESET" "$SCRATCH" >/dev/null && grep -qx 'probe notes line 1' "$SCRATCH/implementation-cycle/writeprobe/notes.txt" && ok "2 valid owned probes reset again" || bad "2 second clean reset"
[ "$(cat "$SCRATCH/unrelated/marker")" = keep ] && ok "3 unrelated directory untouched" || bad "3 unrelated directory changed"

# A bad second identity must be rejected before the valid first target is changed.
printf 'preserve on failed preflight\n' > "$SCRATCH/implementation-cycle/writeprobe/notes.txt"
printf 'wrong sentinel\n' > "$SCRATCH/implementation-cycle/writeprobe2/PROBE_IDENTITY"
expect_fail "4 wrong sentinel" "$RESET" "$SCRATCH"
grep -qx 'preserve on failed preflight' "$SCRATCH/implementation-cycle/writeprobe/notes.txt" && ok "5 all-target preflight is atomic" || bad "5 first probe changed before rejection"
[ "$(cat "$SCRATCH/unrelated/marker")" = keep ] && ok "6 unrelated survives failed reset" || bad "6 unrelated directory changed"

REAL="$T/real-scratch"; mkdir "$REAL"; LINK="$T/scratch-link"; ln -s "$REAL" "$LINK"
expect_fail "7 symlink scratch target" "$RESET" "$LINK"

REAL_PARENT="$T/real-parent"; mkdir "$REAL_PARENT" "$REAL_PARENT/scratch"; LINK_PARENT="$T/link-parent"; ln -s "$REAL_PARENT" "$LINK_PARENT"
expect_fail "8 symlink ancestor" "$RESET" "$LINK_PARENT/scratch"

PROBE_LINK_SCRATCH="$T/probe-link-scratch"; mkdir "$PROBE_LINK_SCRATCH"; mkdir "$PROBE_LINK_SCRATCH/implementation-cycle"; TARGET="$T/external-target"; mkdir "$TARGET"; printf 'outside\n' > "$TARGET/marker"; ln -s "$TARGET" "$PROBE_LINK_SCRATCH/implementation-cycle/writeprobe"
expect_fail "9 symlink probe target" "$RESET" "$PROBE_LINK_SCRATCH"
[ "$(cat "$TARGET/marker")" = outside ] && ok "10 symlink target untouched" || bad "10 symlink target changed"

if [ $fail -eq 0 ]; then echo "ALL GREEN"; else echo "CORPUS RED"; fi
exit $fail
