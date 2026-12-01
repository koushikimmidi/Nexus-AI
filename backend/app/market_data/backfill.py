"""Historical candle backfill from Kite.

Kite does not document the maximum date range per request for each interval (03_DOC_RESEARCH §1.5). We start from
community-reported values and **measure**: if Kite rejects a range as too long, the chunk is halved and the working
limit is stored in ``kite_interval_limits`` (spec Phase 2 exit: "measure per-interval limits").

Backfill is incremental and resumable: by default it continues from the latest stored bar.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.brokers.kite.gateway import KiteGateway, KiteIntervalTooLong, KiteSessionExpired
from app.core.clock import get_clock
from app.core.logging import get_logger
from app.db.models import BackfillJob, KiteIntervalLimit
from app.market_data import candles as cdl

log = get_logger(__name__)

# Starting points only (community reports, UNVERIFIED); replaced by measured values when Kite rejects a range.
DEFAULT_MAX_DAYS: dict[str, int] = {
    "minute": 60, "3minute": 100, "5minute": 100, "10minute": 100,
    "15minute": 200, "30minute": 200, "60minute": 400, "day": 2000,
}


def max_days(db: Session, interval: str) -> int:
    row = db.get(KiteIntervalLimit, interval)
    return row.max_days if row else DEFAULT_MAX_DAYS[interval]


def record_limit(db: Session, interval: str, days: int, note: str) -> None:
    stmt = insert(KiteIntervalLimit).values(interval=interval, max_days=days, measured_at=get_clock().now(), note=note)
    db.execute(stmt.on_conflict_do_update(
        index_elements=["interval"], set_={"max_days": days, "measured_at": stmt.excluded.measured_at, "note": note}
    ))


def chunks(start: datetime, end: datetime, days: int) -> list[tuple[datetime, datetime]]:
    if days < 1:
        raise ValueError("days must be >= 1")
    out: list[tuple[datetime, datetime]] = []
    cur = start
    step = timedelta(days=days)
    while cur < end:
        nxt = min(cur + step, end)
        out.append((cur, nxt))
        cur = nxt
    return out


@dataclass
class BackfillResult:
    instrument_token: int
    interval: str
    rows: int = 0
    dropped: dict[str, int] = field(default_factory=dict)
    status: str = "done"
    error: str | None = None


def backfill_instrument(
    db: Session,
    gw: KiteGateway,
    instrument_token: int,
    interval: str,
    start: datetime,
    end: datetime,
    reason: str,
    incremental: bool = True,
    daily_final: time = cdl.DAILY_BAR_FINAL_AT,
) -> BackfillResult:
    now = get_clock().now()
    end = min(end, now)
    if incremental:
        last = cdl.latest_ts(db, instrument_token, interval)
        if last is not None and last > start:
            start = last  # re-fetch the last stored bar (cheap, keeps the series contiguous)
    res = BackfillResult(instrument_token, interval)
    if start >= end:
        return res

    job = BackfillJob(instrument_token=instrument_token, interval=interval, range_from=start, range_to=end,
                      status="running", reason=reason)
    db.add(job)
    db.commit()

    days = max_days(db, interval)
    cursor = start
    try:
        while cursor < end:
            s, e = chunks(cursor, end, days)[0]
            try:
                raw = gw.historical(instrument_token, s, e, interval)
            except KiteIntervalTooLong as exc:
                if days == 1:
                    raise
                days = max(1, days // 2)
                record_limit(db, interval, days, f"halved after rejection: {exc}"[:500])
                db.commit()
                log.info("backfill.limit_measured", interval=interval, max_days=days)
                continue
            kept, dropped = cdl.closed_valid(cdl.parse_kite_rows(raw), interval, now, daily_final)
            for k, v in dropped.items():
                res.dropped[k] = res.dropped.get(k, 0) + v
            res.rows += cdl.upsert(db, instrument_token, interval, kept, source="kite_hist")
            job.rows = res.rows
            db.commit()
            cursor = e
    except KiteSessionExpired:
        job.status, job.error, job.finished_at = "failed", "kite session expired", get_clock().now()
        db.commit()
        raise
    except Exception as exc:
        db.rollback()
        res.status, res.error = "failed", f"{type(exc).__name__}: {exc}"[:1000]
        job.status, job.error, job.finished_at = "failed", res.error, get_clock().now()
        db.commit()
        log.warning("backfill.failed", token=instrument_token, interval=interval, error=res.error)
        return res
    job.status, job.finished_at = "done", get_clock().now()
    db.commit()
    if res.dropped.get("ohlc_inconsistent") or res.dropped.get("non_positive_price"):
        log.warning("backfill.rejected_bars", token=instrument_token, interval=interval, dropped=res.dropped)
    return res


def backfill_many(
    db: Session,
    gw: KiteGateway,
    tokens: list[int],
    interval: str,
    start: datetime,
    end: datetime,
    reason: str,
    progress: Callable[[int, int, BackfillResult], None] | None = None,
    incremental: bool = True,
) -> list[BackfillResult]:
    out = []
    for i, tok in enumerate(tokens, 1):
        r = backfill_instrument(db, gw, tok, interval, start, end, reason, incremental=incremental)
        out.append(r)
        if progress:
            progress(i, len(tokens), r)
    return out
