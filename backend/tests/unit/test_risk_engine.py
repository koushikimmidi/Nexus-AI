"""Risk Engine: every rule at its boundary, property tests for sizing, signing/tamper/expiry.

Exit criterion (ROADMAP Phase 6): 100% branch coverage of app/risk/{engine,sizing,signing,charges}.py — enforced in CI.
"""

from __future__ import annotations

import math
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.risk.config import DEFAULT, RiskConfig
from app.risk.engine import Holding, OrderRequest, PortfolioState, evaluate, factor_value_cap, regime_multiplier
from app.risk.signing import InvalidDecision, build_record, signing_key, verify
from app.risk.sizing import SizingInput, size

CFG = DEFAULT
NOW = datetime(2026, 11, 27, 5, 0, tzinfo=UTC)


def req(**kw: Any) -> OrderRequest:
    base: dict[str, Any] = dict(
        instrument_token=1, symbol="AAA", action="BUY_TO_OPEN_LONG", mode="PAPER", entry=500.0, stop=470.0,
        target=560.0, strategy_id="s", strategy_state="OOS_VALIDATED", atr=10.0, spread_pct=0.1,
        median_volume_20=1_000_000, median_traded_value_20=5e8, circuit_lower=400.0, circuit_upper=600.0,
        lot_size=1, tick_size=0.05, est_cost_per_share=0.6, sector="IT", theme="AI",
    )
    base.update(kw)
    return OrderRequest.model_validate(base)


def pf(**kw: Any) -> PortfolioState:
    base: dict[str, Any] = dict(capital=200_000, available_cash=200_000, equity_peak=200_000)
    base.update(kw)
    return PortfolioState.model_validate(base)


def rule(dec: Any, rid: str) -> Any:
    return next(r for r in dec.rules if r.id == rid)


# ---------------------------------------------------------------- the happy path


def test_clean_entry_is_approved_and_sized_by_risk() -> None:
    d = evaluate(req(), pf(), CFG)
    assert d.approved and d.approved_qty > 0 and not d.reasons
    # 0.5% of 2,00,000 = 1,000 risk; per-share risk = 30 + 0.6 + 0.75 (0.15% slippage) = 31.35 → 31 shares
    assert d.approved_qty == 31 and d.sizing is not None and d.sizing["binding"] == "risk"
    assert all(r.passed for r in d.rules)
    ids = {r.id for r in d.rules}
    for rid in ("K01", "T01", "T04", "T05", "T06", "T08", "T09", "T10", "T11", "T12", "T13", "P01", "L01", "L02",
                "L03", "L04", "L05", "L06a", "L06c", "E01", "E04", "E05", "M02", "M04a", "M04b", "M04c", "M06",
                "SIZE"):
        assert rid in ids  # every rule is reported, not just failures


# ---------------------------------------------------------------- each rule fails at its boundary


@pytest.mark.parametrize(("rid", "r_kw", "p_kw"), [
    ("K01", {}, {"kill_switch_engaged": True}),
    ("T12", {"strategy_state": "DRAFT"}, {}),
    ("T12", {"mode": "ASSISTED", "strategy_state": "PAPER_VALIDATED"}, {}),
    ("T11", {"signal_age_bars": 2}, {}),
    ("T11", {"data_fresh": False}, {}),
    ("E04", {"surveillance_flags": ["ASM"]}, {}),
    ("E05", {"fo_ban": True, "fo_related": True}, {}),
    ("E01", {"days_to_results": 3}, {}),
    ("L01", {}, {"day_pnl": -3000}),  # exactly −1.5%
    ("L02", {}, {"week_pnl": -6000}),
    ("L03", {}, {"month_pnl": -12000}),
    ("L04", {}, {"equity_peak": 222_223}),  # drawdown just over 10%
    ("L05", {}, {"consecutive_losses": {"s": 5}}),
    ("T05", {"stop": 497.0}, {}),  # 3 < 0.5 × ATR 10
    ("T05", {"stop": 510.0}, {}),  # wrong side
    ("T05", {"stop": None}, {}),
    ("T05", {"atr": None}, {}),
    ("T06", {"spread_pct": 0.31}, {}),
    ("T06", {"spread_pct": None, "mode": "ASSISTED", "strategy_state": "LIVE"}, {}),
    ("T08", {"median_traded_value_20": 4.9e7}, {}),
    ("T08", {"median_traded_value_20": None}, {}),
    ("T09", {"entry_zone": (480.0, 495.0)}, {}),
    ("T09", {"circuit_upper": 509.0}, {}),
    ("T09", {"circuit_lower": None, "mode": "AUTO", "strategy_state": "LIVE"}, {}),
    ("T10", {"entry": 500.03}, {}),
    ("T04", {"target": 540.0}, {}),  # reward 40 − 1.2 vs risk 30 + 1.2 → 1.24 < 1.5
    ("M02", {"market_open": False}, {}),
    ("M04a", {}, {"orders_last_second": 5}),
    ("M04b", {}, {"orders_last_minute": 200}),
    ("M04c", {}, {"orders_today": 1000}),
    ("M06", {"order_type": "MARKET"}, {}),
    ("M06", {"order_type": "MARKET", "market_protection": 2.0}, {}),  # NSE: no algo market orders, even protected
    ("M06", {"order_type": "SL-M"}, {}),  # becomes a market order when triggered
    ("P01", {}, {"positions": [Holding(instrument_token=100 + i, qty=1, price=10) for i in range(8)]}),
    ("SIZE", {"median_volume_20": 50}, {}),  # liquidity cap 1% of 50 = 0 shares
    ("SIZE", {"median_volume_20": None}, {}),
    ("T13", {"action": "SELL_TO_OPEN_SHORT"}, {}),
    ("T13", {"action": "ADD"}, {}),
])
def test_each_rule_rejects(rid: str, r_kw: dict[str, Any], p_kw: dict[str, Any]) -> None:
    d = evaluate(req(**r_kw), pf(**p_kw), CFG)
    assert not d.approved and d.approved_qty == 0
    assert not rule(d, rid).passed, f"{rid} should fail"
    assert any(x.startswith(rid) for x in d.reasons)


@pytest.mark.parametrize(("rid", "r_kw", "p_kw"), [
    ("L01", {}, {"day_pnl": -2999}),
    ("T05", {"stop": 495.0}, {}),  # exactly 0.5 × ATR
    ("T06", {"spread_pct": 0.3}, {}),
    ("T08", {"median_traded_value_20": 5e7}, {}),
    ("E01", {"days_to_results": 4}, {}),
    ("E01", {"days_to_results": 1, "event_trade_validated": True}, {}),
    ("M02", {"market_open": False, "pre_open_allowed": True}, {}),
    ("M06", {"order_type": "SL"}, {}),
    ("T09", {"circuit_upper": None}, {}),  # unknown band accepted in PAPER
    ("T06", {"spread_pct": None}, {}),
    ("T12", {"mode": "AUTO", "strategy_state": "LIVE_ELIGIBLE"}, {}),
])
def test_each_rule_passes_just_inside(rid: str, r_kw: dict[str, Any], p_kw: dict[str, Any]) -> None:
    assert rule(evaluate(req(**r_kw), pf(**p_kw), CFG), rid).passed


def test_paper_intraday_short_allowed_and_sized() -> None:
    d = evaluate(req(action="SELL_TO_OPEN_SHORT", product="MIS", stop=510.0, target=470.0, expiry_day=True,
                     macro_event_today=True), pf(), CFG)
    assert d.approved and d.multiplier == pytest.approx(0.25)  # event 0.5 × expiry 0.5


def test_no_target_makes_rr_not_applicable() -> None:
    d = evaluate(req(target=None), pf(), CFG)
    assert d.approved and not rule(d, "T04").applicable


def test_requested_qty_only_reduces() -> None:
    assert evaluate(req(requested_qty=10), pf(), CFG).approved_qty == 10
    assert evaluate(req(requested_qty=10_000), pf(), CFG).approved_qty == 31


def test_lot_size_rounds_down() -> None:
    d = evaluate(req(lot_size=25), pf(), CFG)
    assert d.approved_qty == 25 and d.sizing is not None and d.sizing["binding"] == "lot_size"


# ---------------------------------------------------------------- portfolio caps bind


def test_portfolio_caps_bind() -> None:
    held = [Holding(instrument_token=9, qty=90, price=500, stop=480, sector="IT", theme="AI",
                    betas={"brent": 1.0})]
    p = pf(positions=held)
    sector = evaluate(req(), p, RiskConfig(max_sector_pct=25.0, max_allocation_pct=50))
    assert sector.sizing is not None and sector.sizing["binding"] == "P02_sector" and sector.approved_qty == 10
    theme = evaluate(req(sector=None), p, RiskConfig(max_theme_pct=24.0, max_allocation_pct=50))
    assert theme.sizing is not None and theme.sizing["binding"] == "P03_theme"
    corr = evaluate(req(sector=None, theme=None, correlations={9: 0.9}), p,
                    RiskConfig(max_correlated_cluster_pct=23.0, max_allocation_pct=50))
    assert corr.sizing is not None and corr.sizing["binding"] == "P04_cluster"
    fac = evaluate(req(sector=None, theme=None, betas={"brent": 2.0}), p,
                   RiskConfig(max_factor_exposure=0.24, max_allocation_pct=50))
    assert fac.sizing is not None and fac.sizing["binding"] == "P05_brent" and fac.approved_qty == 3
    risk = evaluate(req(sector=None, theme=None), p, RiskConfig(max_open_risk_pct=1.0))
    assert risk.sizing is not None and risk.sizing["binding"] == "P08_open_risk" and risk.approved_qty == 6
    gross = evaluate(req(sector=None, theme=None), p, RiskConfig(max_gross_exposure_pct=23.0))
    assert gross.sizing is not None and gross.sizing["binding"] == "P06_gross"
    cash = evaluate(req(sector=None, theme=None), pf(available_cash=1_000), CFG)
    assert cash.sizing is not None and cash.sizing["binding"] == "M03_cash" and cash.approved_qty == 1
    alloc = evaluate(req(stop=499.0, atr=1.0), pf(), CFG)
    assert alloc.sizing is not None and alloc.sizing["binding"] == "T03_allocation" and alloc.approved_qty == 40


def test_regime_multipliers() -> None:
    assert regime_multiplier(CFG, "strong_bullish", "normal") == 1.0
    assert regime_multiplier(CFG, "strong_bullish", "high") == 0.75
    assert regime_multiplier(CFG, "sideways", "low") == 0.5
    assert regime_multiplier(CFG, "weak_bearish", "high") == 0.5
    assert regime_multiplier(CFG, None, "extreme") == 0.0
    d = evaluate(req(regime_volatility="extreme"), pf(), CFG)
    assert not d.approved and not rule(d, "SIZE").passed  # extreme volatility → no new entries


def test_factor_cap_math() -> None:
    assert factor_value_cap(0, 0.0, 100) == math.inf
    assert factor_value_cap(50, 0.5, 100) == 100  # (100 − 50) / 0.5
    assert factor_value_cap(-50, -0.5, 100) == 100  # (100 + −50) / 0.5
    assert factor_value_cap(150, 1.0, 100) == 0  # already over the limit


def test_l03_l04_request_downgrade_to_paper() -> None:
    assert evaluate(req(), pf(month_pnl=-13_000), CFG).downgrade_to_paper
    assert not evaluate(req(), pf(), CFG).downgrade_to_paper


def test_add_with_unrealised_loss_is_averaging_down() -> None:
    held = [Holding(instrument_token=1, qty=10, price=500, unrealized_pnl=-50)]
    d = evaluate(req(action="ADD"), pf(positions=held), CFG)
    assert not d.approved and not rule(d, "L06a").passed
    ok = evaluate(req(action="ADD"), pf(positions=[Holding(instrument_token=1, qty=10, price=500)]), CFG)
    assert rule(ok, "L06a").passed and rule(ok, "P01").passed


# ---------------------------------------------------------------- protective actions are never blocked


def test_exits_bypass_loss_limits_and_kill_switch() -> None:
    held = [Holding(instrument_token=1, qty=40, price=480, stop=470)]
    bad_day = pf(positions=held, day_pnl=-50_000, month_pnl=-50_000, kill_switch_engaged=True, equity_peak=400_000)
    d = evaluate(req(action="SELL_TO_CLOSE_LONG"), bad_day, CFG)
    assert d.approved and d.approved_qty == 40 and not rule(d, "L01").applicable and not rule(d, "K01").applicable
    part = evaluate(req(action="PARTIAL_EXIT", requested_qty=15), bad_day, CFG)
    assert part.approved and part.approved_qty == 15


@pytest.mark.parametrize(("action", "qty", "held", "ok"), [
    ("SELL_TO_CLOSE_LONG", 50, 40, False),  # can't sell more than held
    ("SELL_TO_CLOSE_LONG", None, 0, False),  # nothing to sell
    ("REDUCE", 10, -20, False),  # reduce applies to longs
    ("FULL_EXIT", None, -20, True),  # full exit of a short
    ("BUY_TO_COVER_SHORT", None, -20, True),
    ("BUY_TO_COVER_SHORT", 30, -20, False),
    ("BUY_TO_COVER_SHORT", None, 20, False),
])
def test_exit_consistency(action: str, qty: int | None, held: int, ok: bool) -> None:
    pos = [Holding(instrument_token=1, qty=held, price=500)] if held else []
    d = evaluate(req(action=action, requested_qty=qty), pf(positions=pos), CFG)
    assert d.approved is ok and rule(d, "T13").passed is ok


def test_trail_stop_never_widens() -> None:
    long_pos = [Holding(instrument_token=1, qty=10, price=520, stop=490)]
    assert evaluate(req(action="TRAIL_STOP", new_stop=500), pf(positions=long_pos), CFG).approved
    wider = evaluate(req(action="TRAIL_STOP", new_stop=480), pf(positions=long_pos), CFG)
    assert not wider.approved and not rule(wider, "L06c").passed
    short_pos = [Holding(instrument_token=1, qty=-10, price=480, stop=510)]
    assert evaluate(req(action="TRAIL_STOP", new_stop=500), pf(positions=short_pos), CFG).approved
    assert not evaluate(req(action="TRAIL_STOP", new_stop=520), pf(positions=short_pos), CFG).approved
    no_stop = [Holding(instrument_token=1, qty=10, price=520)]
    assert evaluate(req(action="TRAIL_STOP", new_stop=500), pf(positions=no_stop), CFG).approved
    missing = evaluate(req(action="TRAIL_STOP"), pf(positions=long_pos), CFG)
    assert not missing.approved and not rule(missing, "T13").passed
    assert evaluate(req(action="TRAIL_STOP", new_stop=500), pf(), CFG).approved is False  # no position


def test_hold_is_not_an_order() -> None:
    d = evaluate(req(action="HOLD"), pf(), CFG)
    assert not d.approved and not rule(d, "A00").passed and not rule(d, "SIZE").applicable


# ---------------------------------------------------------------- property tests (sizing invariants)


@settings(max_examples=300, deadline=None)
@given(
    capital=st.floats(min_value=10_000, max_value=1e8),
    risk_pct=st.floats(min_value=0.05, max_value=2.0),
    mult=st.floats(min_value=0, max_value=1),
    entry=st.floats(min_value=1, max_value=50_000),
    stop_frac=st.floats(min_value=0.001, max_value=0.5),
    cost=st.floats(min_value=0, max_value=5),
    lot=st.integers(min_value=1, max_value=500),
    cap_a=st.floats(min_value=-1e5, max_value=1e7),
    cap_q=st.integers(min_value=-5, max_value=10**6),
)
def test_sizing_invariants(capital: float, risk_pct: float, mult: float, entry: float, stop_frac: float, cost: float,
                           lot: int, cap_a: float, cap_q: int) -> None:
    stop = entry * (1 - stop_frac)
    r = size(SizingInput(capital, risk_pct, mult, entry, stop, cost, 0.15, lot, {"a": cap_a}, {"q": cap_q}))
    assert r.qty >= 0 and r.qty % lot == 0
    assert r.qty * r.per_share_risk <= r.risk_amount + 1e-6  # never more risk than configured
    assert r.qty * entry <= max(cap_a, 0) + 1e-6  # never above a value cap
    assert r.qty <= max(cap_q, 0)  # never above a quantity cap
    assert all(b[1] >= a[1] for a, b in zip(r.steps[1:], r.steps, strict=False))  # no step increases qty


@settings(max_examples=150, deadline=None)
@given(
    day=st.floats(min_value=-20_000, max_value=5_000),
    entry=st.floats(min_value=50, max_value=5000),
    stop_frac=st.floats(min_value=0.005, max_value=0.2),
    cash=st.floats(min_value=0, max_value=400_000),
    held=st.integers(min_value=0, max_value=10),
)
def test_engine_invariants(day: float, entry: float, stop_frac: float, cash: float, held: int) -> None:
    e = round(entry / 0.05) * 0.05
    positions = [Holding(instrument_token=100 + i, qty=5, price=100, stop=95) for i in range(held)]
    d = evaluate(req(entry=e, stop=e * (1 - stop_frac), target=e * (1 + 3 * stop_frac), atr=e * stop_frac,
                     circuit_lower=e * 0.8, circuit_upper=e * 1.2),
                 pf(day_pnl=day, available_cash=cash, positions=positions), CFG)
    if not d.approved:
        assert d.approved_qty == 0 and d.reasons
    else:
        assert d.sizing is not None
        assert d.approved_qty * e <= cash + 1e-6
        # the reported per_share_risk is rounded to 4 dp (the engine's own T01 check uses the exact value), so allow
        # qty × 0.00005 of rounding plus 0.005 for the 2-dp risk_amount
        assert d.approved_qty * d.sizing["per_share_risk"] <= (  # type: ignore[operator]
            d.sizing["risk_amount"] + d.approved_qty * 0.00005 + 0.005)  # type: ignore[operator]
        assert next(r for r in d.rules if r.id == "T01").passed
        assert day > -CFG.max_daily_loss_pct / 100 * 200_000
        assert len(positions) < CFG.max_open_positions


# ---------------------------------------------------------------- signing


KEY = signing_key("k" * 40)


def signed(**kw: Any) -> dict[str, Any]:
    r = req(**kw)
    return build_record(r, evaluate(r, pf(), CFG), 1, NOW, 60, KEY)


def test_signature_verifies_and_expires() -> None:
    rec = signed()
    verify(KEY, rec, NOW + timedelta(seconds=59))
    with pytest.raises(InvalidDecision, match="expired"):
        verify(KEY, rec, NOW + timedelta(seconds=60))


@pytest.mark.parametrize("field", ["approved_qty", "request", "expires_at", "risk_config_version"])
def test_tampering_is_detected(field: str) -> None:
    rec = signed()
    rec[field] = {"approved_qty": 10_000, "request": {"x": 1}, "expires_at": "2099-01-01T00:00:00+00:00",
                  "risk_config_version": 99}[field]
    with pytest.raises(InvalidDecision, match="signature"):
        verify(KEY, rec, NOW)


def test_wrong_key_unsigned_and_rejections_refused() -> None:
    rec = signed()
    with pytest.raises(InvalidDecision, match="signature"):
        verify(signing_key("other" * 10), rec, NOW)
    with pytest.raises(InvalidDecision, match="unsigned"):
        verify(KEY, {k: v for k, v in rec.items() if k != "signature"}, NOW)
    with pytest.raises(InvalidDecision, match="rejection"):
        verify(KEY, signed(stop=None), NOW)
    assert signing_key("x", "explicit") == b"explicit"


def test_record_contains_full_rule_trace() -> None:
    rec = signed()
    assert len(rec["rules"]) == len(evaluate(req(), pf(), CFG).rules)
    assert rec["rules"][0] == asdict(evaluate(req(), pf(), CFG).rules[0])


# ---------------------------------------------------------------- live profile (Phase 15)
LIVE_CFG = DEFAULT.model_copy(update={"live_capital_cap_inr": 50_000.0})
LIVE_IDS = ("X01", "X02", "X03", "X04")


def live_req(**kw: Any) -> OrderRequest:
    return req(**{"mode": "ASSISTED", "strategy_state": "LIVE_ELIGIBLE", **kw})


def test_live_entry_sized_on_the_cap_with_the_stricter_risk() -> None:
    d = evaluate(live_req(), pf(), LIVE_CFG)
    assert d.approved, d.reasons
    # 0.25% of min(2,00,000, cap 50,000) = 125 risk; per-share risk 31.35 → 3 shares
    assert d.approved_qty == 3 and not d.downgrade_to_paper
    assert all(rule(d, rid).applicable and rule(d, rid).passed for rid in LIVE_IDS)


def test_paper_marks_live_rules_not_applicable_and_keeps_its_limits() -> None:
    d = evaluate(req(), pf(), LIVE_CFG)
    assert d.approved_qty == 31 and all(not rule(d, rid).applicable for rid in LIVE_IDS)
    exit_d = evaluate(req(action="FULL_EXIT", mode="ASSISTED"),
                      pf(positions=[Holding(instrument_token=1, qty=5, price=500)]), LIVE_CFG)
    assert exit_d.approved and all(not rule(exit_d, rid).applicable for rid in LIVE_IDS)


def test_for_mode_takes_the_stricter_limit() -> None:
    loose = DEFAULT.model_copy(update={"live_risk_per_trade_pct": 1.0, "live_max_open_positions": 20})
    eff = loose.for_mode("ASSISTED")
    assert eff.risk_per_trade_pct == DEFAULT.risk_per_trade_pct and eff.max_open_positions == 8
    assert DEFAULT.for_mode("AUTO").max_daily_loss_pct == 1.0 and DEFAULT.for_mode("PAPER") is DEFAULT


@pytest.mark.parametrize(("rid", "r_kw", "p_kw", "cfg"), [
    ("X01", {}, {}, DEFAULT),  # no cap set → no live entries
    ("X02", {}, {"entries_today": 2}, LIVE_CFG),
    ("X03", {"product": "MIS"}, {}, LIVE_CFG),
    ("X03", {"action": "SELL_TO_OPEN_SHORT", "stop": 530.0}, {}, LIVE_CFG),
    ("X04", {}, {"reconciled": False}, LIVE_CFG),
    ("P01", {}, {"positions": [Holding(instrument_token=100 + i, qty=1, price=10) for i in range(3)]}, LIVE_CFG),
    ("L01", {}, {"day_pnl": -500}, LIVE_CFG),  # 1% of the 50,000 cap
    ("L02", {}, {"week_pnl": -1000}, LIVE_CFG),
    ("L04", {}, {"equity_peak": 210_527}, LIVE_CFG),  # drawdown just over 5%
])
def test_each_live_rule_rejects(rid: str, r_kw: dict[str, Any], p_kw: dict[str, Any], cfg: RiskConfig) -> None:
    d = evaluate(live_req(**r_kw), pf(**p_kw), cfg)
    assert not d.approved and not rule(d, rid).passed


def test_any_live_loss_breach_downgrades_to_paper_but_paper_only_on_monthly_or_drawdown() -> None:
    assert evaluate(live_req(), pf(day_pnl=-500), LIVE_CFG).downgrade_to_paper
    assert not evaluate(req(), pf(day_pnl=-3000), LIVE_CFG).downgrade_to_paper
    assert evaluate(req(), pf(month_pnl=-12000), LIVE_CFG).downgrade_to_paper


# ---------------------------------------------------------------- AUTO (Phase 16)
def auto_req(**kw: Any) -> OrderRequest:
    return live_req(**{"mode": "AUTO", "auto_approved": True, **kw})


def test_auto_entry_needs_pre_approval_and_arming_and_uses_tighter_caps() -> None:
    d = evaluate(auto_req(), pf(auto_armed=True), LIVE_CFG)
    assert d.approved, d.reasons
    assert rule(d, "X05").applicable and rule(d, "X06").applicable
    assert not rule(evaluate(live_req(), pf(), LIVE_CFG), "X05").applicable  # ASSISTED: not applicable
    eff = LIVE_CFG.for_mode("AUTO")
    assert eff.max_open_positions == 2 and eff.live_max_entries_per_day == 1
    assert LIVE_CFG.for_mode("ASSISTED").live_max_entries_per_day == 2


@pytest.mark.parametrize(("rid", "r_kw", "p_kw"), [
    ("X05", {"auto_approved": False}, {"auto_armed": True}),
    ("X06", {}, {"auto_armed": False}),
    ("X02", {}, {"auto_armed": True, "entries_today": 1}),
    ("P01", {}, {"auto_armed": True, "positions": [Holding(instrument_token=100 + i, qty=1, price=10)
                                                   for i in range(2)]}),
])
def test_each_auto_rule_rejects(rid: str, r_kw: dict[str, Any], p_kw: dict[str, Any]) -> None:
    d = evaluate(auto_req(**r_kw), pf(**p_kw), LIVE_CFG)
    assert not d.approved and not rule(d, rid).passed
