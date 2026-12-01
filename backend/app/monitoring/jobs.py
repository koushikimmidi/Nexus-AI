"""Worker jobs for the paper desk and alerts."""

from __future__ import annotations

from redis import Redis

from app.core.calendar import TradingCalendar
from app.core.clock import get_clock, to_ist
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import new_session
from app.notifications import alerts

log = get_logger("jobs.desk")


def _trading_day(cal: TradingCalendar) -> bool:
    today = to_ist(get_clock().now()).date()
    return not cal.covers(today) or cal.is_trading_day(today)  # unknown calendar → weekdays (scheduler restricts)


def intraday(cal: TradingCalendar) -> None:
    from app.monitoring.desk import Desk

    if not _trading_day(cal):
        return
    with new_session() as db:
        n = Desk(db, Redis.from_url(get_settings().redis_url)).run_intraday()
    if n:
        log.info("desk.intraday", bars=n)


def end_of_day(cal: TradingCalendar) -> None:
    from app.decision.signals import run_signals
    from app.monitoring.desk import Desk

    if not _trading_day(cal):
        return
    today = to_ist(get_clock().now()).date()
    with new_session() as db:
        desk = Desk(db, Redis.from_url(get_settings().redis_url))
        desk.end_of_day(today)
        out = run_signals(desk, today)
        db.commit()
    log.info("signals.done", day=today.isoformat(), **out)


def telegram_send() -> None:
    client, chat = alerts.client_from_settings()
    with new_session() as db:
        alerts.send_pending(db, client, chat)
        db.commit()


def telegram_poll() -> None:
    client, chat = alerts.client_from_settings()
    if client is None or not chat:
        return
    with new_session() as db:
        try:
            handled = alerts.poll_commands(db, client, chat, Redis.from_url(get_settings().redis_url))
        except Exception as exc:  # network/API errors must never stop the scheduler
            log.warning("telegram.poll_failed", error=type(exc).__name__)
            return
        db.commit()
    if handled:
        log.info("telegram.commands", handled=handled)
