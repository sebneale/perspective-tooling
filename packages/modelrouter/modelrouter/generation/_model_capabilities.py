"""Module modelrouter.generation._model_capabilities."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

__all__ = [
    "Gemma4Variant",
    "GeminiThinkingLimits",
    "OPENAI_REASONING_EFFORTS",
    "VLLM_REASONING_EFFORTS",
    "gemini_thinking_limits",
    "gemma4_variant",
    "is_deepseek_r1_model",
    "is_gemma4_model",
    "is_gemma_legacy_model",
    "is_gpt_oss_model",
    "is_qwen3_text_model",
    "is_qwen_vl_model",
    "qwen3_prefills_thinking",
]


# --------------------------------------------------------------------------- #
# Model-family detection
# --------------------------------------------------------------------------- #

# "vl" as its own letter-token (``qwen3-vl``, ``qwen2.5vl``) — must not match
# inside a longer letter run: a served-model name suffixed "-vllm" would
# otherwise route to the VL template, silently re-enabling qwen3 thinking.
_VL_TOKEN = re.compile(r"(?<![a-z])vl(?![a-z])")
_QWEN_THINK_PREFILL_MODEL = re.compile(r"(?:^|[/_.:-])qwen-?3[.]([56])(?=$|[/_.:-])")
_GEMMA4_MODEL = re.compile(r"(?:^|[/_.:-])gemma-?4(?=$|[/_.:-])")
_QWEN3_MODEL = re.compile(r"(?:^|[/_.:-])qwen-?3(?:[.]\d+)?(?=$|[/_.:-])")
_GEMMA_LEGACY_MODEL = re.compile(r"(?:^|[/_.:-])gemma-?[23](?=$|[/_.:-])")

# DeepSeek-R1 distills report ``family=llama`` but support thinking; the caller
# scopes this to that family so plain llama3.x stays unaffected.
_DEEPSEEK_R1_MODEL_RE = re.compile(r"^deepseek-r1(?:[:\-]|$)", re.IGNORECASE)
_GPT_OSS_MODEL_RE = re.compile(r"(?:^|[/_.:-])gpt-?oss(?=$|[/_.:-])", re.IGNORECASE)

Gemma4Variant = Literal["e2b", "e4b", "12b", "26b-a4b", "31b"]


def is_gemma4_model(model: str) -> bool:
    """Return whether a fleet tag or namespaced model id identifies Gemma 4."""
    return _GEMMA4_MODEL.search(model.strip().lower()) is not None


def _has_model_token(name: str, token: str) -> bool:
    return re.search(rf"(?:^|[-/.:]){re.escape(token)}(?=$|[-/.:])", name) is not None


def gemma4_variant(model: str) -> Gemma4Variant | None:
    """Resolve all five official Gemma 4 sizes from tags, paths, or HF ids."""
    if not is_gemma4_model(model):
        return None
    name = model.strip().lower().replace("_", "-")
    if _has_model_token(name, "e2b"):
        return "e2b"
    if _has_model_token(name, "e4b"):
        return "e4b"
    if _has_model_token(name, "12b"):
        return "12b"
    if _has_model_token(name, "26b-a4b") or _has_model_token(name, "26b"):
        return "26b-a4b"
    if _has_model_token(name, "31b"):
        return "31b"
    return None


def is_qwen3_text_model(model: str) -> bool:
    """Return whether ``model`` is Qwen3-family text rather than Qwen-VL."""
    name = model.strip().lower()
    return _QWEN3_MODEL.search(name) is not None and _VL_TOKEN.search(name) is None


def is_qwen_vl_model(model: str) -> bool:
    """Return whether ``model`` is a Qwen vision-language tag."""
    name = model.strip().lower()
    return "qwen" in name and _VL_TOKEN.search(name) is not None


def qwen3_prefills_thinking(model: str) -> bool:
    """Return whether the official Qwen template pre-fills ``<think>``."""
    return _QWEN_THINK_PREFILL_MODEL.search(model.strip().lower()) is not None


def is_gemma_legacy_model(model: str) -> bool:
    """Return whether ``model`` is Gemma 2 / Gemma 3 (the ``<start_of_turn>`` scheme)."""
    return _GEMMA_LEGACY_MODEL.search(model.strip().lower()) is not None


def is_gpt_oss_model(model: str) -> bool:
    """Return whether ``model`` is a GPT-OSS tag (levels only, cannot disable)."""
    return _GPT_OSS_MODEL_RE.search(model) is not None


def is_deepseek_r1_model(model: str) -> bool:
    """Return whether ``model`` is a DeepSeek-R1 tag or distill."""
    return _DEEPSEEK_R1_MODEL_RE.match(model) is not None


# --------------------------------------------------------------------------- #
# Reasoning-effort vocabularies
# --------------------------------------------------------------------------- #
#
# `ReasoningEffort` in `base.py` is the *union* across providers; no provider
# accepts all of it. Each backend validates against its own vocabulary so an
# unsupported value fails locally with `ConfigurationError` rather than as a
# provider 4xx — the honored-or-raised rule, and one fewer round trip.

#: vLLM Chat Completions ``reasoning_effort``.
VLLM_REASONING_EFFORTS: frozenset[str] = frozenset({"none", "low", "medium", "high"})

#: OpenAI Responses ``reasoning.effort``.
#:
#: Deliberately the **union across OpenAI model families**, not a per-model set:
#: which families accept which level moves faster than this library releases,
#: and wrongly rejecting a level OpenAI does accept would be worse than the
#: provider 400 this validation replaces. OpenAI's vocabulary excludes ``"max"``,
#: so that shared ReasoningEffort value is rejected locally.
#:
#: A level OpenAI accepts on some family but not the caller's still surfaces as
#: a provider error, which is correct: only the provider knows that.
OPENAI_REASONING_EFFORTS: frozenset[str] = frozenset({"none", "minimal", "low", "medium", "high", "xhigh"})


# --------------------------------------------------------------------------- #
# Gemini thinking limits
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class GeminiThinkingLimits:
    """Supported reasoning levels or inclusive token budget bounds."""

    levels: frozenset[str] | None = None
    budget_range: tuple[int, int] | None = None
    can_disable: bool = True


def gemini_thinking_limits(model: str) -> GeminiThinkingLimits | None:
    """Return the first matching family rule, or fail closed for unknown names."""
    name = model.lower()
    if "gemini-3-pro-preview" in name:
        return GeminiThinkingLimits(levels=frozenset({"low", "high"}), can_disable=False)
    if "gemini-3.1-pro" in name:
        return GeminiThinkingLimits(levels=frozenset({"low", "medium", "high"}), can_disable=False)
    if "gemini-3" in name:
        levels = {"minimal", "high"} if "flash-lite-image" in name else {"minimal", "low", "medium", "high"}
        return GeminiThinkingLimits(levels=frozenset(levels), can_disable=False)
    if "gemini-2.5" in name:
        if "pro" in name and "flash" not in name:
            return GeminiThinkingLimits(budget_range=(128, 32768), can_disable=False)
        if "flash-lite" in name:
            return GeminiThinkingLimits(budget_range=(512, 24576))
        return GeminiThinkingLimits(budget_range=(1, 24576))
    return None
