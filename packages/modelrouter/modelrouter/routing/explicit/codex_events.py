"""Producer digest for the combined Codex web stream."""

import hashlib


class CodexEvents:
    keep_archive = True
    file_prompt = False
    event_answer = False
    mismatch: str | None = None

    def __init__(self) -> None:
        self.digest = hashlib.sha256()
        self.size = 0
        self.count = 0
        self.finished = False
        self.complete = False
        self.archive_matches = False

    def feed(self, chunk: bytes) -> None:
        self.digest.update(chunk)
        self.size += len(chunk)
        self.count += chunk.count(b'\n')

    def seal(self, *, exited: bool, code: int, complete: bool) -> bytes:
        return b''

    def finish(self, archive: tuple[str, int] | None, *, complete: bool = True) -> None:
        self.finished = True
        self.complete = complete
        self.archive_matches = archive == (self.digest.hexdigest(), self.size)
