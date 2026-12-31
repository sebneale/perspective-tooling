"""Build a content-free snapshot for canonical serialization."""

from copy import deepcopy

from .. import __version__
from ..routing.tier_receipt import _utc
from .gate import PRICES_AS_OF
from .hiding import Hider
from .model import Outcome, Row, Transmission
from .remit import REMIT_VERSION
from .report import limits, models, omissions, show_path, shown, usage

_STOP_WORDS = {
    "end_turn", "stop_sequence", "tool_use", "refusal", "max_tokens", "model_context_window_exceeded",
    "pause_turn", "schema_enforcement_failed",
}


def _attempt(t: Transmission) -> Row:
    return dict(
        seq=t.seq, model=t.model, destination=t.destination, origin=t.origin, data_classes=list(t.data_classes),
        started_at=_utc(t.started_at), call_ms=t.call_ms, status_code=t.status_code, outcome=t.outcome,
        stop_reason=t.stop_reason if t.stop_reason in _STOP_WORDS else "unknown",
        request_bytes=t.request_bytes, max_tokens=t.max_tokens, calculated_cost_usd=format(t.calculated_cost_usd, "f"),
        tokens=dict(t.tokens), cost_usd=None if t.cost_usd is None else format(t.cost_usd, "f"),
    )


def _files(o: Outcome, hider: Hider) -> list[Row]:
    files: list[Row] = []
    for c in o.coverage:
        for state, parts in (("confirmed", c.received), ("unknown", c.unknown - c.received)):
            if parts:
                files.append(dict(path=show_path(c.path, hider), kind="difference", model=c.model,
                                  state=state, parts_sent=sorted(parts), parts_total=c.total))
    confirmed = {(d.path, d.model) for d in o.context if d.state == "confirmed"}
    for d in dict.fromkeys(o.context):
        if d.state == "unknown" and (d.path, d.model) in confirmed:
            continue
        files.append(dict(path=show_path(d.path, hider), kind="context", model=d.model,
                          state=d.state, parts_sent=None, parts_total=None))
    return files


def build_receipt(outcome: Outcome, hider: Hider, *, run_id: str, compared: bool) -> Row:
    """Before key comparison (compared=False), omit Git and reviewer text and reject any transmissions."""
    o = shown(outcome, compared)
    c = o.config
    visible = c if compared else None
    cost, calls = limits(o, compared)
    tokens, amount = usage(o.transmissions)
    return dict(
        schema_version=1, kind="security-review", modelrouter_version=__version__,
        run_id=run_id, started_at=_utc(o.started_at), finished_at=_utc(o.finished_at),
        result=o.result, reasons=list(o.reasons), remit_version=REMIT_VERSION,
        change=dict(base=visible.base if visible else None, head=visible.head if visible else None,
                    head_defaulted=c.head_defaulted if c else None),
        models=models(o, compared),
        takeover=dict(permitted=bool(c.takeover_model) if c else None, happened=o.takeover_after is not None,
                      after_call=o.takeover_after),
        data_classes=[name if compared or name == "unscreened" else None for name in c.data_classes] if c else None,
        limits=dict(max_cost_usd=cost, max_calls=calls, cost_defaulted=c.cost_defaulted if c else None,
                    calls_defaulted=c.calls_defaulted if c else None, prices_as_of=PRICES_AS_OF),
        approvals=deepcopy(o.approvals) if visible else None, ordinary=deepcopy(o.ordinary) if visible else None,
        files_sent=_files(o, hider),
        not_reviewed=[dict(path=show_path(path, hider), changed=changed, reasons=list(reasons))
                      for path, changed, reasons in omissions(o)],
        transmissions=[_attempt(t) for t in o.transmissions],
        totals=dict(calls=len(o.transmissions), tokens=tokens, cost_usd=amount, input_overcount=o.input_overcount),
    )
