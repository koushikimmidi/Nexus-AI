"""Factor series, shocks and extended sensitivities (spec §8.4; config/events/factors.yaml).

``sens-1.0``: 250-calendar-day univariate OLS betas with standard errors to the extended factor set, including each
company's own sector index. Stored in ``factor_sensitivities`` with ``window_days = 250``; the Risk Engine reads the
180-day ``exposure-1.0`` rows only, so nothing here changes a risk limit.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from functools import lru_cache
from typing import Any

import numpy as np
import yaml
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock
from app.core.config import REPO_ROOT
from app.db.models import FactorSensitivity, IndexConstituent, InstitutionalFlow
from app.macro.store import series_as_of
from app.market_data.universe import index_tokens
from app.portfolio.exposure import align, changes, closes, ols_beta, stock_returns

CONFIG = REPO_ROOT / "config" / "events" / "factors.yaml"
METHOD = "sens-1.0"
WINDOW = 250


@lru_cache
def config() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    return raw


def sector_index_for(industry: str | None) -> str | None:
    if not industry:
        return None
    for k, v in config()["sector_index"].items():
        if k.lower() == industry.lower():
            return str(v)
    return None


def flows_series(db: Session, start: date, end: date, as_of: datetime) -> list[tuple[date, float]]:
    """FII cash-segment net (₹ thousand crore) per day; FINAL supersedes PROVISIONAL; only what was public by as_of."""
    best: dict[date, tuple[str, float]] = {}
    for d, st, net in db.execute(select(InstitutionalFlow.date, InstitutionalFlow.status, InstitutionalFlow.net_cr)
                                 .where(InstitutionalFlow.category == "FII", InstitutionalFlow.segment == "CASH",
                                        InstitutionalFlow.date >= start, InstitutionalFlow.date <= end,
                                        InstitutionalFlow.published_at <= as_of)):
        if d not in best or (best[d][0] == "PROVISIONAL" and st == "FINAL"):
            best[d] = (st, float(net) / 1000)
    return sorted((d, v) for d, (_, v) in best.items())


def factor_series(db: Session, name: str, start: date, end: date) -> list[tuple[date, float]]:
    """Daily changes of a factor (or levels for flows), using only data public by the close of ``end``."""
    f = config()["factors"][name]
    as_of = datetime.combine(end, time(15, 30), IST)
    if f["source"] == "index":
        tok = index_tokens(db, [f["id"]]).get(f["id"])
        return changes(closes(db, tok, start, end), f["transform"]) if tok else []
    if f["source"] == "fred":
        return changes(series_as_of(db, f["id"], start, end, as_of), f["transform"])
    return flows_series(db, start, end, as_of)


def same_day(name: str) -> bool:
    """Indian index factors move the same session; overseas/FRED and flows data are known after the Indian close."""
    return bool(config()["factors"][name]["source"] == "index")


def zscores(series: list[tuple[date, float]], lookback: int = 250,
            min_obs: int = 60) -> list[tuple[date, float, float]]:
    """(date, change, z) where z uses the trailing ``lookback`` observations *before* that date (no look-ahead)."""
    out = []
    vals = [v for _, v in series]
    for i, (d, v) in enumerate(series):
        hist = vals[max(0, i - lookback):i]
        if len(hist) < min_obs:
            continue
        sd = float(np.std(hist, ddof=1))
        if sd > 0:
            out.append((d, v, (v - float(np.mean(hist))) / sd))
    return out


def shocks(series: list[tuple[date, float]], threshold: float | None = None) -> list[tuple[date, float, float]]:
    th = threshold if threshold is not None else float(config()["shock_z"])
    return [(d, v, z) for d, v, z in zscores(series) if abs(z) >= th]


def compute(db: Session, tokens: list[int], as_of: date) -> int:
    start = as_of - timedelta(days=WINDOW)
    facs = {name: factor_series(db, name, start - timedelta(days=10), as_of) for name in config()["factors"]}
    industries = dict(db.execute(select(IndexConstituent.instrument_token, IndexConstituent.industry).where(
        IndexConstituent.instrument_token.in_(tokens), IndexConstituent.industry.is_not(None))).all())
    sector_cache: dict[str, list[tuple[date, float]]] = {}
    now = get_clock().now()
    n = 0
    for tok in tokens:
        rets = stock_returns(closes(db, tok, start, as_of))
        series = dict(facs)
        sidx = sector_index_for(industries.get(tok))
        if sidx:
            if sidx not in sector_cache:
                itok = index_tokens(db, [sidx]).get(sidx)
                sector_cache[sidx] = changes(closes(db, itok, start - timedelta(days=10), as_of), "logret") \
                    if itok else []
            series["sector"] = sector_cache[sidx]
        for name, ch in series.items():
            ys, xs = align(rets, ch, same_day=name == "sector" or same_day(name))
            b = ols_beta(ys, xs)
            values = {"instrument_token": tok, "factor": name, "window_days": WINDOW, "as_of": as_of,
                      "beta": b.beta, "se": b.se, "r2": b.r2, "n": b.n, "method": METHOD, "computed_at": now}
            stmt = insert(FactorSensitivity).values(**values)
            db.execute(stmt.on_conflict_do_update(
                index_elements=["instrument_token", "factor", "window_days", "as_of"],
                set_={k: stmt.excluded[k] for k in ("beta", "se", "r2", "n", "method", "computed_at")}))
            n += 1
    return n


def latest(db: Session, factor: str, tokens: list[int] | None = None) -> dict[int, FactorSensitivity]:
    """Latest sens-1.0 row per company for one factor."""
    q = select(FactorSensitivity).where(FactorSensitivity.factor == factor, FactorSensitivity.window_days == WINDOW,
                                        FactorSensitivity.beta.is_not(None))
    if tokens is not None:
        q = q.where(FactorSensitivity.instrument_token.in_(tokens))
    out: dict[int, FactorSensitivity] = {}
    for r in db.scalars(q.order_by(FactorSensitivity.as_of)):
        out[r.instrument_token] = r
    return out
