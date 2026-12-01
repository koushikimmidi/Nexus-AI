# ADR-0001: Build the deterministic paper-trading desk before AI layers

- Status: Proposed (2026-11-26)
- Context: Spec §39 orders News/KG/Agents (Phases 6–9) before Risk/Paper (10–11). No Anthropic key yet; budget < ₹3k/month; licensed news/fundamentals unavailable.
- Decision: Re-order phases so data → indicators → strategies → backtester → risk → paper → dashboard ship first (Milestone A), then fundamentals, news, KG, agents.
- Consequences: Capital-protecting code exists and is tested first; outcome data accumulates for later AI evaluation; AI-dependent score components show UNAVAILABLE until Phase 10+.
