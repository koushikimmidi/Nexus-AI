# Scoring Formulas (weights v0 — UNVALIDATED)

Opportunity score = Σ wᵢ · Cᵢ where each component Cᵢ ∈ [0, 100]. A component that is `UNAVAILABLE` is **not renormalised away silently**: its weight is redistributed proportionally across available components *and* `coverage = Σ available weights / 100` is stored and shown; candidates with coverage < 0.70 are capped at classification "Watchlist".

Helpers:
- `clip(x) = min(100, max(0, x))`
- `pct_rank(x, universe)` = percentile rank 0–100 within today's universe
- `lin(x, a, b)` = `clip(100·(x−a)/(b−a))` (linear map a→0, b→100)

The score is computed for **long** setups; short setups (paper only) mirror the signs.

## C1 Technical setup strength (w = 20)
```
trend      = 25·[close>EMA20] + 25·[EMA20>EMA50] + 25·[EMA50>EMA200] + 25·lin(slope_EMA50_20d_pct, 0, 5)
momentum   = 0.5·lin(RSI14, 45, 65) (×0 if RSI14>80) + 0.5·lin(MACD_hist / ATR14, 0, 0.3)
strength   = lin(ADX14, 15, 35)
structure  = 100 if HH&HL on daily swings, 50 if one of them, 0 otherwise
setup      = 100 if a registered setup fired on the last closed bar (breakout / pullback / retest), else 40·proximity
             proximity = lin(−dist_to_trigger_ATR, −2, 0)
chop_pen   = 30 if (ADX14<18 and whipsaws_20d ≥ 4) else 0
C1 = clip(0.25·trend + 0.2·momentum + 0.15·strength + 0.15·structure + 0.25·setup − chop_pen)
```
Multi-timeframe: if the weekly trend (completed weeks: close vs weekly EMA20 and its 4-week slope) is down or sideways, C1 × 0.8. Implemented in `app/technical/engine.py` (`tech-1.0`).

## C2 Historical/statistical validation (w = 20)
For the (strategy, setup) that fired, from `quant` on closed history before decision time:
```
if n < 30:          C2 = 0  (INSUFFICIENT_SAMPLE)
p_lo = Wilson 95% lower bound of target-before-stop rate
E_lo = bootstrap 5th percentile of expectancy (R, after costs)
C2 = clip(0.5·lin(E_lo, −0.1, 0.4) + 0.3·lin(p_lo, 0.35, 0.60) + 0.2·lin(n, 30, 200))
```
Strategy state below `OOS_VALIDATED` → C2 × 0.5.

## C3 Market regime & sector (w = 15)
```
regime_fit = table[strategy][regime]  (validated regime suitability: 100 suited, 50 neutral, 0 unsuited)
sector_rs  = pct_rank(RS_sector_vs_NIFTY_60d)
rrg        = {leading:100, improving:70, weakening:40, lagging:10}
breadth    = lin(pct_sector_above_50DMA, 30, 70)
C3 = clip(0.4·regime_fit + 0.25·sector_rs + 0.2·rrg + 0.15·breadth)
```

## C4 Global/macro event alignment (w = 10)
For impacts on this symbol from events in the last H days (H = assessment horizon):
```
s_e = dir_e · conf_e · status_w_e · fresh_e
  dir_e: +1 expected positive, −1 negative
  conf_e: low .33, medium .66, high 1
  status_w_e: VALIDATED 1.0, UNVALIDATED 0.25
  fresh_e: NOT_YET_REFLECTED 1, PARTIALLY .6, FULLY .1, OVERREACTION −.3 (contrarian), CONTRADICTORY 0
S = Σ s_e (clipped to [−2, 2])
C4 = 50 + 25·S   (no events → 50, neutral)
```
Any `UNVERIFIED` event contributes 0.

## C5 Fundamental quality & forensic (w = 10)
```
quality   = mean( pct_rank(ROCE), pct_rank(CFO/PAT 3y), pct_rank(−Debt/Equity), pct_rank(rev_CAGR_3y) )  within sector
forensic  = 100 − 20·[Piotroski ≤ 3] − 30·[Beneish M > −1.78] − 25·[Altman Z < 1.8 (non-financials)] − 25·[accruals in top decile]
valuation = 100 − pct_rank(PE vs own 5y history)
C5 = clip(0.45·quality + 0.35·forensic + 0.20·valuation)
```
Financials (banks/NBFCs) use a separate sub-formula (ROA, GNPA trend, CAR) — **not yet defined; C5 is unavailable for them** (Phase 9). Implemented as `fund-1.0`: missing sub-scores renormalise the weights; with two missing, C5 is unavailable. C7 today uses deals and promoter only (delivery and OI not yet sourced).

## C6 News & corporate-event sentiment (w = 10)
```
company-scoped classified events in last 10 sessions, weighted by credibility (primary 1, tier1 .8, secondary .5, social 0) and recency (half-life 3 sessions)
S = Σ w·sentiment(+1/0/−1), clipped [−2, 2]
C6 = 50 + 25·S; governance/fraud event in 90d → C6 = 0
```

## C7 Institutional/positioning (w = 7.5)
```
delivery   = lin(z(delivery_pct, 60d), −1, 2)
deals      = 100 if net institutional buy in bulk/block deals 20d, 0 if net sell, 50 none
oi_build   = {long_buildup:100, short_covering:70, none:50, long_unwinding:30, short_buildup:0}   (F&O names only)
promoter   = 100 if promoter buying 90d, 0 if selling or pledge ↑, 50 otherwise
C7 = mean of available sub-scores
```

## C8 Liquidity & volatility suitability (w = 7.5)
```
liq   = lin(log10(median_traded_value_20d_INR), 7, 9)          (₹1 Cr → 0, ₹100 Cr → 100)
vol   = 100 − |ATR14% − target_atr%(strategy)| / target_atr% · 100
gap   = 100 − lin(gap_freq_60d(>3%), 0.05, 0.25)
C8 = clip(0.5·liq + 0.3·vol + 0.2·gap)
```

## Implementation (`score-1.0`, Phase 12)
`app/scoring/opportunity.py`. Computed nightly (17:40 IST) and in every research run; stored per stock per day with
every component's value, weight, status and reason. See ASSUMPTIONS.md (Phase 12) for proxies used where data is thin.

## Classification
85–100 High priority · 75–84 Strong · 65–74 Watchlist · 50–64 Weak · < 50 Reject. **Ranking only — never authorises a trade.**

## Validation plan for weights
Phase 9+: logistic/ordinal regression of signal outcomes (target-before-stop) on components, walk-forward, per regime; adopt new weights only if out-of-sample Brier score improves by ≥ 5% vs v0 and you approve.
