"""Backtester and strategy tests on hand-built price paths, plus the bias harness."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import ClassVar

import numpy as np
import pytest

from app.backtesting.bias import check_lookahead
from app.backtesting.engine import BacktestConfig, run_backtest
from app.backtesting.validation import grid_search, make_runner, monte_carlo, split_is_oos
from app.indicators.core import Arr
from app.risk.charges import latest_schedule
from app.strategies.base import Entry, ParamSpec, PositionView, Strategy, StrategySpec
from app.strategies.registry import all_strategies
from app.technical.engine import Bars

SCHED = latest_schedule(Path(__file__).resolve().parents[3] / "config" / "charges")


def bdays(n: int, start: date = date(2024, 1, 1)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def bars_from(o: list[float], h: list[float], lo: list[float], c: list[float], vol: float = 5e6) -> Bars:
    n = len(c)
    return Bars(bdays(n), np.array(o, float), np.array(h, float), np.array(lo, float), np.array(c, float),
                np.full(n, vol))


def random_bars(n: int = 600, seed: int = 0, drift: float = 0.0005) -> Bars:
    r = np.random.default_rng(seed)
    c = 500 * np.exp(np.cumsum(drift + r.normal(0, 0.015, n)))
    o = c * (1 + r.normal(0, 0.004, n))
    h = np.maximum(o, c) * (1 + np.abs(r.normal(0, 0.008, n)))
    lo = np.minimum(o, c) * (1 - np.abs(r.normal(0, 0.008, n)))
    v = r.integers(2_000_000, 8_000_000, n).astype(float)
    return Bars(bdays(n), o, h, lo, c, v)


class OneShot(Strategy):
    """Test strategy: enter on a given bar index with a fixed stop/target; optional close-exit index."""

    spec: ClassVar[StrategySpec] = StrategySpec(
        id="test_oneshot", name="t", version="0", hypothesis="t", timeframe="day", direction="long",
        params={"at": ParamSpec(1, 0, 10_000, "", True), "stop": ParamSpec(90, 0, 1e9, ""),
                "target": ParamSpec(0, 0, 1e9, ""), "exit_at": ParamSpec(-1, -1, 10_000, "", True),
                "time_stop_bars": ParamSpec(1000, 1, 10_000, "", True)},
        entry_rules="", exit_rules="", stop_rule="", target_rule="", trailing_rule="", regime_suitability={},
        min_median_traded_value_cr=0.0,
    )

    def prepare(self, bars: Bars) -> dict[str, Arr]:
        return {}

    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None:
        if i == self.p["at"]:
            return Entry(self.p["stop"], self.p["target"] or None, "test")
        return None

    def exit(self, x: dict[str, Arr], i: int, bars: Bars, pos: PositionView) -> str | None:
        return "rule" if i == self.p["exit_at"] else None


def run_one(b: Bars, **params: float) -> object:
    cfg = BacktestConfig(start=b.dates[0], end=b.dates[-1], capital=1_000_000, min_median_traded_value_cr=0)
    return run_backtest({1: b}, {1: "TEST"}, OneShot(**params), cfg, SCHED)


FLAT = [100.0] * 6


def test_entry_fills_next_open_with_slippage_and_target() -> None:
    b = bars_from([100, 100, 101, 104, 104, 104], [101, 101, 103, 112, 105, 105], [99, 99, 100, 103, 103, 103], FLAT)
    res = run_one(b, at=1, stop=95, target=110)
    t = res.trades[0]  # type: ignore[attr-defined]
    assert t.entry_date == b.dates[2] and t.entry_price == pytest.approx(101 * 1.0015)
    assert t.exit_reason == "target" and t.exit_price == 110
    assert t.charges > 0 and t.net_pnl < t.gross_pnl


def test_gap_through_stop_fills_at_open() -> None:
    b = bars_from([100, 100, 100, 90, 90, 90], [101, 101, 101, 91, 91, 91], [99, 99, 99, 88, 88, 88], FLAT)
    t = run_one(b, at=1, stop=95).trades[0]  # type: ignore[attr-defined]
    assert t.exit_reason == "stop_gap" and t.exit_price == pytest.approx(90 * (1 - 0.0015))
    assert t.r_multiple < -1  # gap made the loss worse than 1R


def test_stop_before_target_when_both_touched() -> None:
    b = bars_from([100, 100, 100, 100, 100, 100], [101, 101, 101, 115, 101, 101], [99, 99, 99, 90, 99, 99], FLAT)
    t = run_one(b, at=1, stop=95, target=110).trades[0]  # type: ignore[attr-defined]
    assert t.exit_reason == "stop"


def test_circuit_locked_bar_blocks_exit() -> None:
    o = [100, 100, 100, 95, 95, 95, 95]
    h = [101, 101, 101, 95, 96, 96, 96]
    lo = [99, 99, 99, 95, 94, 94, 94]
    c = [100, 100, 100, 95, 95, 95, 95]  # bar 3: high == low, closed down → locked
    res = run_one(bars_from(o, h, lo, c), at=1, stop=97)
    t = res.trades[0]  # type: ignore[attr-defined]
    assert res.skipped.get("stop_blocked_circuit") == 1  # type: ignore[attr-defined]
    assert t.exit_date == bars_from(o, h, lo, c).dates[4]


def test_close_rule_exits_next_open() -> None:
    b = bars_from([100, 100, 100, 102, 103, 104], [101] * 3 + [103, 104, 105], [99] * 3 + [101, 102, 103],
                  [100, 100, 100, 102, 103, 104])
    t = run_one(b, at=1, stop=90, exit_at=3).trades[0]  # type: ignore[attr-defined]
    assert t.exit_reason == "rule" and t.exit_date == b.dates[4]


def test_data_end_forces_exit_and_flags_delisting() -> None:
    long_b = random_bars(60, 1)
    short_b = bars_from([100] * 10, [101] * 10, [99] * 10, [100] * 10)  # ends early ("delisted")
    cfg = BacktestConfig(start=long_b.dates[0], end=long_b.dates[-1], capital=1_000_000, min_median_traded_value_cr=0)
    res = run_backtest({1: short_b, 2: long_b}, {1: "GONE", 2: "LIVE"}, OneShot(at=2, stop=90), cfg, SCHED)
    gone = [t for t in res.trades if t.symbol == "GONE"]
    assert gone and gone[0].exit_reason == "data_end"
    assert "NO_DELISTED_INSTRUMENTS_IN_DATA" not in res.bias_flags and "SURVIVORSHIP_BIASED" in res.bias_flags


def test_sizing_respects_risk_and_caps() -> None:
    b = bars_from([100] * 6, [101] * 6, [99] * 6, FLAT, vol=1e9)
    cfg = BacktestConfig(start=b.dates[0], end=b.dates[-1], capital=200_000, risk_pct=0.5, min_median_traded_value_cr=0)
    t = run_backtest({1: b}, {1: "T"}, OneShot(at=1, stop=90, time_stop_bars=2), cfg, SCHED).trades[0]
    risk_rupees = (t.entry_price - t.initial_stop) * t.qty
    assert risk_rupees <= 200_000 * 0.005 + 1e-6
    assert t.entry_price * t.qty <= 200_000 * 0.10 + 1e-6  # 10% allocation cap binds here


def test_membership_filters_signals() -> None:
    b = bars_from([100] * 6, [101] * 6, [99] * 6, FLAT)
    cfg = BacktestConfig(start=b.dates[0], end=b.dates[-1], capital=1_000_000, min_median_traded_value_cr=0)
    res = run_backtest({1: b}, {1: "T"}, OneShot(at=1, stop=90), cfg, SCHED, membership=lambda d: set(),
                       membership_point_in_time=True)
    assert res.trades == [] and "SURVIVORSHIP_BIASED" not in res.bias_flags


def test_backtest_is_reproducible() -> None:
    data = {i: random_bars(400, i) for i in range(1, 4)}
    syms = {i: f"S{i}" for i in data}
    strat = all_strategies()["volume_breakout"]
    cfg = BacktestConfig(start=data[1].dates[250], end=data[1].dates[-1], min_median_traded_value_cr=0)
    a = run_backtest(data, syms, strat(), cfg, SCHED)
    b = run_backtest(data, syms, strat(), cfg, SCHED)
    assert a.result_hash == b.result_hash and a.data_hash == b.data_hash


# ---------------------------------------------------------------- bias harness


@pytest.mark.parametrize("sid", sorted(all_strategies()))
def test_builtin_strategies_have_no_lookahead(sid: str) -> None:
    rep = check_lookahead(all_strategies()[sid](), random_bars(500, 3), samples=80)
    assert rep.checked > 30 and rep.clean, f"{sid} leaked at {rep.leaks}"


class Leaky(OneShot):
    spec: ClassVar[StrategySpec] = OneShot.spec

    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None:
        if bars.close[i + 1] > bars.close[i]:  # peeks at tomorrow
            return Entry(bars.close[i] * 0.9, None, "leak")
        return None


class SubtleLeak(OneShot):
    spec: ClassVar[StrategySpec] = OneShot.spec

    def prepare(self, bars: Bars) -> dict[str, Arr]:
        return {"m": np.full(len(bars), bars.close.mean())}  # uses the whole series' mean

    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None:
        return Entry(bars.close[i] * 0.9, None, "leak") if bars.close[i] < x["m"][i] else None


def test_harness_catches_leaky_strategies() -> None:
    b = random_bars(300, 9)
    assert not check_lookahead(Leaky(), b).clean
    assert not check_lookahead(SubtleLeak(), b).clean


def test_params_are_range_checked() -> None:
    with pytest.raises(ValueError):
        all_strategies()["ema_9_15_cross"](fast=99)
    with pytest.raises(ValueError):
        all_strategies()["ema_9_15_cross"](nonsense=1)


# ---------------------------------------------------------------- validation helpers


def test_split_grid_bh_and_monte_carlo() -> None:
    data = {i: random_bars(500, 20 + i, drift=0.001) for i in range(1, 4)}
    run = make_runner(data, {i: f"S{i}" for i in data}, SCHED)
    cfg = BacktestConfig(start=data[1].dates[220], end=data[1].dates[-1], min_median_traded_value_cr=0)
    is_cfg, oos_cfg = split_is_oos(cfg, 0.3)
    assert is_cfg.end < oos_cfg.start
    res = grid_search(run, all_strategies()["volume_breakout"], {}, {"lookback": [20, 40]}, is_cfg)
    assert len(res) == 2 and all(0 <= g.bh_adjusted <= 1 for g in res)
    mc = monte_carlo([1.0, -1.0, 2.0, -1.0, -1.0, 3.0, -1.0], n=500, seed=1)
    assert mc["runs"] == 500 and mc["max_dd_r_p95"] >= mc["max_dd_r_p50"]  # type: ignore[operator]
