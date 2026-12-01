"""Learning loop: signal outcomes, calibration, strategy health, input drift, improvement proposals (Phase 13)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.api.deps import DbDep, SettingsDep, UserDep
from app.core.clock import get_clock, to_ist
from app.core.logging import get_logger
from app.core.mode import current_mode
from app.core.security import decrypt, verify_totp
from app.learning import calibration, drift, outcomes, proposals
from app.learning import jobs as learning_jobs

router = APIRouter(tags=["learning"])
log = get_logger("api.learning")


def _run() -> None:
    try:
        learning_jobs.run()
    except Exception as e:  # background task: log, never crash the API
        log.error("learning.run_failed", error=str(e)[:300])


def get_learning_runner() -> Callable[[], None]:
    return _run


RunnerDep = Annotated[Callable[[], None], Depends(get_learning_runner)]


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    totp: str = Field(min_length=6, max_length=6)
    note: str | None = Field(None, max_length=500)


@router.get("/learning/outcomes")
def signal_outcomes(db: DbDep, _: UserDep, days: int = Query(90, ge=1, le=730)) -> list[dict[str, Any]]:
    return [{"signal_id": o.signal_id, "symbol": o.symbol, "strategy": o.strategy_id, "date": o.signal_date,
             "accepted": o.accepted, "kind": o.kind, "status": o.status, "hit": o.hit, "r": o.r_multiple,
             "exit_reason": o.exit_reason, "bars": o.bars_held, "mae_r": o.mae_r, "mfe_r": o.mfe_r,
             "slippage_pct": o.slippage_pct, "p_hat": o.p_hat, "context": o.context}
            for o in outcomes.recent(db, days)]


@router.get("/learning/calibration")
def calibration_latest(db: DbDep, _: UserDep) -> list[dict[str, Any]]:
    return [{"kind": c.kind, "key": c.key, "n": c.n, "brier": c.brier, "mean_pred": c.mean_pred,
             "hit_rate": c.hit_rate, "details": c.details, "as_of": c.as_of, "method": c.method}
            for c in calibration.latest(db)]


@router.get("/learning/health")
def health(db: DbDep, _: UserDep) -> dict[str, Any]:
    today = to_ist(get_clock().now()).date()
    return {"strategies": [{"strategy": h.strategy_id, "version": h.version, "state": h.state, "status": h.status,
                            "n_live": h.n_live, "mean_r_live": h.mean_r_live, "n_backtest": h.n_backtest,
                            "mean_r_backtest": h.mean_r_backtest, "z": h.z, "p_degraded": h.p_degraded,
                            "consecutive_losses": h.consecutive_losses, "slippage": h.slippage, "reasons": h.reasons,
                            "as_of": h.as_of} for h in drift.latest_health(db)],
            "input_drift": drift.input_drift(db, today)}


@router.get("/learning/proposals")
def list_proposals(db: DbDep, _: UserDep) -> dict[str, list[dict[str, Any]]]:
    return {k: [{"id": p.id, "created_at": p.created_at, "kind": p.kind, "target": p.target, "proposal": p.proposal,
                 "evidence": p.evidence, "status": p.status, "decided_by": p.decided_by, "decided_at": p.decided_at,
                 "note": p.decision_note} for p in v] for k, v in proposals.by_status(db).items()}


@router.post("/learning/proposals/{pid}/decision")
def decide(pid: int, body: DecisionIn, db: DbDep, user: UserDep, settings: SettingsDep) -> dict[str, Any]:
    if not verify_totp(decrypt(settings.secret_key.get_secret_value(), user.totp_secret_enc, "totp"), body.totp):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "invalid authenticator code")
    try:
        p = proposals.decide(db, pid, body.decision, user.username, current_mode(db).value, body.note)
    except proposals.ProposalError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND if "not found" in str(e) else status.HTTP_409_CONFLICT,
                            str(e)) from None
    return {"id": p.id, "status": p.status}


@router.post("/learning/run", status_code=status.HTTP_202_ACCEPTED)
def run_now(_: UserDep, bg: BackgroundTasks, runner: RunnerDep) -> dict[str, str]:
    bg.add_task(runner)
    return {"status": "queued"}
