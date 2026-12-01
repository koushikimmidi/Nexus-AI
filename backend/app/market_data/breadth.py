"""Market breadth from stored daily closes (pure computation + a loader).

For each date: advances/declines/unchanged vs the previous close, % of members above their 20/50/200-day simple
moving averages (only members with enough history count), and new 52-week (252-session) closing highs/lows.

Membership is point-in-time from the first constituent import onward; earlier dates use the earliest known list and
are flagged ``membership_point_in_time = false`` (survivorship caveat, 02_GAP_RISK_ANALYSIS G3).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock
from app.db.models import IndexConstituent, MarketBreadth, candles_1d

METHOD_VERSION = "breadth-1.0"


@dataclass
class BreadthRow:
    date: date
    members_used: int
    advances: int
    declines: int
    unchanged: int
    pct_above_20dma: float | None
    pct_above_50dma: float | None
    pct_above_200dma: float | None
    new_52w_highs: int
    new_52w_lows: int
    membership_point_in_time: bool


class _Rolling:
    def __init__(self, n: int) -> None:
        self.n = n
        self.q: deque[float] = deque()
        self.s = 0.0

    def push(self, x: float) -> None:
        self.q.append(x)
        self.s += x
        if len(self.q) > self.n:
            self.s -= self.q.popleft()

    def mean(self) -> float | None:
        return self.s / self.n if len(self.q) == self.n else None


class _TokState:
    def __init__(self) -> None:
        self.prev: float | None = None
        self.ma = {n: _Rolling(n) for n in (20, 50, 200)}
        self.hist: deque[float] = deque(maxlen=252)


def compute(
    closes: dict[int, Sequence[tuple[date, float]]],
    dates: Sequence[date],
    members_at: Callable[[date], tuple[set[int], bool]],
) -> list[BreadthRow]:
    """``closes``: per token, (date, close) ascending. ``members_at(d)`` → (token set, is_point_in_time)."""
    by_token = {t: dict(series) for t, series in closes.items()}
    state = {t: _TokState() for t in closes}
    out: list[BreadthRow] = []
    for d in dates:
        members, pit = members_at(d)
        adv = dec = unch = hi = lo = used = 0
        above = {20: [0, 0], 50: [0, 0], 200: [0, 0]}
        for t, series in by_token.items():
            c = series.get(d)
            if c is None:
                continue
            st = state[t]
            prev = st.prev
            for roll in st.ma.values():
                roll.push(c)
            if t in members:
                used += 1
                if prev is not None:
                    adv += c > prev
                    dec += c < prev
                    unch += c == prev
                for n, roll in st.ma.items():
                    m = roll.mean()
                    if m is not None:
                        above[n][1] += 1
                        above[n][0] += c > m
                if len(st.hist) == 252:
                    hi += c > max(st.hist)
                    lo += c < min(st.hist)
            st.hist.append(c)
            st.prev = c
        if used == 0:
            continue
        out.append(BreadthRow(
            date=d, members_used=used, advances=adv, declines=dec, unchanged=unch,
            pct_above_20dma=100 * above[20][0] / above[20][1] if above[20][1] else None,
            pct_above_50dma=100 * above[50][0] / above[50][1] if above[50][1] else None,
            pct_above_200dma=100 * above[200][0] / above[200][1] if above[200][1] else None,
            new_52w_highs=hi, new_52w_lows=lo, membership_point_in_time=pit,
        ))
    return out


def membership_function(db: Session, index_name: str) -> Callable[[date], tuple[set[int], bool]]:
    rows = db.scalars(select(IndexConstituent).where(IndexConstituent.index_name == index_name,
                                                     IndexConstituent.instrument_token.is_not(None))).all()
    if not rows:
        return lambda d: (set(), False)
    first_import = min(r.valid_from for r in rows)
    earliest = {int(r.instrument_token) for r in rows if r.valid_from == first_import and r.instrument_token}

    def members_at(d: date) -> tuple[set[int], bool]:
        if d < first_import:
            return earliest, False
        active = {int(r.instrument_token) for r in rows if r.instrument_token is not None
                  and r.valid_from <= d and (r.valid_to is None or r.valid_to >= d)}
        return active, True

    return members_at


def run(db: Session, index_name: str, start: date, end: date) -> int:
    members_at = membership_function(db, index_name)
    tokens: set[int] = set()
    for tok_val in db.scalars(select(IndexConstituent.instrument_token).where(
            IndexConstituent.index_name == index_name, IndexConstituent.instrument_token.is_not(None))):
        if tok_val is not None:
            tokens.add(int(tok_val))
    if not tokens:
        return 0
    lookback_start = datetime.combine(start - timedelta(days=730), time(), IST)  # 252 sessions + 200-DMA warm-up
    q = select(candles_1d.c.instrument_token, candles_1d.c.ts, candles_1d.c.close).where(
        candles_1d.c.instrument_token.in_(tokens), candles_1d.c.ts >= lookback_start,
        candles_1d.c.ts <= datetime.combine(end, time(23, 59), IST),
    ).order_by(candles_1d.c.ts)
    closes: dict[int, Sequence[tuple[date, float]]] = {}
    all_dates: set[date] = set()
    for tok, ts, close in db.execute(q):
        d = ts.astimezone(IST).date()
        closes.setdefault(int(tok), []).append((d, float(close)))  # type: ignore[attr-defined]
        all_dates.add(d)
    rows = compute(closes, sorted(all_dates), members_at)
    now = get_clock().now()
    n = 0
    for row in rows:
        if row.date < start:
            continue
        values = {**row.__dict__, "universe": index_name, "computed_at": now, "method_version": METHOD_VERSION,
                  "published_at": datetime.combine(row.date, time(15, 30), IST)}
        stmt = insert(MarketBreadth).values(**values)
        update_cols = {k: stmt.excluded[k] for k in values if k not in ("universe", "date")}
        db.execute(stmt.on_conflict_do_update(index_elements=["universe", "date"], set_=update_cols))
        n += 1
    return n
