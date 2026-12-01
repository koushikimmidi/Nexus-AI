from datetime import date, timedelta

import numpy as np
import pytest

from app.macro import regime as rg
from app.sectors.metrics import compute_industry_breadth, compute_sector, quadrant
from app.technical.engine import Bars, lin, snapshot, weekly


def trading_dates(n: int, start: date = date(2024, 1, 1)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def make_bars(close: np.ndarray, vol: float = 10_000) -> Bars:
    n = len(close)
    return Bars(trading_dates(n), close * 0.999, close * 1.01, close * 0.99, close.copy(), np.full(n, vol))


# ---------------------------------------------------------------- technical engine


def noisy_trend(drift: float, seed: int, n: int = 300) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return 100 * np.exp(np.cumsum(drift + rng.normal(0, 0.01, n)))


def test_snapshot_uptrend_scores_higher_than_downtrend() -> None:
    su, sd = snapshot(make_bars(noisy_trend(0.003, 3))), snapshot(make_bars(noisy_trend(-0.003, 3)))
    assert su is not None and sd is not None
    assert su.values["supertrend_dir"] == 1 and sd.values["supertrend_dir"] == -1
    assert su.c1 is not None and sd.c1 is not None and su.c1 > sd.c1 + 20
    assert su.c1_components["trend"] > 70 and sd.c1_components["trend"] < 30
    assert su.values["weekly_trend"] == "up" and sd.values["weekly_trend"] == "down"


def test_straight_line_is_overbought_not_rewarded() -> None:
    s = snapshot(make_bars(np.linspace(100, 220, 300)))
    assert s is not None and s.values["rsi14"] == 100.0 and s.c1_components["momentum"] == 0


def test_snapshot_needs_history_and_flags_short() -> None:
    assert snapshot(make_bars(np.linspace(100, 110, 50))) is None
    s = snapshot(make_bars(np.linspace(100, 130, 120)))
    assert s is not None and "insufficient_history" in s.flags


def test_volume_breakout_setup() -> None:
    c = np.concatenate([100 + np.sin(np.arange(250)) * 0.5, [104.0]])
    b = make_bars(c)
    b.volume[-1] = 50_000
    s = snapshot(b)
    assert s is not None and "volume_breakout" in s.setups


def test_rs_vs_benchmark() -> None:
    b = make_bars(np.linspace(100, 150, 260))
    bench = np.linspace(100, 110, 260)
    s = snapshot(b, bench)
    assert s is not None and s.values["rs63_vs_nifty_pct"] > 0


def test_weekly_drops_incomplete_current_week() -> None:
    b = make_bars(np.arange(1, 13, dtype=float))  # Mon 1 Jan 2024 .. Tue 16 Jan
    w = weekly(b)
    assert len(w) == 2 and w.close[-1] == 10.0  # week of 15 Jan is still in progress


def test_lin_clamps() -> None:
    assert lin(None, 0, 1) == 0 and lin(-5, 0, 10) == 0 and lin(5, 0, 10) == 50 and lin(50, 0, 10) == 100


# ---------------------------------------------------------------- regime


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((110, 105, 100, 0.5), "strong_bullish"),
        ((90, 95, 100, -0.5), "strong_bearish"),
        ((100.5, 101, 100, 0.1), "sideways"),
        ((104, 106, 100, -0.2), "weak_bullish"),
        ((97, 96, 100, 0.8), "weak_bearish"),
    ],
)
def test_trend_rules(args: tuple[float, float, float, float], expected: str) -> None:
    assert rg.classify_trend(*args) == expected


def test_other_classifiers_and_multiplier() -> None:
    assert [rg.classify_volatility(p) for p in (10, 50, 80, 99)] == ["low", "normal", "high", "extreme"]
    assert rg.classify_breadth(65, -20) == "broad"
    assert rg.classify_breadth(45, -12) == "deteriorating"
    assert rg.classify_breadth(None, None) == "unknown"
    assert rg.classify_overlay(30, 0, 0) == "risk_off"
    assert rg.classify_overlay(15, -5, -1) == "risk_on"
    assert rg.classify_overlay(None, 0, 0) == "unknown"
    assert rg.risk_multiplier("strong_bullish", "extreme") == 0
    assert rg.risk_multiplier("sideways", "high") == 0.5
    assert rg.risk_multiplier("strong_bullish", "high") == 0.75


def _series(dates: list[date], values: np.ndarray) -> list[tuple[date, float]]:
    return list(zip(dates, values.tolist(), strict=True))


def test_compute_regime_end_to_end_and_ignores_future() -> None:
    dates = trading_dates(400)
    nifty = _series(dates, np.linspace(15000, 22000, 400))
    vix = _series(dates, np.concatenate([np.full(399, 14.0), [13.0]]))
    breadth = {d: 70.0 for d in dates}
    cal = [dates[0] + timedelta(days=i) for i in range((dates[-1] - dates[0]).days + 1)]
    us_vix = [(d, 14.0) for d in cal]
    us10y = [(d, 4.0) for d in cal]
    usd = [(d, 120.0) for d in cal]
    d = dates[300]
    r = rg.compute_regime(d, nifty, vix, breadth, us_vix, us10y, usd)
    assert r is not None
    # VIX on d (13) is below every prior value (14) → 0th percentile → "low"
    assert (r.trend, r.volatility, r.breadth, r.overlay) == ("strong_bullish", "low", "broad", "risk_on")
    assert "NIFTY 50" in r.narrative and r.risk_multiplier == 1.0
    # Changing anything AFTER d must not change the regime on d (point-in-time).
    crash = nifty[:301] + [(dd, 1.0) for dd, _ in nifty[301:]]
    spike = [(dd, v if dd <= d else 99.0) for dd, v in us_vix]
    r2 = rg.compute_regime(d, crash, vix, breadth, spike, us10y, usd)
    assert r2 is not None and (r2.trend, r2.overlay, r2.inputs) == (r.trend, r.overlay, r.inputs)


def test_compute_regime_unknowns_when_inputs_missing() -> None:
    dates = trading_dates(260)
    r = rg.compute_regime(dates[-1], _series(dates, np.linspace(100, 120, 260)), [], {}, [], [], [])
    assert r is not None
    assert r.breadth == "unknown" and r.overlay == "unknown"
    assert r.volatility != "unknown"  # falls back to NIFTY realised vol


def test_compute_regime_requires_bar_on_day() -> None:
    dates = trading_dates(260)
    assert rg.compute_regime(dates[-1] + timedelta(days=1), _series(dates, np.linspace(100, 120, 260)),
                             [], {}, [], [], []) is None


# ---------------------------------------------------------------- sectors


def test_quadrants() -> None:
    assert quadrant(101, 101) == "leading" and quadrant(101, 99) == "weakening"
    assert quadrant(99, 99) == "lagging" and quadrant(99, 101) == "improving" and quadrant(None, 1) is None


def test_accelerating_outperformance_ends_leading_and_linear_is_weakening() -> None:
    dates = trading_dates(200)
    bench = dict(zip(dates, np.linspace(100, 110, 200).tolist(), strict=True))
    t = np.arange(200) / 200
    accel = np.exp(0.6 * t**2)  # accelerating outperformance
    strong = list(zip(dates, (np.linspace(100, 110, 200) * accel).tolist(), strict=True))
    rows = compute_sector("NIFTY IT", strong, bench)
    assert rows[-1].quadrant == "leading" and rows[-1].returns[20] is not None and rows[0].rs_ratio is None
    linear = list(zip(dates, (np.linspace(100, 110, 200) * np.linspace(1, 1.3, 200)).tolist(), strict=True))
    assert compute_sector("X", linear, bench)[-1].quadrant == "weakening"  # outperforming, but decelerating


def test_industry_breadth() -> None:
    dates = trading_dates(60)
    closes = {1: list(zip(dates, np.linspace(10, 20, 60).tolist(), strict=True)),
              2: list(zip(dates, np.linspace(20, 10, 60).tolist(), strict=True))}
    rows = compute_industry_breadth({"IT": {1, 2}}, closes, [dates[-1]])
    assert rows == [(dates[-1], "IT", 2, 50.0, pytest.approx(rows[0][4]))]
