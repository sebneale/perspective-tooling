"""Validated media intake and explicit, bounded URL fetching."""

from __future__ import annotations

import base64
from collections.abc import Callable
from dataclasses import dataclass, field
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, Literal, cast, get_args
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlsplit

from modelrouter.exceptions import BackendNotAvailable, ConfigurationError, ModelWrappersError
from modelrouter.utils.images import (
    _DATA_URL_PREFIX,
    _DEFAULT_MEDIA_TYPE,
    _compact,
    _decode_or_raise,
    _sniff_bytes,
    _split_data_url,
    sniff_media_type,
)

__all__ = ["Attachment", "AttachmentKind", "as_data_url", "basic_url_fetcher"]
AttachmentKind = Literal["image", "audio", "video"]


def _normalised_payload(data: str, *, what: str) -> tuple[str, str, bytes]:
    declared, payload = _split_data_url(data) if data.startswith(_DATA_URL_PREFIX) else ("", data)
    payload = _compact(payload)
    if not payload:
        raise ConfigurationError(f"{what} requires non-empty base64 data")
    decoded = _decode_or_raise(payload, what=what)
    return payload, declared, decoded


@dataclass(frozen=True, slots=True)
class Attachment:
    """Bare base64 content; direct construction checks structure only."""

    kind: AttachmentKind
    data: str
    media_type: str | None = None
    validated: bool = field(default=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.kind not in get_args(AttachmentKind):
            raise ConfigurationError("Unsupported attachment kind")
        if not isinstance(self.data, str) or not self.data:
            raise ConfigurationError("Attachment data must be a non-empty string")

    @classmethod
    def image(cls, data: str, *, media_type: str | None = None) -> Attachment:
        payload, declared, decoded = _normalised_payload(data, what="Image")
        resolved = media_type or declared or _sniff_bytes(decoded) or _DEFAULT_MEDIA_TYPE
        return cls(kind="image", data=payload, media_type=resolved, validated=True)

    @classmethod
    def audio(cls, data: str, *, media_type: str) -> Attachment:
        payload, _, _ = _normalised_payload(data, what="Audio")
        return cls(kind="audio", data=payload, media_type=media_type, validated=True)

    @classmethod
    def video(cls, data: bytes, *, media_type: str) -> Attachment:
        if not data:
            raise ConfigurationError("Video bytes must not be empty")
        if not media_type:
            raise ConfigurationError("Video requires media_type")
        return cls(
            kind="video", data=base64.b64encode(data).decode("ascii"), media_type=media_type, validated=True,
        )

    @classmethod
    def from_bytes(cls, data: bytes, *, media_type: str | None = None) -> Attachment:
        if not data:
            raise ConfigurationError("Attachment bytes must not be empty")
        resolved = media_type or _sniff_bytes(data)
        if resolved is None:
            raise ConfigurationError("Unknown content requires media_type")
        family = resolved.split("/", 1)[0].lower()
        if family not in get_args(AttachmentKind):
            raise ConfigurationError("Supported media types are image/*, audio/* and video/*")
        return cls(
            kind=cast(AttachmentKind, family), data=base64.b64encode(data).decode("ascii"),
            media_type=resolved, validated=True,
        )

    @classmethod
    def from_path(
        cls, path: str | Path, *, media_type: str | None = None, max_bytes: int | None = 20 * 1024 * 1024,
    ) -> Attachment:
        source = Path(path)
        try:
            if max_bytes is not None and source.stat().st_size > max_bytes:
                raise ConfigurationError("Attachment exceeds max_bytes")
            with source.open("rb") as stream:
                data = stream.read() if max_bytes is None else stream.read(max_bytes + 1)
            if max_bytes is not None and len(data) > max_bytes:
                raise ConfigurationError("Attachment exceeds max_bytes")
        except OSError as exc:
            raise ConfigurationError(f"Cannot read attachment at {source}") from exc
        return cls.from_bytes(data, media_type=media_type)

    @classmethod
    def from_url(
        cls, url: str, *, fetcher: Callable[[str], bytes] | None = None, media_type: str | None = None,
    ) -> Attachment:
        if fetcher is None:
            raise ConfigurationError("Supply a fetcher, such as basic_url_fetcher")
        try:
            data = fetcher(url)
        except ModelWrappersError:
            raise
        except Exception as exc:
            raise ConfigurationError(f"{type(exc).__name__} fetching {url}") from exc
        return cls.from_bytes(data, media_type=media_type)


class _SchemeCheckedRedirectHandler(urllib_request.HTTPRedirectHandler):
    """Apply the entry URL's allowed schemes to each redirect target."""

    def __init__(self, allowed_schemes: tuple[str, ...]) -> None:
        self._allowed_schemes = allowed_schemes

    def redirect_request(
        self, req: urllib_request.Request, fp: IO[bytes], code: int, msg: str,
        headers: HTTPMessage, newurl: str,
    ) -> urllib_request.Request | None:
        scheme = urlsplit(newurl).scheme.lower()
        if scheme not in self._allowed_schemes:
            raise urllib_error.HTTPError(newurl, code, f"Redirect has disallowed scheme: {scheme}", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def basic_url_fetcher(
    *, timeout: float = 10.0, max_bytes: int = 20 * 1024 * 1024, https_only: bool = True,
) -> Callable[[str], bytes]:
    if timeout <= 0:
        raise ConfigurationError("timeout must be positive")
    if max_bytes <= 0:
        raise ConfigurationError("max_bytes must be positive")
    allowed = ("https",) if https_only else ("https", "http")
    opener = urllib_request.build_opener(_SchemeCheckedRedirectHandler(allowed))

    def fetch(url: str) -> bytes:
        if urlsplit(url).scheme.lower() not in allowed:
            raise ConfigurationError("URL has disallowed scheme")
        try:
            with opener.open(url, timeout=timeout) as response:
                data: bytes = response.read(max_bytes + 1)
        except OSError as exc:
            raise BackendNotAvailable("Media transport failed") from exc
        if len(data) > max_bytes:
            raise ConfigurationError("Download exceeds max_bytes")
        return data

    return fetch


def as_data_url(att: Attachment) -> str:
    if not att.validated:
        _decode_or_raise(att.data, what="Attachment")
    return f"data:{att.media_type or sniff_media_type(att.data)};base64,{att.data}"
