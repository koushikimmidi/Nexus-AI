"""Build the Risk Engine's PortfolioState from the paper account (equity, P&L windows, positions, streaks, counters)."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers.paper import equity, positions
from app.core.clock import get_clock, to_ist
from app.db.models import EquitySnapshot, IndexConstituent, JournalEntry, PaperAccount
from app.execution import killswitch
from app.execution.engine import RateLimiter
from app.portfolio.exposure import latest_betas
from app.risk.engine import Holding, PortfolioState


def _equity_before(db: Session, acct: PaperAccount, d: date) -> float:
    snap = db.scalar(select(EquitySnapshot.equity).where(EquitySnapshot.account_id == acct.id, EquitySnapshot.date < d)
                     .order_by(EquitySnapshot.date.desc()).limit(1))
    return float(snap) if snap is not None else acct.starting_capital


def losing_streaks(db: Session, acct: PaperAccount) -> dict[str, int]:
    out: dict[str, int] = {}
    done: set[str] = set()
    for j in db.scalars(select(JournalEntry).where(JournalEntry.account_id == acct.id)
                        .order_by(JournalEntry.closed_at.desc()).limit(500)):
        sid = j.strategy_id or ""
        if sid in done:
            continue
        if j.net_pnl <= 0:
            out[sid] = out.get(sid, 0) + 1
        else:
            done.add(sid)
    return out


def build(db: Session, acct: PaperAccount, limiter: RateLimiter | None) -> PortfolioState:
    now = get_clock().now()
    today = to_ist(now).date()
    eq, _ = equity(db, acct)
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    holdings = []
    for p in positions(db, acct.id):
        price = p.last_price or p.avg_price
        sector = db.scalar(select(IndexConstituent.industry).where(
            IndexConstituent.instrument_token == p.instrument_token).limit(1))
        holdings.append(Holding(instrument_token=p.instrument_token, qty=p.qty, price=price, stop=p.stop,
                                sector=sector, unrealized_pnl=(price - p.avg_price) * p.qty,
                                betas=latest_betas(db, p.instrument_token)))
    s, m, d = limiter.counts(now) if limiter else (0, 0, 0)
    return PortfolioState(
        capital=max(eq, 1.0), available_cash=max(acct.cash, 0.0), equity_peak=max(acct.equity_peak, eq, 1.0),
        day_pnl=eq - _equity_before(db, acct, today), week_pnl=eq - _equity_before(db, acct, week_start),
        month_pnl=eq - _equity_before(db, acct, month_start), positions=holdings,
        consecutive_losses=losing_streaks(db, acct), orders_last_second=s, orders_last_minute=m, orders_today=d,
        kill_switch_engaged=killswitch.is_engaged(db),
    )
