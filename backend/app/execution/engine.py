"""Execution Engine (spec §28): turns a signed, approved RiskDecision into exactly one broker order.

Guarantees
* Refuses any decision whose signature, approval or expiry does not verify (app.risk.signing.verify).
* Idempotent: one ``order_intent`` per decision_id (DB unique constraint); re-submitting returns the existing intent.
* Order-rate self-cap (≤ max_orders_per_second/minute/day from the risk config) enforced again here, independently.
* Entries are refused while the kill switch is engaged; exits are always allowed.
* Never imports AI code (import-linter contract).
"""

from __future__ import annotations

import base64
import uuid
from datetime import date, datetime
from typing import Any

from redis import Redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers.base import BrokerInterface
from app.core.clock import get_clock
from app.core.logging import get_logger
from app.db.models import OrderIntent
from app.execution import killswitch
from app.risk import config as rcfg
from app.risk.signing import verify

log = get_logger(__name__)
SELL_ACTIONS = {"SELL_TO_CLOSE_LONG", "PARTIAL_EXIT", "FULL_EXIT", "REDUCE", "SELL_TO_OPEN_SHORT"}
ENTRY_ACTIONS = {"BUY_TO_OPEN_LONG", "ADD", "SELL_TO_OPEN_SHORT"}


class ExecutionRefused(Exception):
    pass


def make_tag(intent_id: uuid.UUID) -> str:
    """Kite order tags: alphanumeric, max 20 chars (Orders docs). Base32 of the intent UUID, truncated."""
    return base64.b32encode(intent_id.bytes).decode().rstrip("=")[:20]


class RateLimiter:
    """Redis counters per second/minute/day; also read by the Risk Engine's PortfolioState (M04)."""

    def __init__(self, r: Redis, prefix: str = "nexus:orders") -> None:
        self.r, self.prefix = r, prefix

    def _keys(self, now: datetime) -> list[tuple[str, int]]:
        return [(f"{self.prefix}:s:{now:%Y%m%d%H%M%S}", 2), (f"{self.prefix}:m:{now:%Y%m%d%H%M}", 120),
                (f"{self.prefix}:d:{now:%Y%m%d}", 2 * 86400)]

    def counts(self, now: datetime) -> tuple[int, int, int]:
        vals = [int(self.r.get(k) or 0) for k, _ in self._keys(now)]
        return vals[0], vals[1], vals[2]

    def take(self, now: datetime, limits: tuple[int, int, int]) -> bool:
        s, m, d = self.counts(now)
        if s >= limits[0] or m >= limits[1] or d >= limits[2]:
            return False
        for k, ttl in self._keys(now):
            self.r.incr(k)
            self.r.expire(k, ttl)
        return True


def submit(db: Session, broker: BrokerInterface, limiter: RateLimiter, key: bytes, record: dict[str, Any],
           account_id: int, valid_for: date, order_type: str = "LIMIT", limit_price: float | None = None,
           trigger_price: float | None = None, signal_id: uuid.UUID | None = None, reason: str | None = None
           ) -> OrderIntent:
    now = get_clock().now()
    decision_id = uuid.UUID(record["decision_id"])
    existing = db.scalar(select(OrderIntent).where(OrderIntent.decision_id == decision_id))
    if existing is not None:
        return existing  # idempotent: never two orders for one decision
    try:
        verify(key, record, now)
    except Exception as exc:
        raise ExecutionRefused(f"risk decision did not verify: {exc}") from exc
    req = record["request"]
    action = req["action"]
    if action in ENTRY_ACTIONS and killswitch.is_engaged(db):
        raise ExecutionRefused("kill switch engaged: new entries are blocked")
    _, cfg = rcfg.active(db)
    if not limiter.take(now, (cfg.max_orders_per_second, cfg.max_orders_per_minute, cfg.max_orders_per_day)):
        raise ExecutionRefused("order-rate self-cap reached (M04)")
    iid = uuid.uuid4()
    intent = OrderIntent(
        intent_id=iid, decision_id=decision_id, tag=make_tag(iid), signal_id=signal_id, account_id=account_id,
        broker=broker.name, instrument_token=req["instrument_token"], symbol=req["symbol"], action=action,
        side="SELL" if action in SELL_ACTIONS else "BUY", qty=int(record["approved_qty"]), order_type=order_type,
        limit_price=limit_price, trigger_price=trigger_price, stop=req.get("stop"), target=req.get("target"),
        strategy_id=req.get("strategy_id"), valid_for_date=valid_for, state="CREATED", filled_qty=0, reason=reason,
        created_at=now, updated_at=now,
    )
    db.add(intent)
    db.flush()
    broker.submit(db, intent)  # CREATED → OPEN (or REJECTED), recorded in order_events
    log.info("execution.submitted", intent=str(iid), tag=intent.tag, symbol=intent.symbol, action=action,
             qty=intent.qty, state=intent.state)
    return intent
