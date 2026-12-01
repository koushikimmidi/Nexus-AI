# NEXUS AI

Personal research, decision and (eventually) trading system for NSE equities. **Paper trading is the default; live trading is locked in code.**

Status: **Phase 16 — autonomous execution (code complete; the roadmap is fully built; live stays OFF until every gate passes and you switch modes).** Phases 2–16 still need your Kite keys, a FRED key, the NSE calendar and Telegram to verify on real data; the exit criterion is a 2-week paper run without integrity incidents. Docs: [docs/00_INDEX.md](docs/00_INDEX.md) · Spec: [docs/MASTER_SPEC.md](docs/MASTER_SPEC.md) · Roadmap: [docs/ROADMAP.md](docs/ROADMAP.md)

## What runs today

| Service | Port (localhost only) | Purpose |
|---|---|---|
| `db` | 5432 | Postgres 17 + TimescaleDB + pgvector |
| `redis` | 6379 | Event bus (Streams), heartbeats |
| `migrate` | — | Runs Alembic migrations, then exits |
| `api` | 8000 | FastAPI (`/api/docs` for OpenAPI) |
| `worker` | — | Scheduler: heartbeat, health snapshots, calendar sync |
| `marketdata` | — | Kite WebSocket → ticks, 1-min bars, gap detection |
| `web` | 8088 (NEXUS_WEB_PORT) | React dashboard (nginx, proxies `/api`) |

## First run (Windows, Docker Desktop)

1. Start Docker Desktop and wait until it says "Engine running".
2. `.env` was generated with random secrets (git-ignored). For a fresh machine: copy `.env.example` → `.env` and fill it in.
3. Build and start:
   ```powershell
   docker compose up -d --build
   ```
4. Create your single dashboard user (prompts for a password, prints a TOTP secret for your authenticator app):
   ```powershell
   docker compose run --rm api python -m app.cli create-user --username <you>
   ```
5. Add the NSE holiday calendar for the current year: see [config/calendar/README.md](config/calendar/README.md). Until then Data Health shows the calendar as **Down**. That's expected; it's not a bug.
6. Open http://localhost:8088 and sign in.

## Connecting Zerodha (Phase 2, read-only)

1. In the [Kite developer console](https://developers.kite.trade/) open your **paid** Kite Connect app and set the
   redirect URL to `http://localhost:8088/api/kite/callback`.
2. Add to `.env` (never commit it):
   ```
   NEXUS_KITE_API_KEY=your_api_key
   NEXUS_KITE_API_SECRET=your_api_secret
   ```
3. `docker compose up -d` (recreates containers with the new env).
4. Dashboard → **Settings → Connect Zerodha** → log in on Kite. Repeat each morning (Kite tokens expire 06:00 IST).
5. **Sync instruments** (Settings button; also runs daily at 08:00 IST).
6. Universe: download the official constituent CSVs from niftyindices.com in your browser (NIFTY 500 and NIFTY 100),
   save them in `data/inbox/`, then:
   ```powershell
   docker compose exec api python -m app.cli import-constituents --index "NIFTY 500" --file /app/data/inbox/ind_nifty500list.csv --source-url <page you downloaded from> --as-of <date>
   ```
   ```powershell
   docker compose exec api python -m app.cli import-constituents --index "NIFTY 100" --file /app/data/inbox/ind_nifty100list.csv --source-url <page you downloaded from> --as-of <date>
   ```
7. Settings → **Backfill NIFTY 500 daily (5y)** and **Backfill NIFTY 100 15-min (2y)**. Progress: Data Health → coverage.
8. `docker compose restart marketdata` so the live feed picks up the universe.

NEXUS never places, modifies or cancels orders in Phase 2; a test fails the build if order calls appear in the code.

## Data quality & macro (Phase 3)

- **Data Health** shows open data-quality incidents (gaps, stale data, outliers, zero-volume/flat streaks,
  daily-vs-intraday mismatches) and **corporate-action candidates** detected from price jumps. Nothing is adjusted
  until you confirm a candidate (after checking the exchange announcement). Adjusted prices stay disabled until
  `NEXUS_KITE_CANDLES_ADJUSTED=no` is set, because it's not yet verified whether Kite's history is already adjusted.
- **Macro & Cross-Asset** shows FRED series (US yields, dollar, INR, global indices, VIX, energy, metals, India CPI/10Y)
  and NIFTY 500 breadth. Add a free key: `NEXUS_FRED_API_KEY=` in `.env` (personal, non-commercial use; never used
  for ML training, per FRED's terms).
- Front-month USDINR (CDS) and MCX crude/gas/metals futures are synced and their daily bars backfilled each morning.

## Market intelligence (Phase 4)

- **Market Intelligence**: regime (trend · volatility · breadth · global overlay) from transparent rules, with a
  narrative that cites every input; regime history; NIFTY 500 breadth; strongest technical setups (C1 score, v0,
  ranking only). "Rebuild history" recomputes 3 years once daily history is backfilled.
- **Sector & Theme Hub**: RRG-style rotation chart of NSE sector indices vs NIFTY 50, sector returns, industry breadth.
- Indicators are implemented in-house (ADR-0003) and tested for causality (no value ever uses future bars).

## Strategy Laboratory (Phase 5)

- Four DRAFT strategies (EMA 9/15 crossover, Supertrend continuation, volume breakout, trend pullback); specs in
  [docs/STRATEGIES/](docs/STRATEGIES/).
- Event-driven backtester: next-open fills with slippage, gap-through stops, circuit-locked exits, liquidity caps,
  delisting handling, verified Zerodha charges, point-in-time universe. Every backtest is hashed for reproducibility
  and refused if the look-ahead harness detects use of future data.
- Run kinds: single, in-sample/out-of-sample (70/30), walk-forward. Results show confidence intervals, sample-size
  status and bias flags. Strategy states change only through evidence gates and your action.

## Risk Engine (Phase 6)

- Deterministic, independent, final authority: every order request is checked against all rules in
  [docs/RISK_RULES.md](docs/RISK_RULES.md) and receives an HMAC-signed, expiring decision listing every rule's value,
  limit and outcome. Protective exits are never blocked by loss limits or the kill switch.
- Sizing (risk budget × regime/event multipliers, capped by allocation, cash, gross, sector, theme, correlation
  cluster, factor exposure, open risk, liquidity, lot size) is shared with the backtester.
- **Risk Centre**: limits (changes need a reason + authenticator code; versioned, append-only), decision simulator,
  decision log, and your Zerodha holdings checked against the limits (factor betas, sectors, correlated groups).
- CI enforces 100% branch coverage of the risk modules.

## Paper trading (Phase 7)

- Path for every order (entries **and** stop/target exits): strategy signal → Risk Engine → signed decision →
  Execution (verifies signature, one order per decision, ≤ 5 orders/s) → paper broker → fills → journal.
- Only strategies in **OOS_VALIDATED** state or later generate paper signals. None are validated yet, so the desk will
  correctly do nothing until a strategy passes its gates.
- Fills on real 1-minute bars from the live feed (falls back to the daily bar if the feed was down); partial fills on
  thin volume; gap-through stops; T+1 settlement; verified Zerodha charges.
- **Kill switch**: dashboard button, Telegram `/kill`, or `docker compose exec api python -m app.cli kill --reason "…"`.
  Re-arm only from the dashboard with your authenticator code. Engages automatically on the monthly-loss/drawdown limits.
- **Telegram**: add `NEXUS_TELEGRAM_BOT_TOKEN` and `NEXUS_TELEGRAM_CHAT_ID` to `.env`. Alerts (signals, fills,
  daily P&L, kill switch, risk breaches) carry the mode; `/status` and `/kill` are accepted from your chat only.

## Research screens (Phase 8)

- **Stock Finder**: hard gates first (liquidity ≥ ₹15 Cr 20-day median traded value, no open data-quality error,
  ≥ 200 sessions of history, not choppy), then ranked by technical component C1. Rejected stocks are listed with
  reasons. Filters by C1, RS rank, setup, weekly trend, sector; ☆ adds to the watchlist.
- **Stock Research** (`/research/SYMBOL`): candlestick chart with EMA 20/50/200 and volume, technical summary,
  regime, factor betas, data-quality incidents, corporate actions, paper position, and single-stock historical setup
  statistics with 95% confidence intervals (cached 24 h). Sections that need later phases say which phase.
- **Signals** (signal → risk verdict → order), **Portfolio** (paper + Zerodha holdings vs limits), **Audit Log**
  (search, filter, verify the hash chain).

## Fundamentals, ownership & events (Phase 9)

NEXUS does **not** download from NSE/BSE until you have checked their terms (decision D4). Download the official
file in your browser, then import it from **Data Health → Import official files**, or:

```powershell
docker compose exec api python -m app.cli import-file --kind results_xbrl --file /app/data/inbox/FILE.xml --published-at 2026-10-16T16:05
```

| Kind | What | Format |
|---|---|---|
| `results_xbrl` | Quarterly/annual results filing | XBRL from the exchange (element map: `config/fundamentals/xbrl_map.yaml`) |
| `statements_csv` | Any statement figures | NEXUS template (docs/DATA_SOURCES.md §4) |
| `shareholding` | Shareholding pattern, pledges | template |
| `fii_dii` | FII/DII cash activity | NSE CSV (₹ crore), PROVISIONAL or FINAL |
| `bulk_deals`, `block_deals` | Deals | NSE CSV |
| `surveillance` | ASM/GSM/ESM/T2T/SUSPENDED/FO_BAN | the complete current list (missing symbols are taken off) |
| `corporate_events` | Board meetings, results dates, dividends, AGMs | NSE CSV or template |

- **Point-in-time**: every value carries the moment it became public. A restatement is a new version; earlier dates
  keep seeing the original. Leaving "published at" empty uses the import time, which is always safe.
- Daily snapshot per company: ratios (ROE, ROCE, margins, CFO/PAT, debt, working-capital days, P/E, EV/EBITDA, …),
  Piotroski, Altman Z, Beneish M, accruals, score components **C5** (quality/forensic/valuation) and **C7**
  (deals, promoter holding).
- Stock Research shows fundamentals, results with the price reaction and post-results drift, ownership, deals,
  events and surveillance status. Stock Finder adds three gates: surveillance list, results within 3 trading days,
  severe forensic flags.
- The Risk Engine now receives the next results date (E01 blackout) and surveillance flags (E04).
- Command Centre: upcoming events (held and watchlisted first). Macro & Cross-Asset: FII/DII flows.

## News & AI (Phase 10)

- **Sources** (`config/news/sources.yaml`): Fed, ECB and BoJ press-release RSS (primary sources) and GDELT queries,
  polled every 15 minutes. RBI's feed is included but **off** until you check its terms. Only headline, summary and
  link are stored. Add a feed only after checking its terms.
- **Deterministic pipeline (runs without any key)**: normalise → de-duplicate (content hash) → cluster near-duplicates
  (SimHash + token overlap, 48 h window) → credibility tier per source/domain → verification (CONFIRMED needs a
  primary source or two independent established outlets; everything else is UNVERIFIED) → entity tags (companies from
  the instrument master and index files, plus commodities, countries, regulators, sectors) → injection pre-filter.
- **Claude classifier** (off until `NEXUS_ANTHROPIC_API_KEY` is set): event type from the taxonomy
  (`config/news/taxonomy.yaml`), sentiment, novelty, scope, duration. Reports are wrapped as untrusted data, the model
  has no tools, output is schema-constrained JSON, entity mentions must appear verbatim in the cited report, symbols
  are resolved by code, identical content is never re-analysed. Hard cap ₹70/day (decision D5), classifier ₹40/day,
  every call logged with tokens and cost. Default model `claude-haiku-5-5` per the approved routing (AGENTS.md);
  change with `NEXUS_LLM_CLASSIFIER_MODEL`.
- **Global Event Monitor** screen: story clusters, credibility, verification, entities, classification, and a label
  form. Your labels build the evaluation set. Data Health shows source status and today's AI spend.
- **Evaluation**: `docker compose exec api python -m app.cli run-evals` (deterministic parts) or `run-evals --llm`
  (spends credit, within the cap). Targets: event type ≥ 85%, entity F1 ≥ 0.90, direction ≥ 75%, 0 injection
  behaviour changes.

## Knowledge graph & event impact (Phase 11)

- **Graph** (Knowledge Graph screen): companies, industries and index membership from the NSE index files (official,
  verified automatically), plus commodities, countries, regulators, sectors and factors. Declared exposures (revenue
  by country, input costs, customers, suppliers, plants, group) are **claims** with a source, page and quote. Import
  them from a CSV, or extract them from an annual-report PDF with Claude (needs the key). Claims count in decisions only
  after you press Verify.
- **Sensitivities** (`sens-1.0`): 250-day betas with standard errors to NIFTY, own sector index, India VIX, Brent,
  USD/INR, dollar index, US 10Y, Nasdaq, S&P 500 and FII flows. The Risk Engine still uses its own 180-day factors,
  so no risk limit changed.
- **Transmission rules** (`config/events/transmission_rules.yaml`): the spec's hypothesis library (crude ↑ → OMCs,
  paints, tyres, aviation; INR ↓ → IT/pharma; RBI easing → rate-sensitive sectors; …). All start UNVALIDATED.
- **Event studies** (weekly, Saturday 09:00 IST): market-adjusted abnormal returns over [0,+1], [0,+3], [0,+5],
  [0,+20] and pre-event drift, one observation per event, bootstrap p-values with Benjamini–Hochberg correction. A
  rule becomes VALIDATED with ≥ 20 events, the expected sign and adjusted p ≤ 0.10; DECAYING when recent events
  disagree.
- **Event Impact Engine** (every 15 minutes): events from factor shocks in stored market data (|z| ≥ 2 vs the trailing
  250 days) and from classified news. Affected stocks come from the rules, verified supply-chain links and the most
  sensitive stocks (|t| ≥ 3). The expected move is β ± 1.96·SE × the factor move, or a validated study's mean ± SD,
  and "unknown" otherwise. The priced-in test compares the abnormal return since the event with that range. C4
  follows SCORING.md. Alerts fire for held or watchlisted stocks when the impact is not yet priced in.
- CLI: `python -m app.cli graph sync | studies | impacts`.

## Scoring, research runs & reports (Phase 12)

- **Opportunity score** (`score-1.0`, docs/SCORING.md): all eight components (technical, historical validation,
  regime & sector, event alignment, fundamentals, news, institutional, liquidity), weights v0 (unvalidated). A
  missing component's weight is redistributed and **coverage** is shown; coverage < 70% caps the class at Watchlist.
  The Stock Finder now ranks by it. A score directs research attention; it never authorises a trade.
- **Research runs** (Research Reports screen, or `python -m app.cli research-run --kind manual`): data check →
  event impacts → scores → shortlist (hard gates, top 10 by score) → research analyst per stock (AI) → trade cards for
  validated-strategy signals with a Devil's Advocate case (AI) → market narrative (AI) → report. Every step's outcome,
  timing, data timestamps, versions and AI spend are recorded. Scheduled at 08:30 and 18:15 IST on trading days and on
  Saturday at 10:30; pre-market reuses the previous evening's stock research.
- **AI agents** follow the spec's output contract: every claim must cite evidence keys NEXUS computed, and uncited claims
  are dropped by code and listed. Identical evidence is never analysed twice. Budget: per-run ₹25 plus per-agent daily
  caps inside the ₹70/day cap. Model `claude-sonnet-5-5` per the approved routing (`NEXUS_LLM_REASONING_MODEL`).
  Without a key the run completes and the AI sections say "unavailable".
- **Trade cards** (spec §23): entry, stop and basis, target, trailing, time stop, quantity and capital from the signed
  Risk Engine decision, max loss, R:R after costs, regime, score breakdown, Devil's Advocate objections and invalidation
  conditions. Rejected signals keep their rejection reasons and get no red-team spend. Cards document decisions; they
  do not change what the paper desk executes.
- **Strategies**: 5 more daily strategies (RSI divergence reversal, Bollinger squeeze expansion, Keltner + RSI mean
  reversion, resistance breakout with retest, N-shape), all DRAFT and look-ahead tested. VWAP breakout, Opening
  Range Breakout and Gap-and-go need an intraday backtester; RS leaders needs cross-sectional ranking (see TODO).

## Learning loop (Phase 13)

Runs after the close (18:40 IST on trading days), from the **Learning Loop** screen, or with
`python -m app.cli learning`.
- **Signal outcomes**: every signal gets one. Filled paper trades use the journal; rejected or unfilled signals get a
  counterfactual from the daily bars after the signal (backtester conventions: stop before target, gaps fill at the
  open, time stop, costs). Counterfactuals never enter live performance figures.
- **Calibration**: Brier scores and reliability curves for the strategy hit-rate estimate and the news classifier's
  confidence; hit rates for Event Impact Engine directions by confidence and rule; the opportunity score by class and
  decile vs the forward 10-session excess return, with each component's information coefficient (which evidence actually
  predicts).
- **Degradation & drift**: paper vs backtest expectancy (one-sided test), consecutive losses, slippage, input drift (PSI)
  of every score component.
- **Proposals, never silent changes** (spec §34): DEGRADED for a degrading paper/live strategy (DEGRADED strategies get no
  signals: Risk Engine T12), DECAYING for a validated rule whose live hit rate falls below 45%, and new score weights
  when they beat v0 by ≥ 5% Brier on later, held-out dates. Approve or reject with your authenticator code (audited).
  Approved weights are deployed as a new score version (reversible), never in place.

## Operations & hardening (Phase 14)

Runbooks for every routine and failure: [docs/RUNBOOKS/](docs/RUNBOOKS/README.md).
- **Backups**: the `backup` service dumps the database nightly (02:30 IST, and on start if the last dump is > 24 h
  old), with checksums and 14-day retention, into `backups/`. Copy them off the machine weekly.
- **Restore drill** (monthly): `bash scripts/restore_drill.sh` restores the newest dump into a scratch database and
  verifies row counts and the audit hash chain. System Health shows backup age and the last drill.
- **Chaos drill** (monthly, outside market hours): `bash scripts/chaos_drill.sh` crashes redis, worker, marketdata,
  api and db one at a time and checks each recovers by itself with the mode unchanged.
- **Monitoring**: a watchdog alerts (dashboard + Telegram) when a component is down for two checks and when it
  recovers; `/api/metrics` (Prometheus format, off until `NEXUS_METRICS_TOKEN` is set).
- **Secrets**: `python scripts/secrets_scan.py --logs`; encrypted `.env` copy with SOPS + age (`scripts/secrets.sh`).
- **VPS**: `deploy/setup_vps.sh` (Ubuntu 24.04 hardening + Docker) and `deploy/docker-compose.prod.yml` + Caddy for
  HTTPS. A static IP registered with Zerodha is required for live API orders (see the compliance checklist).

## Assisted live trading (Phase 15)

Real money, with your approval for every trade. Go-live checklist and daily routine:
[docs/RUNBOOKS/live_trading.md](docs/RUNBOOKS/live_trading.md); design: [ADR-0004](docs/ADR/0004-assisted-live-execution.md).
- **Approval Queue** page: readiness gates, approval cards (approve with your code), live positions with their GTT,
  live orders, closed live trades. Cards from post-close signals open at 09:15 for 5 minutes, or close early if the
  price leaves the entry zone. Approving runs a fresh Risk Engine decision with Zerodha's live quote.
- **Orders**: LIMIT, CNC, DAY only (no market orders). Stops/targets: one GTT OCO per position at Zerodha.
- **Safety**: writes to Zerodha are never retried (ambiguous outcomes are resolved by order tag); reconciliation every
  5 minutes blocks new live entries on any mismatch; any live loss-limit breach switches back to PAPER.
- **Live limits** (stricter of these and paper): your capital cap (no default), 0.25% risk per trade, ≤ 3 positions,
  ≤ 2 entries a day, daily loss 1%, weekly 2%, drawdown 5%, delivery longs only.
- **Gates for ASSISTED**: Kite login, capital cap, static IP recorded, compliance review recorded, a LIVE_ELIGIBLE
  strategy (≥ 60 paper days, ≥ 50 paper trades, no degradation, your code), kill switch armed, clean reconciliation.

## Autonomous execution (Phase 16)

AUTO is an automatic approver of the same approval cards (design: [ADR-0005](docs/ADR/0005-autonomous-execution.md)). It
approves a card only when the mode is AUTO, **you armed AUTO today** with your code, and the card's strategy is
**pre-approved by you** (state LIVE). Every automatic order still gets the live-quote checks and a fresh Risk Engine
decision with the AUTO caps: at most 1 automatic entry a day and 2 open positions (rules X05/X06). Unarmed days: cards
wait for you. Disarming, revoking a pre-approval and the kill switch need no code (the kill switch also disarms AUTO for
the day). The AUTO gate: every ASSISTED gate plus ≥ 60 ASSISTED trading days, ≥ 30 closed live trades, live results not
significantly worse than paper, no reconciliation issue in ~20 trading days, a compliance review ≤ 30 days old.
Controls: Approval Queue → "Operating mode" and "Autonomous (AUTO)"; live limits in Risk Centre → "Live (ASSISTED) & AUTO".

## Development

```powershell
cd backend; uv sync; uv run pytest -q          # unit tests (no Docker needed)
cd frontend; npm install; npm run dev          # http://localhost:5173, proxies /api to :8000
scripts\check.ps1                              # everything CI runs
```

Integration tests need the compose database:
```powershell
$env:NEXUS_TEST_ADMIN_DATABASE_URL = "postgresql+psycopg://nexus:<POSTGRES_PASSWORD>@127.0.0.1:5432/postgres"; cd backend; uv run pytest -q -m integration
```

## Safety properties enforced in Phase 1
- Mode defaults to PAPER; ASSISTED/AUTO are refused by `live_mode_gates` (and the refusal is audited).
- `audit_log` and `system_mode_changes` are append-only (DB triggers) and the audit log is hash-chained (`python -m app.cli verify-audit`).
- `app.risk`, `app.execution`, `app.brokers` cannot import `app.agents` (import-linter in CI).
- All ports bind to 127.0.0.1; dashboard requires password + TOTP; session cookie is httpOnly + SameSite=Strict; state-changing requests need a custom header.
- Secrets live only in `.env` and are redacted from logs.
