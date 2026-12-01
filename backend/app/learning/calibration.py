"""Calibration and predictive-value reports (spec §19, §34): Brier scores and reliability curves where NEXUS outputs a
probability, hit rates where it outputs a label, and rank information coefficients (feature attribution) for the
opportunity-score components. Everything is computed from stored outcomes; nothing is estimated without data.

Kinds:
* ``signal_hit``          strategy hit-rate estimate known at signal time (p_hat) vs target-before-stop outcomes
* ``classifier``          news-classifier confidence vs your eval labels (event type correct)
* ``impact_direction``    Event Impact Engine: realised abnormal-return sign vs expected direction, per confidence/rule
* ``score_forward``       opportunity score / class / components vs forward 10-session excess return (vs NIFTY 50)
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock
from app.db.models import (
    CalibrationMetric,
    EvalLabel,
    EventClassification,
    EventImpact,
    MarketEvent,
    OpportunityScore,
    SignalOutcome,
)
from app.events.impact import abnormal_since, reaction_day
from app.learning import metrics as m
from app.market_data.universe import index_tokens
from app.portfolio.exposure import closes, stock_returns

METHOD = "cal-1.0"
FORWARD = 10
COMPONENTS = ["C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8"]


def _store(db: Session, as_of: date, kind: str, key: str, n: int, details: dict[str, Any],
           brier: float | None = None, mean_pred: float | None = None, hit_rate: float | None = None) -> None:
    db.add(CalibrationMetric(as_of=as_of, kind=kind, key=key[:96], n=n, brier=brier, mean_pred=mean_pred,
                             hit_rate=hit_rate, details=details, method=METHOD, computed_at=get_clock().now()))


def _prob_block(p: list[float], y: list[bool]) -> dict[str, Any]:
    return {"brier": m.brier(p, y), "mean_pred": round(float(np.mean(p)), 4) if p else None,
            "hit_rate": round(float(np.mean(y)), 4) if y else None, "reliability": m.reliability(p, y),
            "baseline_brier": m.brier([float(np.mean(y))] * len(y), y) if y else None}


def signal_hit(db: Session, as_of: date) -> int:
    rows = db.scalars(select(SignalOutcome).where(SignalOutcome.status == "final", SignalOutcome.hit.is_not(None),
                                                  SignalOutcome.p_hat.is_not(None))).all()
    groups: dict[str, list[SignalOutcome]] = defaultdict(list)
    for r in rows:
        groups["all"].append(r)
        groups[f"strategy:{r.strategy_id}"].append(r)
        groups[f"{'accepted' if r.accepted else 'rejected'}"].append(r)
    for key, rs in groups.items():
        p, y = [float(r.p_hat or 0) for r in rs], [bool(r.hit) for r in rs]
        b = _prob_block(p, y)
        _store(db, as_of, "signal_hit", key, len(rs), {**b, "mean_r": round(float(np.mean(
            [r.r_multiple for r in rs if r.r_multiple is not None] or [0])), 4)}, b["brier"], b["mean_pred"],
            b["hit_rate"])
    if not groups:
        _store(db, as_of, "signal_hit", "all", 0, {"note": "no final signal outcomes with a known p_hat yet"})
    return len(rows)


def classifier(db: Session, as_of: date) -> int:
    labels: dict[int, EvalLabel] = {}
    for lab in db.scalars(select(EvalLabel).order_by(EvalLabel.labelled_at)):
        labels[lab.cluster_id] = lab
    p, y, dir_ok = [], [], []
    for cid, lab in labels.items():
        cls = db.scalar(select(EventClassification).where(EventClassification.cluster_id == cid)
                        .order_by(EventClassification.created_at.desc()).limit(1))
        if cls is None:
            continue
        p.append(float(cls.confidence))
        y.append(cls.event_type == lab.event_type)
        dir_ok.append(cls.sentiment == lab.direction)
    if not p:
        _store(db, as_of, "classifier", "event_type", 0, {"note": "no labelled clusters with a classification"})
        return 0
    b = _prob_block(p, y)
    _store(db, as_of, "classifier", "event_type", len(p),
           {**b, "direction_accuracy": round(float(np.mean(dir_ok)), 4), "targets": {"event_type": 0.85,
                                                                                     "direction": 0.75}},
           b["brier"], b["mean_pred"], b["hit_rate"])
    return len(p)


def impact_direction(db: Session, as_of: date) -> int:
    nifty = index_tokens(db, ["NIFTY 50"]).get("NIFTY 50")
    if nifty is None:
        _store(db, as_of, "impact_direction", "all", 0, {"note": "NIFTY 50 not in the instrument master"})
        return 0
    rows = db.execute(select(EventImpact, MarketEvent).join(MarketEvent, MarketEvent.id == EventImpact.event_id)
                      .where(MarketEvent.verification == "CONFIRMED")).all()
    if not rows:
        _store(db, as_of, "impact_direction", "all", 0, {"note": "no assessed events yet"})
        return 0
    start = min(to_date(ev) for _, ev in rows) - timedelta(days=10)
    bench = dict(stock_returns(closes(db, nifty, start, as_of)))
    cache: dict[int, dict[date, float]] = {}
    groups: dict[str, list[bool]] = defaultdict(list)
    for imp, ev in rows:
        d, same = reaction_day(ev)
        days = sorted(x for x in bench if x > d or (same and x == d))
        if len(days) < imp.horizon_days + 1:
            continue  # horizon not elapsed
        if imp.instrument_token not in cache:
            cache[imp.instrument_token] = dict(stock_returns(closes(db, imp.instrument_token, start, as_of)))
        ar = abnormal_since(cache[imp.instrument_token], bench, days[0], imp.horizon_days)
        if ar is None or ar == 0:
            continue
        ok = (ar > 0) == (imp.expected_direction == "positive")
        for key in ("all", f"confidence:{imp.confidence}", f"rule:{imp.rule_id}", f"kind:{ev.kind}"):
            groups[key].append(ok)
    for key, ys in groups.items():
        _store(db, as_of, "impact_direction", key, len(ys), {"hits": int(sum(ys))},
               hit_rate=round(float(np.mean(ys)), 4))
    if not groups:
        _store(db, as_of, "impact_direction", "all", 0, {"note": "no impacts whose horizon has elapsed"})
    return sum(len(v) for k, v in groups.items() if k == "all")


def to_date(ev: MarketEvent) -> date:
    return ev.first_published_at.astimezone(IST).date()


def score_forward(db: Session, as_of: date, lookback_days: int = 180) -> int:
    nifty = index_tokens(db, ["NIFTY 50"]).get("NIFTY 50")
    rows = db.scalars(select(OpportunityScore).where(OpportunityScore.date >= as_of - timedelta(days=lookback_days),
                                                     OpportunityScore.date <= as_of)).all()
    if nifty is None or not rows:
        _store(db, as_of, "score_forward", "all", 0, {"note": "no scores or no NIFTY 50 history yet"})
        return 0
    start = min(r.date for r in rows) - timedelta(days=5)
    bench = closes(db, nifty, start, as_of)
    bdates = [d for d, _ in bench]
    bmap = dict(bench)
    bpos = {d: k for k, d in enumerate(bdates)}
    px: dict[int, dict[date, float]] = {}
    samples: list[tuple[date, OpportunityScore, float]] = []
    for r in rows:
        i = bpos.get(r.date)
        if i is None:
            continue
        if i + FORWARD >= len(bdates):
            continue  # forward window not complete
        d1 = bdates[i + FORWARD]
        if r.instrument_token not in px:
            px[r.instrument_token] = dict(closes(db, r.instrument_token, start, as_of))
        c = px[r.instrument_token]
        if r.date not in c or d1 not in c:
            continue
        excess = (c[d1] / c[r.date] - 1) - (bmap[d1] / bmap[r.date] - 1)
        samples.append((r.date, r, excess))
    if not samples:
        _store(db, as_of, "score_forward", "all", 0, {"note": f"no score has {FORWARD} sessions of future data yet"})
        return 0
    by_class: dict[str, list[float]] = defaultdict(list)
    for _, r, ex in samples:
        by_class[r.classification].append(ex)
    for cls_name, xs in by_class.items():
        _store(db, as_of, "score_forward", f"class:{cls_name}", len(xs),
               {"mean_excess": round(float(np.mean(xs)), 5)}, hit_rate=round(float(np.mean([x > 0 for x in xs])), 4))
    scores = np.asarray([r.score if r.score is not None else np.nan for _, r, _ in samples], float)
    exr = np.asarray([x for _, _, x in samples], float)
    ok = ~np.isnan(scores)
    deciles = []
    if ok.sum() >= 50:
        qs = np.quantile(scores[ok], np.linspace(0, 1, 11))
        for k in range(10):
            sel = ok & (scores >= qs[k]) & ((scores < qs[k + 1]) if k < 9 else (scores <= qs[k + 1]))
            if sel.any():
                deciles.append({"decile": k + 1, "n": int(sel.sum()), "mean_excess": round(float(exr[sel].mean()), 5),
                                "hit_rate": round(float((exr[sel] > 0).mean()), 4)})
    by_date: dict[date, list[tuple[OpportunityScore, float]]] = defaultdict(list)
    for d, r, x in samples:
        by_date[d].append((r, x))
    ics: dict[str, Any] = {}
    for comp in ["score", *COMPONENTS]:
        per_date = []
        for _, items in by_date.items():
            raw = [((r.score if comp == "score" else (r.components.get(comp) or {}).get("value")), x)
                   for r, x in items]
            pairs = [(float(v), float(x)) for v, x in raw if v is not None]
            per_date.append(m.spearman([v for v, _ in pairs], [x for _, x in pairs]) if len(pairs) >= 10 else None)
        ics[comp] = m.mean_ic(per_date)
    _store(db, as_of, "score_forward", "all", len(samples),
           {"forward_sessions": FORWARD, "deciles": deciles, "information_coefficients": ics,
            "note": "IC = Spearman rank correlation per date between the score (or component) and forward excess "
                    "return, averaged; |t| ≥ 2 suggests real predictive value."},
           hit_rate=round(float(np.mean(exr > 0)), 4))
    return len(samples)


def run(db: Session, as_of: date) -> dict[str, int]:
    return {"signal_hit": signal_hit(db, as_of), "classifier": classifier(db, as_of),
            "impact_direction": impact_direction(db, as_of), "score_forward": score_forward(db, as_of)}


def latest(db: Session) -> list[CalibrationMetric]:
    last = db.scalar(select(CalibrationMetric.computed_at).order_by(CalibrationMetric.computed_at.desc()).limit(1))
    if last is None:
        return []
    cutoff = last - timedelta(minutes=10)
    rows = db.scalars(select(CalibrationMetric).where(CalibrationMetric.computed_at >= cutoff)
                      .order_by(CalibrationMetric.kind, CalibrationMetric.key)).all()
    seen: dict[tuple[str, str], CalibrationMetric] = {}
    for r in rows:
        seen[(r.kind, r.key)] = r
    return list(seen.values())

