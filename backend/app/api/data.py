"""Data quality, corporate actions, breadth and macro endpoints."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.deps import DbDep, RedisDep, SettingsDep, UserDep
from app.audit import log as audit
from app.core.bus import EventBus
from app.core.clock import get_clock
from app.core.mode import current_mode
from app.db.models import (
    CorporateAction,
    DataQualityIncident,
    DqRun,
    Instrument,
    MacroObservation,
    MacroSeries,
    MarketBreadth,
)
from app.macro.fred import ATTRIBUTION
from app.macro.store import value_as_of
from app.market_data import corporate_actions as ca
from app.schemas.system import HealthStatus

router = APIRouter(prefix="/data", tags=["data"])

# How old the latest observation may be before a series counts as stale, by FRED frequency code.
# Observations are dated at the period start and released with a lag, hence the generous monthly/quarterly limits.
STALE_AFTER_DAYS = {"D": 7, "W": 14, "BW": 21, "M": 100, "Q": 200, "SA": 300, "A": 500}


class DecideIn(BaseModel):
    confirm: bool
    announced_on: date | None = None


def _symbols(db: Any, tokens: set[int]) -> dict[int, str]:
    if not tokens:
        return {}
    return {t: s for t, s in db.execute(
        select(Instrument.instrument_token, Instrument.tradingsymbol).where(Instrument.instrument_token.in_(tokens)))}


@router.get("/incidents")
def incidents(
    db: DbDep, _: UserDep,
    status_: Literal["open", "acknowledged", "resolved", "all"] = Query("open", alias="status"),
    severity: Literal["info", "warn", "error"] | None = None,
    limit: int = Query(200, le=1000),
) -> dict[str, Any]:
    q = select(DataQualityIncident)
    if status_ != "all":
        q = q.where(DataQualityIncident.status == status_)
    if severity:
        q = q.where(DataQualityIncident.severity == severity)
    rows = db.scalars(q.order_by(DataQualityIncident.last_seen_at.desc()).limit(limit)).all()
    syms = _symbols(db, {r.instrument_token for r in rows if r.instrument_token})
    counts = dict(db.execute(
        select(DataQualityIncident.severity, func.count()).where(DataQualityIncident.status == "open")
        .group_by(DataQualityIncident.severity)).all())
    return {
        "open_by_severity": {k: int(v) for k, v in counts.items()},
        "items": [{"id": r.id, "check": r.check_name, "severity": r.severity, "status": r.status,
                   "symbol": syms.get(r.instrument_token or -1), "instrument_token": r.instrument_token,
                   "subject": r.subject, "details": r.details, "first_seen_at": r.first_seen_at,
                   "last_seen_at": r.last_seen_at} for r in rows],
    }


@router.post("/incidents/{incident_id}/acknowledge", status_code=status.HTTP_204_NO_CONTENT)
def acknowledge(incident_id: int, db: DbDep, user: UserDep) -> None:
    inc = db.get(DataQualityIncident, incident_id)
    if inc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "incident not found")
    if inc.status == "open":
        inc.status = "acknowledged"
        audit.append(db, actor=user.username, action="dq_incident_acknowledged", entity="dq_incident",
                     entity_id=str(inc.id), mode=current_mode(db).value)


@router.get("/dq/runs")
def dq_runs(db: DbDep, _: UserDep) -> list[dict[str, Any]]:
    rows = db.scalars(select(DqRun).order_by(DqRun.id.desc()).limit(10)).all()
    return [{"id": r.id, "scope": r.scope, "started_at": r.started_at, "finished_at": r.finished_at,
             "instruments": r.instruments, "summary": r.summary, "notes": r.notes} for r in rows]


@router.post("/dq/run", status_code=status.HTTP_202_ACCEPTED)
def dq_run(r: RedisDep, _: UserDep) -> dict[str, str]:
    EventBus(r, producer="api").publish("system", "dq_requested", {"breadth_days": 400})
    return {"status": "queued"}


@router.get("/corporate-actions")
def corporate_actions(
    db: DbDep, _: UserDep,
    status_: Literal["candidate", "confirmed", "rejected", "all"] = Query("candidate", alias="status"),
) -> list[dict[str, Any]]:
    q = select(CorporateAction)
    if status_ != "all":
        q = q.where(CorporateAction.status == status_)
    rows = db.scalars(q.order_by(CorporateAction.ex_date.desc()).limit(500)).all()
    syms = _symbols(db, {r.instrument_token for r in rows})
    return [{"id": r.id, "symbol": syms.get(r.instrument_token), "instrument_token": r.instrument_token,
             "ex_date": r.ex_date, "action_type": r.action_type, "label": r.ratio_label,
             "price_factor": float(r.price_factor), "status": r.status, "evidence": r.evidence,
             "published_at": r.published_at, "decided_by": r.decided_by} for r in rows]


@router.post("/corporate-actions/{action_id}/decide")
def decide(action_id: int, body: DecideIn, db: DbDep, user: UserDep) -> dict[str, Any]:
    try:
        row = ca.decide(db, action_id, body.confirm, user.username, current_mode(db).value, body.announced_on)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found") from None
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    return {"id": row.id, "status": row.status, "published_at": row.published_at}


@router.get("/breadth")
def breadth(db: DbDep, settings: SettingsDep, _: UserDep, days: int = Query(90, le=2000)) -> dict[str, Any]:
    since = get_clock().now().date() - timedelta(days=days)
    rows = db.scalars(select(MarketBreadth).where(MarketBreadth.universe == settings.stream_index,
                                                  MarketBreadth.date >= since).order_by(MarketBreadth.date)).all()
    return {"universe": settings.stream_index, "latency": "end-of-day", "rows": [
        {"date": r.date, "members_used": r.members_used, "advances": r.advances, "declines": r.declines,
         "unchanged": r.unchanged, "pct_above_20dma": r.pct_above_20dma, "pct_above_50dma": r.pct_above_50dma,
         "pct_above_200dma": r.pct_above_200dma, "new_52w_highs": r.new_52w_highs, "new_52w_lows": r.new_52w_lows,
         "membership_point_in_time": r.membership_point_in_time} for r in rows]}


def series_freshness(frequency: str | None, last_obs: date | None, today: date) -> str:
    if last_obs is None:
        return "no_data"
    limit = STALE_AFTER_DAYS.get((frequency or "D").split(",")[0].strip(), 7)
    return "stale" if (today - last_obs).days > limit else "fresh"


@router.get("/macro")
def macro(db: DbDep, settings: SettingsDep, _: UserDep) -> dict[str, Any]:
    now = get_clock().now()
    today = now.date()
    last = dict(db.execute(select(MacroObservation.series_id, func.max(MacroObservation.obs_date))
                           .group_by(MacroObservation.series_id)).all())
    out = []
    for s in db.scalars(select(MacroSeries).order_by(MacroSeries.category, MacroSeries.series_id)):
        v = value_as_of(db, s.series_id, now)
        out.append({"series_id": s.series_id, "title": s.title, "units": s.units, "frequency": s.frequency,
                    "category": s.category, "pit_method": s.pit_method, "last_obs_date": last.get(s.series_id),
                    "value_now": v[1] if v else None, "value_obs_date": v[0] if v else None,
                    "freshness": series_freshness(s.frequency, last.get(s.series_id), today),
                    "last_fetched_at": s.last_fetched_at, "last_error": s.last_error})
    return {"configured": settings.fred_configured, "attribution": ATTRIBUTION, "latency": "end-of-day / periodic",
            "series": out}


@router.post("/macro/refresh", status_code=status.HTTP_202_ACCEPTED)
def macro_refresh(r: RedisDep, _: UserDep) -> dict[str, str]:
    EventBus(r, producer="api").publish("system", "macro_refresh", {})
    return {"status": "queued"}


def macro_health(db: Any, settings: Any, now: datetime) -> tuple[HealthStatus, str]:
    if not settings.fred_configured:
        return "not_configured", "set NEXUS_FRED_API_KEY (free key from fred.stlouisfed.org)"
    series = db.scalars(select(MacroSeries)).all()
    if not series:
        return "degraded", "no FRED series fetched yet"
    last = dict(db.execute(select(MacroObservation.series_id, func.max(MacroObservation.obs_date))
                           .group_by(MacroObservation.series_id)).all())
    errors = [s.series_id for s in series if s.last_error]
    stale = [s.series_id for s in series
             if series_freshness(s.frequency, last.get(s.series_id), now.date()) != "fresh"]
    if errors or stale:
        return "degraded", (f"{len(series)} series · errors: {', '.join(errors) or 'none'} · "
                            f"stale: {', '.join(stale) or 'none'}")
    return "ok", f"{len(series)} FRED series fresh"
