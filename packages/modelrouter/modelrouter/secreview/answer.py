"""Validate individual tool findings and complete review answers."""

import json
import re
from typing import Never

from .model import Answer, Finding
from .remit import AREAS, SEVERITIES, STATEMENTS


class Unreadable(ValueError):
    def __init__(self, code: str = "unreadable-answer") -> None:
        self.code = code
        super().__init__(code)


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Unreadable()
    return obj


def _invalid_constant(value: str) -> Never:
    raise Unreadable()


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or re.search(r"[\ud800-\udfff]", value):
        raise Unreadable()
    return value


def _line(value: object) -> int:
    if type(value) is not int or value < 1:
        raise Unreadable()
    return value


def parse_finding(obj: object) -> Finding:
    if not isinstance(obj, dict):
        raise Unreadable()
    area = _text(obj.get("area"))
    severity = _text(obj.get("severity"))
    if area not in (*AREAS, "other") or severity not in SEVERITIES:
        raise Unreadable()

    cwe = _text(obj["cwe"]) if "cwe" in obj else None
    if cwe is not None and not re.fullmatch(r"CWE-[0-9]{1,5}", cwe):
        raise Unreadable()
    repeats = obj.get("repeats", [])
    if not isinstance(repeats, list) or any(not re.fullmatch(r"E[0-9]{1,6}", _text(n)) for n in repeats):
        raise Unreadable()
    return Finding(
        path=_text(obj.get("path")),
        line=_line(obj.get("line")),
        area=area,
        severity=severity,
        exploit=_text(obj.get("exploit")),
        evidence=_text(obj.get("evidence")),
        fix=_text(obj.get("fix")),
        end_line=_line(obj["end_line"]) if "end_line" in obj else None,
        cwe=cwe,
        repeats=tuple(repeats),
    )


def _areas(rows: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(rows, list) or len(rows) != len(AREAS):
        raise Unreadable()
    seen: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise Unreadable()
        area = _text(row.get("area"))
        statement = _text(row.get("statement"))
        if area not in AREAS or area in seen or statement not in STATEMENTS:
            raise Unreadable()
        seen[area] = statement
    return tuple(seen.items())


def parse_answer(text: str) -> Answer:
    if not isinstance(text, str):
        raise Unreadable()
    text = text.strip()
    if text.startswith("```"):
        opening, _, body = text.partition("\n")
        content, _, closing = body.rpartition("\n")
        if opening.rstrip().lower() not in ("```", "```json") or closing.strip() != "```":
            raise Unreadable()
        text = content.strip()
    try:
        obj = json.loads(text, object_pairs_hook=_unique, parse_constant=_invalid_constant)
    except (ValueError, RecursionError, OverflowError):
        obj = None
    if not isinstance(obj, dict) or obj.get("format") != "modelrouter-security-review/1":
        raise Unreadable()
    result = obj.get("result")
    if obj.get("status") != "finished" or result not in ("findings", "no-findings"):
        raise Unreadable()
    items = obj.get("findings", [])
    if not isinstance(items, list) or bool(items) != (result == "findings"):
        raise Unreadable()
    return Answer(result, tuple(parse_finding(item) for item in items), _areas(obj.get("areas")))
