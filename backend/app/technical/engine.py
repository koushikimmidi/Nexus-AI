"""Technical Analysis Engine: one deterministic snapshot per instrument per closed daily bar.

Computes the spec §13 indicator set on daily bars, a weekly direction from **completed** weeks only, price
structure from **confirmed** swings only, setup flags, chop/contradiction flags, and the technical component C1 of the
opportunity score exactly as written in docs/SCORING.md (weights v0, UNVALIDATED: used for ranking only).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np

from app.indicators import core as ind
from app.indicators.core import Arr
from app.indicators.structure import candle_patterns, known_swings, rsi_divergence, structure, swings, whipsaws

ENGINE_VERSION = "tech-1.0"
MIN_BARS = 60  # below this nothing is computed
FULL_HISTORY = 200  # below this the snapshot is flagged insufficient_history


@dataclass
class Bars:
    dates: list[date]
    open: Arr
    high: Arr
    low: Arr
    close: Arr
    volume: Arr

    def __len__(self) -> int:
        return len(self.dates)


@dataclass
class Snapshot:
    date: date
    values: dict[str, Any]
    flags: list[str]
    c1: float | None
    c1_components: dict[str, float]
    setups: list[str] = field(default_factory=list)


def _f(x: float | np.floating[Any]) -> float | None:
    v = float(x)
    return None if math.isnan(v) or math.isinf(v) else round(v, 6)


def lin(x: float | None, a: float, b: float) -> float:
    if x is None:
        return 0.0
    return max(0.0, min(100.0, 100.0 * (x - a) / (b - a)))


def weekly(bars: Bars) -> Bars:
    """Resample to ISO weeks, dropping the current (incomplete) week of the last bar."""
    keys = [d.isocalendar()[:2] for d in bars.dates]
    last = keys[-1]
    groups: dict[tuple[int, int], list[int]] = {}
    for i, k in enumerate(keys):
        if k != last:
            groups.setdefault(k, []).append(i)
    idx = list(groups.values())
    return Bars(
        dates=[bars.dates[g[-1]] for g in idx],
        open=np.array([bars.open[g[0]] for g in idx]),
        high=np.array([bars.high[g].max() for g in idx]),
        low=np.array([bars.low[g].min() for g in idx]),
        close=np.array([bars.close[g[-1]] for g in idx]),
        volume=np.array([bars.volume[g].sum() for g in idx]),
    )


def snapshot(bars: Bars, bench_close: Arr | None = None) -> Snapshot | None:
    """``bench_close`` must be aligned to ``bars.dates`` (nan where missing)."""
    n = len(bars)
    if n < MIN_BARS:
        return None
    o, h, lo, c, v = bars.open, bars.high, bars.low, bars.close, bars.volume
    i = n - 1
    e = {k: ind.ema(c, k) for k in (9, 15, 20, 50, 100, 200)}
    s = {k: ind.sma(c, k) for k in (20, 50, 200)}
    rsi = ind.rsi(c)
    _, _, mh = ind.macd(c)
    srk, _ = ind.stoch_rsi(c)
    atr = ind.atr(h, lo, c)
    _, bbu, _bbl, bbw = ind.bollinger(c)
    sq = ind.squeeze(h, lo, c)
    pdi, mdi, adx = ind.adx(h, lo, c)
    _, st_dir = ind.supertrend(h, lo, c)
    obv = ind.obv(c, v)
    cmf = ind.cmf(h, lo, c, v)
    rvol = ind.relative_volume(v)
    hv = ind.hist_vol(c)
    slope50 = ind.slope_pct(e[50], 20)

    sw = known_swings(swings(h, lo, 3, 3), i)
    struct = structure(sw)
    div = rsi_divergence(sw, rsi)
    wsaw = whipsaws(c, e[20], 20)
    pats = candle_patterns(o, h, lo, c, i)

    bbw_valid = bbw[~np.isnan(bbw)][-126:]
    bbw_rank = float((bbw_valid < bbw[i]).mean() * 100) if bbw_valid.size >= 20 else math.nan
    hi20_prev = float(h[max(0, i - 20) : i].max()) if i >= 20 else math.nan
    hi252 = float(h[max(0, i - 251) : i + 1].max())
    rs63 = math.nan
    if bench_close is not None and i >= 63 and not np.isnan(bench_close[i]) and not np.isnan(bench_close[i - 63]):
        rs63 = 100 * ((c[i] / c[i - 63]) - (bench_close[i] / bench_close[i - 63]))

    wk = weekly(bars)
    weekly_trend: str | None = None
    if len(wk) >= 30:
        we = ind.ema(wk.close, 20)
        if not np.isnan(we[-1]) and not np.isnan(we[-5]):
            weekly_trend = "up" if wk.close[-1] > we[-1] and we[-1] > we[-5] else (
                "down" if wk.close[-1] < we[-1] and we[-1] < we[-5] else "sideways")

    values: dict[str, Any] = {
        "close": _f(c[i]),
        **{f"ema{k}": _f(a[i]) for k, a in e.items()},
        **{f"sma{k}": _f(a[i]) for k, a in s.items()},
        "ema50_slope20_pct": _f(slope50[i]),
        "rsi14": _f(rsi[i]),
        "macd_hist": _f(mh[i]),
        "stochrsi_k": _f(srk[i]),
        "roc10": _f(ind.roc(c, 10)[i]),
        "atr14": _f(atr[i]),
        "atr_pct": _f(100 * atr[i] / c[i]),
        "bb_width": _f(bbw[i]),
        "bb_width_rank126": _f(bbw_rank),
        "squeeze_on": bool(sq[i]),
        "adx14": _f(adx[i]),
        "plus_di": _f(pdi[i]),
        "minus_di": _f(mdi[i]),
        "supertrend_dir": int(st_dir[i]),
        "obv_change20": _f(obv[i] - obv[i - 20]) if i >= 20 else None,
        "cmf20": _f(cmf[i]),
        "rvol20": _f(rvol[i]),
        "hv20": _f(hv[i]),
        "rs63_vs_nifty_pct": _f(rs63),
        "dist_from_52w_high_pct": _f(100 * (c[i] / hi252 - 1)),
        "prior_20d_high": _f(hi20_prev),
        "structure": struct,
        "last_swing_high": next((x.price for x in reversed(sw) if x.kind == "high"), None),
        "last_swing_low": next((x.price for x in reversed(sw) if x.kind == "low"), None),
        "rsi_divergence": div,
        "whipsaws20": wsaw,
        "candles": pats,
        "weekly_trend": weekly_trend,
        "bars": n,
    }

    flags: list[str] = []
    if n < FULL_HISTORY:
        flags.append("insufficient_history")
    adx_v = values["adx14"]
    if adx_v is not None and adx_v < 18 and wsaw >= 4:
        flags.append("choppy")
    stack_up = all(values[a] is not None for a in ("ema20", "ema50", "ema200")) and (
        values["close"] > values["ema20"] > values["ema50"] > values["ema200"])
    if stack_up and values["supertrend_dir"] == -1:
        flags.append("contradictory_trend_signals")

    setups: list[str] = []
    if not math.isnan(hi20_prev) and c[i] > hi20_prev and (values["rvol20"] or 0) >= 1.5:
        setups.append("volume_breakout")
    if stack_up and values["atr14"] and abs(c[i] - e[20][i]) <= values["atr14"] and 40 <= (values["rsi14"] or 0) <= 55:
        setups.append("trend_pullback")
    if i >= 1 and bool(sq[i - 1]) and not bool(sq[i]) and c[i] > bbu[i - 1]:
        setups.append("squeeze_release_up")

    c1, comps = score_c1(values, setups, flags, hi20_prev)
    return Snapshot(bars.dates[i], values, flags, c1, comps, setups)


def score_c1(
    values: dict[str, Any], setups: list[str], flags: list[str], hi20_prev: float
) -> tuple[float | None, dict[str, float]]:
    """Technical setup strength, docs/SCORING.md C1 (weights v0, UNVALIDATED)."""
    need = ("close", "ema20", "ema50", "ema200", "ema50_slope20_pct", "rsi14", "macd_hist", "atr14", "adx14")
    if any(values.get(k) is None for k in need):
        return None, {}
    cl, e20, e50, e200 = values["close"], values["ema20"], values["ema50"], values["ema200"]
    trend = 25 * (cl > e20) + 25 * (e20 > e50) + 25 * (e50 > e200) + 0.25 * lin(values["ema50_slope20_pct"], 0, 5)
    rsi = values["rsi14"]
    momentum = 0.5 * (0 if rsi > 80 else lin(rsi, 45, 65)) + 0.5 * lin(values["macd_hist"] / values["atr14"], 0, 0.3)
    strength = lin(values["adx14"], 15, 35)
    st = values["structure"]
    if (st["highs"], st["lows"]) == ("HH", "HL"):
        structure_s = 100.0
    elif st["highs"] == "HH" or st["lows"] == "HL":
        structure_s = 50.0
    else:
        structure_s = 0.0
    if setups:
        setup = 100.0
    else:
        dist_atr = (hi20_prev - cl) / values["atr14"] if not math.isnan(hi20_prev) else None
        setup = 0.4 * lin(-dist_atr if dist_atr is not None else None, -2, 0)
    chop_pen = 30.0 if "choppy" in flags else 0.0
    raw = 0.25 * trend + 0.2 * momentum + 0.15 * strength + 0.15 * structure_s + 0.25 * setup - chop_pen
    c1 = max(0.0, min(100.0, raw))
    if values.get("weekly_trend") in ("down", "sideways"):
        c1 *= 0.8
    comps = {"trend": round(trend, 2), "momentum": round(momentum, 2), "strength": round(strength, 2),
             "structure": structure_s, "setup": round(setup, 2), "chop_penalty": chop_pen}
    return round(c1, 2), comps
