# Trend pullback (`trend_pullback`)

Version **1.0.0** · timeframe day · long · initial state **DRAFT**

**Hypothesis.** In a stacked uptrend, a shallow pull-back to the 20-day EMA followed by a strong up-close offers a favourable entry back into the trend.

| Rule | Definition |
|---|---|
| Entry | EMA20 > EMA50 > EMA200; previous bar's low within pullback_atr × ATR of EMA20 and RSI between rsi_lo and rsi_hi; signal bar closes up and above the previous high. |
| Exit | close below EMA50 → exit next open. |
| Initial stop | lowest low of the last 3 bars − stop_buffer_atr × ATR. |
| Target | entry + target_r × risk. |
| Trailing | none |
| Time stop | `time_stop_bars` |
| Liquidity | median traded value ≥ ₹5.0 Cr (20 sessions) |
| Event blackout | no new entry within 3 trading days before results (enforced by the Risk Engine, Phase 6) |
| Minimum sample | 100 trades before validation |

Regime suitability (hypothesis, to be validated): strong_bullish: suited, weak_bullish: neutral, sideways: unsuited, weak_bearish: unsuited, strong_bearish: unsuited

## Parameters

| Name | Default | Allowed range | Meaning |
|---|---|---|---|
| `pullback_atr` | 1 | 0.5 – 2 | max distance of the prior low from EMA20, in ATR |
| `rsi_lo` | 40 | 30 – 50 | RSI floor during the pull-back |
| `rsi_hi` | 55 | 50 – 65 | RSI ceiling during the pull-back |
| `stop_buffer_atr` | 0.5 | 0 – 1.5 | stop below the 3-bar low, in ATR |
| `target_r` | 2.5 | 1 – 5 | profit target in R |
| `time_stop_bars` | 20 | 5 – 60 | exit after this many bars |

## Validation status & version history

| Date | Version | Change | Evidence |
|---|---|---|---|
| 2026-11-27 | 1.0.0 | Created (DRAFT). No backtest yet on real data. | — |

Source: `backend/app/strategies/library.py`. Generated from the code spec; edit the code, then regenerate.
