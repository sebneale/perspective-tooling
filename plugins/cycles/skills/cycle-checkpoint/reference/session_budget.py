import datetime
import fcntl
import glob
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path


class BudgetUnknown(Exception):
    pass


def read_usage(stream):
    ctx, stamps, compactions = None, [], 0
    token_fields = ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens')
    latest_by_zone = {}
    idle = 0
    for raw in stream:
        try: e = json.loads(raw)
        except ValueError: continue
        if not isinstance(e, dict): continue
        boundary = e.get('type') == 'system' and e.get('subtype') == 'compact_boundary'
        t = e.get('timestamp')
        if isinstance(t, str):
            try:
                stamp = datetime.datetime.fromisoformat(t.replace('Z', '+00:00'))
                stamps.append(stamp)
                zone = stamp.tzinfo is not None
                latest = latest_by_zone.get(zone)
                if boundary and latest is not None and (stamp - latest).total_seconds() > 1800:
                    idle += 1
                latest_by_zone[zone] = max(stamp, latest) if latest is not None else stamp
            except ValueError: pass
        if boundary: compactions += 1
        u = (e.get('message') or {}).get('usage') if e.get('type') == 'assistant' and not e.get('isSidechain') else None
        if isinstance(u, dict):
            iterations = u.get('iterations')
            if isinstance(iterations, list):
                for entry in reversed(iterations):
                    if isinstance(entry, dict) and entry.get('type') == 'message':
                        counters = [entry.get(k) for k in token_fields]
                        if (any(n is not None for n in counters)
                                and all(n is None or (type(n) is int and n >= 0) for n in counters)):
                            u = entry
                        break
            ctx = sum(int(u.get(k) or 0) for k in token_fields)
    if ctx is None:
        raise BudgetUnknown('no assistant usage')
    stamps.sort()
    active = sum(g for g in ((b - a).total_seconds() for a, b in zip(stamps, stamps[1:])) if g <= 1800) / 3600
    return ctx, active, compactions, idle


def transcript(config, sid):
    if not re.fullmatch(r'[0-9A-Za-z-]{8,64}', sid):
        raise BudgetUnknown('no session id')
    paths = glob.glob(f'{glob.escape(config)}/projects/*/{sid}.jsonl')
    if len(paths) != 1:
        raise BudgetUnknown(f'transcript matches={len(paths)}')
    return Path(paths[0])


def read_session(config, sid):
    with open(transcript(config, sid), encoding='utf-8', errors='replace') as stream:
        return read_usage(stream)


def warn(config, sid, registry, checkpoint):
    soft = os.environ.get('CYCLE_BUDGET_SOFT', '250000')
    if not re.fullmatch(r'[0-9]+', soft):
        return
    threshold = int(soft)
    pointer = Path(registry, sid + '.path')
    state = pointer.with_suffix('.budget')
    with pointer.open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if lock.read().rstrip('\n') != checkpoint:
            return
        path = transcript(config, sid)
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            return
        size = info.st_size
        warned = False
        try:
            with state.open(encoding='ascii', errors='replace') as cached:
                match = re.fullmatch(r'(\d{1,20}) ([01])\n', cached.read(32))
            if match:
                previous = int(match[1])
                warned = match[2] == '1'
                if 0 <= size - previous < 100000:
                    return
        except FileNotFoundError:
            pass
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, encoding='utf-8', errors='replace') as stream:
            if not os.path.samestat(info, os.fstat(fd)):
                return
            try:
                context, *_ = read_usage(stream)
            except OSError:
                raise
            except Exception:
                # Cache an unusable transcript without changing its crossing state.
                above = warned
            else:
                above = context > threshold
        with tempfile.NamedTemporaryFile(dir=registry, mode='w', delete=False) as tmp:
            tmp.write(f'{size} {int(above)}\n')
        try:
            if not os.path.samestat(pointer.stat(), os.fstat(lock.fileno())):
                return
            os.replace(tmp.name, state)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        if above and not warned:
            line = f'CYCLE BUDGET soft context={round(context / 1000)}k — bring RESUME current and checkpoint now'
            print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PostToolUse', 'additionalContext': line}}))


def previous_context(setdir):
    if not setdir:
        return None
    previous = None
    ledger = False
    try:
        with (Path(setdir) / 'state.md').open(encoding='utf-8', errors='replace') as stream:
            for line in stream:
                if line.rstrip() == '## LEDGER':
                    ledger = True
                if ledger and (match := re.match(r'^BUDGET (?:ok|handoff) context=(-?\d+)k ', line)):
                    previous = int(match[1])
    except OSError:
        return None
    return previous


def budget(config, sid, cap_ctx, cap_h, setdir):
    cap_ctx, cap_h = int(cap_ctx), float(cap_h)
    ctx, active, compactions, idle = read_session(config, sid)
    k = round(ctx / 1000)
    previous = previous_context(setdir)
    delta = 'none' if previous is None else ('0k' if previous == k else f'{k - previous:+d}k')
    why = [r for r, hit in ((f'context>{cap_ctx // 1000}k', ctx > cap_ctx), (f'active>{cap_h:g}h', active > cap_h)) if hit]
    return (f"BUDGET {'handoff' if why else 'ok'} context={k}k active={active:.1f}h compactions={compactions} idle_compactions={idle} delta={delta}"
          + (f" reason={','.join(why)}" if why else ''))


if __name__ == '__main__':
    if sys.argv[1:2] == ['--warn']:
        try:
            warn(*sys.argv[2:])
        except (OSError, ValueError, TypeError, BudgetUnknown):
            pass
        sys.exit(0)
    try:
        print(budget(*sys.argv[1:]))
    except BudgetUnknown as exc:
        print(f'BUDGET unknown {exc}')
    except Exception:
        print('BUDGET unknown transcript unreadable')
