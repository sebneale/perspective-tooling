"""Pinned owner tasks, materialised into disposable suites without installing a bundle."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from modelrouter.evals.model import EvalConfigError
from modelrouter.evals.security import PathRefused, read_validated, validate_path
from modelrouter.evals.suite import load_suite


def _path(value: str, rule: str) -> None:
    if (not value or Path(value).is_absolute() or '..' in Path(value).parts
            or any(c in value for c in '*?[\0') or str(Path(value)) != value or value == '.'):
        raise EvalConfigError(rule)


def _hash(value: str, rule: str) -> None:
    if re.fullmatch('[0-9a-f]{64}', value) is None:
        raise EvalConfigError(rule)


@dataclass(frozen=True)
class OwnerScript:
    suite_id: str
    task_id: str
    rel_path: str
    sha256: str
    args_kind: str
    stdout_regex: str
    depends: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class OwnerMutation:
    """For drop-env, rel_path names the literal environment key; content is unused."""

    name: str
    suite_id: str
    task_id: str
    op: str
    rel_path: str
    content: bytes = b''


@dataclass(frozen=True)
class OwnerIndex:
    bundle_id: str
    owner: str
    manifest_rel: str
    manifest_sha256: str
    scripts: tuple[OwnerScript, ...]
    mutations: tuple[OwnerMutation, ...]

    def __post_init__(self) -> None:
        _path(self.manifest_rel, 'owner-index')
        _hash(self.manifest_sha256, 'owner-index')
        keys = {(s.suite_id, s.task_id) for s in self.scripts}
        if len(keys) != len(self.scripts) or len({m.name for m in self.mutations}) != len(self.mutations):
            raise EvalConfigError('owner-index')
        for script in self.scripts:
            if script.args_kind not in ('bundle-root', 'none'):
                raise EvalConfigError('owner-index')
            for identifier in (script.suite_id, script.task_id):
                if re.fullmatch('[A-Za-z0-9_-]+', identifier) is None:
                    raise EvalConfigError('owner-index')
            for path, digest in ((script.rel_path, script.sha256), *script.depends):
                _path(path, 'owner-index')
                _hash(digest, 'owner-index')
        for mutation in self.mutations:
            _path(mutation.rel_path, 'owner-index')
            if ((mutation.suite_id, mutation.task_id) not in keys
                    or mutation.op not in ('append', 'delete', 'add', 'replace', 'drop-env')):
                raise EvalConfigError('owner-index')


CYCLES_1_10_2 = OwnerIndex(
    'cycles-1.10.2', 'cycle-skills', 'skills/cycle-checkpoint/reference/bundle_manifest.sha256',
    'd903f3a9101e3df4f76def143528247cea3dd3cbb864ca57d0e746697bd8da16',
    (
        OwnerScript('bundle-integrity', 'check-bundle', 'skills/cycle-checkpoint/reference/check_bundle.sh',
                    '315c17147e803b445fa98db9fffe6b40720c3e55a4e8c0accece6c11eae90a47', 'bundle-root', '^BUNDLE OK '),
        OwnerScript('collector-guard', 'corpus', 'skills/cycle-review/reference/run_collector_guard_corpus.sh',
                    '034486e7360b99bddc0907e6e607d5906ea26c33424e61186e1814ac7cb31207', 'none', 'ALL GREEN',
                    (('skills/cycle-review/reference/hooks/collector_guard.sh',
                      'b01ed97199c48111250a2442c60a60150b02433ee33c6bf01dc0f807a793e3b0'),)),
        OwnerScript('cycle-corpora', 'checkpoint', 'skills/cycle-checkpoint/reference/run_checkpoint_corpus.sh',
                    '1fa9059f615b1b2df5b094e429a1777b03bda4e8af4f5df9d207954c0eedc880', 'none', 'ALL GREEN'),
        OwnerScript('cycle-corpora', 'probe', 'skills/cycle-implement/reference/run_probe_corpus.sh',
                    '95cbb1660ea3f63bc7b7731a37f50113ae3652d75b856d56d22a6fdf3705b362', 'none', 'ALL GREEN'),
        OwnerScript('cycle-corpora', 'capture', 'skills/cycle-implement/reference/run_capture_corpus.sh',
                    'a36e41355af48b843c03f5d231949c44a9651c6f74e6369f268c651086670339', 'none', 'ALL GREEN'),
        OwnerScript('cycle-corpora', 'gate', 'skills/cycle-plan/reference/run_gate_corpus.sh',
                    '7e9eaf5e0ca4289edb2b9cc4de62aa893a39daa0a6dce76273fd30fc3d91a03c', 'none', 'ALL GREEN'),
        OwnerScript('cycle-corpora', 'validator', 'skills/cycle-plan/reference/run_validator_corpus.sh',
                    '706a4c30fea10d4678d71ff582e44c6fbcffb0fcb80f760e31053e6fb8ecf681',
                    'none', r'\A(?:PASS  [^\n]*\n)+\Z'),
        OwnerScript('cycle-corpora', 'sensitive', 'skills/cycle-plan/reference/run_sensitive_corpus.sh',
                    'eba9d1cd6a5b3c0a74cb9e3daef022773016668c7dd3780a4e9c369d4d20cec5', 'none', 'ALL GREEN'),
        OwnerScript('cycle-corpora', 'local', 'skills/cycle-plan/reference/run_local_corpus.sh',
                    'f76c583e8e3bcebec6f3043da7384b1c9d9bbc0d87a0c413ec4581184ec248d3', 'none', 'ALL GREEN'),
    ),
    (
        OwnerMutation('byte-flip', 'bundle-integrity', 'check-bundle', 'append', 'skills/cycle-docs/SKILL.md', b'x'),
        OwnerMutation('delete', 'bundle-integrity', 'check-bundle', 'delete', 'skills/cycle-docs/SKILL.md'),
        OwnerMutation('extra', 'bundle-integrity', 'check-bundle', 'add', 'skills/cycle-docs/extra.md', b'x\n'),
        OwnerMutation('no-cycle-python', 'bundle-integrity', 'check-bundle', 'drop-env', 'CYCLE_PYTHON'),
        OwnerMutation('guard-allow-all', 'collector-guard', 'corpus', 'replace',
                      'skills/cycle-review/reference/hooks/collector_guard.sh', b'#!/usr/bin/env bash\nexit 0\n'),
        OwnerMutation('validator-accept-all', 'cycle-corpora', 'validator', 'replace',
                      'skills/cycle-plan/reference/validate_review.py', b'import sys\nsys.exit(0)\n'),
    ),
)


def _read(root: Path, relative: str, roots: tuple[str | os.PathLike[str], ...]) -> tuple[bytes, int]:
    try:
        current = root
        for part in Path(relative).parts:
            current /= part
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode):
                raise EvalConfigError('owner-symlink')
        if not stat.S_ISREG(info.st_mode):
            raise EvalConfigError('owner-symlink')
        validated = validate_path(current, allowed_roots=roots)
        if validated.path != current:
            raise EvalConfigError('owner-symlink')
        return read_validated(validated), stat.S_IMODE(info.st_mode)
    except (OSError, PathRefused):
        raise EvalConfigError('owner-symlink') from None


def _manifest(data: bytes) -> dict[str, str]:
    entries: dict[str, str] = {}
    try:
        lines = data.decode('utf-8').splitlines()
    except UnicodeError:
        raise EvalConfigError('owner-manifest') from None
    if not lines:
        raise EvalConfigError('owner-manifest')
    for line in lines:
        match = re.fullmatch(r'([0-9a-f]{64})  (.+)', line)
        if match is None:
            raise EvalConfigError('owner-manifest')
        digest, path = match.groups()
        _path(path, 'owner-manifest')
        if path in entries:
            raise EvalConfigError('owner-manifest')
        entries[path] = digest
    return entries


def _literal(value: str | list[str]) -> str:
    return json.dumps(value, ensure_ascii=False)


def _task(script: OwnerScript, bundle: Path, env: dict[str, str]) -> str:
    argv = ['bundle/' + script.rel_path]
    if script.args_kind == 'bundle-root':
        argv.append(str(bundle))
    literal_env = ', '.join(f'{_literal(k)}={_literal(v)}' for k, v in env.items())
    return (f'id={_literal(script.task_id)}\ndescription="Pinned owner script"\n'
            'kind="subprocess"\nrepeats=1\ntimeout_s=120\n[subprocess]\n'
            f'argv={_literal(argv)}\nenv={{{literal_env}}}\n[subprocess.expect]\nexit_code=0\n'
            f'stdout_regex={_literal(script.stdout_regex)}\n')


def materialise_owner_suite(
    index: OwnerIndex, suite_id: str, *, source_root: Path, dest: Path, cycle_python: str,
    allowed_roots: tuple[str | os.PathLike[str], ...], mutation: str | None = None,
) -> Path:
    """Verify all copied bytes, generate and load the suite, then mutate only the copy.

    A pre-existing dest is refused and never touched. Refusal cleanup removes only
    a dest created by this call. Dest must be disjoint from source_root.
    """
    roots = tuple(allowed_roots)
    dest = dest.absolute()
    source = source_root.absolute().resolve()
    resolved_dest = dest.resolve()
    if resolved_dest.is_relative_to(source) or source.is_relative_to(resolved_dest):
        raise EvalConfigError('owner-dest')
    source_validated = False
    dest_created = False
    try:
        source = validate_path(source_root, allowed_roots=roots, directory=True).path
        source_validated = True
        if os.path.lexists(dest):
            raise EvalConfigError('owner-dest-exists')
        scripts = tuple(s for s in index.scripts if s.suite_id == suite_id)
        if not scripts:
            raise EvalConfigError('owner-suite')
        chosen = next((m for m in index.mutations if m.name == mutation), None)
        if mutation is not None and (chosen is None or chosen.suite_id != suite_id):
            raise EvalConfigError('owner-mutation')
        try:
            dest.mkdir(mode=0o700)
        except FileExistsError:
            raise EvalConfigError('owner-dest-exists') from None
        dest_created = True
        suite = dest / 'suite'
        suite.mkdir()
        (dest / 'tmp').mkdir()
        bundle = suite / 'bundle'
        manifest, manifest_mode = _read(source, index.manifest_rel, roots)
        if hashlib.sha256(manifest).hexdigest() != index.manifest_sha256:
            raise EvalConfigError('owner-manifest')
        entries = _manifest(manifest)
        for script in scripts:
            for path, digest in ((script.rel_path, script.sha256), *script.depends):
                if path not in entries:
                    raise EvalConfigError('owner-unlisted')
                if entries[path] != digest:
                    raise EvalConfigError('owner-hash')
        for path, digest in entries.items():
            data, mode = _read(source, path, roots)
            if hashlib.sha256(data).hexdigest() != digest:
                raise EvalConfigError('owner-hash')
            target = bundle / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.chmod(mode)
        target = bundle / index.manifest_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(manifest)
        target.chmod(manifest_mode)
        env = {'CYCLE_PYTHON': cycle_python, 'TMPDIR': str(dest / 'tmp'), 'CYCLE_CORPUS_TMP': str(dest / 'tmp')}
        task_files = [f'task-{i}.toml' for i in range(len(scripts))]
        header = (f'id={_literal(suite_id)}\nowner={_literal(index.owner)}\n'
                  f'version={_literal(index.bundle_id)}\ncategory="quality"\ntask_class="agentic"\n'
                  f'tasks={_literal(task_files)}\nrequires_model=false\n')

        def write_suite(keys: list[str]) -> None:
            (suite / 'suite.toml').write_text(
                header + f'subprocess_env_allowlist={_literal(keys)}\n[retention]\n'
                '[limits]\ncpu_soft_s=120\ncpu_hard_s=120\nwall_s=300\nnofile=256\n', encoding='utf-8')

        write_suite(list(env))
        (suite / 'fixtures.toml').write_text('', encoding='utf-8')
        for script, filename in zip(scripts, task_files, strict=True):
            (suite / filename).write_text(_task(script, bundle, env), encoding='utf-8')
        load_suite(suite, allowed_roots=roots)
        if chosen is not None:
            if chosen.op == 'drop-env':
                if chosen.rel_path not in env:
                    raise EvalConfigError('owner-mutation')
                reduced = {k: v for k, v in env.items() if k != chosen.rel_path}
                for script, filename in zip(scripts, task_files, strict=True):
                    if script.task_id == chosen.task_id:
                        (suite / filename).write_text(_task(script, bundle, reduced), encoding='utf-8')
                if len(scripts) == 1:
                    write_suite(list(reduced))
            else:
                if (chosen.rel_path in entries) == (chosen.op == 'add'):
                    raise EvalConfigError('owner-mutation')
                target = bundle / chosen.rel_path
                if chosen.op == 'delete':
                    target.unlink()
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    saved_mode: int | None = stat.S_IMODE(target.stat().st_mode) if chosen.op != 'add' else None
                    if saved_mode is not None:
                        target.chmod(saved_mode | stat.S_IWUSR)
                    write_mode = {'append': 'ab', 'add': 'xb', 'replace': 'wb'}[chosen.op]
                    try:
                        with target.open(write_mode) as stream:
                            stream.write(chosen.content)
                    finally:
                        if saved_mode is not None:
                            target.chmod(saved_mode)
        return suite
    except Exception as error:
        if dest_created:
            if dest.is_symlink() or dest.is_file():
                dest.unlink()
            elif dest.exists():
                shutil.rmtree(dest)
        if isinstance(error, PathRefused) and not source_validated:
            raise
        if isinstance(error, EvalConfigError):
            raise EvalConfigError(str(error) if str(error).startswith('owner-') else 'owner-suite') from None
        raise EvalConfigError('owner-dest') from None
