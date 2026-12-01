"""Autonomous execution (Phase 16, spec §3 mode 5; your decisions 2026-12-01).

AUTO does not add a new order path: it is an automatic approver of the same approval cards ASSISTED uses, so every
automatic order still gets the fresh live quote checks, a fresh Risk Engine decision (mode AUTO: rules X05/X06 and the
tighter AUTO caps) and Execution's own checks. It approves only when ALL hold:
* the system mode is AUTO (its gate: ≥ 60 ASSISTED trading days, ≥ 30 closed live trades, live results not
  significantly worse than paper, no reconciliation issue in ~20 trading days, a compliance review ≤ 30 days old);
* you armed AUTO today with your code (unarmed days: cards simply wait for you, as in ASSISTED);
* the card's strategy is pre-approved by you for AUTO (state LIVE, your code; revocable any time without a code).
Exits of pre-approved strategies are approved automatically on armed days too; stops are always at Zerodha (GTT).
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.calendar import CalendarUnavailable, TradingCalendar
from app.core.clock import get_clock, to_ist
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.db.models import (
    Approval,
    JournalEntry,
    LiveAcknowledgement,
    LiveTrade,
    ReconciliationRun,
    SystemModeChange,
)
from app.notifications import alerts

if TYPE_CHECKING:
    from app.live.desk import LiveDesk

log = get_logger("live.auto")
LIVE_MODES = ("ASSISTED", "AUTO")


def _latest(db: Session, kinds: tuple[str, ...], value: str) -> LiveAcknowledgement | None:
    return db.scalar(select(LiveAcknowledgement).where(LiveAcknowledgement.kind.in_(kinds),
                                                       LiveAcknowledgement.value == value)
                     .order_by(LiveAcknowledgement.id.desc()).limit(1))


def armed_today(db: Session) -> bool:
    today = to_ist(get_clock().now()).date().isoformat()
    a = _latest(db, ("auto_arm", "auto_disarm"), today)
    return a is not None and a.kind == "auto_arm"


def strategy_key(sid: str, version: str) -> str:
    return f"{sid}@{version}"


def pre_approved(db: Session, sid: str | None) -> bool:
    if not sid:
        return False
    from app.strategies.registry import get

    try:
        version = get(sid).spec.version
    except KeyError:
        return False
    a = _latest(db, ("auto_strategy", "auto_strategy_revoke"), strategy_key(sid, version))
    return a is not None and a.kind == "auto_strategy"


def pre_approved_list(db: Session) -> list[str]:
    from app.strategies.registry import all_strategies

    return [sid for sid in all_strategies() if pre_approved(db, sid)]


def _is_trading_day(cal: TradingCalendar | None, d: date) -> bool:
    if cal is not None:
        try:
            return cal.is_trading_day(d)
        except CalendarUnavailable:
            pass
    return d.weekday() < 5


def live_mode_days(db: Session, cal: TradingCalendar | None, now: datetime | None = None) -> int:
    """Trading days on which the system was in ASSISTED or AUTO mode (from the append-only mode history)."""
    now = now or get_clock().now()
    changes = list(db.scalars(select(SystemModeChange).order_by(SystemModeChange.id)))
    days: set[date] = set()
    for i, ch in enumerate(changes):
        if ch.mode not in LIVE_MODES:
            continue
        end = changes[i + 1].changed_at if i + 1 < len(changes) else now
        d, last = to_ist(ch.changed_at).date(), to_ist(end).date()
        while d <= last:
            if _is_trading_day(cal, d):
                days.add(d)
            d += timedelta(days=1)
    return len(days)


def _mean_sd(xs: list[float]) -> tuple[float, float]:
    m = sum(xs) / len(xs)
    var = sum((x - m) ** 2 for x in xs) / (len(xs) - 1) if len(xs) > 1 else 0.0
    return m, math.sqrt(var)


def track_record(db: Session, cal: TradingCalendar | None, s: Settings | None = None) -> dict[str, Any]:
    s = s or get_settings()
    now = get_clock().now()
    live_r = [t.r_multiple for t in db.scalars(select(LiveTrade)) if t.r_multiple is not None]
    paper_r = [j.r_multiple for j in db.scalars(select(JournalEntry)) if j.r_multiple is not None]
    z = None
    if len(live_r) >= 2 and len(paper_r) >= 2:
        (ml, sl), (mp, sp) = _mean_sd(live_r), _mean_sd(paper_r)
        se = math.sqrt(sl ** 2 / len(live_r) + sp ** 2 / len(paper_r))
        z = round((ml - mp) / se, 3) if se > 0 else 0.0
    recent_issues = int(db.scalar(select(func.count()).select_from(ReconciliationRun).where(
        ReconciliationRun.ok.is_(False),
        ReconciliationRun.ts >= now - timedelta(days=s.auto_recon_clean_days))) or 0)
    review = db.scalar(select(LiveAcknowledgement).where(LiveAcknowledgement.kind == "compliance_review")
                       .order_by(LiveAcknowledgement.id.desc()).limit(1))
    return {
        "live_mode_days": live_mode_days(db, cal, now),
        "live_trades": int(db.scalar(select(func.count()).select_from(LiveTrade)) or 0),
        "live_mean_r": round(sum(live_r) / len(live_r), 4) if live_r else None,
        "paper_mean_r": round(sum(paper_r) / len(paper_r), 4) if paper_r else None,
        "z_live_vs_paper": z,
        "reconciliation_issue_runs": recent_issues,
        "compliance_review_age_days": None if review is None else (now - review.ts).days,
    }


def unmet(db: Session, s: Settings | None = None, cal: TradingCalendar | None = None) -> list[str]:
    """AUTO requirements beyond the ASSISTED gates."""
    s = s or get_settings()
    tr = track_record(db, cal, s)
    out: list[str] = []
    if tr["live_mode_days"] < s.auto_gate_min_days:
        out.append(f"needs ≥ {s.auto_gate_min_days} trading days in ASSISTED mode (has {tr['live_mode_days']})")
    if tr["live_trades"] < s.auto_gate_min_trades:
        out.append(f"needs ≥ {s.auto_gate_min_trades} closed live trades (has {tr['live_trades']})")
    if tr["z_live_vs_paper"] is None:
        out.append("not enough live and paper trades to compare live results with paper")
    elif tr["z_live_vs_paper"] < -1.645:
        out.append(f"live results are significantly worse than paper (z = {tr['z_live_vs_paper']})")
    if tr["reconciliation_issue_runs"]:
        out.append(f"{tr['reconciliation_issue_runs']} reconciliation run(s) with issues in the last "
                   f"{s.auto_recon_clean_days} days")
    age = tr["compliance_review_age_days"]
    if age is None or age > s.compliance_review_max_age_days:
        out.append(f"record a fresh compliance review (≤ {s.compliance_review_max_age_days} days old)")
    if not pre_approved_list(db):
        out.append("no strategy pre-approved for AUTO (Approval Queue → Autonomous)")
    return out


def run(db: Session, desk: LiveDesk, cal: TradingCalendar) -> list[str]:
    """Approve today's open cards of pre-approved strategies, if the mode is AUTO and you armed it today."""
    from app.core.mode import Mode, current_mode
    from app.live import approvals
    from app.live.market import quote

    if current_mode(db) is not Mode.AUTO or not armed_today(db):
        return []
    now = get_clock().now()
    done: list[str] = []
    for a in list(db.scalars(select(Approval).where(Approval.status == "pending", Approval.active_from <= now,
                                                    Approval.expires_at > now).order_by(Approval.created_at))):
        if not pre_approved(db, a.strategy_id):
            continue
        try:
            out = approvals.approve(db, a.id, "system:auto", desk, cal, quote(desk.gw, a.symbol), auto=True)
        except approvals.ApprovalRefused as exc:
            log.info("auto.not_approved", symbol=a.symbol, kind=a.kind, reason=str(exc))
            continue
        done.append(f"{a.kind} {a.symbol}: {out.status}")
        alerts.enqueue(db, "approval", f"AUTO {'BUY' if a.kind == 'entry' else 'SELL'} {a.symbol}: {out.status}"
                       f"{f' ({out.note})' if out.note else ''}", priority="high", dedup_key=f"auto:{a.id}")
    return done
