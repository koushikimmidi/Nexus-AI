# Supertrend continuation (`supertrend_continuation`)

Version **1.0.0** · timeframe day · long · initial state **DRAFT**

**Hypothesis.** A Supertrend flip to up while price is above its 50-day EMA marks the resumption of an uptrend.

| Rule | Definition |
|---|---|
| Entry | Supertrend direction flips from −1 to +1 on the closed bar and close > EMA50. |
| Exit | Supertrend flips back to −1 at a close → exit next open. |
| Initial stop | Supertrend line at signal. |
| Target | none (trend following). |
| Trailing | stop follows the Supertrend line upward. |
| Time stop | `time_stop_bars` |
| Liquidity | median traded value ≥ ₹5.0 Cr (20 sessions) |
| Event blackout | no new entry within 3 trading days before results (enforced by the Risk Engine, Phase 6) |
| Minimum sample | 100 trades before validation |

Regime suitability (hypothesis, to be validated): strong_bullish: suited, weak_bullish: neutral, sideways: unsuited, weak_bearish: unsuited, strong_bearish: unsuited

## Parameters

| Name | Default | Allowed range | Meaning |
|---|---|---|---|
| `period` | 10 | 7 – 20 | Supertrend ATR period |
| `mult` | 3 | 1.5 – 5 | Supertrend ATR multiple |
| `time_stop_bars` | 30 | 5 – 80 | exit after this many bars |

## Validation status & version history

| Date | Version | Change | Evidence |
|---|---|---|---|
| 2026-11-27 | 1.0.0 | Created (DRAFT). No backtest yet on real data. | — |

Source: `backend/app/strategies/library.py`. Generated from the code spec; edit the code, then regenerate.
