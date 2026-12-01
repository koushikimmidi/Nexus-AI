"""Price structure and candle patterns (causal).

Swing points are pivots with ``left`` lower highs / higher lows before and ``right`` after. A pivot at bar i is only
*known* at bar i + right, so every consumer receives ``confirmed_at`` and must not use a swing before that bar.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

from app.indicators.core import Arr


@dataclass(frozen=True)
class Swing:
    kind: Literal["high", "low"]
    index: int
    confirmed_at: int
    price: float


def swings(high: Arr, low: Arr, left: int = 3, right: int = 3) -> list[Swing]:
    out: list[Swing] = []
    n = len(high)
    for i in range(left, n - right):
        h, lo = high[i], low[i]
        if h > high[i - left : i].max() and h >= high[i + 1 : i + right + 1].max():
            out.append(Swing("high", i, i + right, float(h)))
        if lo < low[i - left : i].min() and lo <= low[i + 1 : i + right + 1].min():
            out.append(Swing("low", i, i + right, float(lo)))
    return out


def known_swings(all_swings: list[Swing], at: int) -> list[Swing]:
    return [s for s in all_swings if s.confirmed_at <= at]


def structure(sw: list[Swing]) -> dict[str, str | None]:
    """Label the last two confirmed highs (HH/LH) and lows (HL/LL)."""
    highs = [s for s in sw if s.kind == "high"]
    lows = [s for s in sw if s.kind == "low"]
    hi = None if len(highs) < 2 else ("HH" if highs[-1].price > highs[-2].price else "LH")
    lo = None if len(lows) < 2 else ("HL" if lows[-1].price > lows[-2].price else "LL")
    trend = "up" if (hi, lo) == ("HH", "HL") else "down" if (hi, lo) == ("LH", "LL") else "mixed"
    return {"highs": hi, "lows": lo, "trend": trend if hi and lo else None}


def candle_patterns(o: Arr, h: Arr, lo: Arr, c: Arr, i: int) -> list[str]:
    """Patterns completed by bar i (uses bars i-1 and i only)."""
    pats: list[str] = []
    body = abs(c[i] - o[i])
    rng = h[i] - lo[i]
    if rng <= 0:
        return pats
    upper = h[i] - max(o[i], c[i])
    lower = min(o[i], c[i]) - lo[i]
    if body <= 0.1 * rng:
        pats.append("doji")
    if lower >= 2 * body and upper <= 0.25 * rng and body > 0:
        pats.append("hammer")
    if upper >= 2 * body and lower <= 0.25 * rng and body > 0:
        pats.append("shooting_star")
    if i >= 1:
        pb_hi, pb_lo = max(o[i - 1], c[i - 1]), min(o[i - 1], c[i - 1])
        if c[i] > o[i] and c[i - 1] < o[i - 1] and c[i] >= pb_hi and o[i] <= pb_lo:
            pats.append("bullish_engulfing")
        if c[i] < o[i] and c[i - 1] > o[i - 1] and o[i] >= pb_hi and c[i] <= pb_lo:
            pats.append("bearish_engulfing")
        if h[i] < h[i - 1] and lo[i] > lo[i - 1]:
            pats.append("inside_bar")
    return pats


def rsi_divergence(close_lows_highs: list[Swing], rsi_values: Arr) -> str | None:
    """Regular divergence on the last two confirmed swings of the same kind."""
    lows = [s for s in close_lows_highs if s.kind == "low"]
    highs = [s for s in close_lows_highs if s.kind == "high"]
    if len(lows) >= 2:
        a, b = lows[-2], lows[-1]
        if b.price < a.price and rsi_values[b.index] > rsi_values[a.index] and not np.isnan(rsi_values[a.index]):
            return "bullish"
    if len(highs) >= 2:
        a, b = highs[-2], highs[-1]
        if b.price > a.price and rsi_values[b.index] < rsi_values[a.index] and not np.isnan(rsi_values[a.index]):
            return "bearish"
    return None


def whipsaws(close: Arr, ma: Arr, lookback: int = 20) -> int:
    """Number of times close crossed the moving average in the last ``lookback`` bars (chop detector)."""
    s = np.sign(close[-lookback - 1 :] - ma[-lookback - 1 :])
    s = s[~np.isnan(s)]
    return int(np.count_nonzero(np.diff(s) != 0)) if s.size > 1 else 0
