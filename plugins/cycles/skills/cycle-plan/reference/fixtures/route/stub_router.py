#!/usr/bin/python3 -B
"""Interpreter stand-in. Only the synthetic corpus configuration supplies replies."""
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def main(argv):
    policy = os.getenv('MODELROUTER_TIER_POLICY')
    call = {'pid': os.getpid(), 'argv': argv, 'env': {k: os.getenv(k) for k in (
        'MODELROUTER_TIER_POLICY', 'MODELROUTER_STATE_DIR', 'CYCLE_ROUTER_POLICY',
        'PBAWRAPPER_TIER_POLICY', 'PBAWRAPPER_STATE_DIR')}}
    version = argv[3:] == ['--version']
    case = json.loads(os.environ['ROUTE_STUB_CASE'])
    reply = case['version' if version else 'explain']
    if 'swap_copy' in reply:
        directory, target = map(Path, reply['swap_copy'])
        directory.rename(directory.with_suffix('.original'))
        directory.mkdir()
        (directory / 'tiers.toml').symlink_to(target)
    if policy is not None:
        call['policy_sha256'] = sha256(Path(policy).read_bytes()).hexdigest()
    with open(os.environ['ROUTE_STUB_LOG'], 'a') as stream:
        print(json.dumps(call), file=stream)
    assert argv[:3] == ['-P', '-m', 'modelrouter']
    if not version:
        assert argv[3:5] == ['tier', 'explain']
    if '--receipt' in argv and os.getenv('STUB_BLOCK'):
        control = Path(os.environ['STUB_BLOCK'])
        control.touch()
        deadline = time.monotonic() + 15
        while not control.with_suffix('.release').exists():
            assert time.monotonic() < deadline
            time.sleep(.02)
    if 'collide_log' in reply:
        Path(reply['collide_log']).touch(exist_ok=False)
    if reply.get('sigkill'):
        os.kill(os.getpid(), signal.SIGKILL)
    if 'descendant' in reply:
        child = subprocess.Popen(['sleep', '60'])
        Path(reply['descendant']).write_text(str(child.pid))
    time.sleep(reply.get('delay', 0))
    sys.stderr.write(reply.get('stderr', '') * reply.get('stderr_repeat', 1))
    if reply.get('deep_envelope'):
        sys.stdout.write('[' * 100000 + ']' * 100000)
    elif 'stdout_file' in reply:
        if 'receipt_file' in reply and '--receipt' in argv:
            with open(argv[argv.index('--receipt') + 1], 'xb') as stream:
                stream.write(Path(reply['receipt_file']).read_bytes())
        sys.stdout.buffer.write(Path(reply['stdout_file']).read_bytes())
    elif version or 'stdout' in reply:
        sys.stdout.write(reply['stdout'])
    else:
        receipt = reply['receipt']
        body = dict(reply['envelope'], receipt=receipt)
        if '--receipt' in argv:
            data = json.dumps(receipt).encode()
            if reply.get('deep_receipt'):
                data = b'[' * 100000 + b']' * 100000
            if not reply.get('missing_receipt'):
                with open(argv[argv.index('--receipt') + 1], 'xb') as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    stream.write(data)
            body['receipt_sha256'] = reply.get('receipt_sha256', sha256(data).hexdigest())
        print(json.dumps(body))
    return reply.get('exit', 0)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
