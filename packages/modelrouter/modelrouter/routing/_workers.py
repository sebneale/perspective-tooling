"""Per-route network worker ownership and bounded deadline cleanup."""

from collections.abc import Callable
from logging import getLogger
from queue import Empty, Queue
from threading import Thread
from typing import TypeVar, cast

T = TypeVar('T')


class Expired(Exception):
    pass


class Workers:
    def __init__(self, deadline: float, clock: Callable[[], float]) -> None:
        self.deadline = deadline
        self.clock = clock
        self.pending: list[Thread] = []
        self.expired = False
        self.submitted = 0

    def remaining(self, minimum: float = 0) -> float:
        remaining = self.deadline - self.clock()
        if remaining <= 0 or remaining < minimum or self.expired:
            self.expired = True
            raise Expired
        return remaining

    def run(self, operation: Callable[[], T], minimum: float) -> T:
        queue: Queue[tuple[float, str, object]] = Queue(maxsize=1)

        def work() -> None:
            try:
                result = operation()
            except BaseException as exc:
                queue.put((self.clock(), 'err', exc))
            else:
                queue.put((self.clock(), 'ok', result))

        thread = Thread(target=work, daemon=True)
        self.remaining(minimum)
        thread.start()
        self.submitted += 1
        try:
            completed, kind, value = queue.get(timeout=max(0., self.deadline - self.clock()))
        except Empty:
            self.expired = True
            self.pending.append(thread)
            raise Expired from None
        if completed >= self.deadline:
            self.expired = True
            self.pending.append(thread)
            raise Expired
        if kind == 'err':
            raise cast(BaseException, value)
        return cast(T, value)

    def close(self, close: Callable[[], None], grace: float) -> None:
        def cleanup() -> None:
            try:
                close()
            except Exception:
                getLogger(__name__).warning('Could not close routing client')

        if self.expired or self.clock() >= self.deadline:
            thread = Thread(target=cleanup, daemon=True)
            thread.start()
            thread.join(grace)
            self.pending.append(thread)
        else:
            cleanup()

    @property
    def abandoned(self) -> bool:
        return any(thread.is_alive() for thread in self.pending)
