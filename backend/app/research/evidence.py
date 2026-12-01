"""Evidence bundles for the research agents: keyed facts computed by NEXUS, plus untrusted news text.

Keys are short and stable (``tech.rsi14``, ``fund.roce``, ``score.C3``, ``impacts.0``) so agents can cite them and the
validator can check every citation. Missing data is stated as missing, never filled in.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import IST
from app.db.models import (
    DocumentEntity,
    EventClassification,
    EventImpact,
    FundamentalSnapshot,
    InstitutionalFlow,
    MarketBreadth,
    MarketEvent,
    NewsCluster,
    OpportunityScore,
    Regime,
    SectorMetric,
    TechnicalSnapshot,
)
from app.events import factors as fx
from app.market_data.universe import index_tokens
from app.portfolio.exposure import closes

TECH_KEYS = ["close", "rsi14", "adx14", "atr_pct", "rvol20", "weekly_trend", "dist_from_52w_high_pct",
             "rs63_vs_nifty_pct", "supertrend_dir"]
FUND_KEYS = ["roe", "roce", "debt_equity", "interest_coverage", "pe", "pb", "ev_ebitda", "revenue_cagr_3y",
             "pat_cagr_3y", "cfo_pat_3y", "pat_margin", "revenue_yoy", "pat_yoy"]


def _r(v: Any, d: int = 4) -> Any:
    return round(v, d) if isinstance(v, float) else v


def stock(db: Session, token: int, symbol: str, as_of: date) -> tuple[dict[str, Any], dict[str, str]]:
    ev: dict[str, Any] = {"symbol": symbol, "as_of": as_of.isoformat()}
    snap = db.scalar(select(TechnicalSnapshot).where(TechnicalSnapshot.instrument_token == token,
                                                     TechnicalSnapshot.date <= as_of)
                     .order_by(TechnicalSnapshot.date.desc()).limit(1))
    if snap:
        v = snap.values or {}
        ev["tech.date"] = snap.date.isoformat()
        ev["tech.c1"] = snap.score_c1
        for k in TECH_KEYS:
            if v.get(k) is not None:
                ev[f"tech.{k}"] = _r(v[k])
        ev["tech.structure"] = (v.get("structure") or {}).get("trend")
        ev["tech.setups"] = snap.setups or []
        ev["tech.flags"] = snap.flags or []
    else:
        ev["tech"] = "MISSING: no technical snapshot"
    sc = db.scalar(select(OpportunityScore).where(OpportunityScore.instrument_token == token,
                                                  OpportunityScore.date <= as_of)
                   .order_by(OpportunityScore.date.desc()).limit(1))
    if sc:
        ev["score.total"], ev["score.coverage"], ev["score.classification"] = sc.score, sc.coverage, sc.classification
        for k, c in (sc.components or {}).items():
            ev[f"score.{k}"] = c.get("value") if c.get("value") is not None else f"UNAVAILABLE: {c.get('reason')}"
            if k == "C2" and c.get("n") is not None:
                ev["score.C2.detail"] = {x: c.get(x) for x in ("strategy", "n", "p_lo", "e_lo_r", "state", "reason")
                                         if c.get(x) is not None}
    f = db.scalar(select(FundamentalSnapshot).where(FundamentalSnapshot.instrument_token == token,
                                                    FundamentalSnapshot.as_of <= as_of)
                  .order_by(FundamentalSnapshot.as_of.desc()).limit(1))
    if f:
        ev["fund.as_of"], ev["fund.basis"] = f.as_of.isoformat(), f.basis
        for k in FUND_KEYS:
            if (f.ratios or {}).get(k) is not None:
                ev[f"fund.{k}"] = _r(f.ratios[k])
        for k in ("piotroski", "altman_z", "beneish_m", "accruals"):
            if (f.forensic or {}).get(k) is not None:
                ev[f"fund.forensic.{k}"] = _r(f.forensic[k])
        ev["fund.notes"] = f.notes or []
    else:
        ev["fund"] = "MISSING: no fundamental snapshot (no results imported)"
    for factor in [*fx.config()["factors"], "sector"]:
        s = fx.latest(db, factor, [token]).get(token)
        if s and s.beta is not None:
            ev[f"sens.{factor}"] = {"beta": s.beta, "se": s.se, "n": s.n, "as_of": str(s.as_of)}
    cutoff = datetime.combine(as_of, time(23, 59), IST)
    imps = db.execute(select(EventImpact, MarketEvent).join(MarketEvent, MarketEvent.id == EventImpact.event_id).where(
        EventImpact.instrument_token == token, MarketEvent.first_published_at <= cutoff,
        MarketEvent.first_published_at >= cutoff - timedelta(days=30))
        .order_by(MarketEvent.first_published_at.desc()).limit(8)).all()
    for i, (imp, me) in enumerate(imps):
        ev[f"impacts.{i}"] = {"event": me.headline[:200], "kind": me.kind, "verification": me.verification,
                              "direction": imp.expected_direction, "range": [imp.move_lo, imp.move_hi],
                              "priced_in": imp.priced_in_status, "confidence": imp.confidence,
                              "rule": imp.rule_id, "rule_status": imp.rule_status}
    untrusted: dict[str, str] = {}
    clusters = db.scalars(select(NewsCluster).where(
        NewsCluster.id.in_(select(DocumentEntity.cluster_id).where(DocumentEntity.instrument_token == token)),
        NewsCluster.first_published_at <= cutoff, NewsCluster.first_published_at >= cutoff - timedelta(days=30))
        .order_by(NewsCluster.last_published_at.desc()).limit(8)).all()
    for cl in clusters:
        untrusted[f"news:{cl.id}"] = cl.headline
        cls = db.scalar(select(EventClassification).where(EventClassification.cluster_id == cl.id)
                        .order_by(EventClassification.created_at.desc()).limit(1))
        ev[f"newsmeta.{cl.id}"] = {"verification": cl.verification, "credibility": cl.top_credibility,
                                   "published": cl.first_published_at.isoformat(),
                                   "event_type": cls.event_type if cls else None,
                                   "sentiment": cls.sentiment if cls else None}
    return ev, untrusted


def market(db: Session, as_of: date) -> dict[str, Any]:
    ev: dict[str, Any] = {"as_of": as_of.isoformat()}
    rg = db.scalar(select(Regime).where(Regime.date <= as_of).order_by(Regime.date.desc()).limit(1))
    if rg:
        ev.update({"regime.date": rg.date.isoformat(), "regime.trend": rg.trend, "regime.volatility": rg.volatility,
                   "regime.breadth": rg.breadth, "regime.overlay": rg.overlay,
                   "regime.risk_multiplier": rg.risk_multiplier})
    else:
        ev["regime"] = "MISSING: no regime computed"
    b = db.scalar(select(MarketBreadth).where(MarketBreadth.date <= as_of).order_by(MarketBreadth.date.desc()).limit(1))
    if b:
        ev.update({"breadth.date": b.date.isoformat(), "breadth.advances": b.advances, "breadth.declines": b.declines,
                   "breadth.pct_above_50": b.pct_above_50dma, "breadth.pct_above_200": b.pct_above_200dma,
                   "breadth.new_highs": b.new_52w_highs, "breadth.new_lows": b.new_52w_lows})
    vix_tok = index_tokens(db, ["INDIA VIX"]).get("INDIA VIX")
    if vix_tok:
        v = closes(db, vix_tok, as_of - timedelta(days=12), as_of)
        if v:
            ev["vix.close"] = round(v[-1][1], 2)
            if len(v) >= 6:
                ev["vix.change_5d_pct"] = round(100 * (v[-1][1] / v[-6][1] - 1), 2)
    flows = db.execute(select(InstitutionalFlow.category, func.sum(InstitutionalFlow.net_cr)).where(
        InstitutionalFlow.segment == "CASH", InstitutionalFlow.date > as_of - timedelta(days=7),
        InstitutionalFlow.date <= as_of).group_by(InstitutionalFlow.category)).all()
    for cat, net in flows:
        ev[f"flows.{cat.lower()}_net_7d_cr"] = float(net)
    for name in ("brent", "usdinr", "us10y", "nasdaq", "dxy"):
        s = fx.factor_series(db, name, as_of - timedelta(days=10), as_of)
        if s:
            ev[f"factor.{name}.last_change"] = {"date": s[-1][0].isoformat(), "change": round(s[-1][1], 5)}
    last_sec = db.scalar(select(func.max(SectorMetric.date)).where(SectorMetric.date <= as_of))
    if last_sec:
        for m in db.scalars(select(SectorMetric).where(SectorMetric.date == last_sec)):
            ev[f"sectors.{m.sector}"] = {"quadrant": m.quadrant, "rs": _r(m.rs), "ret_20": _r(m.ret_20)}
    cutoff = datetime.combine(as_of, time(23, 59), IST)
    events = db.scalars(select(MarketEvent).where(MarketEvent.first_published_at <= cutoff,
                                                  MarketEvent.first_published_at >= cutoff - timedelta(days=3),
                                                  MarketEvent.verification == "CONFIRMED")
                        .order_by(MarketEvent.first_published_at.desc()).limit(6)).all()
    for i, e in enumerate(events):
        n = db.scalar(select(func.count()).select_from(EventImpact).where(EventImpact.event_id == e.id)) or 0
        ev[f"events.{i}"] = {"headline": e.headline[:200], "type": e.event_type, "affected": n}
    score_day = db.scalar(select(func.max(OpportunityScore.date)).where(OpportunityScore.date <= as_of))
    dist = dict(db.execute(select(OpportunityScore.classification, func.count())
                           .where(OpportunityScore.date == score_day)
                           .group_by(OpportunityScore.classification)).all())
    if dist:
        ev["scores.distribution"] = dist
    return ev
