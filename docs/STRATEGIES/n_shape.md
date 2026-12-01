# N-shape price action (`n_shape`)

Version **1.0.0** · timeframe day · long · initial state **DRAFT**

**Hypothesis.** An impulse up (swing low → swing high), a corrective pull-back that holds above the impulse origin (higher low), then a close above the impulse high completes an 'N' and continues the move.

| Rule | Definition |
|---|---|
| Entry | Last three confirmed swings form low A < high B > low C with C > A, impulse B − A ≥ min_impulse_atr × ATR, retrace (B − C)/(B − A) ≤ max_retrace; this bar is the first close above B since C. |
| Exit | none beyond stop/target/time. |
| Initial stop | C − stop_buffer_atr × ATR(14). |
| Target | close + target_mult × (B − A). |
| Trailing | none |
| Time stop | `time_stop_bars` |
| Liquidity | median traded value ≥ ₹5.0 Cr (20 sessions) |
| Event blackout | no new entry within 3 trading days before results (enforced by the Risk Engine, Phase 6) |
| Minimum sample | 100 trades before validation |

Regime suitability (hypothesis, to be validated): strong_bullish: suited, weak_bullish: neutral, sideways: unsuited, weak_bearish: unsuited, strong_bearish: unsuited

## Parameters

| Name | Default | Allowed range | Meaning |
|---|---|---|---|
| `swing` | 3 | 2 – 6 | bars each side to confirm swings |
| `min_impulse_atr` | 2 | 1 – 5 | impulse height (high − origin low) in ATR |
| `max_retrace` | 0.618 | 0.382 – 0.786 | pull-back may retrace at most this fraction of the impulse |
| `stop_buffer_atr` | 0.3 | 0 – 1 | stop below the pull-back low, in ATR |
| `target_mult` | 1 | 0.5 – 2 | target = breakout + target_mult × impulse height |
| `time_stop_bars` | 25 | 5 – 60 | exit after this many bars |

## Validation status & version history

| Date | Version | Change | Evidence |
|---|---|---|---|
| 2026-11-27 | 1.0.0 | Created (DRAFT). No backtest yet on real data. | — |

Source: `backend/app/strategies/library2.py`. Generated from the code spec; edit the code, then regenerate.
