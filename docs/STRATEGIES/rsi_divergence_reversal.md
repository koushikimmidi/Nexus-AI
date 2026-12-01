# RSI divergence reversal (`rsi_divergence_reversal`)

Version **1.0.0** · timeframe day · long · initial state **DRAFT**

**Hypothesis.** When price makes a lower swing low but RSI makes a higher low (bullish divergence) and price then closes back above the prior bar's high, selling pressure is exhausting and a rebound tends to follow.

| Rule | Definition |
|---|---|
| Entry | Two most recent confirmed swing lows within max_gap bars: price lower low, RSI(14) higher low, second RSI < rsi_max; within trigger_window bars of confirmation the bar closes above the previous high. |
| Exit | none beyond stop/target/time. |
| Initial stop | second swing low − stop_buffer_atr × ATR(14). |
| Target | entry + target_r × risk. |
| Trailing | none |
| Time stop | `time_stop_bars` |
| Liquidity | median traded value ≥ ₹5.0 Cr (20 sessions) |
| Event blackout | no new entry within 3 trading days before results (enforced by the Risk Engine, Phase 6) |
| Minimum sample | 100 trades before validation |

Regime suitability (hypothesis, to be validated): strong_bullish: neutral, weak_bullish: suited, sideways: suited, weak_bearish: neutral, strong_bearish: unsuited

## Parameters

| Name | Default | Allowed range | Meaning |
|---|---|---|---|
| `swing` | 3 | 2 – 6 | bars each side to confirm a swing low |
| `max_gap` | 40 | 10 – 80 | max bars between the two swing lows |
| `rsi_max` | 40 | 25 – 50 | second low's RSI must be below this |
| `trigger_window` | 5 | 1 – 10 | bars after confirmation in which the trigger may fire |
| `stop_buffer_atr` | 0.5 | 0 – 1.5 | stop below the second low, in ATR |
| `target_r` | 2 | 1 – 4 | profit target in R |
| `time_stop_bars` | 15 | 5 – 40 | exit after this many bars |

## Validation status & version history

| Date | Version | Change | Evidence |
|---|---|---|---|
| 2026-11-27 | 1.0.0 | Created (DRAFT). No backtest yet on real data. | — |

Source: `backend/app/strategies/library2.py`. Generated from the code spec; edit the code, then regenerate.
