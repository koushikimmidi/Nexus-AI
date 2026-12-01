"""Alert queue (spec §32): every alert is stored (the dashboard shows them even without Telegram), de-duplicated,
rate-limited, and stamped with the operating mode."""

from __future__ import annotations

import time
from datetime import date, timedelta
from typing import Any

from redis import Redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.mode import current_mode
from app.db.models import Alert, OrderIntent
from app.notifications.telegram import TelegramClient, TelegramError

log = get_logger("alerts")


def enqueue(db: Session, kind: str, text: str, priority: str = "normal", dedup_key: str | None = None,
            window_minutes: int = 60) -> Alert | None:
    now = get_clock().now()
    key = (dedup_key or f"{kind}:{text[:80]}")[:128]
    recent = db.scalar(select(Alert.id).where(Alert.dedup_key == key,
                                              Alert.created_at >= now - timedelta(minutes=window_minutes)).limit(1))
    if recent is not None:
        return None
    mode = current_mode(db).value
    a = Alert(created_at=now, kind=kind, priority=priority, dedup_key=key, text=f"Mode: {mode}\n{text}", mode=mode,
              status="queued")
    db.add(a)
    return a


def trade_signal(db: Session, req: Any, record: dict[str, Any], strategy_id: str, version: str,
                 plan: dict[str, Any]) -> None:
    sizing = record.get("sizing") or {}
    qty = record["approved_qty"]
    risk_rupees = qty * float(sizing.get("per_share_risk", 0))
    text = (f"Stock: {req.symbol} (NSE:{req.symbol})\nAction: {req.action}\nStrategy: {strategy_id} v{version}\n"
            f"Entry: limit ₹{plan['limit']} (signal close ₹{plan['signal_close']})\n"
            f"Stop-loss: ₹{round(plan['stop'], 2)}\n"
            f"Target: {('₹' + str(round(plan['target'], 2))) if plan.get('target') else 'trailing'}\n"
            f"Quantity: {qty}\n"
            f"Risk: ₹{risk_rupees:,.0f}\nValid for: {plan['valid_for']}\n"
            f"Data as of: close of {record['created_at'][:10]}\nPaper order only.")
    enqueue(db, "signal", text, dedup_key=f"signal:{req.symbol}:{strategy_id}:{plan['valid_for']}")


def trade_fill(db: Session, intent: OrderIntent, qty: int, price: float) -> None:
    what = "filled" if intent.filled_qty >= intent.qty else f"partially filled ({intent.filled_qty}/{intent.qty})"
    text = f"{intent.action} {intent.symbol}: {qty} @ ₹{price:,.2f} {what}"
    if intent.reason:
        text += f" · reason {intent.reason}"
    enqueue(db, "fill", text, dedup_key=f"fill:{intent.intent_id}:{intent.filled_qty}")


def daily_summary(day: date, equity: float, start: float, s: dict[str, Any]) -> str:
    return (f"Paper day close {day.isoformat()}\n"
            f"Equity ₹{equity:,.0f} ({100 * (equity / start - 1):+.2f}% since start)\n"
            f"Drawdown {s.get('drawdown_pct', 0)}% · positions {s.get('positions', 0)}\n"
            f"Expired orders {s.get('expired', 0)} · exits scheduled {s.get('time_or_rule_exits', 0)} · "
            f"stops trailed {s.get('trailed', 0)}")


def send_pending(db: Session, client: TelegramClient | None, chat_id: str, max_messages: int = 20) -> int:
    queued = db.scalars(select(Alert).where(Alert.status == "queued").order_by(Alert.created_at)
                        .limit(max_messages)).all()
    sent = 0
    for a in queued:
        if client is None or not chat_id:
            a.status = "not_configured"
            continue
        try:
            client.send(chat_id, a.text)
            a.status, a.sent_at = "sent", get_clock().now()
            sent += 1
            time.sleep(1.1)  # Telegram: ≤ 1 message per second per chat
        except TelegramError as exc:
            a.status, a.error = "failed", str(exc)[:500]
    return sent


def poll_commands(db: Session, client: TelegramClient, chat_id: str, r: Redis) -> list[str]:
    """Accept /kill and /status from the configured chat only. Anything else (or anyone else) is ignored."""
    from app.brokers.paper import equity, get_account, positions
    from app.execution import killswitch

    offset_key = "nexus:telegram:offset"
    raw = r.get(offset_key)
    offset = int(raw) + 1 if raw else None
    handled = []
    for u in client.updates(offset):
        r.set(offset_key, int(u["update_id"]))
        msg = u.get("message") or {}
        if str((msg.get("chat") or {}).get("id")) != str(chat_id):
            continue  # not your chat → ignore silently
        cmd = (msg.get("text") or "").strip().split()[0].lower() if msg.get("text") else ""
        if cmd == "/kill":
            n = killswitch.engage(db, "telegram", f"telegram:{chat_id}", "Telegram /kill")
            client.send(chat_id, f"Mode: {current_mode(db).value}\nKill switch ENGAGED. {n} entry orders cancelled. "
                                 "Re-arm from the dashboard (TOTP required).")
            handled.append("/kill")
        elif cmd == "/status":
            acct = get_account(db, get_settings().paper_capital)
            eq, _ = equity(db, acct)
            client.send(chat_id, f"Mode: {current_mode(db).value}\nPaper equity ₹{eq:,.0f} · "
                                 f"{len(positions(db, acct.id))} positions · kill switch "
                                 f"{'ENGAGED' if killswitch.is_engaged(db) else 'armed'}")
            handled.append("/status")
    return handled


def client_from_settings() -> tuple[TelegramClient | None, str]:
    s = get_settings()
    token = s.telegram_bot_token.get_secret_value()
    return (TelegramClient(token) if token else None), s.telegram_chat_id
