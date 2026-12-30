"""Module modelrouter.utils.images."""
from __future__ import annotations

import base64
import binascii

from modelrouter.exceptions import ConfigurationError

_DATA_URL_PREFIX = "data:"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_GIF_MAGICS = (b"GIF87a", b"GIF89a")
_RIFF_MAGIC = b"RIFF"
_WEBP_TAG = b"WEBP"
_DEFAULT_MEDIA_TYPE = "image/png"
__all__ = ("sniff_media_type", "to_base64", "to_bytes_and_media_type", "to_data_url")
def _compact(b64: str) -> str:
    return "".join(b64.split())
def _decode_or_raise(payload: str, *, what: str) -> bytes:
    try:
        return base64.b64decode(payload, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ConfigurationError(f"{what} is not decodable base64") from exc
def _sniff_bytes(head: bytes) -> str | None:
    if head.startswith(_PNG_MAGIC):
        return "image/png"
    if head.startswith(_JPEG_MAGIC):
        return "image/jpeg"
    if head.startswith(_GIF_MAGICS):
        return "image/gif"
    if head.startswith(_RIFF_MAGIC) and head[8:12] == _WEBP_TAG:
        return "image/webp"
    return None
def _split_data_url(image: str) -> tuple[str, str]:
    header, comma, payload = image.partition(",")
    if not comma or not header.endswith(";base64"):
        raise ConfigurationError("Expected a base64 data URL with a comma")
    return header.removeprefix(_DATA_URL_PREFIX).removesuffix(";base64"), payload
def sniff_media_type(b64: str) -> str:
    return _sniff_bytes(_decode_or_raise(_compact(b64), what="Image")) or _DEFAULT_MEDIA_TYPE
def to_base64(image: str) -> str:
    payload = _compact(_split_data_url(image)[1] if image.startswith(_DATA_URL_PREFIX) else image)
    if not payload:
        raise ConfigurationError("Expected non-empty base64 payload")
    _decode_or_raise(payload, what="Image")
    return payload
def to_data_url(image: str) -> str:
    if image.startswith(_DATA_URL_PREFIX):
        return image
    payload = to_base64(image)
    return f"data:{sniff_media_type(payload)};base64,{payload}"
def to_bytes_and_media_type(image: str) -> tuple[bytes, str]:
    declared, payload = _split_data_url(image) if image.startswith(_DATA_URL_PREFIX) else ("", image)
    payload = _compact(payload)
    if not payload:
        raise ConfigurationError("Expected non-empty base64 payload")
    raw = _decode_or_raise(payload, what="Image")
    return raw, declared or _sniff_bytes(raw) or _DEFAULT_MEDIA_TYPE
