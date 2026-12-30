"""Credential validation and best-effort redaction without optional dependencies."""

from __future__ import annotations

import logging
import re
import threading
import traceback
import weakref

from modelrouter.exceptions import ConfigurationError


def validate_api_key(key: object) -> str | None:
    if key is None or (isinstance(key, str) and all(c == " " for c in key)):
        return None
    if not isinstance(key, str) or any(not "!" <= c <= "~" for c in key):
        raise ConfigurationError("Invalid authentication configuration")
    return key


def _secret_renderings(key: str) -> list[str]:
    """Literal and up to two escaping layers used by repr and JSON emitters."""
    renderings = {key}
    level = {key}
    for _ in range(2):
        next_level = set()
        for value in level:
            for quotes in ("", "'", '"', "'\""):
                escaped = value.replace("\\", "\\\\")
                for quote in quotes:
                    escaped = escaped.replace(quote, "\\" + quote)
                next_level.add(escaped)
        renderings.update(next_level)
        level = next_level
    return sorted(renderings, key=lambda value: (-len(value), value))


def redact_secret(text: str, key: str | None) -> str:
    if not key:
        return text
    text = re.sub(r"(\bbearer\s+)\S+", r"\1***", text, flags=re.IGNORECASE)
    for rendering in _secret_renderings(key):
        text = text.replace(rendering, "***")
    return text


def _needs_redaction(value: object, key: str, seen: set[int]) -> bool:
    if isinstance(value, str):
        return redact_secret(value, key) != value
    if not isinstance(value, (tuple, list, dict)) or id(value) in seen:
        return False
    seen.add(id(value))
    if isinstance(value, dict):
        return any(_needs_redaction(k, key, seen) or _needs_redaction(v, key, seen) for k, v in value.items())
    return any(_needs_redaction(item, key, seen) for item in value)


def _redact_value(value: object, key: str, active: set[int]) -> object:
    if isinstance(value, str):
        redacted = redact_secret(value, key)
        return value if redacted == value else redacted
    if not isinstance(value, (tuple, list, dict)):
        return value
    if id(value) in active:
        return "<recursive container>"
    if not _needs_redaction(value, key, set()):
        return value
    active.add(id(value))
    try:
        if isinstance(value, dict):
            pairs = [(_redact_value(k, key, active), _redact_value(v, key, active)) for k, v in value.items()]
            if all(k is old_k and v is old_v for (k, v), (old_k, old_v) in zip(pairs, value.items(), strict=True)):
                return value
            return dict(pairs)
        items = [_redact_value(v, key, active) for v in value]
        if all(item is original for item, original in zip(items, value, strict=True)):
            return value
        return tuple(items) if isinstance(value, tuple) else items
    finally:
        active.remove(id(value))


def scrub_exception_chain(exc: BaseException, key: str | None) -> None:
    """Scrub both links, preserving exception identity and tolerating hostile attributes."""
    if not key:
        return
    renderings = _secret_renderings(key)
    pending = [exc]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        for link in ("__cause__", "__context__"):
            try:
                child = getattr(current, link)
                if isinstance(child, BaseException):
                    pending.append(child)
            except BaseException:
                pass
        try:
            names = set(vars(current)) | {"args", "__notes__", "strerror", "filename", "filename2"}
        except BaseException:
            names = {"args", "__notes__", "strerror", "filename", "filename2"}
        for name in names:
            try:
                value = getattr(current, name)
                redacted = _redact_value(value, key, set())
                if redacted is not value:
                    setattr(current, name, redacted)
            except BaseException:
                pass
        try:
            text = str(current)
            representation = repr(current)
            if any(rendering in text or rendering in representation for rendering in renderings):
                current.args = (redact_secret(text, key),)
        except BaseException:
            try:
                current.args = ("Redacted exception",)
            except BaseException:
                pass


_LOCK = threading.RLock()
_OWNERS: dict[int, tuple[weakref.ReferenceType[object], set[str]]] = {}


def register_secret(owner: object, key: str | None) -> None:
    """Keep keys for their owners' lifetimes; publish each new owner and initial key atomically.

    For a nonempty key, the owner must be weak-referenceable or TypeError is raised.
    """
    if not key:
        return
    identity = id(owner)

    def forget(ref: weakref.ReferenceType[object]) -> None:
        with _LOCK:
            entry = _OWNERS.get(identity)
            if entry is not None and entry[0] is ref:
                del _OWNERS[identity]

    with _LOCK:
        entry = _OWNERS.get(identity)
        if entry is None or entry[0]() is not owner:
            entry = (weakref.ref(owner, forget), {key})
            _OWNERS[identity] = entry
        else:
            entry[1].add(key)


def _live_secrets() -> list[str]:
    with _LOCK:
        entries = list(_OWNERS.values())
        return sorted({key for ref, keys in entries if ref() is not None for key in keys},
                      key=lambda key: (-len(key), key))


class _RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            secrets = _live_secrets()
            if not secrets:
                return True

            def redact(text: str) -> str:
                for key in secrets:
                    text = redact_secret(text, key)
                return text

            try:
                message = record.getMessage()
            except BaseException:
                message = str(record.msg)
                if record.args:
                    args = record.args
                    values = args.items() if isinstance(args, dict) else args
                    message += " " + " ".join(str(arg) for arg in values)
            record.msg = redact(message)
            record.args = None
            if record.exc_info and isinstance(record.exc_info[1], BaseException):
                for key in secrets:
                    scrub_exception_chain(record.exc_info[1], key)
                record.exc_text = redact("".join(traceback.format_exception(*record.exc_info)))
            if record.exc_text:
                record.exc_text = redact(record.exc_text)
            if record.stack_info:
                record.stack_info = redact(record.stack_info)
        except BaseException:
            # A broken __str__ or traceback formatter must not leak the original record.
            record.msg = "Redacted log record"
            record.args = None
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


REDACTION_FILTER = _RedactionFilter()


def module_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.addFilter(REDACTION_FILTER)
    return logger


def attach_log_filters() -> None:
    roots = ("modelrouter", "pbawrapper", "openai", "anthropic", "httpx", "httpx2", "httpcore", "httpcore2")
    for name, logger in list(logging.Logger.manager.loggerDict.items()):
        if isinstance(logger, logging.Logger) and any(name == root or name.startswith(root + ".") for root in roots):
            logger.addFilter(REDACTION_FILTER)
