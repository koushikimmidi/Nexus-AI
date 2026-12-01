"""Market intelligence endpoints: regime, sectors/industries, technical snapshots."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DbDep, RedisDep, UserDep
from app.core.bus import EventBus
from app.core.clock import get_clock
from app.db.models import IndustryBreadth, Instrument, Regime, SectorMetric, TechnicalSnapshot

router = APIRouter(prefix="/market", tags=["market"])


class RebuildIn(BaseModel):
    years: float = Field(3, gt=0, le=10)


def _regime_dict(r: Regime) -> dict[str, Any]:
    return {"date": r.date, "trend": r.trend, "volatility": r.volatility, "breadth": r.breadth, "overlay": r.overlay,
            "risk_multiplier": r.risk_multiplier}


@router.get("/regime")
def regime(db: DbDep, _: UserDep, days: int = Query(250, le=3000)) -> dict[str, Any]:
    latest = db.scalar(select(Regime).order_by(Regime.date.desc()).limit(1))
    since = get_clock().now().date() - timedelta(days=days)
    hist = db.scalars(select(Regime).where(Regime.date >= since).order_by(Regime.date)).all()
    return {
        "latest": None if latest is None else {**_regime_dict(latest), "inputs": latest.inputs,
                                               "narrative": latest.narrative, "rule_version": latest.rule_version,
                                               "published_at": latest.published_at},
        "history": [_regime_dict(r) for r in hist],
        "latency": "end-of-day",
    }


@router.get("/sectors")
def sectors(db: DbDep, _: UserDep, tail: int = Query(10, ge=1, le=60)) -> dict[str, Any]:
    last = db.scalar(select(func.max(SectorMetric.date)))
    if last is None:
        return {"date": None, "sectors": [], "industries": [], "method": "RRG-style approximation (sector-1.0)"}
    rows = db.scalars(select(SectorMetric).where(SectorMetric.date == last).order_by(SectorMetric.sector)).all()
    since = last - timedelta(days=tail * 2 + 10)
    tails: dict[str, list[dict[str, Any]]] = {}
    for r in db.scalars(select(SectorMetric).where(SectorMetric.date >= since).order_by(SectorMetric.date)):
        if r.rs_ratio is not None and r.rs_momentum is not None:
            tails.setdefault(r.sector, []).append({"date": r.date, "x": r.rs_ratio, "y": r.rs_momentum})
    ind_last = db.scalar(select(func.max(IndustryBreadth.date)))
    inds = [] if ind_last is None else db.scalars(select(IndustryBreadth).where(IndustryBreadth.date == ind_last)
                                                  .order_by(IndustryBreadth.pct_above_50dma.desc().nulls_last())).all()
    return {
        "date": last,
        "method": "RRG-style approximation (sector-1.0): ratio = 100·RS/SMA50(RS); momentum = 100·ratio/ratio[t-10]",
        "sectors": [{"sector": r.sector, "close": r.close, "ret_1": r.ret_1, "ret_5": r.ret_5, "ret_20": r.ret_20,
                     "ret_60": r.ret_60, "ret_120": r.ret_120, "rs_ratio": r.rs_ratio, "rs_momentum": r.rs_momentum,
                     "quadrant": r.quadrant, "tail": tails.get(r.sector, [])[-tail:]} for r in rows],
        "industries_date": ind_last,
        "industries": [{"industry": r.industry, "members": r.members, "pct_above_50dma": r.pct_above_50dma,
                        "avg_ret_20_pct": r.avg_ret_20_pct} for r in inds],
    }


@router.get("/technical")
def technical_list(
    db: DbDep, _: UserDep, sort: Literal["c1", "rs_rank"] = "c1", limit: int = Query(50, le=500),
) -> dict[str, Any]:
    last = db.scalar(select(func.max(TechnicalSnapshot.date)))
    if last is None:
        return {"date": None, "items": []}
    col = TechnicalSnapshot.score_c1 if sort == "c1" else TechnicalSnapshot.rs_rank
    q = (select(TechnicalSnapshot, Instrument.tradingsymbol, Instrument.segment)
         .join(Instrument, Instrument.instrument_token == TechnicalSnapshot.instrument_token)
         .where(TechnicalSnapshot.date == last, Instrument.segment != "INDICES")
         .order_by(col.desc().nulls_last()).limit(limit))
    items = []
    for snap, sym, _seg in db.execute(q).all():
        v = snap.values
        items.append({"symbol": sym, "c1": snap.score_c1, "rs_rank": snap.rs_rank, "close": v.get("close"),
                      "rsi14": v.get("rsi14"), "adx14": v.get("adx14"), "atr_pct": v.get("atr_pct"),
                      "rvol20": v.get("rvol20"), "weekly_trend": v.get("weekly_trend"),
                      "structure": (v.get("structure") or {}).get("trend"), "setups": snap.setups, "flags": snap.flags})
    return {"date": last, "score": "C1 technical (weights v0, UNVALIDATED — ranking only)", "items": items}


@router.get("/technical/{symbol}")
def technical_one(symbol: str, db: DbDep, _: UserDep) -> dict[str, Any]:
    tok = db.scalar(select(Instrument.instrument_token).where(Instrument.exchange == "NSE",
                                                              Instrument.tradingsymbol == symbol.upper()))
    if tok is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown NSE symbol")
    snap = db.scalar(select(TechnicalSnapshot).where(TechnicalSnapshot.instrument_token == tok)
                     .order_by(TechnicalSnapshot.date.desc()).limit(1))
    if snap is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no technical snapshot yet for this symbol")
    return {"symbol": symbol.upper(), "date": snap.date, "values": snap.values, "flags": snap.flags,
            "setups": snap.setups, "c1": snap.score_c1, "c1_components": snap.c1_components, "rs_rank": snap.rs_rank,
            "engine_version": snap.engine_version, "indicator_version": snap.indicator_version,
            "published_at": snap.published_at}


@router.post("/analytics/rebuild", status_code=status.HTTP_202_ACCEPTED)
def rebuild(body: RebuildIn, r: RedisDep, _: UserDep) -> dict[str, str]:
    EventBus(r, producer="api").publish("system", "analytics_rebuild", body.model_dump())
    return {"status": "queued"}
