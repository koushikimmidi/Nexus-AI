# Risk Rule Catalogue (risk_config v0 — proposed defaults)

Every rule is evaluated for every order request; the `RiskDecision` stores `{rule_id, value, limit, pass}` for **all** of them, not just the first failure. Defaults change only through the Settings screen (authenticated, confirmed, versioned in `risk_configs`, audited). Agents cannot write to risk config (no code path exists).

Test approach legend: **U** unit (boundary values: limit−ε, limit, limit+ε) · **P** property-based (Hypothesis) · **S** scenario/integration · **B** backtest replay.

## 1. Per-trade
| ID | Rule | Default | Rationale | Test |
|---|---|---|---|---|
| T01 | Risk per trade ≤ capital × pct × regime multiplier | 0.5% | Survive long losing streaks (20 losses ≈ −10%) | U, P |
| T02 | Regime multiplier | Strong/Weak Bull normal-vol 1.0 · High vol 0.75 · Sideways 0.5 · Bearish 0.5 (long) · Extreme vol 0 (no new entries) | Smaller bets in hostile regimes | U |
| T03 | Max allocation per stock | 10% of capital | Concentration | U, P |
| T04 | Min reward:risk to T1 after costs | 1.5 | Costs eat thin edges | U |
| T05 | Stop must exist, be on the correct side, and ≥ 0.5×ATR14 away | — | No zero/inverted/too-tight stops | U, P |
| T06 | Max spread (bid-ask) | 0.3% of price | Execution cost | U |
| T07 | Liquidity cap: qty ≤ 1% of 20-day median volume | 1% | Avoid moving the market / trapped exits | U, P |
| T08 | Min median traded value 20d | ₹5 Cr | Exit-ability | U |
| T09 | Entry price within signal's entry zone and within circuit band with ≥ 2% headroom | — | No chasing; circuit traps | U |
| T10 | Lot size / tick size conformity | instrument master | Broker rejects otherwise | U |
| T11 | Signal freshness ≤ 1 bar of its timeframe; data freshness gate passed | — | Stale-data protection | U, S |
| T12 | Strategy state permits mode (live needs LIVE_ELIGIBLE/LIVE) | — | Validation gates | U |
| T13 | Action-type consistency (SELL_TO_CLOSE needs existing long ≥ qty; no SELL_TO_OPEN_SHORT in live) | — | Never confuse exit with short | U, P |

## 2. Portfolio
| ID | Rule | Default | Rationale | Test |
|---|---|---|---|---|
| P01 | Max open positions | 8 | Monitoring capacity, diversification | U |
| P02 | Max sector exposure | 25% of capital | Sector shocks | U, P |
| P03 | Max theme exposure | 30% | Narrative crowding | U |
| P04 | Correlation cluster: Σ exposure of positions with 60d ρ > 0.7 | 30% | Hidden concentration | U, S |
| P05 | Single macro-factor exposure: Σ (position value × β_factor) / capital, per factor (crude, USDINR, US10Y, Nasdaq, VIX) | |·| ≤ 0.25 | Factor concentration (§24) | U, S |
| P06 | Gross exposure | 100% (no leverage) | Cash equity, no margin | U, P |
| P07 | Overnight exposure (MIS must be zero after square-off) | 100% CNC; MIS 0 | Gap risk | S |
| P08 | Total open risk (Σ distance-to-stop × qty) | 3% of capital | Worst case if all stops hit | U, P |

## 3. Loss limits & cooldowns
| ID | Rule | Default | Action | Test |
|---|---|---|---|---|
| L01 | Daily realised + unrealised loss | 1.5% | Block new entries for the day | U, S |
| L02 | Weekly loss | 3% | Block new entries until next week; alert | U |
| L03 | Monthly loss | 6% | Downgrade to PAPER; require your re-activation | U |
| L04 | Drawdown from equity peak | 10% | Downgrade to PAPER; strategy review | U, B |
| L05 | Consecutive losses (per strategy) | 5 | Strategy cooldown 5 sessions; flag DEGRADED review | U |
| L06 | No size increase after losses; no averaging down; no stop widening | always | Spec §24 "never" list | P |

## 4. Event rules
| ID | Rule | Default | Test |
|---|---|---|---|
| E01 | Results blackout: no new swing entry within 3 trading days before results | 3 d | U |
| E02 | Macro events (RBI MPC, Budget, FOMC, US CPI): new-position risk × 0.5 on the day, max 50% gross overnight before Budget | — | U |
| E03 | F&O expiry day: intraday paper strategies risk × 0.5 | — | U |
| E04 | Surveillance: ASM/GSM/ESM/T2T/suspended → reject | — | U |
| E05 | F&O ban → reject F&O-derived trades | — | U |

## 5. Market rules (verify values from official sources before Phase 10)
| ID | Rule | Default | Test |
|---|---|---|---|
| M01 | MIS square-off: NEXUS exits intraday positions at 15:10 IST (before broker auto square-off ~15:20 — **verify**) | 15:10 | S |
| M02 | No orders outside session; pre-open orders only by explicit strategy rule | — | U |
| M03 | T+1 settlement: sold CNC proceeds not counted as available cash until settled (paper and live) | — | U |
| M04 | Order rate cap ≤ 5 orders/s and ≤ 200 orders/min, ≤ 1,000 orders/day (half of broker limits; below SEBI 10 OPS threshold) | — | P, S |
| M05 | Max 10 modifications per order (broker allows 25) | 10 | U |
| M06 | No market orders: only LIMIT and SL (stop-limit). MARKET (even with market protection) and SL-M are rejected in every mode (decided 2026-12-01; NSE/MSD/67753 ¶8.1.1.12, NSE retail-algo FAQ Q11) | — | U, P |

## 5a. Live profile and live-only rules (Phase 15, your decision 2026-12-01)
In ASSISTED/AUTO the stricter of the general limit and the `live_*` limit applies (`RiskConfig.for_mode`):
`live_risk_per_trade_pct` 0.25 (T01), `live_max_open_positions` 3 (P01), `live_max_daily_loss_pct` 1.0 (L01),
`live_max_weekly_loss_pct` 2.0 (L02), `live_max_drawdown_pct` 5.0 (L04). Sizing and loss limits use the live capital
cap (NEXUS's live slice), and any live loss breach sets downgrade-to-paper (the live guard switches the mode).

| ID | Rule | Default | Source |
|---|---|---|---|
| X01 | Live capital cap set (`live_capital_cap_inr`; no default) | — | U |
| X02 | Live entries per day < `live_max_entries_per_day` | 2 | U |
| X03 | Live: delivery (CNC) longs only | — | U, spec §4 |
| X04 | Last broker reconciliation clean and ≤ 15 min old | — | spec §28/§29 |

Not applicable in PAPER and for exits (exits are never blocked).

AUTO (Phase 16, your decision 2026-12-01): automatic decisions additionally use `auto_max_entries_per_day` 1 (X02) and
`auto_max_open_positions` 2 (P01), and two AUTO-only rules:

| ID | Rule | Default | Source |
|---|---|---|---|
| X05 | Strategy pre-approved by you for AUTO | — | U, spec §3 |
| X06 | AUTO armed by you today | — | U |

## 6. Charges model (config, versioned; verify on Zerodha's charges page before Phase 10)
Implemented in `backend/app/risk/charges.py`; values in `config/charges/zerodha_2026-11-27.yaml` (verified against https://zerodha.com/charges on 2026-11-27): delivery brokerage ₹0, STT 0.1% both sides, NSE txn 0.00307%, SEBI ₹10/Cr, IPFT ₹0.01/Cr, stamp 0.015% buy, GST 18% on (brokerage+SEBI+txn+IPFT), DP ₹15.34 per scrip per sell day; intraday brokerage min(0.03%, ₹20)/order, STT 0.025% sell, stamp 0.003% buy. Unit-tested against hand-computed cases; a cross-check against Zerodha's brokerage calculator remains on the TODO list.

## 7. Sizing (deterministic)
```
risk_amount     = capital × T01_pct × T02_multiplier
per_share_risk  = |entry − stop| + est_costs_per_share(entry, stop, qty_guess) + slippage_allowance
qty             = floor(risk_amount / per_share_risk)
qty             = min(qty, T03 cap / entry, T07 cap, available_funds / entry, P02/P03/P04/P05 headroom / entry)
qty             = round down to lot size; if qty == 0 → reject("SIZE_ZERO")
```
Property tests: for random (capital, entry, stop, limits): `qty×per_share_risk ≤ risk_amount`; `qty×entry ≤ every cap`; qty is never increased by any later step.

## 8. Kill switch
Triggers: dashboard, Telegram `/kill` from your chat ID, CLI, automatic on L03/L04, reconciliation mismatch on a live position, or broker 403 during live mode.
Policy (default): cancel all open orders → block new orders → **keep** positions with broker-side stops (option: flatten all — configurable). Re-arm: dashboard + TOTP, audited.
