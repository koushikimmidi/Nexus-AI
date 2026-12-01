"""Risk Centre endpoints: active config (TOTP-gated changes), decision simulator, decision log, holdings analysis."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from app.api.deps import DbDep, SettingsDep, UserDep
from app.brokers.kite import session as ks
from app.brokers.kite.gateway import KiteError, KiteSessionExpired
from app.core.mode import current_mode
from app.core.security import decrypt, verify_totp
from app.db.models import RiskConfigVersion, RiskDecisionRecord
from app.portfolio.analysis import analyze
from app.portfolio.context import UnknownSymbol, enrich, holdings_portfolio, paper_portfolio_placeholder
from app.risk import config as rcfg
from app.risk import service as risk_service
from app.risk.engine import Action

router = APIRouter(tags=["risk"])


class ConfigChangeIn(BaseModel):
    config: dict[str, Any]
    reason: str = Field(min_length=10, max_length=500)
    totp: str = Field(min_length=6, max_length=8)
    confirm: Literal["I UNDERSTAND"]


class CheckIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=64)
    action: Action = "BUY_TO_OPEN_LONG"
    entry: float | None = Field(None, gt=0)
    stop: float | None = Field(None, gt=0)
    target: float | None = Field(None, gt=0)
    strategy_id: str | None = None
    overrides: dict[str, Any] = {}


@router.get("/risk/config")
def get_config(db: DbDep, _: UserDep) -> dict[str, Any]:
    version, cfg = rcfg.active(db)
    return {"version": version, "config": cfg.model_dump(), "defaults": rcfg.DEFAULT.model_dump(),
            "schema": rcfg.RiskConfig.model_json_schema()}


@router.get("/risk/config/history")
def config_history(db: DbDep, _: UserDep) -> list[dict[str, Any]]:
    rows = db.scalars(select(RiskConfigVersion).order_by(RiskConfigVersion.version.desc())).all()
    return [{"version": r.version, "created_at": r.created_at, "created_by": r.created_by, "reason": r.reason}
            for r in rows]


@router.post("/risk/config")
def change_config(body: ConfigChangeIn, db: DbDep, user: UserDep, settings: SettingsDep) -> dict[str, Any]:
    if not verify_totp(decrypt(settings.secret_key.get_secret_value(), user.totp_secret_enc, "totp"), body.totp):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid TOTP code")
    try:
        new = rcfg.RiskConfig.model_validate(body.config)
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, exc.errors(include_url=False)) from None
    try:
        version = rcfg.save_new_version(db, new, user.username, body.reason, current_mode(db).value)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    return {"version": version}


@router.post("/risk/check")
def risk_check(body: CheckIn, db: DbDep, _: UserDep) -> dict[str, Any]:
    """Simulator: what would the Risk Engine decide for this order against the (empty) paper portfolio?"""
    blocked = {"mode", "strategy_state", "instrument_token"} & set(body.overrides)
    if blocked:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"cannot override {sorted(blocked)}")
    try:
        req = enrich(db, body.symbol, body.action, body.entry, body.stop, body.target, "PAPER", body.strategy_id,
                     **body.overrides)
    except (UnknownSymbol, KeyError) as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, exc.errors(include_url=False)) from None
    record = risk_service.decide(db, req, paper_portfolio_placeholder(), source="simulator")
    return record


@router.get("/risk/decisions")
def decisions(db: DbDep, _: UserDep, limit: int = Query(50, le=500)) -> list[dict[str, Any]]:
    rows = db.scalars(select(RiskDecisionRecord).order_by(RiskDecisionRecord.created_at.desc()).limit(limit)).all()
    return [{"decision_id": str(r.decision_id), "created_at": r.created_at, "symbol": r.symbol, "action": r.action,
             "mode": r.mode, "approved": r.approved, "approved_qty": r.approved_qty,
             "risk_config_version": r.risk_config_version, "source": r.source,
             "reasons": r.record.get("reasons", [])} for r in rows]


@router.get("/portfolio/analysis")
def portfolio_analysis(db: DbDep, settings: SettingsDep, _: UserDep) -> dict[str, Any]:
    gw = ks.gateway_for(db, settings)
    if gw is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Zerodha not connected today; holdings analysis needs Kite")
    try:
        holdings = gw.holdings()
        margins = gw.margins()
    except KiteSessionExpired:
        raise HTTPException(status.HTTP_409_CONFLICT, "Kite session expired; log in again") from None
    except KiteError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    cash = float(((margins.get("equity") or {}).get("available") or {}).get("live_balance") or 0.0)
    pf, positions = holdings_portfolio(db, holdings, cash)
    _ver, cfg = rcfg.active(db)
    return {"source": "kite", **analyze(db, positions, pf.capital, cfg)}
