"""Offline router. The interpreter shim supplies its case directory."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

REAL = Path(__file__).parent/'real'
DEFAULT_VERSION = 'modelrouter 0.26.0'


def encode(obj):
    return (json.dumps(obj,sort_keys=True,separators=(',',':'))+'\n').encode()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def main(case, argv):
    assert argv[:3] == ['-P','-m','modelrouter']
    argv = argv[3:]
    cfg = json.loads((case/'script').read_bytes())
    keys = ('MODELROUTER_STATE_DIR','PBAWRAPPER_STATE_DIR','MODELROUTER_TIER_POLICY','PBAWRAPPER_TIER_POLICY','CYCLE_ROUTER_POLICY')
    call = dict(argv=argv, env={k:os.getenv(k) for k in keys})
    with (case/'calls').open('ab') as f:
        f.write(encode(call))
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
    def pause(key):
        if cfg.get(key):
            (case/(key+'.ready')).touch()
            deadline = time.monotonic()+40
            while not (case/(key+'.release')).exists():
                if time.monotonic()>deadline:
                    raise RuntimeError('corpus release timed out')
                time.sleep(0.02)
    pause('before_record')
    if cfg.get('refusal'):
        data = json.loads((REAL/'n1/router.stdout').read_bytes())
        data.update(refusal=cfg['refusal'],exit_code=cfg.get('exit',2))
        sys.stdout.buffer.write(encode(data))
        return data['exit_code']
    opt = dict(zip(argv[1::2],argv[2::2]))
    template = json.loads((REAL/'c01/c01_receipt.json').read_bytes())
    captured_version = template['tool_version']
    captured_model = template['model']
    line = json.loads((REAL/'c01/router.stdout').read_bytes())
    template['modelrouter_version'] = cfg.get('version', DEFAULT_VERSION).split()[-1]
    if 'modelrouter_version' in line:
        line['modelrouter_version'] = template['modelrouter_version']
    record = json.loads((REAL/'c01/c01_receipt.json.run').read_bytes())
    receipt = Path(opt['--receipt'])
    pid = os.getpid()
    record.update(id=opt['--id'],supervisor=dict(pid=pid,start_ticks=int(Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()[19]),
                  boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip()))
    if cfg.get('malformed_record'):
        record['supervisor'] = 'malformed'
    Path(str(receipt)+'.run').write_bytes(encode(record))
    pause('after_record')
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
        template['tool_version'] = line['tool_version'] = fields['tool_version'] = '0.178.0'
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
    template['config']['sha256'] = sha(encode(fields))
    prompt = Path(opt['--prompt']).read_bytes()
    template['prompt'] = dict(bytes=len(prompt),sha256=sha(prompt))
    if cfg.get('no_output'):
        template.update(outcome='failed',output=None)
        template['paths']['output'] = None
        line.update(outcome='failed',output=None,child_exit=3,exit_code=3)
    else:
        Path(opt['--output']).write_bytes((REAL/'c01/c01_report.md').read_bytes())
    log = (REAL/'c01/c01_stdout.log').read_text()
    if template['tool'] == 'codex':
        log = log.replace('model: ' + captured_model,
                          'model: ' + template['model'])
        log = log.replace('OpenAI Codex v' + captured_version, 'OpenAI Codex v' + template['tool_version'])
    Path(opt['--log']).write_text(log)
    if fields['web'] != 'none':
        codex = template['tool'] == 'codex'
        archive = log.encode() if codex else b'{}\n'
        path = opt['--log']+'.events'
        Path(path).write_bytes(archive)
        template['paths']['events'] = path
        template['events'] = dict(format='codex-web-log/1' if codex else 'claude-web-events/1',
                                  bytes=len(archive),sha256=sha(archive))
    elif cfg.get('events'):
        Path(opt['--log']+'.events').write_text('{}\n')
    receipt.write_bytes(encode(template))
    pause('before_exit')
    sys.stderr.buffer.write(b'x'*cfg.get('stderr_bytes',0))
    Path(opt['--exit-file']).write_text(str(line['child_exit'])+'\n')
    line.update(model=template['model'],tool=template['tool'],effort=template['effort'],
                config_sha256=template['config']['sha256'])
    line['receipt']['sha256'] = sha(receipt.read_bytes())
    sys.stdout.buffer.write(encode(line))
    if cfg.get('hold_stderr') and os.fork() == 0:
        try:
            os.close(1)
            pause('hold_stderr')
        finally:
            os._exit(0)
    return line['exit_code']


if __name__ == '__main__':
    sys.exit(main(Path(sys.argv[1]),sys.argv[2:]))
