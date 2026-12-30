#!/usr/bin/env bash
# gate.sh — one-call completion + banner + hermeticity gate for a `codex exec` run.
#
#   gate.sh <stdout.log> --sandbox read-only|workspace-write --workdir <abs path> --tier <expected tier>
#           [--exit <exit file>] [--output <-o file>] [--model gpt-6.3-astra] [--approval never|on-request] [--probe]
#
# Prints exactly one line: "PASS bwrap=<n>" (exit 0) or "FAIL <reason>; ..." (exit 1).
# The banner is parsed from the FIRST block between the first two "--------"
# lines only — never a whole-file scan (the echoed prompt also says "read-only").
# Hermeticity greps are line-anchored and use -a: codex logs can carry binary
# bytes that make plain grep suppress its count silently (rehearsal-proven
# 2026-08-24). bwrap lines are counted and reported. Under the strict pin
# (--approval never, the default since 2026-09-05) there is no escalation path:
# with --probe (a single supervisor-specified command) any bwrap line is the
# sandbox helper's and the gate FAILs; on a review or item run the count is
# reported and the caller inspects the log — a helper-origin line (outside any
# exec output block) voids the attempt, an assessor-origin line (inside one)
# is ledgered (spec codex_strict_approval_repin R-4). Under the approver-authorized
# on-request fallback the count is informational (R-6).
# Require the version header before the first banner delimiter.
set -u
log=""; sandbox=""; workdir=""; tier=""; exitf=""; outf=""; model="gpt-6.3-astra"; approval="never"; probe=0
while [ $# -gt 0 ]; do
  case "$1" in
    --sandbox) sandbox="${2:-}"; shift 2;;  --workdir) workdir="${2:-}"; shift 2;;
    --tier) tier="${2:-}"; shift 2;;        --exit) exitf="${2:-}"; shift 2;;
    --output) outf="${2:-}"; shift 2;;      --model) model="${2:-}"; shift 2;;
    --approval) approval="${2:-}"; shift 2;;   --probe) probe=1; shift;;
    -*) echo "FAIL unknown option $1"; exit 1;;
    *) log="$1"; shift;;
  esac
done
if [ -z "$log" ] || [ -z "$sandbox" ] || [ -z "$workdir" ] || [ -z "$tier" ]; then
  echo "FAIL usage: gate.sh <log> --sandbox S --workdir W --tier T [--exit F] [--output F] [--model M] [--approval A] [--probe]"; exit 1
fi
fail=()
[ -s "$log" ] || fail+=("log missing or empty: $log")
if [ -n "$exitf" ]; then
  if [ -s "$exitf" ]; then ec=$(tr -d '[:space:]' < "$exitf"); [ "$ec" = "0" ] || fail+=("exit code $ec"); else fail+=("exit file missing: $exitf"); fi
fi
if [ -n "$outf" ]; then [ -s "$outf" ] || fail+=("output file missing or empty: $outf"); fi
bw=0
if [ -s "$log" ]; then
  banner=$(LC_ALL=C awk '/^--------$/{n++; next} n==1{print} n>=2{exit}' "$log")
  if [ -z "$banner" ]; then fail+=("no banner block"); else
    chk() { grep -qxF -- "$1" <<<"$banner" || fail+=("banner: expected '$1'"); }
    chk "workdir: ${workdir%/}"; chk "model: $model"; chk "provider: openai"; chk "approval: $approval"; chk "reasoning effort: $tier"
    grep -qE -- "^sandbox: ${sandbox}( |\$)" <<<"$banner" || fail+=("banner: expected 'sandbox: $sandbox'")
  fi
  cliv=$(LC_ALL=C awk '/^--------$/{exit} match($0, /^OpenAI Codex v[0-9][^ \t]*/){print substr($0, 15, RLENGTH-14); exit}' "$log")
  [ -n "$cliv" ] || fail+=("no codex-cli version line")
  ws=$(grep -acE '^web search:' "$log"); mcp=$(grep -acE '^mcp: ' "$log"); bw=$(grep -acE '^bwrap:' "$log")
  [ "$ws" = 0 ] || fail+=("web search events: $ws")
  [ "$mcp" = 0 ] || fail+=("mcp events: $mcp")
  # Every role launches with the Fast tier (D-G6-6 Luna/Sol, D-AF-1 Astra); the CLI warns once, before the first event
  st=$(LC_ALL=C awk -v m="$model" '/^--------$/{n++; next} n>=2 && /^(codex|exec|thinking|tokens used)$/{exit}
    n>=2 && index($0, "warning: Configured service tier `") == 1 && index($0, "` is not advertised as supported for model `" m "` and will be omitted from requests.") {c++} END{print c+0}' "$log")
  [ "$st" = 0 ] || fail+=("service tier dropped: $st")
  if [ "$approval" = "never" ] && [ "$probe" = 1 ] && [ "$bw" != 0 ]; then fail+=("bwrap under approval=never: $bw"); fi
fi
if [ ${#fail[@]} -gt 0 ]; then
  out=""; for f in "${fail[@]}"; do out="${out:+$out; }$f"; done
  echo "FAIL $out"; exit 1
fi
echo "PASS bwrap=$bw"
