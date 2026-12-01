"""Kill switch (RISK_RULES §8). State = latest row of the append-only ``kill_switch_events`` table (DB is the truth).

Engage (dashboard, Telegram /kill, CLI, automatic on L03/L04): cancel open ENTRY orders, block new entries.
Policy "flatten" additionally exits every position at the next bar. Re-arming requires the dashboard + your TOTP.
Exits are never blocked by the kill switch.
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.core.clock import get_clock
from app.core.mode import current_mode
from app.db.models import KillSwitchEvent, OrderIntent, PaperPosition

Policy = Literal["cancel_orders", "flatten"]
ENTRY_ACTIONS = ("BUY_TO_OPEN_LONG", "ADD", "SELL_TO_OPEN_SHORT")


def state(db: Session) -> KillSwitchEvent | None:
    return db.scalar(select(KillSwitchEvent).order_by(KillSwitchEvent.id.desc()).limit(1))


def is_engaged(db: Session) -> bool:
    s = state(db)
    return s is not None and s.action == "ENGAGE"


def engage(db: Session, source: str, actor: str, reason: str, policy: Policy = "cancel_orders") -> int:
    """Returns the number of entry orders cancelled. Idempotent: engaging twice just records the attempt."""
    from app.brokers.paper import PaperBroker  # local: avoids a broker ↔ execution import cycle
    from app.core.config import get_settings
    from app.risk.charges import latest_schedule

    now = get_clock().now()
    db.add(KillSwitchEvent(ts=now, action="ENGAGE", source=source, actor=actor, policy=policy, reason=reason))
    broker = PaperBroker(latest_schedule(get_settings().charges_dir))
    n = 0
    for it in db.scalars(select(OrderIntent).where(OrderIntent.state.in_(("OPEN", "PARTIAL")),
                                                   OrderIntent.action.in_(ENTRY_ACTIONS),
                                                   OrderIntent.broker == broker.name)):
        broker.cancel(db, it, f"kill switch ({source})")
        n += 1
    from app.live import jobs as live_jobs  # live (Phase 15): cancel at Zerodha, expire entry approvals

    n += live_jobs.on_kill_switch(db, f"kill switch ({source})", flatten=policy == "flatten")
    if policy == "flatten":
        for p in db.scalars(select(PaperPosition)):
            p.pending_exit = "kill_switch_flatten"
    audit.append(db, actor=actor, action="kill_switch_engaged", entity="kill_switch", mode=current_mode(db).value,
                 after={"source": source, "policy": policy, "reason": reason, "cancelled_entries": n})
    return n


def rearm(db: Session, actor: str, reason: str) -> None:
    if not is_engaged(db):
        raise ValueError("kill switch is not engaged")
    db.add(KillSwitchEvent(ts=get_clock().now(), action="REARM", source="dashboard", actor=actor, reason=reason))
    audit.append(db, actor=actor, action="kill_switch_rearmed", entity="kill_switch", mode=current_mode(db).value,
                 after={"reason": reason})
