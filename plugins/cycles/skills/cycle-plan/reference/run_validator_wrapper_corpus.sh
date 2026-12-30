#!/usr/bin/env bash
# validate_review.sh corpus: the wrapper must hand the profile's Python the validator beside it,
# every argument unchanged, and return its output and exit code. Synthetic reviews under the temp
# dir only; no model calls or network. run_validator_corpus.sh covers the validator's own rules.
set -euo pipefail
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
PY="${CYCLE_PYTHON:-python3}"
PY=$(command -v -- "$PY") || { printf 'FAIL no interpreter: %s\n' "${CYCLE_PYTHON:-python3}"; exit 1; }
T=$(mktemp -d "${CYCLE_CORPUS_TMP:-${TMPDIR:-/tmp}}/vwc.XXXXXX")
# Cases run from other directories, so the temp dir is named from the root.
T=$(cd -- "$T" && pwd -P)
trap 'rm -rf -- "$T"' EXIT
W="$HERE/validate_review.sh"
V="$HERE/validate_review.py"
count=0
bad() { printf 'FAIL %s\n' "$1"; exit 1; }
ok() { count=$((count + 1)); }
cat > "$T/valid.md" <<'FIXTURE_EOF'
SKILL.md — OBJECT — F1.1 requires correction.
second opinion — CONCUR — The frozen template is complete.
F1.1 — MAJOR — SKILL.md acceptance criteria
Claim: The expected result is unspecified.
Evidence: The frozen criterion omits an expected value.
Recommended change: State an independently verifiable expected value.
Overall verdict: CHANGES-REQUIRED
FIXTURE_EOF
sed 's/^Claim: .*/Claim:/' "$T/valid.md" > "$T/invalid.md"
mkdir "$T/dir with space"
cp -- "$T/valid.md" "$T/dir with space/a review.md"
valid=(--round 1 --mode raw --cite-backing --object SKILL.md --object 'second opinion')

# same <label> <cwd> <wrapper command...> -- <validator arguments...>: the wrapper gives the stdout,
# stderr and exit code that the validator gives when the interpreter runs it directly.
same() {
  local label="$1" cwd="$2" rc=0 want=0; shift 2
  local -a wrapper=()
  while [[ "$1" != -- ]]; do wrapper+=("$1"); shift; done
  shift
  (cd -- "$cwd" && "$PY" "$V" "$@") > "$T/want.out" 2> "$T/want.err" || want=$?
  (cd -- "$cwd" && CYCLE_PYTHON="$PY" "${wrapper[@]}" "$@") > "$T/got.out" 2> "$T/got.err" || rc=$?
  [[ "$rc" == "$want" ]] && cmp -s "$T/want.out" "$T/got.out" && cmp -s "$T/want.err" "$T/got.err" ||
    bad "$label (exit=$rc wanted=$want)"
  ok
}
[[ -x "$W" ]] || bad 'the wrapper is not executable'; ok

# --- Results pass through unchanged ---
same 'valid review' "$T" "$W" -- "$T/valid.md" "${valid[@]}"
rc=0; out=$(CYCLE_PYTHON="$PY" "$W" "$T/valid.md" "${valid[@]}" 2> /dev/null) || rc=$?
[[ "$rc" == 0 && $(tail -n 1 <<<"$out") == 'VALID  new-finding IDs: F1.1' ]] || bad "valid review result (exit=$rc)"; ok
same 'invalid review' "$T" "$W" -- "$T/invalid.md" "${valid[@]}"
rc=0; out=$(CYCLE_PYTHON="$PY" "$W" "$T/invalid.md" "${valid[@]}" 2> /dev/null) || rc=$?
[[ "$rc" == 1 && $(tail -n 1 <<<"$out") == INVALID ]] || bad "invalid review result (exit=$rc)"; ok
same 'no arguments' "$T" "$W" --
rc=0; out=$(CYCLE_PYTHON="$PY" "$W" 2> "$T/stderr") || rc=$?
[[ "$rc" == 2 && -z "$out" ]] && grep -q '^usage: ' "$T/stderr" || bad "usage error result (exit=$rc output=$out)"; ok
same 'unknown option' "$T" "$W" -- "$T/valid.md" "${valid[@]}" --frobnicate
same 'review file that does not exist' "$T" "$W" -- "$T/absent.md" "${valid[@]}"
rc=0; out=$(CYCLE_PYTHON="$PY" "$W" "$T/absent.md" "${valid[@]}" 2> /dev/null) || rc=$?
[[ "$rc" != 0 && "$out" != *VALID\ \ new* ]] || bad "missing review file reads as valid (exit=$rc)"; ok
same 'empty argument' "$T" "$W" -- "$T/valid.md" "${valid[@]}" --round 2 --prior ''
same 'argument with a space and a path with a space' "$T" "$W" -- "$T/dir with space/a review.md" "${valid[@]}"
rc=0; CYCLE_PYTHON="$PY" "$W" "$T/dir with space/a review.md" "${valid[@]}" > /dev/null 2>&1 || rc=$?
[[ "$rc" == 0 ]] || bad "argument with a space was split (exit=$rc)"; ok
same 'run through bash' "$T" bash "$W" -- "$T/valid.md" "${valid[@]}"
same 'relative review path from another directory' "$T/dir with space" "$W" -- 'a review.md' "${valid[@]}"

# --- The validator beside the wrapper is the one that runs, wherever the wrapper is called from ---
mkdir "$T/copy dir"
cp -- "$W" "$V" "$T/copy dir/"
same 'wrapper in a directory with a space' "$T" "$T/copy dir/validate_review.sh" -- "$T/valid.md" "${valid[@]}"
same 'wrapper called by a relative path' "$T" './copy dir/validate_review.sh' -- "$T/valid.md" "${valid[@]}"
same 'wrapper called from its own directory' "$T/copy dir" ./validate_review.sh -- "$T/invalid.md" "${valid[@]}"
same 'wrapper run through bash by its bare name' "$T/copy dir" bash validate_review.sh -- "$T/invalid.md" "${valid[@]}"
printf 'import sys\nprint("decoy validator")\nsys.exit(0)\n' > "$T/validate_review.py"
rc=0; out=$(cd "$T" && CYCLE_PYTHON="$PY" "$W" "$T/invalid.md" "${valid[@]}" 2> /dev/null) || rc=$?
[[ "$rc" == 1 && "$out" != *decoy* ]] || bad "a validator in the working directory was run (exit=$rc)"; ok

# --- The profile's interpreter is used, with every argument unchanged ---
cat > "$T/shim" <<SHIM_EOF
#!/usr/bin/env bash
printf '%s\0' "\$@" > "$T/shim.args"
exit "\${SHIM_EXIT:-0}"
SHIM_EOF
chmod 755 "$T/shim"
args=("$T/dir with space/a review.md" --object 'second  opinion' --prior '' --object '*' --object $'two\nlines' "it's")
rc=0; out=$(cd "$T" && CYCLE_PYTHON="$T/shim" SHIM_EXIT=7 "$W" "${args[@]}" 2> "$T/stderr") || rc=$?
[[ "$rc" == 7 ]] || bad "the interpreter's exit code was not returned (exit=$rc)"; ok
printf '%s\0' "$V" "${args[@]}" > "$T/shim.want"
cmp -s "$T/shim.args" "$T/shim.want" || bad 'the interpreter did not get the validator path and the arguments unchanged'; ok
# Whatever the interpreter exits with comes back, including codes a shell gives for a signal.
for code in 1 2 3 4 5 6 64 126 130 137 255; do
  rc=0; CYCLE_PYTHON="$T/shim" SHIM_EXIT=$code "$W" "$T/valid.md" > /dev/null 2>&1 || rc=$?
  [[ "$rc" == "$code" ]] || bad "exit code $code came back as $rc"; ok
done
many=(); for n in {1..40}; do many+=("argument $n"); done
rc=0; CYCLE_PYTHON="$T/shim" "$W" "${many[@]}" > /dev/null 2>&1 || rc=$?
printf '%s\0' "$V" "${many[@]}" > "$T/shim.want"
[[ "$rc" == 0 ]] && cmp -s "$T/shim.args" "$T/shim.want" || bad 'forty arguments did not all reach the interpreter'; ok
mkdir "$T/bin"; printf '#!/usr/bin/env bash\necho "python3 from PATH"\nexit 0\n' > "$T/bin/python3"
cp -- "$T/bin/python3" "$T/bin/python"; chmod 755 "$T/bin/python3" "$T/bin/python"
rm -f "$T/shim.args"
rc=0; out=$(PATH="$T/bin:$PATH" CYCLE_PYTHON="$T/shim" "$W" "$T/valid.md" 2> /dev/null) || rc=$?
[[ "$rc" == 0 && -z "$out" && -s "$T/shim.args" ]] || bad "an interpreter from PATH was used (exit=$rc output=$out)"; ok

# --- No interpreter never reads as a pass ---
rc=0; out=$(env -u CYCLE_PYTHON PATH="$T/bin:$PATH" "$W" "$T/valid.md" "${valid[@]}" 2> /dev/null) || rc=$?
[[ "$rc" != 0 && -z "$out" ]] || bad "unset interpreter (exit=$rc output=$out)"; ok
rc=0; out=$(CYCLE_PYTHON='' PATH="$T/bin:$PATH" "$W" "$T/valid.md" "${valid[@]}" 2> /dev/null) || rc=$?
[[ "$rc" != 0 && -z "$out" ]] || bad "empty interpreter (exit=$rc output=$out)"; ok
rc=0; out=$(CYCLE_PYTHON="$T/absent-python" "$W" "$T/valid.md" "${valid[@]}" 2> /dev/null) || rc=$?
[[ "$rc" != 0 && -z "$out" ]] || bad "interpreter that does not exist (exit=$rc output=$out)"; ok
rc=0; out=$(CYCLE_PYTHON="$T/valid.md" "$W" "$T/valid.md" "${valid[@]}" 2> /dev/null) || rc=$?
[[ "$rc" != 0 && -z "$out" ]] || bad "interpreter that cannot be run (exit=$rc output=$out)"; ok

printf 'ALL GREEN %s checks\n' "$count"
