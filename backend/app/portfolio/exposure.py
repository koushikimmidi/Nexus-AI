"""Factor sensitivities (univariate OLS betas), correlations and clustering (``exposure-1.0``).

Alignment rule (no look-ahead): an Indian trading day d is paired with the factor's change on the latest factor date
**strictly before** d (US/FRED markets close after India; their move reaches India the next session). NIFTY 50 is the
exception: same-day. Factor series are read point-in-time (``published_at <= as_of``) so a beta "as of D" uses only
data that was public at D.
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from itertools import pairwise

import numpy as np
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock
from app.db.models import FactorSensitivity, candles_1d
from app.macro.store import series_as_of
from app.market_data.universe import index_tokens

METHOD = "exposure-1.0"
# factor → (source, series id / index symbol, transform)
FACTORS: dict[str, tuple[str, str, str]] = {
    "nifty": ("index", "NIFTY 50", "logret"),
    "usdinr": ("fred", "DEXINUS", "logret"),
    "brent": ("fred", "DCOILBRENTEU", "logret"),
    "us10y": ("fred", "DGS10", "diff"),
    "nasdaq": ("fred", "NASDAQCOM", "logret"),
}


@dataclass(frozen=True)
class Beta:
    beta: float | None
    se: float | None
    r2: float | None
    n: int


def ols_beta(y: Sequence[float], x: Sequence[float], min_n: int = 40) -> Beta:
    ya, xa = np.asarray(y, float), np.asarray(x, float)
    n = int(ya.size)
    if n < min_n or xa.std() == 0:
        return Beta(None, None, None, n)
    xm, ym = xa - xa.mean(), ya - ya.mean()
    b = float((xm * ym).sum() / (xm**2).sum())
    resid = ym - b * xm
    s2 = float((resid**2).sum() / (n - 2))
    se = math.sqrt(s2 / float((xm**2).sum()))
    ss_tot = float((ym**2).sum())
    r2 = 1 - float((resid**2).sum()) / ss_tot if ss_tot > 0 else 0.0
    return Beta(round(b, 6), round(se, 6), round(r2, 4), n)


def changes(series: Sequence[tuple[date, float | None]], transform: str) -> list[tuple[date, float]]:
    vals = [(d, v) for d, v in series if v is not None and (transform == "diff" or v > 0)]
    out = []
    for (_d0, v0), (d1, v1) in pairwise(vals):
        out.append((d1, math.log(v1 / v0) if transform == "logret" else v1 - v0))
    return out


def stock_returns(closes: Sequence[tuple[date, float]]) -> list[tuple[date, float]]:
    return [(d1, math.log(c1 / c0)) for (_, c0), (d1, c1) in pairwise(closes) if c0 > 0 and c1 > 0]


def align(stock: Sequence[tuple[date, float]], factor: Sequence[tuple[date, float]], same_day: bool
          ) -> tuple[list[float], list[float]]:
    fdates = [d for d, _ in factor]
    fmap = dict(factor)
    ys, xs = [], []
    for d, r in stock:
        if same_day:
            if d in fmap:
                ys.append(r)
                xs.append(fmap[d])
            continue
        k = bisect.bisect_left(fdates, d) - 1  # latest factor date strictly before d
        if k >= 0 and (d - fdates[k]).days <= 5:
            ys.append(r)
            xs.append(factor[k][1])
    return ys, xs


def correlation(a: Sequence[tuple[date, float]], b: Sequence[tuple[date, float]], min_n: int = 30) -> float | None:
    bm = dict(b)
    pairs = [(x, bm[d]) for d, x in a if d in bm]
    if len(pairs) < min_n:
        return None
    xa, xb = np.array([p[0] for p in pairs]), np.array([p[1] for p in pairs])
    if xa.std() == 0 or xb.std() == 0:
        return None
    return round(float(np.corrcoef(xa, xb)[0, 1]), 4)


def clusters(tokens: list[int], corr: dict[tuple[int, int], float | None], threshold: float) -> list[list[int]]:
    """Connected components of the graph 'ρ > threshold' (union-find)."""
    parent = {t: t for t in tokens}

    def find(t: int) -> int:
        while parent[t] != t:
            parent[t] = parent[parent[t]]
            t = parent[t]
        return t

    for (a, b), c in corr.items():
        if c is not None and c > threshold and a in parent and b in parent:
            parent[find(a)] = find(b)
    groups: dict[int, list[int]] = {}
    for t in tokens:
        groups.setdefault(find(t), []).append(t)
    return sorted((sorted(g) for g in groups.values() if len(g) > 1), key=lambda g: (-len(g), g))


# ---------------------------------------------------------------- DB


def closes(db: Session, token: int, start: date, end: date) -> list[tuple[date, float]]:
    rows = db.execute(select(candles_1d.c.ts, candles_1d.c.close).where(
        candles_1d.c.instrument_token == token, candles_1d.c.ts >= datetime.combine(start, time(), IST),
        candles_1d.c.ts <= datetime.combine(end, time(23, 59), IST)).order_by(candles_1d.c.ts)).all()
    return [(ts.astimezone(IST).date(), float(c)) for ts, c in rows]


def factor_changes(db: Session, as_of: date, start: date) -> dict[str, list[tuple[date, float]]]:
    as_of_dt = datetime.combine(as_of, time(15, 30), IST)
    out: dict[str, list[tuple[date, float]]] = {}
    idx = index_tokens(db, ["NIFTY 50"])
    for name, (src, sid, tr) in FACTORS.items():
        if src == "index":
            tok = idx.get(sid)
            series: list[tuple[date, float | None]] = list(closes(db, tok, start, as_of)) if tok else []
        else:
            series = series_as_of(db, sid, start, as_of, as_of_dt)
        out[name] = changes(series, tr)
    return out


def compute_betas(db: Session, tokens: list[int], as_of: date, window_days: int = 180) -> int:
    start = as_of - timedelta(days=window_days)
    facs = factor_changes(db, as_of, start - timedelta(days=10))
    now = get_clock().now()
    n = 0
    for tok in tokens:
        rets = stock_returns(closes(db, tok, start, as_of))
        for name, ch in facs.items():
            ys, xs = align(rets, ch, same_day=FACTORS[name][0] == "index")
            b = ols_beta(ys, xs)
            values = {"instrument_token": tok, "factor": name, "window_days": window_days, "as_of": as_of,
                      "beta": b.beta, "se": b.se, "r2": b.r2, "n": b.n, "method": METHOD, "computed_at": now}
            stmt = insert(FactorSensitivity).values(**values)
            db.execute(stmt.on_conflict_do_update(
                index_elements=["instrument_token", "factor", "window_days", "as_of"],
                set_={k: stmt.excluded[k] for k in ("beta", "se", "r2", "n", "method", "computed_at")}))
            n += 1
    return n


def latest_betas(db: Session, token: int, window_days: int = 180) -> dict[str, float]:
    last = db.scalar(select(FactorSensitivity.as_of).where(FactorSensitivity.instrument_token == token,
                                                          FactorSensitivity.window_days == window_days)
                     .order_by(FactorSensitivity.as_of.desc()).limit(1))
    if last is None:
        return {}
    rows = db.scalars(select(FactorSensitivity).where(FactorSensitivity.instrument_token == token,
                                                      FactorSensitivity.window_days == window_days,
                                                      FactorSensitivity.as_of == last)).all()
    return {r.factor: r.beta for r in rows if r.beta is not None}
