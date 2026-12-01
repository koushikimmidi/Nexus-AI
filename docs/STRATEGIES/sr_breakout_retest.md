# Resistance breakout with retest (`sr_breakout_retest`)

Version **1.0.0** · timeframe day · long · initial state **DRAFT**

**Hypothesis.** A confirmed swing-high resistance that is broken on a close and then retested from above (old resistance acting as support) offers a lower-risk continuation entry than the breakout itself.

| Rule | Definition |
|---|---|
| Entry | Most recent confirmed swing high L; a close above L happened within the last retest_window bars; this bar's low comes within tolerance_atr × ATR of L without closing below it, and closes up. |
| Exit | close below L − stop buffer is the stop; no other rule. |
| Initial stop | L − stop_buffer_atr × ATR(14). |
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
| `swing` | 5 | 3 – 8 | bars each side to confirm a swing high |
| `retest_window` | 10 | 3 – 20 | bars after the breakout in which the retest may happen |
| `tolerance_atr` | 0.5 | 0.2 – 1.5 | retest low must come within this many ATR of the level |
| `stop_buffer_atr` | 0.5 | 0.2 – 1.5 | stop below the level, in ATR |
| `target_r` | 2.5 | 1 – 5 | profit target in R |
| `time_stop_bars` | 25 | 5 – 60 | exit after this many bars |

## Validation status & version history

| Date | Version | Change | Evidence |
|---|---|---|---|
| 2026-11-27 | 1.0.0 | Created (DRAFT). No backtest yet on real data. | — |

Source: `backend/app/strategies/library2.py`. Generated from the code spec; edit the code, then regenerate.
