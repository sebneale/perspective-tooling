"""Stream one review, with at most one fresh conversation after refusal."""

import json
from dataclasses import replace
from datetime import datetime
from typing import Any

from ..routing._workers import Expired, Workers
from .answer import Unreadable, parse_answer
from .gate import Delivery, SendGate, SendRefused
from .material import TURN_RESULT_BYTES as TURN_RESULT_BYTES
from .material import Tools, first_message
from .model import (
    Answer,
    ContextDelivery,
    Coverage,
    EarlierFinding,
    HiddenPlace,
    Material,
    Outcome,
    ReviewConfig,
)
from .remit import NOTICE_TEXT, REMIT_TEXT, TOOLS

MAX_TOKENS = 32000
EFFORT = "high"
CALL_SECONDS = 900


def _send(gate: SendGate, model: str, messages: list[dict[str, Any]], delivery: Delivery) -> Any:
    with gate.open(model) as channel:
        channel.delivery = delivery

        def call() -> Any:
            with channel.client.messages.stream(
                model=model, max_tokens=gate.config.max_tokens, tools=TOOLS,
                system=[dict(type="text", text=REMIT_TEXT), dict(type="text", text=NOTICE_TEXT)],
                output_config={"effort": EFFORT}, messages=messages,
            ) as stream:
                for _ in stream:
                    pass
                if channel.usage.stopped is None or channel.usage.after_stop:
                    raise SendRefused("call-failed")
                return stream.get_final_message()

        try:
            return Workers(channel.deadline, gate.config.monotonic).run(call, 0)
        except Expired:
            raise SendRefused("timeout") from None
        except Exception:
            if channel.refusal:
                raise channel.refusal from None
            raise
        finally:
            if channel.seq is not None:
                gate.settle(channel.seq, channel.usage, channel.status)


type Ending = tuple[tuple[str, ...], Answer | None, str | None]


def _conversation(gate: SendGate, material: Material, model: str) -> Ending:
    earlier = gate.earlier
    tools = Tools(material, first_finding=len(earlier) + 1)
    messages: list[dict[str, Any]] = [
        dict(role="user", content=[dict(type="text", text=first_message(material))]),
    ]
    delivery = Delivery(parts=(1,), places=tuple(p for piece in material.parts[0].pieces for p in piece.places))
    while True:
        before = len(gate.transmissions)
        try:
            message = _send(gate, model, messages, delivery)
        except SendRefused as exc:
            return exc.codes, None, gate.approval_reason
        except Exception as exc:
            if len(gate.transmissions) == before:
                raise
            return ("call-failed",), None, str(exc)

        reason = gate.transmissions[-1].stop_reason
        if reason == "refusal":
            return ("refusal",), None, None
        if reason in ("max_tokens", "model_context_window_exceeded", "pause_turn"):
            return ("cut-off",), None, None
        if not isinstance(message.content, list) or any(
            not isinstance(getattr(block, "type", None), str)
            or (block.type == "text" and not isinstance(block.text, str))
            for block in message.content
        ):
            return ("unreadable-answer",), None, None
        if reason in ("end_turn", "stop_sequence"):
            try:
                answer = parse_answer("".join(b.text for b in message.content if b.type == "text"))
            except Unreadable:
                return ("unreadable-answer",), None, None
            # Every prior request in this conversation completed, including the last batch of parts.
            return (("early-answer",) if tools.next_part <= len(material.parts) else ()), answer, None

        operations = [b for b in message.content if b.type == "tool_use"]
        if reason != "tool_use" or not operations:
            return ("unreadable-answer",), None, None
        if any(not isinstance(b.id, str) or not isinstance(b.name, str) or b.input is None for b in operations):
            return ("unreadable-answer",), None, None
        try:
            # The next request repeats all blocks, including any extra fields.
            json.dumps([b.to_dict(mode="json", warnings=False) for b in message.content], ensure_ascii=False).encode()
        except ValueError:
            return ("unreadable-answer",), None, None
        tools.begin_turn()
        results = []
        files: list[str] = []
        parts = []
        places: list[HiddenPlace] = []
        for block in operations:
            result = tools.call(block.name, block.input)
            results.append(dict(type="tool_result", tool_use_id=block.id,
                                content=result.text, is_error=result.is_error))
            files.extend(result.files)
            places.extend(result.places)
            if result.part is not None:
                parts.append(result.part)
            for finding in result.findings:
                earlier.append(EarlierFinding(f"E{len(earlier) + 1}", model, finding, False))
        messages.append(dict(role="assistant", content=message.content))
        messages.append(dict(role="user", content=results))
        delivery = Delivery(tuple(files), tuple(parts), tuple(places))


def _records(gate: SendGate, material: Material) -> tuple[
    tuple[Coverage, ...], tuple[ContextDelivery, ...], tuple[HiddenPlace, ...],
]:
    # Each delivery records additions to the replayed history. Only the last call can fail.
    coverage: dict[tuple[str, str], Coverage] = {}
    context: dict[tuple[str, str], ContextDelivery] = {}
    places: dict[HiddenPlace, None] = {}
    for row, delivery in zip(gate.transmissions, gate.deliveries, strict=True):
        places.update(dict.fromkeys(delivery.places))
        for path in delivery.files:
            context.setdefault((path, row.model), ContextDelivery(
                path, row.model, "confirmed" if row.outcome == "ok" else "unknown",
            ))
        for number in delivery.parts:
            for piece in material.parts[number - 1].pieces:
                key = piece.path, row.model
                current = coverage.get(key, Coverage(*key, frozenset(), frozenset(), piece.total))
                if row.outcome == "ok":
                    coverage[key] = replace(current, received=current.received | {piece.index})
                else:
                    coverage[key] = replace(current, unknown=current.unknown | {piece.index})
    return tuple(coverage.values()), tuple(context.values()), tuple(places)


def run_review(config: ReviewConfig, material: Material, gate: SendGate) -> Outcome:
    started = config.now()
    model = config.model
    replacement = config.takeover_model
    try:
        reasons, answer, detail = _conversation(gate, material, model)
        if reasons == ("refusal",) and replacement and replacement != model:
            reasons, answer, detail = _conversation(gate, material, replacement)
            if gate.transmissions[-1].model != replacement:
                reasons = ("refusal", *reasons)
    finally:
        gate.finish()

    if reasons and gate.input_overcount and reasons[0] not in ("call-failed", "timeout"):
        reasons = ("input-overcount",)
    return build_outcome(config, material, gate, started, reasons, answer, detail)


def build_outcome(
    config: ReviewConfig, material: Material, gate: SendGate, started: datetime, reasons: tuple[str, ...],
    answer: Answer | None = None, detail: str | None = None,
) -> Outcome:
    """Build records from the gate even when an exception ended the run."""
    rows = tuple(gate.transmissions)
    first = sum(row.model == config.model for row in rows)
    model = rows[-1].model if rows else config.model
    earlier = gate.earlier
    if answer and not reasons:
        repeated = {number for f in answer.findings for number in f.repeats}
        matches = {replace(f, repeats=()) for f in answer.findings}
        earlier = [
            replace(e, confirmed=(e.model == model and e.number in repeated)
                    or replace(e.finding, repeats=()) in matches)
            for e in earlier
        ]
    coverage, context, places = _records(gate, material)
    return Outcome(
        config, "not-reviewed" if reasons else "reviewed", reasons, detail, started, config.now(),
        None if reasons else model, first if first < len(rows) else None, answer, tuple(earlier), coverage, context,
        places, material.classification, None, rows, gate.approvals, gate.ordinary, gate.input_overcount,
    )
