"""Pure statistics for the learning loop (no database): calibration, rank correlation, distribution drift,
degradation tests and a small logistic regression. Each function returns ``None`` instead of a number when the
sample cannot support one."""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import NormalDist

import numpy as np

_N = NormalDist()


def brier(p: Sequence[float], y: Sequence[bool | int]) -> float | None:
    """Mean squared error of probability forecasts against 0/1 outcomes (0 = perfect, 0.25 = coin flip at 0.5)."""
    if not p or len(p) != len(y):
        return None
    pa, ya = np.asarray(p, float), np.asarray(y, float)
    return round(float(np.mean((pa - ya) ** 2)), 6)


def reliability(p: Sequence[float], y: Sequence[bool | int], bins: int = 5) -> list[dict[str, object]]:
    """Reliability-curve points: per probability bin, the mean forecast vs the observed frequency."""
    out: list[dict[str, object]] = []
    pa, ya = np.asarray(p, float), np.asarray(y, float)
    edges = np.linspace(0, 1, bins + 1)
    for i in range(bins):
        lo, hi = edges[i], edges[i + 1]
        m = (pa >= lo) & ((pa < hi) if i < bins - 1 else (pa <= hi))
        if m.any():
            out.append({"bin": f"{lo:.1f}–{hi:.1f}", "n": int(m.sum()), "mean_pred": round(float(pa[m].mean()), 4),
                        "observed": round(float(ya[m].mean()), 4)})
    return out


def _rank(x: np.ndarray) -> np.ndarray:
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(len(x), float)
    ranks[order] = np.arange(len(x), dtype=float)
    # average ranks for ties
    _, inv, counts = np.unique(x, return_inverse=True, return_counts=True)
    sums = np.bincount(inv, weights=ranks)
    return (sums / counts)[inv]


def spearman(x: Sequence[float], y: Sequence[float], min_n: int = 10) -> float | None:
    xa, ya = np.asarray(x, float), np.asarray(y, float)
    m = ~(np.isnan(xa) | np.isnan(ya))
    xa, ya = xa[m], ya[m]
    if len(xa) < min_n or xa.std() == 0 or ya.std() == 0:
        return None
    rx, ry = _rank(xa), _rank(ya)
    return round(float(np.corrcoef(rx, ry)[0, 1]), 4)


def mean_ic(ics: Sequence[float | None]) -> dict[str, float | int | None]:
    """Average of per-date information coefficients with a t-statistic (dates treated as independent)."""
    v = np.asarray([i for i in ics if i is not None], float)
    if len(v) < 3:
        return {"n_dates": len(v), "mean": None, "t": None}
    sd = float(v.std(ddof=1))
    return {"n_dates": len(v), "mean": round(float(v.mean()), 4),
            "t": round(float(v.mean() / (sd / math.sqrt(len(v)))), 2) if sd > 0 else None}


def psi(reference: Sequence[float], current: Sequence[float], bins: int = 10) -> float | None:
    """Population Stability Index of ``current`` vs ``reference`` on reference deciles (> 0.25 = significant shift)."""
    ra = np.asarray([v for v in reference if v is not None and not math.isnan(v)], float)
    ca = np.asarray([v for v in current if v is not None and not math.isnan(v)], float)
    if len(ra) < 50 or len(ca) < 20:
        return None
    edges = np.unique(np.quantile(ra, np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:
        return None
    edges[0], edges[-1] = -np.inf, np.inf
    r = np.histogram(ra, edges)[0] / len(ra)
    c = np.histogram(ca, edges)[0] / len(ca)
    r, c = np.clip(r, 1e-4, None), np.clip(c, 1e-4, None)
    return round(float(np.sum((c - r) * np.log(c / r))), 4)


def degradation_test(live: Sequence[float], backtest: Sequence[float]) -> tuple[float | None, float | None]:
    """z and one-sided p for H1: live mean R < backtest mean R (Welch-style normal approximation)."""
    la, ba = np.asarray(live, float), np.asarray(backtest, float)
    if len(la) < 2 or len(ba) < 2:
        return None, None
    se = math.sqrt(la.var(ddof=1) / len(la) + ba.var(ddof=1) / len(ba))
    if se == 0:
        return None, None
    z = (float(la.mean()) - float(ba.mean())) / se
    return round(z, 3), round(_N.cdf(z), 5)


def consecutive_losses(rs: Sequence[float]) -> int:
    n = 0
    for r in reversed(list(rs)):
        if r < 0:
            n += 1
        else:
            break
    return n


def logistic_fit(x: np.ndarray, y: np.ndarray, l2: float = 1e-3, iters: int = 500) -> np.ndarray:
    """Logistic regression by Newton's method with a small ridge penalty; ``x`` must include an intercept column."""
    w = np.zeros(x.shape[1])
    for _ in range(iters):
        z = np.clip(x @ w, -30, 30)
        p = 1 / (1 + np.exp(-z))
        g = x.T @ (p - y) + l2 * w
        h = x.T @ (x * (p * (1 - p))[:, None]) + l2 * np.eye(len(w))
        step = np.linalg.solve(h, g)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return w


def logistic_predict(x: np.ndarray, w: np.ndarray) -> np.ndarray:
    out: np.ndarray = 1 / (1 + np.exp(-np.clip(x @ w, -30, 30)))
    return out
