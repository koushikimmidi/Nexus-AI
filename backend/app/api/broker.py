"""Zerodha (read-only) and market-data endpoints."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import DbDep, RedisDep, SettingsDep, UserDep
from app.audit import log as audit
from app.brokers.kite import session as ks
from app.brokers.kite.gateway import KiteError, KiteGateway, KiteSessionExpired
from app.core.bus import EventBus
from app.core.clock import get_clock
from app.core.logging import get_logger
from app.core.mode import current_mode
from app.db.models import BackfillJob, BrokerSnapshot, IndexConstituent, Instrument, KiteIntervalLimit
from app.market_data.candles import INTERVALS
from app.market_data.instruments import sync_instruments
from app.market_data.stream import HEARTBEAT_KEY

log = get_logger(__name__)
router = APIRouter(tags=["broker"])


class KiteStatus(BaseModel):
    configured: bool
    connected: bool
    kite_user_id: str | None
    expires_at: datetime | None
    redirect_url: str
    feed: dict[str, Any] | None
    instruments: dict[str, int]
    last_instrument_sync: datetime | None
    universes: dict[str, int]
    backfill: dict[str, int]
    interval_limits: dict[str, int]


class LoginUrlOut(BaseModel):
    url: str


class BrokerData(BaseModel):
    as_of: datetime
    source: Literal["kite"] = "kite"
    latency: Literal["real-time"] = "real-time"
    data: Any


class BackfillIn(BaseModel):
    index_name: str = Field(min_length=1, max_length=64)
    interval: Literal["minute", "3minute", "5minute", "10minute", "15minute", "30minute", "60minute", "day"]
    years: float = Field(gt=0, le=15)


def _gateway(db: Session, settings: Any) -> KiteGateway:
    if not settings.kite_configured:
        raise HTTPException(status.HTTP_409_CONFLICT, "Kite API key/secret not configured in .env")
    gw = ks.gateway_for(db, settings)
    if gw is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Not logged in to Kite today. Use Settings → Connect Zerodha.")
    return gw


def _expired(db: Session) -> HTTPException:
    ks.invalidate_active(db, "Kite rejected the access token", current_mode(db).value)
    db.commit()
    return HTTPException(status.HTTP_409_CONFLICT, "Kite session expired. Log in again from Settings.")


def read_feed(r: Any) -> dict[str, Any] | None:
    raw = r.get(HEARTBEAT_KEY)
    return json.loads(raw) if raw else None


@router.get("/kite/status", response_model=KiteStatus)
def kite_status(db: DbDep, r: RedisDep, settings: SettingsDep, _: UserDep) -> KiteStatus:
    s = ks.active_session(db)
    counts = dict(db.execute(
        select(Instrument.exchange, func.count()).where(Instrument.delisted_at.is_(None)).group_by(Instrument.exchange)
    ).all())
    unis = dict(db.execute(
        select(IndexConstituent.index_name, func.count())
        .where(IndexConstituent.valid_to.is_(None)).group_by(IndexConstituent.index_name)
    ).all())
    jobs = dict(db.execute(select(BackfillJob.status, func.count()).group_by(BackfillJob.status)).all())
    limits = {k: v for k, v in db.execute(select(KiteIntervalLimit.interval, KiteIntervalLimit.max_days)).all()}
    return KiteStatus(
        configured=settings.kite_configured,
        connected=s is not None,
        kite_user_id=s.kite_user_id if s else None,
        expires_at=s.expires_at if s else None,
        redirect_url=f"{settings.public_base_url.rstrip('/')}/api/kite/callback",
        feed=read_feed(r),
        instruments={k: int(v) for k, v in counts.items()},
        last_instrument_sync=db.scalar(select(func.max(Instrument.last_seen_at))),
        universes={k: int(v) for k, v in unis.items()},
        backfill={k: int(v) for k, v in jobs.items()},
        interval_limits=limits,
    )


@router.post("/kite/login-url", response_model=LoginUrlOut)
def kite_login_url(r: RedisDep, settings: SettingsDep, _: UserDep) -> LoginUrlOut:
    if not settings.kite_configured:
        raise HTTPException(status.HTTP_409_CONFLICT, "Set NEXUS_KITE_API_KEY and NEXUS_KITE_API_SECRET in .env first")
    return LoginUrlOut(url=ks.login_url(settings.kite_api_key, ks.create_login_state(r)))


@router.get("/kite/callback", include_in_schema=False)
def kite_callback(
    db: DbDep,
    r: RedisDep,
    settings: SettingsDep,
    request_token: str = Query("", max_length=128),
    state: str = Query("", max_length=128),
    status_: str = Query("", alias="status", max_length=32),
) -> RedirectResponse:
    """Kite redirects the browser here. No session cookie is available (cross-site), so the one-time ``state``
    minted for the authenticated user is what authorises the exchange."""
    back = f"{settings.public_base_url.rstrip('/')}/settings"
    mode = current_mode(db).value
    if not ks.consume_login_state(r, state):
        audit.append(db, actor="kite", action="kite_callback_rejected", entity="kite_session", mode=mode,
                     after={"reason": "invalid or reused state"})
        db.commit()
        return RedirectResponse(f"{back}?kite=error&reason=state", status_code=303)
    if not request_token or (status_ and status_ != "success"):
        return RedirectResponse(f"{back}?kite=error&reason=cancelled", status_code=303)
    try:
        gw = KiteGateway(settings.kite_api_key, None)
        data = gw.generate_session(request_token, settings.kite_api_secret.get_secret_value())
    except KiteError as exc:
        log.warning("kite.session_exchange_failed", error=str(exc))
        return RedirectResponse(f"{back}?kite=error&reason=exchange", status_code=303)
    login_time = data.get("login_time")
    ks.store_session(
        db, settings.secret_key.get_secret_value(), str(data.get("user_id", "")), str(data["access_token"]),
        login_time if isinstance(login_time, datetime) else None, mode,
    )
    db.commit()
    return RedirectResponse(f"{back}?kite=connected", status_code=303)


@router.post("/kite/logout", status_code=status.HTTP_204_NO_CONTENT)
def kite_logout(db: DbDep, user: UserDep) -> None:
    ks.invalidate_active(db, f"logged out by {user.username}", current_mode(db).value)


def _snapshot(db: Session, kind: str, payload: Any) -> datetime:
    now = get_clock().now()
    db.add(BrokerSnapshot(kind=kind, ts=now, payload=json.loads(json.dumps(payload, default=str))))
    return now


def _read(db: Session, settings: Any, kind: str) -> BrokerData:
    gw = _gateway(db, settings)
    try:
        payload: Any = {"holdings": gw.holdings, "positions": gw.positions, "margins": gw.margins}[kind]()
    except KiteSessionExpired:
        raise _expired(db) from None
    except KiteError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    as_of = _snapshot(db, kind, payload)
    return BrokerData(as_of=as_of, data=json.loads(json.dumps(payload, default=str)))


@router.get("/broker/holdings", response_model=BrokerData)
def holdings(db: DbDep, settings: SettingsDep, _: UserDep) -> BrokerData:
    return _read(db, settings, "holdings")


@router.get("/broker/positions", response_model=BrokerData)
def positions(db: DbDep, settings: SettingsDep, _: UserDep) -> BrokerData:
    return _read(db, settings, "positions")


@router.get("/broker/margins", response_model=BrokerData)
def margins(db: DbDep, settings: SettingsDep, _: UserDep) -> BrokerData:
    return _read(db, settings, "margins")


@router.post("/market/instruments/sync")
def instruments_sync(db: DbDep, settings: SettingsDep, _: UserDep) -> dict[str, Any]:
    gw = _gateway(db, settings)
    try:
        results = sync_instruments(db, gw, current_mode(db).value)
    except KiteSessionExpired:
        raise _expired(db) from None
    except KiteError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    return {r.exchange: {"received": r.received, "inserted": r.inserted, "changed": r.changed,
                         "delisted": r.delisted, "warnings": r.warnings} for r in results}


@router.post("/market/backfill", status_code=status.HTTP_202_ACCEPTED)
def request_backfill(body: BackfillIn, db: DbDep, r: RedisDep, user: UserDep) -> dict[str, str]:
    if body.interval not in INTERVALS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "bad interval")
    EventBus(r, producer="api").publish("system", "backfill_requested", body.model_dump())
    audit.append(db, actor=user.username, action="backfill_requested", entity="backfill", mode=current_mode(db).value,
                 after=body.model_dump())
    return {"status": "queued", "detail": "the worker will process it; progress appears under backfill jobs"}


@router.get("/market/coverage")
def coverage(db: DbDep, _: UserDep) -> dict[str, Any]:
    total_jobs = db.scalar(select(func.count()).select_from(BackfillJob))
    daily = db.execute(
        text(
            "SELECT count(DISTINCT instrument_token), min(ts), max(ts), count(*) FROM candles_1d"
        )
    ).one()
    intraday = db.execute(
        text(
            "SELECT interval, source, count(DISTINCT instrument_token), min(ts), max(ts), count(*) "
            "FROM candles_intraday GROUP BY interval, source ORDER BY interval, source"
        )
    ).all()
    recent_failed = db.scalars(
        select(BackfillJob).where(BackfillJob.status == "failed").order_by(BackfillJob.id.desc()).limit(10)
    ).all()
    return {
        "backfill_jobs_total": total_jobs,
        "daily": {"instruments": daily[0], "from": daily[1], "to": daily[2], "bars": daily[3]},
        "intraday": [
            {"interval": i, "source": s, "instruments": n, "from": a, "to": b, "bars": c}
            for i, s, n, a, b, c in intraday
        ],
        "recent_failures": [
            {"instrument_token": j.instrument_token, "interval": j.interval, "error": j.error, "at": j.finished_at}
            for j in recent_failed
        ],
    }
