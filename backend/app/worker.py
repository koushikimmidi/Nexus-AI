"""Worker process: the orchestrator's scheduler (APScheduler, ADR-0002).

Phase 1 jobs: heartbeat (Redis key read by the health check), periodic health snapshot into ``system_health``,
and calendar sync at startup. Market-hour jobs added in later phases must check the trading calendar first.
"""

from __future__ import annotations

import signal
import sys
from types import FrameType

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from redis import Redis

from app.api.system import WORKER_HEARTBEAT_KEY
from app.core.bus import EventBus
from app.core.calendar import TradingCalendar
from app.core.clock import get_clock, to_ist
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.data_quality import jobs as dq_jobs
from app.db.calendar_sync import sync_calendar
from app.db.models import SystemHealth
from app.db.session import new_session
from app.events import jobs as event_jobs
from app.learning import jobs as learning_jobs
from app.macro import jobs as macro_jobs
from app.market_data import jobs as market_jobs
from app.monitoring import jobs as desk_jobs
from app.news import jobs as news_jobs
from app.research import jobs as research_jobs
from app.technical import jobs as tech_jobs

log = get_logger("worker")


def heartbeat(r: Redis, ttl: int) -> None:
    r.set(WORKER_HEARTBEAT_KEY, get_clock().now().isoformat(), ex=ttl)


def snapshot_health(r: Redis, cal: TradingCalendar) -> None:
    now = get_clock().now()
    today = to_ist(now).date()
    with new_session() as db:
        db.add(SystemHealth(component="worker", ts=now, status="ok", details=None))
        db.add(SystemHealth(
            component="trading_calendar", ts=now,
            status="ok" if cal.covers(today) else "down",
            details={"years_loaded": cal.years},
        ))
        db.commit()
    r.ping()


def main() -> int:
    s = get_settings()
    configure_logging(s.log_level, s.log_json)
    r = Redis.from_url(s.redis_url)
    bus = EventBus(r, producer="worker")
    cal = TradingCalendar.load_dir(s.calendar_dir)

    with new_session() as db:
        days = sync_calendar(db, s.calendar_dir)
        db.commit()
    log.info("worker.calendar_synced", days=days, years=cal.years)
    from app.backtesting.service import sync_registry

    with new_session() as db:
        added = sync_registry(db)
        db.commit()
    log.info("worker.strategies_synced", new_versions=added)
    if not cal.covers(to_ist(get_clock().now()).date()):
        log.warning("worker.calendar_missing_current_year", hint="add config/calendar/nse_<year>.yaml")

    sched = BlockingScheduler(timezone="UTC")
    hb = s.worker_heartbeat_seconds
    sched.add_job(heartbeat, "interval", seconds=hb, args=[r, hb * 4], id="heartbeat", next_run_time=get_clock().now())
    sched.add_job(snapshot_health, "interval", minutes=5, args=[r, cal], id="health_snapshot",
                  next_run_time=get_clock().now())

    ist = "Asia/Kolkata"
    common = {"max_instances": 1, "coalesce": True, "misfire_grace_time": 600}
    sched.add_job(market_jobs.instrument_sync, CronTrigger(hour=8, minute=0, timezone=ist), id="instrument_sync",
                  **common)
    sched.add_job(market_jobs.post_market_backfill, CronTrigger(day_of_week="mon-fri", hour=16, minute=15,
                  timezone=ist), args=[cal], id="post_market_backfill", **common)
    sched.add_job(market_jobs.broker_snapshots, CronTrigger(day_of_week="mon-fri", hour="9-15", minute="*/15",
                  timezone=ist), id="broker_snapshots", **common)

    sched.add_job(dq_jobs.post_market_quality, CronTrigger(day_of_week="mon-fri", hour=16, minute=50,
                  timezone=ist), args=[cal], id="post_market_quality", **common)
    sched.add_job(tech_jobs.post_market_analytics, CronTrigger(day_of_week="mon-fri", hour=17, minute=5,
                  timezone=ist), args=[cal], id="post_market_analytics", **common)
    sched.add_job(macro_jobs.refresh_fred, CronTrigger(hour=7, minute=0, timezone=ist), id="fred_refresh",
                  next_run_time=get_clock().now(), **common)
    sched.add_job(macro_jobs.backfill_macro_contracts, CronTrigger(day_of_week="mon-sat", hour=7, minute=30,
                  timezone=ist), id="macro_contracts", **common)

    sched.add_job(desk_jobs.intraday, CronTrigger(day_of_week="mon-fri", hour="9-15", minute="*", timezone=ist),
                  args=[cal], id="paper_intraday", **common)
    sched.add_job(desk_jobs.end_of_day, CronTrigger(day_of_week="mon-fri", hour=16, minute=45, timezone=ist),
                  args=[cal], id="paper_eod", **common)
    sched.add_job(desk_jobs.telegram_send, "interval", seconds=5, id="telegram_send", **common)
    sched.add_job(desk_jobs.telegram_poll, "interval", seconds=5, id="telegram_poll", **common)

    if s.news_fetch_enabled:
        sched.add_job(news_jobs.fetch_all, "interval", minutes=15, id="news_fetch", next_run_time=get_clock().now(),
                      **common)
    if s.llm_configured:
        sched.add_job(news_jobs.classify_pending, "interval", minutes=5, id="news_classify", **common)

    sched.add_job(event_jobs.nightly, CronTrigger(day_of_week="mon-fri", hour=17, minute=40, timezone=ist),
                  id="graph_sensitivities", **common)
    sched.add_job(event_jobs.weekly_studies, CronTrigger(day_of_week="sat", hour=9, minute=0, timezone=ist),
                  id="event_studies", **common)
    sched.add_job(event_jobs.refresh_impacts, "interval", minutes=15, id="event_impacts", **common)
    sched.add_job(learning_jobs.scheduled, CronTrigger(day_of_week="mon-fri", hour=18, minute=40, timezone=ist),
                  args=[cal], id="learning", **common)
    sched.add_job(research_jobs.scheduled, CronTrigger(day_of_week="mon-fri", hour=8, minute=30, timezone=ist),
                  args=["pre_market", cal], id="research_pre_market", **common)
    sched.add_job(research_jobs.scheduled, CronTrigger(day_of_week="mon-fri", hour=18, minute=15, timezone=ist),
                  args=["post_market", cal], id="research_post_market", **common)
    sched.add_job(research_jobs.scheduled, CronTrigger(day_of_week="sat", hour=10, minute=30, timezone=ist),
                  args=["weekly", None], id="research_weekly", **common)

    def consume_system_events() -> None:
        bus.consume("system", "worker", "worker-1", market_jobs.handle_system_event, count=5, block_ms=2000)

    sched.add_job(consume_system_events, "interval", seconds=5, id="system_events", **common)

    def health_watchdog() -> None:
        from app.monitoring import watchdog

        with new_session() as db:
            for text in watchdog.run(db, r, cal, s):
                log.warning("watchdog.alert", text=text.splitlines()[0])

    sched.add_job(health_watchdog, "interval", minutes=2, id="health_watchdog", **common)

    from app.live import jobs as live_jobs  # Phase 15: assisted live execution (idle unless ASSISTED or live activity)

    sched.add_job(live_jobs.cycle, CronTrigger(day_of_week="mon-fri", hour="9-15", minute="*", timezone=ist),
                  args=[cal], id="live_cycle", **common)
    sched.add_job(live_jobs.reconcile_job, "interval", minutes=5, id="live_reconcile",
                  next_run_time=get_clock().now(), **common)
    sched.add_job(live_jobs.end_of_day, CronTrigger(day_of_week="mon-fri", hour=16, minute=5, timezone=ist),
                  args=[cal], id="live_eod", **common)

    def _stop(signum: int, _frame: FrameType | None) -> None:
        log.info("worker.stopping", signal=signum)
        sched.shutdown(wait=False)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    bus.publish("system", "worker_started", {"years_loaded": cal.years})
    log.info("worker.start", heartbeat_seconds=hb)
    sched.start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
