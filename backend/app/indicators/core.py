"""Core indicators on numpy float arrays.

Conventions (indicator version ``ind-1.0``):
* Inputs are 1-D float64 arrays in time order; outputs have the same length with ``nan`` during warm-up.
* Every function is **causal**: output[t] depends only on inputs[0..t] (property-tested).
* Wilder smoothing (RSI, ATR, ADX) = RMA seeded with the simple mean of the first ``n`` values.
* EMA is seeded with the SMA of the first ``n`` values (StockCharts/TA-Lib convention), alpha = 2/(n+1).
* Standard deviation for Bollinger Bands is the population std (ddof=0), as in Bollinger's definition.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

VERSION = "ind-1.0"
Arr = NDArray[np.float64]


def _nan(n: int) -> Arr:
    return np.full(n, np.nan, dtype=np.float64)


def _first_valid(x: Arr) -> int:
    idx = np.flatnonzero(~np.isnan(x))
    return int(idx[0]) if idx.size else len(x)


def sma(x: Arr, n: int) -> Arr:
    out = _nan(len(x))
    if n <= 0 or len(x) < n:
        return out
    c = np.cumsum(np.insert(x, 0, 0.0))
    out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def ema(x: Arr, n: int) -> Arr:
    """EMA seeded with the SMA of the first n valid values."""
    out = _nan(len(x))
    s = _first_valid(x)
    if len(x) - s < n:
        return out
    alpha = 2.0 / (n + 1)
    prev = float(np.mean(x[s : s + n]))
    out[s + n - 1] = prev
    for i in range(s + n, len(x)):
        prev = prev + alpha * (x[i] - prev)
        out[i] = prev
    return out


def rma(x: Arr, n: int) -> Arr:
    """Wilder's moving average, seeded with the SMA of the first n valid values."""
    out = _nan(len(x))
    s = _first_valid(x)
    if len(x) - s < n:
        return out
    prev = float(np.mean(x[s : s + n]))
    out[s + n - 1] = prev
    for i in range(s + n, len(x)):
        prev = (prev * (n - 1) + x[i]) / n
        out[i] = prev
    return out


def rsi(close: Arr, n: int = 14) -> Arr:
    out = _nan(len(close))
    if len(close) <= n:
        return out
    d = np.diff(close)
    gain = np.where(d > 0, d, 0.0)
    loss = np.where(d < 0, -d, 0.0)
    ag, al = rma(gain, n), rma(loss, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = ag / al
        r = np.where(al == 0, np.where(ag == 0, 50.0, 100.0), 100.0 - 100.0 / (1.0 + rs))
    out[1:] = np.where(np.isnan(ag), np.nan, r)
    return out


def macd(close: Arr, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[Arr, Arr, Arr]:
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return line, sig, line - sig


def stoch_rsi(close: Arr, rsi_n: int = 14, stoch_n: int = 14, k: int = 3, d: int = 3) -> tuple[Arr, Arr]:
    r = rsi(close, rsi_n)
    out = _nan(len(close))
    for i in range(len(r)):
        w = r[max(0, i - stoch_n + 1) : i + 1]
        if i - stoch_n + 1 < 0 or np.isnan(w).any():
            continue
        lo, hi = w.min(), w.max()
        out[i] = 0.0 if hi == lo else 100.0 * (r[i] - lo) / (hi - lo)
    kk = sma_nan(out, k)
    return kk, sma_nan(kk, d)


def sma_nan(x: Arr, n: int) -> Arr:
    """SMA that starts after the leading nans."""
    out = _nan(len(x))
    s = _first_valid(x)
    if len(x) - s >= n:
        out[s:] = sma(x[s:], n)
    return out


def roc(close: Arr, n: int = 10) -> Arr:
    out = _nan(len(close))
    out[n:] = 100.0 * (close[n:] / close[:-n] - 1.0)
    return out


def momentum(close: Arr, n: int = 10) -> Arr:
    out = _nan(len(close))
    out[n:] = close[n:] - close[:-n]
    return out


def true_range(high: Arr, low: Arr, close: Arr) -> Arr:
    prev = np.roll(close, 1)
    tr = np.maximum(high - low, np.maximum(np.abs(high - prev), np.abs(low - prev)))
    tr[0] = high[0] - low[0]
    return tr


def atr(high: Arr, low: Arr, close: Arr, n: int = 14) -> Arr:
    return rma(true_range(high, low, close), n)


def bollinger(close: Arr, n: int = 20, k: float = 2.0) -> tuple[Arr, Arr, Arr, Arr]:
    mid = sma(close, n)
    sd = _nan(len(close))
    for i in range(n - 1, len(close)):
        sd[i] = float(np.std(close[i - n + 1 : i + 1]))
    upper, lower = mid + k * sd, mid - k * sd
    with np.errstate(divide="ignore", invalid="ignore"):
        width = (upper - lower) / mid
    return mid, upper, lower, width


def keltner(high: Arr, low: Arr, close: Arr, n: int = 20, atr_n: int = 10, mult: float = 2.0) -> tuple[Arr, Arr, Arr]:
    mid = ema(close, n)
    a = atr(high, low, close, atr_n)
    return mid, mid + mult * a, mid - mult * a


def squeeze(high: Arr, low: Arr, close: Arr) -> NDArray[np.bool_]:
    """Bollinger(20,2) inside Keltner(20, ATR10, 1.5) — the classic volatility squeeze."""
    _, bu, bl, _ = bollinger(close, 20, 2.0)
    _, ku, kl = keltner(high, low, close, 20, 10, 1.5)
    with np.errstate(invalid="ignore"):
        return (bu < ku) & (bl > kl)


def hist_vol(close: Arr, n: int = 20, periods_per_year: int = 252) -> Arr:
    out = _nan(len(close))
    lr = np.diff(np.log(close))
    for i in range(n, len(close)):
        out[i] = float(np.std(lr[i - n : i], ddof=1)) * np.sqrt(periods_per_year)
    return out


def adx(high: Arr, low: Arr, close: Arr, n: int = 14) -> tuple[Arr, Arr, Arr]:
    """Wilder's +DI, -DI and ADX."""
    up = np.diff(high, prepend=high[0])
    down = -np.diff(low, prepend=low[0])
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    plus_dm[0] = minus_dm[0] = np.nan
    tr = true_range(high, low, close)
    tr[0] = np.nan
    atr_ = rma(tr, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        pdi = 100.0 * rma(plus_dm, n) / atr_
        mdi = 100.0 * rma(minus_dm, n) / atr_
        dx = 100.0 * np.abs(pdi - mdi) / (pdi + mdi)
    dx = np.where((pdi + mdi) == 0, 0.0, dx)
    return pdi, mdi, rma(dx, n)


def supertrend(high: Arr, low: Arr, close: Arr, n: int = 10, mult: float = 3.0) -> tuple[Arr, NDArray[np.int8]]:
    """Returns (line, direction) with direction +1 (up) / -1 (down) / 0 (warm-up)."""
    a = atr(high, low, close, n)
    hl2 = (high + low) / 2.0
    ub, lb = hl2 + mult * a, hl2 - mult * a
    line = _nan(len(close))
    direction = np.zeros(len(close), dtype=np.int8)
    fub = flb = np.nan
    for i in range(len(close)):
        if np.isnan(a[i]):
            continue
        if np.isnan(fub):
            fub, flb = ub[i], lb[i]
            direction[i] = 1 if close[i] >= hl2[i] else -1
        else:
            fub = ub[i] if (ub[i] < fub or close[i - 1] > fub) else fub
            flb = lb[i] if (lb[i] > flb or close[i - 1] < flb) else flb
            prev = direction[i - 1]
            if prev == 1:
                direction[i] = -1 if close[i] < flb else 1
            else:
                direction[i] = 1 if close[i] > fub else -1
        line[i] = flb if direction[i] == 1 else fub
    return line, direction


def obv(close: Arr, volume: Arr) -> Arr:
    sign = np.sign(np.diff(close, prepend=close[0]))
    return np.cumsum(sign * volume)


def cmf(high: Arr, low: Arr, close: Arr, volume: Arr, n: int = 20) -> Arr:
    rng = high - low
    with np.errstate(divide="ignore", invalid="ignore"):
        mfm = np.where(rng == 0, 0.0, ((close - low) - (high - close)) / rng)
    mfv = mfm * volume
    out = _nan(len(close))
    for i in range(n - 1, len(close)):
        v = volume[i - n + 1 : i + 1].sum()
        out[i] = mfv[i - n + 1 : i + 1].sum() / v if v else 0.0
    return out


def relative_volume(volume: Arr, n: int = 20) -> Arr:
    """Today's volume / mean of the previous n sessions (today excluded)."""
    out = _nan(len(volume))
    for i in range(n, len(volume)):
        base = volume[i - n : i].mean()
        out[i] = volume[i] / base if base > 0 else np.nan
    return out


def vwap(high: Arr, low: Arr, close: Arr, volume: Arr, session: NDArray[np.int64]) -> Arr:
    """Session VWAP; ``session`` is an id per bar (e.g. ordinal date); resets when it changes."""
    tp = (high + low + close) / 3.0
    out = _nan(len(close))
    cum_pv = cum_v = 0.0
    for i in range(len(close)):
        if i == 0 or session[i] != session[i - 1]:
            cum_pv = cum_v = 0.0
        cum_pv += tp[i] * volume[i]
        cum_v += volume[i]
        out[i] = cum_pv / cum_v if cum_v else tp[i]
    return out


def anchored_vwap(high: Arr, low: Arr, close: Arr, volume: Arr, anchor: int) -> Arr:
    out = _nan(len(close))
    tp = (high + low + close) / 3.0
    cum_pv = cum_v = 0.0
    for i in range(anchor, len(close)):
        cum_pv += tp[i] * volume[i]
        cum_v += volume[i]
        out[i] = cum_pv / cum_v if cum_v else tp[i]
    return out


def slope_pct(x: Arr, n: int) -> Arr:
    """Percent change of a series over n bars (used for MA slope)."""
    out = _nan(len(x))
    with np.errstate(divide="ignore", invalid="ignore"):
        out[n:] = 100.0 * (x[n:] / x[:-n] - 1.0)
    return out
