"""Data Quality Agent: runs the checks over a universe and maintains ``data_quality_incidents``.

Incidents are keyed by (check, instrument, subject), so re-runs update rather than duplicate. An incident not seen
again in a later run of the same scope is marked resolved; one that reappears is reopened. ``symbol_data_ok`` is the
hard gate later phases use: any open ``error`` incident blocks new trades on that symbol (spec §21.1).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import and_, select, update
from sqlalchemy.orm import Session

from app.core.calendar import TradingCalendar
from app.core.clock import IST, get_clock, to_ist
from app.core.logging import get_logger
from app.data_quality import checks
from app.data_quality.checks import DailyBar, Finding
from app.db.models import DataQualityIncident, DqRun, candles_1d, candles_intraday
from app.market_data import corporate_actions as ca

log = get_logger(__name__)
CHECKS_RUN = ("gap", "stale", "outlier", "zero_volume", "flat_bars", "cross_mismatch")


@dataclass
class RunSummary:
    run_id: int
    instruments: int = 0
    findings: dict[str, int] = field(default_factory=dict)
    new_incidents: int = 0
    resolved: int = 0
    ca_candidates: int = 0
    uncovered_years: list[int] = field(default_factory=list)


def load_daily(db: Session, token: int, since: datetime | None = None) -> list[DailyBar]:
    q = select(candles_1d).where(candles_1d.c.instrument_token == token)
    if since is not None:
        q = q.where(candles_1d.c.ts >= since)
    rows = db.execute(q.order_by(candles_1d.c.ts)).all()
    return [DailyBar(r.ts.astimezone(IST).date(), r.open, r.high, r.low, r.close, r.volume) for r in rows]


def intraday_last_close(db: Session, token: int, interval: str, since: datetime) -> dict[date, float]:
    rows = db.execute(
        select(candles_intraday.c.ts, candles_intraday.c.close)
        .where(candles_intraday.c.instrument_token == token, candles_intraday.c.interval == interval,
               candles_intraday.c.ts >= since, candles_intraday.c.source == "kite_hist")
        .order_by(candles_intraday.c.ts)
    ).all()
    out: dict[date, float] = {}
    for ts, close in rows:
        out[ts.astimezone(IST).date()] = float(close)  # later bars overwrite → last close of the day
    return out


def _upsert(db: Session, f: Finding, token: int | None, run_id: int, now: datetime) -> bool:
    inc = db.scalar(select(DataQualityIncident).where(
        DataQualityIncident.check_name == f.check, DataQualityIncident.instrument_token == token,
        DataQualityIncident.subject == f.subject))
    if inc is None:
        db.add(DataQualityIncident(check_name=f.check, severity=f.severity, instrument_token=token,
                                   subject=f.subject, details=f.details, status="open", first_seen_at=now,
                                   last_seen_at=now, last_run_id=run_id))
        return True
    inc.details, inc.severity, inc.last_seen_at, inc.last_run_id = f.details, f.severity, now, run_id
    if inc.status == "resolved":
        inc.status, inc.resolved_at = "open", None
    return False


def run_daily_checks(
    db: Session,
    cal: TradingCalendar,
    tokens: list[int],
    scope: str,
    intraday_interval: str | None = None,
    lookback_days: int = 400,
) -> RunSummary:
    now = get_clock().now()
    run = DqRun(started_at=now, scope=scope)
    db.add(run)
    db.flush()
    summ = RunSummary(run_id=run.id)
    counts: dict[str, int] = defaultdict(int)
    uncovered: set[int] = set()
    since = now - timedelta(days=lookback_days)
    today = to_ist(now).date()

    for token in tokens:
        bars = load_daily(db, token, since)
        if not bars:
            continue
        summ.instruments += 1
        found: list[Finding] = []
        gaps, unc = checks.find_gaps([b.date for b in bars], cal, today)
        found += gaps
        uncovered.update(unc)
        stale = checks.find_stale(bars[-1].date, cal, now)
        if stale:
            found.append(stale)
        found += checks.find_outliers(bars)
        found += checks.find_streaks(bars)
        if intraday_interval:
            found += checks.cross_check({b.date: b.close for b in bars},
                                        intraday_last_close(db, token, intraday_interval, since))
        for f in found:
            counts[f.check] += 1
            summ.new_incidents += _upsert(db, f, token, run.id, now)
        summ.ca_candidates += ca.store_candidates(db, token, ca.detect(bars))

    # Resolve incidents in this scope that were not seen again.
    res = db.execute(
        update(DataQualityIncident)
        .where(and_(DataQualityIncident.instrument_token.in_(tokens),
                    DataQualityIncident.check_name.in_(CHECKS_RUN),
                    DataQualityIncident.status.in_(("open", "acknowledged")),
                    DataQualityIncident.last_run_id != run.id))
        .values(status="resolved", resolved_at=now)
    )
    summ.resolved = res.rowcount or 0  # type: ignore[attr-defined]
    summ.findings = dict(counts)
    summ.uncovered_years = sorted(uncovered)
    run.finished_at = get_clock().now()
    run.instruments = summ.instruments
    run.summary = {"findings": summ.findings, "new_incidents": summ.new_incidents, "resolved": summ.resolved,
                   "ca_candidates": summ.ca_candidates, "method_version": checks.METHOD_VERSION}
    notes: dict[str, Any] = {}
    if summ.uncovered_years:
        notes["calendar_unavailable_years"] = summ.uncovered_years
        notes["impact"] = "gap and stale checks skipped for these years (no verified NSE calendar)"
    run.notes = notes or None
    log.info("dq.run", scope=scope, **run.summary, notes=notes)
    return summ


def symbol_data_ok(db: Session, token: int) -> tuple[bool, list[str]]:
    rows = db.scalars(select(DataQualityIncident).where(
        DataQualityIncident.instrument_token == token, DataQualityIncident.status == "open",
        DataQualityIncident.severity == "error")).all()
    return (not rows, [f"{r.check_name}:{r.subject}" for r in rows])
