"""Candle normalisation, validation and storage.

Rules (spec §2.7, §13): timestamps stored as UTC bar **start**; only **closed** bars are stored from historical pulls
(a bar is usable only after its end time); obviously broken bars are rejected, counted and logged, never "fixed".
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import Table, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.clock import IST
from app.core.logging import get_logger
from app.db.models import candles_1d, candles_intraday

log = get_logger(__name__)

INTRADAY_MINUTES: dict[str, int] = {
    "minute": 1, "3minute": 3, "5minute": 5, "10minute": 10, "15minute": 15, "30minute": 30, "60minute": 60,
}
INTERVALS = (*INTRADAY_MINUTES, "day")
# When a DAILY bar is final, per exchange (session close; MCX evening session runs to ~23:30/23:55 IST).
# Conservative: a bar is never treated as closed early.
DAILY_BAR_FINAL_AT = time(15, 30)
DAILY_FINAL_BY_EXCHANGE: dict[str, time] = {"NSE": time(15, 30), "BSE": time(15, 30), "NFO": time(15, 30),
                                            "CDS": time(17, 0), "MCX": time(23, 59)}


@dataclass(frozen=True)
class Candle:
    ts: datetime  # bar start, UTC
    open: float
    high: float
    low: float
    close: float
    volume: int
    oi: int | None = None


def to_utc(value: datetime) -> datetime:
    """Kite returns IST-aware datetimes; a naive value is treated as IST (Kite's convention)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=IST)
    return value.astimezone(UTC)


def bar_end(ts_utc: datetime, interval: str, daily_final: time = DAILY_BAR_FINAL_AT) -> datetime:
    if interval == "day":
        d = ts_utc.astimezone(IST).date()
        return datetime.combine(d, daily_final, IST).astimezone(UTC)
    return ts_utc + timedelta(minutes=INTRADAY_MINUTES[interval])


def table_for(interval: str) -> Table:
    if interval not in INTERVALS:
        raise ValueError(f"unknown interval {interval!r}")
    return candles_1d if interval == "day" else candles_intraday


def validate(c: Candle) -> str | None:
    """Return a rejection reason or None."""
    if min(c.open, c.high, c.low, c.close) <= 0:
        return "non_positive_price"
    if c.high < max(c.open, c.close, c.low) or c.low > min(c.open, c.close, c.high):
        return "ohlc_inconsistent"
    if c.volume < 0:
        return "negative_volume"
    return None


def parse_kite_rows(rows: Iterable[Mapping[str, Any]]) -> list[Candle]:
    out = []
    for r in rows:
        out.append(Candle(
            ts=to_utc(r["date"]), open=float(r["open"]), high=float(r["high"]), low=float(r["low"]),
            close=float(r["close"]), volume=int(r.get("volume") or 0),
            oi=int(r["oi"]) if r.get("oi") is not None else None,
        ))
    return out


def closed_valid(
    candles: Iterable[Candle], interval: str, now: datetime, daily_final: time = DAILY_BAR_FINAL_AT
) -> tuple[list[Candle], dict[str, int]]:
    kept: list[Candle] = []
    dropped: dict[str, int] = {}
    for c in candles:
        if bar_end(c.ts, interval, daily_final) > now:
            dropped["not_closed"] = dropped.get("not_closed", 0) + 1
            continue
        reason = validate(c)
        if reason:
            dropped[reason] = dropped.get(reason, 0) + 1
            continue
        kept.append(c)
    return kept, dropped


def upsert(db: Session, instrument_token: int, interval: str, candles: list[Candle], source: str) -> int:
    if not candles:
        return 0
    table = table_for(interval)
    rows = []
    for c in candles:
        row: dict[str, Any] = {
            "instrument_token": instrument_token, "ts": c.ts, "open": c.open, "high": c.high, "low": c.low,
            "close": c.close, "volume": c.volume, "oi": c.oi, "source": source,
        }
        if table is candles_intraday:
            row["interval"] = interval
        rows.append(row)
    stmt = insert(table).values(rows)
    keys = ["instrument_token", "ts"] + (["interval"] if table is candles_intraday else [])
    cols = ("open", "high", "low", "close", "volume", "oi", "source")
    update_cols: dict[str, Any] = {k: stmt.excluded[k] for k in cols}
    update_cols["ingested_at"] = func.now()
    if source == "kite_ws":
        # Live-built bars never overwrite bars that came from Kite's historical API.
        stmt = stmt.on_conflict_do_update(index_elements=keys, set_=update_cols,
                                          where=table.c.source == "kite_ws")
    else:
        stmt = stmt.on_conflict_do_update(index_elements=keys, set_=update_cols)
    db.execute(stmt)
    return len(rows)


def latest_ts(db: Session, instrument_token: int, interval: str) -> datetime | None:
    table = table_for(interval)
    q = select(func.max(table.c.ts)).where(table.c.instrument_token == instrument_token)
    if table is candles_intraday:
        q = q.where(table.c.interval == interval)
    result: datetime | None = db.scalar(q)
    return result
