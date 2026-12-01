"""Macro storage and point-in-time reads."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.clock import get_clock
from app.core.logging import get_logger
from app.db.models import MacroObservation, MacroSeries
from app.macro.fred import FredClient, FredError, Obs, SeriesConfig

log = get_logger(__name__)


def upsert_observations(db: Session, series_id: str, obs: Sequence[Obs]) -> int:
    if not obs:
        return 0
    rows = [{"series_id": series_id, "obs_date": o.obs_date, "vintage_start": o.vintage_start, "value": o.value,
             "published_at": o.published_at} for o in obs]
    for i in range(0, len(rows), 2000):
        stmt = insert(MacroObservation).values(rows[i : i + 2000])
        db.execute(stmt.on_conflict_do_update(
            index_elements=["series_id", "obs_date", "vintage_start"],
            set_={"value": stmt.excluded.value, "published_at": stmt.excluded.published_at,
                  "ingested_at": func.now()},
        ))
    return len(rows)


def value_as_of(db: Session, series_id: str, as_of: datetime) -> tuple[date, float | None] | None:
    """Latest observation (and its best-known vintage) that was public at ``as_of``."""
    row = db.execute(
        select(MacroObservation.obs_date, MacroObservation.value)
        .where(MacroObservation.series_id == series_id, MacroObservation.published_at <= as_of)
        .order_by(MacroObservation.obs_date.desc(), MacroObservation.vintage_start.desc())
        .limit(1)
    ).first()
    return (row[0], row[1]) if row else None


def series_as_of(
    db: Session, series_id: str, start: date, end: date, as_of: datetime
) -> list[tuple[date, float | None]]:
    rows = db.execute(
        select(MacroObservation.obs_date, MacroObservation.value)
        .where(MacroObservation.series_id == series_id, MacroObservation.published_at <= as_of,
               MacroObservation.obs_date >= start, MacroObservation.obs_date <= end)
        .order_by(MacroObservation.obs_date, MacroObservation.vintage_start.desc())
        .distinct(MacroObservation.obs_date)
    ).all()
    return [(d, v) for d, v in rows]


def refresh_series(db: Session, client: FredClient, cfg: SeriesConfig) -> int:
    now = get_clock().now()
    meta = db.get(MacroSeries, cfg.id)
    if meta is None:
        meta = MacroSeries(series_id=cfg.id, source="fred", pit_method=cfg.pit_method, lag_days=cfg.lag_days,
                           category=cfg.category)
        db.add(meta)
    meta.pit_method, meta.lag_days, meta.category = cfg.pit_method, cfg.lag_days, cfg.category
    try:
        if meta.title is None:
            info = client.series_info(cfg.id)
            meta.title, meta.units, meta.frequency = info.get("title"), info.get("units"), info.get("frequency_short")
        last = db.scalar(select(func.max(MacroObservation.obs_date)).where(MacroObservation.series_id == cfg.id))
        overlap = 400 if cfg.pit_method == "vintage" else 10  # catch revisions
        start = max(cfg.start, last - timedelta(days=overlap)) if last else cfg.start
        n = upsert_observations(db, cfg.id, client.observations(cfg, start))
        meta.last_fetched_at, meta.last_error = now, None
        return n
    except FredError as exc:
        meta.last_error = str(exc)[:500]
        log.warning("fred.series_failed", series=cfg.id, error=meta.last_error)
        return 0
