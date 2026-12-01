# TODO

## You
- [ ] Phase 2: add Kite keys to `.env`, set redirect URL, connect, sync, import NIFTY 500 + NIFTY 100 CSVs, backfill (README → Connecting Zerodha)
- [x] `config/calendar/nse_2026.yaml` from NSE/CMTR/71775 + 72260 (15 Jan) + 76941 (Muhurat), 2026-12-01
- [ ] **`nse_2027.yaml` once NSE publishes the 2027 circular (usually mid-December).** Market jobs stop on
      1 Jan 2027 without it
- [ ] Verify NSE/BSE terms of use in a browser (decision D4)
- [ ] Get a free FRED API key → `NEXUS_FRED_API_KEY` in `.env`
- [ ] Before Phase 10: create an Anthropic API key

## Phase 1 wrap-up
- [x] `docker compose up -d --build` green; integration tests pass against compose DB (2026-11-26)
- [ ] You: create dashboard user (`docker compose run --rm api python -m app.cli create-user --username <you>`), log in at http://localhost:8088, check Data Health
- [ ] First git commit (with your OK)

## Later
- [ ] Add `anthropic` to the import-linter forbidden list once the SDK is a dependency (Phase 10)
- [ ] Retrieve SEBI circular body + NSE implementation circular (COMPLIANCE_CHECKLIST #1–2), before Phase 14

## Phase 2 verification (needs real Kite)
- [ ] Real login + token exchange works with redirect_params state
- [ ] Instrument sync counts look right (NSE EQ ~2,000+, indices present)
- [ ] NIFTY 500 daily ≥ 5y and NIFTY 100 15-min stored (exit criterion)
- [ ] Measured per-interval limits recorded in kite_interval_limits
- [ ] Live feed during market hours; `docker compose restart marketdata` mid-session → gap backfilled (disconnect test)
- [ ] Confirm whether Kite historical candles are corporate-action adjusted (affects Phase 3)

## Phase 3 verification (needs real data)
- [ ] Decide `NEXUS_KITE_CANDLES_ADJUSTED` from a known split (e.g. a stock with a recent 1:2 split): jump present → "no"
- [ ] Review the first batch of corporate-action candidates
- [ ] First DQ run on real NIFTY 500 data; review gap/outlier report (exit criterion)
- [ ] All FRED series fetch without errors (wrong ids show in Macro screen)
- [ ] Front-month USDINR / MCX contracts resolve and backfill

## Phase 4 verification (needs real data)
- [ ] Sector index symbols all resolve in the Kite master (unresolved ones are reported by sectors.run)
- [ ] Rebuild history (Market Intelligence → Rebuild history) after the 5-year daily backfill; regime history stored (exit criterion)
- [ ] Spot-check RSI/ATR/ADX for 2–3 stocks against Kite's chart values (published-reference check)

## Phase 5 verification (needs real data)
- [ ] Run IS/OOS backtests of all four strategies on NIFTY 500 (≥ 5y daily) — exit criterion: reproducible runs
- [ ] Cross-check 10 charge calculations against Zerodha's brokerage calculator (RISK_RULES §6)
- [ ] Review which strategies reach ≥ 100 OOS trades; expect most to fail validation (that is fine)

## Phase 6 follow-ups
- [ ] Visual check of the Risk Centre once real data exists (not checked on a preview database this phase)
- [ ] Results calendar source (E01 currently receives `days_to_results` = unknown → passes with a note)
- [ ] Surveillance lists (E04) depend on NSE files (decision D4) — until then the list is empty
- [ ] Wire the Risk Engine into the paper broker / execution path (Phase 7) and verify signatures there

## Phase 16 follow-ups
- [ ] Nothing in AUTO can run before the ASSISTED track record exists (≥ 60 trading days, ≥ 30 live trades)
- [ ] Review the AUTO panel and the new "Operating mode" card after logging in (not visually checked)
- [ ] Before the first AUTO day: re-read docs/COMPLIANCE_CHECKLIST.md (fresh review needed, ≤ 30 days)

## Phase 15 follow-ups
- [ ] Look at the Approval Queue page after logging in (not visually checked: login needs your password + code)
- [ ] Before the first live trade: one tiny manual test order in Kite from the VPS to confirm the static IP works
- [ ] Verify against real Kite: GTT two-leg response shape (result.order_result.order_id), trade timestamps, and
      whether a GTT can be placed when the price is within a tick of the trigger
- [ ] Consider a longer approval window for overnight cards (NEXUS_APPROVAL_TTL_MINUTES) if 09:15–09:20 is hard
- [ ] Telegram deep link works only with NEXUS_PUBLIC_BASE_URL set to the VPS address
- [ ] Phase 16 (autonomous) only after a validated ASSISTED track record and your explicit approval

## Phase 14 follow-ups
- [x] Compliance item 6 decided 2026-12-01: no market orders in any mode (LIMIT/SL only), implemented
- [ ] Optional: ask Zerodha support how protected market orders reach the exchange (for the record)
- [ ] Backtester still models scheduled exits at the next open ± slippage (close to a marketable limit that fills);
      it does not model unfilled gap-through stops. Changing it alters strategy validation, so left as is
- [ ] At go-live: VPS, domain, static IP registered in the Kite console (docs/RUNBOOKS/deploy_vps.md)
- [ ] Install sops + age, run `scripts/secrets.sh init/encrypt`, store the age key off the machine
- [ ] Set NEXUS_METRICS_TOKEN and an external uptime check on the VPS
- [ ] Weekly off-machine copy of `backups/`
- [x] Docker Desktop start-up failures on this PC (3×): Windows refuses to delete Docker's leftover Unix-socket
      files after any crash/unclean stop (error 1920), and Docker won't start until they're gone. Always start Docker
      with `scripts/start_docker.ps1` (moves the stuck folders aside, then starts Docker). Docker AI was turned off
      (settings backup: %APPDATA%\Docker\settings-store.json.bak-20261201-094047); it was not the cause.
- [ ] Do a real Windows restart (Start → Power → Restart) so the old *.stale-* folders can be deleted; consider
      turning off Fast Startup (Control Panel → Power Options → Choose what the power buttons do). Your call

## Phase 13 follow-ups
- [ ] Learning needs history: signals from validated strategies, labelled news clusters, events past their horizon,
      and ≥ 300 scored stock-days with 10 sessions of future data before the weight study runs
- [ ] Score-weight versions in config (score-1.x) with an active-version switch, so approved weights deploy reversibly
- [ ] Regime breakdown of strategy health (spec §34 "which strategies/regimes work")
- [ ] False-breakout pattern analysis; agent-accuracy tracking for the research analyst / red team once outcomes exist
- [ ] Execution-quality trend chart (slippage over time)

## Phase 12 follow-ups
- [ ] Add the Anthropic key, run `research-run --kind manual`, read the report, and check the AI spend vs the cap
- [ ] Backtest the 5 new strategies (and the first 4) on real data; promote only through the evidence gates
- [ ] Intraday backtester → VWAP breakout, Opening Range Breakout, Gap-and-go
- [ ] Cross-sectional strategy interface → Relative-strength leaders; PEAD and event-driven strategies once events have history
- [ ] Validate score weights (SCORING.md plan: walk-forward regression of outcomes on components; adopt only with your approval)
- [ ] C2 uses "R > 0" as target-before-stop proxy; use exit_reason == target once enough trades exist
- [ ] C8 target ATR% is a flat 2.5%; make it per strategy
- [ ] Event-type reports (an event report per material event) are not generated separately yet; events are in each report
- [ ] Prompt evaluation sets for research_analyst / devils_advocate (citation validity rate, objection quality review)

## Phase 11 follow-ups
- [ ] Graph needs the instrument master + NSE index files (industry links), then `python -m app.cli graph sync`
- [ ] Event studies need ≥ 20 shocks per factor: backfill 5 years of candles and FRED history first
- [ ] Verify NSE industry names in config/events/factors.yaml (sector_index) and the rule selectors against a real index file
- [ ] Add exposure claims for your holdings/watchlist (CSV or annual-report extraction once the key is set) and verify them
- [ ] Rules for event types (RBI decisions, monsoon, USFDA…) can only be tested once classified news accumulates
- [ ] Market-model (β-adjusted) abnormal returns and sector-adjusted ARs (currently market-adjusted only)
- [ ] India 10Y yield is monthly on FRED; a daily source would allow a rate-shock factor
- [ ] Rule-performance tracking over time is stored; add a decay chart

## Phase 10 follow-ups
- [ ] Add `NEXUS_ANTHROPIC_API_KEY` to `.env` (decision D5); restart the worker; watch Data Health → AI usage
- [ ] Run `python -m app.cli run-evals --llm` once the key is set; record results in app/agents/prompts/CHANGELOG.md
- [ ] Label real clusters on the Global Event Monitor until the set reaches 300 (exit criterion)
- [ ] GDELT returned 429 "one request every 5 seconds" from this IP on every attempt (even the first); check whether
      it clears on its own, otherwise reduce to one query per cycle or switch to GDELT's GKG files
- [ ] GDELT response format is from GDELT's documentation, not yet seen live (parser is tolerant; verify on first success)
- [ ] Check RBI / PIB / SEBI RSS terms and enable those feeds; consider licensed Indian news (DATA_SOURCES 7.M)
- [ ] Company entity tags need the Kite instrument master (sync-instruments) and index files
- [ ] Embedding-based clustering (pgvector) if SimHash misses paraphrased duplicates
- [ ] CONFLICTING verification (needs comparing classifications across sources)

## Phase 9 follow-ups
- [ ] Decide D4: check NSE/BSE terms; until then import files manually (Data Health → Import)
- [ ] Import one real results XBRL and extend config/fundamentals/xbrl_map.yaml from its "unmapped" list (aliases unverified)
- [ ] Confirm XBRL values are in rupees (not lakhs/crores) on a real filing
- [ ] Financials (banks/NBFCs) C5 sub-formula (ROA, GNPA trend, CAR): C5 is unavailable for them today
- [ ] Delivery % (bhavcopy) and F&O OI build-up for C7
- [ ] Macro event dates (RBI MPC, Budget, Fed, US CPI) in the corporate calendar
- [ ] E04 passes when no surveillance list has ever been imported; consider a visible warning in Risk Centre
- [ ] Management guidance tracker and transcript analysis (needs the Anthropic key, Phase 12)

## Phase 8 follow-ups
- [ ] Look at Stock Finder / Research with real NIFTY 500 data (checked only on a synthetic preview database)
- [ ] RS rank needs the NIFTY 500 benchmark series; shows "—" until index candles are backfilled
- [ ] Code-split the dashboard bundle (577 kB; Vite warns above 500 kB)

## Phase 7 verification & follow-ups
- [ ] Add Telegram bot token + chat id; send a test message from Settings; try /status
- [ ] Kill-switch drill: engage from the dashboard, Telegram and CLI; re-arm with TOTP
- [ ] 2-week paper run with zero integrity incidents (exit criterion) — needs at least one OOS_VALIDATED strategy
- [ ] Refactor the backtester to use app/brokers/fills.py so paper and backtest share one fill model
- [ ] Visual check of Paper Trading / Orders screens with real data
