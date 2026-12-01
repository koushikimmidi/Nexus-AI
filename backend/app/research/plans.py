"""Trade Decision Engine (spec §23): a deterministic trade card for each validated-strategy signal.

The card is assembled from the signal, the strategy specification, the signed Risk Engine decision already recorded
for that signal (quantity, sizing, rules), the opportunity score and the research evidence; the Devil's Advocate's
objections are attached. Cards *document* decisions: they do not change what the paper desk executes (orders still go
signal → Risk Engine → Execution), and a score never authorises a trade.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import contract
from app.core.clock import get_clock
from app.db.models import (
    AgentOutput,
    IndexConstituent,
    Instrument,
    Regime,
    RiskDecisionRecord,
    Signal,
    TradePlan,
)
from app.research import evidence as evb
from app.scoring import opportunity
from app.strategies.registry import all_strategies

DA_AGENT, DA_VERSION, DA_PROMPT = "devils_advocate", "1.0.0", "devils_advocate_v1"


def card(db: Session, sig: Signal) -> dict[str, Any]:
    p = sig.plan or {}
    cls = all_strategies().get(sig.strategy_id)
    spec = cls.spec if cls else None
    inst = db.scalar(select(Instrument).where(Instrument.instrument_token == sig.instrument_token))
    dec = db.scalar(select(RiskDecisionRecord).where(RiskDecisionRecord.decision_id == sig.decision_id)) \
        if sig.decision_id else None
    rec = (dec.record if dec else {}) or {}
    sizing = rec.get("sizing") or {}
    req = rec.get("request") or {}
    entry, stop, target = p.get("limit"), p.get("stop"), p.get("target")
    qty = int(rec.get("approved_qty") or 0)
    cost_ps = float(req.get("est_cost_per_share") or 0)
    risk_ps = (entry - stop) if entry is not None and stop is not None else None
    rr = None
    if risk_ps and target is not None and entry is not None:
        rr = round(((target - entry) - cost_ps) / (risk_ps + cost_ps), 2)
    regime = db.scalar(select(Regime).where(Regime.date <= sig.signal_date).order_by(Regime.date.desc()).limit(1))
    sc = opportunity.latest_for(db, sig.instrument_token)
    sector = db.scalar(select(IndexConstituent.industry).where(
        IndexConstituent.instrument_token == sig.instrument_token, IndexConstituent.industry.is_not(None)).limit(1))
    return {
        "company": inst.name if inst else None, "symbol": sig.symbol, "instrument_token": sig.instrument_token,
        "signal_id": str(sig.signal_id), "signal_timestamp": sig.created_at.isoformat(), "action": sig.action,
        "strategy": sig.strategy_id, "strategy_version": sig.strategy_version, "mode": sig.mode,
        "regime": None if regime is None else {"trend": regime.trend, "volatility": regime.volatility,
                                               "date": regime.date.isoformat()},
        "opportunity_score": None if sc is None else {"score": sc.score, "classification": sc.classification,
                                                      "coverage": sc.coverage, "date": sc.date.isoformat(),
                                                      "components": {k: c.get("value") for k, c in
                                                                     sc.components.items()}},
        "entry": entry, "entry_zone": [stop, entry] if stop is not None else None,
        "order_type": "LIMIT (day order, next session)",
        "stop_loss": stop, "stop_basis": spec.stop_rule if spec else None,
        "targets": {"T1": target, "T2": None, "T3": None,
                    "basis": spec.target_rule if spec else None,
                    "note": "the strategy defines a single target; T2/T3 not specified"},
        "trailing": spec.trailing_rule if spec else None,
        "time_stop_bars": int(cls().time_stop) if cls else None,
        "quantity": qty, "capital_required": round(qty * entry, 2) if entry else None,
        "max_planned_loss_inr": round(qty * (risk_ps + cost_ps), 2) if risk_ps is not None else None,
        "max_planned_loss_pct": sizing.get("risk_pct"),
        "est_cost_per_share": cost_ps, "rr_after_costs": rr,
        "holding_horizon": f"up to {int(cls().time_stop)} sessions" if cls else None,
        "sector": sector,
        "risk_decision": None if dec is None else {
            "decision_id": str(dec.decision_id), "approved": dec.approved, "approved_qty": dec.approved_qty,
            "binding": sizing.get("binding"), "reasons": rec.get("reasons"), "config_version": dec.risk_config_version,
            "failed_rules": [r["id"] for r in rec.get("rules", []) if not r.get("passed")]},
        "status": sig.status, "selected_because": p.get("reason"),
        "data_timestamps": {"signal_date": sig.signal_date.isoformat(),
                            "score_date": sc.date.isoformat() if sc else None},
    }


def build(db: Session, sig: Signal, run_id: int | None, api: Any = None) -> TradePlan:
    c = card(db, sig)
    ev, untrusted = evb.stock(db, sig.instrument_token, sig.symbol, sig.signal_date)
    plan_ev = {f"plan.{k}": v for k, v in c.items() if k in (
        "entry", "stop_loss", "targets", "quantity", "rr_after_costs", "max_planned_loss_inr", "strategy",
        "regime", "risk_decision", "time_stop_bars")}
    approved = bool((c.get("risk_decision") or {}).get("approved"))
    if not approved:  # a rejected signal is not a proposed trade: no red-team spend
        c["devils_advocate"] = {"status": "not run", "reason": "the Risk Engine rejected this signal"}
        c["invalidation_conditions"] = []
        c["evidence_keys"] = sorted(ev)
        row = TradePlan(run_id=run_id, signal_id=str(sig.signal_id), symbol=sig.symbol,
                        instrument_token=sig.instrument_token, plan=c, red_team_output_id=None,
                        created_at=get_clock().now())
        db.add(row)
        db.flush()
        return row
    red = contract.run_agent(
        db, agent=DA_AGENT, version=DA_VERSION, prompt_version=DA_PROMPT, symbol=sig.symbol,
        evidence={**ev, **plan_ev}, untrusted=untrusted,
        task=f"Build the strongest evidence-based case against this {sig.action} paper trade in {sig.symbol}.",
        schema=contract.RED_TEAM_SCHEMA, claim_fields=["objections", "disconfirming_evidence"], run_id=run_id,
        critical=False, api=api)
    c["devils_advocate"] = red.output if red.status == "ok" else {"status": "unavailable", "reason": red.reason}
    ai_conditions = red.output.get("invalidation_conditions") if red.status == "ok" else None
    stop_condition = [f"daily close below the stop ({c['stop_loss']})"] if c.get("stop_loss") is not None else []
    c["invalidation_conditions"] = ai_conditions or stop_condition
    c["evidence_keys"] = sorted(ev)
    row = TradePlan(run_id=run_id, signal_id=str(sig.signal_id), symbol=sig.symbol,
                    instrument_token=sig.instrument_token, plan=c, red_team_output_id=red.id,
                    created_at=get_clock().now())
    db.add(row)
    db.flush()
    return row


def latest_red_team(db: Session, symbol: str) -> AgentOutput | None:
    return db.scalar(select(AgentOutput).where(AgentOutput.agent == DA_AGENT, AgentOutput.symbol == symbol)
                     .order_by(AgentOutput.created_at.desc()).limit(1))
