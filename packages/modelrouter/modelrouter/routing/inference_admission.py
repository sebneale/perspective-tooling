"""Local checks and evidence for one explicit inference request."""

from dataclasses import dataclass

from modelrouter.profiles import ModelProfile

from . import gate, keys
from .approvals import Approvals
from .connector import Target
from .data_classes import OrdinaryClasses
from .estimate import ESTIMATOR
from .origins import parse_origin
from .tier_receipt import Row


def missing_api_key(profile: ModelProfile, *, injected: bool) -> bool:
    endpoint = profile.endpoint
    return (not injected and endpoint.backend in ('openai', 'anthropic')
            and endpoint.key_file is None and endpoint.key_env is None)


@dataclass(frozen=True)
class Admission:
    classes: tuple[str, ...]
    approvals: Approvals
    ordinary: OrdinaryClasses
    input_estimate: int
    max_tokens: int | None
    body: Row

    def __post_init__(self) -> None:
        self.body.update(ordinary=self.ordinary.receipt(),
                         approval=dict(checked=False, result=None, detail=None, basis=None),
                         limits=dict(estimator=ESTIMATOR, input_tokens_estimate=self.input_estimate,
                                     input_limit=None, output_budget_requested=self.max_tokens,
                                     output_budget_sent=None, output_ceiling=None, concurrency_limit=None))

    @property
    def limits(self) -> Row:
        limits = self.body['limits']
        assert isinstance(limits, dict)
        return limits

    def budget(self, profile: ModelProfile, *, embedding: bool = False) -> int | None:
        gen = profile.behaviour.generation
        requested = None if embedding else self.max_tokens or gen.max_new_tokens or gen.max_output_tokens
        self.limits.update(input_limit=gen.max_request_tokens, output_budget_requested=requested,
                           output_ceiling=gen.max_output_tokens, concurrency_limit=gen.max_concurrency)
        return requested

    def admit(self, profile: ModelProfile, target: Target, requested: int | None, *, injected: bool) -> str | None:
        decision = gate.decide(destination='http/' + profile.name, base_url=target.base_url, classes=self.classes,
                               approvals=self.approvals, ordinary=self.ordinary)
        self.body['approval'] = dict(checked=True, result='approved' if decision.allowed else 'refused',
                                     detail=decision.reason, basis=decision.basis)
        if not decision.allowed:
            return 'not-approved'
        if missing_api_key(profile, injected=injected):
            return 'profile-config-unsupported'
        origin = parse_origin(target.base_url)
        if origin != parse_origin(target.origin) or origin != parse_origin(profile.endpoint.base_url):
            return 'key-origin-not-covered'
        if reason := keys.check(profile, target.base_url, injected=injected):
            return reason.replace(' ', '-')
        gen = profile.behaviour.generation
        if gen.max_request_tokens is not None and self.input_estimate > gen.max_request_tokens:
            return 'limit-input-tokens'
        if gen.max_output_tokens is not None and requested is not None and requested > gen.max_output_tokens:
            return 'limit-output-budget'
        return None

    def wake_allowed(self, service: str) -> bool:
        return gate.wake_decision(service, classes=self.classes, approvals=self.approvals,
                                  ordinary=self.ordinary).allowed
