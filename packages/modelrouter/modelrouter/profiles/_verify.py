"""Bounded, explicit profile verification and results-root bootstrap (plan R-6/R-32/R-33)."""

from __future__ import annotations

import io
import json
import math
import os
import re
import struct
import threading
import time
import wave
import zlib
from collections.abc import Mapping
from concurrent.futures import FIRST_COMPLETED, Future, wait
from dataclasses import asdict, dataclass, fields, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, cast

import modelrouter
from modelrouter.endpoint import Endpoint, embedder_for, llm_for, transcriber_for
from modelrouter.exceptions import ConfigurationError, ModelWrappersError
from modelrouter.utils._secrets import redact_secret

from ._registry import resolve_profile
from ._schema import DEFAULT_CHUNK_SECONDS, DEFAULT_MAX_UPLOAD_BYTES, Capabilities, ModelProfile
from .resolve import DEFAULT_REQUEST_BATCH_SIZE, backend_params

_STEP_DEADLINE_SECONDS = 30.0


@dataclass(frozen=True, slots=True)
class ProbeStep:
    """R-32 probe outcome; shared replies consume requests only on their primary step."""

    item: str
    status: Literal["confirmed", "refuted"]
    route: str | None
    requests: int
    error: str | None


@dataclass(frozen=True, slots=True)
class VerificationReport:
    """R-6/R-32 bounded evidence, never a stored reply or credential.

    models_reply_sha256 hashes compact JSON of sorted model ids, not raw reply bytes.
    """

    profile_name: str
    served_name: str
    endpoint_label: str
    started_at: str
    wrapper_version: str
    server_version: str | None
    concurrency: int
    steps: tuple[ProbeStep, ...]
    confirmed: frozenset[str]
    refuted: frozenset[str]
    models_reply_sha256: str | None
    requests_total: int
    requests_by_kind: Mapping[str, int]
    budget: int
    backend_retries: int
    ok: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "steps", tuple(self.steps))
        object.__setattr__(self, "confirmed", frozenset(self.confirmed))
        object.__setattr__(self, "refuted", frozenset(self.refuted))
        object.__setattr__(self, "requests_by_kind", MappingProxyType(dict(self.requests_by_kind)))

    def to_json(self) -> bytes:
        """R-33 report bytes: canonical UTF-8 JSON, sorted sets, and one trailing newline."""
        values = {f.name: getattr(self, f.name) for f in fields(self)}
        values.update(steps=[asdict(step) for step in self.steps], confirmed=sorted(self.confirmed),
                      refuted=sorted(self.refuted), requests_by_kind=dict(self.requests_by_kind))
        return (json.dumps(values, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


@dataclass(frozen=True, slots=True)
class BootstrapResult:
    """R-33 report and exclusive output paths; identity failure leaves both paths absent."""

    report: VerificationReport
    report_path: Path | None
    fragment_path: Path | None


def _inputs(
    profile: ModelProfile | str, endpoint: Endpoint | None, concurrency: int,
) -> tuple[ModelProfile, Endpoint, int]:
    if type(concurrency) is not int or concurrency < 1:
        raise ConfigurationError("concurrency must be a positive integer")
    profile = resolve_profile(profile)
    if profile.provenance.source == "heuristic":
        raise ConfigurationError("cannot verify a heuristic identity")
    ep = profile.endpoint if endpoint is None else endpoint
    if not isinstance(ep, Endpoint) or ep.model != profile.served_name:
        raise ConfigurationError("endpoint.model must equal served_name")
    if ep.backend not in ("vllm", "openai"):
        raise ConfigurationError("only vllm and openai profiles are verifiable")
    if ep.key_file is not None or ep.key_env is not None:
        from modelrouter.routing.keys import restriction
        from modelrouter.routing.origins import parse_origin

        if reason := restriction(parse_origin(ep.base_url), ep.key_origins):
            raise ConfigurationError(reason)
    return profile, replace(ep, request_retries=0, timeout_seconds=min(ep.timeout_seconds, 30.0)), min(concurrency, 4)


def _items(profile: ModelProfile, bootstrap: bool) -> list[str]:
    if bootstrap:
        if "embedding" in profile.modalities:
            return ["embedding"]
        if "audio" in profile.modalities:
            return ["audio"]
        return ["text", "structured_output", "json_mode", "thinking", "reasoning_trace", "attachments", "image"]
    return [name for name in ("text", "structured_output", "json_mode", "thinking", "reasoning_trace",
                              "attachments", "image", "embedding", "audio")
            if name in profile.modalities or getattr(profile.capabilities, name, False)]


def _png() -> bytes:
    def chunk(kind: bytes, content: bytes) -> bytes:
        return struct.pack("!I", len(content)) + kind + content + struct.pack("!I", zlib.crc32(kind + content))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack("!2I5B", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\0\xff\xff\xff")) + chunk(b"IEND", b""))


def _wav() -> bytes:
    stream = io.BytesIO()
    with wave.open(stream, "wb") as writer:
        writer.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        writer.writeframes(b"".join(struct.pack("<h", int(1000 * math.sin(2 * math.pi * 440 * i / 16000)))
                                   for i in range(16000)))
    return stream.getvalue()


class _ProbeRefused(Exception):
    pass


class _Observation:
    # Observe the per-instance synchronous SDK transport, never patch a global
    # client or infer a send from an exception class (HTTP 401 is ConfigurationError).
    # Both supported SDK adapters expose their HTTP client as _client.
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.requests = 0
        self.text = False
        self.status: int | None = None
        self.extra_request = False
        self.deadline: float | None = None
        self.finished: float | None = None
        self.expired = False
        self.route: str | None = None

    def attach(self, client: Any) -> None:
        send = client._client.send

        def observed(*args: Any, **kwargs: Any) -> Any:
            with self.lock:
                if self.expired or (self.deadline is not None and time.monotonic() >= self.deadline):
                    self.expired = True
                    raise _ProbeRefused("step deadline exceeded")
                if self.requests:
                    self.extra_request = True
                    raise _ProbeRefused("a probe attempted more than one request")
                self.requests += 1
            # The OpenAI SDK's default transport can follow redirects. A redirect
            # is an additional HTTP request, so disable it for these bounded probes.
            kwargs["follow_redirects"] = False
            response = send(*args, **kwargs)
            with self.lock:
                self.status = response.status_code
            if 200 <= response.status_code < 300:
                try:
                    value = json.loads(response.read())
                    texts = [choice.get("text") or choice.get("message", {}).get("content")
                             for choice in value.get("choices", [])]
                    texts.extend(part.get("text") for output in value.get("output", [])
                                 if output.get("type") == "message" for part in output.get("content", [])
                                 if part.get("type") == "output_text")
                    with self.lock:
                        self.text = any(isinstance(text, str) and bool(text) for text in texts)
                except (ValueError, TypeError, AttributeError):
                    pass
            return response

        client._client.send = observed


def _error(exc: Exception, observation: _Observation, key: str | None) -> str:
    # Remote SDK exception messages can embed an entire arbitrary response body.
    # Retain their exception category and HTTP status, never that body. Local
    # configuration errors retain their actionable message.
    message = type(exc).__name__
    if observation.requests:
        if observation.status is not None:
            message += f": HTTP {observation.status}"
    else:
        try:
            message += ": " + str(exc)
        except Exception:
            pass
    return redact_secret(message, key).replace("\r", " ").replace("\n", " ")[:200]


def _step(item: str, passed: bool, route: str | None, requests: int, error: str | None = None) -> ProbeStep:
    return ProbeStep(item, "confirmed" if passed else "refuted", route, requests,
                     None if passed else error or "probe check failed")


def _probe(
    profile: ModelProfile, ep: Endpoint, item: str, key: str | None, observation: _Observation,
) -> tuple[ProbeStep, bool, bool]:
    from modelrouter.audio.transcribe import Transcription
    from modelrouter.generation.base import ThinkingConfig
    from modelrouter.generation.strict_json import parse_strict_json
    from modelrouter.utils.media import Attachment

    route = None
    trace = False
    facade: Any = None
    try:
        params = backend_params(profile)
        if item == "embedding":
            emb_params = params["embedding"]
            if ep.backend == "vllm":
                # Effective vLLM default is 64; OpenAI sends the two inputs in one
                # request and has no request_batch_size or max_concurrency option.
                if emb_params.get("request_batch_size", DEFAULT_REQUEST_BATCH_SIZE) < 2:
                    raise ConfigurationError("embedding inputs exceed request_batch_size")
                emb_params["max_concurrency"] = 1
            embedder = embedder_for(ep, **emb_params)
            facade = embedder
            client = cast(Any, embedder.backend).client
            observation.attach(client)
            vectors = embedder.batch_embed(["probe alpha", "probe beta"], task="raw")
            lengths = [len(vector) for vector in vectors]
            passed = profile.embedding_dim is not None and lengths == [profile.embedding_dim] * 2
            reason = "embedding_dim undeclared" if profile.embedding_dim is None else "embedding dimension mismatch"
            error = reason + "; observed lengths=" + json.dumps(lengths)
        elif item == "audio":
            data = _wav()
            audio_params = params["audio"]
            with wave.open(io.BytesIO(data), "rb") as reader:
                duration = reader.getnframes() / reader.getframerate()
            if duration > audio_params.get("chunk_seconds", DEFAULT_CHUNK_SECONDS):
                raise ConfigurationError("audio fixture exceeds one chunk")
            if len(data) > audio_params.get("max_upload_bytes", DEFAULT_MAX_UPLOAD_BYTES):
                raise ConfigurationError("audio fixture exceeds upload ceiling")
            transcriber = transcriber_for(ep, **audio_params)
            facade = transcriber
            client = transcriber._client(False)
            observation.attach(client)
            passed = isinstance(transcriber.transcribe(data, filename="probe.wav"), Transcription)
            error = "no Transcription returned"
        else:
            gen_params = params["generation"]
            gen_params["max_concurrency"] = 1
            forced = item in ("structured_output", "json_mode", "thinking")
            if ep.backend == "vllm":
                if forced:
                    gen_params["route"] = "chat"
                # Attachments cause the vLLM adapter itself to select chat.
                route = "chat" if item == "attachments" else gen_params.get("route", "auto")
            else:
                route = "responses"
            with observation.lock:
                observation.route = route
            llm = llm_for(ep, **gen_params)
            facade = llm
            client = cast(Any, llm.backend).client
            observation.attach(client)
            kwargs: dict[str, Any] = {"temperature": 0, "max_new_tokens": 64}
            if item == "structured_output":
                value = llm.generate_strict('Return JSON with a string value for key "answer".', output_schema={
                    "type": "object", "properties": {"answer": {"type": "string"}},
                    "required": ["answer"], "additionalProperties": False,
                }, **kwargs)
                passed = isinstance(value, dict) and isinstance(value.get("answer"), str)
            elif item == "json_mode":
                result = llm.generate_detailed('Return a JSON object with key "answer".', json_mode=True, **kwargs)
                passed = isinstance(parse_strict_json(result.text), dict)
            elif item == "thinking":
                result = llm.generate_detailed("Think briefly, then say OK.", thinking_config=ThinkingConfig(
                    enabled=True, include_reasoning=True,
                ), **kwargs)
                passed = isinstance(result.reasoning, str) and bool(result.reasoning)
                trace = passed and bool(result.reasoning_kind)
            elif item == "attachments":
                reply = llm.generate("Describe this image briefly.", attachments=[
                    Attachment.from_bytes(_png(), media_type="image/png"),
                ], **kwargs)
                passed = isinstance(reply, str) and bool(reply)
            else:
                reply = llm.generate("Say OK.", **kwargs)
                passed = isinstance(reply, str) and bool(reply)
            error = "probe check failed"
        with observation.lock:
            if not observation.requests:
                passed, error = False, "request not observed"
            step = _step(item, passed, route, observation.requests, error)
    except Exception as exc:
        with observation.lock:
            step = _step(item, False, route, observation.requests, _error(exc, observation, key))
    finally:
        # Own the facade, not just its observed sync client: public close also
        # drains never-bound async clients in this worker's no-running-loop context.
        if facade is not None:
            try:
                facade.close()
            except Exception:
                pass
    with observation.lock:
        if observation.extra_request:
            step = _step(item, False, route, observation.requests, "a probe attempted more than one request")
            trace = False
        return step, observation.text, trace


def _probes(
    profile: ModelProfile, ep: Endpoint, jobs: list[str], key: str | None, concurrency: int,
) -> list[tuple[ProbeStep, bool, bool]]:
    results: list[tuple[ProbeStep, bool, bool]] = []
    running: dict[Future[tuple[ProbeStep, bool, bool]], tuple[str, _Observation]] = {}
    pending = iter(jobs)
    abandoned = False
    stop = threading.Event()
    threads: dict[Future[tuple[ProbeStep, bool, bool]], threading.Thread] = {}

    def run(item: str, observation: _Observation) -> tuple[ProbeStep, bool, bool]:
        with observation.lock:
            if stop.is_set():
                return _step(item, False, None, 0, "not run after a step deadline"), False, False
            observation.deadline = time.monotonic() + _STEP_DEADLINE_SECONDS
        try:
            return _probe(profile, ep, item, key, observation)
        finally:
            with observation.lock:
                observation.finished = time.monotonic()

    def complete(item: str, observation: _Observation, future: Future[tuple[ProbeStep, bool, bool]]) -> None:
        try:
            future.set_result(run(item, observation))
        except BaseException as exc:
            future.set_exception(exc)

    try:
        while True:
            for future, (item, observation) in list(running.items()):
                with observation.lock:
                    deadline = observation.deadline
                    finished = observation.finished
                    if deadline is not None and (finished or time.monotonic()) >= deadline:
                        observation.expired = True
                        abandoned = True
                        stop.set()
                        results.append((_step(item, False, observation.route, observation.requests,
                                              "step deadline exceeded"), False, False))
                        del running[future]
                    elif future.done():
                        threads[future].join()
                        results.append(future.result())
                        del running[future]
            if abandoned:
                results.extend((_step(item, False, None, 0, "not run after a step deadline"), False, False)
                               for item in pending)
            else:
                while len(running) < concurrency:
                    next_item = next(pending, None)
                    if next_item is None:
                        break
                    observation = _Observation()
                    future = Future()
                    thread = threading.Thread(target=complete, args=(next_item, observation, future), daemon=True)
                    threads[future] = thread
                    running[future] = (next_item, observation)
                    thread.start()
            if not running:
                break
            # A short bounded wait also covers a submitted worker not yet started.
            delay = 0.05
            for _, observation in running.values():
                with observation.lock:
                    if observation.deadline is not None:
                        delay = min(delay, max(0.0, observation.deadline - time.monotonic()))
            wait(running, timeout=delay, return_when=FIRST_COMPLETED)
    finally:
        for future, thread in threads.items():
            if future.done():
                thread.join()
    return results


def _verify(profile: ModelProfile, ep: Endpoint, concurrency: int, bootstrap: bool) -> VerificationReport:
    from modelrouter.utils.health import probe_health

    started = datetime.now(UTC).isoformat()
    items = _items(profile, bootstrap)
    key = ep.read_key()
    health = probe_health(**ep.health_kwargs())
    identity = health.healthy and profile.served_name in health.models
    count = 1 if health.step == "health" else 2
    digest = None if health.step == "health" else sha256(
        json.dumps(sorted(health.models), separators=(",", ":")).encode("utf-8"),
    ).hexdigest()
    steps = [_step("identity", identity, None, count, "identity failed")]
    if not identity:
        steps.extend(_step(item, False, None, 0, "identity failed") for item in items)
    else:
        generation = set(items) & {"structured_output", "json_mode", "thinking", "attachments"}
        jobs = [item for item in items if item not in ("image", "reasoning_trace")
                and not (item == "text" and generation)]
        results = _probes(profile, ep, jobs, key, concurrency)
        by_name = {result[0].item: result[0] for result in results}
        if "text" in items and generation:
            passed = any(result[1] for result in results if result[0].item in generation)
            by_name["text"] = _step("text", passed, None, 0, "no generation reply")
        if "reasoning_trace" in items:
            thinking = by_name["thinking"]
            trace = next(result[2] for result in results if result[0].item == "thinking")
            by_name["reasoning_trace"] = _step("reasoning_trace", trace, thinking.route, 0, thinking.error)
        if "image" in items:
            by_name["image"] = replace(by_name["attachments"], item="image", requests=0)
        steps.extend(by_name[item] for item in items)
    total = sum(step.requests for step in steps)
    if total > 8:
        raise ModelWrappersError("verification request budget exceeded")
    confirmed = frozenset(step.item for step in steps if step.status == "confirmed")
    refuted = frozenset(step.item for step in steps if step.status == "refuted")
    return VerificationReport(
        redact_secret(profile.name, key), redact_secret(profile.served_name, key), redact_secret(ep.label, key),
        started, modelrouter.__version__,
        redact_secret(profile.provenance.server_version, key) if profile.provenance.server_version else None,
        concurrency, tuple(steps), confirmed, refuted, digest, total, {"probe": total}, 8, 0, identity and not refuted,
    )


def verify_profile(
    profile: ModelProfile | str, *, endpoint: Endpoint | None = None, concurrency: int = 1,
) -> VerificationReport:
    """R-6/R-32: verify only declarations after identity, with no retries and at most eight requests."""
    return _verify(*_inputs(profile, endpoint, concurrency), bootstrap=False)


def _root(results_root: str | os.PathLike[str]) -> Path:
    try:
        if not isinstance(results_root, (str, os.PathLike)):
            raise ConfigurationError("results_root must be a string or PathLike")
        root = Path(results_root)
        if not root.is_absolute() or "~" in root.parts:
            raise ConfigurationError("results_root must be absolute without literal tilde")
        root = root.resolve(strict=True)
        package = Path(modelrouter.__file__).resolve().parent
        if not root.is_dir():
            raise ConfigurationError("results_root must be a directory")
        if root.is_relative_to(package) or package.is_relative_to(root):
            raise ConfigurationError("results_root overlaps the package directory")
        if any((parent / ".git").exists() for parent in (root, *root.parents)):
            raise ConfigurationError("results_root is inside a git tree")
        return root
    except (OSError, ValueError, TypeError) as exc:
        reason = type(exc).__name__
        raise ConfigurationError("results_root cannot be resolved and inspected: " + reason) \
            from None


def _fragment(profile: ModelProfile, report: VerificationReport, report_bytes: bytes) -> bytes:
    modalities = (set(profile.modalities) - {"image"}) | ({"image"} if "attachments" in report.confirmed else set())
    lines = [f"name = {json.dumps(report.profile_name, ensure_ascii=False)}",
             f"served_name = {json.dumps(report.served_name, ensure_ascii=False)}",
             f"modalities = {json.dumps(sorted(modalities))}", "", "[capabilities]"]
    lines.extend(f"{f.name} = {'true' if f.name in report.confirmed else 'false'}" for f in fields(Capabilities))
    lines.extend(["", "[verified]"])
    verified = {"at": report.started_at, "wrapper_version": report.wrapper_version,
                "server_version": report.server_version, "models_reply_sha256": report.models_reply_sha256,
                "report_sha256": sha256(report_bytes).hexdigest()}
    lines.extend(f"{key} = {json.dumps(value, ensure_ascii=False)}"
                 for key, value in verified.items() if value is not None)
    return ("\n".join(lines) + "\n").encode("utf-8")


def bootstrap_profile(
    profile: ModelProfile | str, *, results_root: str | os.PathLike[str], endpoint: Endpoint | None = None,
    concurrency: int = 1,
) -> BootstrapResult:
    """R-33/D-PWC-7: probe the modality kind, then exclusively write evidence under an explicit safe root."""
    root = _root(results_root)
    directory = root / "profiles"
    root_fd = None
    descriptor = None
    created: dict[str, tuple[int, int] | None] = {}
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        root_fd = os.open(root, flags)
        selected, ep, effective = _inputs(profile, endpoint, concurrency)
        stem = selected.name.replace("/", "__")
        report_path = directory / (stem + ".report.json")
        fragment_path = directory / (stem + ".verified.toml")
        try:
            descriptor = os.open("profiles", flags, dir_fd=root_fd)
        except FileNotFoundError:
            pass
        if descriptor is not None:
            for path in (report_path, fragment_path):
                try:
                    os.stat(path.name, dir_fd=descriptor, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                raise FileExistsError(path.name)
            os.close(descriptor)
            descriptor = None
        report = _verify(selected, ep, effective, bootstrap=True)
        report = replace(report, server_version=None)
        if "identity" not in report.confirmed:
            return BootstrapResult(report, None, None)
        if ep.backend == "vllm":
            version, attempted = _server_version(ep)
            steps = tuple(replace(step, requests=step.requests + attempted) if step.item == "identity" else step
                          for step in report.steps)
            total = report.requests_total + attempted
            report = replace(report, server_version=version, steps=steps, requests_total=total,
                             requests_by_kind={"probe": total})
        data = report.to_json()
        try:
            os.mkdir("profiles", 0o700, dir_fd=root_fd)
        except FileExistsError:
            pass
        descriptor = os.open("profiles", flags, dir_fd=root_fd)
        for path, content in ((report_path, data), (fragment_path, _fragment(selected, report, data))):
            fd = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                         dir_fd=descriptor)
            created[path.name] = None
            try:
                info = os.fstat(fd)
                created[path.name] = (info.st_dev, info.st_ino)
                stream = os.fdopen(fd, "wb")
            except BaseException:
                os.close(fd)
                raise
            with stream:
                stream.write(content)
    except BaseException as exc:
        if descriptor is not None:
            for name, identity in created.items():
                try:
                    info = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
                    if identity == (info.st_dev, info.st_ino):
                        os.unlink(name, dir_fd=descriptor)
                except OSError:
                    pass
        if isinstance(exc, Exception) and (created or isinstance(exc, OSError)):
            raise ConfigurationError("bootstrap output exists or cannot be safely created") from None
        raise
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if root_fd is not None:
            os.close(root_fd)
    return BootstrapResult(report, report_path, fragment_path)


def _server_version(ep: Endpoint) -> tuple[str | None, int]:
    from modelrouter.utils._transport import build_http_client

    client = None
    attempted = 0
    try:
        settings = ep.health_kwargs()
        root = settings["base_url"].strip().rstrip("/")
        if root.endswith("/v1"):
            root = root[:-3]
        timeout = min(float(settings.get("timeout", 3.0)), 10.0)
        connect = settings.get("connect_timeout")
        client = build_http_client(timeout=timeout, proxies=settings.get("proxies"), async_=False,
                                   ca_file=settings.get("ca_file"),
                                   connect_timeout=min(float(connect), timeout) if connect is not None else None)
        attempted = 1
        with client.stream("GET", root + "/version", follow_redirects=False) as response:
            if response.status_code == 200:
                content = bytearray()
                for chunk in response.iter_bytes():
                    if len(content) + len(chunk) > 4096:
                        return None, attempted
                    content.extend(chunk)
                body = json.loads(content)
                version = body.get("version") if isinstance(body, dict) else None
                if isinstance(version, str) and re.fullmatch(r"[0-9A-Za-z.+_-]{1,64}", version):
                    return redact_secret(version, settings.get("api_key")), attempted
    except Exception:
        pass
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
    return None, attempted
