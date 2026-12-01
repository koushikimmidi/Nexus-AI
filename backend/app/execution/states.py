"""Order state machine (ARCHITECTURE §5). Every transition is validated and written to the append-only order_events."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.clock import get_clock
from app.db.models import OrderEvent, OrderIntent

TRANSITIONS: dict[str, set[str]] = {
    "CREATED": {"OPEN", "REJECTED", "UNKNOWN"},
    "UNKNOWN": {"OPEN", "REJECTED", "FILLED", "PARTIAL"},  # live ambiguity: resolve by querying, never resubmit blind
    "OPEN": {"PARTIAL", "FILLED", "CANCELLED", "EXPIRED", "REJECTED"},
    "PARTIAL": {"PARTIAL", "FILLED", "CANCELLED", "EXPIRED"},
    "FILLED": set(),
    "CANCELLED": set(),
    "EXPIRED": set(),
    "REJECTED": set(),
}
TERMINAL = {s for s, nxt in TRANSITIONS.items() if not nxt}
LIVE_STATES = {"CREATED", "UNKNOWN", "OPEN", "PARTIAL"}


class IllegalTransition(Exception):
    pass


def transition(db: Session, intent: OrderIntent, to: str, **detail: Any) -> None:
    frm = intent.state
    if to not in TRANSITIONS.get(frm, set()):
        raise IllegalTransition(f"{intent.intent_id}: {frm} → {to} is not allowed")
    now = get_clock().now()
    intent.state, intent.updated_at = to, now
    if detail.get("reason"):
        intent.reason = str(detail["reason"])[:1000]
    db.add(OrderEvent(intent_id=intent.intent_id, ts=now, from_state=frm, to_state=to, detail=detail or None))
