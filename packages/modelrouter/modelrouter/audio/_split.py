"""Bounded-memory PCM16 conversion, with dependencies loaded only on demand."""

from __future__ import annotations

import importlib
import io
import os
import wave
from collections.abc import Iterator
from typing import Any

from modelrouter.exceptions import ConfigurationError

MAX_CHUNK_SECONDS = 786


def validate_chunk_seconds(chunk_seconds: int) -> None:
    if (not isinstance(chunk_seconds, int) or isinstance(chunk_seconds, bool)
            or not 1 <= chunk_seconds <= MAX_CHUNK_SECONDS):
        raise ConfigurationError("chunk_seconds must be an integer from 1 to 786")


def split_available() -> bool:
    try:
        for name in ("av", "soundfile", "numpy"):
            importlib.import_module(name)
    except Exception:
        return False
    return True


def _wav(pcm: bytes) -> tuple[bytes, int]:
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        writer.writeframes(pcm)
    return output.getvalue(), len(pcm) // 2


def split_pcm16(source: bytes | str | os.PathLike[str], chunk_seconds: int) -> Iterator[tuple[bytes, int]]:
    validate_chunk_seconds(chunk_seconds)

    def generate() -> Iterator[tuple[bytes, int]]:
        try:
            av = importlib.import_module("av")
            importlib.import_module("soundfile")
            importlib.import_module("numpy")
        except ImportError as exc:
            raise ConfigurationError("Audio splitting requires modelrouter[audio]") from exc
        buffer = bytearray()
        limit = chunk_seconds * 16000 * 2

        def consume(frame: Any) -> Iterator[tuple[bytes, int]]:
            # Explicit little endian matches RIFF/WAVE, including on big-endian hosts.
            pcm = frame.to_ndarray().astype("<i2", copy=False).tobytes()
            position = 0
            while position < len(pcm):
                count = min(limit - len(buffer), len(pcm) - position)
                buffer.extend(pcm[position:position + count])
                position += count
                if len(buffer) == limit:
                    yield _wav(bytes(buffer))
                    buffer.clear()

        input_source = io.BytesIO(source) if isinstance(source, bytes) else os.fspath(source)
        with av.open(input_source) as container:
            if not container.streams.audio:
                raise ConfigurationError("Source has no audio stream")
            resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
            for frame in container.decode(container.streams.audio[0]):
                for converted in resampler.resample(frame):
                    yield from consume(converted)
            for converted in resampler.resample(None):
                yield from consume(converted)
        if buffer:
            yield _wav(bytes(buffer))

    return generate()
