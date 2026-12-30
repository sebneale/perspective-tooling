"""Inputs shared by runner preflight and launch."""

from dataclasses import dataclass
from pathlib import Path

from ..state import StateDir


@dataclass(frozen=True, kw_only=True)
class RunRequest:
    """One CLI attempt. Supply the StateDir returned by resolve_state_dir (S1–S3)."""

    id: str
    destination: str
    model: str
    effort: str
    sandbox: str
    workdir: Path
    artifact_roots: tuple[Path, ...]
    prompt_file: Path
    output: Path
    log: Path
    exit_file: Path
    state_dir: StateDir
    approvals_dir: Path
    receipt: Path | None = None
    service_tier: str | None = None
    schema: Path | None = None
    policy_override: Path | None = None
    after: Path | None = None
    after_completion: Path | None = None
    attempt: int = 1
    chain_length: int = 1
    lifecycle: str = 'blocking'
    timeout: float | None = None

    @property
    def effective_timeout(self) -> float | None:
        if self.timeout is not None:
            return self.timeout
        return 540 if self.lifecycle == 'blocking' else None
