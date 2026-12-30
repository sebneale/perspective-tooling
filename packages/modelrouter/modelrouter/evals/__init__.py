"""Standard-library eval declarations, loading and path preflight."""
from .model import (
    DEFAULT_SEED,
    LIMIT_CEILINGS,
    Case,
    CaseResult,
    EvalConfigError,
    Expected,
    Fixture,
    JudgeSpec,
    Limits,
    RetentionPolicy,
    Sampling,
    Score,
    ScorerSpec,
    SubprocessExpect,
    SubprocessSpec,
    Suite,
    Task,
)
from .security import (
    DEFAULT_ALLOWED_ROOTS,
    PROTECTED_RULES,
    PathRefused,
    ValidatedPath,
    create_run_directory,
    protected_rule,
    read_validated,
    validate_path,
    validate_results_root,
    validate_suite_directory,
)
from .suite import load_suite, read_fixture

__all__ = (
    'DEFAULT_ALLOWED_ROOTS', 'DEFAULT_SEED', 'LIMIT_CEILINGS', 'PROTECTED_RULES',
    'Case', 'CaseResult', 'EvalConfigError', 'Expected', 'Fixture', 'JudgeSpec',
    'Limits', 'PathRefused', 'RetentionPolicy', 'Sampling', 'Score', 'ScorerSpec',
    'SubprocessExpect', 'SubprocessSpec', 'Suite', 'Task', 'ValidatedPath',
    'create_run_directory', 'load_suite', 'protected_rule', 'read_fixture',
    'read_validated', 'validate_path', 'validate_results_root', 'validate_suite_directory',
)

TYPE_CHECKING = False

if not TYPE_CHECKING:
    from modelrouter import _child_getattr

    __getattr__ = _child_getattr(__name__)

del TYPE_CHECKING
