"""Deterministic data-quality checks on daily bars (pure functions; no I/O).

Each check returns ``Finding``s. Nothing here modifies data: a suspicious bar is reported, and a human or a later,
validated rule decides what to do (spec §2.1 "missing data is reported as missing").

Checks
- gaps:       trading days (per the verified NSE calendar) with no bar
- stale:      the latest bar is older than the last completed trading session
- outliers:   close-to-close log return beyond max(k x robust sigma, floor); flags likely corporate actions
- streaks:    runs of zero volume / perfectly flat bars
- cross:      daily close vs last intraday close of the same day disagree beyond tolerance
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from statistics import median
from typing import Any, Literal

from app.core.calendar import TradingCalendar
from app.core.clock import IST

Severity = Literal["info", "warn", "error"]
METHOD_VERSION = "dq-1.0"


@dataclass(frozen=True)
class DailyBar:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int


@dataclass
class Finding:
    check: str
    severity: Severity
    subject: str
    details: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------- gaps


def expected_sessions(cal: TradingCalendar, start: date, end: date) -> tuple[list[date], list[int]]:
    """Trading days in [start, end] for years the calendar covers, plus the list of uncovered years."""
    days: list[date] = []
    uncovered: set[int] = set()
    d = start
    while d <= end:
        if cal.covers(d):
            if cal.is_trading_day(d):
                days.append(d)
        else:
            uncovered.add(d.year)
        d += timedelta(days=1)
    return days, sorted(uncovered)


def find_gaps(bar_dates: Sequence[date], cal: TradingCalendar, end: date) -> tuple[list[Finding], list[int]]:
    if not bar_dates:
        return [], []
    have = set(bar_dates)
    expected, uncovered = expected_sessions(cal, min(bar_dates), end)
    missing = [d for d in expected if d not in have]
    findings: list[Finding] = []
    # merge consecutive missing sessions into one finding
    run: list[date] = []
    idx = {d: i for i, d in enumerate(expected)}
    for d in missing:
        if run and idx[d] != idx[run[-1]] + 1:
            findings.append(_gap(run))
            run = []
        run.append(d)
    if run:
        findings.append(_gap(run))
    return findings, uncovered


def _gap(run: list[date]) -> Finding:
    sev: Severity = "error" if len(run) >= 3 else "warn"
    return Finding("gap", sev, run[0].isoformat(), {"from": run[0].isoformat(), "to": run[-1].isoformat(),
                                                     "sessions": len(run)})


# ---------------------------------------------------------------- stale


def last_completed_session(cal: TradingCalendar, now: datetime, close: time = time(15, 30)) -> date | None:
    local = now.astimezone(IST)
    d = local.date()
    if not cal.covers(d):
        return None
    s = cal.session(d)
    if s is not None and local >= datetime.combine(d, close, IST):
        return d
    for _ in range(15):
        d -= timedelta(days=1)
        if not cal.covers(d):
            return None
        if cal.is_trading_day(d):
            return d
    return None


def find_stale(last_bar: date | None, cal: TradingCalendar, now: datetime) -> Finding | None:
    expected = last_completed_session(cal, now)
    if expected is None or last_bar is None:
        return None
    if last_bar < expected:
        return Finding("stale", "error", "latest", {"last_bar": last_bar.isoformat(), "expected": expected.isoformat()})
    return None


# ---------------------------------------------------------------- outliers

# Price factors (post/pre) of common Indian corporate actions; used to label outliers.
STANDARD_FACTORS: list[tuple[str, str, float]] = [
    ("split 1:2 or bonus 1:1", "split_or_bonus", 1 / 2),
    ("split 1:5", "split", 1 / 5),
    ("split 1:10", "split", 1 / 10),
    ("split 1:4", "split", 1 / 4),
    ("split 2:5", "split", 2 / 5),
    ("bonus 1:2", "bonus", 2 / 3),
    ("bonus 2:1", "bonus", 1 / 3),
    ("bonus 3:1", "bonus", 1 / 4),
    ("bonus 3:2", "bonus", 2 / 5),
    ("consolidation 5:1", "consolidation", 5.0),
    ("consolidation 10:1", "consolidation", 10.0),
]


def match_standard_factor(ratio: float, tol: float = 0.03) -> tuple[str, str, float] | None:
    best = None
    for label, kind, f in STANDARD_FACTORS:
        err = abs(ratio / f - 1)
        if err <= tol and (best is None or err < best[0]):
            best = (err, (label, kind, f))
    return best[1] if best else None


def robust_sigma(returns: Sequence[float]) -> float | None:
    if len(returns) < 20:
        return None
    m = median(returns)
    mad = median(abs(r - m) for r in returns)
    return 1.4826 * mad if mad > 0 else None


def find_outliers(bars: Sequence[DailyBar], k: float = 8.0, floor: float = 0.20, window: int = 60) -> list[Finding]:
    out: list[Finding] = []
    rets: list[float] = []
    for prev, cur in pairwise(bars):
        r = math.log(cur.close / prev.close)
        sigma = robust_sigma(rets[-window:])
        threshold = max(k * sigma, floor) if sigma else floor
        if abs(r) > threshold:
            ratio = cur.open / prev.close
            match = match_standard_factor(ratio) or match_standard_factor(cur.close / prev.close)
            details: dict[str, Any] = {
                "log_return": round(r, 6), "threshold": round(threshold, 6), "prev_close": prev.close,
                "open": cur.open, "close": cur.close, "sigma": round(sigma, 6) if sigma else None,
            }
            if match:
                details["possible_corporate_action"] = match[0]
            out.append(Finding("outlier", "warn", cur.date.isoformat(), details))
        else:
            rets.append(r)  # don't let outliers inflate the baseline
    return out


# ---------------------------------------------------------------- streaks


def find_streaks(bars: Sequence[DailyBar], min_len: int = 5) -> list[Finding]:
    out: list[Finding] = []

    def scan(pred: Any, check: str, sev: Severity) -> None:
        run: list[DailyBar] = []
        for b in [*bars, None]:
            if b is not None and pred(b):
                run.append(b)
                continue
            if len(run) >= min_len:
                out.append(Finding(check, sev, run[0].date.isoformat(),
                                   {"from": run[0].date.isoformat(), "to": run[-1].date.isoformat(),
                                    "sessions": len(run)}))
            run = []

    scan(lambda b: b.volume == 0, "zero_volume", "warn")
    scan(lambda b: b.open == b.high == b.low == b.close, "flat_bars", "info")
    return out


# ---------------------------------------------------------------- cross-source


def cross_check(daily_close: dict[date, float], intraday_last_close: dict[date, float], tol: float = 0.005
                ) -> list[Finding]:
    out = []
    for d, c in sorted(daily_close.items()):
        ic = intraday_last_close.get(d)
        if ic is None or c <= 0:
            continue
        diff = abs(ic / c - 1)
        if diff > tol:
            out.append(Finding("cross_mismatch", "warn", d.isoformat(),
                               {"daily_close": c, "intraday_last_close": ic, "diff_pct": round(100 * diff, 3)}))
    return out
