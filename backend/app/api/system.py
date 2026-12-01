"""System mode, health and calendar endpoints."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status
from redis import Redis
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import __version__
from app.api.data import macro_health
from app.api.deps import CalendarDep, DbDep, RedisDep, SettingsDep, UserDep
from app.brokers.kite.session import active_session
from app.core.calendar import CalendarUnavailable, TradingCalendar
from app.core.clock import get_clock, to_ist
from app.core.config import Settings
from app.core.mode import Mode, ModeChangeRefused, change_mode, current_mode, live_mode_gates
from app.core.security import decrypt, verify_totp
from app.db.models import DataQualityIncident, DqRun
from app.schemas.system import (
    CalendarToday,
    ComponentHealth,
    HealthReport,
    HealthStatus,
    Liveness,
    ModeChangeIn,
    ModeOut,
    SessionOut,
)

router = APIRouter(tags=["system"])

WORKER_HEARTBEAT_KEY = "nexus:heartbeat:worker"
FEED_HEARTBEAT_KEY = "nexus:heartbeat:marketdata"


@router.get("/health", response_model=Liveness)
def liveness() -> Liveness:
    return Liveness(version=__version__)


def _mode_out(db: Session, mode: Mode) -> ModeOut:
    reasons = live_mode_gates(Mode.ASSISTED, db)
    return ModeOut(mode=mode, live_locked=bool(reasons), lock_reasons=reasons)


@router.get("/system/mode", response_model=ModeOut)
def get_mode(db: DbDep) -> ModeOut:
    return _mode_out(db, current_mode(db))


@router.post("/system/mode", response_model=ModeOut)
def set_mode(body: ModeChangeIn, db: DbDep, user: UserDep, settings: SettingsDep) -> ModeOut:
    secret = decrypt(settings.secret_key.get_secret_value(), user.totp_secret_enc, "totp")
    if not verify_totp(secret, body.totp):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid TOTP code")
    try:
        mode = change_mode(db, body.mode, actor=user.username, reason=body.reason)
    except ModeChangeRefused as exc:
        db.commit()  # keep the audit record of the refusal
        raise HTTPException(status.HTTP_409_CONFLICT, {"reasons": exc.reasons}) from None
    return _mode_out(db, mode)


# ---------------------------------------------------------------- health checks


def _timed(name: str, fn: Callable[[], tuple[HealthStatus, str]]) -> ComponentHealth:
    now = get_clock().now()
    start = time.perf_counter()
    try:
        status_, detail = fn()
    except Exception as exc:
        return ComponentHealth(name=name, status="down", checked_at=now, detail=f"{type(exc).__name__}: {exc}")
    return ComponentHealth(
        name=name, status=status_, checked_at=now, detail=detail, latency_ms=(time.perf_counter() - start) * 1000
    )


def check_database(db: Session) -> tuple[HealthStatus, str]:
    version = db.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'timescaledb'")).scalar()
    rev = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    if version is None:
        return "degraded", "connected, but TimescaleDB extension missing"
    return "ok", f"Postgres reachable · TimescaleDB {version} · schema rev {rev}"


def check_redis(r: Redis) -> tuple[HealthStatus, str]:
    r.ping()
    return "ok", "PING ok"


def check_worker(r: Redis, heartbeat_seconds: int) -> tuple[HealthStatus, str]:
    raw = r.get(WORKER_HEARTBEAT_KEY)
    if raw is None:
        return "down", "no heartbeat received"
    beat = datetime.fromisoformat(raw.decode() if isinstance(raw, bytes) else str(raw))
    age = (get_clock().now() - beat).total_seconds()
    if age > 3 * heartbeat_seconds:
        return "down", f"last heartbeat {age:.0f}s ago"
    return "ok", f"last heartbeat {age:.0f}s ago"


def check_calendar(cal: TradingCalendar) -> tuple[HealthStatus, str]:
    today = to_ist(get_clock().now()).date()
    if not cal.covers(today):
        return "down", (
            f"no verified NSE calendar for {today.year} — add config/calendar/nse_{today.year}.yaml "
            "from the official NSE holiday circular; market jobs are blocked until then"
        )
    if today.month == 12 and not cal.covers(today + timedelta(days=31)):
        return "degraded", f"{today.year + 1} calendar not loaded yet"
    return "ok", f"years loaded: {', '.join(map(str, cal.years))}"


def check_kite(db: Session, settings: Settings) -> tuple[HealthStatus, str]:
    if not settings.kite_configured:
        return "not_configured", "set NEXUS_KITE_API_KEY / NEXUS_KITE_API_SECRET in .env"
    s = active_session(db)
    if s is None:
        return "degraded", "configured, but not logged in today (Settings → Connect Zerodha)"
    return "ok", f"logged in as {s.kite_user_id}; token expires {to_ist(s.expires_at):%d %b %H:%M} IST"


def check_feed(r: Redis, cal: TradingCalendar) -> tuple[HealthStatus, str]:
    raw = r.get(FEED_HEARTBEAT_KEY)
    if raw is None:
        return "down", "marketdata service not reporting"
    st = json.loads(raw)
    status_ = st.get("status")
    if status_ == "down":
        return "down", st.get("detail") or "feed down"
    if status_ in ("waiting_for_login", "no_universe", "starting", "connecting", "reconnecting"):
        return "degraded", f"{status_}: {st.get('detail', '')}".strip(": ")
    now = get_clock().now()
    market_open = cal.is_market_open(now) if cal.covers(to_ist(now).date()) else None
    last = st.get("last_tick_at")
    age = (now - datetime.fromisoformat(last)).total_seconds() if last else None
    if market_open and (age is None or age > 120):
        return "degraded", f"connected but no ticks for {age or 0:.0f}s during market hours"
    when = "market open" if market_open else "market closed" if market_open is False else "calendar unknown"
    return "ok", f"connected · {st.get('subscribed', 0)} instruments · {st.get('ticks_received', 0)} ticks · {when}"


def check_dq(db: Session) -> tuple[HealthStatus, str]:
    last = db.scalar(select(DqRun).order_by(DqRun.id.desc()).limit(1))
    errors = db.scalar(select(func.count()).select_from(DataQualityIncident).where(
        DataQualityIncident.status == "open", DataQualityIncident.severity == "error")) or 0
    if last is None:
        return "degraded", "no data-quality run yet (runs post-market, or Data Health → Run checks)"
    age_h = (get_clock().now() - last.started_at).total_seconds() / 3600
    detail = f"last run {age_h:.0f}h ago · {errors} open error incidents"
    if last.notes and last.notes.get("calendar_unavailable_years"):
        detail += f" · gap/stale checks skipped for {last.notes['calendar_unavailable_years']} (no calendar)"
    return ("degraded" if errors else "ok"), detail


def check_news(db: Session, settings: Settings, now: datetime) -> tuple[HealthStatus, str]:
    from app.db.models import NewsFetchRun

    if not settings.news_fetch_enabled:
        return "not_configured", "news fetching disabled (NEXUS_NEWS_FETCH_ENABLED=false)"
    rows = db.scalars(select(NewsFetchRun).where(NewsFetchRun.started_at >= now - timedelta(hours=2))).all()
    if not rows:
        return "degraded", "no fetch in the last 2 hours (worker runs every 15 minutes)"
    latest: dict[str, str] = {}
    for r in sorted(rows, key=lambda x: x.started_at):
        latest[r.source_id] = r.status
    bad = sorted(s for s, st in latest.items() if st != "ok")
    ok = len(latest) - len(bad)
    detail = f"{ok}/{len(latest)} sources OK in the last run"
    return ("ok" if not bad else "degraded"), detail + (f" · failing: {', '.join(bad)}" if bad else "")


def check_llm(db: Session, settings: Settings) -> tuple[HealthStatus, str]:
    from app.agents.llm import spent_today

    if not settings.llm_configured:
        return "not_configured", "no Anthropic key: AI classification off, deterministic news pipeline running"
    spent = spent_today(db)
    cap = settings.llm_daily_cap_inr
    detail = f"{settings.llm_classifier_model} · ₹{spent:.2f} of ₹{cap:.0f} today"
    if spent >= cap * settings.llm_soft_cap_pct / 100:
        return "degraded", detail + " · soft cap reached, non-critical agents paused"
    return "ok", detail


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def age_hours(now: datetime, stamp: object) -> float:
    return (now - datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))).total_seconds() / 3600


def check_backups(settings: Settings, now: datetime) -> tuple[HealthStatus, str]:
    """Nightly dump status (deploy/backup/backup.sh) and the last restore drill (scripts/restore_drill.sh)."""
    last = read_json(settings.backups_dir / "last_backup.json")
    if last is None:
        return "degraded", "no backup yet (the backup service writes backups/last_backup.json)"
    age_h = age_hours(now, last["at"])
    if not last.get("ok"):
        return "down", f"last backup failed {age_h:.0f}h ago: {last.get('message', '')}"
    detail = f"last backup {age_h:.0f}h ago ({int(last.get('bytes', 0)) / 1e6:.1f} MB)"
    if age_h > settings.backup_max_age_hours:
        return "down", detail + f", older than {settings.backup_max_age_hours}h"
    drill = read_json(settings.backups_dir / "last_restore_drill.json")
    if drill is None:
        return "degraded", detail + " · no restore drill yet (bash scripts/restore_drill.sh)"
    d_age = age_hours(now, drill["at"]) / 24
    detail += f" · restore drill {'passed' if drill.get('ok') else 'FAILED'} {d_age:.0f}d ago"
    if not drill.get("ok"):
        return "degraded", detail
    if d_age > settings.restore_drill_max_age_days:
        return "degraded", detail + f", older than {settings.restore_drill_max_age_days}d: run it again"
    return "ok", detail


def check_live(db: Session, settings: Settings) -> tuple[HealthStatus, str]:
    """Assisted live execution (Phase 15): idle in PAPER without live activity; otherwise reconciliation health."""
    from app.live import jobs as live_jobs
    from app.live import reconcile

    if current_mode(db) is Mode.PAPER and not live_jobs.has_activity(db):
        return "not_configured", "PAPER mode, no live positions or orders"
    run = reconcile.latest(db)
    if run is None:
        return "down", "live activity but no reconciliation with Zerodha yet"
    age_min = (get_clock().now() - run.ts).total_seconds() / 60
    if not run.ok:
        return "down", f"{len(run.issues)} reconciliation issue(s), new live entries blocked: {run.issues[0]}"
    if age_min > settings.live_reconcile_max_age_minutes:
        return "degraded", f"last clean reconciliation {age_min:.0f} min ago (is the Kite session active?)"
    return "ok", f"reconciled {age_min:.0f} min ago · {run.summary.get('nexus_positions', 0)} live position(s)"


def collect_health(db: Session, r: Redis, cal: TradingCalendar, settings: Settings) -> HealthReport:
    """All component checks; shared by the dashboard, /api/metrics and the worker watchdog."""
    now = get_clock().now()
    components = [
        _timed("database", lambda: check_database(db)),
        _timed("redis", lambda: check_redis(r)),
        _timed("worker", lambda: check_worker(r, settings.worker_heartbeat_seconds)),
        _timed("trading_calendar", lambda: check_calendar(cal)),
        _timed("zerodha_kite", lambda: check_kite(db, settings)),
        _timed("market_data_feed", lambda: check_feed(r, cal)),
        _timed("macro_feeds", lambda: macro_health(db, settings, now)),
        _timed("data_quality", lambda: check_dq(db)),
        _timed("news_feeds", lambda: check_news(db, settings, now)),
        _timed("llm", lambda: check_llm(db, settings)),
        _timed("backups", lambda: check_backups(settings, now)),
        _timed("live_execution", lambda: check_live(db, settings)),
    ]
    built = [c for c in components if c.status != "not_configured"]
    overall: HealthStatus = (
        "down" if any(c.status == "down" for c in built)
        else "degraded" if any(c.status == "degraded" for c in built)
        else "ok"
    )
    return HealthReport(overall=overall, mode=current_mode(db), components=components)


@router.get("/health/components", response_model=HealthReport)
def health_components(
    db: DbDep, r: RedisDep, cal: CalendarDep, settings: SettingsDep, _: UserDep
) -> HealthReport:
    return collect_health(db, r, cal, settings)


# ---------------------------------------------------------------- calendar


@router.get("/calendar/today", response_model=CalendarToday)
def calendar_today(cal: CalendarDep) -> CalendarToday:
    now = get_clock().now()
    today = to_ist(now).date()
    try:
        s = cal.session(today)
        nxt = cal.next_trading_day(today) if cal.covers(today + timedelta(days=15)) else None
        return CalendarToday(
            date_ist=today,
            status="ok",
            is_trading_day=s is not None,
            holiday=cal.holiday_name(today),
            session=SessionOut(**s.model_dump()) if s else None,
            market_open_now=cal.is_market_open(now),
            next_trading_day=nxt,
            years_loaded=cal.years,
            detail="from verified NSE calendar file",
        )
    except CalendarUnavailable as exc:
        return CalendarToday(
            date_ist=today, status="unavailable", is_trading_day=None, holiday=None, session=None,
            market_open_now=None, next_trading_day=None, years_loaded=cal.years, detail=str(exc),
        )
