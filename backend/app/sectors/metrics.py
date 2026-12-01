"""Sector relative strength and rotation (``sector-1.0``).

* Returns over 1, 5, 10, 20, 60, 120 sessions.
* RS line = sector index / NIFTY 50.
* RRG-*style* quadrants (a transparent approximation, NOT the proprietary JdK RS-Ratio/RS-Momentum formulas):
    rs_ratio    = 100 x RS / SMA(RS, 50)                 (relative trend; >100 = outperforming its own recent average)
    rs_momentum = 100 x rs_ratio / rs_ratio[10 sessions ago]  (is relative trend improving?)
  leading (ratio ≥ 100, momentum ≥ 100) · weakening (≥100, <100) · lagging (<100, <100) · improving (<100, ≥100)
* Industry breadth: for the NIFTY 500 "Industry" groups from the official constituent file, % of members above their
  50-DMA and the members' average 20-session return.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import numpy as np
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock
from app.db.models import IndexConstituent, IndustryBreadth, SectorMetric, candles_1d
from app.indicators import core as ind
from app.market_data.universe import index_tokens

METHOD_VERSION = "sector-1.0"
WINDOWS = (1, 5, 10, 20, 60, 120)
RATIO_N, MOM_N = 50, 10


@dataclass
class SectorRow:
    date: date
    sector: str
    close: float
    returns: dict[int, float | None]
    rs: float | None
    rs_ratio: float | None
    rs_momentum: float | None
    quadrant: str | None


def quadrant(ratio: float | None, mom: float | None) -> str | None:
    if ratio is None or mom is None:
        return None
    if ratio >= 100:
        return "leading" if mom >= 100 else "weakening"
    return "improving" if mom >= 100 else "lagging"


def _v(x: float) -> float | None:
    return None if np.isnan(x) else round(float(x), 4)


def compute_sector(name: str, series: list[tuple[date, float]], bench: dict[date, float]) -> list[SectorRow]:
    dates = [d for d, _ in series if d in bench]
    if not dates:
        return []
    close = np.array([c for d, c in series if d in bench])
    b = np.array([bench[d] for d in dates])
    rs = close / b
    ratio = 100 * rs / ind.sma(rs, RATIO_N)
    mom = np.full(len(rs), np.nan)
    mom[MOM_N:] = 100 * ratio[MOM_N:] / ratio[:-MOM_N]
    out = []
    for i, d in enumerate(dates):
        rets = {w: (round(100 * (close[i] / close[i - w] - 1), 3) if i >= w else None) for w in WINDOWS}
        r, m = _v(ratio[i]), _v(mom[i])
        out.append(SectorRow(d, name, float(close[i]), rets, _v(rs[i]), r, m, quadrant(r, m)))
    return out


def compute_industry_breadth(
    members: dict[str, set[int]], closes: dict[int, list[tuple[date, float]]], dates: list[date]
) -> list[tuple[date, str, int, float | None, float | None]]:
    """Returns (date, industry, members_with_data, pct_above_50dma, avg_ret_20_pct)."""
    prepared: dict[int, tuple[dict[date, int], np.ndarray, np.ndarray]] = {}
    for tok, ser in closes.items():
        c = np.array([x[1] for x in ser])
        prepared[tok] = ({d: i for i, (d, _) in enumerate(ser)}, c, ind.sma(c, 50))
    out = []
    for d in dates:
        for industry, toks in members.items():
            above = n50 = n = 0
            rets: list[float] = []
            for t in toks:
                p = prepared.get(t)
                if p is None or d not in p[0]:
                    continue
                i = p[0][d]
                n += 1
                if not np.isnan(p[2][i]):
                    n50 += 1
                    above += p[1][i] > p[2][i]
                if i >= 20:
                    rets.append(100 * (p[1][i] / p[1][i - 20] - 1))
            if n:
                out.append((d, industry, n, round(100 * above / n50, 2) if n50 else None,
                            round(float(np.mean(rets)), 3) if rets else None))
    return out


# ---------------------------------------------------------------- DB


def _closes(db: Session, tokens: list[int], since: date) -> dict[int, list[tuple[date, float]]]:
    out: dict[int, list[tuple[date, float]]] = defaultdict(list)
    q = select(candles_1d.c.instrument_token, candles_1d.c.ts, candles_1d.c.close).where(
        candles_1d.c.instrument_token.in_(tokens), candles_1d.c.ts >= datetime.combine(since, time(), IST)
    ).order_by(candles_1d.c.ts)
    for tok, ts, cl in db.execute(q):
        out[int(tok)].append((ts.astimezone(IST).date(), float(cl)))
    return out


def run(db: Session, sector_indices: list[str], universe: str, start: date, end: date) -> dict[str, int]:
    toks = index_tokens(db, ["NIFTY 50", *sector_indices])
    if "NIFTY 50" not in toks:
        return {"sectors": 0, "industries": 0, "unresolved": len(sector_indices)}
    since = start - timedelta(days=400)
    closes = _closes(db, list(toks.values()), since)
    bench = dict(closes.get(toks["NIFTY 50"], []))
    now = get_clock().now()
    n_sec = 0
    for name in sector_indices:
        if name not in toks:
            continue
        for row in compute_sector(name, closes.get(toks[name], []), bench):
            if not (start <= row.date <= end):
                continue
            values = {"sector": name, "date": row.date, "close": row.close,
                      **{f"ret_{w}": row.returns[w] for w in WINDOWS}, "rs": row.rs, "rs_ratio": row.rs_ratio,
                      "rs_momentum": row.rs_momentum, "quadrant": row.quadrant, "method_version": METHOD_VERSION,
                      "published_at": datetime.combine(row.date, time(15, 30), IST), "computed_at": now}
            stmt = insert(SectorMetric).values(**values)
            upd = {k: stmt.excluded[k] for k in values if k not in ("sector", "date")}
            db.execute(stmt.on_conflict_do_update(index_elements=["sector", "date"], set_=upd))
            n_sec += 1

    # Industry breadth from current constituents' Industry field (membership as of each date).
    rows = db.scalars(select(IndexConstituent).where(
        IndexConstituent.index_name == universe, IndexConstituent.instrument_token.is_not(None),
        IndexConstituent.industry.is_not(None),
        or_(IndexConstituent.valid_to.is_(None), IndexConstituent.valid_to >= start),
    )).all()
    members: dict[str, set[int]] = defaultdict(set)
    for r in rows:
        if r.instrument_token is not None and r.industry:
            members[r.industry].add(int(r.instrument_token))
    n_ind = 0
    if members:
        all_toks = sorted({t for s in members.values() for t in s})
        mcloses = _closes(db, all_toks, since)
        dates = sorted({d for ser in mcloses.values() for d, _ in ser if start <= d <= end})
        for d, industry, n, pct, ret in compute_industry_breadth(members, mcloses, dates):
            values = {"date": d, "industry": industry, "members": n, "pct_above_50dma": pct, "avg_ret_20_pct": ret,
                      "computed_at": now}
            stmt = insert(IndustryBreadth).values(**values)
            upd = {k: stmt.excluded[k] for k in values if k not in ("industry", "date")}
            db.execute(stmt.on_conflict_do_update(index_elements=["industry", "date"], set_=upd))
            n_ind += 1
    return {"sectors": n_sec, "industries": n_ind, "unresolved": len([s for s in sector_indices if s not in toks])}
