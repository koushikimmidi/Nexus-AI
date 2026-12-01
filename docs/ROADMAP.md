# Development Roadmap (refines spec §39)

Effort = focused working weeks for you + Claude Code. Estimates assume ~15–20 h/week of your time for review, logins and testing.

**Key change vs. spec:** the safety-critical deterministic loop (data → strategy → backtest → risk → paper → dashboard) is built **before** the AI/news/knowledge-graph layers (spec C5 in 01_SPEC_ANALYSIS). Reasons: it needs no API key or licensed data, it is what protects capital, and it produces the outcome data the AI layers are later evaluated against. Phase numbers below are new; the spec phase each maps to is in brackets.

| Phase | Scope | Depends on | Effort | Exit criteria |
|---|---|---|---|---|
| **0** [0] | This document set | — | done | You approve |
| **1** [1] | Repo, Docker Compose (db, redis, api, worker, web), config, structlog, Alembic, event bus, clock, NSE calendar, single-user auth (password + TOTP), CI (ruff, mypy, pytest, import-linter), React shell with mode banner + Data Health stub | 0 | 2–3 w | `docker compose up` green; health endpoint; CI passes |
| **2** [2] | Kite read-only: login flow, token storage (encrypted), instrument sync, historical backfill (measure per-interval limits), WebSocket → ticks → candles, holdings/positions/funds, reconnect + gap backfill | 1, paid Kite | 2–3 w | NIFTY 500 daily ≥ 5 y + NIFTY 100 15-min stored; disconnect test passes |
| **3** [3] | Data Quality agent, corporate actions (detection + confirmation), adjusted series, breadth, Data Health screen, FRED + MCX/CDS macro connectors | 2 | 2 w | Gap/outlier report; PIT tests pass |
| **4** [4] | Indicators (own impl., reference-tested), technical engine, regime v1, sector RS/RRG | 3 | 3 w | Indicators match references; regime history stored |
| **5** [8] | Quant/stats library (Wilson, bootstrap, BH, deflated Sharpe), strategy framework + first 4 strategies (EMA 9/15, Supertrend continuation, volume breakout, trend pullback), event-driven backtester with charges + fill models, bias tests | 4 | 4 w | Reproducible backtests; leak-detection & survivorship tests pass |
| **6** [10] | Risk Engine (all rules in RISK_RULES.md), charges calculator, sizing, signed decisions, portfolio basics (allocation, correlation, factor exposure from simple betas) | 5 | 3 w | 100% rule coverage; property tests pass |
| **7** [11 part] | Paper broker + execution + order state machine + position monitor + journal + Telegram alerts + kill switch | 6 | 3 w | 2-week paper run, zero integrity incidents |
| **8** [12 part] | Dashboard core: Command Centre, Stock Finder, Stock Research (technical), Signals, Paper Trading, Risk Centre, Strategy Lab, Audit Log, Settings | 7 | 3–4 w | Screens on real data, no placeholders |
| — | **Milestone A: deterministic paper-trading desk** | | **~5–6 months** | Multi-week paper run |
| **9** [5] | Fundamentals/forensic/flows/corporate calendar — **requires D4 (NSE/BSE terms) decision** | 3 | 3–4 w | PIT tests pass |
| **10** [6] | News ingestion (GDELT, RSS, filings), dedup/cluster, credibility, entity resolution, Claude classifier, LLM governance, cost budgets, eval set — **requires API key** | 1, key | 4 w | Eval targets met; injection tests pass |
| **11** [7] | Knowledge graph, factor sensitivities, transmission rules, event studies, Event Impact Engine, Event Monitor + KG Explorer screens | 9, 10 | 5 w | §8.5 queries answered with evidence |
| **12** [9] | Remaining agents, red team, full scoring, orchestrator budgets, research reports, remaining strategies | 11 | 4 w | End-to-end auditable research run |
| **13** [11 rest] | Learning loop: outcomes, calibration, drift/degradation detection | 12 | 2 w | Calibration reports |
| **14** [13] | Hardening: move to VPS + static IP, secrets (SOPS), monitoring, backups + restore drill, chaos tests, runbooks, compliance checklist with primary-source citations | all | 3 w | Drills pass; checklist verified |
| **15** [14] | Assisted execution, small capital, strict limits | 14 + gates | 2 w + ≥ 60 paper days | Clean reconciliation; your approval |
| **16** [15] | Autonomous execution for gated strategies | 15 track record | — | Your explicit approval |

**Total to Milestone A:** ~5–6 months. **To full spec (Phase 14):** ~10–13 months. Live trading is not possible before Phase 15 by design.
