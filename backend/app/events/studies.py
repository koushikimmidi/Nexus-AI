"""Event-study engine (spec §9.4), deterministic.

For each rule × affected group: event dates come from factor shocks (or classified news history); for each event the
group's equal-weighted **market-adjusted** abnormal return (stock − NIFTY 50) is summed over windows [0,+1], [0,+3],
[0,+5], [0,+20] and the pre-event drift [−5,−1]. One observation per event (avoids cross-sectional dependence).
Significance: one-sided bootstrap p (in the rule's direction), Benjamini–Hochberg across every test in the run.

A group is VALIDATED when window [0,+5] has n ≥ 20, mean in the expected direction and BH-adjusted p ≤ 0.10; DECAYING
when validated but the most recent third of events disagrees; otherwise UNVALIDATED with the reason.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock
from app.db.models import EventStudyResult, MarketEvent, Regime, RulePerformance, TransmissionRule
from app.events import factors as fx
from app.events import rules as rl
from app.market_data.universe import index_tokens
from app.portfolio.exposure import closes, stock_returns
from app.quant.stats import benjamini_hochberg, bootstrap_p_mean_le_zero

VERSION = "es-1.0"
WINDOWS: dict[str, tuple[int, int]] = {"pre": (-5, -1), "0,1": (0, 1), "0,3": (0, 3), "0,5": (0, 5), "0,20": (0, 20)}
KEY_WINDOW = "0,5"
MIN_EVENTS = 20
Q = 0.10


@dataclass
class GroupEvents:
    key: str
    rule_id: str
    direction: int  # +1 / −1, or 0 = sign comes from each event (with_sentiment)
    cars: dict[str, list[float]] = field(default_factory=lambda: {w: [] for w in WINDOWS})
    dates: list[date] = field(default_factory=list)
    signs: list[int] = field(default_factory=list)
    regimes: list[str] = field(default_factory=list)


def car(rets: dict[int, dict[date, float]], bench: dict[date, float], days: Sequence[date], i0: int,
        members: Sequence[int], a: int, b: int) -> float | None:
    """Equal-weighted cumulative market-adjusted return over trading days i0+a … i0+b. Members missing any day in the
    window are left out; None if nobody has the full window."""
    lo, hi = i0 + a, i0 + b
    if lo < 0 or hi >= len(days):
        return None
    window = days[lo:hi + 1]
    if any(d not in bench for d in window):
        return None
    vals = []
    for t in members:
        r = rets.get(t, {})
        if all(d in r for d in window):
            vals.append(sum(r[d] - bench[d] for d in window))
    return float(np.mean(vals)) if vals else None


def reaction_index(days: Sequence[date], event_day: date, same_session: bool) -> int | None:
    """Index of the first session that can react: the event day itself for Indian-session moves, else the next."""
    for i, d in enumerate(days):
        if d > event_day or (same_session and d == event_day):
            return i
    return None


def summarise(values: list[float], direction: int) -> dict[str, Any]:
    """Stats for one window. ``values`` are already sign-adjusted so the expected direction is positive."""
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": None, "median": None, "hit_rate": None, "std": None, "p_raw": None}
    arr = np.asarray(values, float)
    p = bootstrap_p_mean_le_zero(arr) if n >= 5 else None
    return {"n": n, "mean": round(float(arr.mean()) * (direction or 1), 6),
            "median": round(float(np.median(arr)) * (direction or 1), 6),
            "hit_rate": round(float((arr > 0).mean()), 4), "std": round(float(arr.std(ddof=1)), 6) if n > 1 else None,
            "p_raw": None if p is None else round(float(p), 6)}


def classify(key: dict[str, Any], recent: list[float]) -> tuple[str, str]:
    n, p_adj = key.get("n", 0), key.get("p_adj")
    if n < MIN_EVENTS:
        return "UNVALIDATED", f"only {n} events (need ≥ {MIN_EVENTS})"
    if key.get("hit_rate") is None or (key.get("p_raw") is None):
        return "UNVALIDATED", "insufficient data"
    signed_mean = float(np.mean(recent)) if recent else 0.0
    if p_adj is None or p_adj > Q:
        return "UNVALIDATED", f"not significant (BH-adjusted p = {p_adj})"
    if recent and (signed_mean <= 0 or float(np.mean([v > 0 for v in recent])) < 0.5):
        return "DECAYING", "significant over the full sample but the most recent third of events disagrees"
    return "VALIDATED", f"n = {n}, BH-adjusted p = {p_adj}"


# ------------------------------------------------------------------ data loading


def load_returns(db: Session, tokens: list[int], start: date, end: date) -> dict[int, dict[date, float]]:
    return {t: dict(stock_returns(closes(db, t, start, end))) for t in tokens}


def regime_on(db: Session) -> dict[date, str]:
    return {r.date: f"{r.trend}" for r in db.scalars(select(Regime))}


def event_dates_for_rule(db: Session, rule: dict[str, Any], start: date, end: date) -> list[tuple[date, bool, int]]:
    """(event day, same_session, sentiment sign) for a rule's trigger."""
    trig = rule["trigger"]
    if trig["type"] == "factor_move":
        series = fx.factor_series(db, trig["factor"], start - timedelta(days=400), end)
        sess = fx.same_day(trig["factor"])
        return [(d, sess, 0) for d, v, _ in fx.shocks(series)
                if d >= start and rl.matches_factor(trig, trig["factor"], v)]
    out = []
    since = datetime.combine(start, time(0), IST)
    q = select(MarketEvent).where(MarketEvent.kind == "news", MarketEvent.first_published_at >= since)
    for ev in db.scalars(q):
        sent = str((ev.payload or {}).get("sentiment") or "")
        if rl.matches_event_type(trig, ev.event_type, sent):
            local = ev.first_published_at.astimezone(IST)
            out.append((local.date(), local.time() < time(15, 30), {"positive": 1, "negative": -1}.get(sent, 0)))
    return out


def run(db: Session, as_of: date, years: float = 5.0) -> dict[str, Any]:
    """Run every rule's study, store versioned results, update rule statuses."""
    rl.sync(db)
    start = as_of - timedelta(days=int(365.25 * years))
    nifty = index_tokens(db, ["NIFTY 50"]).get("NIFTY 50")
    if nifty is None:
        return {"error": "NIFTY 50 index not in the instrument master; cannot compute abnormal returns"}
    bench = dict(stock_returns(closes(db, nifty, start - timedelta(days=40), as_of)))
    days = sorted(bench)
    regimes = regime_on(db)
    groups: list[GroupEvents] = []
    member_sets: dict[str, list[int]] = {}
    for rule in rl.load():
        evts = event_dates_for_rule(db, rule, start, as_of)
        for gi, item in enumerate(rule["affected"]):
            if item["select"].get("named"):
                continue  # depends on each event's named companies: tested once news history accumulates
            members = [m.token for m in rl.select_members(db, item["select"])]
            key = f"{rule['id']}:{gi}"
            member_sets[key] = members
            g = GroupEvents(key, rule["id"], rl.direction(item["direction"], "positive") if item["direction"] !=
                            "with_sentiment" else 0)
            groups.append(g)
            if not members:
                continue
            rets = load_returns(db, members, start - timedelta(days=40), as_of)
            for d, sess, sent in evts:
                i0 = reaction_index(days, d, sess)
                sign = g.direction or sent
                if i0 is None or sign == 0:
                    continue
                row = {w: car(rets, bench, days, i0, members, a, b) for w, (a, b) in WINDOWS.items()}
                if row[KEY_WINDOW] is None:
                    continue
                for w, v in row.items():
                    if v is not None:
                        g.cars[w].append(v * sign)
                g.dates.append(days[i0])
                g.signs.append(sign)
                g.regimes.append(regimes.get(days[i0], "unknown"))
    # stats + BH across all tests in this run
    tests: list[tuple[GroupEvents, str, dict[str, Any]]] = []
    for g in groups:
        for w in WINDOWS:
            tests.append((g, w, summarise(g.cars[w], g.direction)))
    idx = [i for i, (_, _, s) in enumerate(tests) if s["p_raw"] is not None]
    if idx:
        _, adj = benjamini_hochberg([tests[i][2]["p_raw"] for i in idx], q=Q)
        for i, a in zip(idx, adj, strict=True):
            tests[i][2]["p_adj"] = round(float(a), 6)
    now = get_clock().now()
    study_id = f"{VERSION}:{as_of.isoformat()}:{now:%H%M%S}"
    group_status: dict[str, tuple[str, str]] = {}
    for g, w, s in tests:
        breakdown: dict[str, Any] = {}
        if w == KEY_WINDOW:
            vals = g.cars[w]
            recent = vals[-max(1, len(vals) // 3):] if len(vals) >= 9 else []
            status, reason = classify(s, recent)
            if member_sets.get(g.key):  # groups with no companies in the database don't decide the rule's status
                group_status[g.key] = (status, reason)
            by_regime: dict[str, list[float]] = {}
            for v, rg in zip(vals, g.regimes, strict=False):
                by_regime.setdefault(rg, []).append(v)
            breakdown = {"status": status, "reason": reason, "members": len(member_sets.get(g.key, [])),
                         "by_regime": {k: {"n": len(v), "mean_signed": round(float(np.mean(v)), 6)}
                                       for k, v in by_regime.items()}}
        db.add(EventStudyResult(study_id=study_id, version=VERSION, rule_id=g.rule_id, group_key=g.key, window=w,
                                n=s["n"], mean=s["mean"], median=s["median"], hit_rate=s["hit_rate"], std=s["std"],
                                p_raw=s["p_raw"], p_adj=s.get("p_adj"), date_from=min(g.dates) if g.dates else None,
                                date_to=max(g.dates) if g.dates else None, regime_breakdown=breakdown,
                                computed_at=now))
    statuses = _update_rules(db, group_status, tests, as_of, now)
    db.flush()
    return {"study_id": study_id, "groups": len(groups), "tests": len(tests), "rules": statuses}


def _update_rules(db: Session, group_status: dict[str, tuple[str, str]], tests: list[tuple[GroupEvents, str,
                  dict[str, Any]]], as_of: date, now: datetime) -> dict[str, str]:
    out = {}
    for rid, rule in rl.current(db).items():
        mine = {k: v for k, v in group_status.items() if k.startswith(f"{rid}:")}
        statuses = [st for st, _ in mine.values()]
        if not mine:
            status, reason = "UNVALIDATED", "no testable group (named companies only, or none in the database)"
        elif statuses.count("VALIDATED") * 2 >= len(statuses):
            status, reason = "VALIDATED", f"{statuses.count('VALIDATED')}/{len(statuses)} groups validated"
        elif "DECAYING" in statuses:
            status, reason = "DECAYING", "recent events disagree with the historical effect"
        else:
            reasons = sorted({r for _, r in mine.values()})
            status, reason = "UNVALIDATED", "; ".join(reasons)[:500]
        if rule.status != "RETIRED":
            rule.status, rule.status_reason, rule.status_at = status, reason, now
        key = [s for g, w, s in tests if g.rule_id == rid and w == KEY_WINDOW and s["n"]]
        db.add(RulePerformance(rule_id=rid, version=rule.version, as_of=as_of,
                               n=sum(s["n"] for s in key), hit_rate=float(np.mean([s["hit_rate"] for s in key]))
                               if key else None, mean_ar=float(np.mean([s["mean"] for s in key])) if key else None,
                               p_adj=min((float(s["p_adj"]) for s in key if s.get("p_adj") is not None), default=None),
                               status=status, reason=reason, computed_at=now))
        out[rid] = status
    return out


def latest_group_results(db: Session) -> dict[str, EventStudyResult]:
    """Latest key-window result per group (used by the impact engine as evidence)."""
    out: dict[str, EventStudyResult] = {}
    for r in db.scalars(select(EventStudyResult).where(EventStudyResult.window == KEY_WINDOW)
                        .order_by(EventStudyResult.computed_at)):
        out[r.group_key] = r
    return out


def rules_table(db: Session) -> list[TransmissionRule]:
    return list(db.scalars(select(TransmissionRule).order_by(TransmissionRule.rule_id)))
