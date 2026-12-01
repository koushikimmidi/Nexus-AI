"""Phase 13 unit tests: calibration statistics (known answers), drift tests, logistic fit, outcome simulator.
All data is SYNTHETIC."""

from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np

from app.learning import metrics as m
from app.learning.outcomes import simulate

D = date(2026, 1, 5)


def bars(rows: list[tuple[float, float, float, float]]) -> list[tuple[date, float, float, float, float]]:
    return [(D + timedelta(days=i), o, h, lo, c) for i, (o, h, lo, c) in enumerate(rows)]


def test_brier_known_answers() -> None:
    assert m.brier([1.0, 0.0], [1, 0]) == 0.0
    assert m.brier([0.5, 0.5], [1, 0]) == 0.25
    assert m.brier([0.8, 0.3], [1, 0]) == round(((0.2) ** 2 + 0.3 ** 2) / 2, 6)
    assert m.brier([], []) is None


def test_reliability_bins() -> None:
    pts = m.reliability([0.1, 0.15, 0.9, 0.95], [0, 0, 1, 1], bins=5)
    assert pts[0] == {"bin": "0.0–0.2", "n": 2, "mean_pred": 0.125, "observed": 0.0}
    assert pts[-1]["observed"] == 1.0 and pts[-1]["n"] == 2


def test_spearman_and_ic() -> None:
    x = list(range(20))
    assert m.spearman(x, [v * 2 for v in x]) == 1.0
    assert m.spearman(x, [-v for v in x]) == -1.0
    assert m.spearman([1, 1, 1] * 5, list(range(15))) is None  # constant input
    assert m.spearman(x[:5], x[:5]) is None  # too few
    ic = m.mean_ic([0.1, 0.12, 0.08, None])
    assert ic["n_dates"] == 3 and ic["mean"] == 0.1 and ic["t"] is not None and ic["t"] > 2


def test_psi() -> None:
    rng = np.random.default_rng(1)
    ref = list(rng.normal(50, 10, 2000))
    same = list(rng.normal(50, 10, 500))
    shifted = list(rng.normal(65, 10, 500))
    assert (m.psi(ref, same) or 1) < 0.1
    assert (m.psi(ref, shifted) or 0) > 0.25
    assert m.psi(ref[:10], same) is None


def test_degradation_and_streak() -> None:
    rng = np.random.default_rng(2)
    back = list(rng.normal(0.4, 1.0, 400))
    good = list(rng.normal(0.4, 1.0, 40))
    bad = list(rng.normal(-0.6, 1.0, 40))
    _, p_good = m.degradation_test(good, back)
    z_bad, p_bad = m.degradation_test(bad, back)
    assert p_good is not None and p_good > 0.05
    assert z_bad is not None and z_bad < 0 and p_bad is not None and p_bad < 0.01
    assert m.degradation_test([1.0], back) == (None, None)
    assert m.consecutive_losses([1, -1, 2, -0.5, -1, -2]) == 3 and m.consecutive_losses([1, 2]) == 0


def test_logistic_recovers_direction() -> None:
    rng = np.random.default_rng(3)
    x1 = rng.normal(0, 1, 2000)
    y = (rng.random(2000) < 1 / (1 + np.exp(-(0.3 + 1.5 * x1)))).astype(float)
    xm = np.column_stack([np.ones_like(x1), x1])
    w = m.logistic_fit(xm, y)
    assert abs(w[1] - 1.5) < 0.25 and abs(w[0] - 0.3) < 0.2
    p = m.logistic_predict(xm, w)
    assert m.brier(list(p), list(y)) < m.brier([float(y.mean())] * len(y), list(y))


def test_simulate_no_fill_and_invalid() -> None:
    assert simulate([], 100, 95, 110, 10).status == "pending"
    assert simulate(bars([(102, 103, 101, 102)]), 100, 95, 110, 10).status == "no_fill"
    assert simulate(bars([(99, 100, 98, 99)]), 100, 100.5, 110, 10).status == "invalid"


def test_simulate_target_stop_gaps_time() -> None:
    # fills at the open (99 < limit 100); next bar hits target 110 → hit
    s = simulate(bars([(99, 101, 98, 100), (101, 111, 100, 109)]), 100, 95, 110, 10)
    assert s.status == "final" and s.hit and s.reason == "target" and s.entry == 99
    assert math.isclose(s.r or 0, (110 - 99) / 4, rel_tol=1e-9) and s.bars == 2
    # one bar touches both stop and target → stop first (conservative)
    s = simulate(bars([(99, 101, 98, 100), (100, 112, 94, 105)]), 100, 95, 110, 10)
    assert s.reason == "stop" and s.hit is False and s.r == round((95 - 99) / 4, 4)
    # gap below the stop fills at the open
    s = simulate(bars([(99, 101, 98, 100), (92, 93, 90, 91)]), 100, 95, 110, 10)
    assert s.reason == "stop_gap" and s.exit == 92
    # time stop at the bar limit, costs deducted
    flat = [(99, 101, 98, 100)] + [(100, 101, 99, 100)] * 3
    s = simulate(bars(flat), 100, 95, 110, 3, cost_ps=0.4)
    assert s.reason == "time" and s.bars == 3 and s.r == round((100 - 99 - 0.4) / 4, 4)
    # not enough bars yet
    assert simulate(bars(flat[:2]), 100, 95, 110, 10).status == "pending"
    # MAE / MFE in R
    s = simulate(bars([(99, 101, 98, 100), (101, 111, 97, 109)]), 100, 95, 110, 10)
    assert s.mae_r == round((97 - 99) / 4, 4) and s.mfe_r == round((111 - 99) / 4, 4)
