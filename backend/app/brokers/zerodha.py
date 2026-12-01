"""Live broker over Kite Connect (Phase 15, spec §28).

* ``submit`` places one LIMIT/SL CNC order tagged with the intent's tag. "The API call returned" is NOT treated as
  success: the intent goes to OPEN (accepted) and the order-book sync decides FILLED/PARTIAL/REJECTED/CANCELLED.
  A definite refusal → REJECTED; an ambiguous outcome → UNKNOWN (never resubmitted; the sync finds it by tag).
* ``sync`` reads today's order book, matches NEXUS orders by tag, records new trades as ``live_fills`` (charges from
  the versioned schedule) and advances the order state machine. It returns the new fills for the live desk.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers.kite.gateway import KiteSessionExpired
from app.brokers.kite.orders import KiteOrderRejected, KiteOrders, KiteOrderUncertain
from app.core.clock import IST, get_clock, to_ist
from app.core.logging import get_logger
from app.db.models import LiveFill, OrderIntent
from app.execution.states import LIVE_STATES, transition
from app.risk.charges import ChargeSchedule, leg_charges

log = get_logger(__name__)
LIVE_ACCOUNT_ID = 0  # order_intents.account_id for live orders (paper accounts start at 1)
UNKNOWN_GRACE = timedelta(minutes=2)


@dataclass
class NewFill:
    intent: OrderIntent | None
    broker_order_id: str
    instrument_token: int
    symbol: str
    side: str
    qty: int
    price: float
    charges: float
    ts: datetime


def kite_state(status: str, filled: int, qty: int) -> str:
    """Map a Kite order status to the NEXUS order state (OPEN covers TRIGGER PENDING and the interim statuses)."""
    s = (status or "").upper()
    if s == "COMPLETE" or (qty > 0 and filled >= qty):
        return "FILLED"
    if s == "REJECTED":
        return "REJECTED"
    if s == "CANCELLED":
        return "CANCELLED"
    return "PARTIAL" if filled > 0 else "OPEN"


def _ts(v: object) -> datetime:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=IST)
    return get_clock().now()


class ZerodhaBroker:
    name = "ZERODHA"

    def __init__(self, orders: KiteOrders, schedule: ChargeSchedule) -> None:
        self.orders = orders
        self.schedule = schedule

    def submit(self, db: Session, intent: OrderIntent) -> None:
        if intent.order_type not in ("LIMIT", "SL") or intent.limit_price is None:
            transition(db, intent, "REJECTED", reason="live orders must be LIMIT or SL with a limit price")
            return
        try:
            oid = self.orders.place(symbol=intent.symbol, side=intent.side, qty=intent.qty,
                                    order_type=intent.order_type, price=intent.limit_price,
                                    trigger_price=intent.trigger_price, tag=intent.tag)
        except (KiteOrderRejected, ValueError) as exc:
            transition(db, intent, "REJECTED", reason=str(exc))
            return
        except KiteSessionExpired as exc:
            transition(db, intent, "REJECTED", reason=f"Kite session expired: {exc}")
            return
        except KiteOrderUncertain as exc:
            transition(db, intent, "UNKNOWN", reason=f"placement outcome unknown, resolving by tag: {exc}")
            return
        intent.broker_order_id = oid
        transition(db, intent, "OPEN", broker=self.name, order_id=oid)

    def cancel(self, db: Session, intent: OrderIntent, reason: str) -> None:
        if intent.broker_order_id is None or intent.state not in ("OPEN", "PARTIAL"):
            return
        try:
            self.orders.cancel(intent.broker_order_id)
            log.info("zerodha.cancel_requested", intent=str(intent.intent_id), reason=reason)
        except (KiteOrderRejected, KiteOrderUncertain) as exc:
            log.warning("zerodha.cancel_failed", intent=str(intent.intent_id), error=str(exc))

    # ---- order-book sync
    def _record_trades(self, db: Session, order_id: str, token: int, symbol: str, side: str,
                       intent: OrderIntent | None, source: str) -> list[NewFill]:
        out: list[NewFill] = []
        known = set(db.scalars(select(LiveFill.trade_id).where(LiveFill.broker_order_id == order_id)))
        for t in self.orders.order_trades(order_id):
            tid = str(t.get("trade_id") or "")
            if not tid or tid in known:
                continue
            qty, price = int(t["quantity"]), float(t["average_price"])
            ts = _ts(t.get("fill_timestamp") or t.get("exchange_timestamp"))
            day_start = datetime.combine(to_ist(ts).date(), datetime.min.time(), IST)
            dp = side == "SELL" and db.scalar(select(LiveFill.id).where(
                LiveFill.instrument_token == token, LiveFill.side == "SELL", LiveFill.ts >= day_start).limit(1)) is None
            ch = float(leg_charges(self.schedule, "delivery", "sell" if side == "SELL" else "buy", qty, price,
                                   dp_applies=dp).total)
            db.add(LiveFill(trade_id=tid, broker_order_id=order_id, intent_id=intent.intent_id if intent else None,
                            instrument_token=token, symbol=symbol, side=side, qty=qty, price=price, charges=ch,
                            source=source, ts=ts))
            db.flush()
            known.add(tid)
            out.append(NewFill(intent, order_id, token, symbol, side, qty, price, ch, ts))
        return out

    def gtt_order_fills(self, db: Session, order_id: str, token: int, symbol: str) -> list[NewFill]:
        """Fills of a GTT-triggered sell (placed by Zerodha, so it carries no NEXUS tag)."""
        return self._record_trades(db, order_id, token, symbol, "SELL", None, "gtt")

    def order_status(self, order_id: str) -> dict[str, Any] | None:
        return next((o for o in self.orders.orders() if str(o.get("order_id")) == order_id), None)

    def sync(self, db: Session) -> list[NewFill]:
        book = self.orders.orders()
        by_tag = {str(o["tag"]): o for o in book if o.get("tag")}
        now = get_clock().now()
        fills: list[NewFill] = []
        for it in list(db.scalars(select(OrderIntent).where(OrderIntent.broker == self.name,
                                                            OrderIntent.state.in_(tuple(LIVE_STATES))))):
            o = by_tag.get(it.tag)
            if o is None:
                if it.state in ("UNKNOWN", "CREATED") and now - it.updated_at > UNKNOWN_GRACE:
                    if it.state == "CREATED":
                        transition(db, it, "UNKNOWN", reason="never confirmed")
                    transition(db, it, "REJECTED", reason="not in Zerodha's order book after an uncertain placement")
                continue
            it.broker_order_id = str(o["order_id"])
            new = self._record_trades(db, it.broker_order_id, it.instrument_token, it.symbol, it.side, it, "intent")
            for f in new:
                prev = it.filled_qty
                it.filled_qty = prev + f.qty
                it.avg_price = ((it.avg_price or 0.0) * prev + f.price * f.qty) / it.filled_qty
            fills.extend(new)
            self._advance(db, it, kite_state(str(o.get("status")), it.filled_qty, it.qty), o, bool(new))
        return fills

    @staticmethod
    def _advance(db: Session, it: OrderIntent, target: str, o: dict[str, Any], filled_changed: bool) -> None:
        detail: dict[str, Any] = {"order_id": str(o.get("order_id")), "status": o.get("status"),
                                  "filled": it.filled_qty}
        if it.state == "CREATED" and target not in ("OPEN", "REJECTED"):
            transition(db, it, "OPEN", **detail)
        if it.state == "UNKNOWN" and target in ("CANCELLED", "EXPIRED"):
            transition(db, it, "OPEN", **detail)
        if target == it.state:
            if target == "PARTIAL" and filled_changed:
                transition(db, it, "PARTIAL", **detail)
            return
        if o.get("status_message"):
            detail["reason"] = str(o["status_message"])
        transition(db, it, target, **detail)
