"""Bind a profile to one checked destination for the entire route."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from importlib import import_module
from ipaddress import IPv4Address, IPv6Address, ip_address
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast
from urllib.parse import urlsplit

from modelrouter.endpoint import _LOCALAI
from modelrouter.exceptions import ConfigurationError
from modelrouter.profiles import ModelProfile, backend_params

if TYPE_CHECKING:
    from modelrouter.embeddings import Embedder
    from modelrouter.generation import LLM
    from modelrouter.routing.trust import TrustResolver
    from modelrouter.utils.health import HealthReport
    from modelrouter.wake import WakeReport


_UNMAPPED = 'unmapped'


class _ModelReader(Protocol):
    def retrieve_model(self) -> str: ...


@dataclass(frozen=True, slots=True)
class Target:
    service: str
    origin: str
    base_url: str
    ca_file: Path | None


class Connector(Protocol):
    def target(self, profile: ModelProfile) -> Target: ...
    def probe(self, profile: ModelProfile, target: Target, *, key: str | None, timeout: float) -> HealthReport:
        """Report readiness failures with redacted errors and status when available.

        Invalid key syntax raises. API model IDs must match the served name exactly.
        """
        ...
    def llm(self, profile: ModelProfile, target: Target, *, key: str | None, timeout: float,
            system_prompt: str | None) -> LLM: ...
    def embedder(self, profile: ModelProfile, target: Target, *, key: str | None, timeout: float,
                 task: Literal['query', 'document']) -> Embedder: ...
    def wake_service(self, profile: ModelProfile, *, target: Target) -> str | None: ...
    def wake_state(self) -> Literal['ready', 'disabled', 'not_configured']: ...
    def ensure_up(self, service: str, *, timeout: float, trust: TrustResolver | None = None) -> WakeReport: ...


def approved(target: Target) -> bool:
    parts = urlsplit(target.base_url)
    if (parts.scheme not in ('http', 'https') or parts.username is not None or not parts.hostname
            or parts.query or parts.fragment or target.origin != f'{parts.scheme}://{parts.netloc}'
            or '\\' in target.base_url or any(ord(c) <= 32 or ord(c) == 127 for c in target.base_url)):
        return False
    if target.service in _LOCALAI and target.origin == _LOCALAI[target.service][0]:
        return True
    if parts.hostname == 'localhost':
        return True
    try:
        address = ip_address(parts.hostname)
        if isinstance(address, IPv4Address):
            return address.is_loopback
        return address == IPv6Address('::1')
    except ValueError:
        return False


def load_client(profile: ModelProfile) -> None:
    """Import the client library now, so that its first import takes no time from a readiness limit.

    A library that cannot be imported is left to the check itself, which reports it.
    """
    backend = profile.endpoint.backend
    with suppress(Exception):
        if backend == 'vllm':
            import_module('httpx2')
        elif backend in ('openai', 'anthropic'):
            import_module('modelrouter.generation._' + backend)


class EndpointConnector:
    def read_key(self, profile: ModelProfile, target: Target) -> str | None:
        from .keys import read

        return read(profile, target)

    def target(self, profile: ModelProfile) -> Target:
        # Registry loading has already applied Endpoint.localai and endpoint overrides.
        endpoint = profile.endpoint
        url = urlsplit(endpoint.base_url)
        origin = f'{url.scheme}://{url.netloc}'
        service = next((key for key, (_, model) in _LOCALAI.items() if model == endpoint.model), None)
        if service is None:
            service = next((key for key, (base, _) in _LOCALAI.items() if base == origin), _UNMAPPED)
        return Target(service, origin, endpoint.base_url, endpoint.ca_file)

    def probe(self, profile: ModelProfile, target: Target, *, key: str | None, timeout: float) -> HealthReport:
        from modelrouter.utils._secrets import validate_api_key
        from modelrouter.utils.health import HealthReport, _exception_text, probe_health

        if profile.endpoint.backend != 'vllm':
            validate_api_key(key)
            try:
                with self.llm(profile, target, key=key, timeout=timeout, system_prompt=None) as client:
                    model = cast(_ModelReader, client.backend).retrieve_model()
            except Exception as exc:
                return HealthReport(False, 'models', getattr(exc, 'status_code', None), _exception_text(exc, key), ())
            # A successful lookup may resolve an alias to a different model identity.
            matches = model == profile.served_name
            return HealthReport(matches, None if matches else 'models', 200,
                                None if matches else 'model not served', (model,))

        return probe_health(target.base_url, model=profile.served_name, api_key=key, ca_file=target.ca_file,
                            timeout=timeout, connect_timeout=profile.endpoint.connect_timeout_seconds)

    @staticmethod
    def _params(profile: ModelProfile, target: Target, key: str | None, timeout: float) -> dict[str, Any]:
        if profile.endpoint.backend not in ('vllm', 'openai', 'anthropic'):
            raise ConfigurationError('backend not executable')
        return dict(backend=profile.endpoint.backend, model=profile.served_name, base_url=target.base_url, api_key=key,
                    ca_file=target.ca_file, timeout_seconds=timeout, request_retries=0)

    def llm(self, profile: ModelProfile, target: Target, *, key: str | None, timeout: float,
            system_prompt: str | None) -> LLM:
        from modelrouter.generation import LLM

        params = backend_params(profile)['generation']
        params.update(self._params(profile, target, key, timeout), system_prompt=system_prompt)
        if profile.endpoint.backend == 'vllm':
            params['route'] = 'chat'
        elif profile.endpoint.backend == 'openai':
            params['redirect_guard'] = True
        return LLM(**params)

    def embedder(self, profile: ModelProfile, target: Target, *, key: str | None, timeout: float,
                 task: Literal['query', 'document']) -> Embedder:
        from modelrouter.embeddings import Embedder

        if profile.endpoint.backend != 'vllm':
            raise ConfigurationError('backend not executable for embedding')
        params = backend_params(profile)['embedding']
        params.update(self._params(profile, target, key, timeout), task=task)
        return Embedder(**params)

    def wake_service(self, profile: ModelProfile, *, target: Target) -> str | None:
        if _LOCALAI.get(target.service) == (target.origin, profile.endpoint.model):
            return target.service
        return None

    def wake_state(self) -> Literal['ready', 'disabled', 'not_configured']:
        from modelrouter import wake

        if wake._disabled():
            return 'disabled'
        return 'ready' if wake.configured() else 'not_configured'

    def ensure_up(self, service: str, *, timeout: float, trust: TrustResolver | None = None) -> WakeReport:
        from modelrouter import wake

        if trust is not None:
            return wake.ensure_up(service, timeout=timeout, trust=trust)
        return wake.ensure_up(service, timeout=timeout)
