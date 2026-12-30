"""Canonical HTTP origins and exact or single-label coverage."""

import re
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address
from urllib.parse import urlsplit

from modelrouter.endpoint import _LOCALAI

_LABEL = re.compile(r'[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?')


@dataclass(frozen=True, slots=True)
class Origin:
    scheme: str
    host: str
    port: int

    @property
    def text(self) -> str:
        return f'{self.scheme}://{self.host}:{self.port}'


def _host(name: str) -> str | None:
    if name.startswith('['):
        return f'[{IPv6Address(name[1:-1])}]'
    labels = name.split('.')
    if len(name) > 253 or not all(_LABEL.fullmatch(label) for label in labels):
        return None
    # Address-like endings can trigger nonstandard numeric address resolution.
    if re.fullmatch(r'[0-9]+|0x[0-9a-f]*', labels[-1]):
        return str(IPv4Address(name))
    return name


def parse_origin(url: str) -> Origin | None:
    if not isinstance(url, str) or re.search(r'[\s\x00-\x1f\x7f?#]', url):
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme not in ('http', 'https') or not parts.netloc.isascii():
            return None
        authority = re.fullmatch(r'(\[[0-9a-f:.]+\]|[a-z0-9.-]+)(?::[0-9]+)?', parts.netloc.lower())
        if not authority:
            return None
        host = _host(authority[1])
        port = parts.port
    except ValueError:
        return None
    if host is None or port == 0:
        return None
    return Origin(parts.scheme, host, port if port is not None else (443 if parts.scheme == 'https' else 80))


def covers(declared: str, origin: Origin) -> bool:
    if not isinstance(origin, Origin):
        return False
    if not isinstance(declared, str) or not re.fullmatch(r'[^:/]+://[^/]+', declared):
        return False
    if '://*.' not in declared:
        return parse_origin(declared) == origin
    # Substitute one DNS label so patterns get the same host and port checks.
    pattern = parse_origin(declared.replace('://*.', '://x.', 1))
    if pattern is None or pattern.host.count('.') < 2:
        return False
    return (pattern.scheme == origin.scheme and pattern.port == origin.port
            and pattern.host.partition('.')[2] == origin.host.partition('.')[2])


def is_loopback(origin: Origin) -> bool:
    if origin.host in ('localhost', '[::1]'):
        return True
    try:
        return IPv4Address(origin.host).is_loopback
    except ValueError:
        return False


def is_local(origin: Origin) -> bool:
    return is_loopback(origin) or any(origin.text == url for url, _ in _LOCALAI.values())
