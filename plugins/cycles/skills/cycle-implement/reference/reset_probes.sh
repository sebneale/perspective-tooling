#!/usr/bin/env bash
# reset_probes.sh — recreate cycle-implement probe repositories below an
# explicitly supplied, canonical scratch root. Both targets are validated before
# either is changed. Existing nonempty targets must carry the original v1 probe
# identity with exactly the expected skeleton entries.
set -euo pipefail

[ $# -eq 1 ] || { echo "usage: reset_probes.sh <canonical-absolute-scratch-root>" >&2; exit 2; }
SCRATCH="$1"
[[ "$SCRATCH" = /* ]] && [ "$SCRATCH" != / ] || { echo "unsafe scratch root: $SCRATCH" >&2; exit 2; }

reject_symlink_components() {
  local path="$1" rest="${1#/}" cur="" part
  IFS='/' read -r -a parts <<< "$rest"
  for part in "${parts[@]}"; do
    [ -n "$part" ] || continue
    cur="$cur/$part"
    [ ! -L "$cur" ] || { echo "symlink path component refused: $cur" >&2; return 2; }
  done
}

reject_symlink_components "$SCRATCH" || exit 2
[ -d "$SCRATCH" ] || { echo "scratch root must be an existing directory: $SCRATCH" >&2; exit 2; }
CANON=$(realpath -e -- "$SCRATCH")
[ "$CANON" = "$SCRATCH" ] || { echo "scratch root is not canonical: $SCRATCH" >&2; exit 2; }

CYCLE="$SCRATCH/implementation-cycle"
P1="$CYCLE/writeprobe"
P2="$CYCLE/writeprobe2"
GITC=(-c user.name=implementation-cycle -c user.email=implementation-cycle@localhost -c commit.gpgsign=false)

original_identity() {
  case "$1" in
    writeprobe)
      printf '%s\n' \
        'probe: writeprobe' \
        'skill-version: 1' \
        'sha256 d7d71a7189cf7613e575fb302af37136a07230acd26f439cf191251c0f0def0b  .gitignore' \
        'sha256 7cf5245bfa763bdb940758164a3e33917ce0458af3c39b9195c7a96bca7fe78b  notes.txt' \
        'sha256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  probepkg/__init__.py' \
        'sha256 e834b39277d1e9bccc1ac876ae11d9ea560b572a4de40f9d43d2a3c0e2863d5a  tests/test_probe.py' \
        'sha256 fdd7f20c097da11c6df118e65d743f787bf7e591fefb8b0a7a5c9350ea752b0b  untouched.txt' ;;
    writeprobe2)
      printf '%s\n' \
        'probe: writeprobe2' \
        'skill-version: 1' \
        'sha256 c4773ecb2e5157729c29e39674f58b212ece4490ccd15ddb0e6ee34684fbad9b  README.txt' ;;
    *) return 2 ;;
  esac
}

validate_identity() {
  local dir="$1" probe="$2"
  if [ ! -e "$dir" ] && [ ! -L "$dir" ]; then return 0; fi
  [ ! -L "$dir" ] && [ -d "$dir" ] || { echo "probe target is not a real directory: $dir" >&2; return 2; }
  [ -z "$(find "$dir" -mindepth 1 -print -quit)" ] && return 0
  local identity="$dir/PROBE_IDENTITY"
  [ -f "$identity" ] && [ ! -L "$identity" ] || { echo "nonempty probe lacks a regular PROBE_IDENTITY: $dir" >&2; return 2; }
  cmp -s "$identity" <(original_identity "$probe") || { echo "invalid original PROBE_IDENTITY: $dir" >&2; return 2; }
}

# Complete preflight: no mkdir, deletion, or repository write occurs above it.
reject_symlink_components "$CYCLE" || exit 2
if [ -e "$CYCLE" ]; then
  [ -d "$CYCLE" ] && [ ! -L "$CYCLE" ] || { echo "cycle path is not a real directory: $CYCLE" >&2; exit 2; }
fi
validate_identity "$P1" writeprobe || exit 2
validate_identity "$P2" writeprobe2 || exit 2

wipe() {
  case "$1" in "$P1"|"$P2") ;; *) echo "refusing to wipe $1" >&2; exit 2;; esac
  mkdir -p "$1"
  find "$1" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
  git -C "$1" init -q
}
identity() {
  local n="$1"; shift
  { printf 'probe: %s\nskill-version: 1\n' "$n"
    for f in "$@"; do printf 'sha256 %s  %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "$f"; done
  } > PROBE_IDENTITY
}

mkdir -p "$CYCLE"
wipe "$P1"; cd "$P1"
printf 'ignored/\n' > .gitignore
printf 'probe notes line 1\n' > notes.txt
printf 'do not touch this file\n' > untouched.txt
mkdir -p probepkg tests ignored; : > probepkg/__init__.py
cat > tests/test_probe.py <<'PY'
import unittest

import probepkg


class TestProbe(unittest.TestCase):
    def test_import(self):
        self.assertIsNotNone(probepkg)


if __name__ == "__main__":
    unittest.main()
PY
printf 'ignored seed content\n' > ignored/seed.txt
identity writeprobe .gitignore notes.txt probepkg/__init__.py tests/test_probe.py untouched.txt
git add -A && git "${GITC[@]}" commit -qm 'writeprobe skeleton v1 (reset_probes.sh)'
echo "writeprobe HEAD $(git rev-parse HEAD)"

wipe "$P2"; cd "$P2"
printf 'writeprobe2 fixture repo\n' > README.txt
identity writeprobe2 README.txt
git add -A && git "${GITC[@]}" commit -qm 'writeprobe2 skeleton v1 (reset_probes.sh)'
echo "writeprobe2 HEAD $(git rev-parse HEAD)"
