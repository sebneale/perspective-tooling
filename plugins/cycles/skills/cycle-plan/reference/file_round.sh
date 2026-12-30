#!/usr/bin/env bash
# file_round.sh — assemble and atomically publish a verbatim review filing.
#
#   file_round.sh <audit path> <review file> <header file>
#
# audit = header + the delimiter line + the review bytes, byte-for-byte.
# Publishes via a same-filesystem hard link so a partial file is never
# visible at the destination and an existing destination is never
# overwritten. Prints "FILED <audit path> review_sha256=<sha>" (exit 0) or
# "FAIL <reason>" (exit 1). validate_review.py --mode filed parses only the
# bytes below the delimiter, so the header may carry metadata and rulings.
set -u
DELIM='--- verbatim second opinion below ---'
audit="${1:-}"; review="${2:-}"; header="${3:-}"
CP_SET=$(dirname -- "$review")
if [[ -f "$CP_SET/state.md" ]]; then
  CP_SET=$(realpath -e -- "$CP_SET") || { echo "FAIL cannot resolve review directory"; exit 1; }
  source "${BASH_SOURCE[0]%/*}/../../cycle-checkpoint/reference/checkpoint.sh"
  cp_guard || exit $?
fi
[ -n "$audit" ] && [ -s "$review" ] && [ -s "$header" ] || { echo "FAIL usage: file_round.sh <audit path> <review file> <header file> (inputs must be non-empty)"; exit 1; }
[ -e "$audit" ] && { echo "FAIL destination exists: $audit"; exit 1; }
[ -d "$(dirname "$audit")" ] || { echo "FAIL destination directory missing: $(dirname "$audit")"; exit 1; }
grep -qxF -- "$DELIM" "$header" && { echo "FAIL header contains the delimiter line"; exit 1; }
grep -qxF -- "$DELIM" "$review" && { echo "FAIL review contains the delimiter line"; exit 1; }
staging="$audit.staging"
[ -e "$staging" ] && { echo "FAIL leftover staging file: $staging (compare it, then remove it by hand)"; exit 1; }
want=$(sha256sum "$review" | cut -d' ' -f1)
{
  cat "$header"
  [ -n "$(tail -c1 "$header")" ] && printf '\n'
  printf '%s\n' "$DELIM"
  cat "$review"
} > "$staging" || { rm -f "$staging"; echo "FAIL assembly write"; exit 1; }
got=$(sed "1,/^${DELIM}\$/d" "$staging" | sha256sum | cut -d' ' -f1)
[ "$got" = "$want" ] || { rm -f "$staging"; echo "FAIL body hash $got != review $want"; exit 1; }
ln "$staging" "$audit" || { rm -f "$staging"; echo "FAIL publish: hard link refused (destination appeared?)"; exit 1; }
rm -f "$staging"
got2=$(sed "1,/^${DELIM}\$/d" "$audit" | sha256sum | cut -d' ' -f1)
[ "$got2" = "$want" ] || { echo "FAIL post-publish hash mismatch on $audit"; exit 1; }
if [[ -f "$CP_SET/state.md" ]]; then chmod 0444 -- "$header" "$review" && cp_beat || { echo "FAIL marking filed inputs"; exit 1; }; fi
echo "FILED $audit review_sha256=$want"
