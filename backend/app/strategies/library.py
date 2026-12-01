"""The first four strategies (spec §20 #1, #4, #8, #10). Long-only, daily bars, version 1.0.0, state DRAFT.

None of these is assumed to have an edge. They exist to be tested; most strategies fail validation and that is
an acceptable, expected outcome (spec §2, "no trade is a valid output").
"""

from __future__ import annotations

import math

import numpy as np

from app.indicators import core as ind
from app.indicators.core import Arr
from app.strategies.base import Entry, ParamSpec, PositionView, Strategy, StrategySpec, register
from app.technical.engine import Bars

TREND_REGIMES = {"strong_bullish": "suited", "weak_bullish": "neutral", "sideways": "unsuited",
                 "weak_bearish": "unsuited", "strong_bearish": "unsuited"}


def _ok(*vals: float) -> bool:
    return all(not math.isnan(v) for v in vals)


@register
class EmaCrossover(Strategy):
    spec = StrategySpec(
        id="ema_9_15_cross", name="EMA 9/15 crossover", version="1.0.0",
        hypothesis="Short-term momentum shifts (EMA9 crossing above EMA15) within an established uptrend tend to "
                   "continue for several sessions.",
        timeframe="day", direction="long",
        params={
            "fast": ParamSpec(9, 5, 15, "fast EMA length", True),
            "slow": ParamSpec(15, 10, 30, "slow EMA length", True),
            "adx_min": ParamSpec(20, 10, 35, "minimum ADX(14) for trend strength"),
            "stop_atr": ParamSpec(2.0, 1.0, 4.0, "initial stop distance in ATR(14)"),
            "target_r": ParamSpec(2.0, 1.0, 5.0, "profit target in R"),
            "time_stop_bars": ParamSpec(20, 5, 60, "exit after this many bars", True),
        },
        entry_rules="EMA(fast) crosses above EMA(slow) on the closed bar; close > EMA200; ADX(14) ≥ adx_min.",
        exit_rules="EMA(fast) crosses back below EMA(slow) at a close → exit next open.",
        stop_rule="entry − stop_atr × ATR(14) at signal.", target_rule="entry + target_r × initial risk.",
        trailing_rule="none", regime_suitability=TREND_REGIMES,
    )

    def prepare(self, bars: Bars) -> dict[str, Arr]:
        c = bars.close
        return {"f": ind.ema(c, int(self.p["fast"])), "s": ind.ema(c, int(self.p["slow"])), "e200": ind.ema(c, 200),
                "adx": ind.adx(bars.high, bars.low, c)[2], "atr": ind.atr(bars.high, bars.low, c)}

    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None:
        if i < 1 or not _ok(x["f"][i - 1], x["s"][i - 1], x["e200"][i], x["adx"][i], x["atr"][i]):
            return None
        crossed = x["f"][i - 1] <= x["s"][i - 1] and x["f"][i] > x["s"][i]
        c = bars.close[i]
        if not (crossed and c > x["e200"][i] and x["adx"][i] >= self.p["adx_min"]):
            return None
        stop = c - self.p["stop_atr"] * x["atr"][i]
        return Entry(stop, c + self.p["target_r"] * (c - stop), "ema_cross_up", float(x["adx"][i]))

    def exit(self, x: dict[str, Arr], i: int, bars: Bars, pos: PositionView) -> str | None:
        return "ema_cross_down" if _ok(x["f"][i], x["s"][i]) and x["f"][i] < x["s"][i] else None


@register
class SupertrendContinuation(Strategy):
    spec = StrategySpec(
        id="supertrend_continuation", name="Supertrend continuation", version="1.0.0",
        hypothesis="A Supertrend flip to up while price is above its 50-day EMA marks the resumption of an uptrend.",
        timeframe="day", direction="long",
        params={
            "period": ParamSpec(10, 7, 20, "Supertrend ATR period", True),
            "mult": ParamSpec(3.0, 1.5, 5.0, "Supertrend ATR multiple"),
            "time_stop_bars": ParamSpec(30, 5, 80, "exit after this many bars", True),
        },
        entry_rules="Supertrend direction flips from −1 to +1 on the closed bar and close > EMA50.",
        exit_rules="Supertrend flips back to −1 at a close → exit next open.",
        stop_rule="Supertrend line at signal.", target_rule="none (trend following).",
        trailing_rule="stop follows the Supertrend line upward.", regime_suitability=TREND_REGIMES,
    )

    def prepare(self, bars: Bars) -> dict[str, Arr]:
        line, d = ind.supertrend(bars.high, bars.low, bars.close, int(self.p["period"]), self.p["mult"])
        return {"line": line, "dir": d.astype(float), "e50": ind.ema(bars.close, 50)}

    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None:
        if i < 1 or not _ok(x["line"][i], x["e50"][i]):
            return None
        if x["dir"][i - 1] == -1 and x["dir"][i] == 1 and bars.close[i] > x["e50"][i] and x["line"][i] < bars.close[i]:
            return Entry(float(x["line"][i]), None, "supertrend_flip_up", float(bars.close[i] / x["e50"][i]))
        return None

    def exit(self, x: dict[str, Arr], i: int, bars: Bars, pos: PositionView) -> str | None:
        return "supertrend_flip_down" if x["dir"][i] == -1 else None

    def trail(self, x: dict[str, Arr], i: int, bars: Bars, pos: PositionView) -> float | None:
        return float(x["line"][i]) if x["dir"][i] == 1 and _ok(x["line"][i]) else None


@register
class VolumeBreakout(Strategy):
    spec = StrategySpec(
        id="volume_breakout", name="Volume breakout", version="1.0.0",
        hypothesis="A close above the prior N-day high on unusually high volume, closing near the day's high, signals "
                   "demand that tends to follow through.",
        timeframe="day", direction="long",
        params={
            "lookback": ParamSpec(20, 10, 60, "breakout lookback (prior highs)", True),
            "rvol_min": ParamSpec(1.5, 1.2, 4.0, "minimum relative volume vs prior 20 sessions"),
            "close_pos_min": ParamSpec(0.7, 0.5, 1.0, "close position within the day's range (0..1)"),
            "stop_atr": ParamSpec(1.5, 0.75, 3.0, "initial stop in ATR(14)"),
            "target_r": ParamSpec(3.0, 1.5, 6.0, "profit target in R"),
            "trail_atr": ParamSpec(3.0, 1.5, 5.0, "chandelier trail in ATR from the highest close, after +1R"),
            "time_stop_bars": ParamSpec(15, 5, 40, "exit after this many bars", True),
        },
        entry_rules="close > highest high of the previous `lookback` bars; RVOL ≥ rvol_min; close in top of range.",
        exit_rules="none beyond stop/target/time.", stop_rule="entry − stop_atr × ATR(14).",
        target_rule="entry + target_r × initial risk.",
        trailing_rule="after +1R: max(stop, highest close − trail_atr × ATR).",
        regime_suitability={"strong_bullish": "suited", "weak_bullish": "suited", "sideways": "neutral",
                            "weak_bearish": "unsuited", "strong_bearish": "unsuited"},
    )

    def prepare(self, bars: Bars) -> dict[str, Arr]:
        n = int(self.p["lookback"])
        h = bars.high
        prior = np.full(len(h), np.nan)
        for i in range(n, len(h)):
            prior[i] = h[i - n : i].max()
        return {"prior_high": prior, "rvol": ind.relative_volume(bars.volume, 20),
                "atr": ind.atr(bars.high, bars.low, bars.close)}

    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None:
        if not _ok(x["prior_high"][i], x["rvol"][i], x["atr"][i]):
            return None
        c, h, lo = bars.close[i], bars.high[i], bars.low[i]
        pos_in_range = (c - lo) / (h - lo) if h > lo else 0.0
        if c > x["prior_high"][i] and x["rvol"][i] >= self.p["rvol_min"] and pos_in_range >= self.p["close_pos_min"]:
            stop = c - self.p["stop_atr"] * x["atr"][i]
            return Entry(stop, c + self.p["target_r"] * (c - stop), "volume_breakout", float(x["rvol"][i]))
        return None

    def trail(self, x: dict[str, Arr], i: int, bars: Bars, pos: PositionView) -> float | None:
        if pos.highest_close >= pos.entry_price + pos.initial_risk and _ok(x["atr"][i]):
            return pos.highest_close - self.p["trail_atr"] * float(x["atr"][i])
        return None


@register
class TrendPullback(Strategy):
    spec = StrategySpec(
        id="trend_pullback", name="Trend pullback", version="1.0.0",
        hypothesis="In a stacked uptrend, a shallow pull-back to the 20-day EMA followed by a strong up-close offers "
                   "a favourable entry back into the trend.",
        timeframe="day", direction="long",
        params={
            "pullback_atr": ParamSpec(1.0, 0.5, 2.0, "max distance of the prior low from EMA20, in ATR"),
            "rsi_lo": ParamSpec(40, 30, 50, "RSI floor during the pull-back"),
            "rsi_hi": ParamSpec(55, 50, 65, "RSI ceiling during the pull-back"),
            "stop_buffer_atr": ParamSpec(0.5, 0.0, 1.5, "stop below the 3-bar low, in ATR"),
            "target_r": ParamSpec(2.5, 1.0, 5.0, "profit target in R"),
            "time_stop_bars": ParamSpec(20, 5, 60, "exit after this many bars", True),
        },
        entry_rules="EMA20 > EMA50 > EMA200; previous bar's low within pullback_atr × ATR of EMA20 and RSI between "
                    "rsi_lo and rsi_hi; signal bar closes up and above the previous high.",
        exit_rules="close below EMA50 → exit next open.",
        stop_rule="lowest low of the last 3 bars − stop_buffer_atr × ATR.", target_rule="entry + target_r × risk.",
        trailing_rule="none", regime_suitability=TREND_REGIMES,
    )

    def prepare(self, bars: Bars) -> dict[str, Arr]:
        c = bars.close
        return {"e20": ind.ema(c, 20), "e50": ind.ema(c, 50), "e200": ind.ema(c, 200), "rsi": ind.rsi(c),
                "atr": ind.atr(bars.high, bars.low, c)}

    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None:
        if i < 3 or not _ok(x["e20"][i], x["e50"][i], x["e200"][i], x["rsi"][i - 1], x["atr"][i]):
            return None
        o, h, lo, c = bars.open, bars.high, bars.low, bars.close
        stacked = x["e20"][i] > x["e50"][i] > x["e200"][i]
        near = abs(lo[i - 1] - x["e20"][i - 1]) <= self.p["pullback_atr"] * x["atr"][i - 1]
        rsi_ok = self.p["rsi_lo"] <= x["rsi"][i - 1] <= self.p["rsi_hi"]
        trigger = c[i] > o[i] and c[i] > h[i - 1]
        if stacked and near and rsi_ok and trigger:
            stop = float(lo[i - 2 : i + 1].min() - self.p["stop_buffer_atr"] * x["atr"][i])
            if stop >= c[i]:
                return None
            return Entry(stop, c[i] + self.p["target_r"] * (c[i] - stop), "trend_pullback", float(-x["rsi"][i - 1]))
        return None

    def exit(self, x: dict[str, Arr], i: int, bars: Bars, pos: PositionView) -> str | None:
        return "close_below_ema50" if _ok(x["e50"][i]) and bars.close[i] < x["e50"][i] else None
