#!/usr/bin/env bash
# usage_report.sh — per-lane usage and outcome read-out over cycle working sets.
#
#   usage_report.sh [--since YYYY-MM-DD] <set or scratch dir>...
#
# A set is a directory holding state.md; other directories are searched two levels
# down (scratch parent -> cycle kind -> set). Read-only; prints Markdown.
# Sources, per set:
#   Codex     every top-level *_stdout.log: banner model/effort, last "tokens used" value
#   Claude    ledger lines "AGENT <attempt> <agent> tokens=<n|?> ms=<n|?>" (token-economy.md),
#             ms summed per call per agent lane, not wall-clock;
#             missing ms (older ledgers) or ms=? is unknown,
#             plus returned <attempt>_(second_opinion|document|design|report).md files with
#             neither a matching _stdout.log nor an AGENT line, counted as untokened calls
#   Local     LOCAL ledger lines: count of calls whose cmd is not project, ms per cmd/alias;
#             SCREEN … calls= summed into screen/gemma; no token count (energy model)
#   Findings  ledger lines "ADJUDICATED <file stem> reviewer=<r> sustained=<a> total=<b>",
#             plus "<ID> — SUSTAINED[-AS-MODIFIED]" lines in *adjudication*.md files no
#             ADJUDICATED line covers (a file with no "<ID> — <VERDICT>" line is unknown)
#   Session   ledger "BUDGET" lines (session_budget.sh): peak context; "resumed after
#             compaction" lines: resumes (compactions plus fresh-session re-entries)
# Missing values print "?" — unknown, not zero (prose-only adjudications count as unknown). Codex tokens are CLI-reported totals
# (subscription usage, not a price estimate).
set -u
exec "${CYCLE_PYTHON:?CYCLE_PYTHON is unset; export the profile\'s Python binding (hub-context.md)}" - "$@" <<'PY'
import collections, re, sys
from pathlib import Path

args, since, roots = sys.argv[1:], None, []
while args:
    a = args.pop(0)
    if a == '--since' and args and re.fullmatch(r'\d{4}-\d{2}-\d{2}', args[0]): since = args.pop(0)
    elif a.startswith('-'): sys.exit('usage: usage_report.sh [--since YYYY-MM-DD] <set or scratch dir>...')
    else: roots.append(Path(a))
if not roots: sys.exit('usage: usage_report.sh [--since YYYY-MM-DD] <set or scratch dir>...')

def sets(root):
    if (root / 'state.md').is_file(): return [root]
    found = []
    for d in sorted(p for p in root.glob('*') if p.is_dir() and not p.is_symlink()):
        if (d / 'state.md').is_file(): found.append(d)
        else: found += [e for e in sorted(d.glob('*')) if e.is_dir() and not e.is_symlink() and (e / 'state.md').is_file()]
    return found

def banner(text):
    block, n = {}, 0
    for line in text.splitlines():
        if line == '--------':
            n += 1
            if n == 2: break
            continue
        if n == 1 and ': ' in line:
            k, v = line.split(': ', 1); block[k] = v
    return block

def tokens(text):
    m = re.findall(r'(?m)^tokens used\n([0-9][0-9,]*)$', text)
    return int(m[-1].replace(',', '')) if m else None

OUT = re.compile(r'^(.+a\d+)_(second_opinion|document|design|report)\.md$')
AGENT = re.compile(r'(?m)^AGENT (\S+) (\S+) tokens=(\d+|\?)(?:[^\S\n]+ms=(\d+|\?))?')
LOCAL = re.compile(r'(?m)^LOCAL (\S+) (status|chat|summarise|embed|rank|project)/(gemma|embed|-) exit=(\d{1,3}) ms=(\d{1,9}|\?) sha=(?:[0-9a-f]{12}|-)$')
SCREEN = re.compile(r'(?m)^SCREEN (\S+) (clear|blocked|failed) files=\d+ hits=\d+ unscreened=\d+ calls=(\d{1,4}) ms=(\d{1,9}|\?)$')
ADJ = re.compile(r'(?m)^ADJUDICATED (\S+) reviewer=\S+ sustained=(\d+) total=(\d+)')
BUDGET = re.compile(r'(?m)^BUDGET \w+ context=(\d+)k')
SUST = re.compile(r'(?m)^\S+ — SUSTAINED(?:-AS-MODIFIED)?\b')
VERDICT = re.compile(r'(?m)^\S+ — [A-Z][A-Z-]+\b')
def lane_tok(t, n, u): return '?' if u == n else f'{t:,}' if u == 0 else f'≥{t:,}'
def fmt(v): return '?' if v is None else f'{v:,}'

rows, codex_lane, claude_lane = [], collections.defaultdict(lambda: [0, 0, 0]), collections.defaultdict(lambda: [0, 0, 0, 0, 0])
# Calls, failures, measured ms, records without ms, records.
local_lane = collections.defaultdict(lambda: [0, 0, 0, 0, 0])
seen = set()
for root in roots:
    for s in sets(root):
        if s.resolve() in seen: continue
        seen.add(s.resolve())
        if since and not (re.match(r'\d{4}-\d{2}-\d{2}', s.name) and s.name[:10] >= since): continue
        state = (s / 'state.md').read_text(errors='replace')
        kind = (re.search(r'(?m)^Cycle: (\S+)', state) or [None, s.parent.name])[1]
        ledger = state.split('## LEDGER', 1)[1] if '## LEDGER' in state else ''
        c_runs = c_tok = 0; c_unknown = False; stems = set()
        for log in sorted(s.glob('*_stdout.log')):
            text = log.read_text(errors='replace'); b = banner(text)
            stems.add(log.name[:-len('_stdout.log')])
            if 'model' not in b: continue
            t = tokens(text); lane = codex_lane[(b['model'], b.get('reasoning effort', '?'))]
            c_runs += 1; lane[0] += 1
            if t is None: c_unknown = True; lane[2] += 1
            else: c_tok += t; lane[1] += t
        agents = AGENT.findall(ledger); ids = {a for a, _, _, _ in agents}
        for _, name, tk, ms in agents:
            lane = claude_lane[name]; lane[0] += 1
            if tk == '?': lane[2] += 1
            else: lane[1] += int(tk)
            if ms in ('', '?'): lane[4] += 1
            else: lane[3] += int(ms)
        outs = {m[1] for f in s.iterdir() if (m := OUT.match(f.name))} - stems - ids
        if outs:
            lane = claude_lane['(untokened, pre-ledger)']
            lane[0] += len(outs); lane[2] += len(outs); lane[4] += len(outs)
        k_calls = len(agents) + len(outs)
        k_tok = None if outs or any(tk == '?' for _, _, tk, _ in agents) else sum(int(tk) for _, _, tk, _ in agents)
        local_calls = 0
        for _, cmd, alias, exit_code, ms in LOCAL.findall(ledger):
            lane = local_lane[f'{cmd}/{alias}']
            calls = int(cmd != 'project')
            local_calls += calls; lane[0] += calls
            lane[1] += int(exit_code) != 0; lane[4] += 1
            if ms == '?': lane[3] += 1
            else: lane[2] += int(ms)
        for _, verdict, calls, ms in SCREEN.findall(ledger):
            lane = local_lane['screen/gemma']
            local_calls += int(calls); lane[0] += int(calls)
            lane[1] += verdict == 'failed'; lane[4] += 1
            if ms == '?': lane[3] += 1
            else: lane[2] += int(ms)
        adj = {r: (int(a), int(b)) for r, a, b in ADJ.findall(ledger)}
        sustained, total = sum(a for a, _ in adj.values()), sum(b for _, b in adj.values())
        files = [f for f in s.glob('*adjudication*.md') if f.stem not in adj]
        if files: total = None
        for f in files:
            text = f.read_text(errors='replace')
            if VERDICT.search(text) and sustained is not None: sustained += len(SUST.findall(text))
            else: sustained = None
        if not adj and not files: sustained = total = None
        peaks = [int(x) for x in BUDGET.findall(ledger)]
        rows.append((s.name, kind, c_runs, None if c_unknown else c_tok, k_calls, k_tok, bool(outs),
                     sustained, total, f'{max(peaks)}k' if peaks else '?', ledger.count('resumed after compaction'), local_calls))

# Preserve the historical table when the selected sets have no local records.
local_header = ' local calls |' if local_lane else ''
print('| set | cycle | codex runs | codex tokens | claude calls | claude tokens | sustained/total | peak ctx | resumes |' + local_header)
print('|---|---|---:|---:|---:|---:|---:|---:|---:|' + ('---:|' if local_lane else ''))
for r in rows:
    print(f'| {r[0]} | {r[1]} | {r[2]} | {fmt(r[3])} | {r[4]}{"*" if r[6] else ""} | {fmt(r[5])} | {fmt(r[7])}/{fmt(r[8])} | {r[9]} | {r[10]} |' + (f' {r[11]} |' if local_lane else ''))
print(f'\n{len(rows)} sets. * = includes returned files with no AGENT ledger line (untokened). ≥ = lane total excludes untokened calls (tokens) or calls without ms (ms); ms is summed per call, not wall-clock.\n')
print('| codex lane (model, effort) | runs | tokens | runs without a token line |')
print('|---|---:|---:|---:|')
for (m, e), (n, t, u) in sorted(codex_lane.items()): print(f'| {m} {e} | {n} | {lane_tok(t, n, u)} | {u} |')
print('\n| claude lane (agent) | calls | tokens | calls untokened | ms | calls without ms |')
print('|---|---:|---:|---:|---:|---:|')
for name, (n, t, u, ms, um) in sorted(claude_lane.items()): print(f'| {name} | {n} | {lane_tok(t, n, u)} | {u} | {lane_tok(ms, n, um)} | {um} |')
if local_lane:
    print('\nLocal lane — tokens: n/a (energy model)')
    print('| local lane (cmd/alias) | calls | non-zero exits | ms | records without ms |')
    print('|---|---:|---:|---:|---:|')
    for name, (n, failed, ms, um, records) in sorted(local_lane.items()):
        calls = 'no call' if name.startswith('project/') else str(n)
        print(f'| {name} | {calls} | {failed} | {lane_tok(ms, records, um)} | {um} |')
PY
