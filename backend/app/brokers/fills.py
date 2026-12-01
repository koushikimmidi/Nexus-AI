"""Paper fill model (``fill-1.0``), pure functions. Same conservative rules as the backtester:

* Market orders fill at the bar open ± slippage.
* Buy limit: at min(open × (1 + slip), limit) if the bar opens at/below the limit; else at the limit if the bar's low
  reaches it; else no fill. Sell limit (targets) mirrors this.
* Stop (SL-M sell): if the bar opens at/below the trigger, at open × (1 − slip) (gap-through); else at
  trigger × (1 − slip) if the low reaches it. (Kept for the model; the Risk Engine no longer allows SL-M, M06.)
* Stop-limit (SL sell, trigger ≥ limit): once triggered it is a sell limit at ``limit``. Gap through the trigger: at
  max(open × (1 − slip), limit) if the open is at/above the limit, at the limit if the bar trades back up to it,
  else unfilled (stays open). Triggered inside the bar: at max(trigger × (1 − slip), limit). Buy mirrors this.
* Capacity: at most ``participation`` (25%) of the bar's volume fills per bar → larger orders fill partially.
* A bar with high == low that closed below the previous close is treated as locked at the lower circuit:
  sells don't fill.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

FILL_MODEL = "fill-1.0"


@dataclass(frozen=True)
class Bar:
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    prev_close: float | None = None

    @property
    def locked_down(self) -> bool:
        return self.high == self.low and self.prev_close is not None and self.close < self.prev_close


def slippage(median_traded_value: float | None) -> float:
    return 0.0005 if (median_traded_value or 0) >= 1e9 else 0.0015


def fill_price(side: str, order_type: str, bar: Bar, slip: float, limit: float | None = None,
               trigger: float | None = None) -> float | None:
    if side == "SELL" and bar.locked_down:
        return None
    if order_type == "MARKET":
        return bar.open * (1 + slip) if side == "BUY" else bar.open * (1 - slip)
    if order_type == "LIMIT" and limit is not None:
        if side == "BUY":
            if bar.open <= limit:
                return min(bar.open * (1 + slip), limit)
            return limit if bar.low <= limit else None
        if bar.open >= limit:
            return max(bar.open * (1 - slip), limit)
        return limit if bar.high >= limit else None
    if order_type == "SL-M" and trigger is not None and side == "SELL":
        if bar.open <= trigger:
            return bar.open * (1 - slip)
        return trigger * (1 - slip) if bar.low <= trigger else None
    if order_type == "SL-M" and trigger is not None and side == "BUY":
        if bar.open >= trigger:
            return bar.open * (1 + slip)
        return trigger * (1 + slip) if bar.high >= trigger else None
    if order_type == "SL" and trigger is not None and limit is not None:
        if side == "SELL":
            if bar.open <= trigger:  # gapped through the trigger: now a resting sell limit
                if bar.open >= limit:
                    return max(bar.open * (1 - slip), limit)
                return limit if bar.high >= limit else None
            return max(trigger * (1 - slip), limit) if bar.low <= trigger else None
        if bar.open >= trigger:
            if bar.open <= limit:
                return min(bar.open * (1 + slip), limit)
            return limit if bar.low <= limit else None
        return min(trigger * (1 + slip), limit) if bar.high >= trigger else None
    return None


def capacity(remaining: int, bar_volume: float, participation: float = 0.25) -> int:
    return max(0, min(remaining, math.floor(bar_volume * participation)))
