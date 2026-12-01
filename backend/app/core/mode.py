"""System operating mode (spec §3). PAPER is the default.

Changing mode is an explicit, authenticated (TOTP), audited action. Leaving PAPER requires every live gate in
``app.live.gates`` to pass (ASSISTED, Phase 15); AUTO stays locked (Phase 16). Going back to PAPER is always allowed,
including automatically by the live loss guard.
"""

from __future__ import annotations

from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.core.clock import get_clock
from app.db.models import SystemModeChange


class Mode(StrEnum):
    PAPER = "PAPER"
    ASSISTED = "ASSISTED"
    AUTO = "AUTO"


DEFAULT_MODE = Mode.PAPER


class ModeChangeRefused(Exception):
    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def current_mode(session: Session) -> Mode:
    latest = session.scalar(select(SystemModeChange.mode).order_by(SystemModeChange.id.desc()).limit(1))
    return Mode(latest) if latest else DEFAULT_MODE


def live_mode_gates(target: Mode, session: Session | None = None) -> list[str]:
    """Unmet requirements for entering ``target``. Empty list = allowed."""
    if target is Mode.PAPER:
        return []
    if session is None:
        return ["live gates need the database to be checked"]
    from app.live.gates import unmet

    return unmet(session, target.value)


def change_mode(session: Session, target: Mode, actor: str, reason: str) -> Mode:
    before = current_mode(session)
    unmet = live_mode_gates(target, session)
    if unmet:
        audit.append(
            session,
            actor=actor,
            action="mode_change_refused",
            entity="system_mode",
            mode=before.value,
            before={"mode": before.value},
            after={"requested": target.value, "reasons": unmet},
        )
        raise ModeChangeRefused(unmet)
    if target == before:
        return before
    session.add(SystemModeChange(mode=target.value, changed_at=get_clock().now(), changed_by=actor, reason=reason))
    audit.append(
        session,
        actor=actor,
        action="mode_changed",
        entity="system_mode",
        mode=target.value,
        before={"mode": before.value},
        after={"mode": target.value, "reason": reason},
    )
    return target
