"""Explicit retention policy and private, no-follow run result files."""
from __future__ import annotations

import base64
import hashlib
import os
import stat
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from types import TracebackType

from modelrouter.evals.manifest import _write_all, canonical_json
from modelrouter.evals.model import CaseResult, EvalConfigError, RetentionPolicy
from modelrouter.evals.security import DEFAULT_ALLOWED_ROOTS, validate_results_root


@dataclass(frozen=True, slots=True)
class RetentionDecision:
    enabled: bool
    root: Path | None
    responses: bool
    stdout: bool
    stderr: bool

    def to_dict(self) -> dict[str, object]:
        return dict(enabled=self.enabled, root=str(self.root) if self.root is not None else None,
                    responses=self.responses, stdout=self.stdout, stderr=self.stderr)


def resolve_retention(
    policy: RetentionPolicy, results_root: str | os.PathLike[str] | None, *,
    allowed_roots: Iterable[str | os.PathLike[str]] = DEFAULT_ALLOWED_ROOTS,
) -> RetentionDecision:
    enabled = policy.responses or policy.stdout or policy.stderr
    if enabled and results_root is None:
        raise EvalConfigError('retention requires explicit results root')
    root = validate_results_root(results_root, allowed_roots=allowed_roots) if results_root is not None else None
    return RetentionDecision(enabled, root, policy.responses, policy.stdout, policy.stderr)


class ResultWriter:
    """One lock covers opening, full-line appends and close; outputs open lazily."""

    def __init__(self, run_dir: str | os.PathLike[str], decision: RetentionDecision) -> None:
        self._fd = os.open(run_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        if decision.enabled:
            try:
                parent = os.stat('..', dir_fd=self._fd)
                if decision.root is None:
                    raise EvalConfigError('retention root')
                root = os.stat(decision.root)
                if (parent.st_dev, parent.st_ino) != (root.st_dev, root.st_ino):
                    raise EvalConfigError('retention root')
            except BaseException:
                os.close(self._fd)
                raise
        self._decision = decision
        self._lock = Lock()
        self._files: dict[str, int] = {}
        self._broken: set[str] = set()

    def _append(self, name: str, record: object) -> None:
        data = canonical_json(record) + b'\n'
        with self._lock:
            if self._fd < 0:
                raise RuntimeError('writer closed')
            if name in self._broken:
                raise RuntimeError(name)
            if name not in self._files:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
                             | os.O_CLOEXEC | os.O_NONBLOCK, 0o600, dir_fd=self._fd)
                try:
                    if not stat.S_ISREG(os.fstat(fd).st_mode):
                        raise ValueError(name)
                    os.fchmod(fd, 0o600)
                except BaseException:
                    os.close(fd)
                    raise
                self._files[name] = fd
            try:
                _write_all(self._files[name], data)
            except BaseException:
                self._broken.add(name)
                raise

    def write_case(self, result: CaseResult) -> None:
        record = result.to_dict()
        record.pop('output')
        record['output_sha256'] = (hashlib.sha256(canonical_json(result.output)).hexdigest()
                                   if result.output is not None else None)
        self._append('cases.jsonl', record)

    def write_output(
        self, case_id: str, *, response: object = None, stdout: bytes | None = None, stderr: bytes | None = None,
        delta_offsets_ms: list[int] | None = None,
    ) -> None:
        if not self._decision.enabled:
            return
        record: dict[str, object] = {'case_id': case_id}
        if self._decision.responses and response is not None:
            record['response'] = response
        if self._decision.responses and delta_offsets_ms is not None:
            record['delta_offsets_ms'] = delta_offsets_ms
        for key, value in (('stdout', stdout), ('stderr', stderr)):
            if getattr(self._decision, key) and value is not None:
                record[key] = base64.b64encode(value).decode('ascii')
        if len(record) > 1:
            self._append('outputs.jsonl', record)

    def close(self) -> None:
        with self._lock:
            for fd in self._files.values():
                os.close(fd)
            self._files.clear()
            if self._fd >= 0:
                os.close(self._fd)
                self._fd = -1

    def __enter__(self) -> ResultWriter:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 tb: TracebackType | None) -> None:
        self.close()
