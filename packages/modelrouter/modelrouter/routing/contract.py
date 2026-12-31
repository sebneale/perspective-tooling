"""Help contract for the argv of explicit Claude and Codex launches."""

import hashlib
import os
import re
import selectors
import signal
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .admissions import AdmissionFile

CLAUDE = 'claude --help'
CODEX_TOOL_HOST = 'codex-code-mode-host'
CODEX = 'codex --help'
EXEC = 'codex exec --help'
# Hash exact bytes in this order, with no delimiter.
SOURCES = {'claude': (CLAUDE,), 'codex': (CODEX, EXEC)}
LIMIT = 256 * 1024
TIMEOUT = 5


@dataclass(frozen=True)
class Admission:
    help_sha256: str | None
    problems: tuple[tuple[str, str], ...]
    status: str | None = None
    admitted: tuple[str, ...] = ()
    admissions_sha256: str | None = None
    changed: tuple[tuple[str, str], ...] = ()
    level: str | None = None
    version_row_sha256: str | None = None


@dataclass(frozen=True)
class Row:
    source: str
    value: bool = False
    pins: tuple[str, ...] = ()
    # Enumerated launch values to verify when inspecting every row without an argv.
    values: tuple[str, ...] = ()


CODEX_CONFIG_PIN_0_178_0 = (
    '-c, --config <key=value> Deprecated. Override a legacy configuration key. Prefer a dedicated flag '
    'or set the key in `config.toml`. Use dotted paths for nested keys. Values are parsed as TOML or, '
    'if parsing fails, as literal strings.'
)


ROWS = {
    'claude': {
        '-p': Row(CLAUDE),
        '--restricted': Row(CLAUDE,
            pins=('--restricted Restricted mode: removes the built-in tools that run commands or code (Bash, '
                  'PowerShell and the other code-running tools) and WebFetch unless --tools names them, and '
                  'ignores user, project and local settings files (managed settings and --settings still apply; '
                  'add --strict-mcp-config to skip MCP servers too). Also starts no plugin language servers, '
                  'confines the file tools to the working directories (--add-dir included), refuses '
                  'bypassPermissions, and lets only a person or the configured permission handler approve writes '
                  'to settings, git and tool-configuration files.',)),
        '--strict-mcp-config': Row(CLAUDE,
            pins=('--strict-mcp-config Only use MCP servers from --mcp-config, ignoring all other MCP '
                  'configurations',
                  '--strict-mcp-config Only use built-in MCP servers and those from --mcp-config, ignoring '
                  'all other MCP configurations')),
        '--disable-slash-commands': Row(CLAUDE,
            pins=('--disable-slash-commands Disable all skills and commands',)),
        '--model': Row(CLAUDE, True),
        '--effort': Row(CLAUDE, True, values=('low', 'medium', 'high', 'xhigh', 'max')),
        '--tools': Row(CLAUDE, True,
            pins=('--tools <tools...> Built-in tools to make available: "" for none, "default" for the default '
                  'set, or tool names (e.g. "Bash,Edit,Read")',)),
        '--allowedTools': Row(CLAUDE, True,
            pins=('--allowedTools, --allowed-tools <tools...> Comma or space-separated list of tool names to allow '
                  '(e.g. "Bash(git *) Edit")',)),
        '--permission-mode': Row(CLAUDE, True, values=('acceptEdits',),
            pins=('--permission-mode <mode> Permission mode to use for the session (choices: "acceptEdits", '
                  '"auto", "bypassPermissions", "manual", "dontAsk", "plan")',)),
        '--permission-prompts': Row(CLAUDE, True, values=('none',),
            pins=('--permission-prompts <target> Who answers permission prompts with --print: "host" (the SDK host '
                  'or --permission-prompt-tool) or "none" (nobody: anything that would prompt is denied '
                  'automatically; the permission mode still decides everything else) (choices: "host", "none", '
                  'default: "host")',)),
        '--output-format': Row(CLAUDE, True, values=('stream-json',)),
        '--verbose': Row(CLAUDE),
        '--no-session-persistence': Row(CLAUDE,
            pins=("--no-session-persistence Don't save sessions to disk; they can't be resumed (only works with "
                  '--print)',)),
    },
    'codex': {
        '-a': Row(CODEX, True, values=('never',),
            pins=('-a, --ask-for-approval <APPROVAL_POLICY> Configure when the model requires human approval '
                  'before executing a command Possible values: - on-request: The model decides when to ask the '
                  'user for approval - never: Never ask for user approval Execution failures are immediately '
                  'returned to the model',)),
        'exec': Row(CODEX),
        '--strict-config': Row(EXEC,
            pins=('--strict-config Error out when config.toml contains fields that are not recognized by this '
                  'version of Codex',)),
        '--skip-git-repo-check': Row(EXEC),
        '-C': Row(EXEC, True,
            pins=('-C, --cd <DIR> Tell the agent to use the specified directory as its working root',)),
        '-s': Row(EXEC, True, values=('read-only', 'workspace-write'),
            pins=('-s, --sandbox <SANDBOX_MODE> Select the sandbox policy to use when executing model-generated '
                  'shell commands [possible values: read-only, workspace-write, danger-full-access]',)),
        '-m': Row(EXEC, True),
        '-c': Row(EXEC, True,
            pins=('-c, --config <key=value> Override a configuration value that would otherwise be loaded from '
                  '`~/.codex/config.toml`. Use a dotted path (`foo.bar.baz`) to override nested values. The '
                  '`value` portion is parsed as TOML. If it fails to parse as TOML, the raw string is used as a '
                  'literal. Examples: - `-c model="o3"` - `-c \'sandbox_permissions=["disk-full-read-access"]\'` - '
                  '`-c shell_environment_policy.inherit=all`',
                  CODEX_CONFIG_PIN_0_178_0,)),
        '-o': Row(EXEC, True),
        '--color': Row(EXEC, True, values=('never',)),
        '-': Row(EXEC),
    },
}


@dataclass(frozen=True)
class Declaration:
    placeholder: str | None
    choices: tuple[str, ...]
    block: str


_FLAG = r'--?[\w-]+'
_ARGUMENT = r'(?:<[^>]+>(?:\.\.\.)?|\[[^\]]+\])'
_OPTION = rf'({_FLAG}(?:, +{_FLAG})*)(?=\s|$)(?: ({_ARGUMENT}(?: +{_ARGUMENT})*))?'


def _choices(block: str, lines: Sequence[str] | None = None) -> tuple[str, ...]:
    if match := re.search(r'\(choices: ([^)]*)\)', block):
        values = re.split(r', (?:default|preset):', match[1])[0]
        return tuple(re.findall(r'"([^"]+)"', values))
    if match := re.search(r'\[possible values: ([^\]]*)\]', block):
        return tuple(match[1].split(', '))
    if 'Possible values:' in block:
        if lines is not None:
            return tuple(m[1] for line in lines if (m := re.match(r'\s+- ([\w-]+):', line)))
        return tuple(re.findall(r' - ([\w-]+):', block.partition('Possible values:')[2]))
    # Commander describes --effort with a parenthesized list.
    if block.startswith('--effort ') and (match := re.search(r'\(([\w-]+(?:, [\w-]+)+)\)$', block)):
        return tuple(match[1].split(', '))
    return ()


def _index(source: str, help_text: str) -> dict[str, Declaration]:
    index = {}
    option = re.compile((r'^ {2}' if source == CLAUDE else r'^(?: {2}| {6})') + _OPTION)
    section = ''
    lines = help_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if line and not line[0].isspace():
            section = line.partition(':')[0]
            if source == EXEC and section == 'Usage' and '[PROMPT]' in line.split():
                index['-'] = Declaration(None, (), line)
        if section == 'Commands' and re.match(r'^  exec\s', line):
            index['exec'] = Declaration(None, (), line)
        if section != 'Options' or not (match := option.match(line)):
            continue
        start = i - 1
        while i < len(lines) and (not lines[i] or lines[i][0].isspace()) and not option.match(lines[i]):
            i += 1
        block = ' '.join(' '.join(lines[start:i]).split())
        decl = Declaration(match[2], _choices(block, lines[start:i]), block)
        for spelling in match[1].split(', '):
            index[spelling.strip()] = decl
    return index


def _help_index(source: str, raw: bytes | None) -> dict[str, Declaration] | None:
    if raw and len(raw) <= LIMIT:
        try:
            return _index(source, raw.decode('utf-8'))
        except UnicodeDecodeError:
            pass
    return None


def _locally_admitted(tool: str, web: str, changed: Mapping[str, str],
                      reader: Callable[[], AdmissionFile] | None) -> tuple[tuple[str, ...], str | None]:
    if not changed or (tool == 'codex' and web != 'none'):
        return (), None
    from .admissions import read_file

    file = (reader or read_file)()
    flags = tuple(flag for flag, block in changed.items() if (tool, flag, block_sha256(block)) in file.help_rows)
    return flags, file.sha256 if flags else None


def block_sha256(block: str) -> str:
    return hashlib.sha256(block.encode()).hexdigest()


def _pin_problem(pin: str, decl: Declaration) -> str:
    pinned = re.match(_OPTION, pin)
    installed = re.match(_OPTION, decl.block)
    assert pinned and installed
    if pinned[1] != installed[1]:
        return 'spelling'
    if pinned[2] != decl.placeholder:
        return 'arity'
    if set(_choices(pin)) != set(decl.choices):
        return 'choice'
    return 'changed'


def check(tool: str, argv: Sequence[str] | None, helps: Mapping[str, bytes | None], web: str = 'none',
          *, admissions_reader: Callable[[], AdmissionFile] | None = None) -> Admission:
    indexes = {}
    digest = hashlib.sha256()
    problems: list[tuple[str, str]] = []
    for source in SOURCES[tool]:
        raw = helps.get(source)
        index = _help_index(source, raw)
        if raw is None or index is None:
            problems.append((source, 'unreadable'))
        else:
            indexes[source] = index
            digest.update(raw)
    sha = None if problems else digest.hexdigest()

    changed: dict[str, str] = {}
    tokens = iter(ROWS[tool] if argv is None else argv[1:])
    for token in tokens:
        row = ROWS[tool].get(token)
        if row is None:
            continue
        values = row.values if argv is None else (next(tokens, '') if row.value else '',)
        if row.source not in indexes:
            continue
        decl = indexes[row.source].get(token)
        if decl is None:
            kind = 'missing'
        elif row.value != (decl.placeholder is not None) or (
                decl.placeholder and not re.fullmatch(_ARGUMENT, decl.placeholder)):
            kind = 'arity'
        elif decl.choices and (not values or any(value not in decl.choices for value in values)):
            kind = 'choice'
        elif row.pins and decl.block not in row.pins:
            kind = _pin_problem(row.pins[-1], decl)
            if kind == 'changed':
                changed[token] = decl.block
        else:
            continue
        problem = ('[PROMPT]' if token == '-' else token, kind)  # noqa: S105 (a program argument)
        if problem not in problems:
            problems.append(problem)
    flags, file_digest = _locally_admitted(tool, web, changed, admissions_reader)
    problems = [(item, kind) for item, kind in problems if kind != 'changed' or item not in flags]
    return Admission(sha, tuple(problems if argv is None else problems[:8]), admitted=flags,
                     admissions_sha256=file_digest, changed=tuple(changed.items()))


def read_help(source: str, executable: str, pinned: str | None = None, *,
              env: Mapping[str, str] | None = None, preexec_fn: Callable[[], None] | None = None) -> bytes | None:
    return read_probe([executable, *source.split()[1:]], None,
                      {'PATH': os.environ.get('PATH', os.defpath)} if env is None else env, pinned, preexec_fn)


def read_probe(args: Sequence[str], cwd: Path | None, env: Mapping[str, str],
               executable: str | None = None, preexec_fn: Callable[[], None] | None = None) -> bytes | None:
    """Capture at most LIMIT bytes from the entire probe process group in five seconds."""
    try:
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              executable=executable, cwd=cwd, env=env, start_new_session=True,
                              preexec_fn=preexec_fn) as probe:
            try:
                deadline = time.monotonic() + TIMEOUT
                assert probe.stdout is not None
                output = bytearray()
                with selectors.DefaultSelector() as selector:
                    selector.register(probe.stdout, selectors.EVENT_READ)
                    while time.monotonic() < deadline and selector.select(deadline - time.monotonic()):
                        chunk = os.read(probe.stdout.fileno(), min(65536, LIMIT + 1 - len(output)))
                        if not chunk:
                            if probe.wait(timeout=max(0, deadline - time.monotonic())) == 0:
                                return bytes(output)
                            return None
                        output.extend(chunk)
                        if len(output) > LIMIT:
                            break
            finally:
                try:
                    os.killpg(probe.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def tool_host_ready(executable: str, cwd: Path, env: Mapping[str, str], *,
                    preexec_fn: Callable[[], None] | None = None) -> bool:
    program = Path(os.path.realpath(executable))
    host = str(program.with_name(CODEX_TOOL_HOST))
    if os.path.lexists(host):
        return read_probe([host, '--help'], cwd, env, preexec_fn=preexec_fn) is not None
    try:
        with program.open('rb') as stream:
            return stream.read(2) == b'#!'
    except FileNotFoundError:
        return True  # Leave a vanished CLI to the launch error path.
    except OSError:
        return False


def mcp_excluded(program: str, argv: Sequence[str], cwd: Path, env: Mapping[str, str], *,
                 executable: str | None = None, preexec_fn: Callable[[], None] | None = None) -> bool:
    import json

    from . import checks

    overrides = [token for i, arg in enumerate(argv) if arg == '-c' for token in argv[i:i + 2]]
    raw = read_probe([program, *overrides, 'mcp', 'list', '--json'], cwd, env, executable, preexec_fn)
    try:
        servers = json.loads((raw or b'').decode(), parse_constant=checks._invalid_constant)
    except (ValueError, RecursionError):
        return False
    return isinstance(servers, list) and all(isinstance(s, dict) and s.get('enabled') is False for s in servers)
