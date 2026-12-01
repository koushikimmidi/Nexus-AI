"""Opportunity scores, research runs, reports, agent outputs and trade cards (Phase 12)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DbDep, UserDep
from app.core.logging import get_logger
from app.db.models import AgentOutput, OpportunityScore, ResearchReport, ResearchRun, TradePlan
from app.db.session import new_session
from app.research import run as research_run
from app.scoring import opportunity

router = APIRouter(tags=["reports"])
log = get_logger("api.reports")


def _start(kind: str, user: str) -> None:
    try:
        with new_session() as db:
            research_run.run(db, kind, triggered_by=user)
    except Exception as e:  # background task: log, never crash the API
        log.error("research.run_failed", error=str(e)[:300])


def get_runner() -> Callable[[str, str], None]:
    return _start


RunnerDep = Annotated[Callable[[str, str], None], Depends(get_runner)]


class RunIn(BaseModel):
    kind: str = Field("manual", pattern="^(pre_market|post_market|weekly|manual)$")


def _score_out(s: OpportunityScore) -> dict[str, Any]:
    return {"symbol": s.symbol, "date": s.date, "score": s.score, "classification": s.classification,
            "coverage": s.coverage, "components": s.components, "version": s.score_version}


@router.get("/scores/latest")
def scores_latest(db: DbDep, _: UserDep, limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
    day = db.scalar(select(func.max(OpportunityScore.date))
                    .where(OpportunityScore.score_version == opportunity.VERSION))
    if day is None:
        return {"date": None, "rows": [], "weights": opportunity.WEIGHTS}
    rows = db.scalars(select(OpportunityScore).where(OpportunityScore.date == day,
                                                     OpportunityScore.score_version == opportunity.VERSION)
                      .order_by(OpportunityScore.score.desc().nulls_last()).limit(limit)).all()
    return {"date": day, "rows": [_score_out(r) for r in rows], "weights": opportunity.WEIGHTS,
            "note": "Weights v0 are UNVALIDATED. Coverage < 0.70 caps the class at Watchlist. A score never "
                    "authorises a trade."}


@router.get("/scores/{symbol}")
def score_symbol(symbol: str, db: DbDep, _: UserDep) -> dict[str, Any]:
    tok = research_run.symbol_token(db, symbol)
    if tok is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "symbol not found")
    s = opportunity.latest_for(db, tok)
    return {"symbol": symbol.upper(), "score": None if s is None else _score_out(s), "weights": opportunity.WEIGHTS}


@router.post("/research-runs", status_code=status.HTTP_202_ACCEPTED)
def start_run(body: RunIn, user: UserDep, bg: BackgroundTasks, runner: RunnerDep) -> dict[str, str]:
    bg.add_task(runner, body.kind, user.username)
    return {"status": "queued", "kind": body.kind}


@router.get("/research-runs")
def runs(db: DbDep, _: UserDep, limit: int = Query(20, ge=1, le=200)) -> list[dict[str, Any]]:
    return [{"id": r.id, "kind": r.kind, "status": r.status, "as_of": r.as_of, "started_at": r.started_at,
             "finished_at": r.finished_at, "spent_inr": float(r.spent_inr), "budget_inr": float(r.budget_inr),
             "summary": r.summary, "steps": [{k: s.get(k) for k in ("name", "status", "ms", "error")}
                                             for s in r.steps or []]}
            for r in db.scalars(select(ResearchRun).order_by(ResearchRun.id.desc()).limit(limit))]


@router.get("/research-runs/{run_id}")
def run_detail(run_id: int, db: DbDep, _: UserDep) -> dict[str, Any]:
    r = db.get(ResearchRun, run_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "run not found")
    outs = db.scalars(select(AgentOutput).where(AgentOutput.run_id == run_id)).all()
    return {"id": r.id, "kind": r.kind, "status": r.status, "as_of": r.as_of, "steps": r.steps,
            "data_as_of": r.data_as_of, "versions": r.versions, "summary": r.summary,
            "spent_inr": float(r.spent_inr), "budget_inr": float(r.budget_inr), "triggered_by": r.triggered_by,
            "agent_outputs": [{"id": o.id, "agent": o.agent, "symbol": o.symbol, "status": o.status,
                               "reason": o.reason, "dropped": len(o.dropped_claims or []),
                               "evidence_hash": o.evidence_hash} for o in outs]}


@router.get("/reports")
def reports(db: DbDep, _: UserDep, limit: int = Query(30, ge=1, le=200)) -> list[dict[str, Any]]:
    return [{"id": r.id, "kind": r.kind, "title": r.title, "as_of": r.as_of, "created_at": r.created_at,
             "run_id": r.run_id} for r in research_run.latest_reports(db, limit)]


@router.get("/reports/{report_id}")
def report(report_id: int, db: DbDep, _: UserDep) -> dict[str, Any]:
    r = db.get(ResearchReport, report_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "report not found")
    return {"id": r.id, "kind": r.kind, "title": r.title, "as_of": r.as_of, "created_at": r.created_at,
            "run_id": r.run_id, "sections": r.sections}


@router.get("/agents/outputs")
def agent_outputs(db: DbDep, _: UserDep, symbol: str | None = None, agent: str | None = None,
                  limit: int = Query(10, ge=1, le=100)) -> list[dict[str, Any]]:
    q = select(AgentOutput)
    if symbol:
        q = q.where(AgentOutput.symbol == symbol.upper())
    if agent:
        q = q.where(AgentOutput.agent == agent)
    return [{"id": o.id, "run_id": o.run_id, "agent": o.agent, "prompt_version": o.prompt_version,
             "symbol": o.symbol, "status": o.status, "reason": o.reason, "output": o.output,
             "dropped_claims": o.dropped_claims, "evidence_hash": o.evidence_hash, "created_at": o.created_at}
            for o in db.scalars(q.order_by(AgentOutput.created_at.desc()).limit(limit))]


@router.get("/plans")
def trade_plans(db: DbDep, _: UserDep, symbol: str | None = None,
                limit: int = Query(30, ge=1, le=200)) -> list[dict[str, Any]]:
    q = select(TradePlan)
    if symbol:
        q = q.where(TradePlan.symbol == symbol.upper())
    return [{"id": p.id, "run_id": p.run_id, "signal_id": p.signal_id, "symbol": p.symbol, "plan": p.plan,
             "created_at": p.created_at} for p in db.scalars(q.order_by(TradePlan.created_at.desc()).limit(limit))]
