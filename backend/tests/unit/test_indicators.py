"""Indicator tests: hand-computed references, independent definition-based implementations, and causality.

Reference strategy (docs/TEST_PLAN.md): small hand-computable cases with exact expected values, plus naive loop
implementations written straight from each indicator's textbook definition, compared on random data.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.indicators import core as ind
from app.indicators.structure import candle_patterns, known_swings, structure, swings, whipsaws

RNG = np.random.default_rng(42)


def walk(n: int = 300, seed: int = 1) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    r = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(r.normal(0, 0.015, n)))
    o = c * (1 + r.normal(0, 0.003, n))
    h = np.maximum(o, c) * (1 + np.abs(r.normal(0, 0.006, n)))
    lo = np.minimum(o, c) * (1 - np.abs(r.normal(0, 0.006, n)))
    v = r.integers(1_000, 100_000, n).astype(float)
    return o, h, lo, c, v


# ---------------------------------------------------------------- hand-computed


def test_sma_ema_hand_values() -> None:
    x = np.array([1, 2, 3, 4, 5, 6], dtype=float)
    assert np.allclose(ind.sma(x, 3)[2:], [2, 3, 4, 5])
    e = ind.ema(x, 3)  # seed SMA(1,2,3)=2; alpha=0.5 → 3, 4, 5
    assert np.isnan(e[1]) and np.allclose(e[2:], [2, 3, 4, 5])


def test_rma_hand_values() -> None:
    x = np.array([2, 4, 6, 8], dtype=float)
    r = ind.rma(x, 2)  # seed (2+4)/2=3; then (3*1+6)/2=4.5; (4.5+8)/2=6.25
    assert np.allclose(r[1:], [3, 4.5, 6.25])


def test_rsi_extremes() -> None:
    up = np.arange(1, 40, dtype=float)
    down = up[::-1].copy()
    flat = np.full(40, 10.0)
    assert ind.rsi(up)[-1] == 100.0
    assert ind.rsi(down)[-1] == 0.0
    assert ind.rsi(flat)[-1] == 50.0
    alt = np.array([10, 11] * 20, dtype=float)
    assert ind.rsi(alt)[-1] == pytest.approx(50, abs=5)
    assert np.isnan(ind.rsi(up)[13]) and not np.isnan(ind.rsi(up)[14])


def test_true_range_and_atr_hand() -> None:
    h = np.array([10, 12, 11.0])
    lo = np.array([9, 10, 8.0])
    c = np.array([9.5, 11, 10.0])
    assert np.allclose(ind.true_range(h, lo, c), [1, 2.5, 3])  # gap-up uses prev close
    assert np.allclose(ind.atr(h, lo, c, 2)[1:], [1.75, (1.75 + 3) / 2])


def test_bollinger_population_std() -> None:
    x = np.array([2, 4, 4, 4, 5, 5, 7, 9], dtype=float)  # population std = 2, mean = 5
    mid, up, low, _ = ind.bollinger(x, 8, 2.0)
    assert mid[-1] == 5 and up[-1] == 9 and low[-1] == 1


def test_obv_and_relative_volume() -> None:
    c = np.array([10, 11, 11, 10, 12], dtype=float)
    v = np.array([100, 200, 300, 400, 500], dtype=float)
    assert np.allclose(ind.obv(c, v), [0, 200, 200, -200, 300])
    rv = ind.relative_volume(v, 2)
    assert np.isnan(rv[1]) and rv[2] == 300 / 150 and rv[4] == 500 / 350


def test_cmf_extremes() -> None:
    h = np.full(5, 11.0)
    lo = np.full(5, 9.0)
    v = np.full(5, 10.0)
    assert ind.cmf(h, lo, h.copy(), v, 3)[-1] == 1.0  # closes at highs
    assert ind.cmf(h, lo, lo.copy(), v, 3)[-1] == -1.0


def test_vwap_resets_each_session() -> None:
    h = np.array([11, 12, 21, 22.0])
    lo = np.array([9, 10, 19, 20.0])
    c = np.array([10, 11, 20, 21.0])
    v = np.array([1, 1, 1, 3.0])
    out = ind.vwap(h, lo, c, v, np.array([1, 1, 2, 2]))
    assert np.allclose(out, [10, 10.5, 20, (20 + 63) / 4])


def test_supertrend_flips_with_trend() -> None:
    c = np.concatenate([np.linspace(100, 150, 60), np.linspace(150, 90, 60)])
    h, lo = c * 1.01, c * 0.99
    _, d = ind.supertrend(h, lo, c)
    assert d[55] == 1 and d[-1] == -1


def test_adx_strong_trend_vs_chop() -> None:
    c = np.linspace(100, 200, 120)
    h, lo = c + 1, c - 1
    pdi, mdi, a = ind.adx(h, lo, c)
    assert pdi[-1] > mdi[-1] and a[-1] > 40
    chop = 100 + np.sin(np.arange(120))
    _, _, a2 = ind.adx(chop + 1, chop - 1, chop)
    assert a2[-1] < 25


# ---------------------------------------------------------------- independent definitions


def naive_ema(x: list[float], n: int) -> list[float]:
    out = [math.nan] * len(x)
    out[n - 1] = sum(x[:n]) / n
    k = 2 / (n + 1)
    for i in range(n, len(x)):
        out[i] = x[i] * k + out[i - 1] * (1 - k)
    return out


def naive_rsi(c: list[float], n: int) -> list[float]:
    out = [math.nan] * len(c)
    gains = [max(c[i] - c[i - 1], 0) for i in range(1, len(c))]
    losses = [max(c[i - 1] - c[i], 0) for i in range(1, len(c))]
    ag, al = sum(gains[:n]) / n, sum(losses[:n]) / n
    out[n] = 100 - 100 / (1 + ag / al) if al else 100.0
    for i in range(n, len(gains)):
        ag = (ag * (n - 1) + gains[i]) / n
        al = (al * (n - 1) + losses[i]) / n
        out[i + 1] = 100 - 100 / (1 + ag / al) if al else 100.0
    return out


def test_ema_and_rsi_match_definitions() -> None:
    _, _, _, c, _ = walk()
    assert np.allclose(ind.ema(c, 20), naive_ema(list(c), 20), equal_nan=True)
    assert np.allclose(ind.rsi(c, 14), naive_rsi(list(c), 14), equal_nan=True)


def test_macd_is_difference_of_emas() -> None:
    _, _, _, c, _ = walk()
    line, sig, hist = ind.macd(c)
    assert np.allclose(line, np.array(naive_ema(list(c), 12)) - np.array(naive_ema(list(c), 26)), equal_nan=True)
    assert np.allclose(hist[~np.isnan(hist)], (line - sig)[~np.isnan(hist)])


def test_hist_vol_matches_definition() -> None:
    _, _, _, c, _ = walk()
    lr = np.diff(np.log(c))
    expected = np.std(lr[-20:], ddof=1) * math.sqrt(252)
    assert ind.hist_vol(c, 20)[-1] == pytest.approx(expected)


# ---------------------------------------------------------------- causality (no look-ahead)

CAUSAL = {
    "sma": lambda o, h, lo, c, v: ind.sma(c, 20),
    "ema": lambda o, h, lo, c, v: ind.ema(c, 20),
    "rsi": lambda o, h, lo, c, v: ind.rsi(c),
    "macd": lambda o, h, lo, c, v: ind.macd(c)[2],
    "stochrsi": lambda o, h, lo, c, v: ind.stoch_rsi(c)[0],
    "atr": lambda o, h, lo, c, v: ind.atr(h, lo, c),
    "bb_width": lambda o, h, lo, c, v: ind.bollinger(c)[3],
    "keltner": lambda o, h, lo, c, v: ind.keltner(h, lo, c)[1],
    "adx": lambda o, h, lo, c, v: ind.adx(h, lo, c)[2],
    "supertrend": lambda o, h, lo, c, v: ind.supertrend(h, lo, c)[1].astype(float),
    "obv": lambda o, h, lo, c, v: ind.obv(c, v),
    "cmf": lambda o, h, lo, c, v: ind.cmf(h, lo, c, v),
    "rvol": lambda o, h, lo, c, v: ind.relative_volume(v),
    "hv": lambda o, h, lo, c, v: ind.hist_vol(c),
}


@settings(max_examples=25, deadline=None)
@given(st.integers(min_value=60, max_value=250), st.integers(min_value=0, max_value=10_000))
def test_all_indicators_are_causal(cut: int, seed: int) -> None:
    o, h, lo, c, v = walk(260, seed)
    for name, f in CAUSAL.items():
        full = f(o, h, lo, c, v)
        part = f(o[:cut], h[:cut], lo[:cut], c[:cut], v[:cut])
        assert np.allclose(full[:cut], part, equal_nan=True), name


def test_swings_only_known_after_confirmation() -> None:
    _, h, lo, _, _ = walk(200, 7)
    sw = swings(h, lo, 3, 3)
    assert sw and all(s.confirmed_at == s.index + 3 for s in sw)
    at = 100
    assert all(s.confirmed_at <= at for s in known_swings(sw, at))
    # Swings computed on truncated data agree with the full-data swings known at that point.
    trunc = swings(h[: at + 1], lo[: at + 1], 3, 3)
    assert {(s.kind, s.index) for s in trunc} == {(s.kind, s.index) for s in known_swings(sw, at)}


def test_structure_labels() -> None:
    from app.indicators.structure import Swing

    up = [Swing("low", 1, 4, 10), Swing("high", 3, 6, 15), Swing("low", 5, 8, 12), Swing("high", 7, 10, 18)]
    assert structure(up) == {"highs": "HH", "lows": "HL", "trend": "up"}


def test_candle_patterns() -> None:
    o = np.array([10.0, 9.0])
    c = np.array([9.0, 10.5])
    h = np.array([10.2, 10.6])
    lo = np.array([8.9, 8.8])
    assert "bullish_engulfing" in candle_patterns(o, h, lo, c, 1)
    o2, c2, h2, lo2 = np.array([10.0]), np.array([10.05]), np.array([10.1]), np.array([9.0])
    assert "hammer" in candle_patterns(o2, h2, lo2, c2, 0)


def test_whipsaw_counter() -> None:
    c = np.array([1.0, 3.0] * 11)  # 22 bars, strictly alternating around 2
    assert whipsaws(c, np.full(len(c), 2.0), 20) == 20
