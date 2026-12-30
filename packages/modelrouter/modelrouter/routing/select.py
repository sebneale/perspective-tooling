"""Explicit opt-in selection from ranked, evidence-backed local profiles."""

import os
from collections.abc import Iterable, Sequence
from datetime import datetime
from fnmatch import fnmatchcase

from modelrouter._protected import DEFAULT_ALLOWED_ROOTS
from modelrouter.profiles import ModelProfile, load_profiles
from modelrouter.profiles._registry import check_legacy_profiles

from .advise import RoutingAdvice, advise
from .policy import RoutingPolicy


class NoEligibleProfile(LookupError):
    """No ranked local profile remains after applying the allow patterns."""

    advice: RoutingAdvice | None = None


def select_profile(
    task_class: str, *, data_class: str, profiles: Iterable[ModelProfile] | None = None,
    results_root: str | os.PathLike[str], allow: Sequence[str] = ('localai/*',),
    suites_root: str | os.PathLike[str] | None = None, policy: RoutingPolicy | None = None,
    context_needed: int | None = None, now: datetime | None = None,
    allowed_roots: tuple[str | os.PathLike[str], ...] = DEFAULT_ALLOWED_ROOTS,
) -> ModelProfile:
    if not isinstance(allow, (tuple, list)) or any(not isinstance(p, str) or not p for p in allow):
        raise ValueError('allow')
    models = list(profiles if profiles is not None else load_profiles().values())
    check_legacy_profiles(models)
    if len({model.name for model in models}) != len(models):
        raise ValueError('profiles')
    advice = advise(task_class, data_class=data_class, profiles=models, results_root=results_root,
                    suites_root=suites_root, policy=policy, context_needed=context_needed, now=now,
                    allowed_roots=allowed_roots)
    by_name = {model.name: model for model in models}
    ranked = sorted((c for c in advice.candidates if c.eligible and c.rank is not None),
                    key=lambda c: c.rank if c.rank is not None else float('inf'))
    for candidate in ranked:
        model = by_name[candidate.profile]
        if not model.eligibility.served_on_host or model.eligibility.remote_authorised:
            continue
        if any(fnmatchcase(model.name, pattern) for pattern in allow):
            return model
    error = NoEligibleProfile(f'no eligible profile: {task_class}')
    error.advice = advice
    raise error
