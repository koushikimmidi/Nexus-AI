"""Signal outcomes (spec §34): every signal, accepted or rejected, gets an outcome.

* Filled paper trades: the journal's actual result (R, exit reason, MAE/MFE, slippage vs the planned limit).
* Rejected or unfilled signals: a counterfactual from the daily bars after the signal, using the backtester's
  conservative conventions: the day order fills only if the next session trades at or below the limit (at the open if
  it opens below); stop before target when one bar touches both; gaps through the stop or target fill at the open; time
  stop at the strategy's bar limit, at that bar's close; estimated round-trip costs deducted.

Pending outcomes are re-evaluated each day; final ones are never changed. ``p_hat`` is the strategy's backtest hit
rate known *before* the signal date (for calibration).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock
from app.db.models import (
    Backtest,
    BacktestTrade,
    JournalEntry,
    OpportunityScore,
    OrderIntent,
    Regime,
    RiskDecisionRecord,
    Signal,
    SignalOutcome,
    TradePlan,
    candles_1d,
)
from app.strategies.registry import all_strategies

FINAL = {"final", "no_fill", "invalid"}


@dataclass
class Sim:
    status: str  # pending / final / no_fill / invalid
    entry: float | None = None
    exit: float | None = None
    reason: str | None = None
    bars: int | None = None
    r: float | None = None
    hit: bool | None = None
    mae_r: float | None = None
    mfe_r: float | None = None


def simulate(bars: list[tuple[date, float, float, float, float]], limit: float, stop: float, target: float | None,
             time_stop: int, cost_ps: float = 0.0) -> Sim:
    """``bars`` = (date, open, high, low, close) for sessions *after* the signal date, oldest first."""
    if not bars:
        return Sim("pending")
    _, o, h, lo, c = bars[0]
    if lo > limit:
        return Sim("no_fill")
    entry = min(o, limit)
    risk = entry - stop
    if risk <= 0:
        return Sim("invalid", entry=entry, reason="stop at or above entry")
    at_open = o <= limit
    lows, highs = [lo], [h]
    exit_px: float | None = None
    reason = None
    n = 1
    if lo <= stop:
        exit_px, reason = (o if o <= stop else stop), "stop"
    elif at_open and target is not None and h >= target:
        exit_px, reason = target, "target"
    k = 1
    while exit_px is None and k < len(bars):
        _, o, h, lo, c = bars[k]
        n += 1
        lows.append(lo)
        highs.append(h)
        if o <= stop:
            exit_px, reason = o, "stop_gap"
        elif target is not None and o >= target:
            exit_px, reason = o, "target_gap"
        elif lo <= stop:
            exit_px, reason = stop, "stop"
        elif target is not None and h >= target:
            exit_px, reason = target, "target"
        elif n >= time_stop:
            exit_px, reason = c, "time"
        k += 1
    if exit_px is None:
        if n >= time_stop:
            exit_px, reason = bars[-1][4], "time"
        else:
            return Sim("pending", entry=entry, bars=n)
    r = (exit_px - entry - cost_ps) / risk
    return Sim("final", entry=round(entry, 4), exit=round(exit_px, 4), reason=reason, bars=n, r=round(r, 4),
               hit=reason in ("target", "target_gap"), mae_r=round((min(lows) - entry) / risk, 4),
               mfe_r=round((max(highs) - entry) / risk, 4))


def strategy_hit_rate(db: Session, strategy_id: str, version: str, before: date) -> float | None:
    """Share of winning backtest trades closed before ``before`` (latest finished backtest), as known then."""
    bt = db.scalar(select(Backtest).where(Backtest.strategy_id == strategy_id, Backtest.strategy_version == version,
                                          Backtest.status == "done").order_by(Backtest.finished_at.desc()).limit(1))
    if bt is None:
        return None
    rs = [r for r, in db.execute(select(BacktestTrade.r_multiple).where(BacktestTrade.backtest_id == bt.id,
                                                                        BacktestTrade.exit_date < before))]
    return round(sum(1 for r in rs if r > 0) / len(rs), 4) if len(rs) >= 30 else None


def _bars_after(db: Session, token: int, d: date, n: int) -> list[tuple[date, float, float, float, float]]:
    rows = db.execute(select(candles_1d.c.ts, candles_1d.c.open, candles_1d.c.high, candles_1d.c.low,
                             candles_1d.c.close).where(
        candles_1d.c.instrument_token == token,
        candles_1d.c.ts > datetime.combine(d, time(23, 59), IST)).order_by(candles_1d.c.ts).limit(n)).all()
    return [(ts.astimezone(IST).date(), float(o), float(h), float(lo), float(c)) for ts, o, h, lo, c in rows]


def _context(db: Session, sig: Signal, rec: dict[str, Any]) -> dict[str, Any]:
    sc = db.scalar(select(OpportunityScore).where(OpportunityScore.instrument_token == sig.instrument_token,
                                                  OpportunityScore.date <= sig.signal_date)
                   .order_by(OpportunityScore.date.desc()).limit(1))
    rg = db.scalar(select(Regime).where(Regime.date <= sig.signal_date).order_by(Regime.date.desc()).limit(1))
    plan = db.scalar(select(TradePlan).where(TradePlan.signal_id == str(sig.signal_id)).limit(1))
    da = (plan.plan.get("devils_advocate") if plan else None) or {}
    return {
        "regime": None if rg is None else {"trend": rg.trend, "volatility": rg.volatility},
        "score": None if sc is None else {"score": sc.score, "classification": sc.classification,
                                          "coverage": sc.coverage,
                                          "components": {k: c.get("value") for k, c in sc.components.items()}},
        "risk_failed_rules": [r["id"] for r in rec.get("rules", []) if not r.get("passed")],
        "red_team": {sev: sum(1 for o in da.get("objections", []) if o.get("severity") == sev)
                     for sev in ("high", "medium", "low")} if da.get("objections") is not None else None,
        "plan": sig.plan,
    }


def evaluate(db: Session, as_of: date | None = None) -> dict[str, int]:
    now = get_clock().now()
    counts = {"new": 0, "updated": 0, "final": 0, "pending": 0, "skipped_final": 0}
    for sig in db.scalars(select(Signal).order_by(Signal.signal_date)):
        sid = str(sig.signal_id)
        row = db.get(SignalOutcome, sid)
        if row is not None and row.status in FINAL:
            counts["skipped_final"] += 1
            continue
        dec = db.scalar(select(RiskDecisionRecord).where(RiskDecisionRecord.decision_id == sig.decision_id)) \
            if sig.decision_id else None
        rec = (dec.record if dec else {}) or {}
        accepted = bool(dec and dec.approved)
        cls = all_strategies().get(sig.strategy_id)
        time_stop = int(cls().time_stop) if cls else 20
        p = sig.plan or {}
        cost_ps = float((rec.get("request") or {}).get("est_cost_per_share") or 0)
        intent = db.scalar(select(OrderIntent).where(OrderIntent.signal_id == sig.signal_id).limit(1))
        journal = db.scalar(select(JournalEntry).where(JournalEntry.signal_id == sig.signal_id).limit(1))
        kind = "actual" if intent is not None and (intent.filled_qty or 0) > 0 else "counterfactual"
        if kind == "actual":
            if journal is None:
                sim = Sim("pending", entry=intent.avg_price if intent else None)
            else:
                sim = Sim("final", entry=journal.entry_price, exit=journal.exit_price, reason=journal.exit_reason,
                          bars=journal.bars_held, r=journal.r_multiple,
                          hit=journal.exit_reason in ("target", "target_gap"), mae_r=journal.mae_r,
                          mfe_r=journal.mfe_r)
        elif p.get("limit") is None or p.get("stop") is None:
            sim = Sim("invalid", reason="plan lacks limit or stop")
        else:
            sim = simulate(_bars_after(db, sig.instrument_token, sig.signal_date, time_stop + 1), float(p["limit"]),
                           float(p["stop"]), None if p.get("target") is None else float(p["target"]), time_stop,
                           cost_ps)
        slip = None
        if kind == "actual" and sim.entry and p.get("limit"):
            slip = round((sim.entry - float(p["limit"])) / float(p["limit"]) * 100, 4)
        values = dict(symbol=sig.symbol, instrument_token=sig.instrument_token, strategy_id=sig.strategy_id,
                      strategy_version=sig.strategy_version, signal_date=sig.signal_date, accepted=accepted,
                      kind=kind, status=sim.status, hit=sim.hit, r_multiple=sim.r, exit_reason=sim.reason,
                      bars_held=sim.bars, mae_r=sim.mae_r, mfe_r=sim.mfe_r, entry_price=sim.entry,
                      exit_price=sim.exit, slippage_pct=slip, evaluated_at=now)
        if row is None:
            row = SignalOutcome(signal_id=sid, context=_context(db, sig, rec),
                                p_hat=strategy_hit_rate(db, sig.strategy_id, sig.strategy_version, sig.signal_date),
                                **values)
            db.add(row)
            counts["new"] += 1
        else:
            for k, v in values.items():
                setattr(row, k, v)
            counts["updated"] += 1
        counts["final" if sim.status in FINAL else "pending"] += 1
    db.flush()
    return counts


def recent(db: Session, days: int = 90) -> list[SignalOutcome]:
    since = get_clock().now().date() - timedelta(days=days)
    return list(db.scalars(select(SignalOutcome).where(SignalOutcome.signal_date >= since)
                           .order_by(SignalOutcome.signal_date.desc())))
