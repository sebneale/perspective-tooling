from collections.abc import Iterable
from pathlib import PurePosixPath

# The only roots an evaluation may read results or suites from. Routing uses them without importing evals.
DEFAULT_ALLOWED_ROOTS = ('/data/modelrouter-evals',)

# (rule id, match mode, pattern); the home prefix is expanded only on use.
PROTECTED_RULES = (
    ('component-env', 'component', '.env'),
    ('component-envrc', 'component', '.envrc'),
    ('component-venv', 'component', '.venv'),
    ('component-ruff-cache', 'component', '.ruff_cache'),
    ('component-git', 'component', '.git'),
    ('component-logs', 'component', 'logs'),
    ('pattern-env', 'pattern', '.env.*'),
    ('pattern-env-local', 'pattern', '*.env.local'),
    ('pattern-log', 'pattern', '*.log'),
    ('pattern-key', 'pattern', '*.key'),
    ('claude-next', 'sequence', '.claude/cycle/next'),
    ('claude-worktrees', 'sequence', '.claude/worktrees'),
    ('claude-checkpoints', 'sequence', '.claude/checkpoints'),
    ('claude-mailbox', 'sequence', '.claude/mailbox'),
    ('claude-scheduled', 'sequence', '.claude/scheduled_tasks.json'),
    ('claude-state', 'sequence', '.claude/routines/.state'),
    ('claude-memory', 'sequence', '.claude/agent-memory-local'),
    ('claude-daemon', 'sequence', '.claude/assistant-daemon-state.json'),
    ('repo-backups', 'repository', 'backups'),
    ('repo-worktrees', 'repository', '.worktrees'),
    ('home-ai-keys', 'home', '.config/ai-keys'),
)


def protected_rule(
    path: PurePosixPath, *, home: PurePosixPath, repository_roots: Iterable[PurePosixPath] = (),
) -> str | None:
    """Pure lexical policy evaluation: performs no filesystem or passwd calls."""
    path = PurePosixPath('/' + str(path).lstrip('/')) if path.is_absolute() else path
    home = PurePosixPath('/' + str(home).lstrip('/')) if home.is_absolute() else home
    parts = path.parts
    for rule, mode, pattern in PROTECTED_RULES:
        sequence = PurePosixPath(pattern).parts
        if mode == 'component' and pattern in parts:
            return rule
        if mode == 'pattern' and any(
            p.startswith('.env.') if pattern == '.env.*' else p.endswith(pattern[1:]) for p in parts
        ):
            return rule
        if mode == 'sequence' and any(parts[i:i + len(sequence)] == sequence for i in range(len(parts))):
            return rule
        if mode == 'prefix' and path.is_relative_to(PurePosixPath(pattern)):
            return rule
        if mode == 'home' and path.is_relative_to(home / pattern):
            return rule
        if mode == 'repository' and any(path.is_relative_to(root / pattern) for root in repository_roots):
            return rule
    return None
