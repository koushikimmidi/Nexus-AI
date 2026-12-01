"""Reconciliation of NEXUS's live records with Zerodha (spec §28/§29): at startup, every 5 minutes while a Kite session
exists, and after any uncertainty. Any issue blocks new live entries (Risk rule X04) until a clean run; exits are never
blocked. Each run is an append-only ``reconciliation_runs`` row.

Checks
* an order carrying a NEXUS-style tag that NEXUS has no record of;
* a placement still UNKNOWN after the grace period, or an open NEXUS order missing from Zerodha's book;
* a NEXUS live position larger than what Zerodha holds (holdings incl. T1 + today's CNC net position);
* a NEXUS live position not covered by an ACTIVE GTT of the same quantity (unless an exit is working).
"""

from __future__ import annotations

import hashlib
import re
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers.kite.gateway import KiteGateway
from app.brokers.zerodha import UNKNOWN_GRACE, ZerodhaBroker
from app.core.clock import get_clock
from app.db.models import LivePosition, OrderIntent, ReconciliationRun
from app.notifications import alerts

TAG_RE = re.compile(r"^[A-Z2-7]{20}$")  # make_tag: base32 of the intent UUID, 20 chars


def latest(db: Session) -> ReconciliationRun | None:
    return db.scalar(select(ReconciliationRun).order_by(ReconciliationRun.id.desc()).limit(1))


def is_clean(db: Session, max_age_minutes: int) -> bool:
    run = latest(db)
    return run is not None and run.ok and get_clock().now() - run.ts <= timedelta(minutes=max_age_minutes)


def broker_quantities(gw: KiteGateway) -> dict[str, int]:
    held: dict[str, int] = {}
    for h in gw.holdings():
        sym = str(h.get("tradingsymbol"))
        held[sym] = held.get(sym, 0) + int(h.get("quantity") or 0) + int(h.get("t1_quantity") or 0)
    for p in (gw.positions() or {}).get("net", []):
        if p.get("product") == "CNC":
            sym = str(p.get("tradingsymbol"))
            held[sym] = held.get(sym, 0) + int(p.get("quantity") or 0)
    return held


def gtt_qty(g: dict[str, Any]) -> int | None:
    qs = {int(o.get("quantity") or 0) for o in g.get("orders") or []}
    return qs.pop() if len(qs) == 1 else None


def run(db: Session, broker: ZerodhaBroker, gw: KiteGateway) -> ReconciliationRun:
    now = get_clock().now()
    issues: list[str] = []
    book = broker.orders.orders()
    book_tags = {str(o["tag"]) for o in book if o.get("tag")}
    ours = set(db.scalars(select(OrderIntent.tag).where(OrderIntent.broker == broker.name)))
    for o in book:
        tag = str(o.get("tag") or "")
        if TAG_RE.match(tag) and tag not in ours:
            issues.append(f"Zerodha order {o.get('order_id')} ({o.get('tradingsymbol')}) carries a NEXUS-style tag "
                          "NEXUS has no record of")
    open_sells: set[int] = set()
    for it in db.scalars(select(OrderIntent).where(OrderIntent.broker == broker.name, OrderIntent.state.in_(
            ("CREATED", "UNKNOWN", "OPEN", "PARTIAL")))):
        if it.side == "SELL":
            open_sells.add(it.instrument_token)
        if it.state in ("CREATED", "UNKNOWN") and now - it.updated_at > UNKNOWN_GRACE:
            issues.append(f"{it.symbol}: order {it.tag} outcome still unknown")
        elif it.state in ("OPEN", "PARTIAL") and it.tag not in book_tags:
            issues.append(f"{it.symbol}: open NEXUS order {it.tag} is missing from Zerodha's order book")
    held = broker_quantities(gw)
    gtts = {int(g["id"]): g for g in broker.orders.gtts() if g.get("id") is not None}
    positions = list(db.scalars(select(LivePosition)))
    for p in positions:
        if p.qty > held.get(p.symbol, 0):
            issues.append(f"{p.symbol}: NEXUS position {p.qty} > Zerodha quantity {held.get(p.symbol, 0)}")
        if p.instrument_token in open_sells or p.pending_exit:
            continue
        g = gtts.get(p.gtt_trigger_id) if p.gtt_trigger_id is not None else None
        if g is None or g.get("status") != "active":
            issues.append(f"{p.symbol}: not protected by an active GTT"
                          + (f" (GTT {p.gtt_trigger_id} is {g.get('status')})" if g else ""))
        elif gtt_qty(g) != p.qty:
            issues.append(f"{p.symbol}: GTT quantity {gtt_qty(g)} ≠ position {p.qty}")
    row = ReconciliationRun(ts=now, ok=not issues, issues=issues, summary={
        "orders_in_book": len(book), "nexus_positions": len(positions), "gtts": len(gtts),
        "broker_symbols": len(held)})
    db.add(row)
    if issues:
        digest = hashlib.sha256("\n".join(sorted(issues)).encode()).hexdigest()[:16]
        alerts.enqueue(db, "risk_breach", "Reconciliation found issues; new live entries are blocked until "
                       "resolved:\n- " + "\n- ".join(issues[:10]), priority="high", dedup_key=f"recon:{digest}",
                       window_minutes=360)
    return row
