"""Stock Finder, Stock Research, watchlist, signals and audit endpoints (Phase 8 dashboard)."""

from __future__ import annotations

import json
import math
from datetime import timedelta
from typing import Any

import numpy as np
from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.orm import Session

from app.api.deps import DbDep, RedisDep, SettingsDep, UserDep
from app.audit import log as audit
from app.backtesting.engine import BacktestConfig, run_backtest
from app.core.clock import get_clock, to_ist
from app.db.models import (
    AuditLog,
    CorporateAction,
    DataQualityIncident,
    FundamentalSnapshot,
    IndexConstituent,
    Instrument,
    JournalEntry,
    OpportunityScore,
    OrderIntent,
    PaperPosition,
    Regime,
    RiskDecisionRecord,
    Signal,
    TechnicalSnapshot,
    WatchlistItem,
    candles_1d,
)
from app.fundamentals import service as fund
from app.indicators import core as ind
from app.portfolio.analysis import analyze
from app.portfolio.exposure import latest_betas
from app.quant import stats
from app.risk import config as rcfg
from app.risk.charges import latest_schedule
from app.strategies.registry import all_strategies
from app.technical.runner import load_bars

router = APIRouter(tags=["research"])


class WatchIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=64)
    note: str | None = Field(None, max_length=500)


def _instrument(db: Session, symbol: str) -> Instrument:
    inst: Instrument | None = db.scalar(select(Instrument).where(Instrument.exchange == "NSE",
                                                                 Instrument.tradingsymbol == symbol.upper()))
    if inst is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{symbol} not found in the instrument master")
    return inst


def _median_traded_values(db: Any, tokens: list[int]) -> dict[int, float]:
    if not tokens:
        return {}
    rows = db.execute(text("""
        SELECT instrument_token, percentile_cont(0.5) WITHIN GROUP (ORDER BY close * volume) AS mtv
        FROM (SELECT instrument_token, close, volume,
                     row_number() OVER (PARTITION BY instrument_token ORDER BY ts DESC) AS rn
              FROM candles_1d WHERE instrument_token = ANY(:toks)) t
        WHERE rn <= 20 GROUP BY instrument_token"""), {"toks": tokens}).all()
    return {int(t): float(v) for t, v in rows}


# ---------------------------------------------------------------- Stock Finder


@router.get("/finder")
def finder(
    db: DbDep, settings: SettingsDep, _user: UserDep,
    min_c1: float = Query(0, ge=0, le=100), setup: str | None = None, weekly_trend: str | None = None,
    sector: str | None = None, min_rs_rank: float = Query(0, ge=0, le=100), shortlist: int = Query(25, ge=1, le=100),
) -> dict[str, Any]:
    last = db.scalar(select(func.max(TechnicalSnapshot.date)))
    if last is None:
        return {"date": None, "passed": [], "rejected": [], "shortlist_size": shortlist, "gates": []}
    _, cfg = rcfg.active(db)
    rows = db.execute(
        select(TechnicalSnapshot, Instrument.tradingsymbol, IndexConstituent.industry)
        .join(Instrument, Instrument.instrument_token == TechnicalSnapshot.instrument_token)
        .outerjoin(IndexConstituent, and_(IndexConstituent.instrument_token == TechnicalSnapshot.instrument_token,
                                          IndexConstituent.index_name == settings.stream_index,
                                          IndexConstituent.valid_to.is_(None)))
        .where(TechnicalSnapshot.date == last, Instrument.segment != "INDICES")
    ).all()
    tokens = [r[0].instrument_token for r in rows]
    mtv = _median_traded_values(db, tokens)
    dq_bad = set(db.scalars(select(DataQualityIncident.instrument_token).where(
        DataQualityIncident.status == "open", DataQualityIncident.severity == "error",
        DataQualityIncident.instrument_token.in_(tokens))))
    watch = set(db.scalars(select(WatchlistItem.instrument_token)))
    fsnaps: dict[int, FundamentalSnapshot] = {}
    for fs in db.scalars(select(FundamentalSnapshot).where(FundamentalSnapshot.instrument_token.in_(tokens))
                         .order_by(FundamentalSnapshot.as_of)):
        fsnaps[fs.instrument_token] = fs  # latest as_of wins
    lists_loaded = fund.surveillance_loaded(db)
    opp = {o.instrument_token: o for o in db.scalars(select(OpportunityScore).where(
        OpportunityScore.date == last, OpportunityScore.instrument_token.in_(tokens)))}
    today = to_ist(get_clock().now()).date()
    passed, rejected = [], []
    for snap, sym, industry in rows:
        v = snap.values
        reasons = []
        liq = mtv.get(snap.instrument_token, 0.0) / 1e7
        if liq < cfg.min_median_traded_value_cr:
            reasons.append(f"liquidity ₹{liq:.1f} Cr < ₹{cfg.min_median_traded_value_cr} Cr")
        if snap.instrument_token in dq_bad:
            reasons.append("open data-quality error")
        if "insufficient_history" in snap.flags:
            reasons.append("insufficient history (< 200 sessions)")
        if "choppy" in snap.flags:
            reasons.append("choppy (low ADX, frequent MA crossings)")
        surv = fund.surveillance_flags(db, snap.instrument_token, today)
        if surv:
            reasons.append(f"surveillance: {', '.join(surv)}")
        res = fund.next_results(db, snap.instrument_token, today)
        if res is not None and res["trading_days"] <= cfg.results_blackout_days:
            reasons.append(f"results in {res['trading_days']} trading days ({res['date']}): event blackout")
        fsnap = fsnaps.get(snap.instrument_token)
        forensic = (fsnap.c5_components or {}).get("forensic") if fsnap else None
        if forensic is not None and forensic <= 25:
            reasons.append(f"severe forensic flags (forensic sub-score {forensic})")
        row = {"symbol": sym, "sector": industry, "c1": snap.score_c1, "rs_rank": snap.rs_rank,
               "close": v.get("close"), "rsi14": v.get("rsi14"), "adx14": v.get("adx14"), "atr_pct": v.get("atr_pct"),
               "rvol20": v.get("rvol20"), "weekly_trend": v.get("weekly_trend"),
               "structure": (v.get("structure") or {}).get("trend"), "setups": snap.setups, "flags": snap.flags,
               "median_traded_value_cr": round(liq, 2), "watchlisted": snap.instrument_token in watch,
               "c5": fsnap.score_c5 if fsnap else None, "c7": fsnap.score_c7 if fsnap else None,
               "next_results": res["date"] if res else None,
               "score": opp[snap.instrument_token].score if snap.instrument_token in opp else None,
               "classification": opp[snap.instrument_token].classification if snap.instrument_token in opp else None,
               "coverage": opp[snap.instrument_token].coverage if snap.instrument_token in opp else None}
        if reasons:
            rejected.append({**row, "reasons": reasons})
            continue
        if (snap.score_c1 or 0) < min_c1 or (snap.rs_rank or 0) < min_rs_rank:
            continue
        if setup and setup not in snap.setups:
            continue
        if weekly_trend and v.get("weekly_trend") != weekly_trend:
            continue
        if sector and industry != sector:
            continue
        passed.append(row)
    passed.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), -(r["c1"] or 0), r["symbol"]))
    for i, p in enumerate(passed):
        p["shortlisted"] = i < shortlist
    return {
        "date": last, "shortlist_size": shortlist, "passed": passed,
        "rejected": sorted(rejected, key=lambda r: r["symbol"]),
        "gates": [f"liquidity ≥ ₹{cfg.min_median_traded_value_cr} Cr (20-day median traded value)",
                  "no open data-quality error", "≥ 200 sessions of history", "not choppy",
                  f"not on an imported surveillance list ({', '.join(lists_loaded) or 'none imported yet'})",
                  f"no results within {cfg.results_blackout_days} trading days (imported board-meeting dates)",
                  "no severe forensic flags (forensic sub-score > 25)"],
        "score_note": "Ranked by the opportunity score (score-1.0: C1–C8, weights v0, UNVALIDATED; coverage < 0.70 "
                      "caps the class at Watchlist), then C1. A rank directs research; it is not a trade.",
    }


@router.get("/watchlist")
def watchlist(db: DbDep, _: UserDep) -> list[dict[str, Any]]:
    rows = db.scalars(select(WatchlistItem).order_by(WatchlistItem.added_at.desc())).all()
    return [{"symbol": w.symbol, "note": w.note, "added_at": w.added_at} for w in rows]


@router.post("/watchlist", status_code=status.HTTP_201_CREATED)
def add_watch(body: WatchIn, db: DbDep, user: UserDep) -> dict[str, str]:
    inst = _instrument(db, body.symbol)
    if db.get(WatchlistItem, inst.instrument_token) is None:
        db.add(WatchlistItem(instrument_token=inst.instrument_token, symbol=inst.tradingsymbol, note=body.note,
                             added_at=get_clock().now(), added_by=user.username))
    return {"symbol": inst.tradingsymbol}


@router.delete("/watchlist/{symbol}", status_code=status.HTTP_204_NO_CONTENT)
def remove_watch(symbol: str, db: DbDep, _: UserDep) -> None:
    inst = _instrument(db, symbol)
    w = db.get(WatchlistItem, inst.instrument_token)
    if w is not None:
        db.delete(w)


# ---------------------------------------------------------------- Stock Research


def _series(dates: list[Any], arr: np.ndarray) -> list[dict[str, Any]]:
    return [{"time": d.isoformat(), "value": round(float(v), 4)} for d, v in zip(dates, arr, strict=True)
            if not math.isnan(v)]


@router.get("/research/{symbol}")
def research(symbol: str, db: DbDep, settings: SettingsDep, _: UserDep,
             days: int = Query(500, ge=60, le=4000)) -> dict[str, Any]:
    inst = _instrument(db, symbol)
    tok = inst.instrument_token
    today = to_ist(get_clock().now()).date()
    last_bar = db.scalar(select(func.max(candles_1d.c.ts)).where(candles_1d.c.instrument_token == tok))
    # Anchor the window to the latest stored bar, not today: stale data still shows (and data_through says so).
    anchor = to_ist(last_bar).date() if last_bar else today
    bars = load_bars(db, tok, anchor - timedelta(days=days + 400), anchor)
    snap = db.scalar(select(TechnicalSnapshot).where(TechnicalSnapshot.instrument_token == tok)
                     .order_by(TechnicalSnapshot.date.desc()).limit(1))
    chart: dict[str, Any] = {"candles": [], "volume": [], "ema20": [], "ema50": [], "ema200": []}
    if bars is not None:
        keep = [i for i, d in enumerate(bars.dates) if d >= anchor - timedelta(days=days)]
        k0 = keep[0] if keep else len(bars.dates)
        ds = bars.dates[k0:]
        chart["candles"] = [{"time": d.isoformat(), "open": float(o), "high": float(h), "low": float(lo),
                             "close": float(c)} for d, o, h, lo, c in zip(ds, bars.open[k0:], bars.high[k0:],
                                                                         bars.low[k0:], bars.close[k0:], strict=True)]
        chart["volume"] = [{"time": d.isoformat(), "value": float(v), "up": bool(c >= o)} for d, v, c, o in
                           zip(ds, bars.volume[k0:], bars.close[k0:], bars.open[k0:], strict=True)]
        for n in (20, 50, 200):
            chart[f"ema{n}"] = _series(ds, ind.ema(bars.close, n)[k0:])
    industry = db.scalar(select(IndexConstituent.industry).where(IndexConstituent.instrument_token == tok,
                                                                 IndexConstituent.industry.is_not(None)).limit(1))
    indexes = list(db.scalars(select(IndexConstituent.index_name).where(
        IndexConstituent.instrument_token == tok, IndexConstituent.valid_to.is_(None))))
    regime = db.scalar(select(Regime).order_by(Regime.date.desc()).limit(1))
    pos = db.scalar(select(PaperPosition).where(PaperPosition.instrument_token == tok))
    return {
        "symbol": inst.tradingsymbol, "name": inst.name, "instrument_token": tok, "industry": industry,
        "indexes": indexes, "lot_size": inst.lot_size, "tick_size": float(inst.tick_size),
        "delisted_at": inst.delisted_at, "chart": chart, "data_through": bars.dates[-1] if bars else None,
        "technical": None if snap is None else {
            "date": snap.date, "values": snap.values, "flags": snap.flags, "setups": snap.setups, "c1": snap.score_c1,
            "c1_components": snap.c1_components, "rs_rank": snap.rs_rank, "engine_version": snap.engine_version},
        "betas": latest_betas(db, tok),
        "dq_incidents": [{"check": d.check_name, "severity": d.severity, "subject": d.subject, "details": d.details}
                         for d in db.scalars(select(DataQualityIncident).where(
                             DataQualityIncident.instrument_token == tok, DataQualityIncident.status == "open"))],
        "corporate_actions": [{"ex_date": c.ex_date, "label": c.ratio_label, "status": c.status,
                               "factor": float(c.price_factor)} for c in db.scalars(select(CorporateAction).where(
                                   CorporateAction.instrument_token == tok).order_by(CorporateAction.ex_date.desc()))],
        "regime": None if regime is None else {"date": regime.date, "trend": regime.trend,
                                               "volatility": regime.volatility},
        "paper_position": None if pos is None else {"qty": pos.qty, "avg_price": pos.avg_price, "stop": pos.stop,
                                                    "target": pos.target, "strategy_id": pos.strategy_id},
        "signals": [{"date": s.signal_date, "strategy_id": s.strategy_id, "status": s.status, "plan": s.plan}
                    for s in db.scalars(select(Signal).where(Signal.instrument_token == tok)
                                        .order_by(Signal.created_at.desc()).limit(20))],
        "journal": [{"closed_at": j.closed_at, "exit_reason": j.exit_reason, "r_multiple": j.r_multiple,
                     "net_pnl": j.net_pnl} for j in db.scalars(select(JournalEntry).where(
                         JournalEntry.instrument_token == tok).order_by(JournalEntry.closed_at.desc()).limit(20))],
        "unavailable": {"earnings_call_analysis": "needs transcripts and the Anthropic key"},
    }


@router.get("/research/{symbol}/setups")
def setup_stats(symbol: str, db: DbDep, r: RedisDep, settings: SettingsDep, _: UserDep) -> dict[str, Any]:
    """Each registered strategy back-tested on THIS stock alone (no portfolio constraints): how did its setups fare?"""
    inst = _instrument(db, symbol)
    today = to_ist(get_clock().now()).date()
    bars = load_bars(db, inst.instrument_token, today - timedelta(days=365 * 10), today)
    if bars is None or len(bars) < 300:
        return {"symbol": inst.tradingsymbol, "results": [], "note": "needs ≥ 300 daily bars"}
    cache_key = f"nexus:setups:{inst.instrument_token}:{bars.dates[-1].isoformat()}:{len(bars)}"
    cached = r.get(cache_key)
    if cached:
        return json.loads(cached)  # type: ignore[no-any-return]
    sched = latest_schedule(settings.charges_dir)
    results = []
    for sid, cls in sorted(all_strategies().items()):
        cfg = BacktestConfig(start=bars.dates[250], end=bars.dates[-1], capital=1e9, risk_pct=0.5, max_positions=1,
                             max_alloc_pct=100, liquidity_pct=100, min_median_traded_value_cr=0)
        res = run_backtest({inst.instrument_token: bars}, {inst.instrument_token: inst.tradingsymbol}, cls(), cfg,
                           sched)
        rs = [t.r_multiple for t in res.trades]
        wins = sum(1 for t in res.trades if t.net_pnl > 0)
        wr = stats.wilson(wins, len(rs)) if rs else None
        er = stats.bootstrap_mean(rs, seed=0) if rs else None
        results.append({
            "strategy_id": sid, "name": cls.spec.name, "version": cls.spec.version, "trades": len(rs),
            "win_rate": None if wr is None else [round(wr.estimate, 3), round(wr.lo, 3), round(wr.hi, 3)],
            "expectancy_r": None if er is None else [round(er.estimate, 3), round(er.lo, 3), round(er.hi, 3)],
            "sample_status": "OK" if len(rs) >= 30 else "INSUFFICIENT_SAMPLE",
            "period": [bars.dates[250].isoformat(), bars.dates[-1].isoformat()],
        })
    out = {"symbol": inst.tradingsymbol, "results": results,
           "note": "Single-stock history after costs; small samples are noisy and say little about the future. "
                   "This is a historical estimate, not a prediction."}
    r.set(cache_key, json.dumps(out, default=str), ex=24 * 3600)
    return out


# ---------------------------------------------------------------- Signals


@router.get("/signals")
def signals(db: DbDep, _: UserDep, limit: int = Query(200, le=2000), status_: str | None = Query(None, alias="status")
            ) -> list[dict[str, Any]]:
    q = select(Signal).order_by(Signal.created_at.desc()).limit(limit)
    if status_:
        q = q.where(Signal.status == status_)
    sigs = db.scalars(q).all()
    dec_ids = [s.decision_id for s in sigs if s.decision_id]
    decs = {d.decision_id: d for d in db.scalars(select(RiskDecisionRecord).where(
        RiskDecisionRecord.decision_id.in_(dec_ids)))} if dec_ids else {}
    orders = {o.signal_id: o for o in db.scalars(select(OrderIntent).where(
        OrderIntent.signal_id.in_([s.signal_id for s in sigs])))} if sigs else {}
    out = []
    for s in sigs:
        d = decs.get(s.decision_id) if s.decision_id else None
        o = orders.get(s.signal_id)
        out.append({"signal_id": str(s.signal_id), "date": s.signal_date, "symbol": s.symbol, "action": s.action,
                    "strategy": f"{s.strategy_id} v{s.strategy_version}", "plan": s.plan, "status": s.status,
                    "mode": s.mode, "risk": None if d is None else {
                        "approved": d.approved, "qty": d.approved_qty, "reasons": d.record.get("reasons", []),
                        "binding": (d.record.get("sizing") or {}).get("binding"),
                        "config_version": d.risk_config_version},
                    "order": None if o is None else {"state": o.state, "filled_qty": o.filled_qty, "qty": o.qty,
                                                     "avg_price": o.avg_price, "tag": o.tag}})
    return out


# ---------------------------------------------------------------- Audit log


@router.get("/audit")
def audit_log(db: DbDep, _: UserDep, q: str | None = None, entity: str | None = None,
              before_id: int | None = None, limit: int = Query(100, le=1000)) -> list[dict[str, Any]]:
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if entity:
        stmt = stmt.where(AuditLog.entity == entity)
    if before_id:
        stmt = stmt.where(AuditLog.id < before_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(AuditLog.action.ilike(like), AuditLog.actor.ilike(like), AuditLog.entity_id.ilike(like)))
    return [{"id": a.id, "ts": a.ts, "actor": a.actor, "action": a.action, "entity": a.entity,
             "entity_id": a.entity_id, "mode": a.mode, "before": a.before, "after": a.after, "hash": a.hash[:16]}
            for a in db.scalars(stmt)]


@router.get("/audit/verify")
def audit_verify(db: DbDep, _: UserDep) -> dict[str, Any]:
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    broken = audit.verify_chain(rows)
    return {"rows": len(rows), "intact": broken is None, "first_broken_id": broken, "checked_at": get_clock().now()}


@router.get("/audit/entities")
def audit_entities(db: DbDep, _: UserDep) -> list[str]:
    return sorted(db.scalars(select(AuditLog.entity).distinct()))


# ---------------------------------------------------------------- paper portfolio exposures


@router.get("/portfolio/paper-analysis")
def paper_analysis(db: DbDep, settings: SettingsDep, _: UserDep) -> dict[str, Any]:
    from app.brokers.paper import equity, get_account
    from app.risk.engine import Holding

    acct = get_account(db, settings.paper_capital)
    eq, _pv = equity(db, acct)
    hold = []
    for p in db.scalars(select(PaperPosition).where(PaperPosition.account_id == acct.id)):
        sector = db.scalar(select(IndexConstituent.industry).where(
            IndexConstituent.instrument_token == p.instrument_token).limit(1))
        hold.append(Holding(instrument_token=p.instrument_token, qty=p.qty, price=p.last_price or p.avg_price,
                            stop=p.stop, sector=sector, betas=latest_betas(db, p.instrument_token)))
    _ver, cfg = rcfg.active(db)
    return {"source": "paper", **analyze(db, hold, eq, cfg)}

