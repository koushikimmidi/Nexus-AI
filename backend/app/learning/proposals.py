"""Controlled improvement proposals (spec §34): the system may *propose*, never silently change.

Generated:
* ``strategy_state`` → DEGRADED when strategy health says DEGRADED for a strategy in paper or live states.
* ``rule_status`` → DECAYING when a VALIDATED transmission rule's realised hit rate falls below 45% over ≥ 20 impacts.
* ``score_weights`` when a component-wise logistic model of forward outcomes beats the v0 score's own logistic
  mapping by ≥ 5% Brier on the later 30% of dates (time split), with ≥ 300 samples (SCORING.md validation plan).

Decisions need your authenticator code and are audited. Approving a strategy or rule proposal applies that status
change through the normal state machine; approving a weight proposal records the decision and the exact config to
deploy as a new score version (deployment stays a versioned, reversible change).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.backtesting.service import change_state
from app.core.clock import get_clock
from app.db.models import CalibrationMetric, ImprovementProposal, OpportunityScore, TransmissionRule
from app.learning import metrics as m
from app.learning.calibration import COMPONENTS, FORWARD
from app.learning.drift import latest_health
from app.scoring.opportunity import VERSION, WEIGHTS

PAPER_OR_LIVE = {"PAPER_TRADING", "PAPER_VALIDATED", "LIVE_ELIGIBLE", "LIVE"}
RULE_MIN_N, RULE_MIN_HIT = 20, 0.45
WEIGHT_MIN_N, WEIGHT_MIN_GAIN = 300, 0.05


class ProposalError(ValueError):
    pass


def _open(db: Session, kind: str, target: str) -> ImprovementProposal | None:
    return db.scalar(select(ImprovementProposal).where(ImprovementProposal.kind == kind,
                                                       ImprovementProposal.target == target,
                                                       ImprovementProposal.status == "proposed"))


def _add(db: Session, kind: str, target: str, proposal: dict[str, Any], evidence: dict[str, Any]) -> bool:
    if _open(db, kind, target) is not None:
        return False
    db.add(ImprovementProposal(created_at=get_clock().now(), kind=kind, target=target, proposal=proposal,
                               evidence=evidence, status="proposed"))
    return True


def strategy_proposals(db: Session) -> int:
    n = 0
    for h in latest_health(db):
        if h.status == "DEGRADED" and h.state in PAPER_OR_LIVE:
            n += _add(db, "strategy_state", f"{h.strategy_id}@{h.version}",
                      {"from": h.state, "to": "DEGRADED", "effect": "stops new signals until re-validated"},
                      {"n_live": h.n_live, "mean_r_live": h.mean_r_live, "mean_r_backtest": h.mean_r_backtest,
                       "p_degraded": h.p_degraded, "consecutive_losses": h.consecutive_losses, "reasons": h.reasons,
                       "health_id": h.id})
    return n


def rule_proposals(db: Session) -> int:
    n = 0
    last = db.scalar(select(CalibrationMetric.computed_at).where(CalibrationMetric.kind == "impact_direction")
                     .order_by(CalibrationMetric.computed_at.desc()).limit(1))
    if last is None:
        return 0
    rows = db.scalars(select(CalibrationMetric).where(CalibrationMetric.kind == "impact_direction",
                                                      CalibrationMetric.computed_at == last,
                                                      CalibrationMetric.key.like("rule:%"))).all()
    for r in rows:
        rid = r.key.split(":", 1)[1]
        rule = db.scalar(select(TransmissionRule).where(TransmissionRule.rule_id == rid,
                                                        TransmissionRule.status == "VALIDATED"))
        if rule and r.n >= RULE_MIN_N and r.hit_rate is not None and r.hit_rate < RULE_MIN_HIT:
            n += _add(db, "rule_status", f"{rid}@{rule.version}", {"from": "VALIDATED", "to": "DECAYING"},
                      {"realised_hit_rate": r.hit_rate, "n": r.n, "metric_id": r.id})
    return n


def weight_proposal(db: Session, as_of: date) -> dict[str, Any]:
    """SCORING.md validation plan, simplified to a deterministic time-split logistic comparison."""
    from app.market_data.universe import index_tokens
    from app.portfolio.exposure import closes

    nifty = index_tokens(db, ["NIFTY 50"]).get("NIFTY 50")
    rows = db.scalars(select(OpportunityScore).where(OpportunityScore.score_version == VERSION,
                                                     OpportunityScore.date <= as_of,
                                                     OpportunityScore.score.is_not(None))
                      .order_by(OpportunityScore.date)).all()
    if nifty is None or len(rows) < WEIGHT_MIN_N:
        return {"status": "insufficient", "n": len(rows), "need": WEIGHT_MIN_N}
    start = rows[0].date - timedelta(days=5)
    bench = closes(db, nifty, start, as_of)
    bd = [d for d, _ in bench]
    bm = dict(bench)
    pos = {d: k for k, d in enumerate(bd)}
    px: dict[int, dict[date, float]] = {}
    feats, y, base, dates = [], [], [], []
    for r in rows:
        i = pos.get(r.date)
        if i is None or i + FORWARD >= len(bd):
            continue
        d1 = bd[i + FORWARD]
        if r.instrument_token not in px:  # load each stock's closes once
            px[r.instrument_token] = dict(closes(db, r.instrument_token, start, as_of))
        c = px[r.instrument_token]
        if r.date not in c or d1 not in c:
            continue
        ex = (c[d1] / c[r.date] - 1) - (bm[d1] / bm[r.date] - 1)
        comps = [(r.components.get(k) or {}).get("value") for k in COMPONENTS]
        feats.append([1.0] + [(v if v is not None else 50.0) / 100 for v in comps]
                 + [1.0 if v is None else 0.0 for v in comps])
        base.append([1.0, float(r.score or 0) / 100])
        y.append(1.0 if ex > 0 else 0.0)
        dates.append(r.date)
    if len(y) < WEIGHT_MIN_N:
        return {"status": "insufficient", "n": len(y), "need": WEIGHT_MIN_N}
    cut_date = sorted(set(dates))[int(len(set(dates)) * 0.7)]
    tr = np.array([d < cut_date for d in dates])
    xa, ba, ya = np.asarray(feats), np.asarray(base), np.asarray(y)
    if tr.sum() < 100 or (~tr).sum() < 50:
        return {"status": "insufficient", "n": len(y), "note": "not enough dates for a time split"}
    wc = m.logistic_fit(xa[tr], ya[tr])
    wb = m.logistic_fit(ba[tr], ya[tr])
    bc = m.brier(list(m.logistic_predict(xa[~tr], wc)), list(ya[~tr]))
    bb = m.brier(list(m.logistic_predict(ba[~tr], wb)), list(ya[~tr]))
    result = {"status": "evaluated", "n_train": int(tr.sum()), "n_test": int((~tr).sum()), "split_date": str(cut_date),
              "brier_candidate": bc, "brier_v0": bb}
    if bc is None or bb is None or bb == 0:
        return result
    gain = (bb - bc) / bb
    result["gain"] = round(gain, 4)
    coefs = np.clip(wc[1:1 + len(COMPONENTS)], 0, None)
    if gain >= WEIGHT_MIN_GAIN and coefs.sum() > 0:
        new = {k: round(float(c / coefs.sum() * 100), 1) for k, c in zip(COMPONENTS, coefs, strict=True)}
        _add(db, "score_weights", f"{VERSION}→candidate",
             {"current": WEIGHTS, "proposed": new,
              "deploy": "add as a new version in config (e.g. score-1.1) and switch after paper review; roll back by "
                        "switching the active version"},
             result)
        result["proposed"] = new
    return result


def run(db: Session, as_of: date) -> dict[str, Any]:
    return {"strategy": strategy_proposals(db), "rules": rule_proposals(db), "weights": weight_proposal(db, as_of)}


def decide(db: Session, pid: int, decision: str, actor: str, mode: str, note: str | None) -> ImprovementProposal:
    p = db.get(ImprovementProposal, pid)
    if p is None:
        raise ProposalError("proposal not found")
    if p.status != "proposed":
        raise ProposalError(f"proposal already {p.status}")
    if decision not in ("approved", "rejected"):
        raise ProposalError("decision must be approved or rejected")
    applied: dict[str, Any] = {}
    if decision == "approved" and p.kind == "strategy_state":
        sid, ver = p.target.split("@", 1)
        try:
            applied["state"] = change_state(db, sid, ver, p.proposal["to"], actor, mode)
        except PermissionError as e:
            raise ProposalError(f"state change refused by the gate check: {e}") from None
    elif decision == "approved" and p.kind == "rule_status":
        rid, ver = p.target.split("@", 1)
        rule = db.get(TransmissionRule, (rid, ver))
        if rule is None:
            raise ProposalError("rule not found")
        rule.status, rule.status_reason, rule.status_at = p.proposal["to"], f"approved proposal {p.id}", \
            get_clock().now()
        applied["rule_status"] = rule.status
    elif decision == "approved" and p.kind == "score_weights":
        applied["note"] = "decision recorded; deploy the proposed weights as a new score version to take effect"
    p.status, p.decided_by, p.decided_at, p.decision_note = decision, actor, get_clock().now(), note
    audit.append(db, actor=actor, action="proposal_decided", entity="improvement_proposals", entity_id=str(p.id),
                 mode=mode, before={"status": "proposed"},
                 after={"status": decision, "kind": p.kind, "target": p.target, "applied": applied, "note": note})
    return p


def by_status(db: Session) -> dict[str, list[ImprovementProposal]]:
    out: dict[str, list[ImprovementProposal]] = defaultdict(list)
    for p in db.scalars(select(ImprovementProposal).order_by(ImprovementProposal.created_at.desc()).limit(200)):
        out[p.status].append(p)
    return out
