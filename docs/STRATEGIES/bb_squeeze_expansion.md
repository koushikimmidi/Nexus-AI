# Bollinger squeeze expansion (`bb_squeeze_expansion`)

Version **1.0.0** · timeframe day · long · initial state **DRAFT**

**Hypothesis.** After a volatility squeeze (Bollinger Bands inside Keltner Channels), the first close above the upper band on rising volume starts a directional expansion.

| Rule | Definition |
|---|---|
| Entry | Squeeze on for ≥ min_squeeze_bars ending at the previous bar; this bar closes above the upper Bollinger Band (20, 2) with RVOL ≥ rvol_min and close > EMA50. |
| Exit | close back below the 20-day middle band → exit next open. |
| Initial stop | entry − stop_atr × ATR(14). |
| Target | entry + target_r × risk. |
| Trailing | none |
| Time stop | `time_stop_bars` |
| Liquidity | median traded value ≥ ₹5.0 Cr (20 sessions) |
| Event blackout | no new entry within 3 trading days before results (enforced by the Risk Engine, Phase 6) |
| Minimum sample | 100 trades before validation |

Regime suitability (hypothesis, to be validated): strong_bullish: suited, weak_bullish: suited, sideways: neutral, weak_bearish: unsuited, strong_bearish: unsuited

## Parameters

| Name | Default | Allowed range | Meaning |
|---|---|---|---|
| `min_squeeze_bars` | 5 | 3 – 20 | consecutive squeeze bars before the release |
| `rvol_min` | 1.2 | 1 – 3 | relative volume on the release bar |
| `stop_atr` | 1.5 | 0.75 – 3 | initial stop in ATR(14) |
| `target_r` | 2.5 | 1 – 5 | profit target in R |
| `time_stop_bars` | 20 | 5 – 50 | exit after this many bars |

## Validation status & version history

| Date | Version | Change | Evidence |
|---|---|---|---|
| 2026-11-27 | 1.0.0 | Created (DRAFT). No backtest yet on real data. | — |

Source: `backend/app/strategies/library2.py`. Generated from the code spec; edit the code, then regenerate.
