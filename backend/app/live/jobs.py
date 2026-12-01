"""Worker jobs for assisted live execution (Phase 15).

* ``cycle`` (every minute in market hours): order-book sync, fills → positions, GTT follow-up and protection,
  authorised exits, approval expiry, live loss guard. Runs whenever there is live activity (positions, open orders,
  pending approvals) or the mode is ASSISTED — positions keep being managed after a downgrade to PAPER.
* ``reconcile_job`` (every 5 minutes while a Kite session exists): see ``app.live.reconcile``.
* ``end_of_day`` (16:05 IST): bars held, scheduled exits → approval queue, trailing stops (risk-approved, never
  widened) → GTT update, live equity snapshot.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from redis import Redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers.kite import session as ks
from app.brokers.kite.gateway import KiteGateway, KiteSessionExpired
from app.brokers.kite.orders import KiteOrders
from app.brokers.zerodha import ZerodhaBroker
from app.core.calendar import TradingCalendar
from app.core.clock import get_clock, to_ist
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.mode import Mode, current_mode
from app.db.models import Approval, LivePosition, OrderIntent
from app.db.session import new_session
from app.execution.engine import ENTRY_ACTIONS
from app.notifications import alerts
from app.risk.charges import latest_schedule

log = get_logger("jobs.live")
OPEN = ("CREATED", "UNKNOWN", "OPEN", "PARTIAL")


def broker_for(db: Session) -> tuple[ZerodhaBroker, KiteGateway] | None:
    s = get_settings()
    if not s.kite_configured:
        return None
    gw = ks.gateway_for(db, s)
    if gw is None:
        return None
    return ZerodhaBroker(KiteOrders(gw), latest_schedule(s.charges_dir)), gw


def has_activity(db: Session) -> bool:
    return (db.scalar(select(LivePosition.instrument_token).limit(1)) is not None
            or db.scalar(select(OrderIntent.intent_id).where(OrderIntent.broker == "ZERODHA",
                                                             OrderIntent.state.in_(OPEN)).limit(1)) is not None
            or db.scalar(select(Approval.id).where(Approval.status == "pending").limit(1)) is not None)


def on_kill_switch(db: Session, reason: str, flatten: bool) -> int:
    """Kill switch, live side: expire entry approvals, cancel open live entry orders at Zerodha, optionally flatten."""
    from app.live import approvals

    approvals.expire_all_entries(db, reason)
    from app.db.models import LiveAcknowledgement

    db.add(LiveAcknowledgement(ts=get_clock().now(), kind="auto_disarm",  # AUTO stays off for the rest of the day
                               value=to_ist(get_clock().now()).date().isoformat(), actor="system:kill_switch"))
    entries = list(db.scalars(select(OrderIntent).where(OrderIntent.broker == "ZERODHA", OrderIntent.state.in_(
        ("OPEN", "PARTIAL")), OrderIntent.action.in_(tuple(ENTRY_ACTIONS)))))
    if flatten:
        for p in db.scalars(select(LivePosition)):
            p.pending_exit = "kill_switch_flatten"
    if not entries:
        return 0
    ctx = broker_for(db)
    for it in entries:
        if ctx is None:
            alerts.enqueue(db, "risk_breach", f"Kill switch: could not reach Zerodha to cancel live order {it.symbol} "
                           f"({it.broker_order_id}). Cancel it in Kite now.", priority="high",
                           dedup_key=f"kscancel:{it.intent_id}")
        else:
            ctx[0].cancel(db, it, reason)
    return len(entries)


def desk_for(db: Session) -> Any:
    from app.live.desk import LiveDesk

    ctx = broker_for(db)
    if ctx is None:
        return None
    return LiveDesk(db, Redis.from_url(get_settings().redis_url), ctx[0], ctx[1])


def cycle(cal: TradingCalendar) -> dict[str, Any] | None:
    from app.live import approvals, guard
    from app.risk import config as rcfg

    now = get_clock().now()
    if cal.covers(to_ist(now).date()) and not cal.is_market_open(now):
        return None
    with new_session() as db:
        if current_mode(db) not in (Mode.ASSISTED, Mode.AUTO) and not has_activity(db):
            return None
        desk = desk_for(db)
        if desk is None:
            if has_activity(db):
                alerts.enqueue(db, "risk_breach", "Live positions/orders exist but there is no Kite session: log in "
                               "to Zerodha (Settings) so NEXUS can manage them. GTT protection stays at Zerodha.",
                               priority="high", dedup_key="live:nosession", window_minutes=120)
                db.commit()
            return None
        try:
            out: dict[str, Any] = desk.run_cycle()
            from app.live import auto

            out["auto"] = auto.run(db, desk, cal)  # Phase 16: no-op unless AUTO mode and armed today
            pending = list(db.scalars(select(Approval.symbol).where(Approval.status == "pending")))
            approvals.expire_due(db, desk.prices(sorted(set(pending))))
            _, cfg = rcfg.active(db)
            out["guard"] = guard.enforce(db, desk.portfolio(), cfg, desk.broker)
        except KiteSessionExpired:
            ks.invalidate_active(db, "Kite rejected the access token (live cycle)", current_mode(db).value)
            alerts.enqueue(db, "risk_breach", "Kite session expired during live trading: log in again. GTT "
                           "protection stays at Zerodha.", priority="high", dedup_key="live:expired",
                           window_minutes=120)
            db.commit()
            return None
        db.commit()
    if out.get("fills") or out.get("guard") or out.get("auto"):
        log.info("live.cycle", **{k: v for k, v in out.items() if v})
    return out


def reconcile_job() -> None:
    from app.live import reconcile

    with new_session() as db:
        ctx = broker_for(db)
        if ctx is None:
            return
        try:
            run = reconcile.run(db, ctx[0], ctx[1])
        except KiteSessionExpired:
            ks.invalidate_active(db, "Kite rejected the access token (reconciliation)", current_mode(db).value)
            db.commit()
            return
        except Exception as exc:  # never let a broker hiccup look like a clean run
            log.warning("live.reconcile_failed", error=str(exc))
            return
        db.commit()
    if not run.ok:
        log.warning("live.reconcile_issues", n=len(run.issues))


def manage_positions(db: Session, desk: Any, cal: TradingCalendar) -> dict[str, int]:
    """Close-of-day management of live positions: strategy exit / time stop → exit approval; trailing → GTT."""
    from app.backtesting.service import current_state  # noqa: F401  (registry side effects)
    from app.live import approvals
    from app.risk import service as risk_service
    from app.risk.engine import OrderRequest
    from app.strategies.base import PositionView
    from app.strategies.registry import get
    from app.technical.runner import load_bars

    day = to_ist(get_clock().now()).date()
    out = {"exit_approvals": 0, "trailed": 0}
    for pos in list(db.scalars(select(LivePosition))):
        bars = load_bars(db, pos.instrument_token, day - timedelta(days=500), day)
        if bars is None or bars.dates[-1] != day:
            continue
        pos.bars_held += 1
        pos.last_price = float(bars.close[-1])
        if not pos.strategy_id or pos.pending_exit:
            continue
        try:
            strat = get(pos.strategy_id)()
        except KeyError:
            continue
        x = strat.prepare(bars)
        i = len(bars) - 1
        view = PositionView(i - pos.bars_held, pos.avg_price, pos.stop or 0.0, pos.target,
                            pos.avg_price - (pos.initial_stop or pos.avg_price), pos.bars_held,
                            max(pos.high_watermark or pos.avg_price, pos.avg_price))
        reason = strat.exit(x, i, bars, view)
        if reason is None and pos.bars_held >= strat.time_stop:
            reason = "time_stop"
        if reason:
            if approvals.queue_exit(db, cal, pos, reason) is not None:
                out["exit_approvals"] += 1
            continue
        new_stop = strat.trail(x, i, bars, view)
        if new_stop is not None and (pos.stop is None or new_stop > pos.stop) and new_stop < bars.close[-1]:
            req = OrderRequest(instrument_token=pos.instrument_token, symbol=pos.symbol, action="TRAIL_STOP",
                               mode="ASSISTED", entry=float(bars.close[-1]), new_stop=round(new_stop, 2),
                               strategy_id=pos.strategy_id, market_open=False, pre_open_allowed=True)
            if risk_service.decide(db, req, desk.portfolio(), "live")["approved"]:
                pos.stop = round(new_stop, 2)
                desk.ensure_protection(pos)
                out["trailed"] += 1
    return out


def end_of_day(cal: TradingCalendar) -> None:
    from app.live import state as live_state
    from app.risk import config as rcfg

    today = to_ist(get_clock().now()).date()
    if cal.covers(today) and not cal.is_trading_day(today):
        return
    with new_session() as db:
        if not has_activity(db) and current_mode(db) is not Mode.ASSISTED:
            _, cfg = rcfg.active(db)
            live_state.snapshot(db, cfg)
            db.commit()
            return
        desk = desk_for(db)
        out: dict[str, Any] = {}
        if desk is not None:
            try:
                out = desk.run_cycle()
                out |= manage_positions(db, desk, cal)
            except KiteSessionExpired:
                ks.invalidate_active(db, "Kite rejected the access token (live EOD)", current_mode(db).value)
        _, cfg = rcfg.active(db)
        live_state.snapshot(db, cfg)
        db.commit()
    log.info("live.end_of_day", **out)
