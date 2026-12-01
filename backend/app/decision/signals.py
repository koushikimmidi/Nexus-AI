"""Deterministic signal runner for paper trading (Phase 7 slice of the Trade Decision Engine, spec §23).

After the close: for every strategy whose state permits PAPER (OOS_VALIDATED or later), evaluate the entry rule on
the day's closed bar for each universe member → TradePlan → Risk Engine → signed decision → Execution → a LIMIT day
order for the next session (limit = close + 1 ATR, the same gap rule as the backtester). With no validated strategy
nothing is proposed — "no trade" is the expected default.
"""

from __future__ import annotations

import math
import uuid
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.backtesting.service import current_state
from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models import OrderIntent, PaperPosition, Signal
from app.execution.engine import ExecutionRefused, submit
from app.indicators import core as ind
from app.market_data.universe import members_on
from app.notifications import alerts
from app.portfolio import paper_state
from app.portfolio.context import UnknownSymbol, enrich
from app.risk import service as risk_service
from app.risk.engine import LIVE_STATES, PAPER_STATES, OrderRequest
from app.strategies.base import PositionView
from app.strategies.registry import all_strategies, get
from app.technical.runner import load_bars

if TYPE_CHECKING:
    from app.monitoring.desk import Desk

log = get_logger("signals")


def run_signals(desk: Desk, day: date) -> dict[str, int]:
    from app.monitoring.desk import next_session

    db = desk.db
    s = get_settings()
    eligible = {sid: cls for sid, cls in all_strategies().items()
                if current_state(db, sid, cls.spec.version) in PAPER_STATES}
    out = {"strategies": len(eligible), "signals": 0, "approved": 0, "rejected": 0, "ordered": 0}
    if not eligible:
        return out
    live_cal = _live_calendar(db)
    busy = {p.instrument_token for p in db.scalars(select(PaperPosition))}
    busy |= set(db.scalars(select(OrderIntent.instrument_token).where(OrderIntent.state.in_(("OPEN", "PARTIAL")))))
    valid_for = next_session(day)
    for tok_sym, tok in members_on(db, s.stream_index, day):
        if tok in busy:
            continue
        bars = load_bars(db, tok, day - timedelta(days=500), day)
        if bars is None or bars.dates[-1] != day:
            continue
        i = len(bars) - 1
        for sid, cls in eligible.items():
            strat = cls()
            e = strat.entry(strat.prepare(bars), i, bars)
            if e is None:
                continue
            out["signals"] += 1
            atr = float(ind.atr(bars.high, bars.low, bars.close)[i])
            limit = round(float(bars.close[i]) + (atr if not math.isnan(atr) else 0.0), 2)
            plan = {"signal_close": float(bars.close[i]), "limit": limit, "stop": e.stop, "target": e.target,
                    "reason": e.reason, "valid_for": valid_for.isoformat()}
            sig_id = uuid.uuid4()
            res = db.execute(insert(Signal).values(
                signal_id=sig_id, created_at=get_clock().now(), signal_date=day, instrument_token=tok,
                symbol=tok_sym, action="BUY_TO_OPEN_LONG", strategy_id=sid, strategy_version=cls.spec.version,
                plan=plan, status="proposed", mode="PAPER",
            ).on_conflict_do_nothing(constraint="uq_signal_once").returning(Signal.signal_id))
            if res.first() is None:
                continue  # already processed today (idempotent re-run)
            if live_cal is not None and current_state(db, sid, cls.spec.version) in LIVE_STATES:
                from app.live import approvals as live_approvals  # ASSISTED: queue a live card (your approval)

                if live_approvals.propose_entry(db, live_cal, signal_id=sig_id, symbol=tok_sym, strategy_id=sid,
                                                plan=plan, stop=e.stop, target=e.target,
                                                zone=(e.stop, limit)) is not None:
                    out["live_cards"] = out.get("live_cards", 0) + 1
            try:
                req = enrich(db, tok_sym, "BUY_TO_OPEN_LONG", limit, e.stop, e.target, "PAPER", sid,
                             market_open=False, pre_open_allowed=True, entry_zone=(e.stop, limit))
            except UnknownSymbol:
                continue
            record = risk_service.decide(db, req, paper_state.build(db, desk.acct, desk.limiter), "paper")
            sig = db.get(Signal, sig_id)
            assert sig is not None
            sig.decision_id = uuid.UUID(record["decision_id"])
            if not record["approved"]:
                sig.status = "risk_rejected"
                out["rejected"] += 1
                continue
            out["approved"] += 1
            try:
                submit(db, desk.broker, desk.limiter, desk.key, record, desk.acct.id, valid_for, "LIMIT", limit,
                       signal_id=sig_id, reason=e.reason)
                sig.status = "ordered"
                out["ordered"] += 1
                busy.add(tok)
                alerts.trade_signal(db, req, record, sid, cls.spec.version, plan)
            except ExecutionRefused as exc:
                sig.status = "risk_rejected"
                log.warning("signals.execution_refused", symbol=tok_sym, error=str(exc))
            break  # one strategy per symbol per day
    return out


def _live_calendar(db: Any) -> Any:
    """The trading calendar when live cards should be queued (ASSISTED or AUTO mode), else None."""
    from app.core.calendar import CalendarUnavailable, TradingCalendar
    from app.core.mode import Mode, current_mode

    if current_mode(db) not in (Mode.ASSISTED, Mode.AUTO):
        return None
    try:
        return TradingCalendar.load_dir(get_settings().calendar_dir)
    except CalendarUnavailable:
        return None


def manage_positions(desk: Desk, day: date) -> dict[str, Any]:
    """Close-of-day position management: bars held, strategy exit rule, time stop, trailing (never widening)."""
    db = desk.db
    out = {"time_or_rule_exits": 0, "trailed": 0}
    for pos in list(db.scalars(select(PaperPosition).where(PaperPosition.account_id == desk.acct.id))):
        bars = load_bars(db, pos.instrument_token, day - timedelta(days=500), day)
        if bars is None or bars.dates[-1] != day:
            continue
        pos.bars_held += 1
        pos.last_price = float(bars.close[-1])
        if not pos.strategy_id:
            continue
        try:
            strat = get(pos.strategy_id)()
        except KeyError:
            continue
        x = strat.prepare(bars)
        i = len(bars) - 1
        view = PositionView(i - pos.bars_held, pos.avg_price, pos.stop or 0.0, pos.target,
                            pos.avg_price - (pos.initial_stop or pos.avg_price), pos.bars_held,
                            max(pos.high_watermark, pos.avg_price))
        reason = strat.exit(x, i, bars, view)
        if reason is None and pos.bars_held >= strat.time_stop:
            reason = "time_stop"
        if reason and not pos.pending_exit:
            pos.pending_exit = reason
            out["time_or_rule_exits"] += 1
            continue
        new_stop = strat.trail(x, i, bars, view)
        if new_stop is not None and (pos.stop is None or new_stop > pos.stop) and new_stop < bars.close[-1]:
            req = OrderRequest(instrument_token=pos.instrument_token, symbol=pos.symbol, action="TRAIL_STOP",
                               mode="PAPER", entry=float(bars.close[-1]), new_stop=round(new_stop, 2),
                               strategy_id=pos.strategy_id, market_open=False, pre_open_allowed=True)
            rec = risk_service.decide(db, req, paper_state.build(db, desk.acct, desk.limiter), "paper")
            if rec["approved"]:
                pos.stop = round(new_stop, 2)
                out["trailed"] += 1
    return out
