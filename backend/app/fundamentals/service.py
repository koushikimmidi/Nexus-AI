"""Point-in-time reads and the daily fundamental snapshot (ratios, forensic, C5, C7).

``book_as_of`` only sees statements published by the cutoff and, for each period/line item, the latest version
published by then: a later restatement can never leak into an earlier date.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

import numpy as np
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock
from app.db.models import (
    BulkBlockDeal,
    CorporateAction,
    CorporateEvent,
    FinancialStatement,
    FundamentalSnapshot,
    IndexConstituent,
    Shareholding,
    SurveillanceEntry,
    TradingCalendarDay,
    candles_1d,
)
from app.fundamentals import ratios as rt

FINANCIAL_SECTOR_WORDS = ("financial", "bank", "nbfc", "insurance")


def cutoff_for(d: date) -> datetime:
    """End of day ``d`` in IST: what a reader could have seen after that day's close."""
    return datetime.combine(d, time(23, 59, 59), IST)


# ------------------------------------------------------------------ statements


def load_statements(db: Session, token: int) -> list[FinancialStatement]:
    return list(db.scalars(select(FinancialStatement).where(FinancialStatement.instrument_token == token)
                           .order_by(FinancialStatement.published_at, FinancialStatement.version)))


def build_book(rows: list[FinancialStatement], cutoff: datetime,
               consolidated: bool | None = None) -> tuple[rt.Book, str]:
    """Book from preloaded rows. ``consolidated=None`` prefers consolidated when any consolidated row is visible."""
    visible = [r for r in rows if r.published_at <= cutoff]
    if consolidated is None:
        consolidated = any(r.consolidated for r in visible)
    latest: dict[tuple[str, date, str], FinancialStatement] = {}
    first_pub: dict[tuple[str, date], datetime] = {}
    for r in visible:
        if r.consolidated != consolidated:
            continue
        k = (r.period_type, r.period_end, r.line_item)
        if k not in latest or r.version > latest[k].version:
            latest[k] = r
        pk = (r.period_type, r.period_end)
        first_pub[pk] = min(first_pub.get(pk, r.published_at), r.published_at)
    book = rt.Book()
    for (pt, end, item), r in latest.items():
        target = book.instants.setdefault(end, {}) if pt == "I" else book.flows.setdefault((pt, end), {})
        target[item] = float(r.value)
    book.published = {k: v.isoformat() for k, v in first_pub.items()}
    return book, "consolidated" if consolidated else "standalone"


def book_as_of(db: Session, token: int, cutoff: datetime) -> tuple[rt.Book, str]:
    return build_book(load_statements(db, token), cutoff)


# ------------------------------------------------------------------ prices, shares, sector


def closes_until(db: Session, token: int, until: date, since: date) -> list[tuple[date, float]]:
    rows = db.execute(select(candles_1d.c.ts, candles_1d.c.close).where(
        candles_1d.c.instrument_token == token,
        candles_1d.c.ts >= datetime.combine(since, time(0), IST),
        candles_1d.c.ts <= datetime.combine(until, time(23, 59), IST)).order_by(candles_1d.c.ts)).all()
    return [(ts.astimezone(IST).date(), float(c)) for ts, c in rows]


def share_adjustment(db: Session, token: int, after: date, until: date) -> float:
    """Multiplier for share counts from statements dated ``after`` when a confirmed split/bonus went ex later."""
    f = 1.0
    for ca in db.scalars(select(CorporateAction).where(
            CorporateAction.instrument_token == token, CorporateAction.status == "confirmed",
            CorporateAction.action_type.in_(("split", "bonus")), CorporateAction.ex_date > after,
            CorporateAction.ex_date <= until)):
        if float(ca.price_factor) > 0:
            f /= float(ca.price_factor)
    return f


def sector_of(db: Session, token: int) -> str | None:
    return db.scalar(select(IndexConstituent.industry).where(IndexConstituent.instrument_token == token,
                                                             IndexConstituent.industry.is_not(None)).limit(1))


def is_financial(sector: str | None) -> bool:
    return bool(sector) and any(w in sector.lower() for w in FINANCIAL_SECTOR_WORDS)  # type: ignore[union-attr]


# ------------------------------------------------------------------ per-company raw snapshot


def raw_snapshot(db: Session, token: int, as_of: date) -> dict[str, Any] | None:
    rows = load_statements(db, token)
    cut = cutoff_for(as_of)
    if not any(r.published_at <= cut for r in rows):
        return None
    book, basis = build_book(rows, cut)
    sector = sector_of(db, token)
    px_hist = closes_until(db, token, as_of, as_of - timedelta(days=365 * 5 + 30))
    price = px_hist[-1][1] if px_hist and (as_of - px_hist[-1][0]).days <= 7 else None
    shares = rt.latest_shares(book)
    periods = [e for (_, e) in book.flows] + list(book.instants)
    if shares and periods:
        shares *= share_adjustment(db, token, max(periods), as_of)
    out = rt.compute(book, price, shares, is_financial(sector))
    out["basis"] = basis
    out["sector"] = sector
    out["pe_history"] = pe_history(rows, px_hist, as_of, shares)
    return out


def pe_history(rows: list[FinancialStatement], px: list[tuple[date, float]], as_of: date,
               shares_now: float | None) -> list[float]:
    """Month-end P/E over the last five years, each using only statements public at that month end."""
    if not px or not shares_now:
        return []
    by_month: dict[tuple[int, int], tuple[date, float]] = {}
    for d, c in px:
        by_month[(d.year, d.month)] = (d, c)
    out: list[float] = []
    for d, c in sorted(by_month.values()):
        if d > as_of:
            break
        book, _ = build_book(rows, cutoff_for(d))
        pat, _ = rt.ttm(book, "pat")
        sh = rt.latest_shares(book) or shares_now
        if pat and pat > 0:
            out.append(c * sh / pat)
    return out


# ------------------------------------------------------------------ cross-sectional scores (C5, C7)


def pct_rank(values: list[float], x: float) -> float:
    """Percentile rank of x within values (0–100), ties counted half."""
    if not values:
        return 50.0
    below = sum(1 for v in values if v < x)
    equal = sum(1 for v in values if v == x)
    return 100.0 * (below + 0.5 * equal) / len(values)


QUALITY_METRICS = [("roce", 1), ("cfo_pat_3y", 1), ("debt_equity", -1), ("revenue_cagr_3y", 1)]


def score_c5(raws: dict[int, dict[str, Any]]) -> dict[int, tuple[float | None, dict[str, Any]]]:
    """SCORING.md C5 = 0.45·quality + 0.35·forensic + 0.20·valuation, computed across the snapshot universe."""
    by_sector: dict[str | None, list[int]] = defaultdict(list)
    for t, r in raws.items():
        by_sector[r.get("sector")].append(t)
    accr = [r["forensic"].get("accruals") for r in raws.values() if r["forensic"].get("accruals") is not None]
    accr_cut = float(np.percentile(accr, 90)) if len(accr) >= 10 else None
    out: dict[int, tuple[float | None, dict[str, Any]]] = {}
    for t, r in raws.items():
        comp: dict[str, Any] = {"notes": []}
        if is_financial(r.get("sector")):
            comp["notes"].append("financials sub-formula (ROA, GNPA, CAR) is not defined yet: C5 unavailable")
            out[t] = (None, comp)
            continue
        peers = by_sector[r.get("sector")]
        if len(peers) < 5:
            peers = list(raws)
            comp["notes"].append("fewer than 5 sector peers with data: ranked against the whole universe")
        ranks = []
        for m, sign in QUALITY_METRICS:
            x = r["ratios"].get(m)
            vals = [raws[p]["ratios"].get(m) for p in peers]
            vals = [v for v in vals if v is not None]
            if x is None or len(vals) < 3:
                comp[f"rank_{m}"] = None
                continue
            rk = pct_rank([sign * v for v in vals], sign * x)
            comp[f"rank_{m}"] = round(rk, 1)
            ranks.append(rk)
        quality = float(np.mean(ranks)) if ranks else None
        f = r["forensic"]
        if f.get("piotroski") is None and f.get("beneish_m") is None and f.get("altman_z") is None:
            forensic = None
        else:
            forensic = 100.0
            forensic -= 20 * (f.get("piotroski") is not None and f["piotroski"] <= 3)
            forensic -= 30 * (f.get("beneish_m") is not None and f["beneish_m"] > -1.78)
            forensic -= 25 * (f.get("altman_z") is not None and f["altman_z"] < 1.8)
            forensic -= 25 * (accr_cut is not None and f.get("accruals") is not None and f["accruals"] >= accr_cut)
            forensic = max(0.0, forensic)
        hist = r.get("pe_history") or []
        pe = r["ratios"].get("pe")
        valuation = 100.0 - pct_rank(hist, pe) if pe is not None and len(hist) >= 12 else None
        comp.update(quality=None if quality is None else round(quality, 1),
                    forensic=None if forensic is None else round(forensic, 1),
                    valuation=None if valuation is None else round(valuation, 1), pe_history_points=len(hist))
        parts = [(0.45, quality), (0.35, forensic), (0.20, valuation)]
        avail = [(w, v) for w, v in parts if v is not None]
        if len(avail) < 2:
            comp["notes"].append("fewer than two of quality/forensic/valuation available: C5 unavailable")
            out[t] = (None, comp)
            continue
        if len(avail) < 3:
            comp["notes"].append("weights renormalised over the available sub-scores")
        c5 = sum(w * v for w, v in avail) / sum(w for w, _ in avail)
        out[t] = (round(min(100.0, max(0.0, c5)), 1), comp)
    return out


def score_c7(db: Session, token: int, as_of: date) -> tuple[float | None, dict[str, Any]]:
    """SCORING.md C7, the parts NEXUS has data for: bulk/block deals (20 sessions) and promoter holding/pledge."""
    cut = cutoff_for(as_of)
    comp: dict[str, Any] = {"delivery": None, "oi_build": None,
                            "notes": ["delivery % needs NSE bhavcopy (D4); OI build-up is a later phase"]}
    deals = db.execute(select(BulkBlockDeal.side, BulkBlockDeal.qty).where(
        BulkBlockDeal.instrument_token == token, BulkBlockDeal.published_at <= cut,
        BulkBlockDeal.date > as_of - timedelta(days=28), BulkBlockDeal.date <= as_of)).all()
    if deals:
        net = sum(q if s == "BUY" else -q for s, q in deals)
        comp["deals"] = 100.0 if net > 0 else 0.0 if net < 0 else 50.0
        comp["deals_net_qty"] = int(net)
    else:
        comp["deals"] = 50.0 if db.scalar(select(BulkBlockDeal.id).where(BulkBlockDeal.published_at <= cut).limit(1)) \
            else None
        if comp["deals"] is None:
            comp["notes"].append("no bulk/block deal files imported")
    sh = db.execute(select(Shareholding.quarter_end, Shareholding.pct, Shareholding.pledged_pct,
                           Shareholding.published_at).where(
        Shareholding.instrument_token == token, Shareholding.category == "PROMOTER",
        Shareholding.published_at <= cut).order_by(Shareholding.quarter_end.desc(),
                                                   Shareholding.published_at.desc())).all()
    by_q: dict[date, tuple[float, float | None, datetime]] = {}
    for q, pct, pl, pub in sh:
        by_q.setdefault(q, (float(pct), None if pl is None else float(pl), pub))
    qs = sorted(by_q, reverse=True)
    if len(qs) >= 2 and (cut - by_q[qs[0]][2]).days <= 120:
        (p0, pl0, _), (p1, pl1, _) = by_q[qs[0]], by_q[qs[1]]
        pledge_up = pl0 is not None and pl1 is not None and pl0 > pl1
        comp["promoter"] = 0.0 if p0 < p1 or pledge_up else 100.0 if p0 > p1 else 50.0
        comp["promoter_change_pct"] = round(p0 - p1, 4)
        comp["pledge_change_pct"] = None if pl0 is None or pl1 is None else round(pl0 - pl1, 4)
    else:
        comp["promoter"] = None
        comp["notes"].append("needs two promoter shareholding quarters, the latest published within 120 days")
    vals = [comp[k] for k in ("delivery", "deals", "oi_build", "promoter") if comp.get(k) is not None]
    return (round(float(np.mean(vals)), 1) if vals else None), comp


# ------------------------------------------------------------------ snapshot job


def run(db: Session, tokens: list[int], as_of: date) -> int:
    raws: dict[int, dict[str, Any]] = {}
    for t in tokens:
        r = raw_snapshot(db, t, as_of)
        if r is not None:
            raws[t] = r
    c5 = score_c5(raws)
    now = get_clock().now()
    for t, r in raws.items():
        c7, c7c = score_c7(db, t, as_of)
        s5, s5c = c5[t]
        snap = db.get(FundamentalSnapshot, (t, as_of, rt.FORMULA_VERSION)) or FundamentalSnapshot(
            instrument_token=t, as_of=as_of, formula_version=rt.FORMULA_VERSION)
        snap.basis = r["basis"]
        snap.ratios = r["ratios"]
        snap.forensic = r["forensic"]
        snap.inputs = r["inputs"]
        snap.score_c5, snap.c5_components = s5, s5c
        snap.score_c7, snap.c7_components = c7, c7c
        snap.notes = r["notes"]
        snap.computed_at = now
        db.merge(snap)
    return len(raws)


# ------------------------------------------------------------------ calendar, surveillance, earnings


def trading_days_between(db: Session, start: date, end: date) -> tuple[int, bool]:
    """Trading sessions in (start, end]. Uses the verified NSE calendar when it covers the range, else weekdays
    (``exact=False``: holidays would only make the true count smaller)."""
    if end <= start:
        return 0, True
    rows = dict(db.execute(select(TradingCalendarDay.date, TradingCalendarDay.is_trading_day).where(
        TradingCalendarDay.exchange == "NSE", TradingCalendarDay.date > start,
        TradingCalendarDay.date <= end)).all())
    days = [start + timedelta(days=i) for i in range(1, (end - start).days + 1)]
    if all(d in rows for d in days):
        return sum(1 for d in days if rows[d]), True
    return sum(1 for d in days if d.weekday() < 5), False


def next_results(db: Session, token: int, on: date, at: datetime | None = None) -> dict[str, Any] | None:
    at = at or get_clock().now()
    ev = db.scalar(select(CorporateEvent).where(
        CorporateEvent.instrument_token == token, CorporateEvent.event_type == "RESULTS",
        CorporateEvent.event_date >= on, CorporateEvent.published_at <= at).order_by(CorporateEvent.event_date)
        .limit(1))
    if ev is None:
        return None
    n, exact = trading_days_between(db, on, ev.event_date)
    return {"date": ev.event_date, "trading_days": n, "exact": exact, "purpose": ev.purpose}


def surveillance_flags(db: Session, token: int, on: date, at: datetime | None = None) -> list[str]:
    at = at or get_clock().now()
    rows = db.execute(select(SurveillanceEntry.list_name, SurveillanceEntry.stage).where(
        SurveillanceEntry.instrument_token == token, SurveillanceEntry.valid_from <= on,
        or_(SurveillanceEntry.valid_to.is_(None), SurveillanceEntry.valid_to >= on),
        SurveillanceEntry.published_at <= at)).all()
    return sorted(f"{lst}{':' + st if st else ''}" for lst, st in rows)


def surveillance_loaded(db: Session) -> list[str]:
    return sorted(set(db.scalars(select(SurveillanceEntry.list_name).where(SurveillanceEntry.valid_to.is_(None)))))


def earnings_history(db: Session, token: int, bench_token: int | None, as_of: date) -> dict[str, Any]:
    """Per quarterly result: figures vs year-ago and prior quarter, the price reaction and post-results drift."""
    rows = load_statements(db, token)
    cut = cutoff_for(as_of)
    book, basis = build_book(rows, cut)
    qs = book.quarter_ends()
    px = closes_until(db, token, as_of, (qs[0] if qs else as_of) - timedelta(days=10))
    bpx = dict(closes_until(db, bench_token, as_of, (qs[0] if qs else as_of) - timedelta(days=10))) \
        if bench_token else {}
    dates = [d for d, _ in px]
    close = dict(px)
    out = []
    for q in qs:
        pub_s = book.published.get(("Q", q))
        if pub_s is None:
            continue
        pub = datetime.fromisoformat(pub_s).astimezone(IST)
        after_close = pub.time() >= time(15, 30)
        idx = next((i for i, d in enumerate(dates) if d > pub.date() or (d == pub.date() and not after_close)), None)
        it = book.flows[("Q", q)]
        yago = next((e for e in qs if rt._months_apart(e, q) == 12 and e < q), None)
        prev = next((e for e in qs if rt._months_apart(e, q) == 3 and e < q), None)

        def chg(item: str, ref: date | None, it: dict[str, float] = it) -> float | None:
            base = book.flows[("Q", ref)].get(item) if ref else None
            v = rt.div(None if it.get(item) is None or base is None else it[item] - base, abs(base) if base else None)
            return None if v is None else round(v, 4)

        rec: dict[str, Any] = {"quarter_end": q, "published_at": pub_s, "revenue": it.get("revenue"),
                               "pat": it.get("pat"), "eps": it.get("eps_basic"),
                               "revenue_yoy": chg("revenue", yago), "pat_yoy": chg("pat", yago),
                               "eps_yoy": chg("eps_basic", yago), "revenue_qoq": chg("revenue", prev),
                               "pat_qoq": chg("pat", prev), "reaction_day": None}
        if idx is not None and idx > 0:
            d0, before = dates[idx], dates[idx - 1]
            rec["reaction_day"] = d0
            rec["reaction"] = round(close[d0] / close[before] - 1, 4)
            if before in bpx and d0 in bpx:
                rec["reaction_excess"] = round(rec["reaction"] - (bpx[d0] / bpx[before] - 1), 4)
            for n in (5, 20):
                if idx + n < len(dates):
                    dn = dates[idx + n]
                    rec[f"drift_{n}d"] = round(close[dn] / close[d0] - 1, 4)
                    if d0 in bpx and dn in bpx:
                        rec[f"drift_{n}d_excess"] = round(rec[f"drift_{n}d"] - (bpx[dn] / bpx[d0] - 1), 4)
        out.append(rec)

    def stat(key: str) -> dict[str, Any]:
        v = [r[key] for r in out if r.get(key) is not None]
        return {"n": len(v), "mean": round(float(np.mean(v)), 4) if v else None,
                "positive_share": round(sum(1 for x in v if x > 0) / len(v), 3) if v else None}

    return {"basis": basis, "results": list(reversed(out)),
            "summary": {k: stat(k) for k in ("reaction", "reaction_excess", "drift_5d", "drift_20d",
                                             "drift_20d_excess")},
            "consensus": "unavailable (needs a licensed estimates source)",
            "note": "Small samples; past reactions describe this stock's history, not a forecast."}

