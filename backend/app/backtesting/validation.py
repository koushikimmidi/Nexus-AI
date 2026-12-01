"""Validation tools (spec §26): IS/OOS split, walk-forward, parameter sensitivity, Monte Carlo, multiple testing.

Principle: never approve a strategy on its best historical result. Parameter selection happens only on in-sample data;
the reported performance is out-of-sample; every grid search is corrected for the number of configurations tried
(Benjamini–Hochberg on bootstrap p-values; deflated Sharpe with n_trials = grid size).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

import numpy as np

from app.backtesting.engine import BacktestConfig, BacktestResult, run_backtest
from app.quant import stats
from app.risk.charges import ChargeSchedule
from app.strategies.base import Strategy
from app.technical.engine import Bars

Runner = Callable[[type[Strategy], dict[str, float], BacktestConfig], BacktestResult]


def make_runner(data: dict[int, Bars], symbols: dict[int, str], schedule: ChargeSchedule,
                membership: Callable[[date], set[int]] | None = None, pit: bool = False) -> Runner:
    def run(cls: type[Strategy], params: dict[str, float], cfg: BacktestConfig) -> BacktestResult:
        return run_backtest(data, symbols, cls(**params), cfg, schedule, membership, pit)
    return run


def split_is_oos(cfg: BacktestConfig, oos_fraction: float = 0.3) -> tuple[BacktestConfig, BacktestConfig]:
    span = (cfg.end - cfg.start).days
    cut = cfg.start + timedelta(days=int(span * (1 - oos_fraction)))
    return replace(cfg, end=cut), replace(cfg, start=cut + timedelta(days=1))


def score_lower_bound(res: BacktestResult, min_trades: int = 30) -> float:
    """Selection score: lower 95% bound of expectancy in R (−inf if too few trades)."""
    e = res.metrics.get("expectancy_r")
    if not e or res.metrics["trades"] < min_trades or e["lo"] is None:
        return -math.inf
    return float(e["lo"])


def grid(param_ranges: dict[str, list[float]]) -> list[dict[str, float]]:
    keys = sorted(param_ranges)
    return [dict(zip(keys, combo, strict=True)) for combo in itertools.product(*(param_ranges[k] for k in keys))]


@dataclass
class GridResult:
    params: dict[str, float]
    result: BacktestResult
    p_value: float
    bh_rejected: bool = False
    bh_adjusted: float = 1.0


def grid_search(run: Runner, cls: type[Strategy], base: dict[str, float], ranges: dict[str, list[float]],
                cfg: BacktestConfig, q: float = 0.10) -> list[GridResult]:
    out = []
    for g in grid(ranges):
        res = run(cls, {**base, **g}, cfg)
        r = [t.r_multiple for t in res.trades]
        out.append(GridResult({**base, **g}, res, stats.bootstrap_p_mean_le_zero(r, seed=cfg.seed) if r else 1.0))
    rej, adj = stats.benjamini_hochberg([gr.p_value for gr in out], q)
    for gr, rj, a in zip(out, rej, adj, strict=True):
        gr.bh_rejected, gr.bh_adjusted = rj, a
    return out


def deflated_sharpe_for(best: BacktestResult, all_results: list[BacktestResult]) -> float | None:
    def per_period(res: BacktestResult) -> tuple[float, np.ndarray]:
        eq = np.asarray(res.equity, dtype=float)
        r = eq[1:] / eq[:-1] - 1 if eq.size > 2 else np.array([0.0])
        sd = r.std(ddof=1) if r.size > 1 else 0.0
        return (float(r.mean() / sd) if sd > 1e-12 else 0.0), r

    srs = [per_period(r)[0] for r in all_results]
    sr, rets = per_period(best)
    skew, kurt = stats.moments(rets)
    v = float(np.var(srs, ddof=1)) if len(srs) > 1 else 0.0
    d = stats.deflated_sharpe(sr, int(rets.size), skew, kurt, len(all_results), v)
    return None if math.isnan(d) else round(d, 4)


@dataclass
class WalkForwardWindow:
    train: tuple[date, date]
    test: tuple[date, date]
    chosen_params: dict[str, float]
    is_score: float
    oos: BacktestResult


def walk_forward(run: Runner, cls: type[Strategy], base: dict[str, float], ranges: dict[str, list[float]],
                 cfg: BacktestConfig, train_days: int = 730, test_days: int = 182) -> list[WalkForwardWindow]:
    windows = []
    start = cfg.start
    while start + timedelta(days=train_days + test_days) <= cfg.end + timedelta(days=1):
        tr = (start, start + timedelta(days=train_days - 1))
        te = (tr[1] + timedelta(days=1), min(cfg.end, tr[1] + timedelta(days=test_days)))
        candidates = grid_search(run, cls, base, ranges, replace(cfg, start=tr[0], end=tr[1]))
        best = max(candidates, key=lambda gr: score_lower_bound(gr.result))  # ties → first in grid order
        oos = run(cls, best.params, replace(cfg, start=te[0], end=te[1]))
        windows.append(WalkForwardWindow(tr, te, best.params, score_lower_bound(best.result), oos))
        start = start + timedelta(days=test_days)
    return windows


def sensitivity(run: Runner, cls: type[Strategy], base: dict[str, float], p1: tuple[str, list[float]],
                p2: tuple[str, list[float]], cfg: BacktestConfig) -> dict[str, Any]:
    cells = []
    for a in p1[1]:
        row = []
        for b in p2[1]:
            res = run(cls, {**base, p1[0]: a, p2[0]: b}, cfg)
            e = res.metrics.get("expectancy_r") or {}
            row.append({"trades": res.metrics["trades"], "expectancy_r": e.get("estimate"), "lo": e.get("lo")})
        cells.append(row)
    return {"x": {"param": p2[0], "values": p2[1]}, "y": {"param": p1[0], "values": p1[1]}, "cells": cells}


def monte_carlo(r_multiples: list[float], n: int = 2000, seed: int = 0) -> dict[str, float | None]:
    """Reshuffle the trade order to see how bad the drawdown (in R) could have been with the same trades."""
    r = np.asarray(r_multiples, dtype=float)
    if r.size < 5:
        return {"runs": 0, "max_dd_r_p50": None, "max_dd_r_p95": None, "final_r": float(r.sum()) if r.size else None}
    rng = np.random.default_rng(seed)
    dds = np.empty(n)
    for k in range(n):
        path = np.cumsum(rng.permutation(r))
        dds[k] = float((np.maximum.accumulate(np.concatenate([[0.0], path]))[1:] - path).max())
    return {"runs": n, "max_dd_r_p50": round(float(np.median(dds)), 3),
            "max_dd_r_p95": round(float(np.quantile(dds, 0.95)), 3), "final_r": round(float(r.sum()), 3)}
