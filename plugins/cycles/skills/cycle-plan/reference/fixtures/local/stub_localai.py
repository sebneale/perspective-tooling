#!/usr/bin/env python3
"""Offline client double: reads only explicit fixture/scratch paths; no networking."""
import json
import os
from pathlib import Path
import sys
import stat
import time

table = os.environ.get('STUB_TABLE')
case = json.loads(Path(table).read_text())[os.environ['STUB_CASE']] if table else {}
argv = sys.argv[1:]
log = Path(os.environ['STUB_LOG'])
records = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
stdin = sys.stdin.buffer.read() if argv[0] in {'chat', 'embed', 'rank'} else b''
env = {k: v for k, v in os.environ.items() if k.startswith(('LOCALAI_', 'VLLM_', 'WAKE_FIXTURE_')) or k in {'SSL_CERT_FILE', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE'}}
extra = {}
if argv[0] == 'wake':
    try:
        extra['stdin_character_device'] = stat.S_ISCHR(os.fstat(0).st_mode)
        extra['stdin_closed'] = False
    except OSError:
        extra.update(stdin_character_device=False, stdin_closed=True)
with log.open('a') as f:
    f.write(json.dumps({'argv': argv, 'stdin_read': argv[0] in {'chat', 'embed', 'rank'}, 'stdin': stdin.decode(), 'env': env, **extra}) + '\n')
if argv[0] == "chat" and os.getenv('STUB_BLOCK'):
    control = Path(os.environ['STUB_BLOCK'])
    control.touch()
    deadline = time.monotonic() + 15
    while not control.with_suffix('.release').exists():
        assert time.monotonic() < deadline
        time.sleep(.02)
if argv[0] == '--version':
    print('localai ' + case.get('version', '1.4.2'))
    sys.exit(case.get('version_exit', 0))
if argv[0] == 'wake':
    prior = sum(r['argv'][0] == 'wake' for r in records)
    exits = case.get('wake_exits', [0])
    time.sleep(case.get('wake_sleep', 0))
    print(argv[argv.index('--service') + 1] + ' ready')
    sys.exit(exits[min(prior, len(exits)-1)])
if argv[0] == 'status':
    seq = case.get('status_seq', [])
    prior = sum(r['argv'][0] == 'status' for r in records)
    if seq:
        case = dict(case, **seq[min(prior, len(seq)-1)])
    time.sleep(case.get('sleep', 0))
    if 'raw' in case:
        print(case['raw'])
        sys.exit(case.get('status_exit', 0))
    down = case.get('down', [])
    print(json.dumps(case.get('status_rows', [{'endpoint': name, 'model': 'fixture-' + name, 'healthy': name not in down} for name in ['gemma', 'embed', 'whisper', 'qwen']])))
    sys.exit(case.get('status_exit', 3 if down else 0))
prior = sum(r['argv'][0] in {'chat', 'embed', 'rank'} for r in records)
exits = case.get('exits', [0])
rc = exits[min(prior, len(exits)-1)]
if argv[0] == 'chat' and '--schema' in argv and Path(argv[argv.index('--schema')+1]).name == 'local-screen.schema.json':
    screen_records = [r for r in records if 'local-screen.schema.json' in ' '.join(r['argv'])]
    index = len(screen_records)
    exits = json.loads(os.environ.get('STUB_SCREEN_EXITS', '[0]'))
    rc = exits[min(index, len(exits)-1)]
    verdicts = os.environ.get('STUB_SCREEN_VERDICTS', 'clear').split(',')
    verdict = verdicts[min(index, len(verdicts)-1)]
    obj = {'verdict': verdict, 'classes': ['pii'] if verdict == 'sensitive' else [],
           'findings': [{'kind': 'person_name', 'line': 1, 'count': 1}] if verdict == 'sensitive' else []}
    print(json.dumps(obj))
    sys.exit(rc)
if argv[0] == 'chat':
    if '--schema' in argv:
        text = Path(os.environ['STUB_RESPONSE']).read_text()
    else:
        text = 'A short invented summary.\n'
    if case.get('raw_bad'):
        text = '{unfinished fixture'
    print(text, end='')
elif argv[0] == 'embed':
    for i, line in enumerate(stdin.decode().splitlines()):
        row = json.loads(line) if '--jsonl' in argv else {'text': line}
        row.update(index=i, embedding=[0.25, 0.75])
        print(json.dumps(row))
else:
    rows = []
    for i, line in enumerate(stdin.decode().splitlines()):
        row = json.loads(line) if line.startswith('{') else {'text': line}
        row.update(input_index=i, score=0.75)
        rows.append(row)
    print(json.dumps(rows))
print('fixture diagnostic; usage intentionally opaque', file=sys.stderr)
sys.exit(rc)
