# Keltner + RSI mean reversion (`keltner_rsi_mean_reversion`)

Version **1.0.0** · timeframe day · long · initial state **DRAFT**

**Hypothesis.** In a long-term uptrend, a close below the lower Keltner Channel with an oversold RSI is an over-extension that tends to revert toward the channel middle.

| Rule | Definition |
|---|---|
| Entry | close > EMA200; close < lower Keltner Channel (20, ATR10 × kc_mult); RSI(14) ≤ rsi_max. |
| Exit | close ≥ Keltner middle line → exit next open. |
| Initial stop | entry − stop_atr × ATR(14). |
| Target | Keltner middle line at signal. |
| Trailing | none |
| Time stop | `time_stop_bars` |
| Liquidity | median traded value ≥ ₹5.0 Cr (20 sessions) |
| Event blackout | no new entry within 3 trading days before results (enforced by the Risk Engine, Phase 6) |
| Minimum sample | 100 trades before validation |

Regime suitability (hypothesis, to be validated): strong_bullish: neutral, weak_bullish: suited, sideways: suited, weak_bearish: neutral, strong_bearish: unsuited

## Parameters

| Name | Default | Allowed range | Meaning |
|---|---|---|---|
| `rsi_max` | 30 | 15 – 40 | RSI(14) must be at or below this |
| `kc_mult` | 2 | 1 – 3 | Keltner ATR multiple |
| `stop_atr` | 1.5 | 0.75 – 3 | initial stop in ATR(14) |
| `time_stop_bars` | 10 | 3 – 30 | exit after this many bars |

## Validation status & version history

| Date | Version | Change | Evidence |
|---|---|---|---|
| 2026-11-27 | 1.0.0 | Created (DRAFT). No backtest yet on real data. | — |

Source: `backend/app/strategies/library2.py`. Generated from the code spec; edit the code, then regenerate.
