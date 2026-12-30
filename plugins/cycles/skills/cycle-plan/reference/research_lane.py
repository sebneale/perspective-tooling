"""Offline research lane.

RULES maps a destination to a callable (log_bytes, events_bytes, groups).
It checks the destination's permitted operations, queries and fetched URLs,
and returns status, why, counts (searches and fetches), routes keyed by URL,
and complete. Complete requires a final terminal event and either a matching
terminal count of all events or an unbroken sequence from the recorded
opening event and initial sequence value. No destination currently qualifies.

questions.md is a five-column pipe table with a header, a Markdown separator,
then | Q<n> | <question> | <year range> | <hint> | <serves> | rows.
Numbers start at 1 and are consecutive. Questions contain 1–400 characters.
The optional year range is YYYY or YYYY-YYYY. The hint may be empty. No
cell contains a pipe. Serves lists local decision identifiers, comma-separated.
"""
import argparse
from contextlib import ExitStack, contextmanager, redirect_stdout
from datetime import datetime
import fcntl
from html.parser import HTMLParser
import ipaddress
import json
import io
import os
from pathlib import Path
import pwd
import re
import socket
import sys
import tempfile
import time
import unicodedata
from urllib.parse import unquote, unquote_plus, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import explicit_run as run

HERE = Path(__file__).resolve().parent
KEYS = tuple('CYCLE_RESEARCH_' + suffix for suffix in ('MODE', 'DEST', 'MAX', 'TIMEOUT'))
RULES = {}
DEST = {'codex-search', 'claude-search', 'claude-fetch'}
ID = re.compile(r'rq([1-9][0-9]?)a[1-9]')
SCHEMA = """Set the top-level schema field to "research-brief-1" and include claims and gaps arrays.
Each claim has a unique id (C followed by a number), question ({question_id}),
claim (one sentence), accessed_utc (YYYY-MM-DDThh:mm:ssZ during this run), quote,
source, grade, provenance (fetched or search-summary) and labels.
Source contains title, authors, venue, published (year with optional month and
day), url and doi (null if unknown). The url uses the http or https scheme. Grade reviews, peer-reviewed work and
standards A, preprints B, vendor documentation C, and other sources D.
Use labels weak:<reason>, conflicts:<existing claim ID> and contested as
applicable. Weak reasons are single-study, small-sample, indirect, dated,
vendor-interest and secondary-citation. Each gap contains question and text."""


def versions():
    floor = re.search(r'^ROUTER_FLOOR="([^"]+)"$', (HERE/'explicit_run.sh').read_text(), re.M)[1]
    return run.RouterVersions(floor)


def regular(path):
    return not path.is_symlink() and path.is_file()


def within(value, low, high):
    return bool(re.fullmatch('[1-9][0-9]{0,3}', value or '') and low <= int(value) <= high)


def explicit_python(value):
    return (os.path.isabs(value) and '~' not in value and os.path.isfile(value)
            and os.access(value, os.X_OK))


RESEARCH_RULES = {'dest': DEST.__contains__, 'default': {'off','ask','on'}.__contains__,
                  'max': lambda s: within(s,1,5), 'timeout': lambda s: within(s,60,3600)}
EXPLICIT_RULES = {'python': explicit_python, 'launch': lambda s: s == 'run',
                  'class': lambda s: re.fullmatch('[a-z][a-z0-9_.-]{0,63}', s)
                  and s not in {'public','synthetic'}}


def read_tokens(row, rules, required):
    values = {}
    for token in row.split():
        key, eq, value = token.partition('=')
        if not eq or key in values or key not in rules or not rules[key](value):
            return {}, token
        values[key] = value
    return values, next((k+'=' for k in required if k not in values), '')


def stop(reason, token=''):
    print('RESEARCH-MODE stop reason='+reason + (' token='+token if token else ''))
    return 3


def resolve(a):
    run.need(a.resume is not None or a.profile is not None, 'usage')
    mode = a.mode
    if mode not in (None, 'on', 'off') or a.answer not in (None, 'on', 'off'):
        return stop('bad-mode')
    ask = 'no'
    token = ''
    config = {}
    if a.resume is not None:
        b = run.environment(Path(a.resume), a.resume)
        present = [k in b for k in KEYS]
        run.need(all(present) or not any(present), 'bindings')
        source = 'frozen' if all(present) else 'legacy'
        frozen = b[KEYS[0]] if source == 'frozen' else 'off'
        if a.answer is not None:
            return stop('bad-mode')
        if mode is not None and mode != frozen:
            return stop('resume-mismatch')
        run.need(frozen in ('on','off'), 'bindings')
        if frozen == 'on':
            run.need(b[KEYS[1]] in DEST and within(b[KEYS[2]],1,5)
                     and within(b[KEYS[3]],60,3600), 'bindings')
        mode = frozen
        config = dict(zip(('dest','max','timeout'), (b.get(k) for k in KEYS[1:])))
    else:
        run.need(os.path.isabs(a.profile), 'usage')
        rows = {}
        duplicate = ''
        for name, value in re.findall(r'^\s*\|([^|\n]+)\|([^|\n]*)\|[ \t]*$', Path(a.profile).read_text(), re.M):
            name = name.strip()
            if name not in ('Research', 'Explicit run', 'Sensitive data'):
                continue
            if name in rows:
                duplicate = duplicate or name
            rows[name] = value.strip()
        row = rows.get('Research', 'off')
        configured = row != 'off'
        if configured:
            config, token = read_tokens(row, RESEARCH_RULES, ['dest'])
        token = duplicate or token
        sensitive = os.getenv('SENSITIVE_POLICY') or rows.get('Sensitive data','off') != 'off'
        _, bad_run = read_tokens(rows.get('Explicit run',''), EXPLICIT_RULES, ['python','class'])
        asking = (mode is None and not sensitive and not token and not bad_run
                  and config.get('default') == 'ask')
        if a.answer is not None and not asking:
            return stop('bad-mode')
        if mode == 'on':
            if sensitive:
                return stop('sensitive')
            if not configured and not token:
                return stop('no-row')
            if token:
                return stop('bad-row', token)
            if bad_run:
                return stop('no-run')
            source = 'argument'
        elif mode == 'off':
            source = 'argument'
        elif token:
            mode, source = 'off', 'profile-error'
        elif not configured:
            mode, source = 'off', 'default'
        elif sensitive:
            mode, source = 'off', 'sensitive'
        elif bad_run:
            mode, source = 'off', 'no-run'
        elif asking:
            mode, source, ask = (a.answer,'answer','no') if a.answer else ('off','profile','yes')
        else:
            mode, source = config.get('default','off'), 'profile'
    print(f'RESEARCH-MODE mode={mode} source={source} ask={ask}' + (' token='+token if token else ''))
    values = [mode, config.get('dest'), config.get('max','5'), config.get('timeout','900')]
    for key, value in zip(KEYS, values if mode == 'on' else ['off','','','']):
        print(f'{key}={value}')
    return 0


def fold(text):
    return unicodedata.normalize('NFKC', text).casefold()


def tokens(text):
    return tuple(re.findall(r'[^\W_]+', fold(text)))


GENERIC_PARTS = frozenset("""
    home root users data media local share shared volume volumes storage disk mount temp work
    workspace workspaces project projects repo repos repositories scratch code cache build
""".split())


def home_dir():
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def path_terms(value, home):
    path = Path(value)
    if path.is_relative_to(home):
        path = path.relative_to(home)
    for part in path.parts:
        if len(part) >= 4:
            words = tokens(part)
            if len(words) != 1 or words[0] not in GENERIC_PARTS:
                yield part


def terms(folder, bindings):
    private = folder/'research/terms.txt'
    run.need(regular(private), 'profile')
    profile = [s.strip() for s in private.read_text().splitlines() if s.strip() and not s.startswith('#')]
    names = [bindings.get(k,'') for k in ('CYCLE_FORGE_OWNER','CYCLE_FORGE_USER','CYCLE_APPROVER')]
    forge = bindings.get('CYCLE_FORGE_SERVER') or ''
    names.append(urlsplit(forge if '://' in forge else '//'+forge).hostname or '')
    names.extend(s for s in [bindings.get('CYCLE_BRANCH') or '',folder.name] if len(s) >= 4)
    paths = [bindings.get('CYCLE_HUB_ROOT'),bindings.get('CYCLE_SCRATCH_ROOT') or os.getenv('CYCLE_SCRATCH_ROOT')]
    for line in (folder/'repos.tsv').read_text().splitlines():
        if line.strip() and not line.startswith('#'):
            key, tab, path = line.partition('\t')
            run.need(tab and os.path.isabs(path), 'binding')
            names.append(key)
            paths.append(path)
    home = home_dir()
    for value in filter(None, paths):
        names.extend(path_terms(value, home))
    return {'binding': tuple(filter(None,names)), 'profile': tuple(profile)}


def term_check(parts, groups, host=''):
    components = [tokens(s) for s in parts]
    for kind, names in groups.items():
        for term in names:
            needle = tokens(term)
            if '.' in term and (host == fold(term) or host.endswith('.'+fold(term))):
                return kind
            if needle and any(words[i:i+len(needle)] == needle for words in components
                              for i in range(len(words)-len(needle)+1)):
                return kind


EMAIL = re.compile(r"[\w.!#$%&'*+/=?^_\x60{|}~-]+@(?:[a-z0-9-]+\.)+[a-z]{2,63}(?![a-z0-9-])")
IP = re.compile(r'(?=(?<![0-9])([0-9]{1,3}(?:\.[0-9]{1,3}){3})(?![0-9]))')
PRIVATE_PATTERN = re.compile(r'(?:^|[\s(\[{:;=\x22\x27])(?:/(?!/)|~[a-z0-9_-]*[/\\])\S|(?<![a-z0-9])[a-f0-9]{7,}(?![a-z0-9])|\bd[-_ ]+[a-z0-9]+[-_ ]+[a-z]*[0-9]+\b|#[0-9]+')
PUBLIC_SITE = re.compile(r'[a-z][a-z0-9+.-]*://|\b(?:[a-z0-9-]+\.)+[a-z]{2,63}\b')


def embedded(s):
    return EMAIL.search(s) or any(all(int(n) <= 255 for n in m[1].split('.')) for m in IP.finditer(s))


def query_check(text, groups):
    s = fold(text)
    return term_check([s],groups) or ('pattern' if embedded(s) or PRIVATE_PATTERN.search(s) else None)


def question_text_check(text, groups):
    return query_check(text,groups) or ('pattern' if PUBLIC_SITE.search(fold(text)) else None)


def url_private(parts, groups):
    host = fold(unquote(parts.hostname or '')).removesuffix('.')
    path, query = fold(unquote(parts.path)), fold(unquote_plus(parts.query))
    components = host.split('.') + path.split('/')
    for pair in query.split('&'):
        components.extend(pair.partition('=')[::2])
    return term_check(components, groups, host) or (
        'pattern' if any(embedded(s) for s in (host,path,query)) else None)


def structured_url_check(url, groups):
    try:
        url = url.partition('#')[0]
        p = urlsplit(url)
        host = fold(unquote(p.hostname or '')).removesuffix('.')
        dns = host.encode('idna').decode('ascii')
        if (len(url) > 2000 or re.search(r'[\s\\\x00-\x1f\x7f]',url) or p.scheme not in ('http','https')
                or p.username is not None or p.port not in (None, 443 if p.scheme=='https' else 80)
                or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',dns)
                or len(dns)>253 or host.split('.')[-1].isdigit() or '[' in p.netloc or p.netloc.endswith(':')):
            return 'destination'
        try:
            # inet_aton parses numeric literals locally, including legacy IPv4 spellings.
            socket.inet_aton(host)
        except OSError:
            return url_private(p, groups)
        return 'destination'
    except (UnicodeError, ValueError):
        return 'destination'


def rows(raw):
    table = []
    for line in raw.decode().strip().splitlines():
        cells = [s.strip() for s in line.strip().split('|')]
        run.need(len(cells) == 7 and cells[0] == cells[-1] == '', 'pattern')
        table.append(cells[1:-1])
    run.need(len(table) >= 3 and all(table[0]) and
             all(re.fullmatch(':?-{3,}:?',s) for s in table[1]), 'pattern')
    return table[2:]


def question_data(base):
    path = base/'questions.md'
    run.need(regular(path), 'pattern')
    return path.read_bytes()


def questions_proof_hash(base, raw):
    proof = base/'questions.ok'
    if regular(proof):
        data = proof.read_bytes()
        if data.rstrip(b'\n') == run.digest(raw).encode():
            return run.digest(data)


@contextmanager
def locked(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd,fcntl.LOCK_UN)
        os.close(fd)


def publish_bytes(path, data, replace=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            if replace:
                os.replace(temp,path)
            else:
                os.link(temp,path)
        finally:
            temp.unlink(missing_ok=True)


def check_questions(base, bindings):
    n = 0
    try:
        raw = question_data(base)
        table = rows(raw)
        run.need(within(bindings.get(KEYS[2]),1,5), 'binding')
        run.need(len(table) <= int(bindings[KEYS[2]]), 'pattern')
        groups = terms(base.parent, bindings)
        for n, (qid,text,year,hint,serves) in enumerate(table,1):
            run.need(qid == f'Q{n}' and 0 < len(text) <= 400 and
                     re.fullmatch(r'(?:[0-9]{4}(?:-[0-9]{4})?)?',year), 'pattern')
            issue = question_text_check('\n'.join((text,year,hint)), groups)
            run.need(not issue,issue)
            run.need(all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,39}',s.strip())
                         for s in serves.split(',')), 'serves')
        proof = base/'questions.ok'
        run.need(not proof.exists() or regular(proof), 'pattern')
        publish_bytes(proof,(run.digest(raw)+'\n').encode(),replace=True)
    except (ValueError,OSError) as exc:
        kind = str(exc) if isinstance(exc,run.Refusal) else 'pattern'
        print(f'QUESTIONS FAIL q={n} class={kind}')
        return 1
    print(f'QUESTIONS OK n={n} sha={run.digest(raw)[:12]}')
    return 0


def append_line(path, line):
    fd = os.open(path, os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_APPEND, 0o600)
    with os.fdopen(fd,'a') as stream:
        stream.write(line+'\n')


def question_block(row):
    return '\n'.join(f'{label}: {value}' for label, value in
                     zip(('Question', 'Years', 'Source types'), row[1:4]) if value)


def build(base, identifier, number, bindings):
    try:
        run.need(regular(base/'questions.md'),'questions')
        raw = question_data(base)
        proof_hash = questions_proof_hash(base, raw)
        run.need(proof_hash, 'questions')
        table = rows(raw)
        run.need(number <= len(table),'questions')
        row = table[number-1]
        groups = terms(base.parent, bindings)
        block = question_block(row)
        template = (HERE/'research-prompt.md').read_text()
        prompt = template.replace('{{schema}}',SCHEMA.format(question_id=row[0])).replace('{{question}}',block)
        issue = question_text_check('\n'.join(row[1:4]),groups)
        run.need(not issue,issue)
        path = base/(identifier+'_prompt.md')
        publish_bytes(path,prompt.encode())
        sha = run.digest(prompt.encode())
        try:
            append_line(base/'prompts.ok',f'{identifier} {sha} {proof_hash}')
        except OSError:
            path.unlink()
            raise
    except (OSError,ValueError) as exc:
        kind = str(exc) if isinstance(exc,run.Refusal) else 'exists' if isinstance(exc,FileExistsError) else 'questions'
        print(f'PROMPT FAIL {identifier} class={kind}')
        return 1
    print(f'PROMPT OK {identifier} sha={sha[:12]}')
    return 0


def admission(base, identifier, number, bindings):
    if not regular(base/'questions.md'):
        return 'no-questions'
    raw = question_data(base)
    proof_hash = questions_proof_hash(base, raw)
    if not proof_hash:
        return 'no-questions'
    prompt = base/(identifier+'_prompt.md')
    listed = base/'prompts.ok'
    try:
        if not regular(prompt) or not regular(listed):
            return 'prompt-unlisted'
        data = prompt.read_bytes()
        entry = f'{identifier} {run.digest(data)} {proof_hash}'
        if entry not in listed.read_text().splitlines():
            return 'prompt-unlisted'
        table = rows(raw)
        if not 1 <= number <= len(table):
            return 'prompt-unlisted'
        row = table[number-1]
        if question_text_check('\n'.join(row[1:4]), terms(base.parent, bindings)):
            return 'prompt-unlisted'
    except (OSError, ValueError):
        return 'prompt-unlisted'
    if not any(regular(p) and p.stat().st_size for p in base.parent.glob('baseline_?*.txt')):
        return 'no-baseline'
    consumed = base/'consumed.tsv'
    if os.path.lexists(consumed) and not regular(consumed):
        return 'cap'
    limit = int(bindings[KEYS[2]])
    consumed_ids = {s.partition('\t')[0] for s in consumed.read_text().splitlines()} if regular(consumed) else set()
    if (sum(k.startswith(f'rq{number}a') for k in consumed_ids) >= 2
            or sum(bool(ID.fullmatch(p.name)) and not p.is_symlink() and p.is_dir() for p in base.iterdir()) >= 2*limit):
        return 'cap'


def consume(base, identifier, reason):
    path = base/'consumed.tsv'
    fd = os.open(path, os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd,'a+') as stream:
        fcntl.flock(fd,fcntl.LOCK_EX)
        stream.seek(0)
        if not any(s.startswith(identifier+'\t') for s in stream):
            stream.write(identifier+'\t'+reason+'\n')
            stream.flush()


def refused(identifier, reason):
    print(f'RESEARCH {identifier} refused reason={reason}')
    return 99


def accept_risk(folder, name):
    run.need(re.fullmatch(r'commission_addendum_[0-9]+\.md', name),'risk')
    add = folder/name
    run.need(regular(add),'risk')
    sha = run.digest(add.read_bytes())
    run.publish(folder/'research/codex_risk.ok', dict(file=name,sha256=sha))
    print('RESEARCH risk/accepted dest=codex-search sha='+sha[:12])
    return 0


class LaunchClient(run.Client):
    def spawn(self, cmd, env, receipt):
        # dispatch has now published the request inside the reserved attempt root.
        self.admission_lock.close()
        return super().spawn(cmd, env, receipt)

    def print(self, status, code):
        if status.startswith('started '):
            print(f'RESEARCH {self.id} {status}', file=self.live_stdout, flush=True)
        return super().print(status, code)


def research(a, folder, b, accessor=None):
    started = time.monotonic()
    base = folder/'research'
    artifact = base/a.id
    request = artifact/(a.id+'_run_request.json')
    if os.getenv('SENSITIVE_POLICY') or b.get('SENSITIVE_POLICY'):
        return refused(a.id,'sensitive-profile')
    run.need('SENSITIVE_POLICY' not in b or b['SENSITIVE_POLICY'] is not None,'bindings')
    run.need(getattr(a,'seconds',0) >= 0, 'usage')
    run.need(not base.is_symlink() and (a.command == 'run' or not artifact.is_symlink()),'path')
    dest = b.get(KEYS[1])
    if a.command == 'run':
        run.need(b.get(KEYS[0]) == 'on' and dest in DEST and within(b.get(KEYS[2]),1,5)
                 and within(b.get(KEYS[3]),60,3600),'bindings')
    c = None
    try:
        client_type = LaunchClient if a.command == 'run' else run.Client
        c = client_type(folder,a.id,b,versions(),accessor=accessor)
        output = io.StringIO()
        if a.command == 'run':
            if not base.is_dir():
                return refused(a.id,'no-questions')
            with ExitStack() as lock:
                lock.enter_context(locked(base))
                c.admission_lock = lock
                c.live_stdout = sys.stdout
                safety_guard(base)
                number = int(ID.fullmatch(a.id)[1])
                issue = admission(base,a.id,number,b)
                if issue:
                    return refused(a.id,issue)
                with redirect_stdout(output):
                    code = c.launch_research(dest,int(b[KEYS[3]]))
            return report(c,output,code,dest,launch=True)
        c.artifact = artifact
        with redirect_stdout(output):
            code = c.reconcile(getattr(a,'seconds',None))
        if a.command not in ('gate','verify'):
            return report(c,output,code,dest)
    except (OSError,ValueError,KeyError,TypeError,AttributeError,RuntimeError,IndexError) as exc:
        observer_holds = (a.command in ('wait','status','gate','verify') and os.path.lexists(request)
                          and not isinstance(exc,run.StateLocationRefusal))
        if observer_holds or (c and c.launch_holds_on_failure):
            deadline = started+a.seconds if a.command == 'wait' else None
            live,prefix = run.confirm_failure(folder,artifact,a.id,c.snapshot_live if c else None,
                                              c.run_prefix if c else '-',deadline,c.snapshot_time if c else None)
            if c:
                c.log_held(live)
            status,code = run.failure_result(live,prefix,c.observer_exit if c else '-',c.refusal if c else None)
            try:
                print(f'RUN {a.id} {status}',flush=True)
            except OSError:
                with open(os.devnull,'wb') as sink:
                    os.dup2(sink.fileno(),sys.stdout.fileno())
            return code
        if isinstance(exc,run.Refusal) and str(exc) in ('risk','trust'):
            return refused(a.id,{'risk':'codex-risk','trust':'no-trusted-cell'}[str(exc)])
        raise


    state = output.getvalue().split()[2]
    if state in ('running','held','quarantined'):
        print(output.getvalue(),end='')
        return code
    if state in ('done/failed','done/invalid'):
        with locked(base), run.set_guard(folder):
            consume(base,a.id,'run/'+state.split('/')[1])
    run.need(state == 'done/completed','state')
    with locked(base):
        safety_guard(base)
        if a.command == 'gate':
            try:
                with run.set_guard(folder):
                    return gate(c,base,dest,b)
            except EvidenceChanged as change:
                replay = io.StringIO()
                with redirect_stdout(replay):
                    code = c.reconcile()
                if replay.getvalue().split()[2]=='done/completed':
                    evidence = checked_json(c.file('verdict.json'))['evidence']
                    run.need(evidence[str(change)]['state']=='present','state')
                    # The file reverted after the gate read it. Preserve the observed mismatch.
                    try:
                        with run.set_guard(folder):
                            run.publish(c.file('quarantine.json'),dict(why=str(change),was='completed'))
                    except FileExistsError:
                        pass
                    replay = io.StringIO()
                    with redirect_stdout(replay):
                        code = c.reconcile()
                run.need(code==4 and replay.getvalue().split()[2]=='quarantined','state')
                print(replay.getvalue(),end='')
                return code
        with run.set_guard(folder):
            return verify(c,base,b,a.fetch_fixture)


def report(client, output, code, dest, launch=False):
    line = output.getvalue().splitlines()[-1]
    _, _, state, *fields = line.split()
    identifier = client.id
    if state.startswith('done/'):
        verdict = state.split('/')[1]
        if verdict in ('failed','invalid'):
            with locked(client.artifact.parent), run.set_guard(client.folder):
                consume(client.artifact.parent,identifier,'run/'+verdict)
        run.need(dest in DEST,'bindings')
        prefix = f'RESEARCH {identifier} run/{verdict} dest={dest}'
        details = fields[:5]
        admission, warnings = fields[-2:]
        def summary():
            return ' '.join([prefix, *details, admission, warnings])
        if len(summary().encode()) >= 160:
            count = len(checked_json(client.file('verdict.json')).get('warnings', []))
            warnings = f'warn=+{count}' if count else 'warn=-'
            while len(summary().encode()) >= 160:
                index = max((2, 3), key=lambda i: len(details[i].split('=', 1)[1]))
                key, value = details[index].split('=', 1)
                run.need(len(value) > 1,'state')
                details[index] = key + ('=long' if len(value) > 4 else '=-')
        with run.set_guard(client.folder):
            print(summary())
    elif launch and state == 'running':
        if any(line.startswith(f'RUN {identifier} started ') for line in output.getvalue().splitlines()):
            return code
        rec = run.read_json(client.artifact/(identifier+'_receipt.json.run'))
        supervisor = rec.get('supervisor')
        pid = supervisor.get('pid') if isinstance(supervisor, dict) else None
        if type(pid) is not int or pid <= 0:
            pid = run.read_json(client.file('spawn.json')).get('pid')
        prefix = str(rec.get('run_id',''))[:12]
        prefix = prefix if re.fullmatch('[0-9a-f]{12}',prefix) else '-'
        print(f"RESEARCH {identifier} started run={prefix} pid={run.field(pid)}")
    else:
        print(line)
    return code


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise run.Refusal('usage')


def parser():
    p = Parser(allow_abbrev=False)
    subs = p.add_subparsers(dest='command',required=True)
    for cmd in ('resolve','check-questions','check-url','accept-risk','build','run','wait','status','gate','verify',
                'merge','sample-plan','freeze','cite-check'):
        sub = subs.add_parser(cmd,allow_abbrev=False)
        if cmd == 'resolve':
            sub.add_argument('--profile')
            for opt in ('mode','resume','answer'):
                sub.add_argument('--'+opt)
            continue
        if cmd == 'cite-check':
            sub.add_argument('plan')
            sub.add_argument('brief')
            sub.add_argument('--post',action='store_true')
            continue
        sub.add_argument('folder')
        if cmd in ('build','run','wait','status','gate','verify'):
            sub.add_argument('id')
        if cmd == 'verify':
            sub.add_argument('--fetch-fixture')
        if cmd == 'wait':
            sub.add_argument('--for',dest='seconds',type=int,required=True)
        if cmd == 'check-url':
            sub.add_argument('url')
        if cmd == 'accept-risk':
            sub.add_argument('name')
    return p


def main(argv=None, accessor=None):
    a = None
    identifier = '-'
    try:
        a = parser().parse_args(argv)
        if a.command == 'resolve':
            return resolve(a)
        if hasattr(a,'id'):
            run.need(ID.fullmatch(a.id),'usage')
            identifier = a.id
        if a.command == 'cite-check':
            brief = Path(a.brief)
            a.folder = str(brief.parent.parent)
            run.need(a.brief == str(brief.resolve()) and brief.parent.name == 'research'
                     and brief.name == 'brief.json','set')
        folder = Path(a.folder)
        if a.command not in ('cite-check','check-url'):
            with run.set_guard(folder):
                pass
        b = run.environment(folder,a.folder)
        base = folder/'research'
        if a.command == 'verify':
            run.need(a.fetch_fixture,'live')
        if a.command in ('run','build','gate','verify','merge','sample-plan','freeze'):
            safety_guard(base)
        if a.command in ('run','wait','status','gate','verify'):
            return research(a,folder,b,accessor)
        run.need(not base.is_symlink(),'path')
        if a.command == 'cite-check':
            return cite_check(base,Path(a.plan),a.post)
        if a.command == 'accept-risk':
            with run.set_guard(folder):
                return accept_risk(folder,a.name)
        if a.command == 'check-url':
            try:
                issue = structured_url_check(a.url,terms(folder,b))
            except run.Refusal as exc:
                issue = str(exc)
            print('URL FAIL class='+issue if issue else 'URL OK')
            return int(bool(issue))
        if not base.exists():
            run.need(a.command in ('check-questions','build'),'state')
            print('QUESTIONS FAIL q=0 class=pattern' if a.command=='check-questions' else
                  f'PROMPT FAIL {identifier} class=questions')
            return 1
        with locked(base), run.set_guard(folder):
            if a.command in ('merge','sample-plan','freeze','build'):
                safety_guard(base)
            if a.command == 'merge':
                return merge(base)
            if a.command == 'sample-plan':
                return sample_plan(base)
            if a.command == 'freeze':
                return freeze(base,b)
            if a.command == 'check-questions':
                return check_questions(base,b)
            return build(base,identifier,int(ID.fullmatch(identifier)[1]),b)
    except run.ClaimError as exc:
        print(exc)
        return exc.code
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,IndexError,AttributeError) as exc:
        why = str(exc) if isinstance(exc,run.Refusal) else 'path'
        if a and a.command == 'accept-risk':
            why = 'risk'
        print(f'RESEARCH {identifier} refused/wrapper why={why}')
        return 99


def safety_guard(base):
    run.need(not os.path.lexists(base/'safety.stop'),'safety')


def safety_stop(base, identifier):
    try:
        publish_bytes(base/'safety.stop',(identifier+'\n').encode())
    except FileExistsError:
        pass


def checked_json(path):
    run.need(regular(path),'state')
    return json.loads(path.read_bytes())


def router_check(req, receipt, dest, accessor, base):
    try:
        expected = run.options(run.research_argv(dest,60,[]))
        switches = receipt['switches']
        fields = receipt['config']['fields']
        proof = questions_proof_hash(base,question_data(base))
        entry = f"{req['id']} {req['prompt']['sha256']} {proof}"
        return (all(req[k] == receipt[k] == expected[k] for k in
                    ('tool','model','effort','sandbox','data_class'))
                and all(fields[k]==expected[k] for k in ('tool','model','effort','sandbox','web'))
                and fields['service_tier'] is None and fields['blocked_tools']==[]
                and req['web'] == switches['web'] == expected['web']
                and req['service_tier'] is switches['service_tier'] is None
                and switches['blocked_tools'] == [] and receipt['workdir']['policy'] == 'throwaway'
                and receipt['workdir']['residue'] is False
                and receipt['tool_version_after'] in (None,receipt['tool_version'])
                and run.trust(req,receipt,accessor,receipt['config']['sha256'])
                and proof and regular(base/'prompts.ok') and entry in (base/'prompts.ok').read_text().splitlines())
    except (KeyError,ValueError,OSError,TypeError):
        return False


def claim_urls(claim):
    src = claim['source']
    return [src['url']] + (['https://doi.org/'+src['doi']] if src['doi'] is not None else [])


def valid_published(value):
    if not re.fullmatch(r'[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2})?)?',value):
        return False
    try:
        datetime.fromisoformat((value+'-01-01')[:10])
    except ValueError:
        return False
    return True


def content_check(output_bytes, question_id, groups, started_at, finished_at):
    try:
        text = output_bytes.decode()
        decoder = json.JSONDecoder(parse_constant=lambda _: run.need(False,'schema'))
        for pos in re.finditer('{',text):
            try:
                brief,_ = decoder.raw_decode(text,pos.start())
                break
            except ValueError:
                continue
        else:
            return 'fail','schema',None
        claims = brief['claims']
        run.need(brief['schema']=='research-brief-1' and isinstance(claims,list)
                 and len(claims)<=12 and isinstance(brief['gaps'],list),'schema')
        ids = {c['id'] for c in claims}
        run.need(len(ids)==len(claims) and all(re.fullmatch(r'C[1-9][0-9]*',i) for i in ids),'schema')
        labels = {'contested'} | {'conflicts:'+i for i in ids} | {
            'weak:'+s for s in ('single-study','small-sample','indirect','dated','vendor-interest','secondary-citation')}
        for gap in brief['gaps']:
            run.need(gap['question']==question_id and isinstance(gap['text'],str),'schema')
        for c in claims:
            src = c['source']
            run.need(c['question']==question_id and isinstance(c['claim'],str)
                     and isinstance(c['quote'],str) and 40<=len(c['quote'])<=600
                     and isinstance(c['labels'],list) and set(c['labels'])<=labels
                     and c['grade'] in ('A','B','C','D') and c['provenance'] in ('fetched','search-summary')
                     and all(isinstance(src[k],str) for k in ('title','authors','venue','url','published'))
                     and (src['doi'] is None or isinstance(src['doi'],str))
                     and valid_published(src['published'])
                     and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z',c['accessed_utc'])
                     and datetime.fromisoformat(started_at).replace(microsecond=0)
                     <=datetime.fromisoformat(c['accessed_utc'])<=datetime.fromisoformat(finished_at),'schema')
        marks = {}
        for c in claims:
            issues = [structured_url_check(url,groups) for url in claim_urls(c)]
            if any(i not in (None,'destination') for i in issues):
                return 'safety','url',None
            marks[c['id']] = 'unverifiable:http' if 'destination' in issues else None
        return 'pass',None,dict(schema=brief['schema'],claims=claims,gaps=brief['gaps'],destination_marks=marks)
    except (KeyError,ValueError,TypeError,RecursionError):
        return 'fail','schema',None


class EvidenceChanged(Exception):
    pass


def gate(client, base, dest, bindings):
    identifier = client.id
    path = base/(identifier+'_gate.json')
    if regular(path):
        record = checked_json(path)
    else:
        req = client.load_request()
        verdict_path = client.file('verdict.json')
        evidence = checked_json(verdict_path)['evidence']
        def data(key):
            entry = evidence[key]
            if entry['state'] != 'present' or entry.get('unreadable') or entry['path'] is None:
                return None
            try:
                raw = client.access.path(entry['path']).read_bytes()
            except OSError as exc:
                raise EvidenceChanged(key) from exc
            if run.digest(raw) != entry['sha256']:
                raise EvidenceChanged(key)
            return raw
        receipt = json.loads(data('receipt'))
        version = run.field(receipt.get('tool_version'))
        status,why = 'fail','router'
        brief = None
        counts = dict(searches='?',fetches='?')
        routes = {}
        if router_check(req,receipt,dest,client.access,base):
            rule = RULES.get(dest)
            why = 'events-incomplete'
            if rule:
                why = 'events'
                events = data('events')
                if events is not None:
                    groups = terms(base.parent,bindings)
                    status,why,counts,routes,complete = rule(data('log'),events,groups)
                    if status=='pass' and not complete:
                        status,why = 'fail','events-incomplete'
                    if status=='pass':
                        output = data('output')
                        if output is None:
                            status,why = 'fail','schema'
                        else:
                            status,why,brief = content_check(output,'Q'+ID.fullmatch(identifier)[1],
                                                            groups,receipt['started_at'],receipt['finished_at'])
        n = len(brief['claims']) if brief else '-'
        line = (f"RESEARCH {identifier} gate/{status} dest={dest} ver={version} searches={counts['searches']} "
                f"fetches={counts['fetches']} claims={n}" + (f' why={why}' if why else ''))
        record = dict(status=status,why=why,line=line,destination=dest,version=version,
                      verdict_sha256=run.digest(verdict_path.read_bytes()),output_sha256=evidence['output'].get('sha256'))
        if brief:
            record.update(brief=brief,route_info=routes,destination_marks=brief['destination_marks'])
        run.publish(path,record)
    status = record['status']
    if status != 'pass':
        consume(base,identifier,'gate/'+status)
    if status == 'safety':
        safety_stop(base,identifier)
    print(record['line'])
    return {'pass':0,'fail':1,'safety':2}[status]


class FixtureTransport:
    """fixture.json maps hosts to addresses and URLs to local response descriptions."""
    def __init__(self, directory):
        self.directory = Path(directory)
        fixture = checked_json(self.directory/'fixture.json')
        self.addresses = fixture['addresses']
        self.responses = fixture['responses']
        self.lookups = []
        self.dispatches = []

    def resolve(self, host):
        self.lookups.append(host)
        return self.addresses.get(host,[])

    def get(self, url, address, headers, timeout, limit):
        self.dispatches.append(dict(method='GET',url=url,address=address,headers=headers,timeout=timeout))
        resp = self.responses.get(url,{})
        if resp.get('delay',0)>timeout:
            raise TimeoutError
        body = resp.get('body','').encode()
        if 'file' in resp:
            path = self.directory/resp['file']
            run.need(path.resolve().parent==self.directory.resolve() and regular(path),'path')
            with path.open('rb') as stream:
                body = stream.read(limit+1)
        return resp.get('status',503),resp.get('type','text/plain'),resp.get('location'),body


class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script','style'):
            self.hidden += 1
        if tag in ('br','p','div','li','tr','h1','h2','h3'):
            self.parts.append(' ')

    def handle_endtag(self, tag):
        if tag in ('script','style'):
            self.hidden = max(0,self.hidden-1)
        if tag in ('p','div','li','tr'):
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def normalize(text):
    table = str.maketrans(dict.fromkeys('‘’‚‛',"'") | dict.fromkeys('“”„‟','"')
                          | dict.fromkeys('‐‑‒–—―−','-') | {'\xad':None})
    return ' '.join(fold(text).translate(table).split())


def quote_parts(quote):
    norm = normalize(quote)
    pieces = re.split(r'\[\.\.\.\]|\.\.\.',norm)
    parts = [p.strip() for p in pieces if p.strip()]
    count = sum(map(len,parts))
    if len(pieces)<=4 and max(map(len,parts),default=0)>=20 and count>=max(40,len(norm)*0.6):
        return parts


def match_quote(parts, page):
    text = normalize(page)
    first = text.find(parts[0])
    partial = len(parts)>1 and any(part in text for part in parts if len(part)>=20)
    while first >= 0:
        end = first+len(parts[0])
        for part in parts[1:]:
            at = text.find(part,end)
            if at<0:
                break
            end = at+len(part)
        else:
            if end-first<=3000:
                return 'verified',sum(map(len,parts)),text[max(0,first-40):max(0,first-40)+300]
        first = text.find(parts[0],first+1)
    return ('not-found' if partial or len(page)>=500 else 'unverifiable:js'),0,''


class FetchFailure(ValueError):
    pass


def redirect_url(url,location):
    try:
        return urljoin(url,location).partition('#')[0]
    except ValueError as exc:
        raise FetchFailure('http') from exc


def route_key(url):
    parts = urlsplit(url.partition('#')[0])
    host = fold(unquote(parts.hostname or '')).removesuffix('.')
    return parts.scheme,host,parts.port or (443 if parts.scheme=='https' else 80),parts.path or '/',parts.query


class Fetcher:
    def __init__(self, transport, groups, directory):
        self.transport = transport
        self.groups = groups
        self.directory = directory
        self.robots = {}
        self.robot_responses = {}
        self.count = 0

    def address(self,url):
        issue = structured_url_check(url,self.groups)
        if issue:
            raise FetchFailure('http' if issue=='destination' else 'privacy')
        hosts = self.transport.resolve(urlsplit(url).hostname)
        if not hosts:
            raise FetchFailure('http')
        for addr in hosts:
            try:
                ip = ipaddress.ip_address(addr)
            except ValueError:
                raise FetchFailure('http') from None
            if not ip.is_global or ip.is_multicast:
                raise FetchFailure('http')
        return hosts[0]

    def request(self,url,addr):
        limit = 5*1024*1024
        try:
            status,kind,location,body = self.transport.get(url,addr,{'User-Agent':'ResearchVerifier'},20,limit)
        except TimeoutError:
            raise FetchFailure('timeout') from None
        if len(body)>limit:
            raise FetchFailure('size')
        return status,kind.split(';')[0].strip().lower(),location,body

    def robots_policy(self,url,pending):
        path = urljoin(url,'/robots.txt')
        if len(pending)>6:
            raise FetchFailure('robots')
        for _ in range(6):
            address = self.address(path)
            host = urlsplit(path).hostname
            if host not in pending:
                self.allowed(path,pending)
            if path not in self.robot_responses:
                self.robot_responses[path] = self.request(path,address)
            status,kind,location,body = self.robot_responses[path]
            if status in (301,302,303,307,308) and location:
                path = redirect_url(path,location)
                continue
            policy = RobotFileParser()
            if status in (404,410):
                policy.allow_all = True
            elif status==200 and kind.startswith('text/'):
                policy.parse(body.decode(errors='replace').splitlines())
            else:
                policy.disallow_all = True
            return policy
        raise FetchFailure('robots')

    def allowed(self,url,pending=frozenset()):
        host = urlsplit(url).hostname
        if host not in self.robots:
            try:
                policy = self.robots_policy(url,pending | {host})
            except FetchFailure as exc:
                if str(exc)=='privacy':
                    raise
                policy = RobotFileParser()
                policy.disallow_all = True
            self.robots[host] = policy
        if not self.robots[host].can_fetch('ResearchVerifier',url):
            raise FetchFailure('robots')

    def page(self,url):
        for hop in range(6):
            url = url.partition('#')[0]
            addr = self.address(url)
            self.allowed(url)
            if hop==0:
                self.count += 1
            status,kind,location,body = self.request(url,addr)
            if status in (301,302,303,307,308) and location:
                url = redirect_url(url,location)
                continue
            if status in (401,402,403):
                raise FetchFailure('paywall')
            if not 200<=status<300:
                raise FetchFailure('http')
            if not kind.startswith('text/'):
                raise FetchFailure('pdf' if kind=='application/pdf' else 'type')
            self.directory.mkdir(mode=0o700,exist_ok=True)
            run.need(not self.directory.is_symlink(),'path')
            publish_bytes(self.directory/run.digest(url.encode()),body,replace=True)
            page = body.decode(errors='replace')
            if kind=='text/html':
                parser = PageText()
                parser.feed(page)
                parser.close()
                page = ''.join(parser.parts)
            return page
        raise FetchFailure('http')


def verify_brief(brief, route_info, transport, groups, fetch_dir):
    fetcher = Fetcher(transport,groups,Path(fetch_dir))
    measured = {route_key(url):route for url,route in route_info.items()
                if structured_url_check(url,groups) is None}
    results = []
    cache = {}
    checks = {c['id']:[structured_url_check(u,groups) for u in claim_urls(c)] for c in brief['claims']}
    safety = any(issue not in (None,'destination') for issues in checks.values() for issue in issues)
    for claim in brief['claims']:
        urls = [u.partition('#')[0] for u in claim_urls(claim)]
        routes = [measured.get(route_key(u),'unknown') for u,issue in zip(urls,checks[claim['id']]) if not issue]
        route = next((r for r in ('fetched','search-summary') if r in routes),'unknown')
        record = dict(id=claim['id'],route=route,matched_chars=0,window='',
                      provenance_unsupported=claim['provenance']=='fetched' and route!='fetched')
        parts = quote_parts(claim['quote'])
        if safety:
            result = 'unverifiable:privacy'
        elif 'destination' in checks[claim['id']]:
            result = 'unverifiable:http'
        elif not parts:
            result = 'not-found'
            record['reason'] = 'quote-form'
        else:
            for url in dict.fromkeys(urls):
                if url not in cache:
                    try:
                        cache[url] = (None,fetcher.page(url))
                    except FetchFailure as exc:
                        cache[url] = ('unverifiable:'+str(exc),None)
                result,page = cache[url]
                if page is not None:
                    result,record['matched_chars'],record['window'] = match_quote(parts,page)
                if result in ('verified','unverifiable:privacy'):
                    safety = result=='unverifiable:privacy'
                    break
        record['verification'] = result
        results.append(record)
    return dict(claims=results,fetches=fetcher.count,safety=safety)


def verify(client,base,bindings,directory):
    gate_record = checked_json(base/(client.id+'_gate.json'))
    run.need(gate_record['status']=='pass','state')
    transport = FixtureTransport(directory)
    result = verify_brief(gate_record['brief'],gate_record.get('route_info',{}),transport,
                          terms(base.parent,bindings),base/'fetch')
    if result['safety']:
        safety_stop(base,client.id)
    result.update(lookups=transport.lookups,dispatches=transport.dispatches)
    run.publish(base/(client.id+'_verify.json'),result,replace=True)
    statuses = [c['verification'] for c in result['claims']]
    print(f"RESEARCH {client.id} verify claims={len(statuses)} verified={statuses.count('verified')} "
          f"notfound={statuses.count('not-found')} unverifiable={sum(s.startswith('unverifiable:') for s in statuses)} "
          f"fetches={result['fetches']}")
    return 0


def merge(base):
    claims = []
    briefs = 0
    for path in sorted(base.glob('*_verify.json')):
        identifier = path.name.removesuffix('_verify.json')
        if not ID.fullmatch(identifier):
            continue
        briefs += 1
        checked = {c['id']:c for c in checked_json(path)['claims']}
        record = checked_json(base/(identifier+'_gate.json'))
        run.need(record['status']=='pass','state')
        batch = record['brief']['claims'][:40-len(claims)]
        mapping = {c['id']:f'C{n}' for n,c in enumerate(batch,len(claims)+1)}
        for c in batch:
            original = c['id']
            labels = [s if not s.startswith('conflicts:') else 'conflicts:'+mapping[s[10:]]
                      for s in c['labels'] if not s.startswith('conflicts:') or s[10:] in mapping]
            claims.append(c | checked[original] | dict(id=mapping[original],labels=labels,
                          origin=dict(id=identifier,claim_id=original,output_sha256=record['output_sha256'])))
    run.publish(base/'merged.json',dict(claims=claims),replace=True)
    print(f'RESEARCH merge briefs={briefs} claims={len(claims)}')
    return 0


def eligible(c):
    return c['verification']=='verified' or (c['route']=='fetched' and c['verification'].startswith('unverifiable:'))


def sample_ids(claims):
    n = len(claims)
    target = n if n<=10 else 10+(n-10+4)//5
    def order(c):
        origin = c['origin']
        return run.digest((origin['output_sha256']+':'+origin['claim_id']).encode())
    ordered = sorted(filter(eligible,claims),key=order)
    return [c['id'] for c in ordered[:target]],len(ordered)


def sample_plan(base):
    ids,count = sample_ids(checked_json(base/'merged.json')['claims'])
    path = base/'sample_plan.json'
    run.publish(path,dict(ids=ids),replace=True)
    print(f'RESEARCH sample-plan target={len(ids)} citable={count} sha={run.digest(path.read_bytes())[:12]}')
    return 0


def sample_labels(data):
    rows = data.decode().strip().splitlines()
    run.need(len(rows)>=2 and re.fullmatch(r'\|[^|]+\|[^|]+\|',rows[0])
             and re.fullmatch(r'\|\s*:?-{3,}:?\s*\|\s*:?-{3,}:?\s*\|',rows[1]),'sample')
    labels = {}
    for row in rows[2:]:
        m = re.fullmatch(r'\|\s*(C[1-9][0-9]*)\s*\|\s*(supports|overstated|metadata-wrong|grade-wrong)\s*\|',row)
        run.need(m and m[1] not in labels,'sample')
        labels[m[1]] = m[2]
    return labels


def correct(claims,path,groups):
    indexed = {c['id']:c for c in claims}
    if os.path.lexists(path):
        run.need(regular(path),'corrections')
        for line in path.read_text().splitlines():
            words = line.split(maxsplit=3)
            run.need(len(words)>=2 and words[1] in indexed,'corrections')
            verb,key = words[:2]
            claim = indexed[key]
            if verb=='drop' and len(words)==2:
                del indexed[key]
            elif verb=='grade' and len(words)==3 and words[2] in ('B','C','D') and words[2]>claim['grade']:
                claim['grade'] = words[2]
            elif (verb=='meta' and len(words)==4 and words[2] in ('title','authors','venue','published')
                  and not question_text_check(words[3],groups)
                  and (words[2]!='published' or valid_published(words[3]))):
                claim['source'][words[2]] = words[3]
            else:
                raise run.Refusal('corrections')
    return list(indexed.values())


def brief_cell(value):
    # Treat CRLF as one boundary, as str.splitlines() does.
    value = re.sub(r'\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029\t]', ' ', value)
    clean = ''.join(ch for ch in value if unicodedata.category(ch) not in ('Cc', 'Cf'))
    return clean.replace('|', r'\|')


def quote_span(quote):
    fence = '`' * (1 + max(map(len, re.findall(r'`+', quote)), default=0))
    pad = ' ' if quote.startswith('`') or quote.endswith('`') else ''
    return fence + pad + quote + pad + fence


def freeze(base,bindings):
    counter = base/'freeze_attempts'
    attempts = int(counter.read_text()) if regular(counter) else 0
    if attempts>=2:
        return refused('-','cap')
    claims = checked_json(base/'merged.json')['claims']
    ids = checked_json(base/'sample_plan.json')['ids']
    run.need(ids==sample_ids(claims)[0],'sample')
    sample = base/'sample.md'
    run.need(regular(sample) or (not ids and not os.path.lexists(sample)), 'sample')
    data = sample.read_bytes() if regular(sample) else b'| ID | Label |\n| --- | --- |\n'
    labels = sample_labels(data)
    run.need(set(labels)==set(ids),'sample')
    claims = correct(claims,base/'corrections.md',terms(base.parent,bindings))
    attempt = attempts+1
    seal = base/f'sample.sealed.{attempt}'
    if os.path.lexists(seal):
        run.need(regular(seal) and seal.read_bytes()==data,'sample')
    else:
        publish_bytes(seal,data)
    publish_bytes(counter,f'{attempt}\n'.encode(),replace=True)
    support = sum(v=='supports' for v in labels.values())
    if labels and support*5<len(labels)*4:
        print(f'RESEARCH brief/rejected supports={100*support//len(labels)}')
        return 1
    record = dict(claims=claims,sample_attempt=attempt,sample_sha256=run.digest(data),destination=bindings[KEYS[1]])
    cited = [c for c in claims if eligible(c)]
    table = ['| ID | Source | Grade | Route | Verification | Quote |','| --- | --- | --- | --- | --- | --- |']
    for c in cited:
        fields = [brief_cell(v) for v in (c['id'], c['source']['url'], c['grade'], c['route'], c['verification'])]
        fields.append(quote_span(brief_cell(c['quote'])))
        table.append('| '+' | '.join(fields)+' |')
    publish_bytes(base/'brief.md',('\n'.join(table)+'\n').encode(),replace=True)
    path = base/'brief.json'
    run.publish(path,record,replace=True)
    verified = sum(c['verification']=='verified' for c in cited)
    print(f"RESEARCH brief/frozen sha={run.digest(path.read_bytes())[:12]} claims={len(claims)} "
          f"verified={verified} leads={len(cited)-verified} dest={record['destination']}")
    return 0


def cite_check(base,plan,post):
    brief = checked_json(base/'brief.json')
    attempt = brief.get('sample_attempt')
    run.need(type(attempt) is int and attempt in (1,2),'sample')
    seal = base/f'sample.sealed.{attempt}'
    run.need(regular(seal),'sample')
    data = seal.read_bytes()
    run.need(run.digest(data)==brief['sample_sha256'],'sample')
    labels = sample_labels(data)
    later = base/'sample_post.md'
    post_labels = sample_labels(later.read_bytes()) if post and regular(later) else {}
    claims = {c['id']:c for c in brief['claims']}
    count = 0
    lines = plan.read_text().splitlines()
    marker = re.compile(r'\[RB:(C[1-9][0-9]*)( unverified)?\]')
    if any(not marker.match(line,start.start()) for line in lines for start in re.finditer(r'\[RB',line)):
        print('CITES FAIL - malformed')
        return 1
    for line in lines:
        markers = marker.findall(line)
        support = any(not lead and claims.get(i,{}).get('verification')=='verified' for i,lead in markers)
        for key,lead in markers:
            count += 1
            c = claims.get(key)
            if not c:
                why = 'unknown-id'
            elif c['verification']=='not-found':
                why = 'not-found'
            elif c['verification']!='verified' and eligible(c) and not lead:
                why = 'lead-marked-as-support'
            elif not eligible(c) or (lead and c['verification']=='verified'):
                why = 'no-page-evidence'
            elif lead and not support:
                why = 'lead-without-support'
            elif key in labels and labels[key]!='supports':
                why = 'sample-'+labels[key]
            elif post and key not in labels and post_labels.get(key)!='supports':
                why = 'sample-'+post_labels.get(key,'unlabelled')
            else:
                continue
            print(f'CITES FAIL {key} {why}')
            return 1
    print(f'CITES OK n={count}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
