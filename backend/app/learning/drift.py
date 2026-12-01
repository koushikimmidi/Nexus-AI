"""Drift and degradation detection (spec §27, §34).

* Strategy health: live (paper) R-multiples vs the strategy's backtest distribution (one-sided normal test), the
  consecutive-loss streak (RISK_RULES L05) and execution slippage vs the plan. Counterfactual outcomes of rejected or
  unfilled signals are reported separately and never mixed into the live sample.
* Input drift: Population Stability Index of each score component, latest day vs the previous 60 days.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.backtesting.service import current_state
from app.core.clock import get_clock
from app.db.models import Backtest, BacktestTrade, JournalEntry, OpportunityScore, SignalOutcome, StrategyHealth
from app.learning import metrics as m
from app.strategies.registry import all_strategies

MIN_LIVE_FOR_TEST = 20
WATCH_N = 10
WATCH_GAP_R = 0.3
LOSS_STREAK = 5
P_DEGRADED = 0.05
COMPONENTS = ["C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8"]


def strategy_health(db: Session, as_of: date) -> list[StrategyHealth]:
    out = []
    now = get_clock().now()
    for sid, cls in sorted(all_strategies().items()):
        ver = cls.spec.version
        state = current_state(db, sid, ver)
        live = [float(j.r_multiple or 0) for j in db.scalars(select(JournalEntry).where(
            JournalEntry.strategy_id == sid, JournalEntry.r_multiple.is_not(None)).order_by(JournalEntry.closed_at))]
        bt = db.scalar(select(Backtest).where(Backtest.strategy_id == sid, Backtest.strategy_version == ver,
                                              Backtest.status == "done").order_by(Backtest.finished_at.desc()).limit(1))
        back = [float(r) for r, in db.execute(
            select(BacktestTrade.r_multiple).where(BacktestTrade.backtest_id == bt.id))] if bt else []
        cf = [float(o.r_multiple or 0) for o in db.scalars(select(SignalOutcome).where(
            SignalOutcome.strategy_id == sid, SignalOutcome.kind == "counterfactual", SignalOutcome.status == "final",
            SignalOutcome.r_multiple.is_not(None)))]
        slips = [float(o.slippage_pct or 0) for o in db.scalars(select(SignalOutcome).where(
            SignalOutcome.strategy_id == sid, SignalOutcome.slippage_pct.is_not(None)))]
        z, p = m.degradation_test(live, back) if live and back else (None, None)
        streak = m.consecutive_losses(live)
        reasons: list[str] = []
        status = "OK"
        if not live:
            status = "INSUFFICIENT"
            reasons.append("no closed paper trades yet")
        if back and live and len(live) >= MIN_LIVE_FOR_TEST and p is not None and p < P_DEGRADED:
            status = "DEGRADED"
            reasons.append(f"live mean R {np.mean(live):.2f} below backtest {np.mean(back):.2f} (one-sided p = {p})")
        elif back and len(live) >= WATCH_N and np.mean(live) < np.mean(back) - WATCH_GAP_R:
            status = "WATCH"
            reasons.append(f"live mean R trails backtest by more than {WATCH_GAP_R}R (n = {len(live)}, not yet "
                           "significant)")
        if streak >= LOSS_STREAK:
            status = "DEGRADED" if status == "DEGRADED" else "WATCH"
            reasons.append(f"{streak} consecutive losses (L05 threshold {LOSS_STREAK})")
        if not back:
            reasons.append("no finished backtest to compare against")
        row = StrategyHealth(
            as_of=as_of, strategy_id=sid, version=ver, state=state, n_live=len(live),
            mean_r_live=round(float(np.mean(live)), 4) if live else None, n_backtest=len(back),
            mean_r_backtest=round(float(np.mean(back)), 4) if back else None, z=z, p_degraded=p,
            consecutive_losses=streak,
            slippage={"n": len(slips), "mean_pct": round(float(np.mean(slips)), 4) if slips else None,
                      "p90_pct": round(float(np.percentile(slips, 90)), 4) if slips else None,
                      "counterfactual_n": len(cf),
                      "counterfactual_mean_r": round(float(np.mean(cf)), 4) if cf else None},
            status=status, reasons=reasons, computed_at=now)
        db.add(row)
        out.append(row)
    db.flush()
    return out


def input_drift(db: Session, as_of: date, reference_days: int = 60) -> dict[str, Any]:
    last = db.scalar(select(func.max(OpportunityScore.date)).where(OpportunityScore.date <= as_of))
    if last is None:
        return {"note": "no scores yet"}
    cur = db.scalars(select(OpportunityScore).where(OpportunityScore.date == last)).all()
    since = last - timedelta(days=reference_days)
    ref = db.scalars(select(OpportunityScore).where(OpportunityScore.date < last,
                                                    OpportunityScore.date >= since)).all()
    out: dict[str, Any] = {"date": last.isoformat(), "reference_days": reference_days, "components": {}}
    for comp in ["score", *COMPONENTS]:
        def val(r: OpportunityScore, c: str = comp) -> float | None:
            return r.score if c == "score" else (r.components.get(c) or {}).get("value")

        p = m.psi([v for r in ref if (v := val(r)) is not None], [v for r in cur if (v := val(r)) is not None])
        out["components"][comp] = {"psi": p, "flag": None if p is None else
                                   "significant" if p > 0.25 else "moderate" if p > 0.10 else "stable"}
    return out


def latest_health(db: Session) -> list[StrategyHealth]:
    last = db.scalar(select(func.max(StrategyHealth.computed_at)))
    if last is None:
        return []
    return list(db.scalars(select(StrategyHealth).where(StrategyHealth.computed_at == last)
                           .order_by(StrategyHealth.strategy_id)))
