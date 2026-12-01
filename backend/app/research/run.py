"""Central Orchestrator for research runs (spec §22.1 #24, §33): ordered steps with timing, outcomes, budgets and a
complete, append-only trail. Every step is recorded (ok / skipped / failed with the error); a failed step never hides
the rest of the run, and AI steps degrade to "unavailable" instead of stopping it.

Steps: data check → event impacts → opportunity scores → shortlist (hard gates + score) → research analyst per
shortlisted stock → trade cards (+ Devil's Advocate) for today's validated-strategy signals → market narrative →
report.
"""

from __future__ import annotations

import time
import traceback
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import contract, llm
from app.audit import log as audit
from app.core.clock import get_clock, to_ist
from app.core.config import get_settings
from app.core.mode import current_mode
from app.db.models import (
    AgentOutput,
    DataQualityIncident,
    FundamentalSnapshot,
    Instrument,
    NewsFetchRun,
    OpportunityScore,
    ResearchReport,
    ResearchRun,
    Signal,
    TechnicalSnapshot,
    TradePlan,
    candles_1d,
)
from app.events import impact
from app.research import evidence as evb
from app.research import plans, reports
from app.scoring import opportunity

RA_AGENT, RA_VERSION, RA_PROMPT = "research_analyst", "1.0.0", "research_analyst_v1"
MN_AGENT, MN_VERSION, MN_PROMPT = "market_narrative", "1.0.0", "market_narrative_v1"
KINDS = ("pre_market", "post_market", "weekly", "manual")


class Run:
    def __init__(self, db: Session, kind: str, triggered_by: str, as_of: date | None = None,
                 api: Any = None) -> None:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        self.db, self.api = db, api
        s = get_settings()
        now = get_clock().now()
        self.row = ResearchRun(kind=kind, status="running", as_of=as_of or to_ist(now).date(), started_at=now,
                               steps=[], budget_inr=Decimal(str(s.research_run_budget_inr)), spent_inr=Decimal("0"),
                               data_as_of={}, versions=self._versions(), summary={}, triggered_by=triggered_by)
        db.add(self.row)
        db.flush()
        audit.append(db, actor=triggered_by, action="research_run_started", entity="research_runs",
                     entity_id=str(self.row.id), mode=current_mode(db).value, after={"kind": kind})
        db.commit()
        self.out: dict[str, Any] = {}

    @staticmethod
    def _versions() -> dict[str, str]:
        from app.events.impact import ENGINE_VERSION
        from app.fundamentals.ratios import FORMULA_VERSION
        from app.risk.engine import ENGINE_VERSION as RISK_VERSION
        from app.technical.engine import ENGINE_VERSION as TECH_VERSION

        return {"score": opportunity.VERSION, "technical": TECH_VERSION, "fundamentals": FORMULA_VERSION,
                "impact": ENGINE_VERSION, "risk": RISK_VERSION, "research_analyst": RA_PROMPT,
                "devils_advocate": plans.DA_PROMPT, "market_narrative": MN_PROMPT,
                "reasoning_model": get_settings().llm_reasoning_model}

    def step(self, name: str, fn: Callable[[], Any], required: bool = False) -> Any:
        started = time.monotonic()
        entry: dict[str, Any] = {"name": name, "started_at": get_clock().now().isoformat()}
        try:
            result = fn()
            self.db.commit()
            skipped = isinstance(result, dict) and "skipped" in result
            entry.update(status="skipped" if skipped else "ok",
                         detail=result if isinstance(result, dict | list | str | int | float) else None)
        except Exception as e:
            self.db.rollback()
            entry.update(status="failed", error=f"{type(e).__name__}: {e}"[:500],
                         trace=traceback.format_exc(limit=3)[-1500:])
            result = None
            if required:
                self._save(entry, started)
                raise
        self._save(entry, started)
        return result

    def _save(self, entry: dict[str, Any], started: float) -> None:
        entry["ms"] = int((time.monotonic() - started) * 1000)
        self.row = self.db.merge(self.row)
        self.row.steps = [*(self.row.steps or []), entry]
        self.row.spent_inr = Decimal(str(round(llm.spent_on_run(self.db, self.row.id), 4)))
        self.db.commit()

    # ---------------------------------------------------------------- steps

    def data_check(self) -> dict[str, Any]:
        db = self.db
        last_bar = db.scalar(select(func.max(candles_1d.c.ts)))
        d = {
            "last_candle": to_ist(last_bar).date().isoformat() if last_bar else None,
            "technical_snapshot": str(db.scalar(select(func.max(TechnicalSnapshot.date))) or ""),
            "fundamental_snapshot": str(db.scalar(select(func.max(FundamentalSnapshot.as_of))) or ""),
            "last_news_fetch": str(db.scalar(select(func.max(NewsFetchRun.started_at))) or ""),
            "open_dq_errors": db.scalar(select(func.count()).select_from(DataQualityIncident).where(
                DataQualityIncident.status == "open", DataQualityIncident.severity == "error")) or 0,
            "llm_configured": get_settings().llm_configured,
        }
        self.row = db.merge(self.row)
        self.row.data_as_of = d
        return d

    def scores(self) -> dict[str, Any]:
        n = opportunity.compute(self.db)
        return {"scored": n}

    def shortlist(self) -> list[dict[str, Any]]:
        from app.api.research import finder

        res = finder(self.db, get_settings(), None, min_c1=0, setup=None, weekly_trend=None, sector=None,  # type: ignore[arg-type]
                     min_rs_rank=0, shortlist=100)
        passed = {r["symbol"] for r in res.get("passed", [])}
        day = res.get("date")
        if day is None:
            self.out["shortlist"] = []
            return []
        rows = self.db.scalars(select(OpportunityScore).where(OpportunityScore.date == day,
                                                              OpportunityScore.score_version == opportunity.VERSION,
                                                              OpportunityScore.score.is_not(None))
                               .order_by(OpportunityScore.score.desc())).all()
        top = [r for r in rows if r.symbol in passed][:get_settings().research_shortlist_size]
        sl = [{"symbol": r.symbol, "token": r.instrument_token, "score": r.score, "classification": r.classification,
               "coverage": r.coverage} for r in top]
        self.out["shortlist"] = sl
        self.out["gates"] = res.get("gates")
        self.out["rejected_count"] = len(res.get("rejected", []))
        return sl

    def research(self) -> dict[str, Any]:
        if self.row.kind == "pre_market":
            return {"skipped": "pre-market reuses the latest post-market research (saves the daily AI budget)"}
        ok = unavailable = 0
        for item in self.out.get("shortlist", []):
            ev, untrusted = evb.stock(self.db, item["token"], item["symbol"], self.row.as_of)
            o = contract.run_agent(self.db, agent=RA_AGENT, version=RA_VERSION, prompt_version=RA_PROMPT,
                                   symbol=item["symbol"], evidence=ev, untrusted=untrusted,
                                   task=f"Assess {item['symbol']} from this evidence.", schema=contract.CONTRACT_SCHEMA,
                                   claim_fields=["findings"], run_id=self.row.id, api=self.api)
            ok += o.status == "ok"
            unavailable += o.status != "ok"
            self.db.commit()
        return {"ok": ok, "unavailable": unavailable}

    def trade_plans(self) -> dict[str, int]:
        since = self.row.as_of - timedelta(days=3)
        sigs = self.db.scalars(select(Signal).where(Signal.signal_date >= since,
                                                    Signal.signal_date <= self.row.as_of)).all()
        done = {p.signal_id for p in self.db.scalars(select(TradePlan))}
        n = 0
        for s in sigs:
            if str(s.signal_id) in done:
                continue
            plans.build(self.db, s, self.row.id, self.api)
            n += 1
            self.db.commit()
        return {"signals": len(sigs), "new_plans": n}

    def narrative(self) -> str:
        ev = evb.market(self.db, self.row.as_of)
        o = contract.run_agent(self.db, agent=MN_AGENT, version=MN_VERSION, prompt_version=MN_PROMPT, symbol=None,
                               evidence=ev, untrusted={}, task="Explain the market backdrop from this evidence.",
                               schema=contract.CONTRACT_SCHEMA, claim_fields=["findings"], run_id=self.row.id,
                               api=self.api, max_tokens=2000)
        self.out["narrative_id"] = o.id
        self.out["market_evidence"] = ev
        return o.status

    def execute(self) -> ResearchRun:
        self.step("data_check", self.data_check, required=True)
        self.step("event_impacts", lambda: impact.run(self.db, self.row.as_of))
        self.step("opportunity_scores", self.scores)
        self.step("shortlist", lambda: {"size": len(self.shortlist())})
        self.step("research_analyst", self.research)
        self.step("trade_plans", self.trade_plans)
        self.step("market_narrative", self.narrative)
        self.step("report", lambda: {"report_id": reports.build(self.db, self.row, self.out).id})
        self.row = self.db.merge(self.row)
        failed = [s["name"] for s in self.row.steps if s["status"] == "failed"]
        ai = self.db.execute(select(AgentOutput.status, func.count()).where(AgentOutput.run_id == self.row.id)
                             .group_by(AgentOutput.status)).all()
        self.row.status = "completed" if not failed else "partial"
        self.row.finished_at = get_clock().now()
        self.row.summary = {"failed_steps": failed, "shortlist": len(self.out.get("shortlist", [])),
                            "agent_outputs": dict(ai), "spent_inr": float(self.row.spent_inr)}
        audit.append(self.db, actor=self.row.triggered_by, action="research_run_finished", entity="research_runs",
                     entity_id=str(self.row.id), mode=current_mode(self.db).value,
                     after={"status": self.row.status, **self.row.summary})
        self.db.commit()
        return self.row


def run(db: Session, kind: str, triggered_by: str = "scheduler", api: Any = None) -> ResearchRun:
    return Run(db, kind, triggered_by, api=api).execute()


def symbol_token(db: Session, symbol: str) -> int | None:
    return db.scalar(select(Instrument.instrument_token).where(Instrument.exchange == "NSE",
                                                               Instrument.tradingsymbol == symbol.upper()))


def latest_reports(db: Session, limit: int = 30) -> list[ResearchReport]:
    return list(db.scalars(select(ResearchReport).order_by(ResearchReport.created_at.desc()).limit(limit)))
