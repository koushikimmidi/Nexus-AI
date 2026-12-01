"""Build 1-minute OHLCV bars from live ticks (pure, deterministic, unit-tested).

* A bar is keyed by the minute of the tick's exchange timestamp (UTC).
* Bar volume = increase in Kite's cumulative day volume across the bar. A drop in the cumulative figure (new
  session) resets the baseline.
* A bar closes when a tick for a later minute arrives, or when ``flush_due`` runs after the minute end + grace.
* Late ticks for an already-closed minute are ignored for bars (they are still stored as raw ticks).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.market_data.candles import Candle

MINUTE = timedelta(minutes=1)


def minute_floor(ts: datetime) -> datetime:
    return ts.replace(second=0, microsecond=0)


@dataclass
class _Working:
    start: datetime
    open: float
    high: float
    low: float
    close: float
    vol_start: int | None
    vol_last: int | None


class MinuteBarBuilder:
    def __init__(self, grace: timedelta = timedelta(seconds=2)) -> None:
        self._bars: dict[int, _Working] = {}
        self._baseline: dict[int, int] = {}  # cumulative volume at end of previous bar
        self._closed_until: dict[int, datetime] = {}
        self._grace = grace
        self._lock = threading.Lock()

    def _close(self, token: int, w: _Working) -> tuple[int, Candle]:
        vol = 0
        if w.vol_last is not None:
            base = self._baseline.get(token, w.vol_start if w.vol_start is not None else w.vol_last)
            if w.vol_last < base:  # cumulative counter reset (new session)
                base = 0
            vol = w.vol_last - base
            self._baseline[token] = w.vol_last
        self._closed_until[token] = w.start + MINUTE
        return token, Candle(ts=w.start, open=w.open, high=w.high, low=w.low, close=w.close, volume=vol)

    def on_tick(self, token: int, ts: datetime, ltp: float, cum_volume: int | None) -> list[tuple[int, Candle]]:
        if ltp <= 0:
            return []
        start = minute_floor(ts)
        closed: list[tuple[int, Candle]] = []
        with self._lock:
            if token in self._closed_until and start < self._closed_until[token]:
                return []  # late tick
            w = self._bars.get(token)
            if w is not None and start > w.start:
                closed.append(self._close(token, w))
                w = None
            if w is None:
                self._bars[token] = _Working(start, ltp, ltp, ltp, ltp, cum_volume, cum_volume)
            else:
                w.high = max(w.high, ltp)
                w.low = min(w.low, ltp)
                w.close = ltp
                if cum_volume is not None:
                    w.vol_last = cum_volume
                    if w.vol_start is None:
                        w.vol_start = cum_volume
        return closed

    def flush_due(self, now: datetime) -> list[tuple[int, Candle]]:
        out = []
        with self._lock:
            for token, w in list(self._bars.items()):
                if w.start + MINUTE + self._grace <= now:
                    out.append(self._close(token, w))
                    del self._bars[token]
        return out
