"""Post-market analytics: technical snapshots, sector metrics, regime. Plus a history rebuild."""

from __future__ import annotations

from datetime import date, timedelta

from app.core.calendar import TradingCalendar
from app.core.clock import get_clock, to_ist
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import new_session
from app.fundamentals import service as fundamentals
from app.fundamentals.jobs import universe_tokens
from app.macro import regime
from app.market_data import breadth
from app.market_data.universe import index_tokens, members_on
from app.portfolio.exposure import compute_betas
from app.sectors import metrics as sectors
from app.technical import runner as tech

log = get_logger("jobs.analytics")


def run_analytics(day: date, history_days: int = 30) -> dict[str, int]:
    s = get_settings()
    with new_session() as db:
        toks = [t for _, t in members_on(db, s.stream_index, day)]
        toks += list(index_tokens(db, [*s.stream_extra_symbols, *s.sector_indices]).values())
        n_tech = tech.run(db, sorted(set(toks)), day)
        sec = sectors.run(db, s.sector_indices, s.stream_index, day - timedelta(days=history_days), day)
        n_reg = regime.run(db, day - timedelta(days=history_days), day, s.stream_index)
        n_beta = compute_betas(db, sorted(set(toks)), day)
        db.commit()
        n_fund = fundamentals.run(db, universe_tokens(db, day), day)
        db.commit()
    out = {"technical": n_tech, "regime_days": n_reg, "betas": n_beta, "fundamentals": n_fund, **sec}
    log.info("analytics.done", day=day.isoformat(), **out)
    return out


def post_market_analytics(cal: TradingCalendar) -> None:
    today = to_ist(get_clock().now()).date()
    if cal.covers(today) and not cal.is_trading_day(today):
        return
    run_analytics(today)


def rebuild_history(years: float) -> None:
    """Recompute breadth, sector metrics and regime over the past ``years`` (snapshots are only for the latest day)."""
    s = get_settings()
    end = to_ist(get_clock().now()).date()
    start = end - timedelta(days=int(365.25 * years))
    with new_session() as db:
        nb = breadth.run(db, s.stream_index, start, end)
        db.commit()
        sec = sectors.run(db, s.sector_indices, s.stream_index, start, end)
        db.commit()
        nr = regime.run(db, start, end, s.stream_index)
        db.commit()
    log.info("analytics.rebuilt", years=years, breadth_days=nb, regime_days=nr, **sec)
    run_analytics(end)
