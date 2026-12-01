<p align="center">
  <img src="docs/images/banner.svg" alt="NEXUS AI: deterministic research, risk and execution desk for NSE equities" width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white">
  <img alt="React 19" src="https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black">
  <img alt="PostgreSQL + TimescaleDB" src="https://img.shields.io/badge/PostgreSQL-TimescaleDB-4169E1?logo=postgresql&logoColor=white">
  <img alt="Docker Compose" src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white">
  <img alt="Default mode: paper" src="https://img.shields.io/badge/default%20mode-PAPER-0ea5e9">
</p>

<p align="center">
  <b>A self-hosted, auditable trading desk for Indian equities (NSE):</b> market data, research, strategies,
  backtests, an independent Risk Engine, paper trading and gated live execution through Zerodha Kite Connect.
</p>

---

## Contents

- [Why NEXUS AI exists](#why-nexus-ai-exists)
- [What it does](#what-it-does)
- [How it works](#how-it-works)
- [Safety by design](#safety-by-design)
- [Tech stack](#tech-stack)
- [Quick start](#quick-start)
- [Project structure](#project-structure)
- [Configuration](#configuration)
- [Testing and quality](#testing-and-quality)
- [Documentation](#documentation)
- [Project status](#project-status)
- [Disclaimer](#disclaimer)
- [License](#license)

## Why NEXUS AI exists

Most retail trading tools either hide their logic or let an algorithm (or an AI) trade with very few guard rails.
NEXUS AI is built around the opposite idea:

> **Every decision must be explainable, every order must pass an independent Risk Engine, and real money is only
> touched after the system has proven itself on paper, step by step, with a human in control.**

The main motives:

1. **Discipline over prediction.** Rules, position sizing and loss limits are enforced in code, so emotions and
   "just this once" exceptions cannot override them.
2. **Evidence before money.** Strategies must pass out-of-sample backtests, then a paper track record, then an
   assisted live track record, before anything runs automatically.
3. **Transparency.** Every rule evaluation, order state change and mode switch is recorded in an append-only,
   hash-chained audit log.
4. **AI as an analyst, never as a trader.** Large language models summarise news and research with citations and a
   budget; they can never place, size or approve an order.
5. **Self-hosted and affordable.** Runs on a home PC or a small VPS with Docker; data stays with you.

## What it does

| Area | Highlights |
|---|---|
| **Market data** | Zerodha Kite Connect login, instrument sync, historical backfill, live WebSocket ticks → 1-minute bars with gap detection |
| **Data quality** | Outlier and gap reports, corporate-action detection, adjusted series, market breadth, a Data Health screen |
| **Market intelligence** | Own (reference-tested) indicators, technical snapshots, market regime, sector and industry relative strength |
| **Macro & cross-asset** | FRED series and MCX/CDS contracts, stored point-in-time |
| **Fundamentals** | Statements, ratios, forensic scores, ownership and flows, corporate calendar (point-in-time) |
| **News & events** | GDELT/RSS ingestion, de-duplication and clustering, source credibility, entity resolution, LLM classification with governance and cost caps |
| **Knowledge graph** | Company exposure map, factor sensitivities, transmission rules, event studies, Event Impact Engine |
| **Research** | Scanner and scoring, AI research agents with a devil's advocate, pre-/post-market and weekly reports |
| **Strategies & backtests** | Strategy framework, event-driven backtester with real charges, slippage and fill models, bias tests, walk-forward validation |
| **Risk Engine** | Independent final authority: per-trade, portfolio, loss-limit, event and market rules, signed decisions, kill switch |
| **Paper trading** | Simulated broker on real market data with charges, partial fills, stops, targets, trailing and time exits |
| **Live execution** | Approval queue (your authenticator code per trade), LIMIT-only orders, broker-side GTT stop + target, reconciliation every 5 minutes |
| **Autonomous mode** | Optional, heavily gated: only pre-approved strategies, only on days you arm it, with tighter limits |
| **Learning loop** | Signal outcomes, calibration, strategy degradation and input drift; proposed changes need your approval |
| **Operations** | Nightly backups with tested restore, chaos drills, watchdog alerts, Prometheus metrics, runbooks |

## How it works

<p align="center">
  <img src="docs/images/architecture.svg" alt="Architecture: data sources, ingestion and quality, intelligence, deterministic decision core" width="100%">
</p>

1. **Collect.** Prices, macro data, exchange calendars, filings and news are ingested and stored with the time each
   value became known, so backtests and decisions never see the future.
2. **Understand.** Deterministic analytics (indicators, regime, sectors, fundamentals, event impact) describe the
   market. AI agents add cited summaries and research, clearly separated from the deterministic core.
3. **Decide.** Validated strategies produce trade plans (entry zone, stop, target). The **Risk Engine** evaluates
   every rule, sizes the position and signs the decision.
4. **Execute.** A signed decision becomes exactly one order: simulated in PAPER mode, or a LIMIT order at Zerodha
   in the live modes, protected by a broker-side GTT stop and target.
5. **Learn.** Outcomes are journaled after real charges and compared with backtests; drift and degradation are
   detected, and any change is proposed to you, never applied silently.

<p align="center">
  <img src="docs/images/trade-lifecycle.svg" alt="Life of a trade: signal, risk engine, approval, limit order, protection, exit, journal, learning" width="100%">
</p>

### Operating modes

<p align="center">
  <img src="docs/images/operating-modes.svg" alt="Operating modes: PAPER by default, ASSISTED and AUTO behind evidence gates; any loss-limit breach returns to PAPER" width="100%">
</p>

## Safety by design

- **PAPER is the default.** Live modes stay locked until every gate passes, and switching needs your authenticator code.
- **The Risk Engine is the final authority** and imports no AI code (enforced by import-linter in CI). Its rules have
  100% branch test coverage.
- **No market orders.** Only LIMIT and stop-limit orders, in line with NSE's retail-algo rules
  ([compliance checklist](docs/COMPLIANCE_CHECKLIST.md)).
- **Never resubmit blindly.** Order writes to the broker are never retried; ambiguous outcomes are resolved by order tag.
- **Loss limits act immediately.** Any live daily, weekly, monthly or drawdown breach switches the system back to PAPER.
- **Kill switch** from the dashboard, Telegram or CLI cancels open entry orders and blocks new ones.
- **Append-only history.** Audit log, mode changes, order events and risk decisions cannot be rewritten
  (database triggers); the audit log is hash-chained.
- **Secrets stay local.** Only in a git-ignored `.env`; redacted from logs; a secrets scan runs over the repo and logs.
- **Locked-down by default.** All ports bind to `127.0.0.1`; the dashboard needs a password plus TOTP.

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, APScheduler, NumPy |
| Data | PostgreSQL 17 + TimescaleDB + pgvector, Redis (streams, cache) |
| Broker | Zerodha Kite Connect (official `kiteconnect` SDK) |
| AI (optional) | Anthropic Claude API, with per-day and per-run cost caps |
| Frontend | React 19, TypeScript, Vite, TanStack Query, Tailwind CSS, Lightweight Charts |
| Operations | Docker Compose, Caddy (HTTPS on a VPS), GitHub Actions CI |
| Quality | pytest, Hypothesis, ruff, mypy (strict), import-linter |

## Quick start

> Full step-by-step instructions (Windows, macOS, Linux and VPS), including Zerodha, FRED, Telegram and troubleshooting:
> **[docs/INSTALLATION.md](docs/INSTALLATION.md)**

**Prerequisites:** [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine + Compose v2)
and [Git](https://git-scm.com/).

```bash
git clone <this-repository-url> nexus-ai
cd nexus-ai
cp .env.example .env          # then set NEXUS_SECRET_KEY and POSTGRES_PASSWORD (see the installation guide)
docker compose up -d --build
docker compose run --rm api python -m app.cli create-user --username <you>
```

Open **http://localhost:8088** and sign in with your password and the authenticator code. The API docs are at
http://localhost:8000/api/docs.

| Service | Port (localhost only) | Purpose |
|---|---|---|
| `web` | 8088 | React dashboard (nginx, proxies `/api`) |
| `api` | 8000 | FastAPI backend |
| `worker` | — | Scheduler: market jobs, paper desk, live desk, research, learning |
| `marketdata` | — | Kite WebSocket → ticks → bars |
| `db` | 5432 | PostgreSQL 17 + TimescaleDB + pgvector |
| `redis` | 6379 | Event bus and cache |
| `backup` | — | Nightly database dumps with checksums |
| `migrate` | — | Applies database migrations, then exits |

## Project structure

```
nexus-ai/
├── backend/                 FastAPI app, worker and market-data services (Python 3.12, uv)
│   ├── app/
│   │   ├── api/             HTTP endpoints (one module per area)
│   │   ├── core/            config, clock, NSE trading calendar, operating mode, security
│   │   ├── db/              ORM models and sessions
│   │   ├── market_data/     Kite instruments, backfill, WebSocket stream, bars, universes
│   │   ├── data_quality/    gap/outlier checks, corporate actions, breadth
│   │   ├── indicators/      own indicator implementations (reference-tested)
│   │   ├── technical/  sectors/  macro/  fundamentals/
│   │   ├── news/  events/  graph/        news pipeline, event impact, knowledge graph
│   │   ├── agents/  research/  scoring/  AI agents (advisory), research runs, scoring
│   │   ├── strategies/  backtesting/  quant/   strategy library, backtester, statistics
│   │   ├── risk/            Risk Engine, sizing, charges, signed decisions (no AI imports)
│   │   ├── decision/  portfolio/          trade decisions, portfolio state and exposure
│   │   ├── execution/  brokers/           order state machine, paper broker, Zerodha broker
│   │   ├── live/            approvals, live desk, GTT protection, reconciliation, AUTO mode
│   │   ├── monitoring/  notifications/  learning/  audit/
│   │   ├── main.py          API entry point
│   │   └── worker.py        scheduler entry point
│   ├── migrations/          Alembic migrations
│   └── tests/               unit and integration tests (428 tests)
├── frontend/                React + TypeScript dashboard (21 pages)
├── config/                  versioned data: NSE calendar, charges, news sources, events, macro series
├── deploy/                  production compose, Caddyfile, VPS setup, backup service
├── scripts/                 checks, secrets scan, restore and chaos drills, Docker launcher
├── site/                    project website (GitHub Pages, deployed by .github/workflows/pages.yml)
├── docs/                    specification, architecture, risk rules, runbooks, ADRs, guides, images
├── docker-compose.yml       local stack
└── .env.example             configuration template (copy to .env)
```

## Configuration

All settings come from environment variables in `.env` (template: [`.env.example`](.env.example)). Only two are
required to start; everything else switches features on when you add it.

| Variable | Needed for |
|---|---|
| `NEXUS_SECRET_KEY`, `POSTGRES_PASSWORD` | Required: encryption/signing and the database |
| `NEXUS_KITE_API_KEY`, `NEXUS_KITE_API_SECRET` | Market data and orders (Zerodha Kite Connect, paid plan) |
| `NEXUS_FRED_API_KEY` | Macro data (free key from FRED) |
| `NEXUS_TELEGRAM_BOT_TOKEN`, `NEXUS_TELEGRAM_CHAT_ID` | Alerts and approval notifications |
| `NEXUS_ANTHROPIC_API_KEY` | Optional AI news classification and research (daily cost cap) |
| `NEXUS_METRICS_TOKEN` | Optional Prometheus metrics endpoint |

Risk limits are not environment variables: they live in a versioned risk configuration that you change in the
dashboard (Risk Centre) with your authenticator code. See [docs/RISK_RULES.md](docs/RISK_RULES.md).

## Testing and quality

```bash
cd backend
uv sync
uv run pytest -q                 # unit tests (integration tests need the database, see below)
uv run ruff check . && uv run mypy app && uv run lint-imports
```

Integration tests run against the compose database:

```bash
NEXUS_TEST_ADMIN_DATABASE_URL="postgresql+psycopg://nexus:<POSTGRES_PASSWORD>@127.0.0.1:5432/postgres" uv run pytest -q -m integration
```

On Windows, `scripts\check.ps1` runs everything CI runs. CI (GitHub Actions) runs lint, types, import contracts,
all tests against TimescaleDB, the 100% Risk Engine coverage gate and the frontend build.

## Documentation

| Document | What's inside |
|---|---|
| [Installation guide](docs/INSTALLATION.md) | Setup on Windows/macOS/Linux, broker and API keys, first run, troubleshooting |
| [Feature guide](docs/FEATURE_GUIDE.md) | Every feature, screen and command, organised by build phase |
| [Architecture](docs/ARCHITECTURE.md) | Components, data flows, module boundaries |
| [Risk rules](docs/RISK_RULES.md) | Every Risk Engine rule with its default and source |
| [Runbooks](docs/RUNBOOKS/README.md) | Daily operations, incidents, backups, deployment, live trading |
| [Compliance checklist](docs/COMPLIANCE_CHECKLIST.md) | SEBI/NSE retail-algo requirements with primary sources |
| [Roadmap](docs/ROADMAP.md) · [ADRs](docs/ADR/) · [Index](docs/00_INDEX.md) | Build order, design decisions, all documents |

## Project status

All 16 roadmap phases are **code complete** (version 0.16.0). The system runs in **PAPER** mode. Before any live
use it still needs real-data verification with your own API keys, a multi-week paper track record and, for the
live modes, a VPS with a static IP registered with the broker. See [CHANGELOG.md](CHANGELOG.md) and
[TODO.md](TODO.md).

## Disclaimer

NEXUS AI is a personal software project for research and education. **It is not investment advice, a
recommendation or a solicitation to buy or sell any security.** Trading in securities involves risk of loss.
Backtested and paper results do not guarantee future returns. You are solely responsible for any use of this
software, for complying with SEBI, exchange and broker rules (including Zerodha's API terms and NSE's algorithmic
trading framework), and for any orders placed with it. The authors accept no liability for losses.

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Koushik Immidi and Neelish Immidi.
