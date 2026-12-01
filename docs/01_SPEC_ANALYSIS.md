# 01 — Specification Analysis

Spec: [`MASTER_SPEC.md`](MASTER_SPEC.md) v2.0 · Analysed 2026-11-26

## 1. The system in one paragraph

NEXUS AI is a **personal** research-and-decision platform for NSE cash equities. A deterministic Python core ingests market, fundamental, flow, macro and event data with point-in-time timestamps; computes indicators, statistics, regime, sensitivities and scores; constructs trade plans; and passes every order request through an independent, AI-free Risk Engine before a broker abstraction (paper or Zerodha) executes it. Claude sits at the periphery: it reads unstructured content (news, filings, transcripts), classifies and links it to companies via a knowledge graph, writes research narratives and argues the bear case — but never computes quantities, prices or sizes, and never touches execution. Paper trading is the default; live trading is gated behind statistical validation, a compliance checklist and your explicit activation.

## 2. What it is built from

| Concern | Deterministic (Python) | AI (Claude) |
|---|---|---|
| Prices, indicators, regime, breadth | ✔ | narrative only |
| Fundamentals, forensic scores | ✔ (from statements) | extraction from PDFs, with arithmetic checks |
| News / events | dedup, credibility tiers, quantification, priced-in test | classification, entity resolution support, summary |
| Knowledge graph | sensitivities (regressions) | relationship extraction with citations |
| Scoring, trade plan, sizing | ✔ | explanation text |
| Risk, execution, monitoring | ✔ only (no AI imports) | — |
| Red team | — | ✔ (recorded, shown, not decisive) |

## 3. Core invariants (what must never break)

1. No order reaches a broker without a signed `RiskDecision`.
2. No data used before its `published_at` (backtests and live).
3. No fabricated data anywhere — missing is shown as missing.
4. Protective logic (stops, kill switch, reconciliation) works with the LLM down.
5. Paper and live share one code path (`BrokerInterface`).
6. Every decision is reproducible from stored inputs + versions.

## 4. Ambiguities

| # | Ambiguity | Resolution adopted (documented in ASSUMPTIONS.md) |
|---|---|---|
| A1 | "360° universe" vs. "only legal & reliable sources" — the free budget makes many domains unavailable | Each domain gets a status: `AVAILABLE`, `PENDING_TERMS`, `PAID_ONLY`, `UNAVAILABLE`. Unavailable domains contribute zero weight and are listed in `missing_data`. |
| A2 | Regime "rules + statistical model" — which model? | v1 = transparent rules; v2 = HMM / Gaussian mixture on returns+vol, only after v1 history exists and it beats v1 out of sample. |
| A3 | Opportunity score weights "validated out-of-sample" — but initial weights are needed before data exists | Initial weights are `UNVALIDATED v0`; the score is used for **ranking only** until a weights study passes. |
| A4 | "Swing and positional first" yet "intraday enabled in paper from day one" | Intraday strategies (VWAP breakout, ORB, gap-and-go) run in paper only; they need minute data (Kite paid plan), heavier storage. Start with 15-min bars for NIFTY 100 only. |
| A5 | Signals on "closed candles" vs. intraday entries at 5-min | Signal on closed bar N; entry evaluated from bar N+1 open (documented fill model). |
| A6 | "Telegram approval" off by default — but also deep-links | Telegram is notify-only in v1. No approval via Telegram at all. |
| A7 | "Personal use only" + dashboard auth | Single-user auth (password + TOTP), bound to localhost in Phase 1–13. |
| A8 | Event-study "multiple-testing correction" granularity | Benjamini–Hochberg at q = 0.10 across all (event type × group × window) tests in one study run. |
| A9 | "Fixed-fractional 0.5%" + regime multiplier — multiplier values unspecified | Defaults in RISK_RULES.md (1.0 / 0.75 / 0.5 / 0). |

## 5. Contradictions / tensions in the spec

| # | Tension | Recommendation |
|---|---|---|
| C1 | §22.3 asks for "low temperature" — the current Claude API **rejects `temperature`** (API version 2026-10-21). | Replace with structured outputs + low effort + deterministic validators + eval regression. |
| C2 | §5 lists TA-Lib *or* pandas-ta. TA-Lib's C library is painful on Windows; pandas-ta's maintenance is uncertain. | Implement the ~25 indicators ourselves in NumPy/Polars (small, testable, versioned), validated against published reference values. ADR-0003. |
| C3 | §26 demands survivorship-free backtests with point-in-time constituents incl. delisted stocks — Kite's instrument master lists only live instruments, and on a free budget no licensed PIT constituents exist. | Use NSE index constituent archives if terms permit; otherwise label every backtest `SURVIVORSHIP_BIASED` and require a larger CI margin. See GAP G3. |
| C4 | §27 live gate "≥ 60 paper days and ≥ 50 trades **per strategy**" + "≥ 100 backtest trades" — some low-frequency strategies will take many months to qualify. | Keep the gate (it is the point). Expect only 2–4 strategies to qualify in year 1. |
| C5 | §39 phase order puts the Risk Engine (Phase 10) and Paper Trading (Phase 11) after News/KG/Agents (Phases 6–9). That delays the first end-to-end, safety-critical loop, and Phases 6–9 depend on an API key and licensed data you don't have yet. | Re-order: build the deterministic vertical slice first (data → indicators → strategy → backtest → risk → paper → dashboard), then the AI/news/KG layers. See ROADMAP.md. |
| C6 | §5 Celery *or* APScheduler, plus Redis Streams. | APScheduler (in-process, calendar-aware) + Redis Streams. Celery adds a second broker and worker model we don't need for one user. ADR-0002. |
| C7 | §12 "1, 3, 5, 10 years" of intraday history — Kite's minute history depth is limited. | Daily: as deep as Kite returns (target 10 y). Intraday: what Kite returns (measured), stored from day 1 going forward. |

## 6. Scope reality check

The spec describes ~24 agents, ~70 tables, 19 dashboard screens and 16 phases. For a single developer + Claude Code this is roughly **9–14 months** of focused work (see ROADMAP.md). The design keeps everything plugin-based so that a narrow, working, safe core ships first and the 360° breadth grows behind it.
