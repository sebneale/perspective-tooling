"""Pre-send request accounting and non-streamed remote token reservations.

The token ceiling holds when providers honour the reserved maximum. A breach
charges actual usage and enters drain, refusing new reservations and new sends;
it never interrupts settlement of in-flight requests.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from threading import Lock
from types import TracebackType

from modelrouter.evals.model import EvalConfigError, Suite, Task
from modelrouter.exceptions import ModelWrappersError


class EvalAbort(ModelWrappersError):
    """A pre-send budget refusal, suitable for runner exit status 1."""

    exit_code = 1

    def __init__(self, reason: str) -> None:
        if reason not in ('budget', 'output-token-budget', 'cap-breached'):
            raise ValueError('invalid abort reason')
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True, slots=True)
class RequestPrediction:
    retries: int
    target_identity: int
    judge_identity: int
    target_requests: int
    judge_requests: int
    total: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


def requests_for(task: Task) -> int:
    return int(task.kind == 'prompt')


def predict_requests(suite: Suite, *, retries: int = 1) -> RequestPrediction:
    """Predict the maximum sends, including non-retried identities."""
    if type(retries) is not int or not 0 <= retries <= 2:
        raise EvalConfigError('retries must be an integer from 0 to 2')
    judged = 0
    for task in suite.tasks:
        if task.scorer is not None and task.scorer.kind == 'judge':
            if suite.judge is None:
                raise EvalConfigError(task.id)
            judged += task.repeats
    target_identity = int(any(requests_for(t) for t in suite.tasks))
    judge_identity = int(judged > 0)
    target_requests = (retries + 1) * sum(t.repeats * requests_for(t) for t in suite.tasks)
    judge_requests = (retries + 1) * judged
    return RequestPrediction(retries, target_identity, judge_identity, target_requests,
                             judge_requests, target_identity + judge_identity + target_requests + judge_requests)


class RequestBudget:
    """Count each authorized send permanently, including failed attempts."""

    def __init__(self, limit: int) -> None:
        if type(limit) is not int or limit < 0:
            raise EvalConfigError('request budget must be a non-negative integer')
        self._limit = limit
        self._lock = Lock()
        self._counts = dict.fromkeys(('target', 'judge', 'target-identity', 'judge-identity'), 0)
        self._used = 0
        self._retries = 0
        self._aborted_reason: str | None = None

    def reserve(self, kind: str, *, retry: bool = False) -> None:
        if type(kind) is not str or kind not in self._counts:
            raise ValueError('unknown request kind')
        if retry and kind.endswith('-identity'):
            raise ValueError('identity requests cannot retry')
        with self._lock:
            if self._used == self._limit:
                self._aborted_reason = 'budget'
                raise EvalAbort('budget')
            self._used += 1
            self._counts[kind] += 1
            self._retries += int(retry)

    def snapshot(self) -> dict[str, object]:
        """Return detached JSON-safe counters; per-kind counts are top-level."""
        with self._lock:
            return dict(budget=self._limit, total=self._used, **self._counts,
                        retries=self._retries, backend_retries=0, aborted_reason=self._aborted_reason)


class TokenLedger:
    """Atomic token capacity; reservations counts all successfully issued handles.

    Capacity refusal records an abort but does not latch drain. Only a provider
    breach latches drain, refusing new reservations and new sends. The runner
    owns stopping after any abort.
    """

    def __init__(self, cap: int) -> None:
        if type(cap) is not int or cap <= 0:
            raise EvalConfigError('token cap must be a positive integer')
        self._cap = cap
        self._lock = Lock()
        self._consumed = 0
        self._reserved = 0
        self._reservations = 0
        self._cap_breached = False
        self._breaches: list[dict[str, str | int | None]] = []
        self._aborted_reason: str | None = None

    def reserve(self, max_new_tokens: int) -> TokenReservation:
        if type(max_new_tokens) is not int or max_new_tokens < 0:
            raise ValueError('max_new_tokens must be a non-negative integer')
        with self._lock:
            if self._cap_breached:
                raise EvalAbort('cap-breached')
            if self._consumed + self._reserved + max_new_tokens > self._cap:
                self._aborted_reason = 'output-token-budget'
                raise EvalAbort('output-token-budget')
            handle = TokenReservation(self, max_new_tokens)
            self._reserved += max_new_tokens
            self._reservations += 1
            return handle

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return dict(cap=self._cap, consumed=self._consumed, reserved=self._reserved,
                        reservations=self._reservations, cap_breached=self._cap_breached,
                        breaches=[dict(record) for record in self._breaches], aborted_reason=self._aborted_reason)


class TokenReservation:
    """Obtain via TokenLedger.reserve; mark immediately before the backend send.

    Settlement releases capacity immediately. Closing is idempotent and never
    suppresses an exception. Handle state shares the ledger's single lock.
    Drain refuses new reservations and new sends; already-sent handles can finish.
    """

    def __init__(self, ledger: TokenLedger, reserved: int) -> None:
        self._ledger = ledger
        self._reserved = reserved
        self._sent = False
        self._settled = False
        self._closed = False

    def __enter__(self) -> TokenReservation:
        with self._ledger._lock:
            if self._closed:
                raise RuntimeError('reservation closed')
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc_value: BaseException | None,
                 traceback: TracebackType | None) -> None:
        self.close()

    def mark_sent(self) -> None:
        with self._ledger._lock:
            if self._closed or self._settled:
                raise RuntimeError('reservation already finished')
            if not self._sent and self._ledger._cap_breached:
                raise EvalAbort('cap-breached')
            self._sent = True

    def settle(self, completion_tokens: int | None, *, request_id: str | None = None) -> None:
        ledger = self._ledger
        with ledger._lock:
            if self._closed or self._settled:
                raise RuntimeError('reservation already finished')
            if completion_tokens is not None and (type(completion_tokens) is not int or completion_tokens < 0):
                raise ValueError('completion_tokens must be a non-negative integer or None')
            if request_id is not None and not isinstance(request_id, str):
                raise ValueError('request_id must be a string or None')
            charged = self._reserved if completion_tokens is None else completion_tokens
            ledger._consumed += charged
            ledger._reserved -= self._reserved
            self._settled = True
            if charged > self._reserved:
                ledger._breaches.append(dict(request_id=request_id, reserved=self._reserved, reported=charged))
                ledger._cap_breached = True
                ledger._aborted_reason = 'cap-breached'

    def close(self) -> None:
        ledger = self._ledger
        with ledger._lock:
            if self._closed:
                return
            if not self._settled:
                ledger._reserved -= self._reserved
                if self._sent:
                    ledger._consumed += self._reserved
            self._closed = True
