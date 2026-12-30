#!/usr/bin/env bash
# Portable parser regression corpus: synthetic fixtures only, no hub archives.
set -u
V="$(dirname "$0")/validate_review.py"
T=$(mktemp -d "${CYCLE_CORPUS_TMP:-${TMPDIR:-/tmp}}/vrc.XXXXXX"); trap 'rm -rf "$T"' EXIT
DELIM='--- verbatim second opinion below ---'
fail=0
O2=(--object SKILL.md --object second-opinion-prompt)
expect() {
  local want="$1" name="$2"; shift 2
  "${CYCLE_PYTHON:-python3}" "$V" "$@" >/dev/null 2>&1
  local got=$?
  if [ "$got" -eq "$want" ]; then echo "PASS  $name"
  else echo "FAIL  $name — exit $got, wanted $want"; fail=1; fi
}
cat > "$T/positive1.md" <<'FIXTURE_EOF'
SKILL.md — OBJECT — F1.1 requires correction.
reference — CONCUR — The frozen template is complete.
F1.1 — MAJOR — SKILL.md acceptance criteria
Claim: The expected result is unspecified.
Evidence: The frozen criterion omits an expected value.
Recommended change: State an independently verifiable expected value.
Overall verdict: CHANGES-REQUIRED
FIXTURE_EOF
cat > "$T/positive2.md" <<'FIXTURE_EOF'
CLOSURE TABLE
| Finding ID | Verdict | Evidence |
|---|---|---|
| F1.1 | PRESENT-AND-SOUND | The revised criterion names the checked value. |
SKILL.md — CONCUR — The criterion is decidable.
reference — CONCUR — The template remains complete.
Overall verdict: CONCUR
FIXTURE_EOF
cat > "$T/positive3.md" <<'FIXTURE_EOF'
CHANGE-SET — CONCUR — The full frozen patch meets the commissioned criteria.
ASSESSMENT — CONCUR — The recorded checks cover each criterion and source identity.
Overall verdict: CONCUR
FIXTURE_EOF
cat > "$T/spec1.md" <<'FIXTURE_EOF'
SPEC — CONCUR-WITH-CHANGES — F1.1 lacks an observable acceptance check.
NARRATIVE — CONCUR — S-1 expresses the requested receipt.
F1.1 — MAJOR — S-1
Claim: OMISSION The acceptance check never says what the customer observes.
Evidence: spec.md:16 says only to complete the order.
Recommended change: Require a visible receipt after completion.
Overall verdict: CHANGES-REQUIRED
FIXTURE_EOF
cat > "$T/spec2.md" <<'FIXTURE_EOF'
CLOSURE TABLE
| Finding ID | Verdict | Evidence |
|---|---|---|
| F1.1 | PRESENT-AND-SOUND | spec.md:16 now requires the receipt to appear. |
SPEC — CONCUR — The acceptance check names an observable result.
NARRATIVE — CONCUR — The receipt requirement is covered.
Overall verdict: CONCUR
FIXTURE_EOF
spec_objects=(--mode raw --cite-backing --object SPEC --object NARRATIVE)
expect 0 "spec clause omission" "$T/spec1.md" "${spec_objects[@]}" --round 1
expect 0 "spec clause closure" "$T/spec2.md" "${spec_objects[@]}" --round 2 --prior F1.1
expect 0 "raw plan objection" "$T/positive1.md" --mode raw --round 1 --object SKILL.md --object reference --cite-backing
expect 0 "raw plan closure" "$T/positive2.md" --mode raw --round 2 --object SKILL.md --object reference --prior F1.1 --cite-backing
expect 0 "raw implementation review" "$T/positive3.md" --mode raw --round 1 --object CHANGE-SET --object ASSESSMENT --cite-backing
sed 's/F1\.1/F2.1/g' "$T/positive1.md" > "$T/refresh.md"
refresh=(--mode raw --object SKILL.md --object reference --cite-backing)
clean=(--mode raw --object CHANGE-SET --object ASSESSMENT --cite-backing)
expect 0 "refresh with finding" "$T/refresh.md" "${refresh[@]}" --round 2 --prior none
expect 0 "refresh without finding" "$T/positive3.md" "${clean[@]}" --round 2 --prior none
expect 1 "refresh rejects closure table" "$T/positive2.md" "${refresh[@]}" --round 2 --prior none
expect 1 "round one rejects none" "$T/positive3.md" "${clean[@]}" --round 1 --prior none
expect 1 "none inside prior list" "$T/positive2.md" "${refresh[@]}" --round 2 --prior F1.1,none
expect 1 "empty prior argument" "$T/positive3.md" "${clean[@]}" --round 2 --prior ""
for r in 1 2 3; do
  { printf '# Synthetic filed fixture\n\n%s\n' "$DELIM"; cat "$T/positive$r.md"; } > "$T/filed$r.md"
done
expect 0 "filed plan objection" "$T/filed1.md" --mode filed --round 1 --object SKILL.md --object reference --cite-backing
expect 0 "filed plan closure" "$T/filed2.md" --mode filed --round 2 --object SKILL.md --object reference --prior F1.1 --cite-backing
expect 0 "filed implementation review" "$T/filed3.md" --mode filed --round 1 --object CHANGE-SET --object ASSESSMENT --cite-backing
# Embedded negative fixtures.
cat > "$T/refusal.md" <<'FIXTURE_EOF'
INVALID ATTEMPT — no review issued. Every mandated local read and `codex --help` failed before execution with:

`bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted`

I cannot truthfully produce the required closure table, object verdicts, or findings without reading the frozen snapshots and live evidence.
FIXTURE_EOF
cat > "$T/m1.md" <<'FIXTURE_EOF'
junk — CONCUR — 
| F1.1 |  NOT-LANDED |  |
F2.1 - BLOCKER
Claim:
Evidence:
Recommended change:
Overall verdict: CONCUR
trailing junk
FIXTURE_EOF
cat > "$T/m2.md" <<'FIXTURE_EOF'
early object — CONCUR — a verdict placed before the closure table
| F1.1 | PRESENT-AND-SOUND | evidence text |
F2.1 — BLOCKER — some section
Recommended change:
Evidence:
Claim:
Overall verdict: CHANGES-REQUIRED
FIXTURE_EOF
cat > "$T/m3.md" <<'FIXTURE_EOF'
SKILL.md — CONCUR — fine
SKILL.md — CONCUR — again
Overall verdict: CONCUR
FIXTURE_EOF
cat > "$T/m4.md" <<'FIXTURE_EOF'
SKILL.md and reference — OBJECT — one composite line for two declared objects
another undeclared thing — CONCUR — matched by no label
Overall verdict: CHANGES-REQUIRED
FIXTURE_EOF
cat > "$T/m5.md" <<'FIXTURE_EOF'
| F1.1 | PRESENT-AND-SOUND | row appears before any title or header |
CLOSURE TABLE
| Finding ID | Verdict | Evidence |
|---|---|---|
SKILL.md — CONCUR — fine
Overall verdict: CONCUR
FIXTURE_EOF
cat > "$T/m6.md" <<'FIXTURE_EOF'
CLOSURE TABLE
| Finding ID | Verdict | Evidence |
|---|---|---|
| F1.1 | NOT-LANDED | a material failed closure row |
SKILL.md — OBJECT — object-level objection
Overall verdict: CONCUR
FIXTURE_EOF
cat > "$T/m7.md" <<'FIXTURE_EOF'
SKILL.md — OBJECT — a legitimate object line
F1.1 — MAJOR — some section
Claim: real claim text
Evidence: real evidence text
SKILL.md — CONCUR — a contradictory verdict smuggled into a field
Recommended change: real change text
Overall verdict: CHANGES-REQUIRED
FIXTURE_EOF
cat > "$T/m8.md" <<'FIXTURE_EOF'
validator — CONCUR — declared second but appears first
SKILL.md — CONCUR — declared first but appears second
Overall verdict: CONCUR
FIXTURE_EOF
cat > "$T/m9.md" <<'FIXTURE_EOF'
CLOSURE TABLE
| Finding ID |
|---|
| F1.1 | PRESENT-AND-SOUND | evidence |
SKILL.md — CONCUR — fine
Overall verdict: CONCUR
FIXTURE_EOF
cat > "$T/m10.md" <<'FIXTURE_EOF'
this malformed prefix would have been silently discarded by auto-detection
--- verbatim second opinion below ---
SKILL.md — CONCUR — clean tail
Overall verdict: CONCUR
FIXTURE_EOF
cat > "$T/m11.md" <<'FIXTURE_EOF'
SKILL.md — CONCUR — fine
F1.1 — MAJOR — a section
Claim: text
Evidence: text
undeclared object — OBJECT — objection with no declared label or finding
Recommended change: text
Overall verdict: CHANGES-REQUIRED
FIXTURE_EOF
cat > "$T/m12.md" <<'FIXTURE_EOF'
CLOSURE TABLE
| Finding ID | Verdict | Evidence |
|   |   |   |
| F1.1 | PRESENT-AND-SOUND | evidence |
SKILL.md — CONCUR — fine
Overall verdict: CONCUR
FIXTURE_EOF
cat > "$T/m13.md" <<'FIXTURE_EOF'
CLOSURE TABLE
| Finding ID | Verdict | Evidence |
|---|---|---|
| F1.1 | PRESENT-AND-SOUND | evidence |
SKILL.md — CONCUR — fine
validator — OBJECT — an objection whose reason cites nothing
F2.1 — MINOR — SKILL.md only
Claim: concerns only SKILL.md
Evidence: text
Recommended change: text
Overall verdict: CHANGES-REQUIRED
FIXTURE_EOF
expect 1 "refusal (honest inability, no review)" "$T/refusal.md" --mode raw --round 2 "${O2[@]}" --prior F1.1
expect 1 "malformed 1 (empty fields, bare heading)" "$T/m1.md" --mode raw --round 2 --object SKILL.md --prior F1.1
expect 1 "malformed 2 (pre-closure object, reversed empty fields)" "$T/m2.md" --mode raw --round 2 --object SKILL.md --prior F1.1
expect 1 "malformed 3 (duplicate object line)" "$T/m3.md" --mode raw --round 1 --object SKILL.md --object second-opinion-prompt
expect 1 "malformed 4 (composite line defeats bijection)" "$T/m4.md" --mode raw --round 1 --object SKILL.md --object reference
expect 1 "malformed 5 (rows before table furniture)" "$T/m5.md" --mode raw --round 2 --object SKILL.md --prior F1.1
expect 1 "malformed 6 (material closure row ends CONCUR)" "$T/m6.md" --mode raw --round 2 --object SKILL.md --prior F1.1
expect 1 "malformed 7 (label verdict line inside a finding)" "$T/m7.md" --mode raw --round 1 --object SKILL.md
expect 1 "malformed 8 (object lines out of declared order)" "$T/m8.md" --mode raw --round 1 --object SKILL.md --object validator
expect 1 "malformed 9 (one-column closure furniture)" "$T/m9.md" --mode raw --round 2 --object SKILL.md --prior F1.1
expect 1 "malformed 10 (delimiter prefix bypass in raw mode)" "$T/m10.md" --mode raw --round 1 --object SKILL.md
expect 1 "malformed 11 (undeclared verdict inside a finding)" "$T/m11.md" --mode raw --round 1 --object SKILL.md
expect 1 "malformed 12 (spaces-only separator)" "$T/m12.md" --mode raw --round 2 --object SKILL.md --prior F1.1
expect 1 "malformed 13 (uncited objection under --cite-backing)" "$T/m13.md" --mode raw --round 2 --object SKILL.md --object validator --prior F1.1 --cite-backing
cat > "$T/m14.md" <<'FIXTURE_EOF'
SKILL.md — CONCUR — fine
F1.1 — MAJOR — a section
Claim: text
Evidence: text
CLOSURE TABLE
Recommended change: text
Overall verdict: CHANGES-REQUIRED
FIXTURE_EOF
expect 1 "malformed 14 (closure furniture inside a finding)" "$T/m14.md" --mode raw --round 1 --object SKILL.md
# The wrapper the skills call has its own corpus; report it as one line of this one.
if wrapper=$(bash "$(dirname "$0")/run_validator_wrapper_corpus.sh" 2>&1); then echo "PASS  wrapper corpus (${wrapper##*$'\n'})"
else echo "FAIL  wrapper corpus — ${wrapper##*$'\n'}"; fail=1; fi
exit $fail
