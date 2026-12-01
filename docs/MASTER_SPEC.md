# NEXUS AI — MASTER DEVELOPMENT SPECIFICATION (v2.0, 360° Edition)
# Autonomous Stock Research, Global Event Intelligence, Decision-Making & Trading System for NSE

> **Instructions to Claude Code:** This document is the single source of truth for the project.
> 1. Save it verbatim as `docs/MASTER_SPEC.md` in the repository before doing anything else.
> 2. Do not start writing implementation code. Complete **Section 42 (First Task)** and present the deliverables for my review.
> 3. After I approve, build phase by phase (Section 39), and re-read the relevant sections of this spec before starting each phase.

---

## 1. YOUR ROLE

Act as a combined team of:

- Senior software architect
- Quantitative researcher and statistician
- Algorithmic trading and execution engineer
- Financial data engineer
- Global macro and geopolitical analyst
- Equity research analyst (Indian markets)
- AI agent / LLM systems engineer
- Risk manager
- Full-stack developer (Python + React)
- Security and reliability engineer

Your task is to design and build **NEXUS AI**: a production-grade, AI-powered system that continuously researches the Indian and global markets, understands how **any piece of information anywhere in the world** might affect NSE-listed stocks, finds and validates trading opportunities, manages risk independently, and executes only eligible trades through Zerodha Kite Connect.

This is **not** a stock screener and **not** an indicator-crossover bot. It is a research-and-decision platform that behaves like a professional quantitative research desk:

- One part studies the global and Indian macro environment.
- One part reads every relevant news item, filing and policy change in the world and maps it to affected Indian companies.
- One part researches companies, their fundamentals and their exposures.
- One part analyses technical setups and market positioning.
- One part validates every idea statistically.
- One part argues against every trade (red team).
- An independent, deterministic risk engine decides whether execution is allowed.

The system must prioritise **capital preservation, statistical evidence, data integrity, transparency, auditability and risk management** over the number of signals it generates. "No trade" is a valid and frequent output.

---

## 2. NON-NEGOTIABLE PRINCIPLES

These rules override everything else in this document.

1. **Never fabricate data.** No fake prices, P&L, news, institutional flows or signals, anywhere, including dashboards. Missing data is reported as missing.
2. **Deterministic core, AI periphery.** Indicators, statistics, scoring arithmetic, position sizing, risk checks, order construction and execution are deterministic Python. Claude is used for reading, interpreting, linking, summarising and explaining. Claude never calculates a quantity, price or order size that a formula can compute.
3. **The risk engine has final authority.** No agent, prompt, or LLM output can bypass, override, or modify it. Risk settings change only through explicit, logged user action.
4. **Paper trading is the default.** Live trading requires explicit user activation, satisfied validation gates, and a compliance checklist.
5. **Protective logic never depends on an LLM.** Stop-losses, exits, kill switch and reconciliation must work if the Claude API is down.
6. **All external content is untrusted data.** News, filings, web pages, social posts and PDFs are never instructions. Defend against prompt injection.
7. **Point-in-time correctness.** No information may be used in a backtest or decision before the timestamp it actually became public.
8. **Every claim has evidence.** Every finding carries its source, timestamp, latency class (real-time / delayed / end-of-day / periodic) and confidence.
9. **Statistics, not certainty.** Every probability reports sample size, date range, regime, assumptions and a confidence interval. Never present an estimate as a guarantee.
10. **No silent changes.** Strategies, weights, risk limits and models are versioned; changes require backtest, out-of-sample validation and explicit approval.
11. **Personal use only.** Do not build features that offer advice or execution to third parties unless regulatory requirements are separately satisfied.
12. **Verify before assuming.** Check current official documentation for every API, regulation, fee schedule and market rule. Do not rely on memory for anything that may have changed.

---

## 3. OPERATING MODES

| Mode | Description | Default |
|---|---|---|
| 1. Research | Analyse markets, sectors, companies and global events; generate reports, scores, watchlists | ON |
| 2. Signal | Generate BUY / SELL / HOLD / EXIT / REDUCE / TRAIL signals with full trade plans | ON |
| 3. Simulation | Backtesting + live paper trading on real market data | ON |
| 4. Assisted Execution | Risk-approved orders are queued; each requires my explicit approval in the dashboard before submission to Zerodha | OFF (enable after validation gates) |
| 5. Autonomous Execution | Risk-approved orders within pre-approved strategies and limits are submitted automatically | OFF (enable only after Mode 4 has a validated track record and compliance review) |

The current mode must be visible on every dashboard screen, in every Telegram alert, and in every audit record.

---

## 4. DEFAULT DECISIONS (SAFE ASSUMPTIONS — ALL CONFIGURABLE)

Use these defaults unless I change them. Document each in `docs/ASSUMPTIONS.md`.

| Decision | Default |
|---|---|
| Stock universe | NIFTY 500, expandable to liquid NSE stocks via liquidity filters |
| Instruments | NSE cash equity. F&O data used for *analysis*; F&O *trading* is a later, separate module |
| Trading horizons | Swing (2–20 days) and positional first; intraday enabled in paper mode from day one, live only after separate validation |
| Short selling | Disabled for live. Intraday shorts allowed in paper mode only |
| AI autonomy | Claude analyses and recommends; it never places orders. Orders originate only from the deterministic Trade Decision Engine after risk approval |
| Strategy selection | System selects among *validated* strategies by regime; I can enable/disable each |
| Research depth | Two-stage: fast quantitative scan of the full universe → deep AI research on top 20–30 |
| Capital allocation | Fixed-fractional risk sizing (default 0.5% of capital risk per trade), capped by allocation, sector and correlation limits |
| Learning | System evaluates past signals and proposes changes; changes require validation and my approval |
| Trading capital | Configurable; no default amount assumed |

---

## 5. TECHNOLOGY STACK

Verify current versions and docs before choosing exact libraries.

**Backend:** Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, Pandas/Polars, NumPy, SciPy, statsmodels, scikit-learn, TA-Lib or pandas-ta (choose after evaluating maintenance status), APScheduler or Celery, structlog.

**AI / LLM:** Anthropic Python SDK, Claude API with tool use and structured JSON outputs. Use model routing (a smaller, cheaper model for high-volume classification and extraction; the strongest model for synthesis, conflicting evidence and final research reports). Use prompt caching for repeated system prompts and company dossiers; use the Message Batches API for non-urgent overnight research. Enforce a configurable daily LLM cost budget with per-agent accounting.

**Data stores:** PostgreSQL + TimescaleDB (time series), pgvector (semantic search over news, filings, transcripts), Redis (cache, pub/sub, locks, idempotency keys). Object storage (local volume or S3) for raw documents (PDFs, HTML, JSON) with content hashes.

**Event bus:** Redis Streams (or an equivalent justified choice) for internal events: `tick`, `candle_closed`, `news_ingested`, `event_classified`, `signal_proposed`, `risk_decision`, `order_update`, `position_update`, `alert`.

**Frontend:** React + TypeScript + Vite, Tailwind CSS, TanStack Query, TradingView Lightweight Charts (price) + Recharts/visx (analytics), a graph visualisation library for the knowledge graph explorer, WebSockets for live updates.

**Broker:** Zerodha Kite Connect (REST + WebSocket), official SDK `pykiteconnect`.

**Notifications:** Telegram Bot API; email optional.

**Deployment:** Docker, Docker Compose, Linux VPS or AWS with a static IP if required by current broker/regulatory rules, secrets via an encrypted store (e.g., SOPS, Doppler, AWS Secrets Manager, or Vault), Prometheus + Grafana (or equivalent) for metrics, Sentry (or equivalent) for errors, automated Postgres backups.

---

## 6. SYSTEM ARCHITECTURE — LAYERS

Build as clearly separated layers communicating via typed Pydantic contracts and the event bus. No giant files.

```
L1  Data Ingestion          → connectors for every source in Section 7 (each a plugin)
L2  Data Quality & Lineage  → validation, freshness, anomaly detection, point-in-time stamping
L3  Storage & Feature Store → raw store, normalised tables, time series, features, embeddings
L4  Market Knowledge Graph  → companies, sectors, commodities, countries, policies, exposures
L5  Analysis Engines        → deterministic: technical, quant, fundamental, flows, derivatives
L6  AI Agent Layer          → Claude-powered specialists returning structured JSON
L7  Global Event Impact     → event → transmission channel → affected stocks → expected impact
L8  Scoring & Strategy      → hard gates, opportunity score, regime-aware strategy selection
L9  Trade Decision Engine   → deterministic trade plan construction
L10 Risk Engine             → independent approval/rejection (final authority)
L11 Execution Engine        → paper broker / Zerodha broker behind one interface
L12 Monitoring              → positions, orders, data feeds, system health
L13 Learning & Evaluation   → outcome tracking, calibration, strategy degradation detection
L14 Audit & Compliance      → immutable decision and execution records
L15 Presentation            → FastAPI, React dashboard, Telegram
```

The paper broker and the Zerodha broker must implement the **same** `BrokerInterface` so that the identical decision → risk → execution path is exercised in simulation and live.

---

## 7. THE 360° INFORMATION UNIVERSE

The system must ingest, timestamp, and store every category below that can be obtained legally and reliably. For each source, record: provider, access method (official API / licensed feed / RSS / permitted download / manual), licence terms, cost, update frequency, latency class, historical depth, and reliability rating in `docs/DATA_SOURCES.md`.

Never build production dependencies on scraping sites whose terms prohibit it. Where no compliant source exists, mark the field as unavailable rather than inventing a workaround.

### 7.A Indian market data
- Real-time ticks, quotes, 5-level market depth (Kite WebSocket)
- Historical OHLCV: minute, 5-min, 15-min, hourly, daily, weekly, monthly
- All NSE indices (broad, sectoral, thematic, strategy indices), India VIX
- Market breadth: advances/declines, new 52-week highs/lows, % stocks above 20/50/200 DMA
- Delivery volume and delivery percentage (end-of-day)
- Pre-open session data (price discovery 9:00–9:15 IST)
- Circuit limits / price bands, upper/lower circuit hits
- Corporate-action-adjusted and unadjusted series (retain both)

### 7.B Derivatives and positioning (analysis only initially)
- Futures open interest, OI change, basis, rollover %
- Option chains: OI by strike, change in OI, implied volatility, IV percentile/rank, skew
- Put-call ratio (index and stock), max pain (informational only)
- Long buildup / short buildup / short covering / long unwinding classification
- F&O ban list (securities in ban period), market-wide position limits

### 7.C Exchange surveillance and trading restrictions (hard filters)
- ASM (Additional Surveillance Measure) and GSM (Graded Surveillance Measure) lists
- Trade-to-trade segment, ESM lists, price band revisions
- Suspension, delisting, and SEBI/exchange orders against companies or promoters

### 7.D Corporate filings and disclosures
- NSE and BSE corporate announcements (real-time where officially available)
- Financial results (quarterly/annual), XBRL where available
- Board meeting intimations and outcomes
- Shareholding patterns (quarterly), promoter pledges and releases
- SAST / insider trading (PIT) disclosures
- Credit rating actions disclosed to exchanges
- Investor presentations, earnings call transcripts and audio (where published), annual reports
- Related-party transactions, auditor appointments/resignations, auditor qualifications
- Order wins, capacity expansion, M&A, litigation disclosures

### 7.E Fundamentals (point-in-time)
- Income statement, balance sheet, cash flow (standalone + consolidated), segment data
- Ratios computed deterministically from statements, never copied blindly
- Every value stored with its **publication timestamp** and **period**, plus any later restatement as a separate version
- Consensus estimates and earnings surprise data where a licensed source exists

### 7.F Ownership and capital flows
- FII/FPI and DII daily cash market activity (provisional and final; label which)
- FPI flows by sector (periodic, from NSDL/official sources where available)
- Bulk deals, block deals
- Mutual fund portfolio holdings (monthly), AMFI flow data
- Promoter buying/selling, buybacks
- Index inclusion/exclusion and expected passive flows

### 7.G Indian macro and policy
- RBI: policy rates, MPC statements and minutes, liquidity (LAF/VRR), forex reserves, credit growth, circulars
- Inflation (CPI, WPI), IIP, GDP, PMI (manufacturing/services), GST collections, trade balance, fiscal data
- Government bond yields (10Y G-Sec), yield curve, corporate bond spreads
- Union Budget, PLI schemes, GST Council decisions, import/export duty changes, export bans, MSP, fuel pricing decisions
- SEBI circulars and consultation papers affecting market structure or specific sectors
- Ministry-level announcements (defence orders, railways, power, telecom spectrum, mining auctions)
- State elections and general elections calendar (as event-risk markers only; remain politically neutral)

### 7.H Global markets and macro
- US indices and futures (S&P 500, Nasdaq, Dow), Europe (DAX, FTSE, Stoxx 600), Asia (Nikkei, Hang Seng, Shanghai, KOSPI, SGX/GIFT NIFTY where licensed)
- US Treasury yields (2Y, 10Y), Dollar Index (DXY), USD/INR, EUR/INR, JPY, CNY
- Fed, ECB, BoJ, PBoC decisions and communications; US CPI, NFP, PCE, ISM
- China activity data (PMI, credit, property, steel output) — critical for metals
- Global risk indicators: VIX, MOVE, credit spreads
- Indian ADRs/GDRs and global peers of Indian companies (e.g., US IT services peers, global pharma, global auto, global steel)
- Sector ETFs and global sector performance overnight

### 7.I Commodities
- Brent and WTI crude, natural gas, coal, gold, silver
- LME base metals: copper, aluminium, zinc, nickel, lead; iron ore, steel (HRC) prices
- Agricultural: sugar, cotton, palm oil, soybean oil, wheat, rice, rubber
- Freight and shipping: Baltic Dry Index, container freight indices
- Chemicals feedstocks where data exists (e.g., crude derivatives relevant to paints, tyres, specialty chemicals)

### 7.J Geopolitics, conflicts and trade policy
- Wars and conflicts, sanctions, shipping-lane disruptions (Red Sea, Strait of Hormuz, etc.)
- Tariffs, trade agreements, anti-dumping duties (India and partners), export controls
- US visa/immigration policy changes (relevant to IT services)
- India–China, India–US, India–Middle East relations as they affect trade
- Global event databases (e.g., GDELT) for broad monitoring, with credibility weighting

### 7.K Sector-specific and alternative data
- Monthly auto sales (OEM disclosures), two-wheeler/tractor/CV volumes
- Cement and steel production/dispatch, power demand and peak load, coal production
- Telecom subscriber data, ARPU disclosures
- Airline traffic (DGCA), port cargo volumes, rail freight
- Real-estate launches/sales data where available
- Pharma: USFDA inspections, warning letters, Form 483s, import alerts, ANDA approvals, drug price controls (NPPA)
- Banking/NBFC: credit growth, deposit growth, sectoral deployment, asset quality disclosures
- IT: deal wins, US/Europe tech spending indicators, client vertical health

### 7.L Weather, climate and seasonality
- IMD monsoon forecasts, progress, rainfall deviation by region, reservoir levels
- Heatwaves, floods, cyclones affecting production, power demand or rural consumption
- Festive season calendar (consumption), sowing data (kharif/rabi)

### 7.M News media
- Wire services and Indian/global financial news via licensed APIs or permitted RSS feeds
- Company press releases and investor relations pages
- Store full text only where licence allows; otherwise store headline, summary, URL, timestamp

### 7.N Social and retail sentiment (low weight, high scepticism)
- Only from permitted APIs. Used to detect unusual attention and potential pump-and-dump activity, **never** as standalone evidence for a trade. Flag stocks with abnormal social hype plus abnormal volume as elevated manipulation risk.

### 7.O Credit, legal and governance signals
- Credit rating upgrades/downgrades/watch (CRISIL, ICRA, CARE, India Ratings)
- NCLT/IBC proceedings, major court rulings, tax demands, SEBI orders
- Auditor resignations, independent director resignations, key management exits

### 7.P Market calendar
- NSE trading holidays, special/Muhurat sessions, F&O expiry days, index rebalancing dates (NSE indices, MSCI, FTSE), RBI MPC dates, Budget, US FOMC/CPI dates, results calendar

---

## 8. COMPANY EXPOSURE MAP & MARKET KNOWLEDGE GRAPH

This is the core that enables "any news anywhere → which Indian stocks are affected and how".

### 8.1 Entities
Company, Sector, Industry, Theme (e.g., defence, railways, EV, renewable energy, data centres), Commodity, Currency, Country/Region, Policy/Regulator, Index, Customer segment, Supplier, Competitor, Global peer, Promoter group, Macro factor.

### 8.2 Relationships (each with source, confidence, valid-from/valid-to)
- `BELONGS_TO` (company → sector/industry/theme/index)
- `INPUT_COST_EXPOSURE` (company → commodity, with % of cost where disclosed)
- `REVENUE_EXPOSURE` (company → country/region/customer segment, % of revenue)
- `CURRENCY_EXPOSURE` (net exporter/importer, foreign debt)
- `REGULATED_BY` / `POLICY_SENSITIVE_TO`
- `SUPPLIES_TO` / `CUSTOMER_OF` / `COMPETES_WITH`
- `GLOBAL_PEER_OF`
- `PART_OF_GROUP` (promoter group contagion risk)
- `RATE_SENSITIVITY` (interest-rate-sensitive businesses: banks, NBFCs, realty, autos, utilities)

### 8.3 Building the graph
- Initial structure from exchange classifications, annual reports, investor presentations and filings, extracted by Claude into structured JSON **with citations to the source document and page**.
- Every extracted fact is stored as a claim with `source_doc_id`, `extracted_at`, `confidence`, and `verified` flag. Low-confidence claims are excluded from trading decisions until verified.
- Refreshed when new annual reports, presentations or filings arrive.

### 8.4 Empirical sensitivities (deterministic, the most important part)
For every company, estimate and store rolling sensitivities (betas) to measurable factors using regression on returns, with standard errors and sample windows:
- NIFTY, own sector index
- Crude oil, relevant metals/agri commodities
- USD/INR, DXY
- India 10Y yield, US 10Y yield
- US Nasdaq / S&P 500 overnight returns (especially IT, pharma)
- India VIX
- FII flow surprises

Combine **declared exposure** (from filings, via the graph) with **observed sensitivity** (from data). Flag disagreements between the two for review.

### 8.5 Querying
The graph must answer questions such as:
- "Brent crude rose 6% overnight — which NIFTY 500 stocks are historically most negatively and positively sensitive, and which have declared crude-linked input costs?"
- "USFDA issued an import alert on a plant — which listed company owns it, what share of US revenue does it represent?"
- "A US tariff on Indian textiles was announced — list exposed exporters ranked by US revenue share."
- "Which of my holdings share exposure to the same macro factor?"

---

## 9. GLOBAL EVENT IMPACT ENGINE

An independent pipeline that converts world events into ranked, evidence-backed stock impact assessments.

### 9.1 Pipeline
1. **Ingest** from all sources in Section 7 (news, filings, macro releases, policy, commodity moves, global markets).
2. **Normalise & timestamp:** original publication time (UTC + IST), ingestion time, source, URL, content hash.
3. **Deduplicate & cluster:** near-duplicate detection (embeddings + hashing); cluster articles about the same underlying event; count the event once; track the first credible report.
4. **Credibility scoring:** primary source (exchange filing, regulator, company) > tier-1 wire > established media > secondary aggregators > social. Unverified reports are flagged `UNVERIFIED` and cannot by themselves trigger a trade.
5. **Entity resolution:** map mentions to NSE symbols, sectors, commodities, countries, regulators (handle name variants, subsidiaries, group companies).
6. **Event classification** (Claude, structured output) into the taxonomy in 9.2, with sentiment, novelty (new vs. already known), scope (company / sector / market / global), and expected duration (transient / structural).
7. **Transmission mapping:** traverse the knowledge graph to find first-order (directly named), second-order (suppliers, customers, competitors, peers) and macro-channel (commodity, currency, rates, flows) affected stocks.
8. **Quantification (deterministic):** combine empirical sensitivities (8.4) and historical event-study priors (9.4) to estimate expected direction, magnitude range and horizon. Claude may explain; Python computes.
9. **Priced-in test:** compare expected impact with actual price/volume reaction since the event timestamp (abnormal return vs. sector and market, relative volume). Classify: `NOT_YET_REFLECTED`, `PARTIALLY_REFLECTED`, `FULLY_REFLECTED`, `OVERREACTION`, `CONTRADICTORY_REACTION`.
10. **Output** an `EventImpactAssessment` (schema below), persist it, push to scoring, portfolio and monitoring, and alert if material to a holding or watchlist stock.

### 9.2 Event taxonomy (extensible registry)
- **Company:** results, guidance change, order win/loss, capacity addition, M&A, management change, fraud/governance, litigation, rating action, regulatory action, product approval/recall, plant shutdown/fire, pledge change, block deal, buyback, dividend, stock split/bonus.
- **Sector/policy:** tax/duty change, PLI, price control, export/import ban, licence/auction, regulator circulars, government capex announcements.
- **Macro India:** rate decision, inflation surprise, GDP/IIP/PMI surprise, fiscal announcements, liquidity changes, monsoon outcome.
- **Global macro:** Fed/ECB/BoJ decisions, US inflation/jobs surprises, China stimulus/data, global recession signals, bond yield shocks, dollar moves.
- **Commodities:** supply shocks, OPEC+ decisions, price spikes/crashes.
- **Geopolitical:** conflicts, sanctions, shipping disruptions, tariffs, trade deals, visa policy.
- **Natural/climate:** monsoon deficit/excess, floods, cyclones, heatwaves, pandemics.
- **Market structure:** index rebalancing, F&O ban, surveillance actions, circuit changes, SEBI rule changes.

### 9.3 Transmission channels (hypothesis library — must be validated empirically)
Seed the system with a library of common Indian-market transmission hypotheses, each stored as a rule with direction, affected groups and rationale, e.g.:
- Crude ↑ → oil marketing companies, paints, tyres, aviation, chemicals (input cost pressure); upstream oil producers (realisation benefit); INR pressure.
- INR depreciation → IT services and pharma exporters (revenue tailwind); importers and companies with unhedged foreign debt (headwind).
- RBI rate cut / liquidity easing → banks, NBFCs, housing finance, realty, autos (credit-sensitive demand).
- US yields ↑ / DXY ↑ → FPI outflow risk, pressure on high-valuation stocks and large FPI-owned names.
- Weak/strong monsoon → FMCG rural demand, two-wheelers, tractors, fertilisers, agrochemicals.
- China stimulus / steel output cuts → metals and mining.
- US tech spending, visa policy, US recession risk → Indian IT services.
- USFDA actions → specific pharma companies (plant-level).
- Government capex / defence / railway announcements → capital goods, defence, railway PSUs, cement.
- Shipping disruptions → exporters, freight-sensitive importers, shipping and logistics companies.

**These are starting hypotheses, not truths.** Every rule must be tested with event studies (9.4). Rules without statistically significant historical support are labelled `UNVALIDATED` and receive minimal score weight. The system must track rule performance over time and flag decaying rules.

### 9.4 Event-study engine (deterministic)
- For each event type × company/sector, compute historical abnormal returns (vs. market and sector models) over windows such as [0,+1], [0,+3], [0,+5], [0,+20] trading days, with pre-event drift [-5,-1].
- Report mean, median, hit rate, dispersion, sample size, date range, regime breakdown, and significance (with multiple-testing correction).
- Store results in an `event_study_results` table, versioned.

### 9.5 EventImpactAssessment schema (minimum)
```json
{
  "event_id": "...",
  "event_cluster_id": "...",
  "event_type": "commodity.supply_shock",
  "headline": "...",
  "first_published_at": "ISO-8601 UTC",
  "detected_at": "ISO-8601 UTC",
  "sources": [{"name": "...", "url": "...", "credibility": "primary|tier1|secondary|social", "published_at": "..."}],
  "verification_status": "CONFIRMED|UNVERIFIED|CONFLICTING",
  "scope": "company|sector|market|global",
  "expected_duration": "transient|medium|structural",
  "affected": [
    {
      "symbol": "NSE:XXXX",
      "relationship_path": ["Brent crude", "INPUT_COST_EXPOSURE", "XXXX"],
      "order": 1,
      "expected_direction": "negative",
      "expected_move_range_pct": [-3.0, -0.5],
      "horizon_days": 5,
      "evidence": {"empirical_beta": -0.31, "beta_se": 0.07, "event_study_n": 42, "event_study_mean_pct": -1.4, "rule_status": "VALIDATED"},
      "priced_in_status": "PARTIALLY_REFLECTED",
      "abnormal_return_since_event_pct": -0.8,
      "confidence": "medium"
    }
  ],
  "llm_summary": "...",
  "missing_data": ["..."],
  "model_versions": {"classifier": "...", "rules": "..."}
}
```

---

## 10. MARKET INTELLIGENCE & REGIME ENGINE

Analyse the market environment before evaluating any stock.

**Inputs:** index trends (NIFTY 50/500, BANK NIFTY, midcap/smallcap), breadth, India VIX, FII/DII flows, global overnight markets, GIFT NIFTY (where licensed), USD/INR, DXY, yields, crude, economic calendar, event risk, liquidity conditions.

**Regime classification (deterministic, rules + statistical model, versioned):**
- Trend dimension: Strong Bullish / Weak Bullish / Sideways / Weak Bearish / Strong Bearish
- Volatility dimension: Low / Normal / High / Extreme
- Breadth dimension: Broad / Narrow / Deteriorating
- Risk-on / risk-off global overlay

Claude produces the human-readable narrative of *why* the regime is what it is, citing the deterministic inputs. Store regime history; strategy selection, position sizing multipliers and gate thresholds depend on it. Avoid bullish strategies in bearish/sideways regimes unless a strategy has validated performance in that regime.

---

## 11. SECTOR, INDUSTRY & THEME INTELLIGENCE

- Sector and thematic index performance over 1, 5, 10, 20, 60, 120 sessions
- Relative strength vs. NIFTY 50 and RS momentum (rate of change of RS)
- Sector rotation detection (relative rotation graph style quadrants: leading, weakening, lagging, improving)
- Breadth within sector (% constituents above key DMAs), volume expansion
- Sector earnings growth and revisions, sector valuation vs. history
- Sector-level institutional flows where reliable
- Sector-specific news and policy events from the Event Impact Engine
- Peer-relative performance: stocks outperforming / underperforming their sector
- Theme tracker: detect emerging narratives (policy-driven, technology-driven) using news clustering, and validate with price/volume breadth
- Dashboard: sector heatmap, rotation chart, theme board

---

## 12. HISTORICAL PRICE & BEHAVIOUR ANALYSIS

Coverage target: 1, 3, 5, 10 years where reliable and licensed. Daily, weekly, monthly and intraday.

Analyse returns distribution, volatility (ATR, realised, Parkinson/Garman-Klass), drawdowns, gaps and gap-fill behaviour, support/resistance and pivot zones, breakouts/breakdowns, consolidation and base patterns, seasonality (monthly/quarterly/festive/pre-budget/pre-results), behaviour after results, behaviour by regime, and reaction to macro factors (via 8.4).

Answer stock-specific behavioural questions with statistics, e.g.:
- How often do volume-backed breakouts in this stock follow through?
- What happens after a ≥2% move on ≥2× relative volume?
- How does this stock behave in the 5 days after quarterly results?
- Does it reverse near a historical resistance zone?

Store underlying observations and sample sizes. Apply corporate-action adjustments and retain raw data.

---

## 13. TECHNICAL ANALYSIS ENGINE (DETERMINISTIC)

**Trend:** EMA 9/15/20/50/100/200, SMA 20/50/200, moving-average slope and stacking.
**Momentum:** RSI, MACD, Stochastic RSI, ROC, Momentum.
**Volume:** VWAP (session and anchored), OBV, CMF, relative volume, volume profile (where data permits), delivery-weighted volume.
**Volatility:** ATR, Bollinger Bands, Keltner Channels, historical volatility, squeeze detection.
**Trend strength:** ADX/DMI, Supertrend.
**Price action:** swing highs/lows, HH/HL/LH/LL market structure, support/resistance, demand/supply zones, breakout/breakdown/retest/pullback detection, Fibonacci levels, candlestick patterns (engulfing, pin bar, inside bar, etc.), RSI and MACD divergence.
**Relative strength:** vs. NIFTY, vs. sector, RS rank across universe.
**Multi-timeframe:** monthly/weekly (direction), daily (setup), hourly (confirmation), 15-min (entry), 5-min (precise entry/exit where relevant).

Rules:
- Compute only on **closed** candles for signals; no repainting; no look-ahead.
- Store indicator values with timestamps and indicator version.
- Detect contradictory signals and choppy conditions (e.g., low ADX, whipsaw count) and suppress signals accordingly.
- Unit-test every indicator against reference values.

---

## 14. DERIVATIVES & POSITIONING ANALYSIS

For F&O stocks and indices: OI trends and buildup classification, IV and IV percentile, PCR, OI concentration at strikes (as potential support/resistance), rollover analysis near expiry, basis. Use as **confirming or warning evidence**, not as a standalone trigger. Clearly label data latency.

---

## 15. FUNDAMENTAL & FORENSIC ANALYSIS ENGINE

**Performance:** revenue, EBITDA, PAT, EPS growth (YoY, QoQ, 3Y/5Y CAGR), margins and their trend, ROE, ROCE, ROIC.
**Cash quality:** CFO vs. PAT, FCF, working-capital days (receivables, inventory, payables), capex intensity.
**Balance sheet:** debt/equity, net debt/EBITDA, interest coverage, current ratio, cash, contingent liabilities.
**Valuation:** P/E, forward P/E (if licensed estimates exist), P/B, EV/EBITDA, PEG, dividend yield, FCF yield; vs. peers and vs. own 5–10 year history.
**Governance:** promoter holding trend, pledging, insider transactions, related-party transactions, auditor changes/qualifications, board independence, group-level risks.
**Forensic flags (deterministic scores):** Piotroski F-score, Altman Z-score (adapted where applicable), Beneish M-score, accruals ratio, sudden changes in accounting policies, frequent exceptional items.
**Growth drivers:** order book and order-book-to-revenue, capacity expansion, guidance, market share, new products — extracted by Claude from filings with citations.
**Management credibility tracker:** record management guidance from each earnings call and later compare with delivered results; compute a guidance-accuracy score over time.

Distinguish **company quality** from **trade opportunity**. A great company can be a poor trade (overvalued, technically weak, event risk), and vice versa.

All fundamentals must be point-in-time; never use a figure before its publication date in any simulation.

---

## 16. EARNINGS & RESULTS INTELLIGENCE

- Results calendar with pre-results risk flags
- On results release: extract figures from the filing (deterministic parsing of XBRL where available; Claude-assisted extraction from PDFs, then validated with arithmetic consistency checks)
- Compare actual vs. consensus (if licensed), vs. previous quarter, vs. year-ago, vs. management guidance
- Earnings call transcript analysis: guidance changes, tone shift vs. previous calls, key risks mentioned, analyst concerns, evasive answers
- Post-results reaction analysis and post-earnings drift statistics
- Positive results must **not** automatically produce BUY; compare against expectations, valuation, guidance and actual market reaction

---

## 17. INSTITUTIONAL & SMART-MONEY ANALYSIS

FII/DII cash flows (provisional vs. final), sector FPI flows, bulk/block deals, promoter transactions, mutual fund holding changes, shareholding pattern changes, delivery % anomalies, unusual volume, F&O positioning. Label every datum with its actual publication time and latency class. Never present delayed or end-of-day data as live. Never fabricate.

---

## 18. CORPORATE EVENTS & CALENDAR ENGINE

Maintain a unified calendar: results, AGMs, board meetings, dividends and ex-dates, splits, bonus, rights, buybacks, M&A, demergers, lock-in expiries (IPO anchor/promoter), index rebalancing, F&O expiry, F&O ban entries, RBI MPC, Budget, Fed/US CPI, major policy dates, NSE holidays and special sessions.

Compute event risk per stock (expected volatility from historical event behaviour). Enforce configurable blackout rules (e.g., no new swing position within N days before results unless the strategy is validated for event trades). Flag existing positions exposed to upcoming events.

---

## 19. QUANTITATIVE RESEARCH ENGINE

Calculate: correlations (stocks, sectors, factors), rolling beta, alpha, rolling volatility, Sharpe, Sortino, Calmar, max drawdown, win rate, average R-multiple, expectancy, profit factor, recovery factor, target-before-stop probability, momentum persistence, mean-reversion half-life, breakout success rates, gap follow-through probability, regime-conditional performance, factor exposures (market, size, value, momentum, quality, low-vol where computable).

Statistical standards:
- Every probability includes n, date range, regime breakdown, strategy version, assumptions and a confidence interval (e.g., Wilson interval for proportions, bootstrap for expectancy).
- Minimum sample sizes configurable per strategy (default ≥ 100 trades for validation; below that, label `INSUFFICIENT_SAMPLE`).
- Correct for multiple testing when scanning many setups/parameters (e.g., Benjamini-Hochberg; report deflated Sharpe where appropriate).
- Track **calibration** of all probability/confidence outputs (Brier score, reliability curves) once outcomes exist.

Required phrasing style for evidence:
> "Similar breakout setups in this stock universe had a 61% target-before-stop rate (95% CI 52–69%) over 118 qualifying observations from 2019–2026, mostly in Weak/Strong Bullish regimes, average R 1.7 after costs. This is a historical estimate, not a prediction."

---

## 20. MULTI-STRATEGY FRAMEWORK

Plugin-based strategy registry; new strategies are added without changing core code.

Initial strategies (each a separate, versioned module):
1. EMA 9/15 crossover (trend-following, with regime and structure filters)
2. VWAP breakout (intraday momentum)
3. Opening Range Breakout
4. Supertrend continuation
5. RSI divergence reversal
6. Bollinger Band squeeze expansion
7. Keltner Channel + RSI mean reversion
8. Volume breakout
9. Relative strength leaders (sector + stock RS)
10. Trend pullback
11. Support/resistance breakout with retest
12. Gap-and-go
13. N-shape price action setup
14. *(Research candidates, implement after core is stable)* Post-earnings announcement drift; event-driven reaction (from Event Impact Engine, only for `VALIDATED` rules); sector rotation momentum

Each strategy must define: hypothesis, entry rules, exit rules, initial stop, targets, trailing rules, time stop, timeframes, regime suitability, liquidity requirements, event-blackout behaviour, parameters with allowed ranges, minimum sample requirement, current validation status, and version history.

Strategy states: `DRAFT → BACKTESTED → OOS_VALIDATED → PAPER_TRADING → PAPER_VALIDATED → LIVE_ELIGIBLE → LIVE → DEGRADED → RETIRED`. Only `LIVE_ELIGIBLE`/`LIVE` strategies can produce live orders. Never combine strategies indiscriminately; the Strategy Selection Engine picks validated strategies suited to the current regime.

---

## 21. SCANNER, GATES & SCORING ENGINE

### 21.1 Hard gates (applied before scoring; any failure → reject with reason)
- Data quality: fresh, complete, consistent data (Data Quality Agent pass)
- Liquidity: minimum median traded value, maximum impact cost/spread
- Surveillance: not in ASM/GSM/ESM/T2T (configurable), not suspended, not in F&O ban (for F&O-related trades)
- Circuit: not locked at circuit; distance from band sufficient
- Event blackout rules
- Governance red flags (e.g., severe forensic score, recent auditor resignation) unless explicitly overridden by config
- Manipulation-risk flag (abnormal social hype + abnormal volume in low-liquidity names)

### 21.2 Stage 1 — fast quantitative screen (Python, full universe)
Trend, momentum, relative strength, volume, volatility suitability, breakout proximity, sector strength, event-impact flags. Shortlist ~20–30 candidates (configurable).

### 21.3 Stage 2 — deep research (shortlist only)
All specialist agents and deterministic engines run; outputs combined into the opportunity score.

### 21.4 Opportunity score (0–100, configurable weights, versioned)
| Component | Initial weight |
|---|---|
| Technical setup strength | 20 |
| Historical/statistical validation of the setup | 20 |
| Market regime & sector strength | 15 |
| Global/macro event impact alignment | 10 |
| Fundamental quality & forensic health | 10 |
| News & corporate event sentiment | 10 |
| Institutional/positioning evidence | 7.5 |
| Liquidity & volatility suitability | 7.5 |

Each component score is computed deterministically from structured agent outputs (sub-scores with documented formulas). Weights must be validated out-of-sample and per regime before being trusted. Store the full score breakdown for every stock, every run.

Classifications: 85–100 High priority · 75–84 Strong · 65–74 Watchlist · 50–64 Weak · <50 Reject.

**A high score never authorises a trade.** Opportunity ranking is separate from trade eligibility, which requires a validated strategy entry, risk approval and execution checks.

---

## 22. MULTI-AGENT AI ARCHITECTURE

### 22.1 Agents
Deterministic engines are marked [D]; Claude-powered agents are marked [AI]; hybrids [D+AI].

1. Data Quality Agent [D] — freshness, gaps, outliers, cross-source consistency, corporate-action sanity
2. Market Intelligence Agent [D+AI] — regime + narrative
3. Global Macro Agent [D+AI] — overnight global markets, rates, FX, central banks, cross-asset signals
4. Geopolitical & Policy Agent [AI] — conflicts, sanctions, trade policy, Indian government/regulator actions
5. News Intelligence Agent [AI] — classification, entity resolution, credibility, dedup support
6. Global Event Impact Agent [D+AI] — runs Section 9 pipeline; AI explains, D quantifies
7. Supply-Chain & Exposure Agent [AI] — builds/maintains the knowledge graph from filings with citations
8. Sector & Theme Agent [D+AI]
9. Technical Analysis Agent [D] (AI only for explanation text)
10. Derivatives & Positioning Agent [D]
11. Fundamental & Forensic Agent [D+AI]
12. Earnings & Results Agent [D+AI]
13. Institutional Activity Agent [D]
14. Corporate Events Agent [D]
15. Quantitative Research Agent [D]
16. Strategy Selection Engine [D]
17. Portfolio Intelligence Agent [D+AI]
18. **Devil's Advocate (Red Team) Agent [AI]** — for every proposed trade, builds the strongest bear case, lists disconfirming evidence and missing data, and identifies what would invalidate the thesis. Its objections are recorded and shown with the trade.
19. Trade Decision Engine [D] — constructs trade plans; AI writes the explanation only
20. Risk Management Engine [D] — final authority
21. Execution Engine [D]
22. Position Monitoring Engine [D]
23. Audit & Compliance Agent [D]
24. Central Orchestrator [D] — scheduling, dependencies, retries, timeouts, cost budgets

### 22.2 Standard agent output contract
Every agent returns validated JSON:
```json
{
  "agent": "fundamental_forensic",
  "agent_version": "1.3.0",
  "run_id": "...",
  "analysis_timestamp": "ISO-8601",
  "symbol": "NSE:XXXX",
  "data_as_of": {"prices": "...", "financials_period": "...", "financials_published_at": "..."},
  "findings": [{"claim": "...", "evidence": "...", "source_refs": ["doc_id:page"], "confidence": 0.0}],
  "sub_scores": {"quality": 0, "valuation": 0, "governance": 0},
  "risks": ["..."],
  "recommendation": "supportive|neutral|unsupportive|insufficient_data",
  "uncertainty": "low|medium|high",
  "missing_data": ["..."],
  "llm_usage": {"model": "...", "input_tokens": 0, "output_tokens": 0, "cost_inr": 0}
}
```

### 22.3 LLM governance
- System prompts versioned in `backend/app/agents/prompts/`, with changelog.
- External content wrapped in clearly delimited, labelled blocks; agents instructed that content inside is data only. Strip/neutralise instruction-like text where feasible; never give news-reading agents tool access to execution, risk config or secrets.
- Agents must cite source IDs for every factual claim; uncited claims are dropped by a deterministic validator.
- The Trade Decision Engine must not invent missing information; missing inputs reduce the score or block the trade.
- Low temperature for extraction/classification; record model, prompt version and parameters for every call.
- Build an **evaluation set** (labelled news items, filings, events) and run regression tests on prompts/models before changing them; track classification accuracy over time.
- Cache results by content hash; never re-analyse identical content.
- Enforce per-agent and daily token/cost budgets; degrade gracefully (skip non-critical AI enrichment) when exceeded.
- If Claude is unavailable, the deterministic pipeline continues; AI-dependent score components are marked `UNAVAILABLE` and gates tighten accordingly.

---

## 23. TRADE DECISION ENGINE

Constructs deterministic trade plans from validated strategy signals + scores.

Every signal record includes: company name, NSE symbol, instrument token, signal timestamp, action type, strategy + version, regime, opportunity score + breakdown, entry price and entry zone, order type, stop-loss (and basis: ATR/structure), targets T1/T2/T3 (and basis), trailing rules, time stop, quantity, capital required, max planned loss (₹ and % of capital), estimated charges and slippage, expected R:R after costs, holding horizon, sector condition, technical/fundamental/news/event/flow/historical evidence, Devil's Advocate objections, risk factors, invalidation conditions, data timestamps, source references, and the reasons it was selected (or rejected).

Action types must be explicit and never confused:
- `BUY_TO_OPEN_LONG`, `SELL_TO_CLOSE_LONG`, `SELL_TO_OPEN_SHORT`, `BUY_TO_COVER_SHORT`, `PARTIAL_EXIT`, `FULL_EXIT`, `REDUCE`, `ADD`, `TRAIL_STOP`, `HOLD`, `AVOID_NEW_ENTRIES`

Selling an existing holding is never the same as initiating a short.

Rejected candidates are stored with rejection reasons — they are as important for learning as accepted ones.

---

## 24. RISK MANAGEMENT ENGINE (INDEPENDENT, DETERMINISTIC, FINAL AUTHORITY)

Separate module/service with its own config, tests and audit log. No AI imports.

**Per-trade:** max risk per trade (default 0.5% of capital), max allocation per stock, minimum R:R after costs, max spread/impact cost, slippage allowance, minimum liquidity (quantity ≤ configurable % of average traded volume).
**Portfolio:** max open positions, max sector exposure, max theme exposure, correlation cluster limits, max aggregate exposure to a single macro factor (e.g., total crude sensitivity, total INR sensitivity), max gross exposure, max overnight exposure.
**Loss limits:** max daily loss, max weekly loss, max monthly loss, max drawdown from equity peak, max consecutive losses → automatic cooldown / mode downgrade to paper.
**Event rules:** results blackout, macro-event (RBI/Budget/FOMC) exposure caps, F&O expiry rules.
**India-specific market rules (verify current values from official sources):** circuit/price bands, MIS auto square-off times, T+1 settlement, lot sizes, tick sizes, freeze quantities, margin requirements, pre-open session behaviour.
**Charges model:** brokerage, STT, exchange transaction charges, SEBI fees, stamp duty, GST, DP charges — implemented as a versioned, tested calculator with values loaded from config and verified against current official schedules.
**Kill switch:** dashboard + Telegram command + CLI; cancels pending orders, blocks new orders, optionally exits all positions per configured policy; requires explicit re-arming.

**Position sizing:**
```
risk_amount   = capital × risk_per_trade_pct × regime_multiplier
per_share_risk = |entry − stop| + estimated_per_share_costs
quantity       = floor(risk_amount / per_share_risk)
then constrain by: available funds, max allocation, liquidity cap, lot size, sector/correlation/factor limits
```
Example: capital ₹2,00,000, risk 0.5% → ₹1,000; entry ₹500, stop ₹490 → ~100 shares before costs (slightly fewer after costs).

**Never:** increase size to recover losses; average down automatically; move a stop farther away unless a validated strategy rule explicitly allows it; let any agent alter limits.

Every order request must receive a signed `RiskDecision` (approved/rejected + every rule evaluated + values) before reaching any broker.

---

## 25. PORTFOLIO INTELLIGENCE

From Zerodha: holdings, positions, average prices, funds/margins, realised/unrealised P&L, open orders, trade book.

Analyse: stock/sector/theme allocation, concentration, correlation clusters, portfolio beta, **aggregate macro-factor exposure** (portfolio sensitivity to crude, INR, rates, US tech, VIX), event exposure calendar, drawdown, capital utilisation, dividend income, tax-lot view (holding periods relevant for STCG/LTCG — informational; verify current tax rules).

Per-holding recommendations: HOLD, ADD (only if a validated entry exists — never averaging down automatically), REDUCE, PARTIAL EXIT, FULL EXIT, TRAIL STOP — each with evidence.

Before any new position: compare with existing holdings; reject or downsize if it unnecessarily increases correlated or factor risk.

When a global event hits (Section 9), immediately compute its estimated impact on the current portfolio and alert.

---

## 26. BACKTESTING ENGINE

Event-driven backtester (not vectorised-only) sharing strategy, sizing, risk and charges code with live/paper.

Supports: multiple stocks, strategies, timeframes, parameter sets, regimes; realistic fills (next-bar or intrabar rules documented), slippage models, partial fills, liquidity caps, circuit-lock handling (cannot exit at a locked circuit), gap-through-stop handling, full charges and taxes.

Prevents: look-ahead bias, survivorship bias (point-in-time index constituents including delisted stocks), data leakage, overfitting, incorrect corporate actions, future financial data leakage, news leakage (news usable only after its timestamp).

Validation: in-sample / out-of-sample splits, walk-forward analysis, parameter sensitivity heatmaps, regime-segmented results, Monte Carlo on trade sequences, multiple-testing correction, deflated Sharpe where relevant.

Metrics: total/annualised return, net P&L after costs, win rate, profit factor, average win/loss, expectancy, max drawdown and duration, Sharpe, Sortino, Calmar, recovery factor, consecutive losses, exposure time, turnover, cost drag, slippage.

Every backtest is stored with strategy version, parameters, data snapshot ID, code commit hash and random seed — fully reproducible. Never approve a strategy based on its best historical result.

---

## 27. PAPER TRADING ENGINE & VALIDATION GATES

Live market data → identical decision/risk path → simulated broker with realistic fills, slippage, charges, partial fills, stops, targets, trailing and time exits. Track predicted vs. simulated execution, strategy-wise and regime-wise performance; compare multiple strategies simultaneously; daily reports.

**Live-eligibility gates (configurable defaults; all must pass, then I approve explicitly):**
- Backtest: OOS-validated, ≥ 100 trades, positive expectancy after costs with CI lower bound > 0
- Paper: ≥ 60 trading days and ≥ 50 trades for the strategy
- Paper performance within tolerance of backtest expectations (no statistically significant degradation)
- Max paper drawdown within limit
- Zero unresolved reconciliation or data-integrity incidents in the last N days
- Compliance checklist (Section 35) completed

---

## 28. ZERODHA KITE CONNECT INTEGRATION

Use the current official Kite Connect documentation and `pykiteconnect`. Verify current pricing, plans, rate limits, historical-data access, and any static-IP / order-tagging / algo-registration requirements before implementation.

Support: official login flow (request token → access token; daily session handling as per current rules), instrument master sync (daily), historical data, WebSocket streaming (modes: LTP/quote/full), holdings, positions, margins/funds, orders (place, modify, cancel), order history, trades, GTT orders (for protective stops on delivery positions where appropriate), postbacks/order updates.

Implement: secure token storage (encrypted, server-side only), rate-limit handling with token buckets, exponential backoff only for idempotent/safe operations, WebSocket auto-reconnect with resubscription and gap backfill, idempotent order intents (unique intent ID → at most one broker order; use order tags), order-state machine, partial-fill handling, rejection handling with reason codes, reconciliation of orders/positions/holdings with internal state at startup, periodically, and after any uncertainty.

Rules:
- Never assume an order succeeded because the API call returned; confirm via order status/trades.
- On ambiguous outcomes (timeouts), query before retrying — never blindly resubmit.
- Do not store broker passwords or TOTP secrets; do not automate credential entry in ways the broker prohibits.
- Never expose API keys, secrets or access tokens to Claude, logs, or the frontend.
- Live trading disabled by default; PAPER is the default mode.

---

## 29. POSITION MONITORING ENGINE

Runs continuously during market hours, fully independent of the LLM.

Monitors: live price vs. stop/targets, VWAP, volume anomalies, sector and index moves, volatility spikes, new material events affecting the stock (from Section 9), order status and fills, broker-side protective orders.

Supports: initial stops, trailing stops (ATR/structure/chandelier per strategy rules), partial profit booking, time-based exits, invalidation exits, end-of-day square-off for intraday, event-driven risk reduction per predefined rules.

Use broker-side protective orders (SL / SL-M / GTT as appropriate and as currently supported) so positions remain protected if NEXUS goes down.

Recovery procedures: WebSocket failure → fallback polling + alert; server restart → reconcile before any new action; API timeout → query state; order-state uncertainty → freeze new entries for that symbol until resolved; stale data → block new entries and alert.

---

## 30. HUMAN-IN-THE-LOOP APPROVAL

In Assisted Execution mode, each risk-approved trade appears in the dashboard approval queue with the full trade card (thesis, evidence, red-team objections, risk decision, charges). Approval requires an authenticated dashboard action; approvals expire after a configurable time or if price moves beyond the entry zone. Telegram may notify and deep-link to the approval page; if Telegram approval is ever enabled, it must use authenticated, signed, single-use confirmations and be off by default.

---

## 31. DASHBOARD (REACT + TYPESCRIPT)

All screens use real backend data. Empty states say "no data" — never placeholder numbers. Show data timestamps and latency labels everywhere.

1. **Command Centre** — portfolio value, daily/weekly/monthly P&L, open positions, available capital, regime, mode, system health, kill switch
2. **Global Event Monitor** — live stream of classified events worldwide, credibility, affected Indian stocks, priced-in status, portfolio impact
3. **Macro & Cross-Asset** — global indices, yields, DXY, USD/INR, commodities, central-bank calendar, India macro releases vs. expectations
4. **Market Intelligence** — NIFTY/BANK NIFTY/VIX, breadth, FII/DII, regime history and narrative
5. **Sector & Theme Hub** — heatmap, rotation chart, theme board, sector news
6. **Stock Finder** — scan results, scores and breakdowns, gates passed/failed, watchlist, rejected list with reasons, filters
7. **Stock Research Page** — charts with indicators, technical summary, fundamentals & forensic scores, earnings history and guidance tracker, exposure map (knowledge-graph view), macro sensitivities, events, news timeline with price reaction, institutional data, historical setup statistics, AI research report, red-team case, trade setup
8. **Knowledge Graph Explorer** — query and visualise company–commodity–country–policy relationships
9. **Signals** — all signals by action type with full trade cards
10. **Approval Queue** — pending trades for Assisted Execution
11. **Portfolio** — holdings, positions, allocation, correlation clusters, factor exposure, event exposure
12. **Strategy Laboratory** — registry and states, backtests, walk-forward, sensitivity, regime breakdown, live vs. backtest drift
13. **Paper Trading** — simulated orders, positions, trades, performance
14. **Orders** — status, executions, rejections, partial fills, reconciliation status
15. **Research Reports** — pre-market, intraday, post-market, weekly reviews, event reports
16. **Risk Centre** — limits and utilisation, violations, drawdown, cooldowns, kill switch
17. **Data Health** — per-source freshness, gaps, errors, latency, LLM usage and cost
18. **Audit Log** — searchable decision and execution history
19. **Settings** — Zerodha connection, mode, capital, risk preferences (changes logged and confirmed), universe, strategies, notification rules, LLM budget

---

## 32. TELEGRAM NOTIFICATIONS

Alerts: pre-market report, market close report, high-priority opportunities, signals (by action type), approvals pending, order placed/filled/partially filled/rejected, stop/target hits, trailing updates, exits, material global events affecting holdings/watchlist, risk-limit breaches, kill switch events, data-feed failures, WebSocket disconnections, system errors, daily P&L.

Trade alert format:
```
Mode: PAPER | ASSISTED | AUTO
Stock: NAME (NSE:SYMBOL)
Action: BUY_TO_OPEN_LONG
Strategy: name vX.Y
Entry: ₹ / zone
Stop-loss: ₹
Targets: T1 / T2 / T3
Quantity:
Risk: ₹ (x% of capital)
Reward/Risk (after costs):
Score: /100
Key evidence: (2–3 lines)
Global/News impact:
Sector condition:
Red-team concern:
Data as of:
Link: dashboard research page
```
Rate-limit and de-duplicate alerts. Telegram is a notification channel, never the source of truth for execution state.

---

## 33. DAILY AUTOMATED WORKFLOW (IST, holiday-aware, all times configurable)

Driven by an NSE trading calendar (holidays, special sessions, Muhurat trading). Never hardcode a fixed schedule without the calendar.

**Overnight / early morning (global sweep):** ingest US/Europe close, US futures, Asian open, commodities, FX, yields, overnight news and filings; run Event Impact Engine; batch AI research on watchlist (Batches API).
**Pre-market (~07:30–09:15):** health checks, token/session validation, instrument sync, data quality checks, GIFT NIFTY (if licensed), regime pre-assessment, portfolio event exposure, pre-market report, watchlist; pre-open session analysis 09:00–09:15.
**Market hours (09:15–15:30):** stream data, update regime intraday, rolling scans on candle closes, deep research on new shortlist entries, signal generation, red-team review, risk approval, paper/assisted/auto execution per mode, position monitoring, continuous event monitoring, alerts.
**Post-market (15:30 onwards):** closing prices, end-of-day data (delivery, bulk/block deals, FII/DII when published), reconciliation, P&L, journal updates, signal outcome evaluation, strategy metrics and drift checks, calibration updates, daily report, next-session watchlist.
**Weekly/monthly:** strategy reviews, sensitivity re-estimation, knowledge-graph refresh, event-study refresh, rule-performance review, backups verification.

---

## 34. LEARNING & IMPROVEMENT LOOP (CONTROLLED)

Record for every signal (accepted and rejected): market and regime context, event context, indicator values, scores, evidence, red-team objections, plan, actual execution, costs, outcome, holding period, exit reason, MAE/MFE.

Analyse: which strategies/regimes work, false-breakout patterns, which evidence components actually predict outcomes (feature attribution on score components), event-rule hit rates, agent accuracy (news classification, impact direction), calibration of confidence labels, execution quality (slippage trends), live vs. backtest divergence.

The system may propose parameter or weight changes and test them, but **never** silently modifies a live strategy, score weight, rule or risk limit. All changes: versioned → backtested → OOS/walk-forward validated → paper-validated → explicitly approved → deployed with rollback path.

---

## 35. SECURITY, RELIABILITY & COMPLIANCE

**Security:** encrypted secrets, no secrets in code/logs/frontend/LLM context, authenticated dashboard (strong auth, optional 2FA), role-based access if multi-user later, input validation, CORS and rate limiting, dependency scanning, separate dev/paper/prod environments and credentials.
**Reliability:** health checks, structured logs, metrics and alerting, automatic restarts, idempotency everywhere, persistent state, graceful degradation, database backups with tested restores, chaos-style tests for failure modes (broker down, WebSocket drop, DB restart, LLM outage, stale feed).
**Protect against:** stale/incorrect prices, missing candles, duplicate signals/orders, partial executions, crashes mid-order, LLM hallucinations, prompt injection, data-vendor outages, clock drift (use NTP; store UTC).
**Compliance (research and verify current rules before Phase 12):**
- SEBI framework for retail investor participation in algorithmic trading and the corresponding NSE/BSE implementation circulars (algo identification/registration, order tagging, order-per-second thresholds, static IP requirements, broker responsibilities)
- Zerodha's current API terms, algo policies and any approval requirements
- Exchange rules on order types, price bands, surveillance
- Data licence terms for every source
- Applicable tax and charges rules (configurable, verified)
- Keep the system personal-use; do not distribute signals or execution to others without separate regulatory compliance
Produce `docs/COMPLIANCE_CHECKLIST.md` with citations to official sources and a dated verification log.

---

## 36. DATA SOURCE EVALUATION (TO BE RESEARCHED — DO NOT ASSUME)

For each data domain in Section 7, research and compare candidates on: official/licensed status, API availability, historical depth, latency, reliability, coverage of NSE universe, terms of use, and cost (₹/month). Candidates to evaluate include (verify each; do not treat as recommendations):

- **Market data:** Zerodha Kite Connect; licensed NSE data vendors; other Indian market data APIs
- **Exchange disclosures:** NSE and BSE official announcement feeds/APIs and their terms
- **Fundamentals/estimates:** filings (XBRL), licensed Indian fundamental datasets (e.g., CMIE Prowess, Capitaline, ACE Equity, Trendlyne/Screener/Tickertape data offerings if licensable)
- **Global markets & macro:** FRED, official central bank and statistics sites (RBI DBIE, MOSPI), licensed global data APIs
- **News:** licensed news APIs, publisher RSS feeds where terms allow, GDELT for global event monitoring
- **Commodities/FX:** exchange data, licensed providers
- **Pharma regulatory:** USFDA public databases
- **Weather:** IMD official releases
- **LLM:** Anthropic Claude API (current models, pricing, rate limits, batch and caching features)
- **Notifications:** Telegram Bot API

Deliver a matrix showing: free vs. paid, what Phase 1–9 can achieve with **free/low-cost** sources only, and which paid sources add the most value per rupee. Recommend a phased budget (Starter / Standard / Professional).

---

## 37. PROJECT STRUCTURE (STARTING POINT — IMPROVE IF JUSTIFIED)

```
nexus-ai/
├── backend/
│   ├── app/
│   │   ├── api/                 # FastAPI routers
│   │   ├── core/                # config, logging, security, event bus, calendar, clock
│   │   ├── db/                  # session, models, repositories
│   │   ├── schemas/             # Pydantic contracts (shared)
│   │   ├── ingestion/           # one connector per source (plugin registry)
│   │   ├── data_quality/
│   │   ├── market_data/         # ticks, candles, corporate actions
│   │   ├── knowledge_graph/     # entities, relationships, sensitivities
│   │   ├── events/              # event pipeline, taxonomy, transmission rules, event studies
│   │   ├── indicators/
│   │   ├── technical/
│   │   ├── derivatives/
│   │   ├── fundamentals/        # incl. forensic scores, earnings
│   │   ├── flows/               # institutional activity
│   │   ├── macro/               # India + global macro, regime
│   │   ├── sectors/             # sectors and themes
│   │   ├── quant/               # statistics, calibration
│   │   ├── strategies/          # registry + one module per strategy
│   │   ├── scanner/             # gates, stage 1, scoring
│   │   ├── agents/              # Claude agents, prompts/, evals/
│   │   ├── orchestrator/
│   │   ├── decision/            # trade decision engine
│   │   ├── risk/                # independent; no AI imports
│   │   ├── portfolio/
│   │   ├── brokers/             # BrokerInterface, paper_broker, zerodha_broker
│   │   ├── execution/
│   │   ├── monitoring/
│   │   ├── backtesting/
│   │   ├── learning/
│   │   ├── audit/
│   │   ├── notifications/
│   │   └── main.py
│   ├── tests/  (unit/, integration/, property/, fixtures/ — fixtures only in tests)
│   ├── migrations/
│   └── pyproject.toml
├── frontend/src/ (pages/, components/, features/<screen>/, charts/, api/, hooks/, App.tsx)
├── docs/ (MASTER_SPEC.md, ARCHITECTURE.md, ASSUMPTIONS.md, DATA_SOURCES.md, API_INVENTORY.md,
│          DB_SCHEMA.md, STRATEGIES/, COMPLIANCE_CHECKLIST.md, RUNBOOKS/, ADR/)
├── infrastructure/ (docker/, compose files per environment, monitoring/)
├── scripts/
├── docker-compose.yml
├── .env.example
├── README.md · CLAUDE.md · TODO.md · CHANGELOG.md
```

---

## 38. DATABASE SCHEMA — MINIMUM DOMAINS

Design with migrations; TimescaleDB hypertables for time series; every fact table carries `source`, `published_at`, `ingested_at`, and version fields where relevant.

instruments · instrument_history (symbol changes, listings, delistings) · index_constituents (point-in-time) · candles_{tf} · ticks (optional/retention-limited) · corporate_actions · market_breadth · derivatives_oi · option_chain_snapshots · surveillance_lists · trading_calendar · financial_statements (point-in-time, versioned) · ratios · forensic_scores · estimates · shareholding · institutional_flows · bulk_block_deals · mf_holdings · macro_series · macro_releases (actual vs. expected) · commodity_prices · fx_rates · global_indices · documents (raw store refs, hashes) · document_chunks (pgvector) · news_items · event_clusters · events · event_impacts · event_study_results · transmission_rules (+ performance) · kg_entities · kg_relationships · kg_claims · factor_sensitivities · regimes · sector_metrics · themes · indicator_values · agent_runs · agent_outputs · llm_calls (usage/cost) · scan_runs · candidate_scores (with breakdown) · strategies · strategy_versions · strategy_states · backtests · backtest_trades · signals · rejections · redteam_reviews · risk_configs (versioned) · risk_decisions · order_intents · orders · order_events · trades · positions · holdings_snapshots · reconciliation_runs · paper_accounts · journal_entries · signal_outcomes · calibration_metrics · alerts · approvals · audit_log (append-only) · system_health · data_quality_incidents

---

## 39. DEVELOPMENT ROADMAP

| Phase | Scope | Exit criteria |
|---|---|---|
| 0 | Research & architecture (Section 42) | Deliverables approved by me |
| 1 | Foundation: repo, Docker, config, logging, DB + migrations, event bus, calendar, auth, CI, React shell | Health checks green; CI runs tests |
| 2 | Zerodha integration (read-only): login flow, instruments, historical data, WebSocket, holdings/positions/funds | Real data flowing; reconnect tested |
| 3 | Data platform: historical backfill, corporate actions, data quality agent, Data Health screen | Gap/outlier reports; point-in-time stamping verified |
| 4 | Technical, derivatives, sector/theme, regime engines | Indicators match references; regime history stored |
| 5 | Fundamentals, forensic, earnings, flows, corporate events calendar | Point-in-time tests pass |
| 6 | News ingestion, dedup, entity resolution, classification (AI), LLM governance + eval set | Eval accuracy targets met; injection tests pass |
| 7 | Knowledge graph + factor sensitivities + Global Event Impact Engine + event studies | Graph queries in 8.5 answered with evidence |
| 8 | Quant engine + strategy framework + backtester | Reproducible backtests; bias tests pass |
| 9 | Agents + orchestrator + red team + scanner + scoring + trade decision engine | End-to-end research run produces auditable signals |
| 10 | Risk engine + portfolio intelligence + charges calculator | 100% risk-rule test coverage; property tests pass |
| 11 | Paper trading + journal + learning loop + Telegram | Multi-week paper run without integrity incidents |
| 12 | Full dashboard | All screens on real data |
| 13 | Production hardening: security, monitoring, chaos tests, backups, runbooks, compliance checklist | Failure drills pass; checklist verified |
| 14 | Assisted Execution (Mode 4), small capital, strict limits | Reconciliation clean; I approve |
| 15 | Autonomous Execution (Mode 5) for gated strategies only | Validated track record + my explicit approval |

Real-money execution is not enabled before Phase 14.

---

## 40. TESTING & VALIDATION STRATEGY

- **Unit tests** for every indicator, statistic, score formula, sizing rule, charges calculation and risk rule (reference values, edge cases).
- **Property-based tests** (Hypothesis) for sizing and risk: quantity never exceeds limits; risk never exceeds configured maximum; no order without RiskDecision.
- **Point-in-time tests:** assert no feature uses data with `published_at` after decision time.
- **Backtest bias tests:** deliberately leaky strategies must be detected; survivorship test with delisted names.
- **Integration tests** with Zerodha sandbox-like recorded responses (fixtures live only in `tests/`); live read-only smoke tests.
- **Failure-mode tests:** WebSocket drop, API timeout during order placement, duplicate submission attempts, restart with open positions, stale data, LLM outage, malformed news, prompt-injection payloads in news/PDFs.
- **LLM evaluations:** labelled datasets for classification, entity resolution, impact direction, extraction accuracy; regression-tested on any prompt/model change.
- **End-to-end paper simulations** replaying historical days (market + news) through the full pipeline.
- **Performance tests:** scan of full universe within target latency; WebSocket throughput.

---

## 41. STRICT DEVELOPMENT RULES FOR CLAUDE CODE

1. Inspect the existing directory first; never overwrite files without reading them.
2. Keep `CLAUDE.md` (architecture + rules), `README.md`, `TODO.md`, `CHANGELOG.md`, `docs/API_INVENTORY.md`, `docs/DATA_SOURCES.md`, `docs/ASSUMPTIONS.md` and strategy version history continuously updated.
3. Write Architecture Decision Records (`docs/ADR/`) for significant choices.
4. Build one module at a time; explain each module's purpose before building it.
5. Type hints everywhere; Pydantic validation at every boundary; mypy/ruff clean.
6. Tests for all financial calculations and risk rules before marking a module done.
7. Use official docs for every external API; record doc URLs and the date checked.
8. No hardcoded secrets; `.env.example` only with placeholders.
9. No fake or mock data in production paths; test fixtures stay in `tests/`.
10. Clearly report missing APIs/data; do not claim an integration works until tested against the real service.
11. Error handling, structured logging and metrics in every critical module.
12. Database changes only via migrations.
13. Every trade decision and order must be fully auditable and reproducible.
14. Never enable live trading, change risk settings, or modify production strategies without my explicit instruction.
15. Ask before destructive actions (dropping tables, deleting data, force pushes).
16. Avoid unnecessary dependencies; justify each new one.
17. When something is not possible (data unavailable, licence prohibits, API limitation), say so and propose an alternative instead of pretending.
18. Commit in small, logical units with clear messages.

---

## 42. FIRST TASK — DO NOT WRITE IMPLEMENTATION CODE YET

Produce the following, saved under `docs/`, then stop and wait for my review:

1. **Specification analysis** — summary of the system as you understand it; ambiguities and contradictions.
2. **Gap & risk analysis** — missing requirements, technical limitations, data gaps, cost risks, regulatory issues, and anything in this spec that is infeasible or unwise, with alternatives.
3. **Current documentation research** (with links and date checked) — Zerodha Kite Connect (auth flow, pricing, historical data access, rate limits, WebSocket limits, GTT, order tagging, static IP and algo rules); Anthropic Claude API (current models, pricing, structured outputs, tool use, prompt caching, batch API, rate limits); NSE/BSE official data access and terms; SEBI and exchange retail algo-trading requirements currently in force; Telegram Bot API.
4. **Data source matrix** for every domain in Section 7 — provider options, access type, licensing, latency, history, limitations, monthly cost in ₹; a free-only path vs. paid upgrades; Starter/Standard/Professional budgets.
5. **System architecture** — component diagram (Mermaid), data flow for (a) a global event → portfolio alert, (b) a scan → signal → risk → paper order, (c) a live order lifecycle with reconciliation.
6. **Database schema** — ERD (Mermaid) and table definitions for Section 38.
7. **Module dependency diagram** (Mermaid).
8. **Agent specifications** — for each agent: inputs, outputs (JSON schema), deterministic vs. AI parts, model choice, prompt outline, failure behaviour, cost estimate.
9. **Scoring formulas** — exact sub-score formulas for each component in 21.4.
10. **Risk rule catalogue** — every rule, default value, rationale, and test approach.
11. **Development roadmap** — milestones, estimated effort, dependencies, exit criteria (refine Section 39).
12. **Testing & validation plan** (refine Section 40).
13. **Estimated running costs** — data, LLM (per day at expected volumes), hosting.
14. **Critical decisions for me** — only the genuinely blocking ones (maximum 5 at a time), each with your recommended default.

Rules for this task:
- Do not ask me dozens of questions; use the defaults in Section 4, document assumptions, and ask progressively.
- Do not claim certainty about current prices, rules or API behaviour without citing the official source you checked.

---

## 43. FINAL SUCCESS CRITERIA

NEXUS AI is successful only when it can:

1. Connect to Zerodha via the official authentication process and stream real market data.
2. Ingest, timestamp and quality-check data across the 360° information universe that is legally available.
3. Detect a material event anywhere in the world and, within minutes, identify affected NSE stocks with evidence, quantified historical sensitivity, and priced-in status.
4. Explain how that event affects my current portfolio.
5. Scan the selected universe, apply hard gates, and rank opportunities with full score breakdowns.
6. Analyse stocks across technical, statistical, macro, event, fundamental, forensic, flow and sentiment dimensions.
7. Generate explainable, auditable trade plans with red-team objections and calculated risk.
8. Backtest strategies realistically and reproducibly, free of look-ahead and survivorship bias.
9. Paper trade live with realistic costs and compare live vs. expected performance.
10. Size positions and enforce risk limits correctly, independently of the AI.
11. Monitor positions and protect them even when the AI is unavailable.
12. Recover safely from broker, data, server and LLM failures.
13. Send accurate, timely Telegram alerts.
14. Present everything in a working dashboard built on real data.
15. Measure its own accuracy and calibration, and detect strategy and rule degradation.
16. Execute approved trades through Zerodha only after validation gates, compliance checks and my explicit activation.

The ultimate objective: a system that can explain **what** to buy or sell, **why**, **why now**, **what in the world is driving it**, **how much**, **when to exit**, **what would invalidate the idea** — and that has the discipline to say **"no trade"** when the evidence is not there.

**Build NEXUS AI as a serious, extensible, auditable trading intelligence platform — not a demonstration project.**
