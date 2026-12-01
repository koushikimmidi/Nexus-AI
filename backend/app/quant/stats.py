"""Statistics and performance metrics (``quant-1.0``). Deterministic; random procedures take an explicit seed.

References
* Wilson score interval — Wilson (1927).
* Benjamini–Hochberg FDR control — Benjamini & Hochberg (1995).
* Probabilistic / Deflated Sharpe Ratio — Bailey & López de Prado (2012, 2014).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import NormalDist
from typing import Any

import numpy as np
from numpy.typing import NDArray

VERSION = "quant-1.0"
FloatLike = Sequence[float] | NDArray[Any]
_N = NormalDist()
EULER_GAMMA = 0.5772156649015329
_EPS = 1e-12


@dataclass(frozen=True)
class Interval:
    estimate: float
    lo: float
    hi: float
    n: int


def wilson(successes: int, n: int, confidence: float = 0.95) -> Interval:
    if n <= 0:
        return Interval(math.nan, math.nan, math.nan, 0)
    if not 0 <= successes <= n:
        raise ValueError("successes must be in [0, n]")
    z = _N.inv_cdf(1 - (1 - confidence) / 2)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    lo = 0.0 if successes == 0 else max(0.0, centre - half)  # exact bounds at the edges (no float dust)
    hi = 1.0 if successes == n else min(1.0, centre + half)
    return Interval(p, lo, hi, n)


def bootstrap_mean(x: FloatLike, n_boot: int = 5000, confidence: float = 0.95, seed: int = 7) -> Interval:
    arr = np.asarray(x, dtype=float)
    if arr.size == 0:
        return Interval(math.nan, math.nan, math.nan, 0)
    rng = np.random.default_rng(seed)
    means = rng.choice(arr, size=(n_boot, arr.size), replace=True).mean(axis=1)
    a = (1 - confidence) / 2
    return Interval(float(arr.mean()), float(np.quantile(means, a)), float(np.quantile(means, 1 - a)), int(arr.size))


def bootstrap_p_mean_le_zero(x: FloatLike, n_boot: int = 5000, seed: int = 7) -> float:
    """One-sided bootstrap p-value for H0: mean <= 0 (shift the sample to mean 0, count means >= observed)."""
    arr = np.asarray(x, dtype=float)
    if arr.size < 2:
        return 1.0
    obs = arr.mean()
    shifted = arr - obs
    rng = np.random.default_rng(seed)
    means = rng.choice(shifted, size=(n_boot, arr.size), replace=True).mean(axis=1)
    return float((np.count_nonzero(means >= obs) + 1) / (n_boot + 1))


def benjamini_hochberg(pvalues: FloatLike, q: float = 0.10) -> tuple[list[bool], list[float]]:
    """Returns (rejected?, BH-adjusted p-values) in the input order."""
    m = len(pvalues)
    if m == 0:
        return [], []
    order = sorted(range(m), key=lambda i: pvalues[i])
    adj = [0.0] * m
    prev = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        prev = min(prev, pvalues[i] * m / rank)
        adj[i] = prev
    return [a <= q for a in adj], adj


# ---------------------------------------------------------------- returns-based metrics


def sharpe(returns: FloatLike, periods: int = 252) -> float:
    r = np.asarray(returns, dtype=float)
    if r.size < 2 or r.std(ddof=1) < _EPS:
        return math.nan  # undefined for (numerically) constant returns
    return float(r.mean() / r.std(ddof=1) * math.sqrt(periods))


def sortino(returns: FloatLike, periods: int = 252) -> float:
    r = np.asarray(returns, dtype=float)
    downside = r[r < 0]
    if r.size < 2 or downside.size == 0:
        return math.nan
    dd = math.sqrt(float((downside**2).sum()) / r.size)
    return float(r.mean() / dd * math.sqrt(periods)) if dd > _EPS else math.nan


def max_drawdown(equity: FloatLike) -> tuple[float, int]:
    """(max drawdown as a positive fraction, longest drawdown duration in periods)."""
    e = np.asarray(equity, dtype=float)
    if e.size == 0:
        return 0.0, 0
    peak = np.maximum.accumulate(e)
    dd = 1 - e / peak
    longest = cur = 0
    for v in dd:
        cur = cur + 1 if v > 0 else 0
        longest = max(longest, cur)
    return float(dd.max()), longest


def cagr(equity: FloatLike, periods: int = 252) -> float:
    e = np.asarray(equity, dtype=float)
    if e.size < 2 or e[0] <= 0 or e[-1] <= 0:
        return math.nan
    years = (e.size - 1) / periods
    return float((e[-1] / e[0]) ** (1 / years) - 1) if years > 0 else math.nan


def probabilistic_sharpe(sr: float, n: int, skew: float, kurtosis: float, sr_benchmark: float = 0.0) -> float:
    """PSR with per-period (non-annualised) Sharpe ratios; ``kurtosis`` is the raw (non-excess) kurtosis."""
    if n < 2 or math.isnan(sr):
        return math.nan
    var = 1 - skew * sr + (kurtosis - 1) / 4 * sr * sr
    if var <= 0:
        return math.nan
    return _N.cdf((sr - sr_benchmark) * math.sqrt(n - 1) / math.sqrt(var))


def deflated_sharpe(sr: float, n: int, skew: float, kurtosis: float, n_trials: int, sr_var_trials: float) -> float:
    """DSR: PSR against the expected maximum Sharpe of ``n_trials`` unskilled trials (per-period units)."""
    if n_trials < 1:
        raise ValueError("n_trials must be >= 1")
    if n_trials == 1:
        return probabilistic_sharpe(sr, n, skew, kurtosis, 0.0)
    sd = math.sqrt(max(sr_var_trials, 0.0))
    sr0 = sd * ((1 - EULER_GAMMA) * _N.inv_cdf(1 - 1 / n_trials)
                + EULER_GAMMA * _N.inv_cdf(1 - 1 / (n_trials * math.e)))
    return probabilistic_sharpe(sr, n, skew, kurtosis, sr0)


def moments(returns: FloatLike) -> tuple[float, float]:
    """(skewness, raw kurtosis)."""
    r = np.asarray(returns, dtype=float)
    if r.size < 3 or r.std() < _EPS:
        return 0.0, 3.0
    z = (r - r.mean()) / r.std()
    return float((z**3).mean()), float((z**4).mean())


# ---------------------------------------------------------------- trade-based metrics


@dataclass(frozen=True)
class TradeStats:
    n: int
    win_rate: Interval
    expectancy_r: Interval
    avg_win_r: float
    avg_loss_r: float
    profit_factor: float
    p_value_expectancy: float
    max_consecutive_losses: int
    sample_status: str  # OK | INSUFFICIENT_SAMPLE


def trade_stats(r_multiples: FloatLike, net_pnls: FloatLike, min_sample: int = 100,
                seed: int = 7) -> TradeStats:
    r = np.asarray(r_multiples, dtype=float)
    pnl = np.asarray(net_pnls, dtype=float)
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    streak = longest = 0
    for p in pnl:
        streak = streak + 1 if p <= 0 else 0
        longest = max(longest, streak)
    gross_loss = -losses.sum()
    return TradeStats(
        n=int(r.size),
        win_rate=wilson(int(wins.size), int(pnl.size)),
        expectancy_r=bootstrap_mean(r, seed=seed),
        avg_win_r=float(r[pnl > 0].mean()) if wins.size else math.nan,
        avg_loss_r=float(r[pnl <= 0].mean()) if losses.size else math.nan,
        profit_factor=float(wins.sum() / gross_loss) if gross_loss > 0 else math.inf if wins.size else math.nan,
        p_value_expectancy=bootstrap_p_mean_le_zero(r, seed=seed),
        max_consecutive_losses=longest,
        sample_status="OK" if r.size >= min_sample else "INSUFFICIENT_SAMPLE",
    )
