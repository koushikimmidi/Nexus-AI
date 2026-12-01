"""Opportunity score ``score-1.0`` (docs/SCORING.md, spec §21.4). Deterministic; weights v0 are UNVALIDATED.

Each component C1–C8 is 0–100 or UNAVAILABLE (with the reason). Unavailable weight is redistributed proportionally
across available components and ``coverage = Σ available weights / 100`` is stored; coverage < 0.70 caps the
classification at Watchlist. A score ranks research attention; it never authorises a trade.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock
from app.core.config import get_settings
from app.db.models import (
    Backtest,
    BacktestTrade,
    DocumentEntity,
    EventClassification,
    FundamentalSnapshot,
    IndexConstituent,
    IndustryBreadth,
    Instrument,
    NewsCluster,
    OpportunityScore,
    Regime,
    SectorMetric,
    TechnicalSnapshot,
    candles_1d,
)
from app.events import factors as fx
from app.events import impact
from app.quant.stats import bootstrap_mean, wilson
from app.strategies.registry import all_strategies

VERSION = "score-1.0"
WEIGHTS = {"C1": 20.0, "C2": 20.0, "C3": 15.0, "C4": 10.0, "C5": 10.0, "C6": 10.0, "C7": 7.5, "C8": 7.5}
NAMES = {"C1": "Technical setup", "C2": "Historical validation", "C3": "Regime & sector", "C4": "Event alignment",
         "C5": "Fundamental quality", "C6": "News & corporate events", "C7": "Institutional",
         "C8": "Liquidity & volatility"}
SETUP_TO_STRATEGY = {"volume_breakout": "volume_breakout", "trend_pullback": "trend_pullback",
                     "squeeze_release_up": "bb_squeeze_expansion"}
VALIDATED_STATES = {"OOS_VALIDATED", "PAPER_TRADING", "PAPER_VALIDATED", "LIVE_ELIGIBLE", "LIVE"}
REGIME_FIT = {"suited": 100.0, "neutral": 50.0, "unsuited": 0.0}
RRG = {"leading": 100.0, "improving": 70.0, "weakening": 40.0, "lagging": 10.0}
CRED_W = {"primary": 1.0, "tier1": 0.8, "established": 0.65, "secondary": 0.5, "social": 0.0}
TARGET_ATR_PCT = 2.5


def clip(x: float) -> float:
    return min(100.0, max(0.0, x))


def lin(x: float, a: float, b: float) -> float:
    return clip(100 * (x - a) / (b - a))


def classify(score: float | None, coverage: float) -> str:
    if score is None:
        return "Unscored"
    label = "High priority" if score >= 85 else "Strong" if score >= 75 else "Watchlist" if score >= 65 \
        else "Weak" if score >= 50 else "Reject"
    if coverage < 0.70 and label in ("High priority", "Strong"):
        return "Watchlist"
    return label


def combine(components: dict[str, dict[str, Any]]) -> tuple[float | None, float]:
    avail = {k: c["value"] for k, c in components.items() if c.get("value") is not None}
    if not avail:
        return None, 0.0
    w = sum(WEIGHTS[k] for k in avail)
    score = sum(WEIGHTS[k] * v for k, v in avail.items()) / w
    return round(score, 1), round(w / 100, 3)


def _c(value: float | None, **detail: Any) -> dict[str, Any]:
    return {"value": None if value is None else round(float(value), 1), **detail}


# ------------------------------------------------------------------ components


def c2_for_strategy(db: Session, strategy_id: str, as_of: date) -> dict[str, Any]:
    """SCORING.md C2 from the latest finished backtest's trades that closed before the decision date."""
    from app.backtesting.service import current_state

    cls = all_strategies().get(strategy_id)
    if cls is None:
        return _c(0.0, reason=f"unknown strategy {strategy_id}")
    bt = db.scalar(select(Backtest).where(Backtest.strategy_id == strategy_id, Backtest.status == "done",
                                          Backtest.strategy_version == cls.spec.version)
                   .order_by(Backtest.finished_at.desc()).limit(1))
    if bt is None:
        return _c(0.0, strategy=strategy_id, n=0, reason="INSUFFICIENT_SAMPLE: no finished backtest")
    rs = [r for r, in db.execute(select(BacktestTrade.r_multiple).where(BacktestTrade.backtest_id == bt.id,
                                                                        BacktestTrade.exit_date < as_of))]
    n = len(rs)
    state = current_state(db, strategy_id, cls.spec.version)
    if n < 30:
        return _c(0.0, strategy=strategy_id, n=n, state=state, reason="INSUFFICIENT_SAMPLE (n < 30)")
    p_lo = wilson(sum(1 for r in rs if r > 0), n).lo
    e_lo = bootstrap_mean(rs, confidence=0.90).lo  # 5th percentile of the bootstrap mean
    val = clip(0.5 * lin(e_lo, -0.1, 0.4) + 0.3 * lin(p_lo, 0.35, 0.60) + 0.2 * lin(n, 30, 200))
    if state not in VALIDATED_STATES:
        val *= 0.5
    return _c(val, strategy=strategy_id, n=n, p_lo=round(p_lo, 4), e_lo_r=round(e_lo, 4), state=state,
              backtest_id=str(bt.id))


def c3(db: Session, snap: TechnicalSnapshot, industry: str | None, regime: Regime | None,
       sector_rows: dict[str, SectorMetric], all_rs: list[float], strategy_id: str | None) -> dict[str, Any]:
    parts: dict[str, Any] = {}
    if regime is not None:
        suit = (all_strategies()[strategy_id].spec.regime_suitability if strategy_id in all_strategies()
                else {"strong_bullish": "suited", "weak_bullish": "neutral", "sideways": "neutral",
                      "weak_bearish": "unsuited", "strong_bearish": "unsuited"})
        parts["regime_fit"] = REGIME_FIT.get(suit.get(regime.trend, "neutral"), 50.0)
    sidx = fx.sector_index_for(industry)
    sm = sector_rows.get(sidx or "")
    if sm is not None and sm.rs is not None and all_rs:
        parts["sector_rs"] = 100.0 * sum(1 for v in all_rs if v < sm.rs) / len(all_rs)
    if sm is not None and sm.quadrant:
        parts["rrg"] = RRG.get(sm.quadrant.lower(), 50.0)
    if industry:
        b = db.scalar(select(IndustryBreadth).where(IndustryBreadth.industry == industry,
                                                    IndustryBreadth.date <= snap.date)
                      .order_by(IndustryBreadth.date.desc()).limit(1))
        if b is not None and b.pct_above_50dma is not None:
            parts["breadth"] = lin(b.pct_above_50dma, 30, 70)
    w = {"regime_fit": 0.4, "sector_rs": 0.25, "rrg": 0.2, "breadth": 0.15}
    if not parts:
        return _c(None, reason="no regime or sector data")
    val = sum(w[k] * v for k, v in parts.items()) / sum(w[k] for k in parts)
    return _c(clip(val), parts={k: round(v, 1) for k, v in parts.items()}, sector_index=sidx,
              partial=len(parts) < 4)


def c6(db: Session, token: int, as_of: date, classifier_active: bool) -> dict[str, Any]:
    """Company-scoped classified news in the last 10 sessions (≈14 days), credibility- and recency-weighted."""
    if not classifier_active:
        return _c(None, reason="no news classifications (Anthropic key not configured or classifier idle)")
    cutoff = datetime.combine(as_of, time(23, 59), IST)
    rows = db.execute(select(NewsCluster, EventClassification).join(
        EventClassification, EventClassification.cluster_id == NewsCluster.id).where(
        NewsCluster.id.in_(select(DocumentEntity.cluster_id).where(DocumentEntity.instrument_token == token)),
        NewsCluster.first_published_at <= cutoff,
        NewsCluster.first_published_at >= cutoff - timedelta(days=90))).all()
    latest: dict[int, tuple[NewsCluster, EventClassification]] = {}
    for cl, ec in rows:
        if cl.id not in latest or ec.created_at > latest[cl.id][1].created_at:
            latest[cl.id] = (cl, ec)
    s, items = 0.0, 0
    for cl, ec in latest.values():
        if ec.injection_suspected:
            continue
        if ec.event_type == "company.fraud_governance" and cl.verification == "CONFIRMED":
            return _c(0.0, reason="confirmed governance/fraud event within 90 days", cluster_id=cl.id)
        age_days = (cutoff - cl.first_published_at).total_seconds() / 86400
        if age_days > 14:
            continue
        sessions = age_days * 5 / 7
        w = CRED_W.get(cl.top_credibility, 0.5) * 0.5 ** (sessions / 3)
        s += w * {"positive": 1, "negative": -1}.get(ec.sentiment, 0)
        items += 1
    s = max(-2.0, min(2.0, s))
    return _c(50 + 25 * s, items=items, s=round(s, 3))


def c8(db: Session, token: int, as_of: date, atr_pct: float | None, target_atr: float) -> dict[str, Any]:
    rows = db.execute(select(candles_1d.c.open, candles_1d.c.close, candles_1d.c.volume).where(
        candles_1d.c.instrument_token == token, candles_1d.c.ts <= datetime.combine(as_of, time(23, 59), IST))
        .order_by(candles_1d.c.ts.desc()).limit(61)).all()[::-1]
    if len(rows) < 21:
        return _c(None, reason="fewer than 21 daily bars")
    mtv = float(np.median([c * v for _, c, v in rows[-20:]]))
    liq = lin(math.log10(mtv), 7, 9) if mtv > 0 else 0.0
    vol = clip(100 - abs((atr_pct or 0) - target_atr) / target_atr * 100) if atr_pct is not None else None
    gaps = [abs(rows[k][0] / rows[k - 1][1] - 1) > 0.03 for k in range(1, len(rows)) if rows[k - 1][1]]
    gap = 100 - lin(sum(gaps) / len(gaps), 0.05, 0.25) if gaps else None
    parts = {"liq": liq, "vol": vol, "gap": gap}
    w = {"liq": 0.5, "vol": 0.3, "gap": 0.2}
    avail = {k: v for k, v in parts.items() if v is not None}
    val = sum(w[k] * v for k, v in avail.items()) / sum(w[k] for k in avail)
    return _c(clip(val), parts={k: None if v is None else round(v, 1) for k, v in parts.items()},
              median_traded_value_cr=round(mtv / 1e7, 2), target_atr_pct=target_atr)


# ------------------------------------------------------------------ run


def compute(db: Session, as_of: date | None = None, tokens: list[int] | None = None) -> int:
    as_of = as_of or db.scalar(select(func.max(TechnicalSnapshot.date)))
    if as_of is None:
        return 0
    q = select(TechnicalSnapshot, Instrument.tradingsymbol).join(
        Instrument, Instrument.instrument_token == TechnicalSnapshot.instrument_token).where(
        TechnicalSnapshot.date == as_of, Instrument.segment != "INDICES")
    if tokens is not None:
        q = q.where(TechnicalSnapshot.instrument_token.in_(tokens))
    snaps = db.execute(q).all()
    if not snaps:
        return 0
    toks = [s.instrument_token for s, _ in snaps]
    industries = dict(db.execute(select(IndexConstituent.instrument_token, IndexConstituent.industry).where(
        IndexConstituent.instrument_token.in_(toks), IndexConstituent.industry.is_not(None))).all())
    regime = db.scalar(select(Regime).where(Regime.date <= as_of).order_by(Regime.date.desc()).limit(1))
    last_sec = db.scalar(select(func.max(SectorMetric.date)).where(SectorMetric.date <= as_of))
    sector_rows = {m.sector: m for m in db.scalars(select(SectorMetric).where(SectorMetric.date == last_sec))} \
        if last_sec else {}
    all_rs = [m.rs for m in sector_rows.values() if m.rs is not None]
    fund: dict[int, FundamentalSnapshot] = {}
    for f in db.scalars(select(FundamentalSnapshot).where(FundamentalSnapshot.instrument_token.in_(toks),
                                                          FundamentalSnapshot.as_of <= as_of)
                        .order_by(FundamentalSnapshot.as_of)):
        fund[f.instrument_token] = f
    classifier_active = get_settings().llm_configured or bool(db.scalar(select(EventClassification.id).where(
        EventClassification.created_at >= get_clock().now() - timedelta(days=10)).limit(1)))
    c2_cache: dict[str, dict[str, Any]] = {}
    now = get_clock().now()
    eod = datetime.combine(as_of, time(23, 59), IST)
    for snap, sym in snaps:
        tok = snap.instrument_token
        fired = [SETUP_TO_STRATEGY[s] for s in (snap.setups or []) if s in SETUP_TO_STRATEGY]
        comps: dict[str, dict[str, Any]] = {}
        comps["C1"] = _c(snap.score_c1, engine=snap.engine_version) if snap.score_c1 is not None else \
            _c(None, reason="technical snapshot has no C1")
        if fired:
            best = max((c2_cache.setdefault(sid, c2_for_strategy(db, sid, as_of)) for sid in fired),
                       key=lambda c: c["value"] or 0)
            comps["C2"] = best
        else:
            comps["C2"] = _c(0.0, reason="no registered setup fired on the last closed bar")
        comps["C3"] = c3(db, snap, industries.get(tok), regime, sector_rows, all_rs, fired[0] if fired else None)
        c4v, parts = impact.c4(db, tok, eod)
        comps["C4"] = _c(c4v, events=len(parts), contributions=parts[:10])
        fs = fund.get(tok)
        comps["C5"] = _c(fs.score_c5, as_of=str(fs.as_of)) if fs and fs.score_c5 is not None else \
            _c(None, reason="no fundamental snapshot" if fs is None else "C5 unavailable (see fundamentals notes)")
        comps["C6"] = c6(db, tok, as_of, classifier_active)
        comps["C7"] = _c(fs.score_c7, as_of=str(fs.as_of)) if fs and fs.score_c7 is not None else \
            _c(None, reason="no institutional data (deals / shareholding files)")
        comps["C8"] = c8(db, tok, as_of, (snap.values or {}).get("atr_pct"), TARGET_ATR_PCT)
        for k, c in comps.items():
            c["weight"], c["name"] = WEIGHTS[k], NAMES[k]
        score, coverage = combine(comps)
        values = {"instrument_token": tok, "date": as_of, "score_version": VERSION, "symbol": sym, "score": score,
                  "classification": classify(score, coverage), "coverage": coverage, "components": comps,
                  "computed_at": now}
        stmt = insert(OpportunityScore).values(**values)
        db.execute(stmt.on_conflict_do_update(
            index_elements=["instrument_token", "date", "score_version"],
            set_={k: stmt.excluded[k] for k in ("symbol", "score", "classification", "coverage", "components",
                                                "computed_at")}))
    db.flush()
    return len(snaps)


def latest_for(db: Session, token: int) -> OpportunityScore | None:
    return db.scalar(select(OpportunityScore).where(OpportunityScore.instrument_token == token,
                                                    OpportunityScore.score_version == VERSION)
                     .order_by(OpportunityScore.date.desc()).limit(1))
