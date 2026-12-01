"""The Risk Engine's PortfolioState for LIVE trading.

NEXUS trades only its own slice of your Zerodha account: equity = live capital cap + realised P&L of NEXUS live trades
+ unrealised P&L of NEXUS live positions. Loss limits and the drawdown are measured on that equity (so your other
holdings never move them). Available cash is the smaller of that slice's free cash and Zerodha's available cash.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock, to_ist
from app.db.models import IndexConstituent, LiveEquitySnapshot, LivePosition, LiveTrade, OrderIntent
from app.execution import killswitch
from app.execution.engine import ENTRY_ACTIONS, RateLimiter
from app.portfolio.exposure import latest_betas
from app.risk.config import RiskConfig
from app.risk.engine import Holding, PortfolioState

BROKER = "ZERODHA"
OPEN_STATES = ("CREATED", "UNKNOWN", "OPEN", "PARTIAL")


def live_limiter(r: object) -> RateLimiter:
    return RateLimiter(r, prefix="nexus:live_orders")  # type: ignore[arg-type]


def equity(db: Session, cap: float) -> tuple[float, float, float]:
    """(equity, realised, unrealised) of the NEXUS live slice."""
    realized = float(db.scalar(select(func.coalesce(func.sum(LiveTrade.net_pnl), 0.0))) or 0.0)
    unreal = 0.0
    for p in db.scalars(select(LivePosition)):
        unreal += ((p.last_price or p.avg_price) - p.avg_price) * p.qty - (p.entry_charges or 0.0)
    return cap + realized + unreal, realized, unreal


def _baseline(db: Session, d: date, cap: float) -> float:
    snap = db.scalar(select(LiveEquitySnapshot).where(LiveEquitySnapshot.date < d)
                     .order_by(LiveEquitySnapshot.date.desc()).limit(1))
    return cap if snap is None else snap.equity + (cap - snap.cap)  # a cap change is not a profit or a loss


def streaks(db: Session) -> dict[str, int]:
    out: dict[str, int] = {}
    done: set[str] = set()
    for t in db.scalars(select(LiveTrade).order_by(LiveTrade.closed_at.desc()).limit(500)):
        sid = t.strategy_id or ""
        if sid in done:
            continue
        if t.net_pnl <= 0:
            out[sid] = out.get(sid, 0) + 1
        else:
            done.add(sid)
    return out


def entries_today(db: Session, now: datetime) -> int:
    start = datetime.combine(to_ist(now).date(), datetime.min.time(), IST)
    return int(db.scalar(select(func.count()).select_from(OrderIntent).where(
        OrderIntent.broker == BROKER, OrderIntent.action.in_(tuple(ENTRY_ACTIONS)),
        OrderIntent.created_at >= start, OrderIntent.state != "REJECTED")) or 0)


def build(db: Session, cfg: RiskConfig, broker_cash: float | None, limiter: RateLimiter | None,
          reconciled: bool, auto_armed: bool = False) -> PortfolioState:
    now = get_clock().now()
    today = to_ist(now).date()
    cap = cfg.live_capital_cap_inr or 1.0  # unset cap → X01 rejects every live entry anyway
    eq, _, _ = equity(db, cap)
    holdings: list[Holding] = []
    value = 0.0
    for p in db.scalars(select(LivePosition)):
        price = p.last_price or p.avg_price
        value += price * p.qty
        sector = db.scalar(select(IndexConstituent.industry).where(
            IndexConstituent.instrument_token == p.instrument_token).limit(1))
        holdings.append(Holding(instrument_token=p.instrument_token, qty=p.qty, price=price, stop=p.stop,
                                sector=sector, unrealized_pnl=(price - p.avg_price) * p.qty,
                                betas=latest_betas(db, p.instrument_token)))
    reserved = sum((it.qty - it.filled_qty) * (it.limit_price or 0.0) for it in db.scalars(select(OrderIntent).where(
        OrderIntent.broker == BROKER, OrderIntent.side == "BUY", OrderIntent.state.in_(OPEN_STATES))))
    free = eq - value - reserved
    if broker_cash is not None:
        free = min(free, broker_cash - reserved)
    peak = max([eq, cap, *[s.equity + (cap - s.cap) for s in db.scalars(select(LiveEquitySnapshot))]])
    s, m, d = limiter.counts(now) if limiter else (0, 0, 0)
    week_start = today - timedelta(days=today.weekday())
    return PortfolioState(
        capital=max(eq, 1.0), available_cash=max(free, 0.0), equity_peak=max(peak, 1.0),
        day_pnl=eq - _baseline(db, today, cap), week_pnl=eq - _baseline(db, week_start, cap),
        month_pnl=eq - _baseline(db, today.replace(day=1), cap), positions=holdings,
        consecutive_losses=streaks(db), orders_last_second=s, orders_last_minute=m, orders_today=d,
        kill_switch_engaged=killswitch.is_engaged(db), entries_today=entries_today(db, now), reconciled=reconciled,
        auto_armed=auto_armed,
    )


def snapshot(db: Session, cfg: RiskConfig) -> LiveEquitySnapshot | None:
    """End-of-day record of the live slice (upsert for today). Nothing to record before a cap is set."""
    if cfg.live_capital_cap_inr is None:
        return None
    cap = cfg.live_capital_cap_inr
    eq, realized, unreal = equity(db, cap)
    today = to_ist(get_clock().now()).date()
    row = db.get(LiveEquitySnapshot, today)
    if row is None:
        row = LiveEquitySnapshot(date=today, equity=eq, realized=realized, unrealized=unreal, cap=cap,
                                 taken_at=get_clock().now())
        db.add(row)
    else:
        row.equity, row.realized, row.unrealized, row.cap, row.taken_at = eq, realized, unreal, cap, get_clock().now()
    return row
