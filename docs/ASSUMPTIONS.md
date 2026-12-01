# Assumptions (all configurable)

Last updated 2026-11-26.

## From spec §4 (defaults)
| Item | Value |
|---|---|
| Universe | NIFTY 500; liquidity filters may extend later |
| Instruments | NSE cash equity; F&O data for analysis only |
| Horizons | Swing (2–20 d) & positional first; intraday paper-only |
| Shorts | Disabled live; intraday paper shorts allowed |
| AI autonomy | Claude never places orders |
| Strategy selection | Only validated strategies, by regime |
| Research depth | Stage 1 full universe → Stage 2 top 20–30 (lean profile: 10) |
| Sizing | Fixed fractional 0.5% risk per trade × regime multiplier |
| Learning | Proposals only; your approval required |
| Capital | Not assumed for live; paper ₹2,00,000 (pending D3) |

## Added in Phase 0
| Item | Value | Why |
|---|---|---|
| Budget | < ₹3,000/month | Your answer |
| Hosting | Windows PC + Docker Desktop now; Linux VPS with static IP before live | Your answer; static IP only needed for orders |
| Anthropic key | Not yet available | AI layers scheduled for Phase 10+ |
| Telegram | Bot available; notify-only; single private chat | Spec §30 |
| Timezone | Store UTC, display IST | — |
| FX for cost reporting | ₹88/USD | Config value |
| Indicators | Own implementations (no TA-Lib/pandas-ta) | ADR-0003 |
| Scheduler/bus | APScheduler + Redis Streams | ADR-0002 |
| Order defaults | LIMIT orders; self-cap 5 OPS / 200 per min / 1,000 per day | Stay well below broker & SEBI thresholds |
| Order tag | First 20 chars of base32 intent ID | Kite tag max 20 alphanumeric |
| Fill model (backtest/paper) | Signal on closed bar t; fill at bar t+1 open ± slippage (default 0.05% large caps, 0.15% mid/small); stop fills at worse of stop and open on gap-through; no fill when locked at circuit | Documented, conservative |
| NSE/BSE website data | Treated as not licensed for automated access until you verify | Could not verify terms |
| Backtests without PIT constituents | Tagged `SURVIVORSHIP_BIASED` | Free data limitation |
| Regime v1 | NIFTY 50 vs EMA50/200 + slope (trend); India VIX percentile (vol); % NIFTY 500 > 50DMA (breadth); US 10Y/DXY change overlay | Transparent rules first |

## Added in Phase 1
| Item | Value | Why |
|---|---|---|
| Local dev Python | 3.13 (host); containers use 3.12 | uv's 3.12 download failed on this PC; code targets 3.12+ |
| Ruff line length | 120 | Readability for financial code with long names |
| Session TTL | 12 h | Covers one trading day; re-login daily like Kite |
| Login lockout | 5 failures → 15 min | Brute-force protection |
| Calendar | YAML per year in `config/calendar/`, copied from NSE's circular by you | NSE site not reachable to automated fetch; no guessed dates |

## Added in Phase 2
| Item | Value | Why |
|---|---|---|
| Kite historical range per request | Start: minute 60d, 3/5/10-min 100d, 15/30-min 200d, 60-min 400d, day 2000d; halved and recorded on rejection | Not documented by Kite (UNVERIFIED community values) |
| Daily bar "closed" time | 15:30 IST | Never use a daily bar before the session ends |
| Live 1-min bars | Built from FULL-mode ticks, source `kite_ws`; replaced by Kite historical minute bars after gaps and post-market | Official bars are the source of truth |
| Tick timestamps | Exchange timestamp, decoded under TZ=UTC | SDK uses local zone; container is pinned and checked |
| Universe | Official NSE Indices CSV imported manually; point-in-time from first import onward | Decision D4; no pre-import history (survivorship caveat stands) |
| Kite candle adjustment | UNKNOWN until verified on real data | Phase 3 corporate-action work depends on it |

## Added in Phase 3
| Item | Value | Why |
|---|---|---|
| Outlier rule | abs(log return) > max(8 x robust sigma (MAD, 60 sessions), 20%) | Robust to fat tails; 20% ~ widest common band |
| Corporate-action detection | Gap or close ratio matching standard factors within 3%, outside [0.7, 1.5] | Candidates only; human confirms |
| CA published_at default | 09:15 IST on ex-date (or end of the announcement day you enter) | Price change is public at the open; never earlier than known |
| FRED PIT | Market series: obs date + lag at 14:00 UTC; revised macro: ALFRED vintage date at 14:00 UTC | Conservative, no look-ahead |
| FRED staleness | D 7d, W 14d, M 100d, Q 200d | Observations dated period start; releases lag |
| Breadth | Raw closes; members with full window only for DMAs; 252-session highs/lows | Adjustment status unknown (documented on screen) |
| Severity gate | Only open `error` incidents block a symbol | Warnings inform, errors gate |

## Added in Phase 4
| Item | Value | Why |
|---|---|---|
| EMA seed | SMA of first n values; alpha 2/(n+1) | StockCharts/TA-Lib convention |
| Wilder smoothing | RMA seeded with SMA (RSI, ATR, ADX) | Wilder's definition |
| Bollinger std | Population (ddof=0) | Bollinger's definition |
| Swing pivots | 3 bars left / 3 right; usable only after confirmation | No look-ahead |
| Weekly trend | Completed ISO weeks only; close vs weekly EMA20 and its 4-week slope | Partial week would leak |
| C1 weekly penalty | ×0.8 when weekly trend is down or sideways | Concrete reading of SCORING.md "weekly component < 50" |
| Regime thresholds | See app/macro/regime.py (trend 2% band / 0.5% slope; VIX pct 25/75/95; breadth 60% / −10 pts; overlay VIX 18/25, 10Y ±25 bp, USD ±2%) | Transparent v1; to be validated |
| RRG-style metrics | ratio = 100·RS/SMA50(RS); momentum = 100·ratio/ratio[t−10] | Open approximation, not JdK's formula |

## Added in Phase 5
| Item | Value | Why |
|---|---|---|
| Slippage | 5 bps if 20d median traded value ≥ ₹100 Cr, else 15 bps; adverse on market fills, none on target limits | Conservative, simple |
| Same-bar stop & target | Stop assumed first | Conservative |
| Circuit lock | high == low and close < previous close → cannot sell that day | Approximation without exchange band data |
| Entry gap filter | Skip if open > signal close + 1 ATR | Avoid chasing gaps |
| Delisting | Data end before test end → exit at last close, flagged `data_end` | No survivorship of open positions |
| Selection score | Lower 95% bound of expectancy (R), ≥ 30 trades | Never pick by best point estimate |
| Validation gate (OOS_VALIDATED) | OOS ≥ min_sample (100) trades and expectancy CI lower bound > 0 after costs | Spec §27 |
| Charges | zerodha-2026-11-27 schedule; no contract-note rounding | Verified page values |

## Added in Phase 6
| Item | Value | Why |
|---|---|---|
| Paper mode strategy states | OOS_VALIDATED or later (spec §20) | Paper trading follows out-of-sample validation |
| Unknown spread / circuit band | Fails in ASSISTED/AUTO; passes with a note in PAPER | Daily data has no order book |
| T04 without a target | Not applicable (trend-following strategies) | R:R undefined without a target |
| E01 results date unknown | Passes with note "results date unknown" | No results-calendar source yet (D4) |
| Factor alignment | India day d ↔ latest factor observation strictly before d (NIFTY same day) | US/FRED markets close after India |
| Beta window | 180 calendar days, univariate OLS, min 40 pairs | Simple, transparent; multivariate later (Phase 11) |
| Decision TTL | 60 s | Execution must act on fresh approvals |
| OPS ceiling in config | ≤ 9 (default 5) | Can never be configured to cross SEBI's 10 OPS threshold |

## Added in Phase 7
| Item | Value | Why |
|---|---|---|
| Paper fills | 1-minute bars from the live feed; daily bar if no minute bars that day | Real data first; graceful fallback |
| Participation | ≤ 25% of a bar's volume per fill | Partial fills on thin liquidity |
| Protective exits | Held by the paper broker like a GTT OCO (stop first); executed as SL (stop-limit, limit 2% below the stop)/LIMIT through Risk → Execution | Mirrors broker-side protection (spec §29) |
| Entry orders | LIMIT day order at signal close + 1 ATR for the next session | Same gap rule as the backtester |
| Scheduled exits | Strategy rule / time stop at the close → marketable LIMIT 2% below the next session's first-bar open (no market orders, RISK_RULES M06) | Close-of-bar decisions |
| Settlement | Sale proceeds spendable from the next session (T+1) | RISK_RULES M03 |
| Telegram | Notify-only plus /status and /kill from the configured chat; no approvals via Telegram | Spec §30 |

## Added in Phase 8
| Item | Value | Why |
|---|---|---|
| Finder liquidity gate | 20-day median traded value ≥ ₹15 Cr | Liquid enough for paper/live sizing without impact |
| Finder history gate | ≥ 200 sessions | EMA 200 and 52-week metrics need it |
| Shortlist | Top 25 by C1 after gates (adjustable 1–100) | A rank is not a trade; Risk Engine still decides |
| Setup statistics | Single-stock backtest per strategy, after costs, cached 24 h; < 30 trades flagged insufficient | Honest small-sample labelling |
| Watchlist | Personal bookmark, not audited | Not a decision or action |

## Added in Phase 9
| Item | Value | Why |
|---|---|---|
| Default published_at | Import time | Can only make data look later than it was, never earlier (no look-ahead) |
| Restatements | New version; reads take the latest version published by the as-of moment | Point-in-time correctness |
| Out-of-order import | Refused if published_at precedes a stored version of the same item | Version order = publication order |
| Basis | Consolidated if any consolidated figure is visible, else standalone | Group economics; one basis per snapshot |
| TTM | Last four consecutive quarters, else latest FY (labelled) | No mixing of stale and fresh periods |
| ROA / asset turnover in Piotroski | Year-end assets | Prior-prior year rarely available |
| Missing non-current borrowings (assets present) | Treated as 0 in Piotroski leverage | Debt-free companies omit the line |
| Retained earnings (Altman) | Ind-AS "other equity" | No retained-earnings line under Ind-AS |
| SG&A (Beneish) | Employee cost + other expenses | No SG&A line under Ind-AS |
| COGS | Materials + traded goods + inventory change; 0 for service companies | Ind-AS expense-by-nature format |
| Shares | Paid-up capital ÷ face value, adjusted for confirmed splits/bonuses after the statement date | No share-count field in results |
| P/E history | Month-end P/E over 5 years using statements public at each month end; ≥ 12 points to score valuation | Point-in-time valuation band |
| C5 peers | Sector (index industry) if ≥ 5 peers with data, else whole universe | Small sectors make ranks meaningless |
| C5 weights | Renormalised when one of quality/forensic/valuation is missing; unavailable if two are | Honest partial score |
| Financial companies | C5 unavailable; Altman not applied | Industrial formulas mislead for banks/NBFCs |
| C7 | Mean of available parts: deals (net qty, ~20 sessions) and promoter change/pledge (latest quarter ≤ 120 days old) | Delivery and OI not yet sourced |
| Deals counted | All clients (no client classification) | Classifying client names would be guessing |
| Trading days to results | Verified calendar when it covers the range, else weekdays (flagged approx.) | Holidays only shorten the count |
| Results reaction day | First session on/after publication; after 15:30 IST → next session | Publication-time aware |
| Finder forensic gate | Forensic sub-score ≤ 25 | Spec §21.1 governance red flag |
| Surveillance import | File = complete current list; an empty file is refused | Never silently clear a restriction list |

## Added in Phase 10
| Item | Value | Why |
|---|---|---|
| Stored text | Headline, summary (≤ 600 chars), URL | Licence: SUMMARY_ONLY unless a licence allows full text (spec §7.M) |
| Publication time | Feed timestamp; missing or > 10 min in the future → ingestion time, flagged estimated; GDELT seendate is flagged estimated | Never let a feed claim a future time |
| Near-duplicate | SimHash ≤ 8 bits apart, or ≥ 50% token overlap with ≥ 3 shared tokens, within 48 h | Works without an embedding model or API key |
| Credibility | Feed's declared tier (RSS) or domain table (`config/news/credibility.yaml`); unlisted → secondary | Spec §9.1 step 4 |
| CONFIRMED | Any primary source, or ≥ 2 distinct domains at established or better | Unverified reports cannot trigger trades alone |
| Relevant (sent to AI) | Primary source, or a company/sector/index/regulator tag, or ≥ 2 commodity/country tags | Deterministic relevance pre-filter keeps cost down |
| Tickers | Bare uppercase symbols only if ≥ 3 letters and not in the stoplist; single generic words never match a company | Precision over recall |
| Classifier model | claude-haiku-5-5, effort low, max 2,048 tokens | Approved routing "H" for volume work (AGENTS.md) within the ₹70/day cap |
| Budgets | Daily ₹70 hard; at 80% only critical agents; classifier ₹40/day; estimate checked before each call | COSTS.md, decision D5 |
| Pricing | Haiku 5.5 $0.10/$0.50 per MTok, cache read $0.01; ₹88/USD | First-party price table cached 2026-11-03 |
| Failure handling | Budget/outage → stop this run and retry next cycle; refusal or invalid output (after one repair) → cluster marked unavailable | AGENTS.md common failure behaviour |
| Injection | Pre-filter flags force `injection_suspected`; flagged content is still classified, never acted on | Data, not instructions |
| Eval labels | Your dashboard labels; latest label per cluster wins | Real data, not synthetic, for the accuracy targets |

## Added in Phase 11
| Item | Value | Why |
|---|---|---|
| Verified graph facts | Exchange classifications (index files) automatically; everything else only after you verify the claim | Spec §8.3: low-confidence claims excluded until verified |
| Extraction validity | Quote ≥ 20 chars found (whitespace-insensitive) on the cited page; a weight only if the number is in the quote | No unverifiable claims |
| Sensitivities | 250 calendar days, univariate OLS, min 40 pairs; FRED and flows aligned to the next Indian session | Same no-look-ahead alignment as Phase 6 |
| Factor shock | |z| ≥ 2 vs the trailing 250 observations, z from data before that day only | Deterministic, PIT |
| Abnormal return | Stock − NIFTY 50 (market-adjusted) | Robust with short histories; β-adjusted later |
| Event-study observation | Equal-weighted group CAR per event | Avoids treating correlated stocks as independent |
| Significance | One-sided bootstrap p in the rule's direction; BH across all tests in a run, q = 0.10 | Same correction as the backtester |
| VALIDATED | n ≥ 20 events, expected sign, BH-adjusted p ≤ 0.10 on [0,+5]; DECAYING if the latest third disagrees | Spec §9.3/9.4 |
| Rule status | Majority of groups that have companies in the database | Missing companies don't count against a rule |
| Expected range | β ± 1.96·SE × factor move; else validated study mean ± SD; else unknown | No guessed magnitudes |
| Beta-only channel | |t| ≥ 3, top 20 by |β × move| | Limits false positives across ~500 stocks |
| Second-order links | Verified SUPPLIES_TO / CUSTOMER_OF same direction, COMPETES_WITH opposite; always UNVALIDATED, low confidence | Hypotheses until tested |
| Priced-in | Opposite sign > 0.5% → contradictory; < 25% of expected mid → not yet; < 75% → partially; ≤ 1.5× extreme → fully; else overreaction | Spec §9.1 step 9 |
| Confidence | High: validated rule and (significant β or no β needed); medium: either; low: neither, or unverified/injection-flagged event | Unverified reports can't drive decisions |
| C4 | SCORING.md formula over impacts from the last 5 days; EMPIRICAL (β channel) weighted like VALIDATED | Measured sensitivity is evidence |
| Alerts | Held or watchlisted, CONFIRMED event, confidence ≥ medium, not yet / partially priced in; once per event × stock per day | Material and actionable only |

## Added in Phase 12
| Item | Value | Why |
|---|---|---|
| Score version | `score-1.0`, weights v0 (20/20/15/10/10/10/7.5/7.5) | SCORING.md; unvalidated until the weight-validation plan runs |
| Missing components | Weight redistributed; coverage stored; coverage < 0.70 caps at Watchlist | SCORING.md (never silent renormalisation) |
| C2 | Latest finished backtest of the strategy whose setup fired; trades closed before the decision date; "R > 0" as the hit proxy; × 0.5 below OOS_VALIDATED; no setup fired → 0 | PIT, honest zero |
| Setup → strategy | volume_breakout → volume_breakout, trend_pullback → trend_pullback, squeeze_release_up → bb_squeeze_expansion | Technical setups that have a matching strategy |
| C3 regime fit | Strategy's regime suitability (or a trend-following default); parts renormalised when sector data is missing | Partial evidence beats none, marked `partial` |
| C6 | Classified, company-tagged clusters in ~10 sessions; credibility weights primary 1 / tier1 .8 / established .65 / secondary .5 / social 0; half-life 3 sessions; confirmed fraud/governance in 90 d → 0; unavailable when no classifier | SCORING.md |
| C8 | Target ATR 2.5%; gap = |open/prev close − 1| > 3% over 60 sessions | Flat target until per-strategy targets exist |
| Shortlist | Hard gates (Stock Finder) passed, top 10 by score | Spec §21.2 (~20–30) scaled to the lean AI budget |
| Agent model | claude-sonnet-5-5, effort medium, max 2,000–2,500 output tokens | Approved routing "S"; short cited findings |
| AI budgets | Per run ₹25; daily caps research_analyst ₹25, devils_advocate ₹8, market_narrative ₹6, inside ₹70/day | COSTS.md lean profile |
| Reuse | Same agent + prompt + evidence hash → previous answer reused, recorded as cached | Spec §22.3 |
| Pre-market | Reuses the latest post-market stock research | Budget; evidence rarely changes overnight before the open |
| Red team | Only for signals the Risk Engine approved | A rejected signal is not a proposed trade |
| Trade-card targets | T1 from the strategy; T2/T3 not specified | Strategies define one target; nothing invented |
| Cards vs execution | Cards and scores do not gate paper orders | Execution path (signal → Risk → Execution) is unchanged; spec: a score never authorises a trade |

## Added in Phase 13
| Item | Value | Why |
|---|---|---|
| Counterfactual fill | Next session only (day order); fills if low ≤ limit, at min(open, limit) | Same as the paper day order |
| Counterfactual exits | Stop before target on the same bar; target on the entry bar only if filled at the open; gaps fill at the open; time stop at the strategy's bar limit; estimated costs deducted | Backtester conventions, conservative |
| Final outcomes | Never re-written; pending ones re-evaluated daily | Audit trail |
| p̂ (signal) | Share of winning trades in the latest finished backtest, trades closed before the signal date, ≥ 30 trades | Probability known at decision time |
| Forward label | 10-session excess return vs NIFTY 50 > 0 | Matches the swing horizon of most strategies |
| IC | Spearman per date (≥ 10 stocks), averaged, t-stat with dates as independent | Standard factor-research practice |
| Degradation | ≥ 20 paper trades and one-sided p < 0.05 (live mean R < backtest mean R) → DEGRADED; ≥ 10 trades and gap > 0.3 R → WATCH; ≥ 5 straight losses → WATCH | Spec §27 "no statistically significant degradation" |
| Input drift | PSI vs previous 60 days on reference deciles; > 0.25 significant, > 0.10 moderate; needs ≥ 50 reference and ≥ 20 current values | Common PSI thresholds |
| Rule decay proposal | VALIDATED rule, ≥ 20 elapsed impacts, live hit rate < 45% | Below coin-flip with margin |
| Weight study | ≥ 300 samples; logistic on components (missing = 50 + missing flag) vs logistic on the v0 score; time split 70/30 by date; propose if test Brier improves ≥ 5% | SCORING.md validation plan |
| DEGRADED gate | Allowed from PAPER_TRADING / PAPER_VALIDATED / LIVE_ELIGIBLE / LIVE; health evidence recorded | Protective, only restricts trading |
| Decisions | Authenticator code required; audited; weights never applied in place | Spec §34 |

## Added in Phase 14
| Item | Value | Why |
|---|---|---|
| Backup time | 02:30 IST daily + catch-up on start if newest dump > 24 h | Outside market and job hours; laptops sleep |
| Backup retention | 14 days, never fewer than 3 dumps | Two weeks of recovery points at ~0.2 MB each today |
| Backup health | down if last backup failed or > 36 h old; degraded if no drill, failed drill or drill > 35 days | Daily cadence with slack; monthly drill |
| Watchdog | every 2 min; alert after 2 consecutive down checks; one recovery alert; worker excluded (self) | Avoid alerting on a single blip |
| Chaos recovery bound | 180 s per service | Restart + health within one desk cycle |
| Metrics | off unless token set; no prices/positions/P&L | Least exposure |
| Exit pricing | Band 2% (`NEXUS_EXIT_LIMIT_BAND_PCT`); unfilled stop/scheduled exits re-priced from the close ≤ 3×/day (`NEXUS_EXIT_MAX_REPRICES`), then a high alert; targets never chased | NSE: no algo market orders; 2% matches the old market-protection value |
| Static IP | VPS public IPv4, primary only, IPv4 egress | NSE/INVG/67858 A.1–A.6; Zerodha static-IP article |

## Added in Phase 15
| Item | Value | Why |
|---|---|---|
| Live capital cap | none until you set it (`live_capital_cap_inr`, TOTP) | Spec: no default trading capital |
| Live limits | stricter of paper and live: 0.25%/trade, ≤ 3 positions, ≤ 2 entries/day, 1% day, 2% week, 5% drawdown, CNC long only | Your decision 2026-12-01 |
| Loss breach | any live loss limit → PAPER at once | Your decision 2026-12-01 |
| Approval window | entries: from the open (or now) for 5 min, or until the price leaves the entry zone; exits: whole next session | Your decision (entries); exits keep GTT protection while waiting |
| Protection | one GTT OCO per position: stop leg LIMIT at stop − 2%, target leg LIMIT at target | No market orders; protection survives NEXUS downtime |
| Protective exits | GTT-triggered, failed-protection and kill-switch exits run without a new approval | The stop was approved with the entry; kill switch is your action |
| Live equity | cap + realised + unrealised of NEXUS live trades only | Your other holdings never move NEXUS's limits |
| Reconciliation | every 5 min; issues block live entries; fresh = ≤ 15 min | Spec §28/§29 |
| Unknown placement | resolved from the order book by tag; not found after 2 min → REJECTED | Never resubmit blindly (spec §28) |
| Paper gates | ≥ 60 paper trading days, ≥ 50 closed paper trades, paper drawdown ≤ limit, not DEGRADED | Spec §27 defaults |

## Added in Phase 16
| Item | Value | Why |
|---|---|---|
| AUTO gate | all ASSISTED gates + ≥ 60 ASSISTED trading days + ≥ 30 closed live trades + live mean R not significantly below paper (one-sided z < −1.645 fails) + no reconciliation issue in 28 days + compliance review ≤ 30 days | Your decision 2026-12-01; spec §3 mode 5 |
| ASSISTED days | trading days covered by ASSISTED/AUTO intervals in the append-only mode history | Auditable, no extra state |
| AUTO limits | ≤ 1 automatic entry a day, ≤ 2 open positions, otherwise the live profile | Your decision 2026-12-01 |
| Daily arming | AUTO approves only on days you armed it (TOTP); kill switch disarms for the day | Your decision 2026-12-01 |
| Pre-approval | per strategy (and version), state LIVE, TOTP; revoke without a code | Spec: "pre-approved strategies" |
| Manual approvals in AUTO mode | use the ASSISTED limits (you approved them) | AUTO caps apply to automatic decisions |
