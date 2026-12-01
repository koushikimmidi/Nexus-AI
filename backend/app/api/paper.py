"""Paper trading, orders, kill switch and alerts endpoints."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DbDep, RedisDep, SettingsDep, UserDep
from app.brokers.paper import equity, get_account, positions
from app.core.security import decrypt, verify_totp
from app.db.models import Alert, EquitySnapshot, Fill, JournalEntry, OrderEvent, OrderIntent, Signal
from app.execution import killswitch
from app.execution.engine import RateLimiter
from app.notifications import alerts as alert_q
from app.notifications.telegram import TelegramError
from app.portfolio import paper_state
from app.quant import stats

router = APIRouter(tags=["paper"])


class EngageIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    policy: Literal["cancel_orders", "flatten"] = "cancel_orders"


class RearmIn(BaseModel):
    reason: str = Field(min_length=5, max_length=300)
    totp: str = Field(min_length=6, max_length=8)


@router.get("/paper/account")
def account(db: DbDep, r: RedisDep, settings: SettingsDep, _: UserDep) -> dict[str, Any]:
    acct = get_account(db, settings.paper_capital)
    eq, pv = equity(db, acct)
    pf = paper_state.build(db, acct, RateLimiter(r))
    return {
        "starting_capital": acct.starting_capital, "equity": round(eq, 2), "cash": round(acct.cash, 2),
        "unsettled_cash": round(acct.unsettled_cash, 2), "positions_value": round(pv, 2),
        "equity_peak": round(acct.equity_peak, 2), "drawdown_pct": round(100 * (1 - eq / max(acct.equity_peak, eq)), 3),
        "day_pnl": round(pf.day_pnl, 2), "week_pnl": round(pf.week_pnl, 2), "month_pnl": round(pf.month_pnl, 2),
        "kill_switch_engaged": pf.kill_switch_engaged, "last_processed_at": acct.last_processed_at,
        "positions": [{"symbol": p.symbol, "qty": p.qty, "avg_price": round(p.avg_price, 2), "last_price": p.last_price,
                       "stop": p.stop, "target": p.target, "strategy_id": p.strategy_id, "bars_held": p.bars_held,
                       "unrealized": round(((p.last_price or p.avg_price) - p.avg_price) * p.qty, 2),
                       "pending_exit": p.pending_exit, "opened_at": p.opened_at} for p in positions(db, acct.id)],
    }


@router.get("/paper/orders")
def orders(db: DbDep, _: UserDep, limit: int = Query(100, le=1000)) -> list[dict[str, Any]]:
    rows = db.scalars(select(OrderIntent).order_by(OrderIntent.created_at.desc()).limit(limit)).all()
    return [{"intent_id": str(o.intent_id), "tag": o.tag, "symbol": o.symbol, "action": o.action, "side": o.side,
             "qty": o.qty, "filled_qty": o.filled_qty, "avg_price": o.avg_price, "order_type": o.order_type,
             "limit_price": o.limit_price, "trigger_price": o.trigger_price, "state": o.state, "reason": o.reason,
             "valid_for_date": o.valid_for_date, "created_at": o.created_at, "broker": o.broker,
             "decision_id": str(o.decision_id)} for o in rows]


@router.get("/paper/orders/{intent_id}/events")
def order_events(intent_id: uuid.UUID, db: DbDep, _: UserDep) -> list[dict[str, Any]]:
    rows = db.scalars(select(OrderEvent).where(OrderEvent.intent_id == intent_id).order_by(OrderEvent.id)).all()
    return [{"ts": e.ts, "from": e.from_state, "to": e.to_state, "detail": e.detail} for e in rows]


@router.get("/paper/fills")
def fills(db: DbDep, _: UserDep, limit: int = Query(100, le=1000)) -> list[dict[str, Any]]:
    rows = db.scalars(select(Fill).order_by(Fill.id.desc()).limit(limit)).all()
    return [{"intent_id": str(f.intent_id), "side": f.side, "qty": f.qty, "price": f.price, "charges": f.charges,
             "ts": f.ts, "bar_ts": f.bar_ts, "fill_model": f.fill_model} for f in rows]


@router.get("/paper/journal")
def journal(db: DbDep, _: UserDep, limit: int = Query(200, le=2000)) -> dict[str, Any]:
    rows = db.scalars(select(JournalEntry).order_by(JournalEntry.closed_at.desc()).limit(limit)).all()
    rs = [j.r_multiple for j in rows if j.r_multiple is not None]
    ts = stats.trade_stats(rs, [j.net_pnl for j in rows if j.r_multiple is not None], min_sample=50) if rs else None
    return {
        "summary": None if ts is None else {
            "trades": ts.n, "win_rate": [ts.win_rate.estimate, ts.win_rate.lo, ts.win_rate.hi],
            "expectancy_r": [ts.expectancy_r.estimate, ts.expectancy_r.lo, ts.expectancy_r.hi],
            "net_pnl": round(sum(j.net_pnl for j in rows), 2), "sample_status": ts.sample_status},
        "entries": [{"symbol": j.symbol, "strategy_id": j.strategy_id, "opened_at": j.opened_at,
                     "closed_at": j.closed_at, "qty": j.qty, "entry_price": round(j.entry_price, 2),
                     "exit_price": round(j.exit_price, 2), "exit_reason": j.exit_reason, "net_pnl": j.net_pnl,
                     "charges": j.charges, "r_multiple": j.r_multiple, "mae_r": j.mae_r, "mfe_r": j.mfe_r,
                     "bars_held": j.bars_held} for j in rows],
    }


@router.get("/paper/signals")
def signals(db: DbDep, _: UserDep, limit: int = Query(100, le=1000)) -> list[dict[str, Any]]:
    rows = db.scalars(select(Signal).order_by(Signal.created_at.desc()).limit(limit)).all()
    return [{"signal_id": str(s.signal_id), "signal_date": s.signal_date, "symbol": s.symbol, "action": s.action,
             "strategy_id": s.strategy_id, "plan": s.plan, "status": s.status,
             "decision_id": str(s.decision_id) if s.decision_id else None} for s in rows]


@router.get("/paper/equity")
def equity_curve(db: DbDep, settings: SettingsDep, _: UserDep) -> list[dict[str, Any]]:
    acct = get_account(db, settings.paper_capital)
    rows = db.scalars(select(EquitySnapshot).where(EquitySnapshot.account_id == acct.id)
                      .order_by(EquitySnapshot.date)).all()
    return [{"date": s.date, "equity": s.equity, "cash": s.cash, "positions_value": s.positions_value} for s in rows]


@router.get("/killswitch")
def ks_state(db: DbDep, _: UserDep) -> dict[str, Any]:
    s = killswitch.state(db)
    return {"engaged": killswitch.is_engaged(db), "last": None if s is None else
            {"ts": s.ts, "action": s.action, "source": s.source, "actor": s.actor, "policy": s.policy,
             "reason": s.reason}}


@router.post("/killswitch/engage")
def ks_engage(body: EngageIn, db: DbDep, user: UserDep) -> dict[str, Any]:
    n = killswitch.engage(db, "dashboard", user.username, body.reason, body.policy)
    alert_q.enqueue(db, "kill_switch", f"Kill switch ENGAGED from the dashboard by {user.username}: {body.reason}. "
                    f"{n} entry orders cancelled.", priority="high", dedup_key=f"ks:{uuid.uuid4()}")
    return {"engaged": True, "cancelled_entries": n}


@router.post("/killswitch/rearm")
def ks_rearm(body: RearmIn, db: DbDep, user: UserDep, settings: SettingsDep) -> dict[str, Any]:
    if not verify_totp(decrypt(settings.secret_key.get_secret_value(), user.totp_secret_enc, "totp"), body.totp):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid TOTP code")
    try:
        killswitch.rearm(db, user.username, body.reason)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    alert_q.enqueue(db, "kill_switch", f"Kill switch re-armed by {user.username}: {body.reason}", priority="high")
    return {"engaged": False}


@router.get("/alerts")
def alerts(db: DbDep, _: UserDep, limit: int = Query(100, le=1000)) -> list[dict[str, Any]]:
    rows = db.scalars(select(Alert).order_by(Alert.created_at.desc()).limit(limit)).all()
    return [{"id": a.id, "created_at": a.created_at, "kind": a.kind, "priority": a.priority, "text": a.text,
             "status": a.status, "sent_at": a.sent_at, "error": a.error} for a in rows]


@router.get("/notifications/status")
def notif_status(settings: SettingsDep, _: UserDep) -> dict[str, Any]:
    return {"telegram_configured": bool(settings.telegram_bot_token.get_secret_value() and settings.telegram_chat_id)}


@router.post("/notifications/test")
def notif_test(_: UserDep) -> dict[str, str]:
    client, chat = alert_q.client_from_settings()
    if client is None or not chat:
        raise HTTPException(status.HTTP_409_CONFLICT, "set NEXUS_TELEGRAM_BOT_TOKEN and NEXUS_TELEGRAM_CHAT_ID in .env")
    try:
        client.send(chat, "NEXUS AI test message: Telegram alerts are working.")
    except TelegramError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    return {"status": "sent"}
