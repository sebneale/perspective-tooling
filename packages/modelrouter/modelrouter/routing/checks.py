"""Completion checks for captured Codex logs and generic runner output.

Outside the supported option values, this port interprets --sandbox as a Python
regular expression where gate.sh uses POSIX ERE. It uses --model literally
where awk -v processes backslash escapes. Each expected banner field compares
as one line where grep -F splits a pattern containing newlines. The parser
accepts --effort and --exit-file as aliases of --tier and --exit (the last
value wins across each pair). gate.sh rejects both.

If stat sees a nonempty regular file but the process cannot read it, C1 and
C2 report a missing log or exit file. gate.sh reports later banner/version
or exit-code failures. Both verdicts are FAIL. C3 checks only the output
size in both implementations.
"""

from __future__ import annotations

import json
import math
import os
import re
import stat
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, NamedTuple, TypedDict, cast

from modelrouter.exceptions import ConfigurationError

CODEX_CLI_VALIDATED = (
    "0.156.1", "0.159.0", "0.159.2", "0.161.0", "0.166.0", "0.167.0", "0.170.0", "0.171.0", "0.172.0",
    "0.174.0", "0.178.0",
)
_DEFAULT_MODEL = "gpt-6.3-astra"
_USAGE = ("usage: gate.sh <log> --sandbox S --workdir W --tier T [--exit F] [--output F] "
          "[--model M] [--approval A] [--probe] [--cli-any]")
type Artifact = bytes | str | Path


class Check(NamedTuple):
    check_id: str
    status: Literal["pass", "fail"]
    detail: str


def _check(check_id: str, failure: str = "") -> Check:
    return Check(check_id, "fail" if failure else "pass", failure)


@dataclass(frozen=True)
class CheckResult:
    verdict: Literal["PASS", "FAIL"]
    bwrap: int
    checks: tuple[Check, ...]
    line: str


def _result(rows: list[Check], bwrap: int = 0) -> CheckResult:
    failures = [row.detail for row in rows if row.status == "fail"]
    if failures:
        return CheckResult("FAIL", bwrap, tuple(rows), "FAIL " + "; ".join(failures))
    return CheckResult("PASS", bwrap, tuple(rows), f"PASS bwrap={bwrap}")


class CodexArguments(TypedDict):
    log: str
    sandbox: str
    workdir: str
    effort: str
    model: str
    approval: str
    exit_file: str | None
    output: str | None
    probe: bool
    cli_any: bool


def parse_codex_argv(argv: Sequence[str]) -> CodexArguments | CheckResult:
    """Parse gate arguments without interpreting the contents of option values."""
    values = dict.fromkeys(("--sandbox", "--workdir", "--tier", "--exit", "--output"), "")
    values.update({"--approval": "never", "--model": _DEFAULT_MODEL})
    flags = set()
    log = ""
    tokens = iter(argv)
    aliases = {"--effort": "--tier", "--exit-file": "--exit"}
    for token in tokens:
        token = aliases.get(token, token)
        if token in values:
            value = next(tokens, None)
            if value is None:
                return _result([_check("C12", _USAGE)])
            values[token] = value
        elif token in ("--cli-any", "--probe"):
            flags.add(token)
        elif token.startswith("-"):
            return _result([_check("C12", f"unknown option {token}")])
        else:
            log = token
    if not all((log, values["--sandbox"], values["--workdir"], values["--tier"])):
        return _result([_check("C12", _USAGE)])
    return CodexArguments(log=log, sandbox=values["--sandbox"], workdir=values["--workdir"],
                          effort=values["--tier"], model=values["--model"], approval=values["--approval"],
                          exit_file=values["--exit"] or None, output=values["--output"] or None,
                          probe="--probe" in flags, cli_any="--cli-any" in flags)


def _contents(source: Artifact) -> bytes:
    if isinstance(source, bytes):
        return source
    if not _nonempty(source):
        return b""
    try:
        fd = os.open(source, os.O_RDONLY | os.O_NONBLOCK)
        try:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                with os.fdopen(fd, "rb", closefd=False) as stream:
                    return stream.read()
            return b""
        finally:
            os.close(fd)
    except OSError:
        return b""


def _nonempty(source: Artifact | None, *, regular: bool = False) -> bool:
    if source is None or isinstance(source, bytes):
        return bool(source)
    try:
        info = os.stat(source)
        return info.st_size > 0 and (not regular or stat.S_ISREG(info.st_mode))
    except OSError:
        return False


def _proved(log: Artifact, version: bytes) -> bool:
    if isinstance(log, bytes):
        return False
    path = Path(log).with_name("codex_cli_validated")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            meta = os.fstat(fd)
            if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid():
                return False
            with os.fdopen(fd, "rb", closefd=False) as proof:
                return any(line.removesuffix(b"\n") == version for line in proof)
        finally:
            os.close(fd)
    except OSError:
        return False


_HOST_FAILURE = re.compile(
    rb"warning: Code Mode is unavailable because failed to spawn code-mode host\b"
    rb"|\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ERROR codex_core::tools::router: error="
    rb"(?:failed to spawn code-mode host|gRPC code-mode session opening failed)\b"
)


def check_codex(log: Artifact, *, sandbox: str, workdir: str, effort: str, model: str,
                approval: str = "never", exit_file: Artifact | None = None, output: Artifact | None = None,
                probe: bool = False, cli_any: bool = False, validated: Sequence[str] = CODEX_CLI_VALIDATED,
                allow_web_search: bool = False, exact_banner: bool = False) -> CheckResult:
    """Check newline-delimited bytes. A log path also locates its set's version proof.

    Gate parity requires str paths because a Path has already lost any trailing slash.
    """
    if isinstance(validated, (str, bytes)):
        raise TypeError("validated must be a sequence of version strings")
    data = _contents(log)
    log_name = "<log>" if isinstance(log, bytes) else str(log)
    rows = [_check("C1", "" if data else f"log missing or empty: {log_name}")]
    if exit_file is not None and exit_file != "":
        raw = _contents(exit_file)
        code = os.fsdecode(b"".join(raw.split()).replace(b"\0", b""))
        reason = "" if code == "0" else f"exit code {code}"
        exit_name = "<exit>" if isinstance(exit_file, bytes) else str(exit_file)
        rows.append(_check("C2", reason if raw else f"exit file missing: {exit_name}"))
    if output is not None and output != "":
        output_name = "<output>" if isinstance(output, bytes) else str(output)
        rows.append(_check("C3", "" if _nonempty(output) else f"output file missing or empty: {output_name}"))
    if not data:
        return _result(rows)

    lines = data.split(b"\n")
    divider = b"--------"
    first = next((i for i, line in enumerate(lines) if line == divider), len(lines))
    second = next((i for i in range(first + 1, len(lines)) if lines[i] == divider), len(lines))
    banner = b"\n".join(lines[first + 1:second])
    if not exact_banner:
        # Bash command substitution discards NULs and trailing newline bytes.
        banner = banner.replace(b"\0", b"").rstrip(b"\n")
        workdir = workdir.removesuffix("/")
    rows.append(_check("C4", "" if banner else "no banner block"))
    if banner:
        fields = banner.split(b"\n")
        expected = (f"workdir: {workdir}", f"model: {model}", "provider: openai",
                    f"approval: {approval}", f"reasoning effort: {effort}")

        def has_field(field: str) -> bool:
            value = os.fsencode(field)
            if exact_banner:
                key = value.partition(b":")[0] + b":"
                return [line for line in fields if line.startswith(key)] == [value]
            return value in fields

        missing = [f"banner: expected '{field}'" for field in expected if not has_field(field)]
        rows.append(_check("C5", "; ".join(missing)))
        if exact_banner:
            if sandbox == "workspace-write":
                sandbox = "workspace-write [workdir, /tmp, $TMPDIR]"
            matches = has_field(f"sandbox: {sandbox}")
        else:
            try:
                pattern = re.compile(b"^sandbox: " + os.fsencode(sandbox) + b"( |$)")
                matches = any(pattern.search(field) for field in fields)
            except re.error:
                matches = False
        rows.append(_check("C6", "" if matches else f"banner: expected 'sandbox: {sandbox}'"))

    header = re.search(rb"^OpenAI Codex v([0-9][^ \t\n]*)", b"\n".join(lines[:first]), re.MULTILINE)
    rows.append(_check("C7", "" if header else "no codex-cli version line"))
    if header and not cli_any:
        version = header[1].replace(b"\0", b"")
        name = os.fsdecode(version)
        valid = name in validated or _proved(log, version)
        rows.append(_check("C8", "" if valid else
                           f"codex-cli {name} not validated for this gate (validated: {' '.join(validated)}); "
                           "run cli_check.sh"))

    web = sum(line.startswith(b"web search:") for line in lines)
    mcp = sum(line.startswith(b"mcp: ") for line in lines)
    events = [f"web search events: {web}"] if web or allow_web_search else []
    if mcp:
        events.append(f"mcp events: {mcp}")
    rows.append(Check("C9", "fail" if mcp or (web and not allow_web_search) else "pass", "; ".join(events)))
    warning = os.fsencode(f"` is not advertised as supported for model `{model}` and will be omitted from requests.")
    dropped = 0
    for line in lines[second + 1:]:
        if line in (b"codex", b"exec", b"thinking", b"tokens used"):
            break
        if line.startswith(b"warning: Configured service tier `") and warning in line:
            dropped += 1
    rows.append(_check("C10", f"service tier dropped: {dropped}" if dropped else ""))
    bwrap = sum(line.startswith(b"bwrap:") for line in lines)
    probe_failure = probe and approval == "never" and bwrap != 0
    rows.append(_check("C11", f"bwrap under approval=never: {bwrap}" if probe_failure else ""))
    failures = 0
    for line in lines[second + 1:]:
        if line == b"exec":
            break
        if _HOST_FAILURE.match(line):
            failures += 1
    rows.append(_check("C13", f"code-mode host failures: {failures}" if failures else ""))
    return _result(rows, bwrap)


def check_exit(exit_code: int) -> Check:
    return _check("G1", "" if exit_code == 0 else f"exit code {exit_code}")


def check_output(output: Artifact | None) -> Check:
    return _check("G2", "" if _nonempty(output, regular=True) else "output file missing or empty")


def _invalid_constant(token: str) -> None:
    raise ValueError(token)


def _finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ValueError(token)
    return value


def check_json(output: bytes) -> Check:
    try:
        json.loads(output, parse_constant=_invalid_constant, parse_float=_finite_float)
    except (ValueError, RecursionError):
        return _check("G3", "invalid JSON")
    return _check("G3")


def check_schema(output: bytes, schema: bytes) -> Check:
    """Resolve references as validation reaches them, with retrieval disabled.

    As in the offline scorer, an external reference in a branch that validation
    never reaches does not fail the check. Both use the latest draft when
    $schema is absent. Under PD-T3.4-2, a present $schema unknown to the
    library raises ConfigurationError('invalid JSON schema') here, while
    the offline scorer falls back to the latest draft.
    """
    try:
        from jsonschema import validators
        from referencing import Registry, Resource
        from referencing.exceptions import Unresolvable
        from referencing.jsonschema import specification_with
    except ImportError:
        raise ConfigurationError("JSON Schema validation requires modelrouter[schema]") from None
    try:
        document = json.loads(schema, parse_constant=_invalid_constant)
        if not isinstance(document, (bool, dict)):
            raise ValueError
        if isinstance(document, dict) and "$schema" in document:
            # The library returns the supplied default on a lookup miss, including None.
            cls = validators.validator_for(document, default=None)  # type: ignore[arg-type]
            if cls is None:
                raise ValueError
        else:
            cls = validators.validator_for(document)
        # The stubs narrow check_schema to dict even for drafts that accept boolean schemas.
        cls.check_schema(cast(dict[str, object], document))
    except Exception:
        raise ConfigurationError("invalid JSON schema") from None
    try:
        registry: Registry[bool | Mapping[str, object]] = Registry()
        dialect = specification_with(cls.META_SCHEMA["$schema"])
    except Exception as exc:
        raise ConfigurationError("JSON Schema validation requires a supported jsonschema") from exc
    try:
        # Bind the root explicitly: jsonschema otherwise adds its bundled meta-schemas
        # to the registry used for instance validation. Those are other documents too.
        root = Resource.from_contents(document, default_specification=dialect)
        resolver = registry.resolver_with_root(root)
    except Exception:
        raise ConfigurationError("invalid JSON schema") from None
    try:
        validator = cls(document, registry=registry, _resolver=resolver)  # type: ignore[call-arg]
    except Exception as exc:
        raise ConfigurationError("JSON Schema validation requires a supported jsonschema") from exc
    try:
        instance = json.loads(output, parse_constant=_invalid_constant, parse_float=_finite_float)
    except (ValueError, RecursionError):
        return _check("G4", "invalid JSON")
    try:
        valid = validator.is_valid(instance)
    except Unresolvable:
        return _check("G4", "unresolvable schema reference")
    except (RecursionError, OverflowError):
        valid = False
    except Exception:
        raise ConfigurationError("invalid JSON schema") from None
    return _check("G4", "" if valid else "schema validation failed")
