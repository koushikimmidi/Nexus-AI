"""Gates for leaving PAPER (spec §27, §35; docs/ROADMAP.md Phase 15). Every gate must pass, then you switch with TOTP.

ASSISTED requires: Kite keys + today's session; the live capital cap set (Risk config); the static IP you registered in
the Kite developer console recorded here; your compliance-checklist review recorded here; at least one strategy in
LIVE_ELIGIBLE/LIVE (which itself needs the paper track record, see ``app.backtesting.service.gate_check``); the kill
switch armed; a clean reconciliation in the last ``live_reconcile_max_age_minutes``.
AUTO (Phase 16) requires every ASSISTED gate plus the track record in ``app.live.auto.unmet``.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.models import LiveAcknowledgement

ACK_KINDS = ("static_ip", "compliance_review")


def acknowledgement(db: Session, kind: str) -> LiveAcknowledgement | None:
    return db.scalar(select(LiveAcknowledgement).where(LiveAcknowledgement.kind == kind)
                     .order_by(LiveAcknowledgement.id.desc()).limit(1))


def live_strategies(db: Session) -> list[str]:
    from app.backtesting.service import current_state
    from app.strategies.registry import all_strategies

    return [sid for sid, cls in all_strategies().items()
            if current_state(db, sid, cls.spec.version) in ("LIVE_ELIGIBLE", "LIVE")]


def _calendar() -> Any:
    from app.core.calendar import CalendarUnavailable, TradingCalendar

    try:
        return TradingCalendar.load_dir(get_settings().calendar_dir)
    except (CalendarUnavailable, FileNotFoundError):
        return None


def unmet(db: Session, target: str, settings: Settings | None = None) -> list[str]:
    if target == "PAPER":
        return []
    if target == "AUTO":
        from app.live import auto

        return unmet(db, "ASSISTED", settings) + auto.unmet(db, settings, _calendar())
    from app.brokers.kite import session as ks
    from app.execution import killswitch
    from app.live import reconcile
    from app.risk import config as rcfg

    s = settings or get_settings()
    out: list[str] = []
    if not s.kite_configured:
        out.append("Kite API key/secret not configured in .env")
    elif ks.active_session(db) is None:
        out.append("not logged in to Kite today (Settings → Connect Zerodha)")
    _, cfg = rcfg.active(db)
    if cfg.live_capital_cap_inr is None:
        out.append("live capital cap not set (Risk Centre → config → live_capital_cap_inr, with your TOTP)")
    if acknowledgement(db, "static_ip") is None:
        out.append("static IP not recorded: register your server's IP in the Kite developer console, then record "
                   "it on the Approvals page")
    if acknowledgement(db, "compliance_review") is None:
        out.append("compliance checklist review not recorded (docs/COMPLIANCE_CHECKLIST.md, then the Approvals page)")
    if not live_strategies(db):
        out.append("no strategy is LIVE_ELIGIBLE (needs ≥ 60 paper days, ≥ 50 paper trades, no degradation, then "
                   "your approval in the Strategy Laboratory)")
    if killswitch.is_engaged(db):
        out.append("kill switch is engaged")
    if not reconcile.is_clean(db, s.live_reconcile_max_age_minutes):
        out.append(f"no clean reconciliation with Zerodha in the last {s.live_reconcile_max_age_minutes} minutes")
    return out
