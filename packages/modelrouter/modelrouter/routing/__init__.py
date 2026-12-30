"""Advise on profiles, resolve routes offline and execute local requests."""

import sys as _sys
from importlib import import_module as _import_module
from types import ModuleType as _ModuleType
from typing import TYPE_CHECKING as _TYPE_CHECKING
from typing import Any as _Any

if _TYPE_CHECKING:
    from .advise import Candidate, RoutingAdvice, advise
    from .connector import Connector, EndpointConnector, Target
    from .evidence import SuiteEvidence, collect_evidence
    from .execution import EmbedRequest, NoRouteCandidate, RouteFailed, RouteResult, TextRequest, route
    from .policy import TASK_CLASSES, RoutingPolicy, TaskPolicy, load_policy
    from .resolution import RouteCandidate, RouteExclusion, RouteResolution, resolve_route
    from .select import NoEligibleProfile, select_profile

__all__ = (
    'TASK_CLASSES', 'TaskPolicy', 'RoutingPolicy', 'load_policy', 'SuiteEvidence', 'collect_evidence',
    'Candidate', 'RoutingAdvice', 'advise',
    'RouteCandidate', 'RouteExclusion', 'RouteResolution', 'resolve_route',
    'route', 'TextRequest', 'EmbedRequest', 'RouteResult', 'Connector', 'Target', 'EndpointConnector',
    'NoRouteCandidate', 'RouteFailed', 'NoEligibleProfile', 'select_profile',
)

_EXPORTS = {
    'advise': 'Candidate RoutingAdvice advise',
    'connector': 'Connector EndpointConnector Target',
    'evidence': 'SuiteEvidence collect_evidence',
    'execution': 'EmbedRequest NoRouteCandidate RouteFailed RouteResult TextRequest route',
    'policy': 'TASK_CLASSES RoutingPolicy TaskPolicy load_policy',
    'resolution': 'RouteCandidate RouteExclusion RouteResolution resolve_route',
    'select': 'NoEligibleProfile select_profile',
}

_SUBMODULES = ('advise', 'connector', 'evidence', 'execution', 'policy', 'resolution', 'select')


if not _TYPE_CHECKING:
    from modelrouter import _child_getattr

    _child = _child_getattr(__name__)

    def __getattr__(name: str) -> _Any:
        for module, names in _EXPORTS.items():
            if name in names.split():
                value = getattr(_import_module('.' + module, __name__), name)
                globals()[name] = value
                return value
        return _child(name)


def __dir__() -> list[str]:
    return sorted(set(globals()).union(__all__, _SUBMODULES))


# Import machinery binds a newly loaded child on its parent. Keep the public
# function even when another module imports routing.advise first.
class _RoutingModule(_ModuleType):
    def __setattr__(self, name: str, value: _Any) -> None:
        if name == 'advise' and isinstance(value, _ModuleType):
            value = value.advise
        super().__setattr__(name, value)


_sys.modules[__name__].__class__ = _RoutingModule
