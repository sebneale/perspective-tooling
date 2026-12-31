"""Command-line interface for offline tier decisions and cooldown maintenance."""

import sys

from ._version import __version__

TYPE_CHECKING = False

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import Any

    from ._args import _utf8_args as _utf8_args
    from .routing import tier_walk
    from .routing.state import StateDir
    from .routing.tier_receipt import Row


if not TYPE_CHECKING:
    def __getattr__(name: str) -> object:
        if name == '_utf8_args':
            from ._args import _utf8_args

            return _utf8_args
        raise AttributeError(name)


_FLAGS = {'--probe', '--local', '--wake', '--harness', '--harness-only'}
_VALUES = {'--tier', '--effort', '--shape', '--sandbox', '--data-class', '--gate', '--author-family',
           '--role', '--exclude-runner', '--pinned-runner', '--pinned-model', '--pinned-effort',
           '--artifact-root', '--receipt'}


class Usage(ValueError):
    def __init__(self, message: str, code: str = 'usage') -> None:
        self.code = code
        super().__init__(message)


def _request(args: Sequence[str]) -> tier_walk.ExplainRequest:
    from pathlib import Path
    from typing import Literal, cast

    from ._args import _utf8_args
    from .routing import tier_walk
    from .routing._ids import public_id

    if not _utf8_args(args):
        raise Usage('arguments must be UTF-8')
    options: dict[str, str] = {}
    families: set[str] = set()
    roots: list[Path] = []
    flags: set[str] = set()
    tokens = iter(args)
    for token in tokens:
        option, sep, value = token.partition('=')
        if option in _FLAGS and not sep:
            flags.add(option)
            continue
        if option not in _VALUES:
            raise Usage('unknown option')
        if not sep:
            value = next(tokens, '')
        if not value or value.startswith('--'):
            raise Usage('missing option value')
        if option == '--author-family':
            families.add(value)
        elif option == '--artifact-root':
            roots.append(Path(value))
        elif option == '--exclude-runner' and option in options:
            raise Usage('runner exclusion repeated')
        else:
            options[option] = value
    if '--tier' not in options:
        raise Usage('tier required')
    if '--wake' in flags and '--local' not in flags:
        raise Usage('wake requires local')
    if '--harness-only' in flags and '--harness' not in flags:
        raise Usage('harness-only requires harness')
    if '--receipt' in options and not roots:
        raise Usage('receipt requires artifact-root')
    runner = options.get('--exclude-runner')
    if runner not in (None, 'codex', 'claude', 'gemini'):
        raise Usage('unknown runner')
    pin = {k: public_id(options['--pinned-' + k]) for k in ('runner', 'model', 'effort') if '--pinned-' + k in options}
    if pin and len(pin) != 3:
        raise Usage('incomplete pin')
    shape = options.get('--shape', 'agent')
    sandbox = options.get('--sandbox', 'read-only')
    effort = options.get('--effort')
    if (shape not in ('agent', 'text') or sandbox not in ('read-only', 'workspace-write')
            or effort not in (None, 'low', 'medium', 'high', 'xhigh', 'max')):
        raise Usage('unknown shape, sandbox or effort')
    return tier_walk.ExplainRequest(
        options['--tier'], gate=options.get('--gate'), shape=cast(Literal['agent', 'text'], shape), sandbox=sandbox,
        effort=effort, data_class=options.get('--data-class', 'synthetic'), author_family=frozenset(families),
        role=options.get('--role'), harness='--harness' in flags, harness_only='--harness-only' in flags,
        exclude_runner=runner, local='--local' in flags, wake='--wake' in flags,
        probe='--probe' in flags, pinned=pin or None,
        artifact_roots=tuple(roots),
        receipt_path=Path(options['--receipt']) if '--receipt' in options else None)


def resolve_state_dir(**kwargs: Any) -> StateDir:
    from .routing.state import resolve_state_dir

    return resolve_state_dir(**kwargs)


def _cooldown(action: str, args: Sequence[str]) -> Row | None:
    from .routing.state import StateRefused

    try:
        return _cooldown_action(action, args)
    except StateRefused as exc:
        if exc.rule != 'cooldown':
            raise
        raise Usage(exc.detail) from None  # The detail says how to reset the cache.


def _cooldown_action(action: str, args: Sequence[str]) -> Row | None:
    from dataclasses import asdict

    from .routing import cooldown

    if action == 'list' and not args:
        cache = cooldown.list_cooldowns(resolve_state_dir())
        return dict(entries={key: asdict(value) for key, value in cache.entries.items()}, report=cache.report)
    if action == 'clear' and len(args) == 1:
        if args[0] == '--all':
            cooldown.clear_all(resolve_state_dir())
        else:
            cooldown._key(args[0])
            cooldown.clear(resolve_state_dir(), args[0])
    elif action == 'set' and len(args) == 3 and args[1] == '--for':
        seconds = int(args[2])
        try:
            float(seconds)  # The store uses Unix seconds in a floating-point timestamp.
        except OverflowError:
            raise Usage('cooldown duration too large') from None
        if seconds <= 0:
            raise Usage('invalid cooldown duration')
        cooldown._key(args[0])
        return dict(cooldown.set_cooldown(resolve_state_dir(), args[0], seconds))
    else:
        raise Usage('invalid cooldown command')
    return None


def _dispatch(args: list[str]) -> tuple[int, Row]:
    from .exceptions import ConfigurationError
    from .routing._ids import public_id
    from .routing.tier_receipt import redact_argv

    command = ' '.join(public_id(part) for part in args[:2])
    envelope: Row = dict(schema_version=1, command=command, selected=None, next=None, output=None, check_line=None,
                         receipt=None, receipt_sha256=None, receipt_path=None, error=None)
    code = 0
    try:
        if args[:2] == ['tier', 'explain']:
            from .routing import tier_walk
            from .routing.tier_receipt import serialise

            result = tier_walk.explain(_request(args[2:]))
            route = result.receipt
            envelope.update(receipt=route, receipt_sha256=serialise(route)[1], selected=route['selected'],
                            outcome=route['outcome'])
            if result.path is not None:
                envelope['receipt_path'] = '[redacted]' if tier_walk._secret_path(result.path) else str(result.path)
            if result.error:
                if result.error_code == 'call_failed':
                    code = 3
                elif result.error_code == 'receipt-displaced':
                    code = 1
                    envelope['error'] = dict(code=result.error_code, message=result.error)
                else:
                    raise Usage(result.error, result.error_code)
        elif args[:2] == ['tier', 'complete']:
            from .routing import tier_complete

            code = tier_complete.command(args[2:], envelope)
        elif args[:2] == ['tier', 'run']:
            from .routing import tier_run

            code = tier_run.command(args[2:], envelope)
        elif len(args) >= 2 and args[0] == 'cooldown':
            try:
                output = _cooldown(args[1], args[2:])
            except Usage:
                raise
            except ValueError:
                raise Usage('invalid cooldown arguments') from None
            envelope.update(outcome='completed', output=output)
        else:
            raise Usage('unknown command')
    except (Usage, ConfigurationError) as exc:
        code = 2
        message = 'configuration refused'
        if isinstance(exc, Usage):
            line = redact_argv([str(exc)])[0]
            message = ' '.join(redact_argv(line.split()))
        envelope.update(outcome='config', error=dict(code=exc.code if isinstance(exc, Usage) else 'config',
                                                     message=message))
    except KeyboardInterrupt:
        code = 130
        envelope.update(outcome='interrupted')
    except BrokenPipeError:
        raise
    except Exception:
        code = 1
        envelope.update(outcome='internal', error=dict(code='internal', message='unexpected internal error'))
    envelope['exit_code'] = code
    return code, envelope


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = list(sys.argv[1:] if argv is None else argv)
        if args == ['--version']:
            print(__version__, flush=True)
            return 0
        if args[:1] == ['status']:
            from .routing.status_command import command as status

            return status(args[1:])
        if args[:1] == ['wake']:
            from .wake import main as wake

            return wake(args[1:], prog="modelrouter wake")
        if args[:1] == ['admissions']:
            from .routing.admissions_report import command as admissions

            return admissions(args[1:])
        if args[:1] == ['admit']:
            from .routing.admit import command as admit

            return admit(args[1:])
        if args[:1] == ['security-review']:
            from .secreview.command import command

            return command(args[1:])
        if args[:2] == ['check', 'codex']:
            from .routing import checks

            parsed = checks.parse_codex_argv(args[2:])
            if isinstance(parsed, checks.CheckResult):
                print(parsed.line, flush=True)
                return 2
            result = checks.check_codex(**parsed)
            print(result.line, flush=True)
            return 0 if result.verdict == 'PASS' else 1
        if args[:1] == ["run"] and args[1:2] in (["status"], ["wait"]):
            from .routing.explicit.status import command as explicit_status

            code, line = explicit_status(args[1], args[2:])
            print(line, flush=True)
            return code
        if args[:1] == ["run"]:
            from .routing.explicit.command import command as explicit_run

            code, line = explicit_run(args[1:])
            print(line, flush=True)
            return code
        if args[:2] in (['agy', 'models'], ['agy', 'usage']):
            from .routing.explicit.agy import helper

            code, line = helper(args[1], args[2:])
            print(line, flush=True)
            return code
        import json

        code, envelope = _dispatch(args)
        print(json.dumps(envelope, allow_nan=False), flush=True)
        return code
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        import os

        # Prevent interpreter shutdown from retrying a buffered pipe write.
        for stream in filter(None, (sys.stdout, sys.stderr)):
            try:
                with open(os.devnull, 'wb') as sink:
                    os.dup2(sink.fileno(), stream.fileno())
            except (OSError, ValueError):
                pass
        return 141
