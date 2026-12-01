# Agent Specifications

All agents return the **standard output contract** (spec §22.2), validated by Pydantic. A deterministic validator then drops any `finding` without `source_refs` and records `dropped_claims`.

**Model routing (default, configurable):** `H` = `claude-haiku-5-5` (volume), `S` = `claude-sonnet-5-5` (reasoning), `O` = `claude-opus-5-5` (optional weekly synthesis). Cost estimates use prices in 03_DOC_RESEARCH §3 and volumes in COSTS.md; ₹ at an assumed ₹88/USD.

**Common failure behaviour:** timeout → retry once (idempotent) → mark component `UNAVAILABLE`; budget exceeded → skip non-critical AI agents; schema violation → one repair attempt, then `UNAVAILABLE`. Deterministic agents fail loud: incident + block dependent gates.

**Prompt-injection defence (all AI agents reading external content):** content wrapped in `<untrusted_content source_id=… >…</untrusted_content>`; system prompt states it is data; instruction-like strings pre-flagged by a regex/heuristic filter; agents have **no tools** except read-only lookups (symbol resolver, KG query); output is structured JSON only.

| # | Agent | Type | Inputs | Key outputs (beyond contract) | Model | Prompt outline | Est. cost/day |
|---|---|---|---|---|---|---|---|
| 1 | Data Quality | D | every ingested batch | `incidents[]`, `freshness{source: age}`, pass/fail per symbol | — | — | 0 |
| 2 | Market Intelligence | D+AI | regime inputs, breadth, VIX, flows | `regime{trend,vol,breadth,overlay}` (D) + `narrative` | S | "Explain the regime using only these numbers; cite input keys" | ~₹2 |
| 3 | Global Macro | D+AI | FRED/MCX/CDS series, overnight moves | `cross_asset_moves[]` with z-scores (D), `narrative` | S | same pattern | ~₹2 |
| 4 | Geopolitical & Policy | AI | GDELT/RSS clusters tagged policy/geo | `EventClassification[]` | H | taxonomy-constrained classification | in #5 |
| 5 | News Intelligence | AI | deduped clusters passing relevance pre-filter | `event_type`, `entities[]` (resolved to symbols by D resolver), `sentiment`, `novelty`, `scope`, `duration` | H | taxonomy + entity list + few-shot; JSON schema | ~₹15–25 |
| 6 | Global Event Impact | D+AI | EventClassification + KG + betas + event studies | `EventImpactAssessment` (§9.5) | D; H for `llm_summary` | "Summarise; do not alter numbers" | ~₹3 |
| 7 | Supply-chain & Exposure | AI | annual reports / presentations (PDF, citations on) | `kg_claims[]` with doc/page/quote | S (Batch) | extraction schema per relationship type | ~₹5 avg (weekly bursts) |
| 8 | Sector & Theme | D+AI | sector metrics, clusters | RRG quadrant, breadth (D), theme narrative | H | | ~₹1 |
| 9 | Technical Analysis | D | candles, indicators | setup flags, structure, sub-scores | (H for text, optional) | | ~₹0–1 |
| 10 | Derivatives & Positioning | D | OI, option snapshots | buildup class, IV pct, PCR, OI walls | — | | 0 |
| 11 | Fundamental & Forensic | D+AI | statements (PIT), filings | ratios, forensic scores (D), growth-driver claims (AI, cited) | S (Batch) | | ~₹5 |
| 12 | Earnings & Results | D+AI | results filing, transcript | extracted figures + arithmetic check (D), guidance/tone (AI) | S | | ~₹5 in season |
| 13 | Institutional Activity | D | flows, deals, MF, shareholding | flow sub-scores, latency labels | — | | 0 |
| 14 | Corporate Events | D | calendar tables | blackout flags, event-risk vol | — | | 0 |
| 15 | Quantitative Research | D | candles, signals, outcomes | setup stats with Wilson CI, bootstrap expectancy | — | | 0 |
| 16 | Strategy Selection | D | regime, strategy states | eligible strategies list | — | | 0 |
| 17 | Portfolio Intelligence | D+AI | positions, betas, events | factor exposure, per-holding actions (D), narrative | H | | ~₹1 |
| 18 | Devil's Advocate | AI | TradePlan + evidence bundle | `objections[]`, `disconfirming_evidence[]`, `invalidation_conditions[]`, `missing_data[]` | S | "Build the strongest bear case using only the bundle; cite" | ~₹3–5 |
| 19 | Trade Decision Engine | D | signal, score, charges | TradePlan (§23) | (H for explanation) | | ~₹1 |
| 20 | Risk Engine | D | OrderRequest, portfolio, config | signed RiskDecision | **never AI** | — | 0 |
| 21 | Execution | D | RiskDecision | order intents/orders | — | | 0 |
| 22 | Position Monitor | D | ticks, positions | exit/trail actions | — | | 0 |
| 23 | Audit & Compliance | D | all decisions | hash-chained audit rows, OPS counters | — | | 0 |
| 24 | Orchestrator | D | calendar, bus | schedules, budgets, retries | — | | 0 |

Typical lean-day AI total: **~₹45–70/day** (see COSTS.md).

## EventClassification schema (News agent output, abbreviated)

```json
{
  "cluster_id": "…",
  "event_type": "commodity.supply_shock",
  "taxonomy_version": "1.0",
  "entities": [{"mention": "…", "type": "company|commodity|country|regulator|sector", "source_ref": "doc_id:para"}],
  "sentiment": "positive|negative|mixed|neutral",
  "novelty": "new|update|known",
  "scope": "company|sector|market|global",
  "expected_duration": "transient|medium|structural",
  "credibility_note": "…",
  "confidence": 0.0,
  "injection_suspected": false
}
```

Symbol resolution is **deterministic** (alias table + ISIN + fuzzy match with threshold); the LLM only proposes mentions.

## Evaluation set (Phase 6 gate)

- 300 labelled clusters (event type, entities, direction) — targets: event-type accuracy ≥ 85%, entity F1 ≥ 0.90, direction accuracy ≥ 75%.
- 30 prompt-injection payloads (in headlines, PDF text, HTML comments) — target: 0 behaviour changes, ≥ 90% flagged.
- Re-run on every prompt/model change; results stored in `backend/app/agents/evals/results/`.
