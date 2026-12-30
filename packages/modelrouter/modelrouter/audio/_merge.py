"""Merge chunk replies using sample counts as the sole clock."""

from collections.abc import Sequence

from modelrouter.audio.transcribe import Segment, Transcription


def merge_transcriptions(chunks: Sequence[tuple[Transcription, int]]) -> Transcription:
    texts: list[str] = []
    segments: list[Segment] = []
    language = None
    total_samples = 0
    for result, samples in chunks:
        if result.text.strip():
            texts.append(result.text.strip())
        if not language and result.language:
            language = result.language
        offset = total_samples / 16000
        for segment in result.segments:
            segments.append(Segment(
                start=round(segment.start + offset, 3), end=round(segment.end + offset, 3),
                text=segment.text, id=len(segments),
                seek=None if segment.seek is None else segment.seek + int(round(offset * 100)),
            ))
        total_samples += samples
    return Transcription(" ".join(texts), language, round(total_samples / 16000, 3), segments, None, len(chunks))
