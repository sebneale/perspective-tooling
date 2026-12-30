"""Validated chat messages and literal prompt formats for local models."""
from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Literal, TypedDict

from modelrouter.exceptions import ConfigurationError

logger = logging.getLogger(__name__)
Role = Literal["system", "user", "assistant"]


class ChatMessage(TypedDict):
    role: Role
    content: str


ChatTemplate = Callable[[Sequence[ChatMessage]], str]
ChatTemplateName = Literal[
    "generic", "gemma", "gemma4", "gemma4-think", "gemma4-think-suppress",
    "llama3", "llama3-official", "mistral", "chatml", "openai", "phi4",
    "qwen3", "qwen3-think", "qwen3-think-prefill", "granite", "glm", "deepseek",
]
UnsafeContentPolicy = Literal["warn", "raise", "ignore"]
_ALLOWED_ROLES = frozenset(("system", "user", "assistant"))
_UNSAFE_CONTENT_POLICIES = frozenset(("warn", "raise", "ignore"))
_DANGEROUS_TOKENS = frozenset((
    "<|im_start|>", "<|im_end|>", "<|im_sep|>", "<|begin_of_text|>",
    "<|start_header_id|>", "<|end_header_id|>", "<|eot_id|>", "[INST]", "[/INST]",
    "<<SYS>>", "<</SYS>>", "[SYSTEM_PROMPT]", "[/SYSTEM_PROMPT]",
    "<|start_of_role|>", "<|end_of_role|>", "<|end_of_text|>", "<|system|>",
    "<|user|>", "<|assistant|>", "<|endoftext|>", "[gMASK]", "<start_of_turn>",
    "<end_of_turn>", "<|turn>", "<turn|>", "<|think|>", "<|channel>",
    "<channel|>", "<s>", "</s>", "<sop>", "<bos>", "<think>", "</think>",
))
_DANGEROUS_TOKEN_RE = re.compile("|".join(re.escape(token) for token in sorted(_DANGEROUS_TOKENS)))
_DANGEROUS_FIRST_CHARS = frozenset(token[0] for token in _DANGEROUS_TOKENS)


def _validate_role(role: str) -> None:
    if role not in _ALLOWED_ROLES:
        raise ConfigurationError(f"Unknown chat message role {role!r}")


def _validate_message_shape(messages: Sequence[ChatMessage]) -> None:
    for i, message in enumerate(messages):
        if not isinstance(message, Mapping):
            raise ConfigurationError(f"messages[{i}] must be a ChatMessage mapping")
        for key in ("role", "content"):
            if key not in message:
                raise ConfigurationError(f"messages[{i}] is missing the required {key!r} key")
            if not isinstance(message[key], str):
                raise ConfigurationError(f"messages[{i}][{key!r}] must be a str")


def _has_dangerous_first_char(content: str) -> bool:
    return any(char in content for char in _DANGEROUS_FIRST_CHARS)


def _check_unsafe_content(content: str, policy: UnsafeContentPolicy, idx: int) -> None:
    if policy == "ignore" or not _has_dangerous_first_char(content):
        return
    match = _DANGEROUS_TOKEN_RE.search(content)
    if match is not None:
        message = f"messages[{idx}] contains special token {match.group()!r}"
        if policy == "raise":
            raise ConfigurationError(message)
        logger.warning(message)


def _warn_unsafe_content(content: str) -> None:
    _check_unsafe_content(content, "warn", 0)


def _turns(messages: Sequence[ChatMessage]) -> list[tuple[str, str]]:
    turns: list[tuple[str, str]] = []
    for message in messages:
        _validate_role(message["role"])
        content = message["content"].strip()
        if content:
            turns.append((message["role"], content))
    return turns


def render_generic(messages: Sequence[ChatMessage]) -> str:
    return "\n".join([f"{role.title()}: {text}" for role, text in _turns(messages)] + ["Assistant:"])


def render_gemma(messages: Sequence[ChatMessage]) -> str:
    turns = _turns(messages)
    system = "\n\n".join(text for role, text in turns if role == "system")
    parts = []
    for role, text in turns:
        if role == "system":
            continue
        if role == "user" and system:
            text = system + "\n\n" + text
            system = ""
        parts.append(f"<start_of_turn>{'model' if role == 'assistant' else role}\n{text}\n<end_of_turn>")
    if system:
        parts.append(f"<start_of_turn>user\n{system}\n<end_of_turn>")
    return "\n".join(parts + ["<start_of_turn>model"])


def _render_gemma4_turns(messages: Sequence[ChatMessage]) -> list[str]:
    return [f"<|turn>{'model' if role == 'assistant' else role}\n{text}<turn|>\n"
            for role, text in _turns(messages)]


def render_gemma4(messages: Sequence[ChatMessage]) -> str:
    return "<bos>" + "".join(_render_gemma4_turns(messages)) + "<|turn>model\n"


def render_gemma4_think(messages: Sequence[ChatMessage]) -> str:
    nonblank = [message for message in messages if message["content"].strip()]
    system = ""
    if nonblank and nonblank[0]["role"] == "system":
        system = nonblank[0]["content"].strip()
        nonblank = nonblank[1:]
    return ("<bos><|turn>system\n<|think|>\n" + system + "<turn|>\n"
            + "".join(_render_gemma4_turns(nonblank)) + "<|turn>model\n")


def render_gemma4_think_suppress(messages: Sequence[ChatMessage]) -> str:
    return render_gemma4(messages) + "<|channel>thought\n<channel|>"


def render_llama3(messages: Sequence[ChatMessage]) -> str:
    turns = _turns(messages)
    system = "\n\n".join(text for role, text in turns if role == "system")
    body = f"<<SYS>>\n{system}\n<</SYS>>\n\n" if system else ""
    body += "\n".join(f"{role.title()}: {text}" for role, text in turns if role != "system")
    body = body.strip()
    return "<s>[INST] " + (body + " " if body else "") + "[/INST]"


def render_llama3_official(messages: Sequence[ChatMessage]) -> str:
    return ("<|begin_of_text|>" + "".join(
        f"<|start_header_id|>{role}<|end_header_id|>\n\n{text}<|eot_id|>"
        for role, text in _turns(messages)) + "<|start_header_id|>assistant<|end_header_id|>\n\n")


def render_mistral(messages: Sequence[ChatMessage]) -> str:
    turns = _turns(messages)
    system = "\n\n".join(text for role, text in turns if role == "system")
    body = f"[SYSTEM_PROMPT]{system}[/SYSTEM_PROMPT]" if system else ""
    body += "".join(f"[INST]{text}[/INST]" if role == "user" else f"{text}</s>"
                    for role, text in turns if role != "system")
    return body or "[INST][/INST]"


def render_chatml(messages: Sequence[ChatMessage]) -> str:
    return "".join(f"<|im_start|>{role}\n{text}<|im_end|>\n"
                   for role, text in _turns(messages)) + "<|im_start|>assistant\n"


def render_phi4(messages: Sequence[ChatMessage]) -> str:
    return "".join(f"<|im_start|>{role}<|im_sep|>\n{text}<|im_end|>\n"
                   for role, text in _turns(messages)) + "<|im_start|>assistant<|im_sep|>\n"


def render_qwen3(messages: Sequence[ChatMessage]) -> str:
    return render_chatml(messages) + "<think>\n\n</think>\n\n"


def render_qwen3_think(messages: Sequence[ChatMessage]) -> str:
    return render_chatml(messages)


def render_qwen3_think_prefill(messages: Sequence[ChatMessage]) -> str:
    return render_chatml(messages) + "<think>\n"


def render_granite(messages: Sequence[ChatMessage]) -> str:
    return "".join(f"<|start_of_role|>{role}<|end_of_role|>{text}<|end_of_text|>\n"
                   for role, text in _turns(messages)) + "<|start_of_role|>assistant<|end_of_role|>"


def render_glm(messages: Sequence[ChatMessage]) -> str:
    return "[gMASK]<sop>" + "".join(f"<|{role}|>\n{text}\n"
                                     for role, text in _turns(messages)) + "<|assistant|>\n"


def render_deepseek(messages: Sequence[ChatMessage]) -> str:
    parts = ["<|begin_of_text|>"]
    for role, text in _turns(messages):
        if role == "system":
            parts.append(text + "\n\n")
        elif role == "user":
            parts.append(f"User: {text}\n\n")
        else:
            parts.append(f"Assistant: {text}<|end_of_text|>")
    return "".join(parts) + "Assistant:"


_TEMPLATES: dict[ChatTemplateName, ChatTemplate] = {
    "generic": render_generic, "gemma": render_gemma, "gemma4": render_gemma4,
    "gemma4-think": render_gemma4_think, "gemma4-think-suppress": render_gemma4_think_suppress,
    "llama3": render_llama3, "llama3-official": render_llama3_official, "mistral": render_mistral,
    "chatml": render_chatml, "openai": render_chatml, "phi4": render_phi4,
    "qwen3": render_qwen3, "qwen3-think": render_qwen3_think,
    "qwen3-think-prefill": render_qwen3_think_prefill, "granite": render_granite,
    "glm": render_glm, "deepseek": render_deepseek,
}


def apply_chat_template(messages: Sequence[ChatMessage], template: ChatTemplateName | ChatTemplate,
                        *, on_unsafe_content: UnsafeContentPolicy = "warn") -> str:
    if on_unsafe_content not in _UNSAFE_CONTENT_POLICIES:
        raise ConfigurationError("`on_unsafe_content` must be one of 'warn', 'raise', 'ignore'")
    _validate_message_shape(messages)
    for idx, message in enumerate(messages):
        _check_unsafe_content(message["content"], on_unsafe_content, idx)
    if callable(template):
        return template(messages)
    if template not in _TEMPLATES:
        raise ConfigurationError(f"Unknown chat template {template!r}")
    return _TEMPLATES[template](messages)


__all__ = (
    "Role", "ChatMessage", "ChatTemplate", "ChatTemplateName", "UnsafeContentPolicy", "apply_chat_template",
    "render_chatml", "render_deepseek", "render_gemma", "render_gemma4", "render_gemma4_think",
    "render_gemma4_think_suppress", "render_generic", "render_glm", "render_granite", "render_llama3",
    "render_llama3_official", "render_mistral", "render_phi4", "render_qwen3", "render_qwen3_think",
    "render_qwen3_think_prefill",
)
