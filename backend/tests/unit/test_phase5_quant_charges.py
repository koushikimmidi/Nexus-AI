from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.quant import stats
from app.risk.charges import latest_schedule, leg_charges, round_trip

CHARGES_DIR = Path(__file__).resolve().parents[3] / "config" / "charges"
SCHED = latest_schedule(CHARGES_DIR)


# ---------------------------------------------------------------- charges (hand-computed from zerodha.com/charges)


def test_delivery_buy_hand_computed() -> None:
    # ₹1,00,000 turnover: STT 100, txn 3.07, SEBI 0.10, IPFT 0.0001, stamp 15, GST 18% of (3.07+0.10+0.0001)=0.5706
    c = leg_charges(SCHED, "delivery", "buy", 100, 1000)
    assert c.brokerage == 0 and c.stt == Decimal("100") and c.stamp == Decimal("15") and c.dp == 0
    assert c.exchange_txn == Decimal("3.07")
    assert c.total == Decimal("118.74")


def test_delivery_sell_includes_dp_once() -> None:
    c = leg_charges(SCHED, "delivery", "sell", 100, 1000)
    assert c.stamp == 0 and c.dp == Decimal("15.34")
    assert c.total == Decimal("119.08")  # 100 + 3.07 + 0.10 + 0.5706 + 15.34
    assert leg_charges(SCHED, "delivery", "sell", 100, 1000, dp_applies=False).dp == 0


def test_intraday_brokerage_capped_and_stt_sell_only() -> None:
    small = leg_charges(SCHED, "intraday", "buy", 10, 100)  # turnover 1,000 → 0.03% = 0.30
    big = leg_charges(SCHED, "intraday", "sell", 1000, 1000)  # turnover 10 lakh → capped at 20
    assert small.brokerage == Decimal("0.3") and small.stt == 0
    assert big.brokerage == Decimal("20") and big.stt == Decimal("250")


def test_schedule_has_provenance() -> None:
    assert SCHED.source_url == "https://zerodha.com/charges" and SCHED.verified_on


@given(st.integers(min_value=1, max_value=10_000), st.floats(min_value=1, max_value=50_000))
def test_round_trip_positive_and_monotone_in_qty(qty: int, price: float) -> None:
    a = round_trip(SCHED, "delivery", qty, price, price)
    b = round_trip(SCHED, "delivery", qty + 1, price, price)
    assert a > 0 and b >= a


def test_as_dict_and_missing_schedule(tmp_path: Path) -> None:
    d = leg_charges(SCHED, "delivery", "sell", 100, 1000).as_dict()
    assert d["total"] == "119.08" and d["dp"] == "15.34" and d["schedule_version"] == SCHED.version
    latest_schedule.cache_clear()
    with pytest.raises(FileNotFoundError):
        latest_schedule(tmp_path)


def test_invalid_qty() -> None:
    with pytest.raises(ValueError):
        leg_charges(SCHED, "delivery", "buy", 0, 100)


# ---------------------------------------------------------------- statistics (textbook answers)


def test_wilson_reference() -> None:
    iv = stats.wilson(81, 263)  # Wilson's example as reproduced on Wikipedia: [0.2553, 0.3662]
    assert iv.lo == pytest.approx(0.2553, abs=1e-3) and iv.hi == pytest.approx(0.3662, abs=1e-3)
    assert stats.wilson(0, 10).lo == 0 and stats.wilson(10, 10).hi == 1


def test_bh_reference() -> None:
    p = [0.01, 0.04, 0.03, 0.005, 0.20]
    rej, adj = stats.benjamini_hochberg(p, q=0.05)
    assert rej == [True, True, True, True, False]
    assert adj[3] == pytest.approx(0.025) and adj[4] == pytest.approx(0.20)


def test_bootstrap_and_pvalue() -> None:
    rng = np.random.default_rng(1)
    pos = rng.normal(0.5, 1.0, 400)
    zero = rng.normal(0.0, 1.0, 400)
    iv = stats.bootstrap_mean(pos)
    assert iv.lo > 0.3 and iv.hi < 0.7
    assert stats.bootstrap_p_mean_le_zero(pos) < 0.01
    assert stats.bootstrap_p_mean_le_zero(zero) > 0.05
    assert stats.bootstrap_mean(pos, seed=3) == stats.bootstrap_mean(pos, seed=3)  # reproducible


def test_drawdown_and_sharpe() -> None:
    mdd, dur = stats.max_drawdown([100, 120, 90, 95, 130, 117])
    assert mdd == pytest.approx(0.25) and dur == 2
    assert np.isnan(stats.sharpe([0.01] * 10))


def test_psr_and_deflation() -> None:
    psr = stats.probabilistic_sharpe(0.1, 500, 0.0, 3.0)
    assert 0.98 < psr < 1.0
    # More trials raise the bar: DSR falls as n_trials grows.
    d1 = stats.deflated_sharpe(0.1, 500, 0.0, 3.0, 1, 0.002)
    d50 = stats.deflated_sharpe(0.1, 500, 0.0, 3.0, 50, 0.002)
    assert d1 == pytest.approx(psr) and d50 < d1


def test_trade_stats_sample_status() -> None:
    ts = stats.trade_stats([1.0, -1.0, 2.0], [100, -100, 200], min_sample=100)
    assert ts.sample_status == "INSUFFICIENT_SAMPLE" and ts.n == 3 and ts.profit_factor == 3.0
