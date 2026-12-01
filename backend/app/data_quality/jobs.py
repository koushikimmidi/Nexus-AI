"""Worker jobs for data quality and breadth (post-market, trading days)."""

from __future__ import annotations

from datetime import timedelta

from app.core.calendar import TradingCalendar
from app.core.clock import get_clock, to_ist
from app.core.config import get_settings
from app.core.logging import get_logger
from app.data_quality.runner import run_daily_checks
from app.db.session import new_session
from app.market_data import breadth
from app.market_data.universe import index_tokens, members_on

log = get_logger("jobs.dq")


def run_dq(cal: TradingCalendar) -> None:
    s = get_settings()
    today = to_ist(get_clock().now()).date()
    with new_session() as db:
        tokens = [t for _, t in members_on(db, s.stream_index, today)]
        tokens += list(index_tokens(db, s.stream_extra_symbols).values())
        intraday = {t for _, t in members_on(db, s.backfill_intraday_index, today)}
        if not tokens:
            log.info("dq.skipped", reason=f"no {s.stream_index} constituents imported")
            return
        # Cross-check only where intraday history exists.
        run_daily_checks(db, cal, sorted(set(tokens) - intraday), scope=f"{s.stream_index}:daily")
        if intraday:
            run_daily_checks(db, cal, sorted(intraday), scope=f"{s.backfill_intraday_index}:daily+intraday",
                             intraday_interval=s.backfill_intraday_interval)
        db.commit()


def run_breadth(days: int = 30) -> None:
    s = get_settings()
    today = to_ist(get_clock().now()).date()
    with new_session() as db:
        n = breadth.run(db, s.stream_index, today - timedelta(days=days), today)
        db.commit()
    log.info("breadth.done", universe=s.stream_index, rows=n)


def post_market_quality(cal: TradingCalendar) -> None:
    today = to_ist(get_clock().now()).date()
    if cal.covers(today) and not cal.is_trading_day(today):
        return
    run_dq(cal)
    run_breadth()
