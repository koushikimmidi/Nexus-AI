"""Scheduled market-data jobs run by the worker. Every Kite call goes through ``gateway_for`` (today's token) and every
historical pull is serialised by one lock so concurrent jobs can't exceed Kite's 3 req/s historical limit."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from typing import Any

from app.brokers.kite.gateway import KiteGateway, KiteSessionExpired
from app.brokers.kite.session import gateway_for, invalidate_active
from app.core.bus import EventEnvelope
from app.core.calendar import TradingCalendar
from app.core.clock import get_clock, to_ist
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.mode import current_mode
from app.db.models import BrokerSnapshot
from app.db.session import new_session
from app.market_data.backfill import backfill_many
from app.market_data.instruments import sync_instruments
from app.market_data.universe import index_tokens, members_on

log = get_logger("jobs.market")
_historical_lock = threading.Lock()


def _with_gateway(name: str) -> tuple[Any, KiteGateway] | None:
    db = new_session()
    gw = gateway_for(db, get_settings())
    if gw is None:
        log.info(f"{name}.skipped", reason="no Kite session")
        db.close()
        return None
    return db, gw


def _expired(db: Any) -> None:
    db.rollback()
    invalidate_active(db, "Kite rejected the access token", current_mode(db).value)
    db.commit()


def instrument_sync() -> None:
    got = _with_gateway("instrument_sync")
    if not got:
        return
    db, gw = got
    try:
        sync_instruments(db, gw, current_mode(db).value)
        db.commit()
    except KiteSessionExpired:
        _expired(db)
    finally:
        db.close()


def broker_snapshots() -> None:
    got = _with_gateway("broker_snapshots")
    if not got:
        return
    db, gw = got
    try:
        now = get_clock().now()
        for kind, fn in (("holdings", gw.holdings), ("positions", gw.positions), ("margins", gw.margins)):
            db.add(BrokerSnapshot(kind=kind, ts=now, payload=json.loads(json.dumps(fn(), default=str))))
        db.commit()
    except KiteSessionExpired:
        _expired(db)
    finally:
        db.close()


def _tokens_for_index(db: Any, index_name: str, on: Any) -> list[int]:
    return [t for _, t in members_on(db, index_name, on)]


def run_backfill(
    index_name: str, interval: str, years: float, reason: str, extra_index_symbols: bool = False,
    incremental: bool = True,
) -> None:
    got = _with_gateway("backfill")
    if not got:
        return
    db, gw = got
    try:
        now = get_clock().now()
        tokens = _tokens_for_index(db, index_name, to_ist(now).date())
        if extra_index_symbols:
            s = get_settings()
            tokens += list(index_tokens(db, [*s.stream_extra_symbols, *s.sector_indices]).values())
        if not tokens:
            log.warning("backfill.no_universe", index=index_name)
            return
        start = now - timedelta(days=int(365.25 * years))
        with _historical_lock:
            log.info("backfill.start", index=index_name, interval=interval, instruments=len(tokens), reason=reason)
            res = backfill_many(db, gw, sorted(set(tokens)), interval, start, now, reason, incremental=incremental)
        failed = [r for r in res if r.status == "failed"]
        log.info("backfill.done", index=index_name, interval=interval, rows=sum(r.rows for r in res),
                 failed=len(failed))
    except KiteSessionExpired:
        _expired(db)
    finally:
        db.close()


def post_market_backfill(cal: TradingCalendar) -> None:
    today = to_ist(get_clock().now()).date()
    if not cal.covers(today):
        log.warning("post_market.skipped", reason=f"no verified NSE calendar for {today.year}")
        return
    if not cal.is_trading_day(today):
        return
    s = get_settings()
    run_backfill(s.stream_index, "day", s.backfill_daily_years, "post_market", extra_index_symbols=True)
    run_backfill(s.backfill_intraday_index, s.backfill_intraday_interval, s.backfill_intraday_years, "post_market",
                 extra_index_symbols=True)
    # Replace live-built minute bars for the last week with Kite's official historical minute bars.
    run_backfill(s.stream_index, "minute", 0.02, "post_market_minute_replace", extra_index_symbols=True,
                 incremental=False)


def gap_backfill(gap_from: datetime, gap_to: datetime) -> None:
    got = _with_gateway("gap_backfill")
    if not got:
        return
    db, gw = got
    try:
        s = get_settings()
        tokens = _tokens_for_index(db, s.stream_index, to_ist(gap_to).date())
        tokens += list(index_tokens(db, s.stream_extra_symbols).values())
        with _historical_lock:
            res = backfill_many(db, gw, sorted(set(tokens)), "minute", gap_from - timedelta(minutes=1), gap_to,
                                "ws_gap", incremental=False)
        log.info("gap_backfill.done", gap_from=gap_from.isoformat(), gap_to=gap_to.isoformat(),
                 rows=sum(r.rows for r in res))
    except KiteSessionExpired:
        _expired(db)
    finally:
        db.close()


def handle_system_event(env: EventEnvelope) -> None:
    if env.type == "ws_gap":
        gap_backfill(datetime.fromisoformat(env.payload["from"]), datetime.fromisoformat(env.payload["to"]))
    elif env.type == "dq_requested":
        from app.core.calendar import TradingCalendar
        from app.data_quality.jobs import run_breadth, run_dq

        run_dq(TradingCalendar.load_dir(get_settings().calendar_dir))
        run_breadth(days=int(env.payload.get("breadth_days", 30)))
    elif env.type == "macro_refresh":
        from app.macro.jobs import backfill_macro_contracts, refresh_fred

        refresh_fred()
        backfill_macro_contracts()
    elif env.type == "backtest_requested":
        import uuid

        from app.backtesting.service import execute

        with new_session() as db:
            execute(db, uuid.UUID(str(env.payload["id"])), env.payload.get("wf_grid"))
    elif env.type == "analytics_rebuild":
        from app.technical.jobs import rebuild_history

        rebuild_history(float(env.payload.get("years", 3)))
    elif env.type == "backfill_requested":
        p = env.payload
        run_backfill(str(p["index_name"]), str(p["interval"]), float(p["years"]), "manual",
                     extra_index_symbols=True)
