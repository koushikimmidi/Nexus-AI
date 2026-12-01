"""Compute and store technical snapshots for a universe on its latest closed daily bar."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import numpy as np
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock
from app.db.models import TechnicalSnapshot, candles_1d
from app.indicators.core import VERSION as IND_VERSION
from app.market_data.universe import index_tokens
from app.technical.engine import ENGINE_VERSION, Bars, Snapshot, snapshot


def load_bars(db: Session, token: int, since: date, until: date) -> Bars | None:
    rows = db.execute(select(candles_1d).where(
        candles_1d.c.instrument_token == token,
        candles_1d.c.ts >= datetime.combine(since, time(), IST),
        candles_1d.c.ts <= datetime.combine(until, time(23, 59), IST),
    ).order_by(candles_1d.c.ts)).all()
    if not rows:
        return None
    return Bars(
        dates=[r.ts.astimezone(IST).date() for r in rows],
        open=np.array([r.open for r in rows], dtype=float),
        high=np.array([r.high for r in rows], dtype=float),
        low=np.array([r.low for r in rows], dtype=float),
        close=np.array([r.close for r in rows], dtype=float),
        volume=np.array([r.volume for r in rows], dtype=float),
    )


def align(bench: Bars | None, dates: list[date]) -> np.ndarray | None:
    if bench is None:
        return None
    m = dict(zip(bench.dates, bench.close, strict=True))
    return np.array([m.get(d, np.nan) for d in dates], dtype=float)


def run(db: Session, tokens: list[int], as_of_date: date, lookback_days: int = 800) -> int:
    since = as_of_date - timedelta(days=lookback_days)
    nifty_tok = index_tokens(db, ["NIFTY 50"]).get("NIFTY 50")
    bench = load_bars(db, nifty_tok, since, as_of_date) if nifty_tok else None
    snaps: dict[int, Snapshot] = {}
    for tok in tokens:
        bars = load_bars(db, tok, since, as_of_date)
        if bars is None or bars.dates[-1] != as_of_date:
            continue  # no bar for this session: nothing to report (the DQ agent reports staleness)
        s = snapshot(bars, align(bench, bars.dates))
        if s is not None:
            snaps[tok] = s
    rs = {t: s.values["rs63_vs_nifty_pct"] for t, s in snaps.items() if s.values.get("rs63_vs_nifty_pct") is not None}
    ranked = sorted(rs.values())
    now = get_clock().now()
    for tok, s in snaps.items():
        rank = None
        if tok in rs and len(ranked) > 1:
            rank = round(100 * sum(v < rs[tok] for v in ranked) / (len(ranked) - 1), 2)
        values = {"instrument_token": tok, "date": s.date, "values": s.values, "flags": s.flags, "setups": s.setups,
                  "score_c1": s.c1, "c1_components": s.c1_components, "rs_rank": rank,
                  "engine_version": ENGINE_VERSION, "indicator_version": IND_VERSION,
                  "published_at": datetime.combine(s.date, time(15, 30), IST), "computed_at": now}
        stmt = insert(TechnicalSnapshot).values(**values)
        db.execute(stmt.on_conflict_do_update(index_elements=["instrument_token", "date"],
                                              set_={k: stmt.excluded[k] for k in values
                                                    if k not in ("instrument_token", "date")}))
    return len(snaps)
