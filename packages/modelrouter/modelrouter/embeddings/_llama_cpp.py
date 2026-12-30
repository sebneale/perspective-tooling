"""Run llama.cpp embeddings with text payloads carried in temporary files."""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import subprocess
import weakref
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from modelrouter.exceptions import BackendError, BackendNotAvailable, BackendTimeout, ConfigurationError
from modelrouter.utils._argvfile import argv_free_files
from modelrouter.utils._async import bounded_map

from .base import EmbeddingBackend, FloatVec

logger = logging.getLogger(__name__)
__all__ = ("LlamaCppEmbeddingBackend",)


def _redact_cmd_for_log(cmd: list[str]) -> str:
    arguments = list(cmd)
    for index in range(1, len(cmd)):
        if cmd[index - 1] == "-p" and len(cmd[index]) > 80:
            arguments[index] = cmd[index][:80] + "...[truncated]"
    return " ".join(arguments)


class LlamaCppEmbeddingBackend(EmbeddingBackend):
    def __init__(
        self, *, embed_bin: str | Path, model_id: str | Path, threads: int | None = 1,
        gpu_layers: int | None = 0, max_input_tokens: int | None = 2048,
        timeout_seconds: float | None = None, max_concurrency: int = 4, verbose: bool = True,
        skip_probe: bool = False, **unknown_kwargs: Any,
    ) -> None:
        if unknown_kwargs:
            logger.warning("unrecognised constructor kwargs: %s", ", ".join(unknown_kwargs))
        self.bin_path = Path(str(embed_bin)).expanduser()
        self.model_path = Path(str(model_id)).expanduser()
        binary_name = self.bin_path.name.lower()
        self._needs_flag = not (
            "embedding" in binary_name or binary_name.endswith("embed") or "embed-" in binary_name
        )
        self._max_concurrency = int(max_concurrency)
        if self._max_concurrency < 1:
            raise ConfigurationError("max_concurrency must be positive")
        self._threads = 1 if threads is None else int(threads)
        if self._threads <= 0:
            raise ConfigurationError("threads must be positive")
        self._context_length = 2048 if max_input_tokens is None else int(max_input_tokens)
        self._gpu_layers = 0 if gpu_layers is None else int(gpu_layers)
        self._timeout = None if timeout_seconds is None else float(timeout_seconds)
        if self.bin_path.is_file():
            if not _is_executable(self.bin_path):
                raise BackendNotAvailable("Embedding binary is not executable")
        else:
            resolved = shutil.which(str(self.bin_path))
            if resolved is None:
                raise BackendNotAvailable("Embedding binary not found")
            self.bin_path = Path(resolved)
        if not self.model_path.is_file():
            raise BackendNotAvailable("Model file not found")
        if self._context_length <= 0:
            raise ConfigurationError("max_input_tokens must be positive")
        if self._timeout is not None and self._timeout <= 0:
            raise ConfigurationError("timeout_seconds must be positive")
        if self._gpu_layers < -1:
            raise ConfigurationError("gpu_layers must be at least -1")
        self._semaphores: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
            weakref.WeakKeyDictionary()
        )
        if skip_probe:
            logger.info("Skipping llama.cpp embedding probe")
        else:
            self._probe_binary()

    def _build_cmd(self, text_path: str) -> list[str]:
        argv = [str(self.bin_path)]
        if self._needs_flag:
            argv.append("--embeddings")
        argv.extend((
            "-m", str(self.model_path), "-f", text_path, "-t", str(self._threads),
            "-c", str(self._context_length), "--embd-output-format", "array",
        ))
        if self._gpu_layers != 0:
            argv.extend(("--gpu-layers", str(self._gpu_layers)))
        return argv

    def _probe_binary(self) -> None:
        with argv_free_files([(".txt", "probe")]) as paths:
            cmd = self._build_cmd(paths[0])
            try:
                subprocess.run(
                    cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                    check=True, timeout=60.0 if self._timeout is None else self._timeout,
                )
            except subprocess.CalledProcessError as exc:
                raise BackendError(_fmt_proc_error(
                    "llama.cpp probe failed", cmd, exc.stdout, exc.stderr, exc.returncode,
                )) from exc
            except subprocess.TimeoutExpired as exc:
                raise BackendTimeout("llama.cpp probe timed out") from exc
            except OSError as exc:
                raise BackendNotAvailable("Failed to execute llama.cpp probe") from exc
            except Exception as exc:
                raise BackendError("Unexpected error during llama.cpp probe") from exc

    @staticmethod
    def _check_text(text: str) -> None:
        if "\x00" in text:
            raise ConfigurationError("Embedding text contains NUL")

    @staticmethod
    def _read_vector(stdout: str) -> FloatVec:
        line = _first_nonempty_line(stdout)
        if not line:
            raise BackendError("No output received from llama.cpp")
        try:
            result = _parse_embedding_line(line)
        except ValueError as exc:
            raise BackendError("Failed to parse llama.cpp embedding") from exc
        if not result:
            raise BackendError("llama.cpp returned an empty embedding vector")
        return result

    def _run_one(self, text: str) -> FloatVec:
        self._check_text(text)
        with argv_free_files([(".txt", text)]) as paths:
            cmd = self._build_cmd(paths[0])
            try:
                result = subprocess.run(
                    cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=self._timeout,
                )
            except subprocess.TimeoutExpired as exc:
                raise BackendTimeout("llama.cpp embedding timed out") from exc
            except FileNotFoundError as exc:
                raise BackendNotAvailable("Binary not found during run") from exc
            except OSError as exc:
                raise BackendNotAvailable("Failed to execute llama.cpp embedding") from exc
            except Exception as exc:
                raise BackendError("Unexpected error during llama.cpp embedding") from exc
            if result.returncode != 0:
                raise BackendError(_fmt_proc_error(
                    "llama.cpp non-zero exit code", cmd, result.stdout, result.stderr, result.returncode,
                ))
            return self._read_vector(result.stdout)

    def batch_embed(self, texts: Sequence[str]) -> list[FloatVec]:
        vectors: list[FloatVec] = []
        for text in texts:
            vectors.append(self._run_one(text))
        return vectors

    async def _arun_one(self, text: str) -> FloatVec:
        self._check_text(text)
        with argv_free_files([(".txt", text)]) as paths:
            cmd = self._build_cmd(paths[0])
            process = None
            try:
                process = await asyncio.create_subprocess_exec(
                    *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=self._timeout)
            except TimeoutError as exc:
                if process is not None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                    try:
                        await process.communicate()
                    except ProcessLookupError:
                        pass
                raise BackendTimeout("Async llama.cpp embedding timed out") from exc
            except FileNotFoundError as exc:
                raise BackendNotAvailable("Binary not found during async run") from exc
            except OSError as exc:
                raise BackendNotAvailable("Failed to execute llama.cpp embedding") from exc
            except Exception as exc:
                raise BackendError("Unexpected error during async llama.cpp embedding") from exc
            output = stdout.decode("utf-8", errors="replace")
            errors = stderr.decode("utf-8", errors="replace")
            if process.returncode != 0:
                raise BackendError(_fmt_proc_error(
                    "Async llama.cpp failed", cmd, output, errors, process.returncode,
                ))
            return self._read_vector(output)

    def _semaphore_for_loop(self) -> asyncio.Semaphore:
        current = asyncio.get_running_loop()
        for loop in list(self._semaphores):
            if loop.is_closed():
                # Removal is harmless if another access already pruned the entry.
                self._semaphores.pop(loop, None)
        semaphore = self._semaphores.get(current)
        if semaphore is None:
            semaphore = asyncio.Semaphore(self._max_concurrency)
            self._semaphores[current] = semaphore
        return semaphore

    async def abatch_embed(self, texts: Sequence[str]) -> list[FloatVec]:
        if not texts:
            return []
        semaphore = self._semaphore_for_loop()

        async def task(text: str) -> FloatVec:
            async with semaphore:
                return await self._arun_one(text)

        return await bounded_map(texts, task, max_workers=self._max_concurrency)


def _first_nonempty_line(s: str) -> str:
    fallback = ""
    for raw_line in s.splitlines():
        line = raw_line.strip()
        if not fallback and line:
            fallback = line
        if line.startswith("[") or line.lower().startswith("embedding"):
            return line
    return fallback


def _parse_embedding_line(line: str) -> FloatVec:
    if line.lower().startswith("embedding"):
        payload = line.partition(":")[2].strip()
    else:
        payload = line.strip()
    if payload.startswith("[") and payload.endswith("]"):
        try:
            values = json.loads(payload)
            if isinstance(values, list) and values and isinstance(values[0], list):
                values = values[0]
            return [float(value) for value in values]
        except (TypeError, ValueError) as exc:
            raise ValueError("Failed to parse JSON embedding") from exc
    try:
        return [float(token) for token in payload.replace(",", " ").split()]
    except ValueError as exc:
        raise ValueError("Failed to parse plain-text embedding") from exc


def _is_executable(p: Path) -> bool:
    try:
        return p.is_file() and bool(p.stat().st_mode & 0o111)
    except Exception:
        return False


def _fmt_proc_error(
    context: str, cmd: list[str], stdout: str | None, stderr: str | None, code: int | None,
) -> str:
    parts = [context]
    if code is not None:
        parts.append(f"(exit={code})")
    arguments = list(cmd)
    for index in range(1, len(cmd)):
        if cmd[index - 1] == "-p":
            arguments[index] = f"<{len(cmd[index])}-byte-text-redacted>"
    parts.append("cmd=" + " ".join(arguments))
    if stderr:
        parts.append("stderr=" + stderr.strip())
    if stdout:
        preview = "\n".join(line.strip() for line in stdout.splitlines()[:3])
        if preview.strip():
            parts.append("stdout[:3]=" + preview)
    return " | ".join(parts)
