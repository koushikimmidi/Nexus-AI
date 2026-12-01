"""Worker jobs for macro data: FRED series and front-month MCX/CDS futures bars."""

from __future__ import annotations

from datetime import timedelta

from app.brokers.kite.gateway import KiteSessionExpired
from app.brokers.kite.session import gateway_for, invalidate_active
from app.core.clock import get_clock, to_ist
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.mode import current_mode
from app.db.session import new_session
from app.macro.fred import FredClient, load_series_config
from app.macro.store import refresh_series
from app.market_data import candles as cdl
from app.market_data.backfill import backfill_instrument
from app.market_data.contracts import front_month
from app.market_data.jobs import _historical_lock

log = get_logger("jobs.macro")


def refresh_fred() -> None:
    s = get_settings()
    if not s.fred_configured:
        log.info("fred.skipped", reason="NEXUS_FRED_API_KEY not set")
        return
    client = FredClient(s.fred_api_key.get_secret_value())
    total = 0
    with new_session() as db:
        for cfg in load_series_config(s.fred_series_file):
            total += refresh_series(db, client, cfg)
            db.commit()
    log.info("fred.refreshed", observations=total)


def backfill_macro_contracts(days: int = 60) -> None:
    s = get_settings()
    now = get_clock().now()
    with new_session() as db:
        gw = gateway_for(db, s)
        if gw is None:
            log.info("macro_contracts.skipped", reason="no Kite session")
            return
        today = to_ist(now).date()
        try:
            with _historical_lock:
                for exchange, name in s.macro_contracts:
                    fc = front_month(db, exchange, name, today)
                    if fc is None:
                        log.warning("macro_contracts.not_found", exchange=exchange, name=name)
                        continue
                    backfill_instrument(db, gw, fc.instrument_token, "day", now - timedelta(days=days), now,
                                        "macro_contract", daily_final=cdl.DAILY_FINAL_BY_EXCHANGE[exchange])
        except KiteSessionExpired:
            db.rollback()
            invalidate_active(db, "Kite rejected the access token", current_mode(db).value)
            db.commit()
