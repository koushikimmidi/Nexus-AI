"""Approval queue (spec §30): in ASSISTED mode every live trade waits for your authenticated approval.

Entries
* Queued after the close for validated LIVE_ELIGIBLE/LIVE strategies. A card is live from the next session's open (or
  now, if the market is open) and expires ``approval_ttl_minutes`` later (default 5, your decision), or as soon as the
  live price leaves the signal's entry zone.
* Approving (dashboard + TOTP) re-checks everything at that moment: ASSISTED mode, market open, live quote inside the
  zone, then a FRESH Risk Engine decision against the live portfolio and live limits (spread and circuit band from the
  live quote). Only then does Execution send one LIMIT order to Zerodha.
Exits
* Scheduled exits (strategy rule, time stop) are queued the same way, active for the whole next session (no price
  zone). Approving marks the exit authorised; the live desk deletes the GTT and sends a marketable LIMIT sell.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.brokers.zerodha import LIVE_ACCOUNT_ID
from app.core.calendar import CalendarUnavailable, TradingCalendar
from app.core.clock import get_clock, to_ist
from app.core.config import get_settings
from app.core.mode import Mode, current_mode
from app.db.models import Approval, LivePosition
from app.execution.engine import ExecutionRefused, submit
from app.live.market import LiveQuote
from app.notifications import alerts
from app.portfolio.context import UnknownSymbol, enrich
from app.risk import service as risk_service

if TYPE_CHECKING:
    from app.live.desk import LiveDesk


class ApprovalRefused(Exception):
    pass


def window(cal: TradingCalendar, now: datetime, ttl: timedelta, whole_session: bool = False
           ) -> tuple[datetime, datetime]:
    """(active_from, expires_at): now if the market is open, else from the next session's open."""
    local = to_ist(now)
    s = cal.session(local.date())
    if s is not None and s.open_ist <= local < s.close_ist:
        start, close = now, s.close_ist
    else:
        d = local.date() if s is not None and local < s.open_ist else cal.next_trading_day(local.date())
        nxt = cal.session(d)
        assert nxt is not None
        start, close = nxt.open_ist, nxt.close_ist
    return start, (close if whole_session else min(start + ttl, close))


def pending_for(db: Session, token: int, kind: str) -> Approval | None:
    return db.scalar(select(Approval).where(Approval.instrument_token == token, Approval.kind == kind,
                                            Approval.status == "pending").limit(1))


def queue_entry(db: Session, cal: TradingCalendar, *, signal_id: uuid.UUID | None, token: int, symbol: str,
                strategy_id: str, limit: float, stop: float, target: float | None, zone: tuple[float, float],
                card: dict[str, Any], qty_preview: int | None) -> Approval | None:
    if pending_for(db, token, "entry") is not None or db.get(LivePosition, token) is not None:
        return None
    now = get_clock().now()
    try:
        start, end = window(cal, now, timedelta(minutes=get_settings().approval_ttl_minutes))
    except CalendarUnavailable:
        return None
    a = Approval(id=uuid.uuid4(), created_at=now, active_from=start, expires_at=end, kind="entry", status="pending",
                 signal_id=signal_id, instrument_token=token, symbol=symbol, action="BUY_TO_OPEN_LONG",
                 strategy_id=strategy_id, limit_price=limit, stop=stop, target=target, zone_low=zone[0],
                 zone_high=zone[1], qty_preview=qty_preview, card=card)
    db.add(a)
    base = get_settings().public_base_url.rstrip("/")
    alerts.enqueue(db, "approval", f"Approval needed (LIVE): BUY {symbol} ~{qty_preview} @ limit ₹{limit}, stop ₹{stop}"
                   f"{f', target ₹{target}' if target else ''} · {strategy_id}\nOpen {base}/approvals between "
                   f"{to_ist(start):%d %b %H:%M} and {to_ist(end):%H:%M} IST.", priority="high",
                   dedup_key=f"approval:{a.id}")
    return a


def queue_exit(db: Session, cal: TradingCalendar, pos: LivePosition, reason: str) -> Approval | None:
    if pending_for(db, pos.instrument_token, "exit") is not None or pos.pending_exit:
        return None
    now = get_clock().now()
    try:
        start, end = window(cal, now, timedelta(0), whole_session=True)
    except CalendarUnavailable:
        return None
    lp = pos.last_price or pos.avg_price
    a = Approval(id=uuid.uuid4(), created_at=now, active_from=start, expires_at=end, kind="exit", status="pending",
                 signal_id=pos.signal_id, instrument_token=pos.instrument_token, symbol=pos.symbol, action="FULL_EXIT",
                 strategy_id=pos.strategy_id, limit_price=lp, stop=pos.stop, target=pos.target, zone_low=None,
                 zone_high=None, qty_preview=pos.qty,
                 card={"reason": reason, "qty": pos.qty, "avg_price": pos.avg_price, "last_price": lp,
                       "unrealized": round((lp - pos.avg_price) * pos.qty, 2), "bars_held": pos.bars_held})
    db.add(a)
    alerts.enqueue(db, "approval", f"Exit approval needed (LIVE): SELL {pos.symbol} {pos.qty} ({reason}). Until "
                   f"approved the position stays protected by its GTT.", priority="high",
                   dedup_key=f"approval:{a.id}")
    return a


def _decide(db: Session, a: Approval, status: str, actor: str, note: str | None) -> None:
    a.status, a.decided_at, a.decided_by, a.note = status, get_clock().now(), actor, (note or None)
    audit.append(db, actor=actor, action=f"approval_{status}", entity="approval", entity_id=str(a.id),
                 mode=current_mode(db).value, after={"kind": a.kind, "symbol": a.symbol, "action": a.action,
                                                     "limit": a.limit_price, "note": note,
                                                     "intent_id": str(a.intent_id) if a.intent_id else None})


def reject(db: Session, approval_id: uuid.UUID, actor: str, note: str | None = None) -> Approval:
    a = db.get(Approval, approval_id)
    if a is None or a.status != "pending":
        raise ApprovalRefused("not a pending approval")
    _decide(db, a, "rejected", actor, note)
    return a


def approve(db: Session, approval_id: uuid.UUID, actor: str, desk: LiveDesk, cal: TradingCalendar,
            q: LiveQuote | None, auto: bool = False) -> Approval:
    """``auto``: approved by the AUTO approver (Phase 16) → Risk mode AUTO (X05/X06, tighter caps)."""
    a = db.get(Approval, approval_id)
    now = get_clock().now()
    if a is None or a.status != "pending":
        raise ApprovalRefused("not a pending approval")
    if now < a.active_from:
        raise ApprovalRefused(f"opens at {to_ist(a.active_from):%d %b %H:%M} IST")
    if now >= a.expires_at:
        _decide(db, a, "expired", "system", "approval window passed")
        raise ApprovalRefused("expired")
    if not cal.is_market_open(now):
        raise ApprovalRefused("the market is closed")
    if a.kind == "exit":
        pos = db.get(LivePosition, a.instrument_token)
        if pos is None:
            _decide(db, a, "expired", "system", "position already closed")
            raise ApprovalRefused("position already closed")
        if q is None:
            raise ApprovalRefused("no live price from Zerodha; try again")
        pos.last_price = q.last_price
        it = desk.start_exit(pos, str((a.card or {}).get("reason") or "exit"), desk.sell_limit(q.last_price))
        a.intent_id = it.intent_id if it else None
        _decide(db, a, "approved", actor, None if it else "exit authorised; order follows on the next cycle")
        return a
    if current_mode(db) not in (Mode.ASSISTED, Mode.AUTO) or (auto and current_mode(db) is not Mode.AUTO):
        raise ApprovalRefused("live entries need ASSISTED (or, automatically, AUTO) mode")
    if q is None:
        raise ApprovalRefused("no live price from Zerodha; try again")
    if a.zone_low is not None and a.zone_high is not None and not a.zone_low <= q.last_price <= a.zone_high:
        _decide(db, a, "expired", "system", f"price ₹{q.last_price} left the entry zone")
        raise ApprovalRefused(f"price ₹{q.last_price} is outside the entry zone ₹{a.zone_low}–₹{a.zone_high}")
    try:
        from app.live import auto as auto_mod

        req = enrich(db, a.symbol, a.action, a.limit_price, a.stop, a.target, "AUTO" if auto else "ASSISTED",
                     a.strategy_id, auto_approved=auto and auto_mod.pre_approved(db, a.strategy_id),
                     market_open=True, entry_zone=(a.zone_low, a.zone_high), spread_pct=q.spread_pct,
                     circuit_lower=q.circuit_lower, circuit_upper=q.circuit_upper,
                     held_tokens=[p.instrument_token for p in db.scalars(select(LivePosition))])
    except UnknownSymbol as exc:
        raise ApprovalRefused(str(exc)) from exc
    cash = _broker_cash(desk)
    record = risk_service.decide(db, req, desk.portfolio(cash, auto_armed=auto), "live_auto" if auto else "live")
    a.decision_id = uuid.UUID(record["decision_id"])
    if not record["approved"]:
        _decide(db, a, "failed", actor, "Risk Engine: " + "; ".join(record["reasons"]))
        raise ApprovalRefused("Risk Engine rejected it now: " + "; ".join(record["reasons"]))
    try:
        it = submit(db, desk.broker, desk.limiter, desk.key, record, LIVE_ACCOUNT_ID, to_ist(now).date(), "LIMIT",
                    a.limit_price, signal_id=a.signal_id, reason=f"approved by {actor}")
    except ExecutionRefused as exc:
        _decide(db, a, "failed", actor, str(exc))
        raise ApprovalRefused(str(exc)) from exc
    a.intent_id = it.intent_id
    _decide(db, a, "approved" if it.state in ("OPEN", "UNKNOWN") else "failed", actor,
            None if it.state == "OPEN" else f"order {it.state}: {it.reason}")
    return a


def _broker_cash(desk: LiveDesk) -> float | None:
    try:
        m = desk.gw.margins()
    except Exception:
        return None
    eq = m.get("equity") or {}
    avail = (eq.get("available") or {})
    v = avail.get("live_balance", avail.get("cash"))
    return float(v) if v is not None else None


def expire_due(db: Session, prices: dict[str, float]) -> int:
    """Expire pending approvals past their window, or entries whose live price left the entry zone."""
    now = get_clock().now()
    n = 0
    for a in db.scalars(select(Approval).where(Approval.status == "pending")):
        if now >= a.expires_at:
            _decide(db, a, "expired", "system", "approval window passed")
            n += 1
            continue
        lp = prices.get(a.symbol)
        if (a.kind == "entry" and lp is not None and now >= a.active_from and a.zone_low is not None
                and a.zone_high is not None and not a.zone_low <= lp <= a.zone_high):
            _decide(db, a, "expired", "system", f"price ₹{lp} left the entry zone")
            n += 1
    return n


def expire_all_entries(db: Session, why: str) -> int:
    n = 0
    for a in db.scalars(select(Approval).where(Approval.status == "pending", Approval.kind == "entry")):
        _decide(db, a, "expired", "system", why)
        n += 1
    return n


PREVIEW_SKIP = {"T06", "T09"}  # spread and circuit band need the live quote: checked again when you approve


def propose_entry(db: Session, cal: TradingCalendar, *, signal_id: uuid.UUID, symbol: str, strategy_id: str,
                  plan: dict[str, Any], stop: float, target: float | None,
                  zone: tuple[float, float]) -> Approval | None:
    """After the close, for a LIVE_ELIGIBLE/LIVE strategy's signal in ASSISTED mode: preview the live Risk Engine
    decision (not persisted, not executable) and queue a card if nothing but live-quote checks fails."""
    from app.live import reconcile
    from app.live import state as live_state
    from app.risk import config as rcfg
    from app.risk.engine import evaluate

    try:
        req = enrich(db, symbol, "BUY_TO_OPEN_LONG", plan["limit"], stop, target, "ASSISTED", strategy_id,
                     market_open=False, pre_open_allowed=True, entry_zone=zone,
                     held_tokens=[p.instrument_token for p in db.scalars(select(LivePosition))])
    except UnknownSymbol:
        return None
    _, cfg = rcfg.active(db)
    pf = live_state.build(db, cfg, None, None,
                          reconcile.is_clean(db, get_settings().live_reconcile_max_age_minutes))
    dec = evaluate(req, pf, cfg)
    blocking = [r for r in dec.rules if not r.passed and r.id not in PREVIEW_SKIP]
    if blocking:
        return None
    qty = (dec.sizing or {}).get("uncapped_qty") if not dec.approved else dec.approved_qty
    card = {"plan": plan, "strategy_id": strategy_id, "preview_rules": [
        {"id": r.id, "name": r.name, "passed": r.passed, "applicable": r.applicable, "value": r.value,
         "limit": r.limit, "note": r.note} for r in dec.rules], "preview_sizing": dec.sizing,
        "est_cost_per_share": req.est_cost_per_share, "note": "spread and circuit band are checked with the live "
        "quote when you approve; the Risk Engine decides again at that moment"}
    return queue_entry(db, cal, signal_id=signal_id, token=req.instrument_token, symbol=req.symbol,
                       strategy_id=strategy_id, limit=plan["limit"], stop=stop, target=target, zone=zone, card=card,
                       qty_preview=int(str(qty)) if qty else None)
