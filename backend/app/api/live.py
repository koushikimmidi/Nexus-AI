"""Assisted live execution endpoints (Phase 15): readiness gates, approval queue, live positions/orders/trades,
acknowledgements (static IP, compliance review) and on-demand reconciliation. Every write needs your TOTP except
rejecting a card (rejecting only reduces risk)."""

from __future__ import annotations

import ipaddress
import uuid
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.api.deps import CalendarDep, DbDep, RedisDep, SettingsDep, UserDep
from app.audit import log as audit
from app.brokers.kite import session as ks
from app.core.clock import get_clock, to_ist
from app.core.mode import current_mode
from app.core.security import decrypt, verify_totp
from app.db.models import Approval, LiveAcknowledgement, LiveFill, LivePosition, LiveTrade, OrderIntent
from app.live import approvals, auto, gates, reconcile
from app.live import jobs as live_jobs
from app.live import state as live_state
from app.live.market import quote
from app.risk import config as rcfg

router = APIRouter(prefix="/live", tags=["live"])


class TotpIn(BaseModel):
    totp: str = Field(pattern=r"^\d{6}$")


class RejectIn(BaseModel):
    note: str | None = Field(None, max_length=500)


class AckIn(BaseModel):
    kind: Literal["static_ip", "compliance_review", "auto_arm", "auto_strategy"]
    value: str = Field(min_length=1, max_length=128)
    totp: str = Field(pattern=r"^\d{6}$")

    @field_validator("value")
    @classmethod
    def _value(cls, v: str, info: Any) -> str:
        if info.data.get("kind") == "static_ip":
            ipaddress.ip_address(v.strip())  # raises → 422
            return v.strip()
        return v


def _totp(settings: Any, user: Any, code: str) -> None:
    if not verify_totp(decrypt(settings.secret_key.get_secret_value(), user.totp_secret_enc, "totp"), code):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid TOTP code")


def _approval(a: Approval) -> dict[str, Any]:
    return {"id": str(a.id), "created_at": a.created_at, "active_from": a.active_from, "expires_at": a.expires_at,
            "kind": a.kind, "status": a.status, "symbol": a.symbol, "action": a.action, "strategy_id": a.strategy_id,
            "limit_price": a.limit_price, "stop": a.stop, "target": a.target, "zone_low": a.zone_low,
            "zone_high": a.zone_high, "qty_preview": a.qty_preview, "card": a.card, "decided_at": a.decided_at,
            "decided_by": a.decided_by, "note": a.note,
            "intent_id": str(a.intent_id) if a.intent_id else None}


@router.get("/status")
def live_status(db: DbDep, settings: SettingsDep, _: UserDep) -> dict[str, Any]:
    _ver, cfg = rcfg.active(db)
    run = reconcile.latest(db)
    acks = {k: gates.acknowledgement(db, k) for k in gates.ACK_KINDS}
    cap = cfg.live_capital_cap_inr
    eq = live_state.equity(db, cap)[0] if cap else None
    return {
        "mode": current_mode(db).value,
        "assisted_unmet": gates.unmet(db, "ASSISTED", settings),
        "kite_session": ks.active_session(db) is not None,
        "capital_cap": cap, "equity": eq,
        "limits": {k: getattr(cfg, k) for k in ("live_risk_per_trade_pct", "live_max_open_positions",
                                                 "live_max_entries_per_day", "live_max_daily_loss_pct",
                                                 "live_max_weekly_loss_pct", "live_max_drawdown_pct")},
        "acknowledgements": {k: None if a is None else {"value": a.value, "ts": a.ts, "actor": a.actor}
                             for k, a in acks.items()},
        "live_strategies": gates.live_strategies(db),
        "reconciliation": None if run is None else {"ts": run.ts, "ok": run.ok, "issues": run.issues,
                                                    "summary": run.summary},
        "approval_ttl_minutes": settings.approval_ttl_minutes,
        "auto": {"armed_today": auto.armed_today(db), "pre_approved": auto.pre_approved_list(db),
                 "unmet": gates.unmet(db, "AUTO", settings),
                 "track_record": auto.track_record(db, None, settings),
                 "limits": {"max_entries_per_day": cfg.auto_max_entries_per_day,
                            "max_open_positions": cfg.auto_max_open_positions}},
    }


@router.get("/approvals")
def list_approvals(db: DbDep, _: UserDep, which: Literal["pending", "all"] = "pending",
                   limit: int = Query(100, le=1000)) -> list[dict[str, Any]]:
    q = select(Approval).order_by(Approval.created_at.desc()).limit(limit)
    if which == "pending":
        q = q.where(Approval.status == "pending")
    return [_approval(a) for a in db.scalars(q)]


@router.post("/approvals/{approval_id}/approve")
def approve(approval_id: uuid.UUID, body: TotpIn, db: DbDep, r: RedisDep, cal: CalendarDep, settings: SettingsDep,
            user: UserDep) -> dict[str, Any]:
    _totp(settings, user, body.totp)
    a = db.get(Approval, approval_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such approval")
    desk = live_jobs.desk_for(db)
    if desk is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "not logged in to Kite today (Settings → Connect Zerodha)")
    try:
        out = approvals.approve(db, approval_id, user.username, desk, cal, quote(desk.gw, a.symbol))
    except approvals.ApprovalRefused as exc:
        db.commit()  # keep expiries/failed decisions and their audit records
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    db.commit()
    return _approval(out)


@router.post("/approvals/{approval_id}/reject")
def reject(approval_id: uuid.UUID, body: RejectIn, db: DbDep, user: UserDep) -> dict[str, Any]:
    try:
        a = approvals.reject(db, approval_id, user.username, body.note)
    except approvals.ApprovalRefused as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    db.commit()
    return _approval(a)


@router.get("/positions")
def positions(db: DbDep, _: UserDep) -> list[dict[str, Any]]:
    return [{"symbol": p.symbol, "qty": p.qty, "avg_price": p.avg_price, "last_price": p.last_price, "stop": p.stop,
             "target": p.target, "strategy_id": p.strategy_id, "opened_at": p.opened_at, "bars_held": p.bars_held,
             "gtt_trigger_id": p.gtt_trigger_id, "gtt_qty": p.gtt_qty, "pending_exit": p.pending_exit,
             "unrealized": round(((p.last_price or p.avg_price) - p.avg_price) * p.qty, 2)}
            for p in db.scalars(select(LivePosition).order_by(LivePosition.opened_at))]


@router.get("/orders")
def orders(db: DbDep, _: UserDep, limit: int = Query(100, le=1000)) -> list[dict[str, Any]]:
    return [{"intent_id": str(o.intent_id), "created_at": o.created_at, "symbol": o.symbol, "action": o.action,
             "side": o.side, "qty": o.qty, "order_type": o.order_type, "limit_price": o.limit_price,
             "trigger_price": o.trigger_price, "state": o.state, "filled_qty": o.filled_qty, "avg_price": o.avg_price,
             "reason": o.reason, "tag": o.tag, "broker_order_id": o.broker_order_id}
            for o in db.scalars(select(OrderIntent).where(OrderIntent.broker == "ZERODHA")
                                .order_by(OrderIntent.created_at.desc()).limit(limit))]


@router.get("/trades")
def trades(db: DbDep, _: UserDep, limit: int = Query(200, le=2000)) -> dict[str, Any]:
    rows = list(db.scalars(select(LiveTrade).order_by(LiveTrade.closed_at.desc()).limit(limit)))
    fills = list(db.scalars(select(LiveFill).order_by(LiveFill.ts.desc()).limit(limit)))
    return {"trades": [{"symbol": t.symbol, "strategy_id": t.strategy_id, "opened_at": t.opened_at,
                        "closed_at": t.closed_at, "qty": t.qty, "entry": t.entry_price, "exit": t.exit_price,
                        "reason": t.exit_reason, "net_pnl": t.net_pnl, "charges": t.charges, "r": t.r_multiple}
                       for t in rows],
            "fills": [{"ts": f.ts, "symbol": f.symbol, "side": f.side, "qty": f.qty, "price": f.price,
                       "charges": f.charges, "source": f.source, "order_id": f.broker_order_id} for f in fills]}


@router.post("/acknowledge")
def acknowledge(body: AckIn, db: DbDep, settings: SettingsDep, user: UserDep) -> dict[str, Any]:
    """Static IP, compliance review, arming AUTO for today, pre-approving a strategy for AUTO. All need your code."""
    _totp(settings, user, body.totp)
    now = get_clock().now()
    value = body.value
    if body.kind == "auto_arm":
        value = to_ist(now).date().isoformat()  # arming is for today only
    elif body.kind == "auto_strategy":
        from app.backtesting.service import current_state
        from app.strategies.registry import get

        try:
            version = get(value).spec.version
        except KeyError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown strategy {value}") from None
        if current_state(db, value, version) != "LIVE":
            raise HTTPException(status.HTTP_409_CONFLICT, "only strategies in state LIVE (trading in ASSISTED) can be "
                                "pre-approved for AUTO")
        value = auto.strategy_key(value, version)
    db.add(LiveAcknowledgement(ts=now, kind=body.kind, value=value, actor=user.username))
    audit.append(db, actor=user.username, action="live_acknowledged", entity="live", entity_id=body.kind,
                 mode=current_mode(db).value, after={"kind": body.kind, "value": value})
    db.commit()
    return {"kind": body.kind, "value": value, "ts": now}


@router.post("/auto/disarm")
def auto_disarm(db: DbDep, user: UserDep) -> dict[str, Any]:
    """Stop automatic entries for the rest of today. No code needed: it only reduces risk."""
    now = get_clock().now()
    db.add(LiveAcknowledgement(ts=now, kind="auto_disarm", value=to_ist(now).date().isoformat(), actor=user.username))
    audit.append(db, actor=user.username, action="auto_disarmed", entity="live", mode=current_mode(db).value)
    db.commit()
    return {"armed_today": False}


@router.post("/auto/strategies/{sid}/revoke")
def auto_revoke(sid: str, db: DbDep, user: UserDep) -> dict[str, Any]:
    """Withdraw a strategy's AUTO pre-approval. No code needed: it only reduces risk."""
    from app.strategies.registry import get

    try:
        version = get(sid).spec.version
    except KeyError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown strategy {sid}") from None
    db.add(LiveAcknowledgement(ts=get_clock().now(), kind="auto_strategy_revoke", value=auto.strategy_key(sid, version),
                               actor=user.username))
    audit.append(db, actor=user.username, action="auto_strategy_revoked", entity="strategy", entity_id=sid,
                 mode=current_mode(db).value)
    db.commit()
    return {"strategy": sid, "pre_approved": False}


@router.post("/reconcile")
def reconcile_now(db: DbDep, _: UserDep) -> dict[str, Any]:
    ctx = live_jobs.broker_for(db)
    if ctx is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "not logged in to Kite today (Settings → Connect Zerodha)")
    run = reconcile.run(db, ctx[0], ctx[1])
    db.commit()
    return {"ts": run.ts, "ok": run.ok, "issues": run.issues, "summary": run.summary}
