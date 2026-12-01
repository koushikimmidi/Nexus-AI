# Volume breakout (`volume_breakout`)

Version **1.0.0** · timeframe day · long · initial state **DRAFT**

**Hypothesis.** A close above the prior N-day high on unusually high volume, closing near the day's high, signals demand that tends to follow through.

| Rule | Definition |
|---|---|
| Entry | close > highest high of the previous `lookback` bars; RVOL ≥ rvol_min; close in top of range. |
| Exit | none beyond stop/target/time. |
| Initial stop | entry − stop_atr × ATR(14). |
| Target | entry + target_r × initial risk. |
| Trailing | after +1R: max(stop, highest close − trail_atr × ATR). |
| Time stop | `time_stop_bars` |
| Liquidity | median traded value ≥ ₹5.0 Cr (20 sessions) |
| Event blackout | no new entry within 3 trading days before results (enforced by the Risk Engine, Phase 6) |
| Minimum sample | 100 trades before validation |

Regime suitability (hypothesis, to be validated): strong_bullish: suited, weak_bullish: suited, sideways: neutral, weak_bearish: unsuited, strong_bearish: unsuited

## Parameters

| Name | Default | Allowed range | Meaning |
|---|---|---|---|
| `lookback` | 20 | 10 – 60 | breakout lookback (prior highs) |
| `rvol_min` | 1.5 | 1.2 – 4 | minimum relative volume vs prior 20 sessions |
| `close_pos_min` | 0.7 | 0.5 – 1 | close position within the day's range (0..1) |
| `stop_atr` | 1.5 | 0.75 – 3 | initial stop in ATR(14) |
| `target_r` | 3 | 1.5 – 6 | profit target in R |
| `trail_atr` | 3 | 1.5 – 5 | chandelier trail in ATR from the highest close, after +1R |
| `time_stop_bars` | 15 | 5 – 40 | exit after this many bars |

## Validation status & version history

| Date | Version | Change | Evidence |
|---|---|---|---|
| 2026-11-27 | 1.0.0 | Created (DRAFT). No backtest yet on real data. | — |

Source: `backend/app/strategies/library.py`. Generated from the code spec; edit the code, then regenerate.
