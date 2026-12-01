# EMA 9/15 crossover (`ema_9_15_cross`)

Version **1.0.0** · timeframe day · long · initial state **DRAFT**

**Hypothesis.** Short-term momentum shifts (EMA9 crossing above EMA15) within an established uptrend tend to continue for several sessions.

| Rule | Definition |
|---|---|
| Entry | EMA(fast) crosses above EMA(slow) on the closed bar; close > EMA200; ADX(14) ≥ adx_min. |
| Exit | EMA(fast) crosses back below EMA(slow) at a close → exit next open. |
| Initial stop | entry − stop_atr × ATR(14) at signal. |
| Target | entry + target_r × initial risk. |
| Trailing | none |
| Time stop | `time_stop_bars` |
| Liquidity | median traded value ≥ ₹5.0 Cr (20 sessions) |
| Event blackout | no new entry within 3 trading days before results (enforced by the Risk Engine, Phase 6) |
| Minimum sample | 100 trades before validation |

Regime suitability (hypothesis, to be validated): strong_bullish: suited, weak_bullish: neutral, sideways: unsuited, weak_bearish: unsuited, strong_bearish: unsuited

## Parameters

| Name | Default | Allowed range | Meaning |
|---|---|---|---|
| `fast` | 9 | 5 – 15 | fast EMA length |
| `slow` | 15 | 10 – 30 | slow EMA length |
| `adx_min` | 20 | 10 – 35 | minimum ADX(14) for trend strength |
| `stop_atr` | 2 | 1 – 4 | initial stop distance in ATR(14) |
| `target_r` | 2 | 1 – 5 | profit target in R |
| `time_stop_bars` | 20 | 5 – 60 | exit after this many bars |

## Validation status & version history

| Date | Version | Change | Evidence |
|---|---|---|---|
| 2026-11-27 | 1.0.0 | Created (DRAFT). No backtest yet on real data. | — |

Source: `backend/app/strategies/library.py`. Generated from the code spec; edit the code, then regenerate.
