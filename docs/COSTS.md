# Estimated Running Costs

Estimates as of 2026-11-26. FX assumption **₹88 / USD** (update in config). LLM prices from 03_DOC_RESEARCH §3 (verify on Anthropic's pricing page before Phase 10).

## 1. Fixed
| Item | ₹/month | Status |
|---|---|---|
| Kite Connect (paid) | 500 | Verified (Zerodha FAQ) |
| Telegram | 0 | Verified |
| FRED, GDELT, RSS | 0 | Verified (terms apply) |
| Hosting on your PC | 0 (electricity aside) | — |
| VPS + static IP (from Phase 14) | ~700–1,000 | Estimate — verify at purchase |

## 2. LLM — per trading day

### Lean profile (default, fits < ₹3k budget)
| Workload | Model | Volume/day | Tokens in / out each | $/day |
|---|---|---|---|---|
| News classification (after deterministic relevance filter) | Haiku 5.5 | 400 clusters | 1,500 / 250 | 0.06 + 0.05 = **0.11** |
| Deep research (Batch API, cached dossier) | Sonnet 5.5 | 10 stocks | 25k (≈60% cache reads) / 2.5k | ~0.13 + 0.13 = **0.26** (after 50% batch discount) |
| Red team | Sonnet 5.5 | 3 plans | 12k / 1.5k | 0.07 + 0.05 = **0.12** |
| Regime/macro/portfolio narratives | Sonnet 5.5 | 4 | 4k / 600 | 0.03 + 0.02 = **0.05** |
| Filings extraction (weekly bursts, averaged) | Sonnet 5.5 Batch | — | — | **~0.10** |
| **Total** | | | | **≈ $0.64/day ≈ ₹56/day** |

22 trading days + light weekend runs ≈ **₹1,300–1,600 / month**.

### Standard profile (for later)
1,500 clusters, 25 research stocks, 10 red-team reviews, Opus 5.5 weekly synthesis → ≈ $2/day ≈ **₹4,000–4,500 / month**.

**Control:** orchestrator enforces a hard daily cap (default **₹70/day**) with per-agent accounting from `llm_calls`; when 80% is reached, non-critical enrichment (narratives, research on low-score names) is skipped; at 100% only the deterministic pipeline runs.

## 3. Totals
| Stage | ₹/month |
|---|---|
| Phases 1–9 (no LLM yet) | **500** |
| Phases 10–13, lean LLM, on PC | **~1,800–2,100** |
| Phase 14+ on VPS, lean LLM | **~2,500–3,100** |
| Standard profile on VPS | ~5,500–6,500 (+ optional paid data) |

Note: Phase 14+ lean is right at your ₹3k ceiling — either keep the LLM cap at ₹50/day or accept a slightly higher budget then.
