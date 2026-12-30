"""Offline router. The interpreter shim supplies its case directory."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

REAL = Path(__file__).parent.parent/'explicit/real'
DEFAULT_VERSION = 'modelrouter 0.26.0'


def encode(obj):
    return (json.dumps(obj,sort_keys=True,separators=(',',':'))+'\n').encode()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def main(case, argv):
    assert argv[:3] == ['-P','-m','modelrouter']
    argv = argv[3:]
    cfg = json.loads((case/'script').read_bytes())
    keys = ('MODELROUTER_STATE_DIR','PBAWRAPPER_STATE_DIR','MODELROUTER_TIER_POLICY','PBAWRAPPER_TIER_POLICY')
    with (case/'calls').open('ab') as f:
        f.write(encode(dict(argv=argv,env={k:os.getenv(k) for k in keys})))
    if argv == ['--version']:
        print(cfg.get('version', DEFAULT_VERSION))
        return 0
    if len(argv) == 4 and argv[:3] == ['admissions','--json','--proof-dir']:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'explicit'))
        from synthetic_report import answer
        return answer(cfg, cfg.get('version', DEFAULT_VERSION).split()[-1])
    if argv == ['run']:
        sys.stdout.buffer.write(cfg.get('usage',(REAL/'n1/router.stdout').read_text()).encode())
        return 2
    if argv[1] in ('status','wait'):
        sys.stdout.buffer.write(cfg.get('observer','{}\n').encode())
        return cfg.get('obs',22)
    opt = dict(zip(argv[1::2],argv[2::2]))
    run_id = sha(encode([opt['--id'],opt['--artifact-root']]))[:32]
    if cfg.get('refusal'):
        data = json.loads((REAL/'n1/router.stdout').read_bytes())
        data.update(run_id=run_id,refusal=cfg['refusal'],exit_code=cfg.get('exit',2))
        sys.stdout.buffer.write(encode(data))
        return data['exit_code']
    template = json.loads((REAL/'c01/c01_receipt.json').read_bytes())
    line = json.loads((REAL/'c01/router.stdout').read_bytes())
    template['modelrouter_version'] = cfg.get('version', DEFAULT_VERSION).split()[-1]
    if 'modelrouter_version' in line:
        line['modelrouter_version'] = template['modelrouter_version']
    record = json.loads((REAL/'c01/c01_receipt.json.run').read_bytes())
    receipt = Path(opt['--receipt'])
    template['run_id'] = line['run_id'] = record['run_id'] = run_id
    pid = cfg.get('supervisor_pid',os.getpid())
    record.update(id=opt['--id'],supervisor=dict(pid=pid,start_ticks=int(Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()[19]),
                  boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip()))
    Path(str(receipt)+'.run').write_bytes(encode(record))
    if cfg.get('hold_after_record'):
        deadline = time.monotonic() + 15
        while not (case/'release').exists():
            if time.monotonic() >= deadline:
                raise TimeoutError('fixture was not released')
            time.sleep(0.02)
    for k in ('tool','model','effort','sandbox','lifecycle','id','data_class'):
        template[k] = opt['--'+k.replace('_','-')]
    template['destination'] = template['tool']+'/'+template['model']
    template['workdir'].update(path=opt.get('--workdir'),policy='caller' if '--workdir' in opt else 'throwaway')
    fields = template['config']['fields']
    fields.update({k:template[k] for k in ('model','tool','effort','sandbox')})
    fields.update(service_tier=opt.get('--service-tier'),web=opt.get('--web','none'),
                  workdir_policy='caller' if '--workdir' in opt else 'throwaway')
    if template['tool'] == 'claude':
        fields['argv_template'] = 'claude-run-events/1'
    if template['tool'] == 'codex':
        fields['tool_version'] = '0.178.0'
        child_argv = template['launch']['argv']
        child_argv[child_argv.index('-m') + 1] = template['model']
        fields['argv_template'] = 'codex-run/2'
        if fields['web'] == 'none':
            offset = child_argv.index('tools.web_search=false') + 1
            child_argv[offset:offset] = ['-c','web_search="disabled"']
    template['launch']['argv_template'] = fields['argv_template']
    status = cfg.get('admission','proved')
    if status is not None:
        record = dict(status=status,help_sha256='1'*64,problems=[])
        if 'level' in cfg:
            record['level'] = cfg['level']
        if status == 'admitted':
            record.update(admitted=['fixture-flag'], admissions_sha256='2'*64)
        template['tool_admission'] = record
    warnings = cfg.get('warnings',[])
    code = {'untested':'tool-version-untested','admitted':'contract-admitted-locally'}.get(status)
    if code:
        warnings = [code,*warnings]
    if warnings:
        template['warnings'] = line['warnings'] = warnings
    template['switches'].update(service_tier=fields['service_tier'],web=fields['web'])
    fields.update(cfg.get('fields',{}))
    template['tool_version'] = line['tool_version'] = fields['tool_version']
    template['workdir']['residue'] = cfg.get('residue',False)
    template['config']['sha256'] = sha(encode(fields))
    prompt = Path(opt['--prompt']).read_bytes()
    template['prompt'] = dict(bytes=len(prompt),sha256=sha(prompt))
    if cfg.get('child_exit'):
        template.update(outcome='failed',output=None)
        template['paths']['output'] = None
        line.update(outcome='failed',output=None,child_exit=cfg['child_exit'],exit_code=cfg['child_exit'])
    elif 'output' in cfg:
        if cfg['output'] is None:
            template['paths']['output'] = template['output'] = line['output'] = None
        else:
            raw = cfg['output'].encode()
            Path(opt['--output']).write_bytes(raw)
            for obj in (template,line):
                obj['output'].update(bytes=len(raw),sha256=sha(raw))
    else:
        Path(opt['--output']).write_bytes((REAL/'c01/c01_report.md').read_bytes())
    log = (REAL/'c01/c01_stdout.log').read_bytes()
    if opt.get('--web','none') != 'none':
        codex = template['tool'] == 'codex'
        archive = bytes(cfg.get('events',log if codex else b'{}\n'))
        path = opt['--log']+'.events'
        template['paths']['events'] = cfg.get('events_path',path)
        template['events'] = dict(format=cfg.get('events_format','codex-web-log/1' if codex else 'claude-web-events/1'),
                                  bytes=cfg.get('events_bytes',len(archive)),sha256=sha(archive))
        if cfg.get('null_events'):
            template['events'] = None
        if not cfg.get('missing_archive'):
            if cfg.get('flip_archive'):
                archive = bytes([archive[0]^1])+archive[1:]
            Path(path).write_bytes(archive)
        if cfg.get('flip_log'):
            log = bytes([log[0]^1])+log[1:]
    if 'verified_refusal' in cfg:
        code = cfg['verified_refusal']
        template.update(outcome='refused',refusal=dict(code=code),elapsed_ms=1)
        line.update(outcome='refused',refusal=code,exit_code=2)
    receipt.write_bytes(encode(template))
    Path(opt['--log']).write_bytes(log)
    Path(opt['--exit-file']).write_text(str(line['child_exit'])+'\n')
    line.update(model=template['model'],tool=template['tool'],effort=template['effort'],
                config_sha256=template['config']['sha256'])
    line['receipt']['sha256'] = sha(receipt.read_bytes())
    if cfg.get('invalid'):
        line['receipt']['sha256'] = '0'*64
    sys.stdout.buffer.write(encode(line))
    return line['exit_code']


if __name__ == '__main__':
    if sys.argv[1:] == ['--fixture-supervisor']:
        # Stay alive until the harness closes its pipe and reaps us.
        sys.stdin.buffer.read()
    else:
        sys.exit(main(Path(sys.argv[1]),sys.argv[2:]))
