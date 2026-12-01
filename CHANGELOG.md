# Changelog

## Unreleased: 2026-12-01
- Public repository presentation: new README (motive, how it works, diagrams, structure, quick start, disclaimer),
  `docs/INSTALLATION.md`, the previous README kept in full as `docs/FEATURE_GUIDE.md`, four SVG diagrams in
  `docs/images/`, MIT `LICENSE`, `SECURITY.md`, `CONTRIBUTING.md`, issue and pull-request templates,
  `.gitattributes` (LF line endings), tidier `.env.example`.
- Project website `site/index.html` (single static page, no external assets, responsive) published to GitHub Pages
  by `.github/workflows/pages.yml`; repo links adapt to whichever repository serves it.
- NSE trading calendar 2026 (`config/calendar/nse_2026.yaml`) from the official Capital Market circulars
  NSE/CMTR/71775 (holidays), NSE/CMTR/72260 (15 Jan 2026 added) and NSE/CMTR/76941 (Muhurat 8 Nov 2026, 14:20–15:30):
  16 weekday holidays, 246 sessions. 2027 not yet published by NSE.
- `config/calendar` is now mounted read-only into the containers (a new year's file needs only a restart, not a
  rebuild; the README said "restart", which did not work before).
- `scripts/start_docker.ps1`: safe Docker Desktop launcher for this PC (stale-socket recovery, see TODO).

## 0.16.0: 2026-12-01 (Phase 16 autonomous execution, code complete; roadmap fully built)
- Your decisions: AUTO gate ≥ 60 ASSISTED trading days + ≥ 30 closed live trades (+ live not significantly worse than
  paper, no reconciliation issue in 28 days, compliance review ≤ 30 days, your code); AUTO limits tighter (≤ 1
  automatic entry a day, ≤ 2 positions); AUTO must be armed each trading day with your code.
- `app/live/auto.py`: daily arming, per-strategy pre-approval (state LIVE, your code; revocable without a code), the
  track record (ASSISTED days from the mode history, live trades, live-vs-paper z), and the automatic approver run by
  the live cycle. AUTO reuses the ASSISTED approval path end to end.
- Risk Engine 1.2: AUTO caps in `RiskConfig.for_mode("AUTO")` (`auto_max_entries_per_day`, `auto_max_open_positions`)
  and AUTO-only rules X05 (strategy pre-approved) and X06 (armed today). 100% branch coverage.
- Mode gate for AUTO is real (no longer "locked"); loss guard and live jobs cover AUTO; kill switch disarms AUTO.
- API: `/live/acknowledge` kinds `auto_arm`, `auto_strategy`; `/live/auto/disarm`; `/live/auto/strategies/{sid}/revoke`;
  `/live/status.auto`.
- Dashboard: "Operating mode" switch (reason + code; the mode could not be changed from the UI before), "Autonomous
  (AUTO)" panel, and the live/AUTO limits (incl. the capital cap) in the Risk Centre editor (missing in 0.15.0).

## 0.15.0: 2026-12-01 (Phase 15 assisted live execution, code complete; live OFF until the gates pass)
- Your decisions: capital cap set later (no default); stricter live profile; Zerodha GTT OCO protection; approval
  window 5 minutes or until the price leaves the entry zone.
- Live broker (`app/brokers/zerodha.py`) and Kite order/GTT wrapper (`app/brokers/kite/orders.py`): LIMIT/SL CNC DAY
  orders only, writes never retried, UNKNOWN outcomes resolved by order tag, order-book sync with trades → live fills
  (charges from the versioned schedule). The read gateway gains `ltp` and `quote`.
- `app/live/`: approval queue, live desk (fills → positions → GTT OCO, GTT follow-up, authorised exits with
  re-pricing), reconciliation (every 5 min), loss guard (any breach → PAPER), live gates, worker jobs.
- Risk Engine 1.1: live profile (`RiskConfig.for_mode`, `live_*` limits) and rules X01–X04 (capital cap set, entries
  per day, CNC longs only, reconciliation clean); a live loss breach sets downgrade_to_paper. 100% branch coverage.
- Strategy gates: PAPER_TRADING, PAPER_VALIDATED (≥ 60 paper days, ≥ 50 paper trades, drawdown, not DEGRADED),
  LIVE_ELIGIBLE (+ compliance review, TOTP), LIVE (ASSISTED mode, TOTP).
- Mode gates are real: ASSISTED needs Kite session, cap, static IP + compliance acknowledgements, a LIVE_ELIGIBLE
  strategy, kill switch armed, clean reconciliation. AUTO stays locked (Phase 16).
- Kill switch: cancels open live entry orders at Zerodha, expires entry cards; flatten also exits live positions.
- Migration 0014 (approvals, live_positions, live_fills, live_trades, live_equity_snapshots, reconciliation_runs,
  live_acknowledgements; order_intents.broker_order_id). Health component `live_execution`.
- Dashboard: Approval Queue page; Strategy Laboratory asks for your code for LIVE_ELIGIBLE/LIVE.
- Tests: fake-Kite end-to-end flow (approval → order → fill → GTT → trailing → GTT stop exit; uncertain placement;
  kill switch; exit approval with re-pricing; reconciliation; loss guard) and the gates.

## 0.14.1: 2026-12-01 (no market orders, compliance item 6, your decision)
- Risk M06 now allows only LIMIT and SL (stop-limit) orders and rejects MARKET (even with market protection) and SL-M,
  in every mode (NSE/MSD/67753 ¶8.1.1.12; NSE retail-algo FAQ Q11).
- Paper desk: stops are SL orders (limit 2% below the trigger), scheduled exits are marketable LIMITs (2% below the
  open), targets unchanged. A stop or scheduled exit the market moved through is cancelled and re-priced from the
  close, at most 3 times a day, then a high-priority "act manually" alert. Settings `NEXUS_EXIT_LIMIT_BAND_PCT`,
  `NEXUS_EXIT_MAX_REPRICES`.
- Paper fill model: stop-limit fills (a gap through the limit stays unfilled until the price trades back).

## 0.14.0: 2026-11-30 (Phase 14 hardening, code complete)
- Backups: `backup` compose service (`deploy/backup/backup.sh`): nightly pg_dump with SHA-256, readability check,
  retention, catch-up on start; `last_backup.json`.
- Restore drill `scripts/restore_drill.sh` (+ `deploy/backup/restore_check.sh`): scratch-database restore with
  TimescaleDB pre/post restore, row-count comparison, audit-chain check (`app.cli verify-audit --database`). Passed.
- Chaos drill `scripts/chaos_drill.sh`: SIGKILL of each service's main process from the Docker host; all five recover
  by themselves in 16–22 s, mode unchanged, audit chain intact.
- Health: `backups` component; `collect_health()` shared by the dashboard, `/api/metrics`, the watchdog and the new
  `app.cli health`.
- Monitoring: `/api/metrics` (Prometheus text, bearer token, 404 when unset); worker watchdog every 2 min with
  Redis-persisted state (alert after 2 down checks, one recovery alert).
- Secrets: `scripts/secrets_scan.py` (repo, built frontend, container logs; 0 findings), `scripts/secrets.sh`
  (SOPS + age; not exercised, tools not installed).
- Deployment: `deploy/docker-compose.prod.yml` (prod env, log rotation, Caddy), `deploy/Caddyfile` (validated),
  `deploy/setup_vps.sh` (shellcheck-clean; not run on a real server).
- Runbooks in docs/RUNBOOKS/; compliance checklist rewritten from the primary SEBI/NSE texts (read in full) with a
  verification log. New open item: NSE FAQ says algo market orders are not permitted (see checklist item 6).
- Version numbers brought in line with the changelog (were 0.1.0).
- Fixed during build: the first chaos drill used `docker kill`, which Docker treats as a deliberate stop (no restart).
- Test and default database URLs use 127.0.0.1: on this PC `localhost` resolves to IPv6 first and that connection
  hangs (no timeout) since a Docker Desktop restart, which froze every integration test.

## 0.13.0: 2026-11-28 (Phase 13 learning loop, code complete)
- Migration 0013: signal_outcomes, calibration_metrics and strategy_health (append-only), improvement_proposals.
- Outcome evaluation for every signal (actual from the journal; counterfactual simulator for rejected/unfilled signals),
  with the strategy hit-rate estimate known at signal time and the signal's context (score, regime, risk rules, red team).
- Calibration `cal-1.0`: Brier, reliability curves, baseline Brier, hit rates, score deciles, per-component rank ICs.
- Drift: strategy health (paper vs backtest, loss streak, slippage, counterfactuals reported separately), PSI input drift.
- Proposals with TOTP-gated, audited decisions; strategy state machine gains the protective DEGRADED transition (paper or
  live states only, health evidence recorded).
- API `/learning/*`; worker job 18:40 IST; CLI `learning`; Learning Loop screen; learning section in weekly reports.
- Fixed during build: a `dict.setdefault` default re-queried prices for every sample (weight study 12 s → 0.6 s).
- Tests: 357 (11 new; integration test drives degrade → proposal → approval with an authenticator code → state change).

## 0.12.0: 2026-11-27 (Phase 12 scoring, research agents, red team, research runs, reports, code complete)
- Migration 0012: opportunity_scores, research_runs, agent_outputs, trade_plans, research_reports (last three
  append-only).
- `score-1.0`: C1–C8 per SCORING.md with weight redistribution, coverage and the Watchlist cap; nightly and per run;
  Stock Finder ranks by it.
- Agent contract (`app/agents/contract.py`): evidence bundles with keyed facts + untrusted news blocks, strict JSON,
  citation validator, content-hash reuse, per-run budget. Agents: research_analyst_v1, devils_advocate_v1,
  market_narrative_v1 (Sonnet 5.5, effort medium).
- Trade Decision Engine cards (spec §23) from signals + signed risk decisions; red team only for approved signals.
- Central orchestrator for research runs with step records, data timestamps, versions, spend and audit entries;
  schedules pre-market / post-market / weekly; CLI `research-run`.
- Research reports: summary, computed market backdrop, AI narrative (cited), events & impacts, shortlist with score
  breakdowns and AI briefs, trade cards, paper results, rules, missing data, run audit.
- Strategies: rsi_divergence_reversal, bb_squeeze_expansion, keltner_rsi_mean_reversion, sr_breakout_retest, n_shape
  (DRAFT). Strategy docs generator `scripts/gen_strategy_docs.py`.
- API: `/scores/latest`, `/scores/{symbol}`, `/research-runs`, `/research-runs/{id}`, `/reports`, `/reports/{id}`,
  `/agents/outputs`, `/plans`. Screens: Research Reports; score breakdown, research brief and trade card with Devil's
  Advocate on Stock Research; score and class in the Stock Finder.
- Fixed during build: per-call budget estimates used max output length and would have exhausted the narrative and
  analyst caps after a few calls; output limits tightened, caps rebalanced, identical-evidence reuse added.
- Tests: 346 (18 new; the end-to-end research-run test is the phase exit check).

## 0.11.0: 2026-11-27 (Phase 11 knowledge graph + Event Impact Engine, code complete)
- Migration 0011: kg_entities, kg_relationships, kg_claims, transmission_rules, event_study_results and
  transmission_rule_performance (both append-only), market_events, event_impacts.
- Graph: official structure from index files (verified claims), config entities, manual claims CSV import, claim
  review (verify/reject, audited), annual-report extraction agent (`exposure_extractor_v1`; verbatim page-cited quotes
  checked against the PDF text, numbers must appear in the quote; pypdf; budget-capped, off without a key).
- `sens-1.0` extended sensitivities (250-day, incl. own sector index, India VIX, DXY, S&P 500, FII flows).
- Transmission rule library (12 hypotheses from spec §9.3) with versioning and status.
- Event-study engine `es-1.0` (market-adjusted CARs, bootstrap p, BH q = 0.10, regime breakdown, decay check).
- Event Impact Engine `impact-1.0`: factor-shock and news events, rule/graph/beta channels, β-based or study-based
  ranges, priced-in classification, confidence, C4 per SCORING.md, alerts for held/watchlisted names.
- §8.5 queries: factor shock (observed + declared, disagreements flagged), plant/brand owner, exposure ranking,
  shared holdings exposure. All answers carry their evidence (β, SE, n; source, page, quote).
- API: `/graph/*` (summary, search, entities, claims, review, import, extract, sync, four queries), `/events/rules`,
  `/events/assessments`, `/events/c4/{symbol}`, `/events/refresh`, `/events/stats`. Worker: nightly graph +
  sensitivities, weekly studies, 15-minute impact refresh. CLI `graph`.
- Screens: Knowledge Graph (queries, explorer, claims review/import/extraction); impact assessments and rules on the
  Global Event Monitor; event impacts and C4 on Stock Research.
- Fixed during preview: the beta-only channel now requires |t| ≥ 3 (|t| ≥ 2 let chance correlations through when
  scanning the whole universe); review now refreshes the graph summary.
- New dependency: pypdf 7.2.0.
- Tests: 328 (15 new; the integration test plants a known effect and checks the study validates it).

## 0.10.0: 2026-11-27 (Phase 10 news pipeline + governed Claude classifier, code complete)
- Migration 0010: documents, news_clusters, document_entities, event_classifications, llm_calls, eval_labels,
  news_fetch_runs (documents, classifications, LLM ledger and labels append-only).
- Sources: Fed/ECB/BoJ RSS (verified reachable 2026-11-27, live ingestion confirmed), GDELT DOC 2.0 (rate-limit aware,
  backs off on 429), RBI feed configured but disabled pending terms. defusedxml parsing; 5 MB response cap.
- Deterministic pipeline: canonical URLs, content-hash dedup, SimHash/Jaccard clustering, domain credibility tiers,
  verification, deterministic entity resolution, relevance, injection pre-filter on raw and cleaned text (30/30
  synthetic payloads flagged, no false positives on the benign checks).
- Governed LLM gateway (`app/agents/llm.py`): key-optional, daily/soft/per-agent budgets checked before calling,
  structured outputs at low effort, one repair attempt, refusal handling, append-only cost ledger.
- News classifier (`news_classifier_v1`, prompt changelog in `app/agents/prompts/`): untrusted-content blocks,
  no tools, cited-mention validator, deterministic symbol resolution, content-hash cache.
- Evaluation suite (`app/agents/evals/`): injection pre-filter (deterministic), injection behaviour test and labelled-set
  metrics (with `--llm`); results stored as JSON.
- API: `/news/clusters`, `/news/clusters/{id}`, `/news/clusters/{id}/label`, `/news/taxonomy`, `/news/sources`,
  `/news/fetch`, `/llm/status`, `/evals/latest`. Health components `news_feeds` and `llm`. CLI `fetch-news`,
  `run-evals`.
- Screens: Global Event Monitor (news view; impact assessments in Phase 11), news on Stock Research, sources & AI
  usage on Data Health. Status badge now reads "Not configured" (was "Not built yet") for components awaiting keys.
- Fixed: a risk-engine property test compared against the 4-dp rounded per-share risk; it now allows for the rounding
  and also asserts the engine's exact T01 check (risk code unchanged).
- New dependency: anthropic 2.14.0.
- Tests: 313 (22 new).

## 0.9.0: 2026-11-27 (Phase 9 fundamentals, ownership, flows, corporate calendar, code complete)
- Migration 0009: imported_files, financial_statements (versioned), shareholding, institutional_flows,
  bulk_block_deals (all append-only), surveillance_lists, corporate_events, fundamental_snapshots.
- Manual import path for official files (decision D4): XBRL results (defusedxml, configurable element map, unmapped
  elements reported, arithmetic consistency warnings), statement/shareholding/event templates, NSE FII/DII, bulk/block
  deal, surveillance and board-meeting CSVs. Content-hash de-duplication, publication timestamps, restatement
  versioning, out-of-order imports refused, audited. Dashboard upload panel and `cli import-file`.
- `fund-1.0`: deterministic ratios, Piotroski F, Altman Z (non-financials), Beneish M, accruals, P/E vs own 5-year
  history (each month using only statements public then); C5 and C7 per SCORING.md (available parts only).
- Earnings: per-quarter YoY/QoQ, price reaction (publication-time aware), 5/20-day drift, excess vs NIFTY 50.
- Corporate calendar with trading-day counts; Risk Engine context now passes `days_to_results` and
  `surveillance_flags`; Stock Finder gates for surveillance, results blackout and severe forensic flags.
- API: `/imports`, `/imports/kinds`, `/fundamentals/{symbol}`, `/fundamentals/recompute`, `/events/calendar`,
  `/flows/institutional`. Nightly analytics also refresh fundamental snapshots.
- Screens: fundamentals sections on Stock Research, import panel on Data Health, upcoming events on Command
  Centre, FII/DII on Macro & Cross-Asset, C5/C7 columns in the Stock Finder.
- New dependency: defusedxml (safe XML parsing of imported filings).
- Tests: 291 (25 new).

## 0.8.0: 2026-11-27 (Phase 8 dashboard research screens, code complete)
- Migration 0008: watchlist.
- API: `/finder` (gates with reasons, C1 ranking, filters, shortlist), `/watchlist`, `/research/{symbol}` (chart
  candles + EMA 20/50/200, technical snapshot, betas, DQ, corporate actions, regime, paper position, signals,
  journal, explicit "unavailable until Phase N" map), `/research/{symbol}/setups` (single-stock backtests per
  strategy, Wilson/bootstrap CIs, cached 24 h), `/signals` (joined with risk decisions and orders), `/audit`,
  `/audit/verify`, `/audit/entities`, `/portfolio/paper-analysis`.
- Screens: Stock Finder, Stock Research (lightweight-charts candlesticks), Signals, Portfolio, Audit Log.
  15 of 19 screens built; the other 4 belong to Phases 9–12.
- Tests: 266 (unit + integration).

## 0.7.0: 2026-11-27 (Phase 7 paper trading desk, code complete)
- Migration 0007: paper account, equity snapshots, signals, order intents, order events (append-only), fills
  (append-only), paper positions, journal, alerts, kill-switch events (append-only).
- Broker interface shared by PaperBroker and a ZerodhaBroker that refuses to trade (live locked).
- Fill model `fill-1.0` (market/limit/SL-M, gap-through, circuit lock, 25% bar-volume participation → partial fills).
- Order state machine with validated transitions; Kite-compatible 20-char order tags.
- Execution engine: signature/approval/expiry verification, idempotency per decision, OPS self-cap, kill-switch check.
- Paper desk: minute-bar processing, broker-side protective stop/target exits (each via the Risk Engine), end-of-day
  daily-bar fallback, day-order expiry, strategy exit rules, time stops, trailing (never widening), T+1 settlement,
  equity snapshots, automatic kill switch on L03/L04.
- Signal runner for validated strategies (next-session LIMIT at close + 1 ATR, same gap rule as the backtester).
- Kill switch (dashboard, Telegram /kill, CLI; TOTP to re-arm). Telegram alerts with de-dup and ≤ 1 msg/s.
- Screens: Paper Trading, Orders (with per-order event history), kill switch and paper P&L on Command Centre,
  Telegram status/test in Settings.
- Tests: 262. Integration test drives the full loop (fill → stop exit under an engaged kill switch → journal →
  ledger identity → partial fill → expiry → T+1) and confirms both kill-switch layers (Risk K01 + Execution).

## 0.6.0: 2026-11-27 (Phase 6 Risk Engine, code complete)
- `risk-1.0` engine: T01–T13, P01–P08, L01–L06, E01/E02/E03/E04/E05, M02/M03/M04/M06, kill-switch input; full
  rule trace; exits never blocked by loss limits/kill switch; no averaging down; stops never widen; L03/L04 request
  downgrade to PAPER; missing market data fails live checks (accepted in PAPER with a note).
- Shared sizing module (risk budget, multipliers, value/quantity caps, lot rounding) used by engine and backtester.
- Signed RiskDecisions (HMAC-SHA256, TTL 60 s), verify() refuses unsigned/tampered/expired/rejected decisions.
- Versioned risk config (defaults from RISK_RULES.md), TOTP + reason to change, audited.
- Factor betas `exposure-1.0` (NIFTY, USDINR, Brent, US10Y, Nasdaq) with next-session alignment and point-in-time
  inputs; correlation clusters; holdings analysis vs limits; context builder for risk requests from stored data.
- Migration 0006: risk_configs, risk_decisions (both append-only), factor_sensitivities. Daily beta job.
- Risk Centre screen (limits/edit, simulator, decision log, holdings vs limits).
- Tests: 237; 100% branch coverage of app/risk/{engine,sizing,signing,charges}.py enforced in CI; property tests
  for sizing and engine invariants; integration test recovers a known −2 FX beta through the lag alignment.

## 0.5.0: 2026-11-27 (Phase 5 statistics, strategies, backtester, code complete)
- Charges calculator (Decimal) from a versioned config verified against zerodha.com/charges on 2026-11-27.
- Statistics `quant-1.0`: Wilson interval, bootstrap CI and p-value, Benjamini–Hochberg, Sharpe/Sortino/drawdown/
  CAGR, probabilistic and deflated Sharpe, trade statistics with sample-size status.
- Strategy framework (versioned plugins, range-checked params, registry) and four DRAFT strategies.
- Backtester `bt-1.0` with documented conservative fill model; data/result hashing; bias flags.
- Look-ahead harness (catches direct and subtle leaks); IS/OOS split, grid search with BH, deflated Sharpe,
  walk-forward, parameter sensitivity, Monte Carlo drawdown.
- Migration 0005: strategy_versions, strategy_states (append-only), backtests, backtest_trades.
- API + worker jobs for backtests; evidence gates for BACKTESTED / OOS_VALIDATED; Strategy Laboratory screen.
- Tests: 155. Found and fixed: Wilson bound float dust at 0 successes; Sharpe on constant returns; session-token
  expiry checked against the wall clock instead of NEXUS's clock (Phase 1 bug); config paths depended on the CWD;
  negative rupee formatting.

## 0.4.0: 2026-11-26 (Phase 4 technical engine, regime, sectors, code complete)
- Indicator library `ind-1.0` (numpy): SMA/EMA/RMA, RSI, MACD, StochRSI, ROC, momentum, TR/ATR, Bollinger, Keltner,
  squeeze, historical vol, ADX/DMI, Supertrend, OBV, CMF, relative volume, session & anchored VWAP; swings with
  confirmation lag, HH/HL structure, candle patterns, RSI divergence, whipsaw counter.
- Technical engine `tech-1.0`: daily snapshot per stock, weekly trend from completed weeks only, setups
  (volume breakout, trend pullback, squeeze release), chop/contradiction flags, C1 per docs/SCORING.md, RS rank.
- Regime engine `regime-1.0`: trend/volatility/breadth/overlay rules, suggested risk multiplier (T02), deterministic
  narrative, point-in-time inputs, history rebuild.
- Sector metrics `sector-1.0`: returns 1–120 sessions, RS line, RRG-style ratio/momentum quadrants (documented as an
  approximation), industry breadth from the NIFTY 500 Industry field.
- Migration 0004: regimes, sector_metrics, industry_breadth, technical_snapshots. Sector indices added to daily backfill.
- Dashboard: Market Intelligence and Sector & Theme Hub screens; regime card on Command Centre. Charts are
  dependency-free SVG with hover tooltips; colours validated for the dark theme; visually checked on a throwaway
  synthetic preview database (since dropped). Label-collision and tail-noise issues found and fixed.
- Tests: 123 (indicator references + independent definitions + causality property test; regime point-in-time test).

## 0.3.0: 2026-11-26 (Phase 3 data platform, code complete)
- Migration 0003: dq_runs, data_quality_incidents (deduplicated, open/acknowledged/resolved lifecycle),
  corporate_actions, market_breadth, macro_series, macro_observations (vintages).
- Data Quality Agent: gaps vs the verified calendar (skipped and reported for uncovered years), staleness vs the last
  completed session, robust-sigma outliers labelled with likely corporate actions, zero-volume/flat streaks,
  daily-vs-intraday cross-check. `symbol_data_ok` gate for later phases. Runs post-market and on demand.
- Corporate actions: detection of split/bonus/consolidation candidates, human confirmation (with optional
  announcement date), point-in-time back-adjustment computed on read; raw candles never modified; adjusted reads
  refused while Kite adjustment status is unknown.
- Breadth: advances/declines, % above 20/50/200-DMA, 52-week highs/lows, point-in-time membership flag.
- FRED connector: per-series PIT stamping (obs_lag for market data, ALFRED vintages for revised releases), as-of reads,
  API key never logged, attribution shown. Instrument sync now includes CDS and MCX; front-month macro futures backfilled.
- Daily bars are final per exchange (NSE 15:30, CDS 17:00, MCX 23:59 IST).
- Dashboard: Data-quality and corporate-action panels on Data Health; new Macro & Cross-Asset screen.
- Health: real `macro_feeds` and `data_quality` components. CI imports the app without dev dependencies.
- Tests: 84. Found and fixed: psycopg reports rowcount -1 for INSERT .. ON CONFLICT (candidate count was wrong);
  httpx was only a dev dependency (container failed to start; CI now catches this class of bug).

## 0.2.0: 2026-11-26 (Phase 2 Zerodha read-only, code complete)
- Official `kiteconnect` SDK behind a read-only gateway: per-endpoint token buckets below Kite's limits, retries only on
  safe reads, typed errors (session expired / interval too long / unavailable). No order methods (enforced by a test).
- Login: one-time `state` through Kite `redirect_params`, server-side token exchange, access token encrypted at rest,
  expiry 06:00 IST next day, superseded sessions invalidated, all audited.
- Migration 0002: kite_sessions, instruments (+history, never deleted), point-in-time index_constituents,
  candles_1d / candles_intraday hypertables (intraday compressed after 30d), ticks (7-day retention), backfill_jobs,
  kite_interval_limits, broker_snapshots.
- Instrument sync (NSE + NFO) with change history and a truncation guard on delistings.
- Constituent import from official NSE Indices CSVs (manual download per decision D4).
- Historical backfill: incremental, resumable, closed bars only, invalid bars rejected and counted, per-interval range
  limit measured adaptively.
- `marketdata` service: KiteTicker FULL mode → ticks + 1-minute bars (never overwrite historical bars), reconnect gap
  published and backfilled by the worker, heartbeat-driven health. Refuses to start unless TZ=UTC.
- Worker jobs: 08:00 IST instrument sync, 16:15 IST post-market backfill (trading days per calendar), 15-min broker
  snapshots in market hours, event handling for gaps and manual backfills.
- Dashboard: Zerodha panel (connect, sync, backfill, status), real holdings/funds card, market-data coverage.
- Tests: 63 (52 unit, 11 integration). Found and fixed a tick-size comparison bug that flagged every instrument as changed.

## 0.1.0: 2026-11-26 (Phase 1 foundation)
- Backend: FastAPI app, typed settings, structlog with secret redaction, injectable clock (system/simulated),
  NSE calendar loaded from verified YAML files (no hardcoded holidays), Redis Streams event bus (at-least-once, idempotent).
- DB: Alembic migration 0001 (TimescaleDB + pgvector, users, append-only system_mode_changes and hash-chained audit_log,
  trading_calendar, system_health hypertable with 90-day retention).
- Auth: single user, Argon2 password + TOTP, encrypted TOTP secret, signed httpOnly session cookie, lockout after 5 failures.
- System mode: PAPER default; live modes refused and audited.
- Worker: APScheduler heartbeat + health snapshots + calendar sync.
- Frontend: React 19 + Vite + Tailwind 4 + TanStack Query shell: mode banner, login, Command Centre, Data Health, Settings,
  stub pages for the other 16 screens (honest "arrives in Phase N" states, no placeholder numbers).
- Docker Compose stack (localhost-only ports; dashboard on 8088 since 8080 is often taken on Windows), GitHub Actions CI, `scripts/check.ps1`.
- Tests: 29 unit tests (clock, calendar, security, audit chain, bus, API); integration suite for DB, triggers, login flow.

## 0.0.1: 2026-11-26
- Phase 0 docs.
