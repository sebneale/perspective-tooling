"""Select local-model templates and separate native reasoning from answers."""

from __future__ import annotations

import logging
import re
from typing import Literal

from modelrouter.exceptions import BackendError, ConfigurationError
from modelrouter.utils.chat import ChatMessage, ChatTemplate, ChatTemplateName, apply_chat_template

from ._model_capabilities import Gemma4Variant as Gemma4Variant
from ._model_capabilities import gemma4_variant as gemma4_variant
from ._model_capabilities import is_gemma4_model as is_gemma4_model
from ._model_capabilities import (
    is_gemma_legacy_model,
    is_qwen3_text_model,
    is_qwen_vl_model,
    qwen3_prefills_thinking,
)

__all__ = (
    "auto_template_for_model",
    "gemma4_off_template",
    "raise_if_auto_unresolved",
    "render_for_backend",
    "resolve_template",
    "split_reasoning_output",
    "thinking_template_for_model",
    "warn_if_auto_unresolved",
)

logger = logging.getLogger(__name__)
TemplateSpec = ChatTemplateName | ChatTemplate | Literal["auto"] | None

_GEMMA4_THOUGHT_BLOCK = re.compile(r"<\|channel>thought(.*?)<channel\|>", re.DOTALL)
_QWEN_THOUGHT_BLOCK = re.compile(r"\A(?:<think>\s*)?(.*?)</think>", re.DOTALL)
_OUTPUT_SUFFIX = re.compile(r"(?:<turn\|>|<\|im_end\|>)\s*\Z")


def gemma4_off_template(model: str) -> ChatTemplateName:
    if gemma4_variant(model) in ("e2b", "e4b"):
        return "gemma4"
    return "gemma4-think-suppress"


def thinking_template_for_model(model: str, *, enabled: bool) -> ChatTemplateName | None:
    if is_gemma4_model(model):
        return "gemma4-think" if enabled else gemma4_off_template(model)
    if is_qwen3_text_model(model):
        if not enabled:
            return "qwen3"
        if qwen3_prefills_thinking(model):
            return "qwen3-think-prefill"
        return "qwen3-think"
    return None


def auto_template_for_model(model: str) -> ChatTemplateName | None:
    if is_qwen_vl_model(model):
        return "chatml"
    if is_qwen3_text_model(model):
        return "qwen3"
    if is_gemma4_model(model):
        return gemma4_off_template(model)
    if is_gemma_legacy_model(model):
        return "gemma"
    return None


def warn_if_auto_unresolved(chat_template: TemplateSpec, model: str, backend_label: str) -> None:
    if chat_template == "auto" and auto_template_for_model(model) is None:
        logger.warning(
            "%s: auto template unresolved for model %r; prompts will be sent untemplated", backend_label, model,
        )


def raise_if_auto_unresolved(chat_template: TemplateSpec, model: str) -> None:
    """Opt in to rejecting an unresolved auto template before rendering."""
    if chat_template == "auto" and auto_template_for_model(model) is None:
        raise ConfigurationError(f"auto chat template unresolved for model {model!r}")


def resolve_template(chat_template: TemplateSpec, model: str) -> ChatTemplateName | ChatTemplate | None:
    if chat_template is None or callable(chat_template):
        return chat_template
    if chat_template == "auto":
        return auto_template_for_model(model)
    return chat_template


def render_for_backend(
    prompt: str, *, chat_template: TemplateSpec, model: str, system_prompt: str | None,
) -> str:
    resolved = resolve_template(chat_template, model)
    if resolved is None:
        return f"{system_prompt}\n\n{prompt}" if system_prompt else str(prompt)
    messages: list[ChatMessage] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": str(prompt)})
    return apply_chat_template(messages, resolved)


def split_reasoning_output(text: str, model: str) -> tuple[str, str | None]:
    answer = text.strip()
    thought: str | None = None
    block = None
    if is_gemma4_model(model):
        block = _GEMMA4_THOUGHT_BLOCK.search(answer)
        if block is None and "<|channel>thought" in answer:
            raise BackendError("Unclosed thought channel prevents recovering the answer")
    elif is_qwen3_text_model(model):
        block = _QWEN_THOUGHT_BLOCK.search(answer)
        if block is None and ("<think>" in answer or qwen3_prefills_thinking(model)):
            raise BackendError("Unclosed thought channel prevents recovering the answer")
    if block is not None:
        thought = block.group(1).strip() or None
        answer = answer[block.end():].strip()
    return _OUTPUT_SUFFIX.sub("", answer, count=1).strip(), thought
