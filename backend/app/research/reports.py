"""Research reports (spec §31 #15): deterministic sections first, AI sections clearly marked and cited.

Each section carries ``source`` = deterministic | ai. AI sections keep their citations (evidence keys) and list any
claims the validator dropped; when AI is unavailable the section says why. Reports are append-only.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock
from app.db.models import (
    AgentOutput,
    EventImpact,
    JournalEntry,
    MarketEvent,
    OpportunityScore,
    PaperPosition,
    ResearchReport,
    ResearchRun,
    TradePlan,
    TransmissionRule,
)
from app.scoring import opportunity

TITLES = {"pre_market": "Pre-market brief", "post_market": "Post-market review", "weekly": "Weekly review",
          "manual": "Research run"}


def _ai(o: AgentOutput | None) -> dict[str, Any]:
    if o is None:
        return {"status": "not run"}
    if o.status != "ok":
        return {"status": "unavailable", "reason": o.reason}
    out = o.output or {}
    return {"status": "ok", "findings": out.get("findings", []), "risks": out.get("risks", []),
            "recommendation": out.get("recommendation"), "uncertainty": out.get("uncertainty"),
            "missing_data": out.get("missing_data", []), "sub_scores": out.get("sub_scores", []),
            "dropped_claims": len(o.dropped_claims or []), "injection_suspected": out.get("injection_suspected"),
            "agent_output_id": o.id, "llm_usage": out.get("llm_usage")}


def build(db: Session, run: ResearchRun, out: dict[str, Any]) -> ResearchReport:
    as_of = run.as_of
    cutoff = datetime.combine(as_of, time(23, 59), IST)
    sections: list[dict[str, Any]] = []
    plans = db.scalars(select(TradePlan).where(TradePlan.run_id == run.id)).all()
    sections.append({"id": "summary", "title": "Summary", "source": "deterministic", "data": {
        "kind": run.kind, "as_of": as_of.isoformat(), "data_as_of": run.data_as_of,
        "shortlist_size": len(out.get("shortlist", [])), "trade_cards": len(plans),
        "rejected_by_gates": out.get("rejected_count"), "gates": out.get("gates")}})
    sections.append({"id": "market", "title": "Market backdrop (computed)", "source": "deterministic",
                     "data": out.get("market_evidence") or {}})
    nar = db.get(AgentOutput, out["narrative_id"]) if out.get("narrative_id") else None
    sections.append({"id": "narrative", "title": "Market narrative (AI, cited)", "source": "ai", "data": _ai(nar)})
    events = db.scalars(select(MarketEvent).where(MarketEvent.first_published_at <= cutoff,
                                                  MarketEvent.first_published_at >= cutoff - timedelta(days=3))
                        .order_by(MarketEvent.first_published_at.desc()).limit(10)).all()
    ev_rows = []
    for e in events:
        imps = db.scalars(select(EventImpact).where(EventImpact.event_id == e.id).order_by(EventImpact.order)
                          .limit(6)).all()
        ev_rows.append({"headline": e.headline, "kind": e.kind, "verification": e.verification,
                        "published": e.first_published_at.isoformat(),
                        "affected": [{"symbol": i.symbol, "direction": i.expected_direction,
                                      "range": [i.move_lo, i.move_hi], "priced_in": i.priced_in_status,
                                      "confidence": i.confidence, "rule": i.rule_id} for i in imps]})
    sections.append({"id": "events", "title": "Events & impacts (last 3 days)", "source": "deterministic",
                     "data": ev_rows})
    ra: dict[str | None, AgentOutput | None] = {o.symbol: o for o in db.scalars(select(AgentOutput).where(
        AgentOutput.run_id == run.id, AgentOutput.agent == "research_analyst"))}
    if run.kind == "pre_market":  # pre-market reuses the latest research per symbol
        for item in out.get("shortlist", []):
            ra.setdefault(item["symbol"], db.scalar(select(AgentOutput).where(
                AgentOutput.agent == "research_analyst", AgentOutput.symbol == item["symbol"])
                .order_by(AgentOutput.id.desc()).limit(1)))
    rows = []
    for item in out.get("shortlist", []):
        sc = db.scalar(select(OpportunityScore).where(OpportunityScore.instrument_token == item["token"],
                                                      OpportunityScore.score_version == opportunity.VERSION)
                       .order_by(OpportunityScore.date.desc()).limit(1))
        rows.append({**{k: v for k, v in item.items() if k != "token"},
                     "components": {k: {"value": c.get("value"), "reason": c.get("reason")}
                                    for k, c in (sc.components or {}).items()} if sc else {},
                     "research": _ai(ra.get(item["symbol"]))})
    sections.append({"id": "shortlist", "title": "Shortlist (hard gates passed, ranked by opportunity score)",
                     "source": "deterministic",
                     "data": {"rows": rows, "note": "A rank directs research attention; it never authorises a trade."}})
    sections.append({"id": "plans", "title": "Trade cards (validated-strategy signals)", "source": "deterministic",
                     "data": [p.plan for p in plans] or {
                         "note": "No signals: only strategies in OOS_VALIDATED or later produce signals, and none "
                                 "qualified in this window."}})
    if run.kind in ("post_market", "weekly", "manual"):
        week = cutoff - timedelta(days=7)
        closed = db.scalars(select(JournalEntry).where(JournalEntry.closed_at >= week,
                                                       JournalEntry.closed_at <= cutoff)).all()
        sections.append({"id": "paper", "title": "Paper trading (last 7 days)", "source": "deterministic", "data": {
            "open_positions": db.scalar(select(func.count()).select_from(PaperPosition)
                                        .where(PaperPosition.qty != 0)) or 0,
            "closed_trades": len(closed),
            "net_pnl": round(sum(float(j.net_pnl or 0) for j in closed), 2),
            "r_multiples": [round(float(j.r_multiple), 2) for j in closed if j.r_multiple is not None]}})
    if run.kind in ("weekly", "manual"):
        from app.learning import calibration as cal
        from app.learning import drift
        from app.learning import proposals as props

        sections.append({"id": "learning", "title": "Learning loop: calibration, health, proposals",
                         "source": "deterministic", "data": {
                             "calibration": [{"kind": c.kind, "key": c.key, "n": c.n, "brier": c.brier,
                                              "hit_rate": c.hit_rate} for c in cal.latest(db)],
                             "strategy_health": {h.strategy_id: {"status": h.status, "n_live": h.n_live,
                                                                 "reasons": h.reasons}
                                                 for h in drift.latest_health(db)},
                             "open_proposals": [{"id": p.id, "kind": p.kind, "target": p.target}
                                                for p in props.by_status(db).get("proposed", [])]}})
        sections.append({"id": "rules", "title": "Transmission rules", "source": "deterministic", "data": [
            {"rule": t.rule_id, "status": t.status, "reason": t.status_reason}
            for t in db.scalars(select(TransmissionRule).order_by(TransmissionRule.rule_id))]})
    missing = []
    if not run.data_as_of.get("last_candle"):
        missing.append("no market candles stored (connect Zerodha and backfill)")
    if not run.data_as_of.get("fundamental_snapshot"):
        missing.append("no fundamentals (import results files)")
    if not run.data_as_of.get("llm_configured"):
        missing.append("AI sections unavailable (no Anthropic key)")
    unavailable = db.scalar(select(func.count()).select_from(AgentOutput).where(
        AgentOutput.run_id == run.id, AgentOutput.status != "ok")) or 0
    if unavailable:
        missing.append(f"{unavailable} AI analyses unavailable in this run (budget, key or outage)")
    sections.append({"id": "missing", "title": "Missing data & limitations", "source": "deterministic",
                     "data": missing})
    run = db.merge(run)
    sections.append({"id": "audit", "title": "Run audit", "source": "deterministic", "data": {
        "run_id": run.id, "versions": run.versions, "steps": [{k: s.get(k) for k in ("name", "status", "ms", "error")}
                                                             for s in run.steps or []],
        "budget_inr": float(run.budget_inr), "spent_inr": float(run.spent_inr)}})
    rep = ResearchReport(run_id=run.id, kind=run.kind, title=f"{TITLES[run.kind]} · {as_of.isoformat()}",
                         as_of=as_of, sections=sections, created_at=get_clock().now())
    db.add(rep)
    db.flush()
    return rep
