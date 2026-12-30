import re


def _explicit_secret(value: str) -> bool:
    return "Bearer " in value or value.startswith(("sk-", "sk-ant-", "AIza", "ghp_", "xox"))


def _secret(value: str) -> bool:
    return _explicit_secret(value) or re.fullmatch(r"[A-Za-z0-9_-]{32,}", value) is not None
