"""Phase 12 strategies (spec §20 #5, #6, #7, #11, #13). Long-only, daily bars, version 1.0.0, state DRAFT.

Like the first four, none is assumed to have an edge; each must pass the same backtest, out-of-sample and paper
gates before it can produce a paper signal. All are causal: every value at bar i uses bars ≤ i only, and swing
points are used only after they are confirmed (the look-ahead harness re-checks this for every strategy).

Not built here, with reasons (docs/TODO.md): VWAP breakout, Opening Range Breakout and Gap-and-go are intraday and
need an intraday backtester; Relative-strength leaders needs cross-sectional ranking, which the per-stock plugin
interface does not provide; PEAD and event-driven strategies are research candidates once events have history.
"""

from __future__ import annotations

import math

import numpy as np

from app.indicators import core as ind
from app.indicators import structure as st
from app.indicators.core import Arr
from app.strategies.base import Entry, ParamSpec, PositionView, Strategy, StrategySpec, register
from app.technical.engine import Bars

TREND = {"strong_bullish": "suited", "weak_bullish": "neutral", "sideways": "unsuited", "weak_bearish": "unsuited",
         "strong_bearish": "unsuited"}
REVERSION = {"strong_bullish": "neutral", "weak_bullish": "suited", "sideways": "suited", "weak_bearish": "neutral",
             "strong_bearish": "unsuited"}


def _ok(*vals: float) -> bool:
    return all(not math.isnan(v) for v in vals)


def swing_arrays(bars: Bars, left: int, right: int) -> dict[str, Arr]:
    """Swings packed as arrays sorted by confirmation bar. A swing at index k is confirmed at k + right, using only
    bars ≤ k + right, so filtering ``conf ≤ i`` keeps every decision causal (computed once per series)."""
    sws = sorted(st.swings(bars.high, bars.low, left, right), key=lambda s: (s.confirmed_at, s.index))
    return {"sw_conf": np.array([s.confirmed_at for s in sws], float),
            "sw_idx": np.array([s.index for s in sws], float),
            "sw_price": np.array([s.price for s in sws], float),
            "sw_kind": np.array([1.0 if s.kind == "high" else -1.0 for s in sws], float)}


def known(x: dict[str, Arr], i: int, kind: float | None = None) -> list[tuple[int, int, float, float]]:
    """(confirmed_at, index, price, kind) of swings confirmed by bar i, optionally one kind."""
    n = int(np.searchsorted(x["sw_conf"], i, side="right"))
    out = [(int(x["sw_conf"][k]), int(x["sw_idx"][k]), float(x["sw_price"][k]), float(x["sw_kind"][k]))
           for k in range(n)]
    return [o for o in out if kind is None or o[3] == kind]


@register
class RsiDivergenceReversal(Strategy):
    spec = StrategySpec(
        id="rsi_divergence_reversal", name="RSI divergence reversal", version="1.0.0",
        hypothesis="When price makes a lower swing low but RSI makes a higher low (bullish divergence) and price then "
                   "closes back above the prior bar's high, selling pressure is exhausting and a rebound tends to "
                   "follow.",
        timeframe="day", direction="long",
        params={
            "swing": ParamSpec(3, 2, 6, "bars each side to confirm a swing low", True),
            "max_gap": ParamSpec(40, 10, 80, "max bars between the two swing lows", True),
            "rsi_max": ParamSpec(40, 25, 50, "second low's RSI must be below this"),
            "trigger_window": ParamSpec(5, 1, 10, "bars after confirmation in which the trigger may fire", True),
            "stop_buffer_atr": ParamSpec(0.5, 0.0, 1.5, "stop below the second low, in ATR"),
            "target_r": ParamSpec(2.0, 1.0, 4.0, "profit target in R"),
            "time_stop_bars": ParamSpec(15, 5, 40, "exit after this many bars", True),
        },
        entry_rules="Two most recent confirmed swing lows within max_gap bars: price lower low, RSI(14) higher low, "
                    "second RSI < rsi_max; within trigger_window bars of confirmation the bar closes above the "
                    "previous high.",
        exit_rules="none beyond stop/target/time.",
        stop_rule="second swing low − stop_buffer_atr × ATR(14).", target_rule="entry + target_r × risk.",
        trailing_rule="none", regime_suitability=REVERSION,
    )

    def prepare(self, bars: Bars) -> dict[str, Arr]:
        sw = int(self.p["swing"])
        return {"rsi": ind.rsi(bars.close), "atr": ind.atr(bars.high, bars.low, bars.close),
                **swing_arrays(bars, sw, sw)}

    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None:
        if i < 1 or not _ok(x["atr"][i]):
            return None
        lows = known(x, i, -1.0)
        if len(lows) < 2:
            return None
        (_, i1, p1, _), (conf2, i2, p2, _) = lows[-2], lows[-1]
        if not (0 < i - conf2 <= self.p["trigger_window"] and i2 - i1 <= self.p["max_gap"]):
            return None
        r1, r2 = x["rsi"][i1], x["rsi"][i2]
        if not _ok(r1, r2) or not (p2 < p1 and r2 > r1 and r2 < self.p["rsi_max"]):
            return None
        if not bars.close[i] > bars.high[i - 1]:
            return None
        stop = p2 - self.p["stop_buffer_atr"] * float(x["atr"][i])
        c = float(bars.close[i])
        if stop >= c:
            return None
        return Entry(stop, c + self.p["target_r"] * (c - stop), "rsi_bullish_divergence", float(r2 - r1))


@register
class BollingerSqueezeExpansion(Strategy):
    spec = StrategySpec(
        id="bb_squeeze_expansion", name="Bollinger squeeze expansion", version="1.0.0",
        hypothesis="After a volatility squeeze (Bollinger Bands inside Keltner Channels), the first close above the "
                   "upper band on rising volume starts a directional expansion.",
        timeframe="day", direction="long",
        params={
            "min_squeeze_bars": ParamSpec(5, 3, 20, "consecutive squeeze bars before the release", True),
            "rvol_min": ParamSpec(1.2, 1.0, 3.0, "relative volume on the release bar"),
            "stop_atr": ParamSpec(1.5, 0.75, 3.0, "initial stop in ATR(14)"),
            "target_r": ParamSpec(2.5, 1.0, 5.0, "profit target in R"),
            "time_stop_bars": ParamSpec(20, 5, 50, "exit after this many bars", True),
        },
        entry_rules="Squeeze on for ≥ min_squeeze_bars ending at the previous bar; this bar closes above the upper "
                    "Bollinger Band (20, 2) with RVOL ≥ rvol_min and close > EMA50.",
        exit_rules="close back below the 20-day middle band → exit next open.",
        stop_rule="entry − stop_atr × ATR(14).", target_rule="entry + target_r × risk.",
        trailing_rule="none", regime_suitability={"strong_bullish": "suited", "weak_bullish": "suited",
                                                  "sideways": "neutral", "weak_bearish": "unsuited",
                                                  "strong_bearish": "unsuited"},
    )

    def prepare(self, bars: Bars) -> dict[str, Arr]:
        mid, up, _, _ = ind.bollinger(bars.close)
        sq = ind.squeeze(bars.high, bars.low, bars.close).astype(float)
        run = np.zeros(len(sq))
        for k in range(len(sq)):
            run[k] = run[k - 1] + 1 if sq[k] and k > 0 else float(sq[k])
        return {"mid": mid, "up": up, "sq_run": run, "rvol": ind.relative_volume(bars.volume, 20),
                "e50": ind.ema(bars.close, 50), "atr": ind.atr(bars.high, bars.low, bars.close)}

    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None:
        if i < 1 or not _ok(x["up"][i], x["rvol"][i], x["e50"][i], x["atr"][i]):
            return None
        c = float(bars.close[i])
        if x["sq_run"][i - 1] >= self.p["min_squeeze_bars"] and c > x["up"][i] and \
                x["rvol"][i] >= self.p["rvol_min"] and c > x["e50"][i]:
            stop = c - self.p["stop_atr"] * float(x["atr"][i])
            return Entry(stop, c + self.p["target_r"] * (c - stop), "squeeze_release_up", float(x["sq_run"][i - 1]))
        return None

    def exit(self, x: dict[str, Arr], i: int, bars: Bars, pos: PositionView) -> str | None:
        return "close_below_mid_band" if _ok(x["mid"][i]) and bars.close[i] < x["mid"][i] else None


@register
class KeltnerRsiMeanReversion(Strategy):
    spec = StrategySpec(
        id="keltner_rsi_mean_reversion", name="Keltner + RSI mean reversion", version="1.0.0",
        hypothesis="In a long-term uptrend, a close below the lower Keltner Channel with an oversold RSI is an "
                   "over-extension that tends to revert toward the channel middle.",
        timeframe="day", direction="long",
        params={
            "rsi_max": ParamSpec(30, 15, 40, "RSI(14) must be at or below this"),
            "kc_mult": ParamSpec(2.0, 1.0, 3.0, "Keltner ATR multiple"),
            "stop_atr": ParamSpec(1.5, 0.75, 3.0, "initial stop in ATR(14)"),
            "time_stop_bars": ParamSpec(10, 3, 30, "exit after this many bars", True),
        },
        entry_rules="close > EMA200; close < lower Keltner Channel (20, ATR10 × kc_mult); RSI(14) ≤ rsi_max.",
        exit_rules="close ≥ Keltner middle line → exit next open.",
        stop_rule="entry − stop_atr × ATR(14).", target_rule="Keltner middle line at signal.",
        trailing_rule="none", regime_suitability=REVERSION,
    )

    def prepare(self, bars: Bars) -> dict[str, Arr]:
        mid, _, lo = ind.keltner(bars.high, bars.low, bars.close, mult=float(self.p["kc_mult"]))
        return {"mid": mid, "lo": lo, "rsi": ind.rsi(bars.close), "e200": ind.ema(bars.close, 200),
                "atr": ind.atr(bars.high, bars.low, bars.close)}

    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None:
        if not _ok(x["mid"][i], x["lo"][i], x["rsi"][i], x["e200"][i], x["atr"][i]):
            return None
        c = float(bars.close[i])
        if c > x["e200"][i] and c < x["lo"][i] and x["rsi"][i] <= self.p["rsi_max"]:
            stop = c - self.p["stop_atr"] * float(x["atr"][i])
            target = float(x["mid"][i])
            if target <= c:
                return None
            return Entry(stop, target, "keltner_oversold", float(-x["rsi"][i]))
        return None

    def exit(self, x: dict[str, Arr], i: int, bars: Bars, pos: PositionView) -> str | None:
        return "back_to_mid" if _ok(x["mid"][i]) and bars.close[i] >= x["mid"][i] else None


@register
class SupportResistanceRetest(Strategy):
    spec = StrategySpec(
        id="sr_breakout_retest", name="Resistance breakout with retest", version="1.0.0",
        hypothesis="A confirmed swing-high resistance that is broken on a close and then retested from above (old "
                   "resistance acting as support) offers a lower-risk continuation entry than the breakout itself.",
        timeframe="day", direction="long",
        params={
            "swing": ParamSpec(5, 3, 8, "bars each side to confirm a swing high", True),
            "retest_window": ParamSpec(10, 3, 20, "bars after the breakout in which the retest may happen", True),
            "tolerance_atr": ParamSpec(0.5, 0.2, 1.5, "retest low must come within this many ATR of the level"),
            "stop_buffer_atr": ParamSpec(0.5, 0.2, 1.5, "stop below the level, in ATR"),
            "target_r": ParamSpec(2.5, 1.0, 5.0, "profit target in R"),
            "time_stop_bars": ParamSpec(25, 5, 60, "exit after this many bars", True),
        },
        entry_rules="Most recent confirmed swing high L; a close above L happened within the last retest_window bars; "
                    "this bar's low comes within tolerance_atr × ATR of L without closing below it, and closes up.",
        exit_rules="close below L − stop buffer is the stop; no other rule.",
        stop_rule="L − stop_buffer_atr × ATR(14).", target_rule="entry + target_r × risk.",
        trailing_rule="none", regime_suitability=TREND,
    )

    def prepare(self, bars: Bars) -> dict[str, Arr]:
        sw = int(self.p["swing"])
        return {"atr": ind.atr(bars.high, bars.low, bars.close), **swing_arrays(bars, sw, sw)}

    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None:
        if i < 2 or not _ok(x["atr"][i]):
            return None
        highs = known(x, i - 1, 1.0)
        if not highs:
            return None
        conf, idx, level, _ = highs[-1]
        c, lo, o = float(bars.close[i]), float(bars.low[i]), float(bars.open[i])
        win = int(self.p["retest_window"])
        start = max(conf + 1, i - win)
        broke = any(bars.close[k] > level for k in range(start, i))
        if not broke:
            return None
        atr = float(x["atr"][i])
        if not (lo <= level + self.p["tolerance_atr"] * atr and c > level and c > o):
            return None
        stop = level - self.p["stop_buffer_atr"] * atr
        if stop >= c:
            return None
        return Entry(stop, c + self.p["target_r"] * (c - stop), "resistance_retest_held", float(idx))


@register
class NShape(Strategy):
    spec = StrategySpec(
        id="n_shape", name="N-shape price action", version="1.0.0",
        hypothesis="An impulse up (swing low → swing high), a corrective pull-back that holds above the impulse "
                   "origin (higher low), then a close above the impulse high completes an 'N' and continues the move.",
        timeframe="day", direction="long",
        params={
            "swing": ParamSpec(3, 2, 6, "bars each side to confirm swings", True),
            "min_impulse_atr": ParamSpec(2.0, 1.0, 5.0, "impulse height (high − origin low) in ATR"),
            "max_retrace": ParamSpec(0.618, 0.382, 0.786, "pull-back may retrace at most this fraction of the impulse"),
            "stop_buffer_atr": ParamSpec(0.3, 0.0, 1.0, "stop below the pull-back low, in ATR"),
            "target_mult": ParamSpec(1.0, 0.5, 2.0, "target = breakout + target_mult × impulse height"),
            "time_stop_bars": ParamSpec(25, 5, 60, "exit after this many bars", True),
        },
        entry_rules="Last three confirmed swings form low A < high B > low C with C > A, impulse B − A ≥ "
                    "min_impulse_atr × ATR, retrace (B − C)/(B − A) ≤ max_retrace; this bar is the first close "
                    "above B since C.",
        exit_rules="none beyond stop/target/time.",
        stop_rule="C − stop_buffer_atr × ATR(14).", target_rule="close + target_mult × (B − A).",
        trailing_rule="none", regime_suitability=TREND,
    )

    def prepare(self, bars: Bars) -> dict[str, Arr]:
        sw = int(self.p["swing"])
        return {"atr": ind.atr(bars.high, bars.low, bars.close), **swing_arrays(bars, sw, sw)}

    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None:
        if i < 2 or not _ok(x["atr"][i]):
            return None
        seen = sorted(known(x, i), key=lambda s: s[1])
        if len(seen) < 3:
            return None
        (_, _, pa, ka), (_, _, pb, kb), (_, ic, pc, kc) = seen[-3], seen[-2], seen[-1]
        if not (ka == -1.0 and kb == 1.0 and kc == -1.0 and pc > pa):
            return None
        atr = float(x["atr"][i])
        impulse = pb - pa
        if impulse <= 0 or impulse < self.p["min_impulse_atr"] * atr or (pb - pc) / impulse > self.p["max_retrace"]:
            return None
        close = float(bars.close[i])
        first = close > pb and all(bars.close[k] <= pb for k in range(ic + 1, i))
        if not first:
            return None
        stop = pc - self.p["stop_buffer_atr"] * atr
        if stop >= close:
            return None
        return Entry(stop, close + self.p["target_mult"] * impulse, "n_shape_breakout", float(impulse / atr))
