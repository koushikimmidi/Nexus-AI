"""Strategy Laboratory endpoints: registry, state gates, backtest requests and results."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from app.api.deps import DbDep, RedisDep, SettingsDep, UserDep
from app.audit import log as audit
from app.backtesting.engine import BacktestConfig
from app.backtesting.service import change_state, code_commit, current_state, gate_check, sync_registry
from app.core.bus import EventBus
from app.core.clock import get_clock
from app.core.mode import current_mode
from app.core.security import decrypt, verify_totp
from app.db.models import Backtest, BacktestTrade, StrategyState
from app.strategies.base import STATES, spec_dict
from app.strategies.registry import all_strategies, get

router = APIRouter(tags=["strategies"])


class BacktestIn(BaseModel):
    strategy_id: str
    params: dict[str, float] = {}
    universe: str = "NIFTY 500"
    start: date
    end: date
    kind: Literal["single", "is_oos", "walk_forward"] = "single"
    capital: float = Field(200_000, gt=10_000, le=1e9)
    risk_pct: float = Field(0.5, gt=0, le=2.0)
    max_positions: int = Field(8, ge=1, le=50)
    seed: int = 0
    wf_grid: dict[str, list[float]] | None = None

    @model_validator(mode="after")
    def _dates(self) -> BacktestIn:
        if self.end <= self.start:
            raise ValueError("end must be after start")
        return self


class StateIn(BaseModel):
    state: str
    totp: str | None = Field(None, pattern=r"^\d{6}$")  # required for LIVE_ELIGIBLE / LIVE (real money)


LIVE_TARGETS = ("LIVE_ELIGIBLE", "LIVE")


@router.get("/strategies")
def strategies(db: DbDep, _: UserDep) -> list[dict[str, Any]]:
    sync_registry(db)
    out = []
    for sid, cls in sorted(all_strategies().items()):
        out.append({**spec_dict(cls.spec), "state": current_state(db, sid, cls.spec.version)})
    return out


@router.get("/strategies/{sid}/gates")
def gates(sid: str, db: DbDep, _: UserDep) -> dict[str, Any]:
    cls = _cls(sid)
    order = list(STATES)
    cur = current_state(db, sid, cls.spec.version)
    nxt = order[order.index(cur) + 1] if cur in order and order.index(cur) + 1 < len(order) else None
    unmet, evidence = gate_check(db, sid, cls.spec.version, nxt) if nxt else ([], {})
    history = db.scalars(select(StrategyState).where(StrategyState.strategy_id == sid)
                         .order_by(StrategyState.id)).all()
    return {"state": cur, "next": nxt, "unmet": unmet, "evidence": evidence,
            "history": [{"state": h.state, "at": h.changed_at, "by": h.changed_by} for h in history]}


@router.post("/strategies/{sid}/state")
def set_state(sid: str, body: StateIn, db: DbDep, user: UserDep, settings: SettingsDep) -> dict[str, str]:
    cls = _cls(sid)
    if body.state in LIVE_TARGETS:
        unmet, _ = gate_check(db, sid, cls.spec.version, body.state)
        if unmet:  # gates first: nothing changes either way, and the reasons are what you need to see
            raise HTTPException(status.HTTP_409_CONFLICT, "; ".join(unmet))
        if not body.totp or not verify_totp(
                decrypt(settings.secret_key.get_secret_value(), user.totp_secret_enc, "totp"), body.totp):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"{body.state} needs a valid TOTP code")
    try:
        new = change_state(db, sid, cls.spec.version, body.state, user.username, current_mode(db).value)
    except PermissionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    return {"state": new}


def _cls(sid: str) -> Any:
    try:
        return get(sid)
    except KeyError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown strategy") from None


@router.post("/backtests", status_code=status.HTTP_202_ACCEPTED)
def request_backtest(body: BacktestIn, db: DbDep, r: RedisDep, user: UserDep) -> dict[str, str]:
    cls = _cls(body.strategy_id)
    try:
        strat = cls(**body.params)  # validates parameter names and ranges
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from None
    cfg = BacktestConfig(start=body.start, end=body.end, capital=body.capital, risk_pct=body.risk_pct,
                         max_positions=body.max_positions, seed=body.seed)
    bt = Backtest(id=uuid.uuid4(), kind=body.kind, strategy_id=body.strategy_id, strategy_version=cls.spec.version,
                  params=strat.p,
                  config={k: (v.isoformat() if isinstance(v, date) else v) for k, v in cfg.__dict__.items()},
                  universe=body.universe, status="queued", code_commit=code_commit(), seed=body.seed,
                  requested_by=user.username, created_at=get_clock().now())
    db.add(bt)
    audit.append(db, actor=user.username, action="backtest_requested", entity="backtest", entity_id=str(bt.id),
                 mode=current_mode(db).value, after=body.model_dump(mode="json"))
    db.commit()
    EventBus(r, producer="api").publish("system", "backtest_requested", {"id": str(bt.id), "wf_grid": body.wf_grid})
    return {"id": str(bt.id), "status": "queued"}


def _bt_summary(b: Backtest) -> dict[str, Any]:
    m = b.metrics or {}
    return {"id": str(b.id), "parent_id": str(b.parent_id) if b.parent_id else None, "kind": b.kind,
            "strategy_id": b.strategy_id, "strategy_version": b.strategy_version, "params": b.params,
            "universe": b.universe, "status": b.status, "created_at": b.created_at, "finished_at": b.finished_at,
            "start": (b.config or {}).get("start"), "end": (b.config or {}).get("end"),
            "trades": m.get("trades"), "expectancy_r": m.get("expectancy_r"), "error": b.error}


@router.get("/backtests")
def list_backtests(db: DbDep, _: UserDep, limit: int = Query(50, le=200)) -> list[dict[str, Any]]:
    rows = db.scalars(select(Backtest).where(Backtest.parent_id.is_(None))
                      .order_by(Backtest.created_at.desc()).limit(limit)).all()
    return [_bt_summary(b) for b in rows]


@router.get("/backtests/{bt_id}")
def get_backtest(bt_id: uuid.UUID, db: DbDep, _: UserDep, trades_limit: int = Query(300, le=5000)) -> dict[str, Any]:
    b = db.get(Backtest, bt_id)
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "backtest not found")
    children = db.scalars(select(Backtest).where(Backtest.parent_id == b.id).order_by(Backtest.created_at)).all()
    trades = db.scalars(select(BacktestTrade).where(BacktestTrade.backtest_id == b.id)
                        .order_by(BacktestTrade.entry_date).limit(trades_limit)).all()
    return {**_bt_summary(b), "config": b.config, "metrics": b.metrics, "bias_flags": b.bias_flags,
            "skipped": b.skipped, "equity": b.equity, "data_hash": b.data_hash, "result_hash": b.result_hash,
            "code_commit": b.code_commit, "engine_version": b.engine_version, "seed": b.seed,
            "children": [_bt_summary(c) for c in children],
            "trade_list": [{k: getattr(t, k) for k in ("symbol", "entry_date", "entry_price", "exit_date", "exit_price",
                                                   "qty", "initial_stop", "target", "exit_reason", "net_pnl",
                                                   "charges", "r_multiple", "bars_held")} for t in trades]}
