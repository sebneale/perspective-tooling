"""Local llama.cpp completion using temporary prompt and schema files."""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import subprocess
import time
import weakref
from pathlib import Path
from typing import Any, ClassVar

from modelrouter.exceptions import BackendError, BackendNotAvailable, BackendTimeout, ConfigurationError
from modelrouter.utils._argvfile import argv_free_files
from modelrouter.utils._async import bounded_map
from modelrouter.utils._secrets import module_logger
from modelrouter.utils.chat import ChatTemplate, ChatTemplateName
from modelrouter.utils.media import Attachment

from ._templating import (
    TemplateSpec,
    is_gemma4_model,
    render_for_backend,
    resolve_template,
    split_reasoning_output,
    thinking_template_for_model,
    warn_if_auto_unresolved,
)
from .base import (
    BackendCapabilities,
    GenerationResult,
    LLMBackend,
    StopSeq,
    ThinkingConfig,
    _reject_unsupported_kinds,
    _validate_attachments,
    resolve_thinking_config,
    unsupported_thinking_fields,
)

__all__ = ("LlamaCppBackend",)
logger: logging.Logger = module_logger(__name__)
_SUPPORTED_KINDS: frozenset[str] = frozenset()
_FRONTEND_MISMATCH_SIGNATURE: str = "--no-conversation is not supported by llama-cli"


def _excerpt(text: str) -> str:
    text = text.strip()
    return text if len(text) <= 2000 else text[:2000] + "...[truncated]"


def _raise_if_frontend_mismatch(stderr: str) -> None:
    if _FRONTEND_MISMATCH_SIGNATURE in stderr.lower():
        raise ConfigurationError(f"`gen_bin` must name llama-completion: {_excerpt(stderr)}")


def _redact_cmd_for_log(cmd: list[str]) -> str:
    return " ".join(
        argument[:80] + "...[truncated]"
        if index and cmd[index - 1] == "-p" and len(argument) > 80 else argument
        for index, argument in enumerate(cmd)
    )


class LlamaCppBackend(LLMBackend):
    supports_images = False
    capabilities: ClassVar[BackendCapabilities] = BackendCapabilities(
        supports_thinking=True, supports_json_mode=True, supports_json_schema=True,
    )

    def __init__(
        self, *, gen_bin: str | Path, model_id: str | Path, threads: int | None = 4,
        num_ctx: int | None = None, ctx_size: int | None = None, gpu_layers: int | None = 0,
        timeout_seconds: float | None = None, verbose: bool = True, skip_model_check: bool = False,
        json_grammar_file: str | Path | None = None, json_schema: str | None = None,
        system_prompt: str | None = None, chat_template: TemplateSpec = None, max_concurrency: int = 4,
        **unknown_kwargs: Any,
    ) -> None:
        if unknown_kwargs:
            logger.warning("unrecognised constructor kwargs: %s", sorted(unknown_kwargs))
        binary = Path(str(gen_bin)).expanduser()
        resolved = str(binary) if binary.is_file() else shutil.which(str(gen_bin))
        if not resolved:
            raise BackendNotAvailable("Completion executable not found")
        self.cli_path = resolved
        model = Path(str(model_id)).expanduser()
        if not model.is_file():
            raise BackendNotAvailable("Model file not found")
        self.model_path = str(model)
        if num_ctx is not None and ctx_size is not None and int(num_ctx) != int(ctx_size):
            raise ConfigurationError("num_ctx and ctx_size disagree")
        context = num_ctx if num_ctx is not None else ctx_size
        self.num_ctx = self.ctx_size = 2048 if context is None else int(context)
        self.threads = 4 if threads is None else int(threads)
        self.gpu_layers = 0 if gpu_layers is None else int(gpu_layers)
        self.timeout_seconds = float(timeout_seconds) if timeout_seconds is not None else None
        self.skip_model_check = bool(skip_model_check)
        self.json_schema, self.system_prompt, self.chat_template = json_schema, system_prompt, chat_template
        self._verbose = verbose
        warn_if_auto_unresolved(chat_template, self.model_path, "LlamaCppBackend")
        if self.threads <= 0:
            raise ConfigurationError("threads must be positive")
        if self.num_ctx <= 0:
            raise ConfigurationError("num_ctx must be positive")
        if self.gpu_layers < -1:
            raise ConfigurationError("gpu_layers must be at least -1")
        if self.timeout_seconds is not None and self.timeout_seconds <= 0:
            raise ConfigurationError("timeout_seconds must be positive")
        self._max_concurrency = int(max_concurrency)
        if self._max_concurrency < 1:
            raise ConfigurationError("max_concurrency must be positive")
        grammar = (
            Path(__file__).parent / "grammars" / "json.gbnf"
            if json_grammar_file is None else Path(str(json_grammar_file)).expanduser()
        )
        if not grammar.is_file():
            raise ConfigurationError("json_grammar_file not found")
        self.json_grammar_file = str(grammar)
        self._semaphores: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
            weakref.WeakKeyDictionary()
        )
        if self.skip_model_check:
            if verbose:
                logger.info("skipping model compatibility check")
        else:
            command = [
                self.cli_path, "-m", self.model_path, "-p", "Hello", "-n", "1", "-t", "1", "-c", "32",
                "--simple-io", "--no-display-prompt", "--no-conversation",
            ]
            if self.gpu_layers != 0:
                command.extend(("--gpu-layers", str(self.gpu_layers)))
            self._run(command, self.timeout_seconds if self.timeout_seconds is not None else 60.0, probe=True)

    @property
    def resolved_chat_template(self) -> ChatTemplateName | ChatTemplate | None:
        return resolve_template(self.chat_template, self.model_path)

    def resolved_chat_template_for_call(
        self, thinking_config: ThinkingConfig | None, thinking: bool | None,
    ) -> ChatTemplateName | ChatTemplate | None:
        template, _, _ = self._thinking(thinking_config, thinking, structured=False)
        return resolve_template(template, self.model_path)

    def _thinking(
        self, thinking_config: ThinkingConfig | None, thinking: bool | None, *, structured: bool,
    ) -> tuple[TemplateSpec, bool, bool]:
        config, legacy = resolve_thinking_config(thinking_config, thinking)
        default = (self.chat_template, False, False)
        if config is None or not config.requested:
            return default
        if unsupported_thinking_fields(config, allowed=frozenset({"enabled", "include_reasoning"})):
            raise ConfigurationError("unsupported field in thinking config")
        enabled = config.enabled if config.enabled is not None else config.include_reasoning
        if enabled and structured:
            if legacy:
                return default
            raise ConfigurationError("Thinking is incompatible with JSON grammar")
        native = thinking_template_for_model(self.model_path, enabled=enabled)
        if native is None:
            if legacy:
                return default
            raise ConfigurationError("No verified thinking template for this model")
        if not legacy and self.chat_template not in (None, "auto"):
            allowed = (
                {"gemma4", "gemma4-think", "gemma4-think-suppress"} if is_gemma4_model(self.model_path)
                else {"qwen3", "qwen3-think", "qwen3-think-prefill"}
            )
            explicit = self.resolved_chat_template
            if not isinstance(explicit, str) or explicit not in allowed:
                raise ConfigurationError("Thinking cannot silently replace the explicit template")
        return native, enabled, config.include_reasoning

    def _files(
        self, prompt: str, template: TemplateSpec, json_mode: bool, output_schema: dict[str, Any] | None,
    ) -> list[tuple[str, str]]:
        text = render_for_backend(
            prompt, chat_template=template, model=self.model_path, system_prompt=self.system_prompt,
        )
        if "\x00" in text:
            raise ConfigurationError("Prompt contains NUL")
        payloads = [(".txt", text)]
        if json_mode or output_schema is not None:
            schema = json.dumps(output_schema) if output_schema is not None else self.json_schema
            if schema:
                payloads.append((".json", schema))
        return payloads

    def _command(
        self, paths: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, json_mode: bool, thinking_on: bool,
    ) -> list[str]:
        command = [
            self.cli_path, "-m", self.model_path, "-f", paths[0], "-n", str(int(max_new_tokens)),
            "-t", str(self.threads), "--temp", str(float(temperature)), "-c", str(self.num_ctx),
            "--no-conversation", "--simple-io", "--no-display-prompt",
        ]
        if thinking_on:
            command.append("--special")
        if self.gpu_layers != 0:
            command.extend(("--gpu-layers", str(self.gpu_layers)))
        if top_p is not None:
            command.extend(("--top-p", str(float(top_p))))
        if top_k is not None:
            command.extend(("--top-k", str(int(top_k))))
        if json_mode or len(paths) > 1:
            if not self.json_grammar_file:
                raise ConfigurationError("json_grammar_file is required")
            command.extend(("--grammar-file", self.json_grammar_file))
            if len(paths) > 1:
                command.extend(("-jf", paths[1]))
        return command

    def _run(self, command: list[str], timeout: float | None, *, probe: bool = False) -> str:
        started = time.monotonic()
        if self._verbose:
            logger.info("Running %s", _redact_cmd_for_log(command))
        try:
            process = subprocess.run(
                command, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise BackendTimeout("llama.cpp timed out") from exc
        except OSError as exc:
            raise BackendNotAvailable("OS error running llama.cpp") from exc
        except subprocess.SubprocessError as exc:
            raise BackendError("Subprocess error running llama.cpp") from exc
        if process.returncode != 0:
            stderr = _excerpt(process.stderr or "")
            _raise_if_frontend_mismatch(stderr)
            label = "compatibility check" if probe else f"Exit code: {process.returncode}"
            raise BackendError(f"{label}: {stderr}")
        if self._verbose:
            logger.info("llama.cpp completed in %.3f seconds", time.monotonic() - started)
        return (process.stdout or "").strip()

    async def _arun(self, command: list[str]) -> str:
        if self._verbose:
            logger.info("Running %s", _redact_cmd_for_log(command))
        try:
            process = await asyncio.create_subprocess_exec(
                *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=self.timeout_seconds)
            except TimeoutError as exc:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                try:
                    await process.communicate()
                except ProcessLookupError:
                    pass
                raise BackendTimeout("llama.cpp timed out") from exc
        except OSError as exc:
            raise BackendNotAvailable("OS error running llama.cpp") from exc
        if process.returncode != 0:
            excerpt = _excerpt(stderr.decode("utf-8", errors="replace"))
            _raise_if_frontend_mismatch(excerpt)
            raise BackendError(f"llama.cpp exit {process.returncode}: {excerpt}")
        return stdout.decode("utf-8", errors="replace").strip()

    def _result(self, text: str, thinking_on: bool, disclose: bool) -> GenerationResult:
        answer, trace = split_reasoning_output(text, self.model_path) if thinking_on else (text.strip(), None)
        reasoning = trace if disclose else None
        return GenerationResult(
            text=answer, finish_reason="unknown", reasoning=reasoning,
            reasoning_kind="trace" if reasoning is not None else None,
        )

    def _semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        for previous in list(self._semaphores):
            if previous.is_closed():
                self._semaphores.pop(previous, None)
        semaphore = self._semaphores.get(loop)
        if semaphore is None:
            semaphore = asyncio.Semaphore(self._max_concurrency)
            self._semaphores[loop] = semaphore
        return semaphore

    def batch_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResult]:
        _validate_attachments(attachments, len(prompts))
        _reject_unsupported_kinds(attachments, supported=_SUPPORTED_KINDS, backend_label="llama_cpp")
        template, enabled, disclose = self._thinking(
            thinking_config, thinking, structured=json_mode or output_schema is not None,
        )
        results = []
        for prompt in prompts:
            with argv_free_files(self._files(prompt, template, json_mode, output_schema)) as paths:
                command = self._command(paths, temperature, top_p, top_k, max_new_tokens, json_mode, enabled)
                text = self._run(command, self.timeout_seconds)
            results.append(self._result(text, enabled, disclose))
        return results

    async def abatch_generate_detailed(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[GenerationResult]:
        _validate_attachments(attachments, len(prompts))
        _reject_unsupported_kinds(attachments, supported=_SUPPORTED_KINDS, backend_label="llama_cpp")
        template, enabled, disclose = self._thinking(
            thinking_config, thinking, structured=json_mode or output_schema is not None,
        )
        semaphore = self._semaphore()

        async def generate(prompt: str) -> GenerationResult:
            with argv_free_files(self._files(prompt, template, json_mode, output_schema)) as paths:
                command = self._command(paths, temperature, top_p, top_k, max_new_tokens, json_mode, enabled)
                async with semaphore:
                    text = await self._arun(command)
            return self._result(text, enabled, disclose)

        return await bounded_map(prompts, generate, max_workers=self._max_concurrency)

    def batch_generate(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[str]:
        return [result.text for result in self.batch_generate_detailed(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            keep_alive, thinking, thinking_config, output_schema, attachments,
        )]

    async def abatch_generate(
        self, prompts: list[str], temperature: float, top_p: float | None, top_k: int | None,
        max_new_tokens: int, stop: StopSeq, json_mode: bool, keep_alive: str | int | None = None,
        thinking: bool | None = None, thinking_config: ThinkingConfig | None = None,
        output_schema: dict[str, Any] | None = None, attachments: list[list[Attachment]] | None = None,
    ) -> list[str]:
        return [result.text for result in await self.abatch_generate_detailed(
            prompts, temperature, top_p, top_k, max_new_tokens, stop, json_mode,
            keep_alive, thinking, thinking_config, output_schema, attachments,
        )]
