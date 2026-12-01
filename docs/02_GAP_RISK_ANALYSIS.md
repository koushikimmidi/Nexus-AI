# 02 — Gap & Risk Analysis

Analysed 2026-11-26, against: budget **< ₹3,000/month**, Kite Connect + Telegram available, **no Anthropic API key yet**, running on a Windows PC first, cloud later.

Severity: 🔴 blocks a phase · 🟠 degrades a capability · 🟡 minor / manageable.

## 1. Data gaps

| # | Gap | Sev | Impact | Alternative |
|---|---|---|---|---|
| G1 | Kite **paid** plan (₹500/mo) is required for any market data; the free Personal plan has none | 🔴 Phase 2 | Nothing runs without it | Confirm you're on the paid plan (Decision D2) |
| G2 | NSE/BSE website terms unverified (pages unreachable to automated fetch) | 🟠 | Delivery %, bulk/block deals, FII/DII, ASM/GSM, announcements, bhavcopy, index constituents all depend on them | Connectors built but **disabled by default**; you verify terms in a browser; manual-upload fallback (drop the official file in `data/inbox/`) |
| G3 | No survivorship-free PIT index constituents or delisted price history on free path | 🟠 | Backtests overstate returns (classic survivorship bias, often several %/yr in small/midcaps) | NSE monthly index factsheets/constituent archives if permitted; else tag backtests `SURVIVORSHIP_BIASED`, restrict validation to NIFTY 100 (low churn), widen required CI margin |
| G4 | No licensed fundamentals / consensus estimates | 🟠 | Fundamental, forensic, earnings-surprise components | XBRL results from exchange filings (if terms permit) + Claude PDF extraction with arithmetic checks; earnings "surprise" vs. own history only; component weight reduced until data exists |
| G5 | No licensed news API | 🟠 | Event engine coverage & latency | GDELT (15-min, free, commercial OK) + publisher RSS feeds whose terms permit + exchange announcements. Store headline/summary/URL only |
| G6 | GIFT NIFTY, LME metals, iron ore, HRC, freight indices, consensus estimates mostly paid | 🟡 | Some macro channels | Use proxies (global ETFs/futures available via free FRED series, e.g. copper, Brent, WTI, DXY-like broad dollar index); mark others `PAID_ONLY` |
| G7 | Social sentiment APIs (X/Reddit) are paid/restricted | 🟡 | Manipulation-risk flag | Use abnormal-volume + low-liquidity + surveillance-list signals only; social component `UNAVAILABLE` |
| G8 | Kite historical max-days-per-request undocumented | 🟡 | Backfill speed | Measure in Phase 2; chunked backfill respecting 3 req/s |
| G9 | Option chain history not provided by Kite (only live quotes on NFO instruments) | 🟡 | Derivatives analysis history | Snapshot option chains ourselves from day 1 (store going forward); historical OI not backfillable |

## 2. Technical limitations & risks

| # | Risk | Sev | Mitigation |
|---|---|---|---|
| T1 | Daily manual Kite login (access token expires 06:00) | 🟠 | Pre-market alert + dashboard login button; system runs analysis in "no-session" mode on stored data; never automates credentials |
| T2 | Home PC: sleep/reboots/Windows updates during market hours | 🟠 | Docker restart policies; broker-side GTT/SL stops for any live position; reconcile-on-start; move to VPS before Phase 14 |
| T3 | WebSocket drops | 🟡 | Auto-reconnect + resubscribe + gap backfill from historical API; stale-data gate blocks new entries |
| T4 | Event bus / DB on one box = single point of failure | 🟡 | Acceptable for personal paper phase; backups + restore drills in Phase 13 |
| T5 | Storage: minute bars for 500 stocks × 375 bars/day ≈ 47M rows/yr | 🟡 | TimescaleDB compression; NIFTY 100 for intraday initially |
| T6 | Windows file-system performance for Docker volumes | 🟡 | Use named Docker volumes (not bind mounts) for Postgres |
| T7 | Indicator correctness | 🟠 | Own implementations unit-tested against published reference values; property tests |

## 3. Cost risks

| # | Risk | Mitigation |
|---|---|---|
| K1 | LLM spend can silently exceed the budget (news volume spikes) | Hard daily budget in the orchestrator; deterministic relevance pre-filter before any LLM call; Haiku 5.5 for volume; Batch API (−50%) for overnight; content-hash cache. See COSTS.md |
| K2 | Cloud VPS + static IP later | ~₹500–1,000/mo (estimate, verify at purchase); only needed from Phase 14 |

## 4. Regulatory issues

| # | Issue | Position |
|---|---|---|
| R1 | SEBI retail algo framework in force from 1 Apr 2026 | Self-built personal algo below 10 OPS needs no exchange registration (Zerodha FAQ). NEXUS self-caps at 5 OPS. |
| R2 | Static IP for API orders | Needed only for live orders (Phase 14+) |
| R3 | Personal use only | No multi-user features, no signal sharing. Telegram goes to your chat only. |
| R4 | FRED terms prohibit ML training and commercial use | Use FRED for personal analytics only; never feed FRED data into model training/fine-tuning; attribution string in UI |
| R5 | NSE data redistribution | Dashboard is private, never published |
| R6 | Tax/charges rules change | Charges calculator is config-driven and versioned; verified against Zerodha's brokerage page before Phase 10 |

## 5. Things in the spec that are infeasible or unwise as written

| # | Item | Why | Alternative |
|---|---|---|---|
| U1 | "Detect a material event **anywhere in the world within minutes**" on a free budget | GDELT latency 15 min; RSS minutes-to-hours; no wire service | Target: exchange filings ≤ 5 min (if feed permitted), global events ≤ 30 min. Document latency class per event. |
| U2 | Building all 24 agents before any trading loop | High cost, no feedback, needs API key | Vertical slice first (ROADMAP) |
| U3 | Assuming event-driven strategies will validate | Free news history is thin and noisy; many rules will stay `UNVALIDATED` | Correct per spec — they get minimal weight. Expect this. |
| U4 | Survivorship-free validation on free data | See G3 | As G3 |
| U5 | Expecting profitable live strategies | No strategy is assumed to have edge. Most will fail validation; "no trade" is the expected common outcome | The validation gates are the product |

## 6. Missing requirements (added to the design)

- **Clock/time:** all storage UTC; IST only for display and calendar; NTP check in health.
- **Data retention policy:** ticks 7 days; 1-min bars 2 years hot then compressed; daily forever.
- **Backup policy:** nightly `pg_dump` to a second disk/cloud bucket; weekly restore test.
- **Secrets on Windows dev:** `.env` (git-ignored) in dev; SOPS/age-encrypted file for VPS.
- **Kill-switch semantics when no broker session exists** (paper only → instant; live → requires valid token; broker-side GTT remains as backstop).
- **Corporate-action source**: Kite doesn't provide an adjustment factor feed → compute adjustments from exchange corporate-action files (G2) or detect splits/bonuses from price discontinuities + flag for manual confirmation.
- **Evaluation-set labelling effort** (Phase 6): ~300 labelled news items must be produced by you/Claude-assisted before AI classification is trusted.
