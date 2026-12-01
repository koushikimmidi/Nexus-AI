"""Scheduled research runs: pre-market (08:30), post-market (18:15) on trading days, weekly (Saturday 10:30) IST."""

from __future__ import annotations

from app.core.calendar import TradingCalendar
from app.core.clock import get_clock, to_ist
from app.core.logging import get_logger
from app.db.session import new_session
from app.research.run import run

log = get_logger("jobs.research")


def scheduled(kind: str, cal: TradingCalendar | None) -> None:
    today = to_ist(get_clock().now()).date()
    if cal is not None and cal.covers(today) and not cal.is_trading_day(today):
        return
    with new_session() as db:
        r = run(db, kind, triggered_by="scheduler")
    log.info("research.run", kind=kind, run_id=r.id, status=r.status, **(r.summary or {}))
