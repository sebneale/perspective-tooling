"""Admission and accounting for one review, across both conversations."""

import os
import re
from dataclasses import dataclass, field, replace
from decimal import Decimal
from threading import Lock
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from ..exceptions import ConfigurationError
from ..profiles import ModelProfile, load_declarations
from ..routing import approvals, data_classes, gate, keys
from ..routing.connector import EndpointConnector, Target
from ..routing.origins import Origin, parse_origin
from ..utils import _secrets
from ..utils._transport import build_http_client, loads_strict_json
from .model import EarlierFinding, HiddenPlace, ReviewConfig, Row, Transmission

ORIGIN = "https://api.anthropic.com"
MESSAGES_URL = ORIGIN + "/v1/messages"
PRICES_AS_OF = "2026-12-29"
# USD per million input, output, one-hour cache write and cache read tokens, then extra tokens.
PRICES = {
    "claude-fable-5-2": (Decimal("8"), Decimal("40"), Decimal("16"), Decimal("0.20"), 1000),
    "claude-opus-5-6": (Decimal("4"), Decimal("20"), Decimal("8"), Decimal("0.20"), 1000),
}


class SendRefused(Exception):
    def __init__(self, *codes: str) -> None:
        self.codes = codes
        super().__init__(*codes)


def parse_limits(cost: str | None, calls: str | None) -> tuple[Decimal, int]:
    from .command import DEFAULT_MAX_CALLS, DEFAULT_MAX_COST

    if cost is not None and not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,6})?", cost):
        raise SendRefused("argument")
    if calls is not None and not re.fullmatch(r"[0-9]{1,6}", calls):
        raise SendRefused("argument")
    return (DEFAULT_MAX_COST if cost is None else Decimal(cost),
            DEFAULT_MAX_CALLS if calls is None else int(calls))


type Token = Literal["input", "output", "cache_creation", "cache_read"]
_FIELDS: dict[Token, str] = {
    "input": "input_tokens", "output": "output_tokens",
    "cache_creation": "cache_creation_input_tokens", "cache_read": "cache_read_input_tokens",
}


@dataclass
class Usage:
    """Accumulate stream counts independently of the SDK's assembled message."""

    counts: dict[Token, int | None] = field(default_factory=lambda: {"input": None, "output": None})
    stopped: float | None = None
    after_stop: bool = False
    reason: str = "unknown"

    def observe(self, event: dict[str, Any], now: float) -> None:
        if self.stopped is not None:
            self.after_stop = True
            return
        if event["type"] == "message_stop":
            self.stopped = now
            return
        if event["type"] == "message_start":
            self.counts.setdefault("cache_creation", 0)
            self.counts.setdefault("cache_read", 0)
            values = (event["message"].get("usage") or {}).copy()
            values.pop("output_tokens", None)
        elif event["type"] == "message_delta":
            values = event.get("usage") or {}
            reason = event["delta"].get("stop_reason")
            self.reason = reason if isinstance(reason, str) and reason else "unknown"
        else:
            return
        for name, key in _FIELDS.items():
            if (value := values.get(key)) is not None:
                self.counts[name] = value if type(value) is int and value >= 0 else None


@dataclass(frozen=True)
class Delivery:
    files: tuple[str, ...] = ()
    parts: tuple[int, ...] = ()
    places: tuple[HiddenPlace, ...] = ()


@dataclass(eq=False)
class Channel:
    gate: SendGate
    profile: ModelProfile
    key: str = field(repr=False)
    client: Any
    deadline: float
    usage: Usage
    delivery: Delivery = Delivery()
    seq: int | None = None
    started: float = 0
    status: int | None = None
    refusal: SendRefused | None = None

    @property
    def model(self) -> str:
        return self.profile.served_name

    def check(self, request: Any) -> None:
        self.gate.check(request, channel=self)

    def close(self) -> None:
        with self.gate.lock:
            if self.gate.active is self:
                self.gate._abandon(self)
        self.client.close()

    def __enter__(self) -> Channel:
        return self

    def __exit__(self, kind: object, exc: BaseException | None, tb: object) -> None:
        self.close()
        if exc is not None:
            _secrets.scrub_exception_chain(exc, self.key)


def _credential(profile: ModelProfile, target: Target) -> str:
    try:
        key = keys.read(profile, target)
    except ConfigurationError:
        raise SendRefused("key") from None
    if not key:
        raise SendRefused("key")
    return key


class SendGate:
    def __init__(self, config: ReviewConfig) -> None:
        self.config = config
        try:
            self.profiles = load_declarations()
        except ConfigurationError:
            raise SendRefused("declaration") from None
        self.key = _credential(*self._target(config.model))
        _secrets.register_secret(self, self.key)
        self.lock = Lock()
        self.active: Channel | None = None
        self.finished = False
        self.approval_reason: str | None = None
        self.approvals: Row = {}
        self.ordinary: Row = {}
        self.transmissions: list[Transmission] = []
        self.deliveries: list[Delivery] = []
        self.earlier: list[EarlierFinding] = []
        self.cost: Decimal | None = Decimal(0)
        self.input_overcount = False

    def _target(self, model: str) -> tuple[ModelProfile, Target]:
        profile = self.profiles.get("anthropic/" + model)
        if (model not in (self.config.model, self.config.takeover_model) or profile is None
                or profile.endpoint.backend != "anthropic" or profile.served_name != model):
            raise SendRefused("declaration")
        target = EndpointConnector().target(profile)
        if (parse_origin(target.base_url) != Origin("https", "api.anthropic.com", 443)
                or urlsplit(target.base_url).path not in ("", "/")):
            raise SendRefused("declaration")
        return profile, target

    def open(self, model: str) -> Channel:
        from anthropic import Anthropic

        from .loop import CALL_SECONDS

        if "ANTHROPIC_CUSTOM_HEADERS" in os.environ:
            raise SendRefused("key")
        deadline = self.config.monotonic() + CALL_SECONDS
        profile, target = self._target(model)
        if _credential(profile, target) != self.key:
            raise SendRefused("key")
        try:
            http = build_http_client(timeout=CALL_SECONDS, connect_timeout=10.0, async_=False,
                                     ca_file=target.ca_file)
        except ConfigurationError:
            raise SendRefused("declaration") from None
        usage = Usage()
        monotonic = self.config.monotonic

        # SDK model construction can coerce boolean counts to integers.
        class ReviewClient(Anthropic):
            def _process_response_data[T](self, *, data: Any, cast_to: type[T], response: Any) -> T:
                usage.observe(data, monotonic())
                return super()._process_response_data(data=data, cast_to=cast_to, response=response)

        client = ReviewClient(api_key=self.key, webhook_key="", base_url=ORIGIN, http_client=http, max_retries=0)
        _secrets.attach_log_filters()
        channel = Channel(self, profile, self.key, client, deadline, usage)

        def record_status(response: Any) -> None:
            channel.status = response.status_code

        http.event_hooks["request"].append(channel.check)
        http.event_hooks["response"].append(record_status)
        with self.lock:
            if self.finished or self.active is not None:
                client.close()
                raise SendRefused("timeout")
            self.active = channel
        return channel

    def finish(self) -> None:
        with self.lock:
            self.finished = True
            if self.active is not None:
                self._abandon(self.active)

    def _abandon(self, channel: Channel) -> None:
        if channel.seq is None:
            self.active = None
        else:
            self._settle(channel, channel.usage, channel.status)

    def check(self, request: Any, *, channel: Channel | None = None) -> None:
        with self.lock:
            if channel is None:
                channel = self.active
            if channel is None:
                raise SendRefused("timeout")
            try:
                if channel is not self.active or channel.seq is not None or self.config.monotonic() >= channel.deadline:
                    raise SendRefused("timeout")
                self._admit(channel, request)
            except SendRefused as exc:
                channel.refusal = exc
                if channel is self.active and channel.seq is None:
                    self.active = None
                raise

    def _admit(self, channel: Channel, request: Any) -> None:
        if request.method != "POST" or str(request.url) != MESSAGES_URL:
            raise SendRefused("declaration")
        headers = request.headers
        auth = headers.get_list("x-api-key"), headers.get_list("authorization")
        if auth not in (([self.key], []), ([], ["Bearer " + self.key])):
            raise SendRefused("key")
        body = request.content
        try:
            doc = loads_strict_json(body)
        except ValueError:
            raise SendRefused("no-output-maximum") from None
        if not isinstance(doc, dict) or doc.get("model") != channel.model:
            raise SendRefused("no-output-maximum")
        maximum = doc.get("max_tokens")
        if type(maximum) is not int or maximum <= 0:
            raise SendRefused("no-output-maximum")
        cfg = self.config
        price = cfg.prices.get(channel.model)
        if price is None or price[4] is None:
            raise SendRefused("price")
        destination = "http/" + channel.profile.name
        approved = approvals.read_run_approvals()
        ordinary = data_classes.read_ordinary()
        self.approvals, self.ordinary = approved.receipt(), ordinary.receipt()
        classes = cfg.data_classes
        decision = gate.decide(destination=destination, base_url=ORIGIN,
                               classes=(*classes, "unscreened") if classes else (),
                               approvals=approved, ordinary=ordinary)
        self.approval_reason = decision.reason
        if not decision.allowed:
            raise SendRefused("approval")
        if keys.check(channel.profile, ORIGIN, injected=False):
            raise SendRefused("key")
        if self.input_overcount:
            raise SendRefused("input-overcount")
        highest = ((len(body) + price[4]) * price[0] + maximum * price[1]) / 1_000_000
        seq = len(self.transmissions) + 1
        reasons = []
        if seq > cfg.max_calls:
            reasons.append("call-limit")
        if self.cost is None:
            reasons.append("usage-missing")
        elif self.cost + highest > cfg.max_cost:
            reasons.append("cost-limit")
        if reasons:
            raise SendRefused(*reasons)
        channel.started = cfg.monotonic()
        if channel.started >= channel.deadline:
            raise SendRefused("timeout")
        self.transmissions.append(Transmission(
            seq, channel.model, destination, ORIGIN, decision.classes, cfg.now(), 0, None, "failed", "unknown",
            len(body), maximum, highest, dict.fromkeys(_FIELDS), None,
        ))
        self.deliveries.append(channel.delivery)
        channel.seq = seq

    def settle(self, seq: int, usage: Usage, status: int | None) -> None:
        with self.lock:
            channel = self.active
            if channel is None or channel.seq != seq:
                return
            self._settle(channel, usage, status)

    def _settle(self, channel: Channel, usage: Usage, status: int | None) -> None:
        row = self.transmissions[-1]
        now = self.config.monotonic()
        complete = usage.stopped is not None and usage.stopped < channel.deadline and not usage.after_stop
        counts = {**row.tokens, **usage.counts}
        if usage.stopped is None:
            counts["output"] = None
        price = self.config.prices[row.model]
        inputs = sum(counts[k] or 0 for k in _FIELDS if k != "output")
        allowance = cast(int, price[4])
        self.input_overcount = inputs > row.request_bytes + allowance
        amount = None
        if None not in counts.values():
            known = cast(dict[Token, int], counts)
            charges = (known[k] * rate for k, rate in zip(_FIELDS, price[:4], strict=True))
            amount = sum(charges, Decimal(0)) / 1_000_000
        self.cost = None if amount is None else cast(Decimal, self.cost) + amount
        self.transmissions[-1] = replace(
            row, call_ms=int((now - channel.started) * 1000), status_code=status,
            outcome="ok" if complete else "failed", stop_reason=usage.reason, tokens=counts, cost_usd=amount,
        )
        self.active = None
