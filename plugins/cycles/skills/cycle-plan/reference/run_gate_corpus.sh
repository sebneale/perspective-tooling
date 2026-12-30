#!/usr/bin/env bash
# run_gate_corpus.sh — offline gate fixtures and chained corpora.
# (requirements spec codex_strict_approval_repin, R-10; 2026-09-05).
#
#   run_gate_corpus.sh [<gate.sh> <unused legacy argument> <expected workdir>]
#
# Defaults to this directory's gate and the current workdir. Exit 0 iff every fixture passes.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GATE="${1:-$HERE/gate.sh}"; WD="${3:-$(pwd -P)}"
T=$(mktemp -d "${CYCLE_CORPUS_TMP:-${TMPDIR:-/tmp}}/grc.XXXXXX"); trap 'rm -rf "$T"' EXIT
fail=0; ok(){ echo "PASS  $1"; }; bad(){ echo "FAIL  $1"; fail=1; }
mk() { # mk <file> <approval> <sandbox> <tier> [extra lines...]
  local f="$1" ap="$2" sb="$3" tier="$4"; shift 4
  { [ -n "${GATE_FIXTURE_STDIN:-}" ] && printf 'Reading additional input from stdin...\n'
    printf 'OpenAI Codex v%s\n--------\nworkdir: %s\nmodel: %s\nprovider: openai\napproval: %s\nsandbox: %s\nreasoning effort: %s\nreasoning summaries: none\nsession id: 0\n--------\nuser\nprobe prompt (this line says read-only and approval: never and is not the banner)\n' "${GATE_FIXTURE_CLI:-0.156.1}" "$WD" "${GATE_FIXTURE_MODEL:-gpt-6.3-astra}" "$ap" "$sb" "$tier"
    for l in "$@"; do printf '%s\n' "$l"; done; printf 'codex\n49 file\ntokens used\n1\n'; } > "$f"; }
expect() { # expect PASS|FAIL <name> <gate args...>
  local want="$1" name="$2"; shift 2; local out; out=$("$GATE" "$@" 2>&1); local got=${out%% *}
  if [ "$got" = "$want" ]; then ok "$name — $out"; else bad "$name — wanted $want, got: $out"; fi; }
mk "$T/never0.log" never read-only xhigh
mk "$T/onreq2.log" on-request read-only xhigh 'bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted' 'bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted'
mk "$T/never1.log" never read-only xhigh 'bwrap: loopback: Failed to create NETLINK_ROUTE socket: Operation not permitted'
mk "$T/web.log" never read-only xhigh 'web search: site:example'
mk "$T/ww.log" never 'workspace-write [workdir, /tmp, $TMPDIR]' xhigh
expect PASS "1 strict, bwrap 0, default flags"            "$T/never0.log" --sandbox read-only --workdir "$WD" --tier xhigh
expect FAIL "2 on-request banner under the strict default" "$T/onreq2.log" --sandbox read-only --workdir "$WD" --tier xhigh
expect PASS "3 fallback: on-request + bwrap 2 with --approval on-request" "$T/onreq2.log" --sandbox read-only --workdir "$WD" --tier xhigh --approval on-request
expect FAIL "4 probe under never with a bwrap line (--probe)" "$T/never1.log" --sandbox read-only --workdir "$WD" --tier xhigh --probe
expect PASS "5 review/item run under never with a bwrap line: reported, caller inspects" "$T/never1.log" --sandbox read-only --workdir "$WD" --tier xhigh
expect FAIL "6 web search event"                          "$T/web.log" --sandbox read-only --workdir "$WD" --tier xhigh
expect FAIL "7 wrong tier"                                "$T/never0.log" --sandbox read-only --workdir "$WD" --tier max
expect FAIL "8 wrong sandbox"                             "$T/never0.log" --sandbox workspace-write --workdir "$WD" --tier xhigh
expect PASS "9 workspace-write banner prefix match"       "$T/ww.log" --sandbox workspace-write --workdir "$WD" --tier xhigh
GATE_FIXTURE_MODEL=gpt-6-luna mk "$T/luna-low.log" never read-only low
GATE_FIXTURE_MODEL=gpt-6.2-sol mk "$T/sol-docs.log" never workspace-write medium
GATE_FIXTURE_MODEL=gpt-6.2-sol mk "$T/sol-high.log" never read-only high
expect PASS "11 Luna model pinned explicitly" "$T/luna-low.log" --sandbox read-only --workdir "$WD" --model gpt-6-luna --tier low
GATE_FIXTURE_MODEL=gpt-6.2-sol mk "$T/sol-read.log" never read-only medium
expect PASS "11a Sol medium read helper" "$T/sol-read.log" --sandbox read-only --workdir "$WD" --model gpt-6.2-sol --tier medium
expect FAIL "11b Sol medium cannot satisfy low" "$T/sol-read.log" --sandbox read-only --workdir "$WD" --model gpt-6.2-sol --tier low
expect FAIL "12 Luna cannot satisfy the default Astra gate" "$T/luna-low.log" --sandbox read-only --workdir "$WD" --tier low
expect FAIL "13 Astra cannot masquerade as a Sol helper" "$T/never0.log" --sandbox read-only --workdir "$WD" --model gpt-6.2-sol --tier xhigh
expect PASS "14 Sol documentation worktree pin" "$T/sol-docs.log" --sandbox workspace-write --workdir "$WD" --model gpt-6.2-sol --tier medium
expect FAIL "15 Sol write run cannot satisfy a read-only helper gate" "$T/sol-docs.log" --sandbox read-only --workdir "$WD" --model gpt-6.2-sol --tier medium
expect FAIL "16 helper effort mismatch" "$T/luna-low.log" --sandbox read-only --workdir "$WD" --model gpt-6-luna --tier medium
printf '1\n' > "$T/failed_exit"; printf 'Outcome: COMPLETE\n' > "$T/report"
expect FAIL "17 plausible report cannot override failed process" "$T/luna-low.log" --sandbox read-only --workdir "$WD" --model gpt-6-luna --tier low --exit "$T/failed_exit" --output "$T/report"
expect PASS "17a Sol plan-helper / pr-review high read-only pin" "$T/sol-high.log" --sandbox read-only --workdir "$WD" --model gpt-6.2-sol --tier high
expect FAIL "17b Luna cannot satisfy a Sol gate" "$T/luna-low.log" --sandbox read-only --workdir "$WD" --model gpt-6.2-sol --tier low
expect FAIL "17c Sol cannot satisfy the default Astra review gate" "$T/sol-high.log" --sandbox read-only --workdir "$WD" --tier high
GATE_FIXTURE_MODEL=gpt-6-luna mk "$T/luna-tier-dropped.log" never read-only low 'warning: Configured service tier `priority` is not advertised as supported for model `gpt-6-luna` and will be omitted from requests.'
expect FAIL "17d dropped Fast service tier fails the gate" "$T/luna-tier-dropped.log" --sandbox read-only --workdir "$WD" --model gpt-6-luna --tier low
GATE_FIXTURE_MODEL=gpt-6-luna mk "$T/luna-tier-quoted.log" never read-only low exec 'warning: Configured service tier `priority` is not advertised as supported for model `gpt-6-luna` and will be omitted from requests.'
expect PASS "17e tier warning quoted in exec output is not a CLI warning" "$T/luna-tier-quoted.log" --sandbox read-only --workdir "$WD" --model gpt-6-luna --tier low
mk "$T/astra-tier-text.log" never read-only high 'warning: Configured service tier `priority` is not advertised as supported for model `gpt-6.3-astra` and will be omitted from requests.'
expect FAIL "17f dropped Fast service tier fails an Astra gate (D-AF-1)" "$T/astra-tier-text.log" --sandbox read-only --workdir "$WD" --tier high
mk "$T/astra-high.log" never read-only high
expect PASS "19 Astra high review pin" "$T/astra-high.log" --sandbox read-only --workdir "$WD" --tier high
expect FAIL "20 xhigh banner cannot satisfy a high commission" "$T/never0.log" --sandbox read-only --workdir "$WD" --tier high
mk "$T/astra-medium-write.log" never workspace-write medium
mk "$T/astra-medium-read.log" never read-only medium
expect PASS "21 Astra medium implementation pin" "$T/astra-medium-write.log" --sandbox workspace-write --workdir "$WD" --tier medium
expect PASS "22 Astra medium read probe pin" "$T/astra-medium-read.log" --sandbox read-only --workdir "$WD" --tier medium --probe
expect FAIL "23 medium banner cannot satisfy a high plan review" "$T/astra-medium-read.log" --sandbox read-only --workdir "$WD" --tier high
# CLI version header and position.
mkdir -p "$T/cli-old" "$T/cli-set"
GATE_FIXTURE_CLI=0.153.4 mk "$T/cli-old/old.log" never read-only high
GATE_FIXTURE_CLI=0.153.4 mk "$T/cli-set/old.log" never read-only high
printf '0.150.0\n0.153.4\n' > "$T/cli-set/codex_cli_validated"
GATE_FIXTURE_STDIN=1 mk "$T/stdin-first.log" never read-only high
{ sed '1d' "$T/astra-high.log"; } > "$T/no-version.log"
expect PASS "24 unvalidated codex-cli version" "$T/cli-old/old.log" --sandbox read-only --workdir "$WD" --tier high
GATE_FIXTURE_CLI=0.156.1-alpha.1 mk "$T/cli-old/pre.log" never read-only high
expect PASS "24a prerelease version line passes" "$T/cli-old/pre.log" --sandbox read-only --workdir "$WD" --tier high
expect PASS "25 matching stray proof" "$T/cli-set/old.log" --sandbox read-only --workdir "$WD" --tier high
expect FAIL "26 unknown --cli-any option" "$T/cli-old/old.log" --sandbox read-only --workdir "$WD" --tier high --cli-any
expect PASS "27 stdin notice before the version line" "$T/stdin-first.log" --sandbox read-only --workdir "$WD" --tier high
expect FAIL "28 missing version line" "$T/no-version.log" --sandbox read-only --workdir "$WD" --tier high
{ sed '1d' "$T/astra-high.log"; printf 'OpenAI Codex v0.156.1\n'; } > "$T/version-in-body.log"
expect FAIL "28a version text after the banner is not the version line" "$T/version-in-body.log" --sandbox read-only --workdir "$WD" --tier high
printf '0.153.40\n' > "$T/cli-old/codex_cli_validated"
expect PASS "29 unrelated stray proof" "$T/cli-old/old.log" --sandbox read-only --workdir "$WD" --tier high
mkdir -p "$T/cli-built-in"
GATE_FIXTURE_CLI=0.166.0 mk "$T/cli-built-in/validated.log" never read-only high
expect PASS "29a formerly listed version passes (replaces 29c, 29d, 29f, 29g, 29h)" "$T/cli-built-in/validated.log" --sandbox read-only --workdir "$WD" --tier high
GATE_FIXTURE_CLI=0.163.0 mk "$T/cli-built-in/unlisted.log" never read-only high
expect PASS "29b unlisted 0.163.0" "$T/cli-built-in/unlisted.log" --sandbox read-only --workdir "$WD" --tier high
GATE_FIXTURE_MODEL=gpt-6.2-astra mk "$T/astra-62.log" never read-only high
expect FAIL "29i previous Astra default" "$T/astra-62.log" --sandbox read-only --workdir "$WD" --tier high
expect PASS "29j explicit previous Astra model" "$T/astra-62.log" --sandbox read-only --workdir "$WD" --tier high --model gpt-6.2-astra
GATE_FIXTURE_MODEL=gpt-6-astra mk "$T/cli-built-in/old_default_model.log" never read-only high
out=$("$GATE" "$T/cli-built-in/old_default_model.log" --sandbox read-only --workdir "$WD" --tier high 2>&1); [ "$out" = "FAIL banner: expected 'model: gpt-6.3-astra'" ] && ok "29e old_default_model fails the default model gate" || bad "29e old_default_model fails the default model gate — got: $out"
"$HERE/run_route_corpus.sh" || fail=1
"$HERE/run_explicit_corpus.sh" || fail=1
# A setting of a calling cycle must not turn the corpus red (perspective-tooling#185).
CYCLE_SCRATCH_ROOT=/leaked SENSITIVE_POLICY=/leaked "$HERE/run_research_corpus.sh" || fail=1
"$HERE/run_track_corpus.sh" || fail=1
"$HERE/run_rounds_corpus.sh" || fail=1
"$HERE/../../cycle-spec/reference/run_spec_corpus.sh" || fail=1
[ $fail -eq 0 ] && echo "ALL GREEN" || echo "CORPUS RED"; exit $fail
