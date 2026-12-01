"""Risk Engine (spec §24; docs/RISK_RULES.md) — independent, deterministic, final authority. No AI imports.

``evaluate(request, portfolio, config)`` returns a ``Decision`` listing EVERY rule with its value, limit and outcome
(rules that don't apply to the action are listed as not applicable). Entries are sized here; any rule failure rejects.

Design choices
* Protective actions (exits, reductions, tighter stops) are never blocked by loss limits or the kill switch: they reduce
  risk. They are still checked for consistency (you can't sell more than you hold) and order-rate limits.
* Missing market data (spread, circuit band, ATR) fails the rule in live modes. In PAPER mode spread/circuit may be
  unknown (daily data has no order book); the rule passes with a note so paper trading can run on end-of-day data.
* Nothing here ever increases size after losses, averages down, or widens a stop (L06).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from app.risk.config import RiskConfig
from app.risk.sizing import SizingInput, SizingResult, size

ENGINE_VERSION = "risk-1.2"  # 1.1: M06 no market orders; live profile + X01–X04 (Phase 15). 1.2: AUTO X05–X06
Action = Literal["BUY_TO_OPEN_LONG", "ADD", "SELL_TO_OPEN_SHORT", "SELL_TO_CLOSE_LONG", "BUY_TO_COVER_SHORT",
                 "PARTIAL_EXIT", "FULL_EXIT", "REDUCE", "TRAIL_STOP", "HOLD", "AVOID_NEW_ENTRIES"]
ENTRY_ACTIONS = {"BUY_TO_OPEN_LONG", "ADD", "SELL_TO_OPEN_SHORT"}
EXIT_ACTIONS = {"SELL_TO_CLOSE_LONG", "BUY_TO_COVER_SHORT", "PARTIAL_EXIT", "FULL_EXIT", "REDUCE"}
PAPER_STATES = {"OOS_VALIDATED", "PAPER_TRADING", "PAPER_VALIDATED", "LIVE_ELIGIBLE", "LIVE"}
LIVE_STATES = {"LIVE_ELIGIBLE", "LIVE"}


class Holding(BaseModel):
    instrument_token: int
    qty: int  # positive long, negative short
    price: float
    stop: float | None = None
    sector: str | None = None
    theme: str | None = None
    product: Literal["CNC", "MIS"] = "CNC"
    unrealized_pnl: float = 0.0
    betas: dict[str, float] = {}


class PortfolioState(BaseModel):
    capital: float = Field(gt=0)  # current equity
    available_cash: float  # settled cash (T+1: unsettled sale proceeds excluded — M03)
    equity_peak: float = Field(gt=0)
    day_pnl: float = 0.0
    week_pnl: float = 0.0
    month_pnl: float = 0.0
    positions: list[Holding] = []
    consecutive_losses: dict[str, int] = {}  # strategy id → current losing streak
    orders_last_second: int = 0
    orders_last_minute: int = 0
    orders_today: int = 0
    kill_switch_engaged: bool = False
    entries_today: int = 0  # live entries submitted today (X02)
    reconciled: bool = True  # last broker reconciliation clean and recent (X04; live only)
    auto_armed: bool = False  # you armed AUTO for today (X06; AUTO only)


class OrderRequest(BaseModel):
    instrument_token: int
    symbol: str
    action: Action
    mode: Literal["PAPER", "ASSISTED", "AUTO"] = "PAPER"
    product: Literal["CNC", "MIS"] = "CNC"
    order_type: Literal["LIMIT", "MARKET", "SL", "SL-M"] = "LIMIT"
    auto_approved: bool = False  # strategy pre-approved by you for AUTO (X05; AUTO only)
    market_protection: float = 0.0  # kept for stored-decision compatibility; MARKET is rejected by M06 regardless
    strategy_id: str | None = None
    strategy_state: str | None = None
    entry: float = Field(gt=0)
    stop: float | None = None
    target: float | None = None
    entry_zone: tuple[float, float] | None = None
    requested_qty: int | None = Field(None, ge=1)
    new_stop: float | None = None  # TRAIL_STOP only
    atr: float | None = None
    spread_pct: float | None = None
    median_volume_20: float | None = None
    median_traded_value_20: float | None = None
    circuit_lower: float | None = None
    circuit_upper: float | None = None
    lot_size: int = 1
    tick_size: float = 0.05
    est_cost_per_share: float = 0.0
    sector: str | None = None
    theme: str | None = None
    betas: dict[str, float] = {}
    correlations: dict[int, float] = {}  # held token → 60-day correlation with this instrument
    regime_trend: str | None = None
    regime_volatility: str | None = None
    macro_event_today: bool = False
    expiry_day: bool = False
    days_to_results: int | None = None
    event_trade_validated: bool = False
    surveillance_flags: list[str] = []
    fo_ban: bool = False
    fo_related: bool = False
    signal_age_bars: int = 0
    data_fresh: bool = True
    market_open: bool = True
    pre_open_allowed: bool = False


@dataclass
class RuleResult:
    id: str
    name: str
    passed: bool
    applicable: bool = True
    value: float | str | None = None
    limit: float | str | None = None
    note: str = ""


@dataclass
class Decision:
    approved: bool
    approved_qty: int
    rules: list[RuleResult]
    sizing: dict[str, object] | None
    multiplier: float
    downgrade_to_paper: bool = False
    reasons: list[str] = field(default_factory=list)
    engine_version: str = ENGINE_VERSION


class _Rules:
    def __init__(self) -> None:
        self.items: list[RuleResult] = []

    def add(self, rid: str, name: str, passed: bool, value: float | str | None = None,
            limit: float | str | None = None, note: str = "") -> None:
        self.items.append(RuleResult(rid, name, passed, True, value, limit, note))

    def na(self, rid: str, name: str, note: str = "not applicable to this action") -> None:
        self.items.append(RuleResult(rid, name, True, False, None, None, note))


def regime_multiplier(cfg: RiskConfig, trend: str | None, vol: str | None) -> float:
    m = cfg.regime_multipliers
    if vol == "extreme":
        return m.extreme_volatility
    out = m.normal
    if trend == "sideways":
        out = min(out, m.sideways)
    if trend in ("weak_bearish", "strong_bearish"):
        out = min(out, m.bearish)
    if vol == "high":
        out = min(out, m.high_volatility)
    return out


def factor_value_cap(current_exposure: float, beta: float, limit: float) -> float:
    """Max extra rupee value with factor beta ``beta`` keeping |current + value·beta| ≤ limit."""
    if beta == 0:
        return math.inf
    room = (limit - current_exposure) / beta if beta > 0 else (limit + current_exposure) / -beta
    return max(room, 0.0)


def val(p: Holding) -> float:
    return abs(p.qty) * p.price


def _unknown_ok(req: OrderRequest) -> bool:
    return req.mode == "PAPER"


LIVE_ONLY_RULES = (("X01", "Live capital cap set"), ("X02", "Live entries per day"),
                   ("X03", "Live: delivery longs only"), ("X04", "Broker state reconciled"))
AUTO_ONLY_RULES = (("X05", "AUTO: strategy pre-approved by you"), ("X06", "AUTO: armed by you today"))


def evaluate(req: OrderRequest, pf: PortfolioState, cfg: RiskConfig) -> Decision:
    live = req.mode in ("ASSISTED", "AUTO")
    cfg = cfg.for_mode(req.mode)
    r = _Rules()
    holding = next((p for p in pf.positions if p.instrument_token == req.instrument_token), None)
    held_qty = holding.qty if holding else 0
    is_entry = req.action in ENTRY_ACTIONS
    is_exit = req.action in EXIT_ACTIONS

    # ---- always-on order mechanics
    if req.action in ("HOLD", "AVOID_NEW_ENTRIES"):
        r.add("A00", "Order required", False, req.action, "an order action", "HOLD/AVOID_NEW_ENTRIES are not orders")
    r.add("M02", "Market session", req.market_open or req.pre_open_allowed, "open" if req.market_open else "closed",
          "open (or pre-open by strategy rule)")
    r.add("M04a", "Orders per second", pf.orders_last_second < cfg.max_orders_per_second, pf.orders_last_second,
          cfg.max_orders_per_second)
    r.add("M04b", "Orders per minute", pf.orders_last_minute < cfg.max_orders_per_minute, pf.orders_last_minute,
          cfg.max_orders_per_minute)
    r.add("M04c", "Orders per day", pf.orders_today < cfg.max_orders_per_day, pf.orders_today, cfg.max_orders_per_day)
    # NSE/MSD/67753 ¶8.1.1.12 (NSE retail-algo FAQ Q11): algo orders may not be market orders. SL-M becomes a market
    # order when triggered, so only LIMIT and SL (stop-limit) are allowed, in every mode (paper mirrors live).
    r.add("M06", "No market orders (NSE algo rule)", req.order_type in ("LIMIT", "SL"), req.order_type,
          "LIMIT or SL (stop-limit)")

    # ---- consistency (T13) — applies to every action
    t13_ok, t13_note = True, ""
    if req.action == "SELL_TO_OPEN_SHORT" and not (req.mode == "PAPER" and req.product == "MIS"):
        t13_ok, t13_note = False, "short selling is allowed only intraday (MIS) in PAPER mode"
    elif req.action == "ADD" and held_qty <= 0:
        t13_ok, t13_note = False, "ADD requires an existing long position"
    elif req.action in ("SELL_TO_CLOSE_LONG", "PARTIAL_EXIT", "REDUCE", "FULL_EXIT"):
        want = req.requested_qty or held_qty
        if req.action == "FULL_EXIT" and held_qty < 0:
            want = -held_qty
        t13_ok = held_qty != 0 and want <= abs(held_qty) and (held_qty > 0 or req.action == "FULL_EXIT")
        t13_note = "" if t13_ok else f"position {held_qty}, requested {want}: an exit can't exceed (or open) a position"
    elif req.action == "BUY_TO_COVER_SHORT":
        want = req.requested_qty or -held_qty
        t13_ok = held_qty < 0 and want <= -held_qty
        t13_note = "" if t13_ok else "cover requires an existing short of at least the requested size"
    elif req.action == "TRAIL_STOP":
        t13_ok = holding is not None and req.new_stop is not None
        t13_note = "" if t13_ok else "TRAIL_STOP needs a position and a new stop"
    r.add("T13", "Action consistent with position", t13_ok, held_qty, req.action, t13_note)

    if req.action == "TRAIL_STOP" and holding is not None and req.new_stop is not None:
        old = holding.stop
        tighter = old is None or (req.new_stop >= old if held_qty > 0 else req.new_stop <= old)
        r.add("L06c", "Stop never widened", tighter, req.new_stop, old if old is not None else "none")
    else:
        r.na("L06c", "Stop never widened")

    if not is_entry:
        for rid, name in (("K01", "Kill switch"), ("T01", "Risk per trade"), ("T04", "Reward:risk after costs"),
                          ("T05", "Stop validity"), ("T06", "Spread"), ("T08", "Minimum liquidity"),
                          ("T09", "Entry zone & circuit headroom"), ("T10", "Tick/lot conformity"),
                          ("T11", "Signal & data freshness"), ("T12", "Strategy state permits mode"),
                          ("P01", "Max open positions"), ("L01", "Daily loss limit"), ("L02", "Weekly loss limit"),
                          ("L03", "Monthly loss limit"), ("L04", "Drawdown limit"), ("L05", "Consecutive losses"),
                          ("L06a", "No averaging down"), ("E01", "Results blackout"), ("E04", "Surveillance lists"),
                          ("E05", "F&O ban"), ("SIZE", "Position size > 0"), *LIVE_ONLY_RULES,
                          *AUTO_ONLY_RULES):
            r.na(rid, name, "protective/non-entry action" if is_exit or req.action == "TRAIL_STOP" else "not an entry")
        failed = [x for x in r.items if not x.passed]
        qty = 0
        if not failed and is_exit:
            qty = req.requested_qty or abs(held_qty)
        return Decision(not failed, qty, r.items, None, 1.0, False, [f"{x.id}: {x.note or x.name}" for x in failed])

    # ---- entries only
    r.add("K01", "Kill switch", not pf.kill_switch_engaged, "engaged" if pf.kill_switch_engaged else "armed",
          "armed")
    allowed = LIVE_STATES if req.mode in ("ASSISTED", "AUTO") else PAPER_STATES
    r.add("T12", "Strategy state permits mode", req.strategy_state in allowed, req.strategy_state or "none",
          "/".join(sorted(allowed)), f"{req.mode} mode")
    r.add("T11", "Signal & data freshness", req.data_fresh and req.signal_age_bars <= cfg.max_signal_age_bars,
          f"age {req.signal_age_bars} bars, data {'fresh' if req.data_fresh else 'STALE'}",
          f"≤ {cfg.max_signal_age_bars} bars, fresh")
    r.add("E04", "Surveillance lists", not req.surveillance_flags, ",".join(req.surveillance_flags) or "none", "none")
    r.add("E05", "F&O ban", not (req.fo_ban and req.fo_related), "banned" if req.fo_ban else "not banned",
          "not banned (F&O-related trades)")
    in_blackout = (req.days_to_results is not None and req.days_to_results <= cfg.results_blackout_days
                   and not req.event_trade_validated)
    r.add("E01", "Results blackout", not in_blackout,
          "unknown" if req.days_to_results is None else req.days_to_results, f"> {cfg.results_blackout_days} days",
          "results date unknown" if req.days_to_results is None else "")

    # live-only rules (Phase 15)
    if live:
        cap_set = cfg.live_capital_cap_inr is not None
        r.add("X01", "Live capital cap set", cap_set, cfg.live_capital_cap_inr if cap_set else "not set",
              "set by you in Settings", "" if cap_set else "set the live capital cap before any live entry")
        r.add("X02", "Live entries per day", pf.entries_today < cfg.live_max_entries_per_day, pf.entries_today,
              cfg.live_max_entries_per_day)
        cnc_long = req.product == "CNC" and req.action != "SELL_TO_OPEN_SHORT"
        r.add("X03", "Live: delivery longs only", cnc_long, f"{req.product} {req.action}", "CNC long")
        r.add("X04", "Broker state reconciled", pf.reconciled, "clean" if pf.reconciled else "UNRESOLVED",
              "clean", "" if pf.reconciled else "unresolved reconciliation issues block new live entries")
    else:
        for rid, name in LIVE_ONLY_RULES:
            r.na(rid, name, "live modes only")
    if req.mode == "AUTO":  # Phase 16: automatic entries only for strategies you pre-approved, on days you armed AUTO
        r.add("X05", "AUTO: strategy pre-approved by you", req.auto_approved,
              "pre-approved" if req.auto_approved else "not pre-approved", "pre-approved")
        r.add("X06", "AUTO: armed by you today", pf.auto_armed, "armed" if pf.auto_armed else "not armed", "armed")
    else:
        for rid, name in AUTO_ONLY_RULES:
            r.na(rid, name, "AUTO mode only")

    # loss limits
    cap = min(pf.capital, cfg.live_capital_cap_inr) if live and cfg.live_capital_cap_inr else pf.capital
    day, week, month = (100 * pf.day_pnl / cap, 100 * pf.week_pnl / cap, 100 * pf.month_pnl / cap)
    dd = 100 * (1 - pf.capital / pf.equity_peak) if pf.equity_peak > 0 else 0.0
    r.add("L01", "Daily loss limit", day > -cfg.max_daily_loss_pct, round(day, 3), -cfg.max_daily_loss_pct)
    r.add("L02", "Weekly loss limit", week > -cfg.max_weekly_loss_pct, round(week, 3), -cfg.max_weekly_loss_pct)
    l03 = month > -cfg.max_monthly_loss_pct
    l04 = dd < cfg.max_drawdown_pct
    r.add("L03", "Monthly loss limit", l03, round(month, 3), -cfg.max_monthly_loss_pct)
    r.add("L04", "Drawdown limit", l04, round(dd, 3), cfg.max_drawdown_pct)
    streak = pf.consecutive_losses.get(req.strategy_id or "", 0)
    r.add("L05", "Consecutive losses", streak < cfg.max_consecutive_losses, streak, cfg.max_consecutive_losses)
    averaging_down = req.action == "ADD" and holding is not None and holding.unrealized_pnl < 0
    r.add("L06a", "No averaging down", not averaging_down, holding.unrealized_pnl if holding else 0, "≥ 0 to ADD")
    r.add("P01", "Max open positions", holding is not None or len(pf.positions) < cfg.max_open_positions,
          len(pf.positions), cfg.max_open_positions)

    # stop & market data
    long = req.action != "SELL_TO_OPEN_SHORT"
    stop = req.stop
    dist = abs(req.entry - stop) if stop is not None else 0.0
    side_ok = stop is not None and stop > 0 and ((stop < req.entry) if long else (stop > req.entry))
    atr_ok = req.atr is not None and req.atr > 0 and dist >= cfg.min_stop_atr * req.atr
    r.add("T05", "Stop validity", side_ok and atr_ok, None if stop is None else round(dist, 4),
          f"correct side, ≥ {cfg.min_stop_atr}×ATR" + ("" if req.atr else " (ATR missing)"))
    if req.spread_pct is None:
        r.add("T06", "Spread", _unknown_ok(req), "unknown", cfg.max_spread_pct,
              "unknown spread accepted in PAPER only" if _unknown_ok(req) else "spread required in live modes")
    else:
        r.add("T06", "Spread", req.spread_pct <= cfg.max_spread_pct, req.spread_pct, cfg.max_spread_pct)
    mtv_cr = None if req.median_traded_value_20 is None else req.median_traded_value_20 / 1e7
    r.add("T08", "Minimum liquidity", mtv_cr is not None and mtv_cr >= cfg.min_median_traded_value_cr,
          "unknown" if mtv_cr is None else round(mtv_cr, 2), cfg.min_median_traded_value_cr, "₹ Cr, 20-day median")
    zone_ok = req.entry_zone is None or req.entry_zone[0] <= req.entry <= req.entry_zone[1]
    if req.circuit_lower is None or req.circuit_upper is None:
        circ_ok, circ_val = _unknown_ok(req), "unknown band"
    else:
        head = min(req.circuit_upper / req.entry - 1, 1 - req.circuit_lower / req.entry) * 100
        circ_ok, circ_val = head >= cfg.min_circuit_headroom_pct, f"{head:.2f}%"
    r.add("T09", "Entry zone & circuit headroom", zone_ok and circ_ok, circ_val,
          f"in zone, ≥ {cfg.min_circuit_headroom_pct}% headroom", "" if zone_ok else "entry outside the signal's zone")
    tick_ok = req.tick_size > 0 and abs(req.entry / req.tick_size - round(req.entry / req.tick_size)) < 1e-6

    # reward:risk
    if req.target is None:
        r.na("T04", "Reward:risk after costs", "no fixed target (trend-following); T04 not applicable")
    else:
        reward = abs(req.target - req.entry) - 2 * req.est_cost_per_share
        risk = dist + 2 * req.est_cost_per_share
        rr = reward / risk if risk > 0 else 0.0
        r.add("T04", "Reward:risk after costs", rr >= cfg.min_reward_risk, round(rr, 3), cfg.min_reward_risk)

    # ---- sizing with every cap (T01, T03, T07, P02–P08, M03)
    mult = regime_multiplier(cfg, req.regime_trend, req.regime_volatility)
    if req.macro_event_today:
        mult *= cfg.macro_event_risk_multiplier
    if req.expiry_day and req.product == "MIS":
        mult *= cfg.expiry_day_intraday_multiplier
    gross = sum(val(p) for p in pf.positions)
    open_risk = sum(abs(p.qty) * abs(p.price - p.stop) for p in pf.positions if p.stop is not None)
    sector_used = sum(val(p) for p in pf.positions if req.sector and p.sector == req.sector)
    theme_used = sum(val(p) for p in pf.positions if req.theme and p.theme == req.theme)
    corr_used = sum(val(p) for p in pf.positions if req.correlations.get(p.instrument_token, 0.0)
                    > cfg.correlation_threshold)
    value_caps: dict[str, float] = {
        "T03_allocation": cap * cfg.max_allocation_pct / 100 - (val(holding) if holding else 0.0),
        "M03_cash": pf.available_cash - req.entry * req.est_cost_per_share,
        "P06_gross": cap * cfg.max_gross_exposure_pct / 100 - gross,
    }
    if req.sector:
        value_caps["P02_sector"] = cap * cfg.max_sector_pct / 100 - sector_used
    if req.theme:
        value_caps["P03_theme"] = cap * cfg.max_theme_pct / 100 - theme_used
    if any(c > cfg.correlation_threshold for c in req.correlations.values()):
        value_caps["P04_cluster"] = cap * cfg.max_correlated_cluster_pct / 100 - corr_used
    for factor, beta in sorted(req.betas.items()):
        exposure = sum(val(p) * p.betas.get(factor, 0.0) * (1 if p.qty > 0 else -1) for p in pf.positions)
        signed_beta = beta if long else -beta
        value_caps[f"P05_{factor}"] = factor_value_cap(exposure, signed_beta, cfg.max_factor_exposure * cap)
    qty_caps: dict[str, int] = {}
    if req.median_volume_20 is not None:
        qty_caps["T07_liquidity"] = math.floor(req.median_volume_20 * cfg.liquidity_pct_of_median_volume / 100)
    else:
        qty_caps["T07_liquidity"] = 0
    if dist > 0:
        qty_caps["P08_open_risk"] = math.floor(max(cap * cfg.max_open_risk_pct / 100 - open_risk, 0.0) / dist)
    sized: SizingResult = size(SizingInput(cap, cfg.risk_per_trade_pct, mult, req.entry, stop if stop else req.entry,
                                           req.est_cost_per_share, cfg.slippage_allowance_pct, req.lot_size,
                                           {k: v for k, v in value_caps.items() if v != math.inf}, qty_caps))
    qty = sized.qty if (side_ok and dist > 0) else 0
    if req.requested_qty is not None:
        qty = min(qty, req.requested_qty)
    r.add("T01", "Risk per trade", qty * sized.per_share_risk <= sized.risk_amount + 1e-9,
          round(qty * sized.per_share_risk, 2), round(sized.risk_amount, 2), f"regime/event multiplier {mult}")
    r.add("T10", "Tick/lot conformity", tick_ok and qty % max(req.lot_size, 1) == 0, f"price {req.entry}, qty {qty}",
          f"tick {req.tick_size}, lot {req.lot_size}")
    r.add("SIZE", "Position size > 0", qty > 0, qty, "> 0",
          f"binding constraint: {sized.binding}" if qty == 0 else f"bound by {sized.binding}")
    failed = [x for x in r.items if not x.passed]
    approved = not failed
    return Decision(
        approved, qty if approved else 0, r.items,
        {"risk_amount": round(sized.risk_amount, 2), "per_share_risk": round(sized.per_share_risk, 4),
         "uncapped_qty": sized.uncapped_qty, "binding": sized.binding, "steps": sized.steps,
         "caps": {k: (round(v, 2) if v != math.inf else None) for k, v in value_caps.items()}, "qty_caps": qty_caps},
        mult, downgrade_to_paper=not (l03 and l04) or (live and not all(
            x.passed for x in r.items if x.id in ("L01", "L02", "L03", "L04"))),
        reasons=[f"{x.id}: {x.note or x.name} (value {x.value}, limit {x.limit})" for x in failed],
    )
