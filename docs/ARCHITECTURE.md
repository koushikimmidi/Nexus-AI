# Architecture

Version 0.1 · 2026-11-26 · Status: proposed (Phase 0)

## 1. Deployment view

Single host (your Windows PC under Docker Desktop now; a Linux VPS with static IP before Phase 14). Same `docker-compose.yml` in both.

| Container | Image / runtime | Purpose |
|---|---|---|
| `db` | `timescale/timescaledb-ha` (Postgres + TimescaleDB + pgvector) | All structured data, time series, embeddings |
| `redis` | `redis:7` | Event bus (Streams), cache, locks, idempotency keys |
| `api` | Python 3.12, FastAPI + Uvicorn | REST + WebSocket for the dashboard |
| `worker` | same image as `api`, different entrypoint | Orchestrator (APScheduler), ingestion, engines, agents |
| `marketdata` | same image | Kite WebSocket client → ticks → candles (isolated so a crash doesn't affect others) |
| `risk` | same image, **separate process, no AI imports** | Risk Engine: consumes `signal_proposed`, emits signed `risk_decision` |
| `execution` | same image | Order intents → BrokerInterface (paper / Zerodha); position monitor |
| `web` | Node build → static files served by Caddy/nginx | React dashboard |
| (Phase 13) `prometheus`, `grafana` | official | Metrics |

Python 3.12 runs **inside Docker**; your host Python 3.13 is used only for tooling.

## 2. Component diagram

```mermaid
flowchart LR
  subgraph L1[L1 Ingestion]
    KITE[Kite REST/WS]
    FRED[FRED]
    GDELT[GDELT]
    RSS[RSS feeds]
    EXCH[NSE/BSE files<br/>PENDING_TERMS]
  end
  subgraph L2[L2 Data Quality]
    DQ[Data Quality Agent D]
  end
  subgraph L3[L3 Storage]
    PG[(Postgres+Timescale+pgvector)]
    OBJ[(Raw doc store<br/>content-hashed)]
  end
  subgraph L5[L5 Deterministic engines]
    TECH[Technical]
    REG[Regime]
    SECT[Sector/Theme]
    FUND[Fundamental/Forensic]
    FLOW[Flows]
    DERIV[Derivatives]
    QUANT[Quant/Stats]
  end
  subgraph L4L7[L4/L7 Knowledge & Events]
    KG[Knowledge Graph<br/>+ sensitivities]
    EVT[Event Impact Engine]
  end
  subgraph L6[L6 AI agents - Claude]
    NEWS[News classifier]
    EXTR[Filing extractor]
    RES[Research writer]
    RED[Red team]
  end
  subgraph L8L9[L8/L9 Decision]
    SCAN[Gates + Stage1 + Score]
    STRAT[Strategy registry]
    TDE[Trade Decision Engine]
  end
  RISK[[L10 Risk Engine<br/>FINAL AUTHORITY]]
  subgraph L11[L11 Execution]
    BI{{BrokerInterface}}
    PAPER[PaperBroker]
    ZER[ZerodhaBroker]
  end
  MON[L12 Position Monitor]
  LRN[L13 Learning]
  AUD[(L14 Audit log<br/>append-only)]
  UI[L15 FastAPI + React + Telegram]

  KITE & FRED & GDELT & RSS & EXCH --> DQ --> PG
  RSS & EXCH --> OBJ
  PG --> TECH & REG & SECT & FUND & FLOW & DERIV & QUANT
  OBJ --> NEWS & EXTR
  NEWS --> EVT
  EXTR --> KG
  KG --> EVT
  QUANT --> KG
  TECH & REG & SECT & FUND & FLOW & DERIV & QUANT & EVT --> SCAN
  STRAT --> TDE
  SCAN --> TDE
  RES & RED -.explanations.-> TDE
  TDE -->|signal_proposed| RISK
  RISK -->|signed RiskDecision| BI
  BI --> PAPER & ZER
  PAPER & ZER --> MON
  MON --> LRN
  TDE & RISK & BI & MON --> AUD
  PG --> UI
  AUD --> UI
```

**Trust boundary:** AI agents (L6) can write only to `agent_outputs`, `kg_claims` (unverified), `events`. They hold no broker credentials, cannot read `risk_configs` write endpoints, and the `risk` and `execution` processes import no AI module (enforced by an import-linter test in CI).

## 3. Data flow (a): global event → portfolio alert

```mermaid
sequenceDiagram
  participant G as GDELT/RSS/Filing connector
  participant DQ as Data Quality
  participant N as News Agent (Claude Haiku)
  participant E as Event Impact Engine (D)
  participant KG as Knowledge Graph
  participant P as Portfolio Intelligence
  participant T as Telegram
  G->>DQ: raw item (url, published_at, hash)
  DQ->>DQ: dedup (hash + embedding), credibility tier
  DQ->>N: new cluster (content in <untrusted_content> block)
  N-->>E: EventClassification JSON (validated, cited)
  E->>KG: traverse 1st/2nd order + macro channels
  KG-->>E: affected symbols + betas + rule status
  E->>E: quantify (beta x shock, event-study prior), priced-in test vs. price since t0
  E->>P: EventImpactAssessment
  P->>P: portfolio factor exposure x expected move
  P->>T: alert if |impact| > threshold on holding/watchlist (deduped, ≤1 msg/s)
```

If Claude is down: step N is skipped; events derived from deterministic triggers (e.g., Brent +5% day, USDINR move, surveillance list change) still flow through E with `classification=UNAVAILABLE`.

## 4. Data flow (b): scan → signal → risk → paper order

```mermaid
sequenceDiagram
  participant O as Orchestrator
  participant S as Scanner
  participant ST as Strategies
  participant R as Red Team (AI, optional)
  participant TDE as Trade Decision Engine
  participant RK as Risk Engine
  participant X as Execution
  participant PB as PaperBroker
  O->>S: candle_closed (15m/1d)
  S->>S: hard gates → Stage 1 → shortlist (≤30)
  S->>ST: evaluate validated strategies for regime
  ST-->>TDE: StrategySignal (entry/stop/targets basis)
  TDE->>TDE: build TradePlan (costs, R:R) + score breakdown
  TDE->>R: plan + evidence (async, timeout 60s)
  R-->>TDE: objections (recorded; never alters numbers)
  TDE->>RK: signal_proposed(OrderRequest)
  RK->>RK: evaluate every rule → RiskDecision (HMAC-signed)
  alt approved
    RK->>X: risk_decision(approved, sized qty)
    X->>X: create order_intent (unique id, tag)
    X->>PB: place(intent)
    PB-->>X: fills per fill model
  else rejected
    RK->>TDE: rejection reasons → rejections table
  end
```

## 5. Data flow (c): live order lifecycle with reconciliation

```mermaid
stateDiagram-v2
  [*] --> INTENT_CREATED
  INTENT_CREATED --> RISK_APPROVED: RiskDecision verified (signature + expiry)
  RISK_APPROVED --> AWAITING_APPROVAL: mode = ASSISTED
  AWAITING_APPROVAL --> SUBMITTING: user approves (auth, within expiry & entry zone)
  AWAITING_APPROVAL --> EXPIRED
  RISK_APPROVED --> SUBMITTING: mode = AUTO
  SUBMITTING --> OPEN: broker order_id + status OPEN confirmed
  SUBMITTING --> UNKNOWN: timeout / network error
  UNKNOWN --> OPEN: query orders by tag finds it
  UNKNOWN --> NOT_PLACED: query confirms absence → may retry once with same intent
  OPEN --> PARTIAL: partial fill
  PARTIAL --> FILLED
  OPEN --> FILLED
  OPEN --> CANCELLED
  OPEN --> REJECTED
  FILLED --> PROTECTED: SL/GTT placed & confirmed
  PROTECTED --> CLOSED
```

Reconciliation runs at startup, every 5 min during market hours, after every `UNKNOWN`, and post-market: internal orders/positions/holdings vs. Kite `orders`, `trades`, `positions`, `holdings`. Any mismatch → `data_quality_incident`, freeze new entries on that symbol, alert.

## 6. Module dependency diagram

Arrows mean "imports / depends on". `risk` depends only on `core` and `schemas`.

```mermaid
flowchart TD
  core[core: config, logging, clock, calendar, bus, security]
  schemas[schemas: Pydantic contracts]
  db[db: models, repos, migrations]
  ingestion --> core & schemas & db
  data_quality --> core & schemas & db
  market_data --> ingestion & data_quality
  indicators --> schemas
  technical --> indicators & market_data
  derivatives --> market_data
  sectors --> technical
  macro --> market_data & ingestion
  fundamentals --> db & schemas
  flows --> db
  quant --> market_data & schemas
  knowledge_graph --> quant & db
  events --> knowledge_graph & quant & agents
  agents --> core & schemas & db
  strategies --> technical & indicators
  scanner --> technical & sectors & macro & fundamentals & flows & events & quant
  decision --> scanner & strategies & charges
  charges[risk.charges] --> core
  risk --> core & schemas
  portfolio --> knowledge_graph & quant & brokers
  brokers --> core & schemas
  execution --> brokers & risk_verify[risk.verify]
  monitoring --> brokers & execution & market_data
  backtesting --> strategies & decision & risk & brokers
  learning --> db & quant
  audit --> db
  orchestrator --> everything[all engines]
  api --> db & schemas & orchestrator
```

Enforced by `import-linter` contracts in CI:
1. `app.risk` must not import `app.agents`, `anthropic`, `app.events`, `app.scanner`.
2. `app.execution` and `app.brokers` must not import `app.agents` or `anthropic`.
3. `app.agents` must not import `app.brokers`, `app.execution`, `app.risk` (except read-only schemas).

## 7. Key cross-cutting designs

- **Clock:** `core.clock` is the only source of "now"; backtests inject a simulated clock → look-ahead is structurally impossible for code that respects it (tested).
- **Point-in-time reads:** every repository method takes `as_of: datetime` and filters `published_at <= as_of`.
- **Event bus:** Redis Streams with consumer groups; each message carries `event_id`, `ts`, `producer`, `schema_version`; handlers are idempotent (processed-id set).
- **RiskDecision signing:** HMAC-SHA256 over the canonical JSON of (order request, rules evaluated, expiry) with a key only the `risk` and `execution` containers hold. Execution refuses unsigned/expired decisions.
- **Mode:** single `system_mode` row (PAPER default); changes only via authenticated settings endpoint + confirmation, audited. Mode string stamped on every alert, audit row and UI header.
- **Kill switch:** Redis key + DB row; checked by execution before every broker call; dashboard, Telegram `/kill` (from your chat ID only) and CLI. Re-arm requires dashboard + TOTP.
